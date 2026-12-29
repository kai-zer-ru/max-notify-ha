"""Версия клиента MaxNotify в запросах к notify.a161.ru (МАЖОР.МИНОР)."""

from __future__ import annotations

import re

from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from ...const import DOMAIN
from .const import A161_CLIENT_VERSION_HEADER

_MAJOR_MINOR = re.compile(r"^v?(\d+)\.(\d+)")
_VERSION_KEY = f"{DOMAIN}_client_major_minor"
_UNKNOWN_VERSION = "0.0"


def major_minor_version(version: str) -> str:
    """``2.3.0-beta3`` → ``2.3``; без патча и суффикса."""
    match = _MAJOR_MINOR.match((version or "").strip())
    if not match:
        return _UNKNOWN_VERSION
    return f"{match.group(1)}.{match.group(2)}"


async def async_load_client_version(hass: HomeAssistant) -> str:
    """Один раз при настройке взять версию из загрузчика HA, без чтения файла в цикле событий."""
    cached = hass.data.get(_VERSION_KEY)
    if isinstance(cached, str) and cached:
        return cached
    try:
        integration = await async_get_integration(hass, DOMAIN)
        version = major_minor_version(str(integration.version or ""))
    except Exception:
        version = _UNKNOWN_VERSION
    hass.data[_VERSION_KEY] = version
    return version


def client_major_minor_version(hass: HomeAssistant | None) -> str:
    """Версия, загруженная при настройке; до загрузки — ``0.0``."""
    data = getattr(hass, "data", None)
    cached = data.get(_VERSION_KEY) if isinstance(data, dict) else None
    if isinstance(cached, str) and cached:
        return cached
    return _UNKNOWN_VERSION


def a161_request_headers(
    hass: HomeAssistant | None,
    token: str,
    extra: dict[str, str] | None = None,
) -> dict[str, str]:
    """Authorization + версия клиента; extra поверх (Content-Type и т.п.)."""
    headers = {
        "Authorization": token,
        A161_CLIENT_VERSION_HEADER: client_major_minor_version(hass),
    }
    if extra:
        headers.update(extra)
    return headers
