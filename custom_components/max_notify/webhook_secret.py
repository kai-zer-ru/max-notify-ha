"""Секрет подписки Max WebHook: генерация, проверка длины, сравнение."""

from __future__ import annotations

import hmac
import secrets

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import (
    CONF_WEBHOOK_SECRET,
    WEBHOOK_SECRET_MAX_LENGTH,
    WEBHOOK_SECRET_MIN_LENGTH,
)
from .log import get_logger

_LOGGER = get_logger()


def generate_webhook_secret() -> str:
    """Случайный секрет для подписки Max (длиннее минимума API)."""
    return secrets.token_urlsafe(32)


def stored_webhook_secret(entry: ConfigEntry) -> str:
    """Секрет из options записи (без генерации)."""
    raw = (entry.options or {}).get(CONF_WEBHOOK_SECRET)
    return raw.strip() if isinstance(raw, str) else ""


def webhook_secret_is_usable(secret: str | None) -> bool:
    """True, если секрет можно отдать в Max и проверять на входящем POST."""
    if not secret:
        return False
    n = len(secret)
    return WEBHOOK_SECRET_MIN_LENGTH <= n <= WEBHOOK_SECRET_MAX_LENGTH


def webhook_secrets_match(expected: str, received: str | None) -> bool:
    """Сравнение секрета постоянным временем."""
    got = received if isinstance(received, str) else ""
    try:
        return hmac.compare_digest(expected, got)
    except (TypeError, ValueError):
        return False


def resolve_secret_for_subscription(entry: ConfigEntry) -> str:
    """Секрет для POST /subscriptions: сохранённый или новый (ещё не в options)."""
    stored = stored_webhook_secret(entry)
    if webhook_secret_is_usable(stored):
        return stored
    return generate_webhook_secret()


def persist_webhook_secret(
    hass: HomeAssistant, entry: ConfigEntry, secret: str
) -> None:
    """Записать секрет в options, если он ещё не сохранён."""
    if not webhook_secret_is_usable(secret):
        return
    if stored_webhook_secret(entry) == secret:
        return
    options = dict(entry.options or {})
    options[CONF_WEBHOOK_SECRET] = secret
    hass.config_entries.async_update_entry(entry, options=options)
    _LOGGER.info(
        "MaxNotify [%s]: для WebHook сохранён секрет (длина=%s)",
        entry.title or entry.entry_id,
        len(secret),
    )
