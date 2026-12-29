"""Интеграция MaxNotify для Home Assistant."""

from __future__ import annotations

from .log import get_logger
import re
import time

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.typing import ConfigType

from .api import sync_bot_commands_to_max
from .const import (
    CONF_RECEIVE_MODE,
    DOMAIN,
    MINIMUM_HA_VERSION,
    RECEIVE_MODE_LONG_POLLING,
    RECEIVE_MODE_POLLING,
    RECEIVE_MODE_WEBHOOK,
    RECEIVE_MODE_WEBSOCKET,
)
from .device_helpers import (
    async_ensure_integration_device,
    async_migrate_devices_per_subentry,
)
from .media_security import async_schedule_media_security_issues
from .message_state import async_load_integration_store
from .providers.notify_outbound import recipient_dict_from_subentry
from .providers.registry import get_provider
from .services import register_send_message_service
from .updates import start_polling, stop_polling
from .webhook import (
    MaxNotifyWebHookView,
    register_webhook,
    unregister_webhook,
)
from .webhook_secret import (
    generate_webhook_secret,
    persist_webhook_secret,
    stored_webhook_secret,
    webhook_secret_is_usable,
)

_LOGGER = get_logger()

# Только config entry (без YAML). Служба регистрируется в async_setup и при загрузке entry/platform.
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORMS: list[Platform] = [Platform.NOTIFY, Platform.SENSOR]
_ISSUE_UNSUPPORTED_HA_PREFIX = "unsupported_ha_version_"


def _version_key(version: str) -> tuple[int, int, int]:
    """Строка версии HA в сравнимый числовой кортеж."""
    match = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", version or "")
    if not match:
        return (0, 0, 0)
    return (
        int(match.group(1)),
        int(match.group(2)),
        int(match.group(3) or 0),
    )


def _is_ha_version_compatible() -> bool:
    """True, если текущая версия HA Core не ниже MINIMUM_HA_VERSION."""
    return _version_key(HA_VERSION) >= _version_key(MINIMUM_HA_VERSION)


def _ensure_service_registered(hass: HomeAssistant) -> None:
    """Зарегистрировать max_notify.send_message (идемпотентно). Отложенно, чтобы реестр служб был готов."""
    try:
        _LOGGER.debug("Проверка регистрации служб MaxNotify")
        register_send_message_service(hass)
    except Exception as e:
        _LOGGER.exception("Не удалось зарегистрировать max_notify.send_message: %s", e)


async def _async_register_service_once(hass: HomeAssistant) -> None:
    """Отложенная регистрация службы (следующий тик после setup)."""
    _ensure_service_registered(hass)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Инициализация компонента MaxNotify и регистрация send_message.
    По рекомендации HA службы регистрировать в async_setup (см. action-setup)."""
    _ensure_service_registered(hass)
    return True


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Миграция записи: device на каждый recipient-subentry."""
    if entry.version > 1:
        return False
    if entry.minor_version < 3:
        _LOGGER.info(
            "Миграция MaxNotify %s: device на каждый чат (1.%s → 1.3)",
            entry.entry_id,
            entry.minor_version,
        )
        async_migrate_devices_per_subentry(hass, entry)
        hass.config_entries.async_update_entry(entry, minor_version=3)
    return True


def _ensure_webhook_view_registered(hass: HomeAssistant) -> None:
    """Зарегистрировать представление WebHook один раз (идемпотентно)."""
    if getattr(_ensure_webhook_view_registered, "_registered", False):
        return
    hass.http.register_view(MaxNotifyWebHookView())
    _ensure_webhook_view_registered._registered = True


def _ensure_webhook_secret_stored(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Старые записи без секрета: создать и сохранить до приёма запросов."""
    if webhook_secret_is_usable(stored_webhook_secret(entry)):
        return
    persist_webhook_secret(hass, entry, generate_webhook_secret())


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Настроить MaxNotify из записи конфигурации."""
    _LOGGER.debug("async_setup_entry: запись=%s заголовок=%s", entry.entry_id, entry.title)
    issue_id = f"{_ISSUE_UNSUPPORTED_HA_PREFIX}{entry.entry_id}"
    if not _is_ha_version_compatible():
        _LOGGER.error(
            "MaxNotify [%s]: неподдерживаемая версия Home Assistant Core %s; нужна %s или новее.",
            entry.title or entry.entry_id,
            HA_VERSION,
            MINIMUM_HA_VERSION,
        )
        if get_provider(entry).shares_platform_bot_token_pool:
            # На несовместимой HA заранее снять устаревшую подписку Max WebHook.
            try:
                await unregister_webhook(hass, entry)
            except Exception as e:
                _LOGGER.warning(
                    "Не удалось снять WebHook для несовместимой записи %s: %s",
                    entry.entry_id,
                    e,
                )
        ir.async_create_issue(
            hass,
            DOMAIN,
            issue_id,
            breaks_in_ha_version=None,
            is_fixable=False,
            severity=ir.IssueSeverity.ERROR,
            translation_key="unsupported_ha_version_runtime",
            translation_placeholders={
                "entry_title": entry.title or entry.entry_id,
                "minimum_ha_version": MINIMUM_HA_VERSION,
                "current_ha_version": HA_VERSION,
            },
        )
        return False
    ir.async_delete_issue(hass, DOMAIN, issue_id)

    hass.async_create_task(_async_register_service_once(hass))
    if DOMAIN not in hass.data:
        hass.data[DOMAIN] = {}
    async_schedule_media_security_issues(hass)
    await async_load_integration_store(hass)
    # Родительский device + идемпотентный repair раскладки (без дублей на HA 2026.7).
    async_ensure_integration_device(hass, entry)
    async_migrate_devices_per_subentry(hass, entry)
    _hydrate_recipient_ids_from_subentries(hass, entry)
    debouncers = hass.data[DOMAIN]
    entry_id = entry.entry_id
    if entry_id not in debouncers:
        debouncers[entry_id] = Debouncer(
            hass,
            _LOGGER,
            cooldown=0.5,
            immediate=False,
            # Колбэк Debouncer может выполняться в потоке executor — планировщик потокобезопасный.
            function=lambda: hass.add_job(_reload_entry, hass, entry_id),
        )
    # Не копить дубли слушателей при перезагрузках.
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    provider = get_provider(entry)
    t_prep = time.monotonic()
    _LOGGER.debug(
        "async_setup_entry: prepare start entry=%s type=%s",
        entry.entry_id,
        getattr(provider, "integration_type", "?"),
    )
    await provider.async_prepare_entry_for_receive(hass, entry)
    _LOGGER.debug(
        "async_setup_entry: prepare done entry=%s elapsed=%.3fs",
        entry.entry_id,
        time.monotonic() - t_prep,
    )
    if provider.supports_bot_command_registration:
        synced = await sync_bot_commands_to_max(hass, entry)
        if not synced:
            _LOGGER.warning(
                "Не удалось синхронизировать слеш-команды с Max для записи %s",
                entry.entry_id,
            )
    receive_mode = (entry.options or {}).get(CONF_RECEIVE_MODE, "send_only")
    _LOGGER.info(
        "async_setup_entry: приём режим=%s запись=%s",
        receive_mode,
        entry.entry_id,
    )
    # Сначала снять устаревший polling — режим мог смениться между быстрыми перезагрузками.
    stop_polling(hass, entry)

    if receive_mode in (
        RECEIVE_MODE_POLLING,
        RECEIVE_MODE_LONG_POLLING,
        RECEIVE_MODE_WEBSOCKET,
    ):
        start_polling(hass, entry)
    elif receive_mode == RECEIVE_MODE_WEBHOOK:
        _LOGGER.debug(
            "async_setup_entry: регистрация представления WebHook, запись=%s",
            entry.entry_id,
        )
        _ensure_webhook_view_registered(hass)
        _ensure_webhook_secret_stored(hass, entry)
        await register_webhook(hass, entry)

    await hass.config_entries.async_forward_entry_setups(entry, [Platform.NOTIFY])
    try:
        await hass.config_entries.async_forward_entry_setups(entry, [Platform.SENSOR])
    except Exception as e:
        _LOGGER.warning("Не удалось подключить платформу sensor для записи %s: %s", entry.entry_id, e)
    _LOGGER.debug("async_setup_entry: пересылка платформ завершена, запись=%s", entry.entry_id)
    return True


def _hydrate_recipient_ids_from_subentries(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    """Resolve and persist recipient_id for each subentry on startup."""
    subentries = getattr(entry, "subentries", None) or {}
    migrated = 0
    for subentry in subentries.values():
        try:
            recipient = recipient_dict_from_subentry(
                subentry, hass=hass, entry_id=entry.entry_id
            )
            rid_raw = recipient.get("recipient_id")
            if rid_raw is None:
                continue
            rid = int(rid_raw)
            if rid != 0:
                migrated += 1
        except (TypeError, ValueError):
            continue
    if migrated:
        _LOGGER.debug(
            "Восстановление получателей завершено: запись=%s обновлено=%s",
            entry.entry_id,
            migrated,
        )


async def _reload_entry(hass: HomeAssistant, entry_id: str) -> None:
    """Перезагрузить одну запись конфигурации по id."""
    await hass.config_entries.async_reload(entry_id)


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Перезагрузка интеграции при изменении записи или субпунктов (с debounce).
    При добавлении/удалении чата перезагрузка подхватит новые сущности через ~0.5 с.
    """
    _LOGGER.debug("_async_update_listener: запись=%s, планируется перезагрузка", entry.entry_id)
    debouncers = hass.data.get(DOMAIN, {})
    if entry.entry_id in debouncers:
        debouncers[entry.entry_id].async_schedule_call()


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Выгрузить запись конфигурации."""
    _LOGGER.debug("async_unload_entry: запись=%s", entry.entry_id)
    # Остановить polling всегда: entry.options могут уже отражать новый режим.
    stop_polling(hass, entry)
    receive_mode = (entry.options or {}).get(CONF_RECEIVE_MODE, "send_only")
    if receive_mode == RECEIVE_MODE_WEBHOOK:
        await unregister_webhook(hass, entry)
    debouncers = hass.data.get(DOMAIN, {})
    if entry.entry_id in debouncers:
        debouncers[entry.entry_id].async_shutdown()
        del debouncers[entry.entry_id]
    get_provider(entry).clear_runtime_entry_state(hass, entry)
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
