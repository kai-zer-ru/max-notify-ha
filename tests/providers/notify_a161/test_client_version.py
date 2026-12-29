"""Версия клиента a161: МАЖОР.МИНОР без патча, загрузка один раз при настройке."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from custom_components.max_notify.const import DOMAIN
from custom_components.max_notify.providers.notify_a161.client_version import (
    a161_request_headers,
    async_load_client_version,
    client_major_minor_version,
    major_minor_version,
)
from custom_components.max_notify.providers.notify_a161.const import (
    A161_CLIENT_VERSION_HEADER,
)


def test_major_minor_strips_patch_and_prerelease() -> None:
    assert major_minor_version("2.3.0-beta3") == "2.3"
    assert major_minor_version("2.3.0") == "2.3"
    assert major_minor_version("2.3") == "2.3"
    assert major_minor_version("10.11.12+local") == "10.11"
    assert major_minor_version("v1.2.3") == "1.2"
    assert major_minor_version("") == "0.0"
    assert major_minor_version("nope") == "0.0"


@pytest.mark.asyncio
async def test_load_reads_integration_once_and_matches_manifest(hass) -> None:
    import json
    from pathlib import Path

    manifest = Path("custom_components/max_notify/manifest.json")
    raw = json.loads(manifest.read_text(encoding="utf-8"))["version"]
    loader = AsyncMock(return_value=SimpleNamespace(version=raw))
    with patch(
        "custom_components.max_notify.providers.notify_a161.client_version.async_get_integration",
        new=loader,
    ):
        first = await async_load_client_version(hass)
        second = await async_load_client_version(hass)
    assert first == second == major_minor_version(str(raw))
    assert loader.await_count == 1
    loader.assert_awaited_with(hass, DOMAIN)
    assert client_major_minor_version(hass) == first


@pytest.mark.asyncio
async def test_load_failure_falls_back_to_unknown(hass) -> None:
    with patch(
        "custom_components.max_notify.providers.notify_a161.client_version.async_get_integration",
        new=AsyncMock(side_effect=RuntimeError("boom")),
    ):
        assert await async_load_client_version(hass) == "0.0"


def test_version_before_setup_is_unknown(hass) -> None:
    assert client_major_minor_version(hass) == "0.0"
    assert client_major_minor_version(None) == "0.0"


def test_a161_request_headers_include_client_version(hass) -> None:
    hass.data[f"{DOMAIN}_client_major_minor"] = "2.4"
    headers = a161_request_headers(hass, "tok")
    assert headers["Authorization"] == "tok"
    assert headers[A161_CLIENT_VERSION_HEADER] == "2.4"
    merged = a161_request_headers(hass, "tok", {"Content-Type": "application/json"})
    assert merged["Content-Type"] == "application/json"


def test_websocket_connect_sends_client_version(hass) -> None:
    from custom_components.max_notify.providers.notify_a161.remote_capabilities import (
        default_remote_capabilities,
    )
    from custom_components.max_notify.providers.notify_a161.websocket import (
        build_websocket_connect_kwargs,
    )

    hass.data[f"{DOMAIN}_client_major_minor"] = "2.4"
    kwargs = build_websocket_connect_kwargs("tok", default_remote_capabilities(), hass)
    headers = kwargs["headers"]
    assert headers["Authorization"] == "tok"
    assert headers[A161_CLIENT_VERSION_HEADER] == "2.4"
