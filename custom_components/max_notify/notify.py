"""Платформа notify: проверка возможностей записи и вызов методов провайдера."""

from __future__ import annotations

from .log import get_logger
from typing import Any

from homeassistant.components.notify import NotifyEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

try:
    from homeassistant.config_entries import ConfigSubentry
except ImportError:
    class ConfigSubentry:  # type: ignore[too-many-ancestors]
        """Заглушка для старых версий Home Assistant без ConfigSubentry."""

from .device_helpers import recipient_device_info
from .providers.registry import (
    get_provider,
)

_LOGGER = get_logger()


def _recipient_preview(
    recipient: dict[str, Any], subentry_title: str | None
) -> str:
    """Краткая строка для UI: кто получатель (user/chat/id или заголовок подзаписи)."""
    rid_raw = recipient.get("recipient_id")
    rid: int | None = None
    try:
        rid = int(rid_raw) if rid_raw is not None else None
    except (TypeError, ValueError):
        rid = None
    if rid is not None:
        return f"{'Chat' if rid < 0 else 'User'} {rid}"
    uid = recipient.get("user_id")
    if uid is not None:
        return f"User {uid}"
    cid = recipient.get("chat_id")
    if cid is not None:
        return f"Chat {cid}"
    if isinstance(subentry_title, str) and subentry_title.strip():
        return subentry_title.strip()
    return "Unresolved"


# Вспомогательные функции для тестов и внутренних вызовов (реализация в providers/notify_outbound).
from .providers.notify_outbound import (
    recipient_dict_from_subentry,
    recipient_resolution_from_subentry,
)


async def delete_message(
    hass: HomeAssistant, entry: ConfigEntry, message_id: str
) -> bool:
    provider = get_provider(entry)
    provider.ensure_can_delete_message(hass, entry)
    return await provider.async_delete_message(hass, entry, message_id)


async def delete_messages(
    hass: HomeAssistant, entry: ConfigEntry, message_ids: list[str]
) -> list[str]:
    provider = get_provider(entry)
    provider.ensure_can_delete_message(hass, entry)
    from .providers import notify_outbound

    return await notify_outbound.delete_messages(hass, entry, message_ids)


async def list_message_ids_in_period(
    hass: HomeAssistant,
    entry: ConfigEntry,
    recipient: dict[str, Any],
    *,
    ts_from: int | None,
    ts_to: int | None,
) -> list[str]:
    provider = get_provider(entry)
    provider.ensure_can_delete_message(hass, entry)
    provider.ensure_can_delete_message_by_period(hass, entry)
    return await provider.async_list_message_ids_in_period(
        hass,
        entry,
        recipient,
        ts_from=ts_from,
        ts_to=ts_to,
    )


async def edit_message(
    hass: HomeAssistant,
    entry: ConfigEntry,
    message_id: str,
    text: str | None = None,
    buttons: list[list[dict[str, Any]]] | None = None,
    remove_buttons: bool = False,
    format: str | None = None,
) -> bool:
    provider = get_provider(entry)
    provider.ensure_can_edit_message(hass, entry)
    if text is not None:
        provider.ensure_message_format_allowed(hass, entry, format)
    return await provider.async_edit_message(
        hass,
        entry,
        message_id,
        text=text,
        buttons=buttons,
        remove_buttons=remove_buttons,
        format=format,
    )


async def delete_last_outgoing_message(
    hass: HomeAssistant,
    entry: ConfigEntry,
    recipient: dict[str, Any],
    *,
    scan_count: int,
) -> bool:
    provider = get_provider(entry)
    provider.ensure_can_delete_last_outgoing_message(hass, entry)
    return await provider.async_delete_last_outgoing_message(
        hass,
        entry,
        recipient,
        scan_count=scan_count,
    )


async def send_message(
    hass: HomeAssistant,
    entry: ConfigEntry,
    recipient: dict[str, Any],
    message: str,
    *,
    buttons: list[list[dict[str, Any]]] | None = None,
    title: str | None = None,
    message_format: str | None = None,
    notify: bool = True,
) -> None:
    provider = get_provider(entry)
    provider.ensure_can_send_message(
        hass, entry, recipient, with_buttons=bool(buttons)
    )
    provider.ensure_message_format_allowed(hass, entry, message_format)
    await provider.async_send_message(
        hass,
        entry,
        recipient,
        message,
        buttons=buttons,
        title=title,
        message_format=message_format,
        notify=notify,
    )

async def send_plain_message(
    hass: HomeAssistant,
    entry: ConfigEntry,
    recipient: dict[str, Any],
    message: str,
    title: str | None = None,
    message_format: str | None = None,
    notify: bool = True,
) -> None:
    await send_message(
        hass,
        entry,
        recipient,
        message,
        buttons=None,
        title=title,
        message_format=message_format,
        notify=notify,
    )


async def _upload_and_send_via_provider(
    hass: HomeAssistant,
    entry: ConfigEntry,
    recipient: dict[str, Any],
    file_path_or_url: str,
    *,
    ensure_name: str,
    send_name: str,
    file_paths_or_urls: list[str] | None = None,
    caption: str | None = None,
    buttons: list[list[dict[str, Any]]] | None = None,
    count_requests: int | None = None,
    notify: bool = True,
    disable_ssl: bool = False,
    ssl_check_hostname: bool = False,
    url_auth_type: str | None = None,
    url_auth_login: str | None = None,
    url_auth_password: str | None = None,
    url_auth_token: str | None = None,
    message_format: str | None = None,
) -> None:
    provider = get_provider(entry)
    getattr(provider, ensure_name)(
        hass, entry, recipient, with_buttons=bool(buttons)
    )
    provider.ensure_message_format_allowed(hass, entry, message_format)
    await getattr(provider, send_name)(
        hass,
        entry,
        recipient,
        file_path_or_url,
        file_paths_or_urls=file_paths_or_urls,
        caption=caption,
        buttons=buttons,
        count_requests=count_requests,
        notify=notify,
        disable_ssl=disable_ssl,
        ssl_check_hostname=ssl_check_hostname,
        url_auth_type=url_auth_type,
        url_auth_login=url_auth_login,
        url_auth_password=url_auth_password,
        url_auth_token=url_auth_token,
        message_format=message_format,
    )


async def upload_image_and_send(
    hass: HomeAssistant,
    entry: ConfigEntry,
    recipient: dict[str, Any],
    file_path_or_url: str,
    file_paths_or_urls: list[str] | None = None,
    caption: str | None = None,
    buttons: list[list[dict[str, Any]]] | None = None,
    count_requests: int | None = None,
    notify: bool = True,
    disable_ssl: bool = False,
    ssl_check_hostname: bool = False,
    url_auth_type: str | None = None,
    url_auth_login: str | None = None,
    url_auth_password: str | None = None,
    url_auth_token: str | None = None,
    message_format: str | None = None,
) -> None:
    await _upload_and_send_via_provider(
        hass,
        entry,
        recipient,
        file_path_or_url,
        ensure_name="ensure_can_upload_image",
        send_name="async_upload_image_and_send",
        file_paths_or_urls=file_paths_or_urls,
        caption=caption,
        buttons=buttons,
        count_requests=count_requests,
        notify=notify,
        disable_ssl=disable_ssl,
        ssl_check_hostname=ssl_check_hostname,
        url_auth_type=url_auth_type,
        url_auth_login=url_auth_login,
        url_auth_password=url_auth_password,
        url_auth_token=url_auth_token,
        message_format=message_format,
    )


async def upload_document_and_send(
    hass: HomeAssistant,
    entry: ConfigEntry,
    recipient: dict[str, Any],
    file_path_or_url: str,
    file_paths_or_urls: list[str] | None = None,
    caption: str | None = None,
    buttons: list[list[dict[str, Any]]] | None = None,
    count_requests: int | None = None,
    notify: bool = True,
    disable_ssl: bool = False,
    ssl_check_hostname: bool = False,
    url_auth_type: str | None = None,
    url_auth_login: str | None = None,
    url_auth_password: str | None = None,
    url_auth_token: str | None = None,
    message_format: str | None = None,
) -> None:
    await _upload_and_send_via_provider(
        hass,
        entry,
        recipient,
        file_path_or_url,
        ensure_name="ensure_can_upload_document",
        send_name="async_upload_document_and_send",
        file_paths_or_urls=file_paths_or_urls,
        caption=caption,
        buttons=buttons,
        count_requests=count_requests,
        notify=notify,
        disable_ssl=disable_ssl,
        ssl_check_hostname=ssl_check_hostname,
        url_auth_type=url_auth_type,
        url_auth_login=url_auth_login,
        url_auth_password=url_auth_password,
        url_auth_token=url_auth_token,
        message_format=message_format,
    )


async def upload_video_and_send(
    hass: HomeAssistant,
    entry: ConfigEntry,
    recipient: dict[str, Any],
    file_path_or_url: str,
    file_paths_or_urls: list[str] | None = None,
    caption: str | None = None,
    buttons: list[list[dict[str, Any]]] | None = None,
    count_requests: int | None = None,
    notify: bool = True,
    disable_ssl: bool = False,
    ssl_check_hostname: bool = False,
    url_auth_type: str | None = None,
    url_auth_login: str | None = None,
    url_auth_password: str | None = None,
    url_auth_token: str | None = None,
    message_format: str | None = None,
) -> None:
    await _upload_and_send_via_provider(
        hass,
        entry,
        recipient,
        file_path_or_url,
        ensure_name="ensure_can_upload_video",
        send_name="async_upload_video_and_send",
        file_paths_or_urls=file_paths_or_urls,
        caption=caption,
        buttons=buttons,
        count_requests=count_requests,
        notify=notify,
        disable_ssl=disable_ssl,
        ssl_check_hostname=ssl_check_hostname,
        url_auth_type=url_auth_type,
        url_auth_login=url_auth_login,
        url_auth_password=url_auth_password,
        url_auth_token=url_auth_token,
        message_format=message_format,
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    _LOGGER.debug("async_setup_entry: запись=%s", entry.entry_id)

    subentries = getattr(entry, "subentries", None) or {}
    entities: list[tuple[MaxNotifyEntity, str]] = []
    for subentry_id, subentry in subentries.items():
        if not isinstance(subentry, ConfigSubentry):
            continue
        recipient, recipient_meta = recipient_resolution_from_subentry(
            subentry, hass=hass, entry_id=entry.entry_id
        )
        entity = MaxNotifyEntity(
            hass,
            entry,
            recipient=recipient,
            subentry=subentry,
            recipient_meta=recipient_meta,
        )
        _LOGGER.debug(
            "Добавление сущности notify из чата %s: %s", subentry_id, entity.name
        )
        entities.append((entity, subentry_id))
    if not entities:
        return
    for entity, subentry_id in entities:
        async_add_entities([entity], config_subentry_id=subentry_id)


class MaxNotifyEntity(NotifyEntity):
    """Представление сущности MaxNotify."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        recipient: dict[str, Any],
        subentry: ConfigSubentry,
        recipient_meta: dict[str, Any] | None = None,
    ) -> None:
        self._entry = entry
        self._recipient = recipient
        self.subentry = subentry
        self._recipient_meta = dict(recipient_meta or {})
        self._attr_unique_id = f"{entry.entry_id}_{subentry.subentry_id}"
        # Имя сущности = имя device чата (как telegram_bot notify).
        self._attr_name = None
        self._attr_device_info = recipient_device_info(hass, entry, subentry)
        rid_raw = recipient.get("recipient_id")
        rid: int | None = None
        try:
            rid = int(rid_raw) if rid_raw is not None else None
        except (TypeError, ValueError):
            rid = None
        rtype = "chat" if rid is not None and rid < 0 else "user" if rid else "unknown"
        self._attr_extra_state_attributes = {
            "integration_config_path": f"/config/integrations/integration/{entry.entry_id}",
            "recipient_preview": _recipient_preview(recipient, subentry.title),
            "recipient_id": rid,
            "recipient_type": rtype,
            "resolved_user_id": recipient.get("user_id"),
            "resolved_chat_id": recipient.get("chat_id"),
            "recipient_resolution_source": self._recipient_meta.get("source"),
            "recipient_storage_key": self._recipient_meta.get("storage_key"),
            "stored_recipient_id": self._recipient_meta.get("stored_recipient_id"),
            "subentry_id": self._recipient_meta.get("subentry_id"),
            "subentry_unique_id": self._recipient_meta.get("subentry_unique_id"),
            "subentry_title": self._recipient_meta.get("subentry_title"),
            "subentry_data_raw": self._recipient_meta.get("subentry_data"),
        }

    async def async_send_message(self, message: str, title: str | None = None) -> None:
        provider = get_provider(self._entry)
        provider.ensure_can_send_message(
            self.hass, self._entry, self._recipient, with_buttons=False
        )
        provider.ensure_message_format_allowed(self.hass, self._entry, None)
        await provider.async_entity_send_plain_message(
            self.hass,
            self._entry,
            self._recipient,
            message,
            title,
            notify=True,
        )
