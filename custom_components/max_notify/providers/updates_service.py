"""Приём updates: long polling GET /updates, дедупликация, события HA (общий код для провайдеров с приёмом)."""

from __future__ import annotations

from ..log import get_logger
import asyncio
import hashlib
import json
import logging
import shlex
import time
from typing import Any
from urllib.parse import urlencode

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from ..const import (
    CONF_ACCESS_TOKEN,
    CONF_BUTTONS,
    CONF_COMMANDS,
    DOMAIN,
    EVENT_MAX_NOTIFY_RECEIVED,
    POLLING_RETRY_DELAY,
    UPDATE_MESSAGE_CALLBACK,
    UPDATE_MESSAGE_CREATED,
    UPDATE_SLASH_COMMAND,
)
from ..message_state import schedule_integration_persist, set_last_incoming_message_id
from ..outbound_rate import async_acquire_outbound_api_slot
from ..update_dedupe import (
    KIND_CALLBACK_ID,
    KIND_CALLBACK_PAYLOAD,
    KIND_CONTENT,
    KIND_DEFAULT,
    RECEIVED_AT_FIELD,
    get_seen_keys,
)
from ..secret_redact import mask_token_for_log, redact_url_for_log
from .registry import get_provider

_LOGGER = get_logger()

_UPDATES_POLLING_ISSUE_PREFIX = "updates_polling_error_"


def _updates_polling_issue_id(entry_id: str) -> str:
    return f"{_UPDATES_POLLING_ISSUE_PREFIX}{entry_id}"


def _format_updates_debug_curl(
    url: str, headers: dict[str, str], params: dict[str, Any]
) -> str:
    """Single-line curl for DEBUG logs; Authorization замаскирован."""
    pairs = sorted((str(k), str(v)) for k, v in params.items() if v is not None)
    qs = urlencode(pairs)
    full_url = f"{url}?{qs}" if qs else url
    parts: list[str] = [
        "curl",
        "-sS",
        "-v",
        "-X",
        "GET",
        shlex.quote(redact_url_for_log(full_url)),
    ]
    for hk, hv in headers.items():
        shown = mask_token_for_log(hv) if hk.lower() == "authorization" else hv
        parts.extend(["-H", shlex.quote(f"{hk}: {shown}")])
    return " ".join(parts)


def _summarize_updates_http_error(status: int, raw_text: str) -> str:
    """Short summary for logs and Repairs placeholders."""
    detail = f"HTTP {status}"
    raw_text = (raw_text or "").strip()
    if not raw_text:
        return detail
    try:
        parsed = json.loads(raw_text)
        if isinstance(parsed, dict):
            code = parsed.get("code") or parsed.get("error")
            msg = parsed.get("message") or parsed.get("error_description")
            extra = " ".join(str(x) for x in (code, msg) if x).strip()
            if extra:
                return f"{detail} ({extra})"[:400]
    except json.JSONDecodeError:
        pass
    snippet = raw_text.replace("\n", " ")[:220]
    return f"{detail}: {snippet}" if snippet else detail


def _log_updates_curl_debug(
    entry_id: str,
    url: str,
    headers: dict[str, str],
    params: dict[str, Any],
) -> None:
    _LOGGER.debug(
        "GET /updates воспроизводимый запрос (запись=%s):\n%s",
        entry_id,
        _format_updates_debug_curl(url, headers, params),
    )


def _set_updates_polling_issue(
    hass: HomeAssistant,
    entry: ConfigEntry,
    error_detail: str,
    *,
    severity: ir.IssueSeverity,
) -> None:
    ir.async_create_issue(
        hass,
        DOMAIN,
        _updates_polling_issue_id(entry.entry_id),
        breaks_in_ha_version=None,
        is_fixable=False,
        severity=severity,
        translation_key="updates_polling_unavailable",
        translation_placeholders={
            "entry_title": entry.title or entry.entry_id,
            "error_detail": error_detail,
        },
    )


def _clear_updates_polling_issue(hass: HomeAssistant, entry_id: str) -> None:
    ir.async_delete_issue(hass, DOMAIN, _updates_polling_issue_id(entry_id))


def _extract_user_id(update: dict[str, Any], message: dict[str, Any], update_type: str) -> Any:
    """user_id того, кто написал сообщение или нажал кнопку. При message_callback message.sender может быть бот — пробуем update.callback и корень update."""
    if update_type == "message_callback":
        callback = update.get("callback")
        if isinstance(callback, dict):
            uid = callback.get("user_id") or callback.get("userId")
            if uid is not None:
                return uid
            cb_user = callback.get("user")
            if isinstance(cb_user, dict):
                uid = cb_user.get("user_id") or cb_user.get("userId")
                if uid is not None:
                    return uid
            for key in ("from", "from_user", "user"):
                obj = callback.get(key)
                if isinstance(obj, dict):
                    uid = obj.get("user_id") or obj.get("userId")
                    if uid is not None:
                        return uid
        uid = update.get("user_id")
        if uid is not None:
            return uid
        for key in ("from_user", "from", "user"):
            obj = update.get(key)
            if isinstance(obj, dict):
                uid = obj.get("user_id") or obj.get("userId")
                if uid is not None:
                    return uid
    sender = message.get("sender") or {}
    return sender.get("user_id") or sender.get("userId")


def normalize_command_token(value: str | None) -> str | None:
    """Strip whitespace, one leading ``/``, lowercase — для сравнения и событий (report == /report)."""
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    if s.startswith("/"):
        s = s[1:].strip()
    return s.lower() if s else None


def _extract_event_data(entry: ConfigEntry, update: dict[str, Any]) -> dict[str, Any]:
    """Build flat event data from Max Update for automations."""
    update_type = update.get("update_type") or ""
    message = update.get("message") or {}
    timestamp = update.get("timestamp")
    if timestamp is None:
        timestamp = update.get(RECEIVED_AT_FIELD)

    # user_id: кто написал (message_created) или нажал кнопку (message_callback)
    user_id = _extract_user_id(update, message, update_type)

    # Recipient: chat or user
    recipient = message.get("recipient") or {}
    chat_id = recipient.get("chat_id")
    if chat_id is None and "user_id" in recipient:
        chat_id = recipient.get("user_id")

    # recipient_id: ID, который обычно используется в интеграции (User ID для лички, Chat ID для группы)
    recipient_id = None
    if chat_id is not None:
        try:
            # Группа: отрицательный chat_id → используем его; личка: используем user_id, если он есть
            if int(chat_id) < 0:
                recipient_id = chat_id
            else:
                recipient_id = user_id or chat_id
        except (TypeError, ValueError):
            recipient_id = user_id or chat_id

    # Body text (message_created)
    body = message.get("body") or {}
    message_id = _extract_message_id(update, message, body)
    text = None
    if isinstance(body.get("text"), str):
        text = body["text"].strip()

    # Command from text (supports group mentions: "@bot /cmd args")
    command = None
    args = None
    if text:
        command, args = _extract_slash_command_from_text(text)
    if not command and update_type == UPDATE_MESSAGE_CREATED:
        alt_cmd = (
            body.get("command")
            or body.get("slash_command")
            or message.get("command")
            or update.get("command")
            or update.get("slash_command")
        )
        if alt_cmd is not None:
            alt_s = str(alt_cmd).strip()
            if alt_s:
                command = normalize_command_token(alt_s)

    # Callback payload (message_callback) — payload нажатой кнопки для триггеров
    callback_data = _get_callback_payload(update, message, body)
    if update_type == "message_callback" and callback_data is None:
        cb = update.get("callback")
        cb_repr = repr(cb) if cb is not None else "None"
        if len(cb_repr) > 500:
            cb_repr = cb_repr[:500] + "..."
        _LOGGER.debug(
            "message_callback: callback_data не найден. update.callback = %s",
            cb_repr,
        )

    # Для нажатий на кнопки, где нет текстовой команды /..., считаем командой payload кнопки.
    if update_type == "message_callback" and callback_data and not command:
        command = str(callback_data).strip()

    if command:
        command = normalize_command_token(command)

    normalized_update_type = (
        UPDATE_SLASH_COMMAND
        if update_type == UPDATE_MESSAGE_CREATED and command
        else update_type
    )

    event_data: dict[str, Any] = {
        "config_entry_id": entry.entry_id,
        "update_type": normalized_update_type,
        "timestamp": timestamp,
        "user_id": user_id,
        "chat_id": chat_id,
        "recipient_id": recipient_id,
        "text": text,
        "command": command,
        "args": args,
        "callback_data": callback_data,
        "message_id": message_id,
        "raw_update": update,
    }
    # Drop None values so automation triggers can use optional fields
    return {k: v for k, v in event_data.items() if v is not None}


def _extract_slash_command_from_text(text: str) -> tuple[str | None, str | None]:
    """Extract slash command from message text.

    Supported forms:
    - `/report`
    - `/report arg1 arg2`
    - `@id123_bot /report`
    - `@id123_bot /report arg1`
    """
    stripped = text.strip()
    if not stripped:
        return None, None
    parts = stripped.split()
    cmd_index = -1
    for idx, token in enumerate(parts):
        if token.startswith("/") and len(token) > 1:
            cmd_index = idx
            break
    if cmd_index < 0:
        return None, None

    raw_cmd = parts[cmd_index][1:].strip().lower()
    if not raw_cmd:
        return None, None
    args = " ".join(parts[cmd_index + 1 :]).strip()
    return raw_cmd, (args or "")


def _get_callback_payload(
    update: dict[str, Any], message: dict[str, Any], body: dict[str, Any]
) -> str | None:
    """Извлечь payload нажатой кнопки из update (message_callback). Max API передаёт его в update.callback."""
    callback = update.get("callback")
    if isinstance(callback, dict):
        raw = (
            callback.get("payload")
            or callback.get("data")
            or callback.get("callback_data")
            or callback.get("value")
            or callback.get("button_payload")
            or callback.get("query")
        )
        if raw is None and "button" in callback and isinstance(callback["button"], dict):
            raw = (
                callback["button"].get("payload")
                or callback["button"].get("data")
                or callback["button"].get("callback_data")
            )
    elif isinstance(callback, str):
        raw = callback
    else:
        raw = None
    if raw is None:
        raw = (
            update.get("payload")
            or update.get("callback_data")
            or update.get("data")
            or body.get("payload")
            or body.get("callback_data")
            or message.get("payload")
            or message.get("callback_data")
        )
    if raw is None:
        return None
    if isinstance(raw, str):
        return raw.strip() or None
    if isinstance(raw, (int, float)):
        return str(raw)
    if isinstance(raw, dict) and "payload" in raw:
        return _get_callback_payload({"payload": raw["payload"]}, {}, {}) or None
    return str(raw)


def _extract_message_id(
    update: dict[str, Any],
    message: dict[str, Any],
    body: dict[str, Any],
) -> str | None:
    """Extract message id from update in different API shapes."""
    candidates = (
        message.get("message_id"),
        message.get("messageId"),
        message.get("id"),
        message.get("mid"),
        body.get("message_id") if isinstance(body, dict) else None,
        body.get("messageId") if isinstance(body, dict) else None,
        body.get("id") if isinstance(body, dict) else None,
        body.get("mid") if isinstance(body, dict) else None,
        update.get("message_id"),
        update.get("messageId"),
    )
    for candidate in candidates:
        normalized = _normalize_message_id(candidate)
        if normalized:
            return normalized
    return None


def _normalize_message_id(value: Any) -> str | None:
    """Normalize message ID: strip spaces and optional leading 'mid' prefix."""
    if value is None:
        return None
    mid = str(value).strip()
    if not mid:
        return None
    if mid.lower().startswith("mid"):
        tail = mid[3:].lstrip(" _:-.")
        if tail:
            return tail
    return mid


def _should_fire_command_event(entry: ConfigEntry, command: str | None, update_type: str) -> bool:
    """Кнопки: все события. message_callback: всегда. Иначе allowlist команд — для message_created и slash_command."""
    opts = entry.options or {}
    buttons = opts.get(CONF_BUTTONS)
    if buttons and isinstance(buttons, list) and len(buttons) > 0:
        return True
    if update_type == UPDATE_MESSAGE_CALLBACK:
        return True
    if not command:
        return True
    commands = opts.get(CONF_COMMANDS)
    if not commands or not isinstance(commands, list):
        return True
    allowed: list[str] = []
    for c in commands:
        if isinstance(c, dict):
            name = (c.get("name") or "").strip()
            if name:
                tok = normalize_command_token(name)
                if tok:
                    allowed.append(tok)
        elif isinstance(c, str) and c.strip():
            tok = normalize_command_token(c.strip())
            if tok:
                allowed.append(tok)
    if not allowed:
        return True
    if update_type not in (UPDATE_MESSAGE_CREATED, UPDATE_SLASH_COMMAND):
        return True
    nc = normalize_command_token(command)
    return nc in allowed if nc else False


def _update_dedup_key_and_kind(update: dict[str, Any]) -> tuple[str, str]:
    """Ключ дедупа и его вид (от вида зависит окно в ``UpdateDedupePolicy``)."""
    uid = update.get("update_id") or update.get("id")
    if uid is not None:
        return str(uid), KIND_DEFAULT
    msg = update.get("message") or {}
    body = msg.get("body") or {}
    msg_id = _extract_message_id(update, msg, body)
    utype = update.get("update_type") or ""
    recipient = msg.get("recipient") or {}
    chat_id = recipient.get("chat_id")
    if chat_id is None:
        chat_id = recipient.get("user_id")
    if utype == "message_callback":
        cb = update.get("callback")
        if isinstance(cb, dict):
            callback_id = cb.get("callback_id") or cb.get("callbackId")
            if callback_id:
                return f"{utype}_cbid_{callback_id}", KIND_CALLBACK_ID
            payload = str(cb.get("payload") or cb.get("data") or cb.get("callback_data") or "")
            uid_cb = cb.get("user_id") or cb.get("userId")
            if uid_cb is None:
                cb_user = cb.get("user")
                if isinstance(cb_user, dict):
                    uid_cb = cb_user.get("user_id") or cb_user.get("userId")
        else:
            payload = str(cb) if cb else ""
            uid_cb = None
        return f"{utype}_{chat_id}_{uid_cb}_{payload}", KIND_CALLBACK_PAYLOAD
    ts = update.get("timestamp")
    if ts is None and msg_id is None and isinstance(body.get("text"), str):
        # Нет ни времени отправки, ни id: опознаём повтор по содержимому, окно короткое.
        sender = msg.get("sender") or {}
        sender_id = sender.get("user_id") or sender.get("userId")
        digest = hashlib.sha1(body["text"].strip().encode("utf-8")).hexdigest()[:16]
        return f"{utype}_content_{chat_id}_{sender_id}_{digest}", KIND_CONTENT
    return f"{utype}_{ts}_{msg_id}", KIND_DEFAULT


def _update_dedup_key(update: dict[str, Any]) -> str:
    """Ключ для дедупликации: один и тот же update от API — одно событие."""
    return _update_dedup_key_and_kind(update)[0]


async def async_process_incoming_update_impl(
    hass: HomeAssistant,
    entry: ConfigEntry,
    update: dict[str, Any],
) -> None:
    """Parse one Update and fire EVENT_MAX_NOTIFY_RECEIVED (subject to commands allowlist)."""
    try:
        dedupe_key, dedupe_kind = _update_dedup_key_and_kind(update)
        _LOGGER.debug(
            "async_process_update: запись=%s тип_update=%s ключ_дедуп=%s",
            entry.entry_id,
            update.get("update_type"),
            (dedupe_key or "")[:120],
        )
        if DOMAIN not in hass.data:
            hass.data[DOMAIN] = {}
        if "_dedupe_lock" not in hass.data[DOMAIN]:
            hass.data[DOMAIN]["_dedupe_lock"] = asyncio.Lock()
        policy = get_provider(entry).update_dedupe_policy(entry)
        now = time.time()
        async with hass.data[DOMAIN]["_dedupe_lock"]:
            seen = get_seen_keys(hass, entry.entry_id, policy)
            seen.prune(now)
            age = seen.hit(dedupe_key, now) if dedupe_key else None
            if age is not None:
                _LOGGER.debug(
                    "Пропуск дубликата update: запись=%s ключ=%s возраст=%.1fs",
                    entry.entry_id,
                    dedupe_key[:120],
                    age,
                )
                return
            seen.add(
                dedupe_key,
                now,
                policy.window_for(dedupe_kind),
                policy.max_keys_per_entry,
            )
        if policy.persist:
            schedule_integration_persist(hass)

        if _LOGGER.isEnabledFor(logging.DEBUG):
            try:
                raw = json.dumps(update, ensure_ascii=False, default=str)
            except Exception:
                raw = repr(update)
            _LOGGER.debug("Полный update от Max: %s", raw)

        event_data = _extract_event_data(entry, update)
        raw_update_type = str(update.get("update_type") or "").strip()
        if raw_update_type == UPDATE_MESSAGE_CREATED:
            rid_raw = event_data.get("recipient_id")
            try:
                incoming_rid = int(rid_raw) if rid_raw is not None else None
            except (TypeError, ValueError):
                incoming_rid = None
            try:
                set_last_incoming_message_id(
                    hass,
                    entry.entry_id,
                    event_data.get("message_id"),
                    recipient_id=incoming_rid,
                )
            except Exception as e:
                _LOGGER.debug("Не удалось сохранить последний входящий message_id: %s", e)
        update_type = event_data.get("update_type") or ""
        chat_id = event_data.get("chat_id")
        user_id = event_data.get("user_id")
        _LOGGER.debug(
            "Получен update: тип=%s chat_id=%s user_id=%s (группа если chat_id<0)",
            update_type,
            chat_id,
            user_id,
        )
        command = event_data.get("command")
        if not _should_fire_command_event(entry, command, update_type):
            _LOGGER.debug("Команда %s не в белом списке, событие пропущено", command)
            return
        event_data["event_id"] = dedupe_key
        hass.bus.async_fire(EVENT_MAX_NOTIFY_RECEIVED, event_data)
        _LOGGER.debug("Событие %s: тип=%s", EVENT_MAX_NOTIFY_RECEIVED, update_type)
    except Exception as e:
        _LOGGER.warning("Не удалось обработать update: %s", e, exc_info=True)


def _parse_json_response_text(raw_text: str, content_type: str) -> Any:
    """Parse JSON from raw response text."""
    try:
        return json.loads(raw_text)
    except json.JSONDecodeError as err:
        raise ValueError(
            f"Invalid JSON body (content-type={content_type!r}, body={raw_text!r})"
        ) from err


async def async_run_polling_loop(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Polling task: GET /updates and process each update."""
    token = entry.data.get(CONF_ACCESS_TOKEN)
    if not token:
        _LOGGER.warning("Polling пропущен: нет токена доступа для записи %s", entry.entry_id)
        return

    entry_id = entry.entry_id
    if DOMAIN not in hass.data:
        hass.data[DOMAIN] = {}
    markers = hass.data[DOMAIN].setdefault("_polling_markers", {})
    markers[entry_id] = markers.get(entry_id)

    session = async_get_clientsession(hass)
    _LOGGER.info("Запущен polling обновлений (GET /updates) для записи %s", entry_id)
    next_request_not_before = 0.0
    logged_query = False

    while True:
        provider = get_provider(entry)
        await provider.async_before_polling_iteration(hass, entry)
        paced = provider.updates_poll_uses_request_pacing()
        if paced:
            now = time.monotonic()
            if now < next_request_not_before:
                await asyncio.sleep(next_request_not_before - now)
            next_request_not_before = (
                time.monotonic()
                + provider.updates_poll_interval_seconds(entry, hass=hass)
            )

        skip_reason = provider.polling_iteration_skip_reason(hass, entry)
        if skip_reason:
            _LOGGER.debug(
                "Polling пропущен для %s: %s",
                entry_id,
                skip_reason,
            )
            _set_updates_polling_issue(
                hass,
                entry,
                skip_reason,
                severity=ir.IssueSeverity.WARNING,
            )
            await asyncio.sleep(POLLING_RETRY_DELAY)
            continue

        marker = markers.get(entry_id)
        params = provider.build_updates_poll_params(entry, marker, hass=hass)

        _LOGGER.debug(
            "Polling GET /updates: запись=%s маркер=%s параметры=%s",
            entry_id,
            marker,
            params,
        )

        url = provider.updates_poll_url(entry, hass=hass)
        headers = provider.api_request_headers(token, hass)
        if not logged_query:
            _LOGGER.info(
                "GET /updates запись=%s url=%s параметры=%s",
                entry_id,
                redact_url_for_log(url),
                params,
            )
            logged_query = True

        try:
            await async_acquire_outbound_api_slot(hass)
            async with session.get(
                url,
                headers=headers,
                params=params,
                timeout=aiohttp.ClientTimeout(
                    total=provider.updates_poll_http_timeout_total(entry, hass=hass)
                ),
            ) as resp:
                raw_text = await resp.text()
                header_wait = provider.apply_http_rate_limit_headers(
                    hass, entry, resp.headers, kind="updates"
                )
                if header_wait is not None:
                    next_request_not_before = max(
                        next_request_not_before,
                        time.monotonic() + header_wait,
                    )

                if resp.status != 200:
                    summary = _summarize_updates_http_error(resp.status, raw_text)
                    _LOGGER.warning(
                        "GET /updates ошибка: запись=%s %s",
                        entry_id,
                        summary,
                    )
                    _log_updates_curl_debug(entry_id, url, headers, params)
                    sev = (
                        ir.IssueSeverity.ERROR
                        if resp.status in (401, 403)
                        else ir.IssueSeverity.WARNING
                    )
                    _set_updates_polling_issue(
                        hass, entry, summary, severity=sev
                    )
                    await asyncio.sleep(
                        header_wait
                        if header_wait is not None
                        else POLLING_RETRY_DELAY
                    )
                    continue

                data = _parse_json_response_text(
                    raw_text, resp.headers.get("Content-Type", "")
                )
        except asyncio.CancelledError:
            raise
        except Exception as e:
            detail = f"{type(e).__name__}: {e}"
            _LOGGER.warning("GET /updates исключение: запись=%s %s", entry_id, detail)
            _log_updates_curl_debug(entry_id, url, headers, params)
            _set_updates_polling_issue(
                hass,
                entry,
                detail[:400],
                severity=ir.IssueSeverity.WARNING,
            )
            await asyncio.sleep(POLLING_RETRY_DELAY)
            continue

        _clear_updates_polling_issue(hass, entry_id)

        updates_list = provider.extract_updates_from_poll_json(data)
        new_marker = provider.read_updates_marker_from_poll_response(data)
        if provider.should_persist_updates_marker() and new_marker is not None:
            markers[entry_id] = new_marker
            schedule_integration_persist(hass)

        _LOGGER.debug(
            "Polling: запись=%s получено обновлений=%s новый_маркер=%s",
            entry_id,
            len(updates_list),
            new_marker,
        )

        seen_keys: set[str] = set()
        for one in updates_list:
            if not isinstance(one, dict):
                continue
            dedupe_key = _update_dedup_key(one)
            if dedupe_key and dedupe_key in seen_keys:
                _LOGGER.debug("Пропуск дубликата update: %s", dedupe_key[:80])
                continue
            seen_keys.add(dedupe_key or "")
            hass.async_create_task(
                async_process_incoming_update_impl(hass, entry, one)
            )

        empty_sleep = provider.updates_poll_sleep_after_empty_batch_seconds()
        if not updates_list and empty_sleep > 0:
            await asyncio.sleep(empty_sleep)
