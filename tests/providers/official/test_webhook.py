"""Тесты разбора URL подписок Max WebHook (официальный приём)."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.max_notify.const import (
    CONF_RECEIVE_MODE,
    CONF_WEBHOOK_SECRET,
    RECEIVE_MODE_WEBHOOK,
    WEBHOOK_SECRET_HEADER,
)
from custom_components.max_notify.providers.official.webhook_api import (
    async_handle_inbound_webhook_post,
    extract_webhook_updates_from_payload,
    subscription_urls_from_payload,
)
from custom_components.max_notify.webhook import webhook_entry_can_receive
from custom_components.max_notify.webhook_secret import (
    persist_webhook_secret,
    resolve_secret_for_subscription,
    webhook_secret_is_usable,
    webhook_secrets_match,
)


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ({}, []),
        ({"subscriptions": []}, []),
        (
            {"subscriptions": [{"url": "https://example.com/hook"}]},
            ["https://example.com/hook"],
        ),
        (
            {"subscriptions": [{"webhook_url": "https://a.com/w"}]},
            ["https://a.com/w"],
        ),
        ({"subscriptions": ["https://b.com/x"]}, ["https://b.com/x"]),
        ([{"url": "https://c.com/y"}], ["https://c.com/y"]),
    ],
)
def test_subscription_urls_from_payload(payload, expected):
    assert subscription_urls_from_payload(payload) == expected


@pytest.mark.parametrize(
    ("payload", "expected_count", "expected_type"),
    [
        ({"updates": [{"update_type": "message_created", "message": {}}]}, 1, "message_created"),
        ({"update_type": "message_created", "message": {}}, 1, "message_created"),
        (
            {"message_created": {"message": {"body": {"text": "hello"}}}},
            1,
            "message_created",
        ),
        (
            {"event": {"update_type": "message_callback", "callback": {"payload": "ok"}}},
            1,
            "message_callback",
        ),
    ],
)
def test_extract_webhook_updates_from_payload(payload, expected_count, expected_type):
    updates = extract_webhook_updates_from_payload(payload)
    assert len(updates) == expected_count
    assert updates[0]["update_type"] == expected_type


class TestWebhookEntryCanReceive:
    """webhook_entry_can_receive согласован с требованиями URL у register_webhook."""

    def test_false_when_empty(self, hass, mock_config_entry) -> None:
        with patch(
            "custom_components.max_notify.webhook.get_webhook_url",
            return_value="",
        ):
            assert not webhook_entry_can_receive(hass, mock_config_entry)

    def test_false_when_http_only(self, hass, mock_config_entry) -> None:
        with patch(
            "custom_components.max_notify.webhook.get_webhook_url",
            return_value="http://ha.local:8123/api/max_notify/x",
        ):
            assert not webhook_entry_can_receive(hass, mock_config_entry)

    def test_true_when_https(self, hass, mock_config_entry) -> None:
        with patch(
            "custom_components.max_notify.webhook.get_webhook_url",
            return_value="https://example.com/api/max_notify/test-entry-id",
        ):
            assert webhook_entry_can_receive(hass, mock_config_entry)


def test_webhook_secrets_match_constant_time() -> None:
    assert webhook_secrets_match("abcdefghij", "abcdefghij")
    assert not webhook_secrets_match("abcdefghij", "wrong")
    assert not webhook_secrets_match("abcdefghij", None)


def test_resolve_secret_keeps_existing(mock_config_entry) -> None:
    mock_config_entry.options = {CONF_WEBHOOK_SECRET: "already-long-enough"}
    assert resolve_secret_for_subscription(mock_config_entry) == "already-long-enough"


def test_resolve_secret_generates_when_empty(mock_config_entry) -> None:
    mock_config_entry.options = {CONF_RECEIVE_MODE: RECEIVE_MODE_WEBHOOK}
    secret = resolve_secret_for_subscription(mock_config_entry)
    assert webhook_secret_is_usable(secret)
    assert mock_config_entry.options.get(CONF_WEBHOOK_SECRET) in (None, "")


def test_resolve_secret_generates_when_short(mock_config_entry) -> None:
    mock_config_entry.options = {CONF_WEBHOOK_SECRET: "ab"}
    secret = resolve_secret_for_subscription(mock_config_entry)
    assert webhook_secret_is_usable(secret)
    assert secret != "ab"


def test_persist_writes_new_secret(hass, mock_config_entry) -> None:
    mock_config_entry.options = {CONF_RECEIVE_MODE: RECEIVE_MODE_WEBHOOK}
    hass.config_entries.async_update_entry = MagicMock()
    persist_webhook_secret(hass, mock_config_entry, "abcdefghij")
    hass.config_entries.async_update_entry.assert_called_once()


def test_persist_skips_same_secret(hass, mock_config_entry) -> None:
    mock_config_entry.options = {CONF_WEBHOOK_SECRET: "already-long-enough"}
    hass.config_entries.async_update_entry = MagicMock()
    persist_webhook_secret(hass, mock_config_entry, "already-long-enough")
    hass.config_entries.async_update_entry.assert_not_called()


@pytest.mark.asyncio
async def test_inbound_empty_secret_rejected(hass, mock_config_entry) -> None:
    mock_config_entry.options = {
        CONF_RECEIVE_MODE: RECEIVE_MODE_WEBHOOK,
        CONF_WEBHOOK_SECRET: "",
    }
    request = MagicMock()
    request.headers = {}
    request.json = AsyncMock(
        return_value={"update_type": "message_created", "message": {}}
    )
    with patch(
        "custom_components.max_notify.providers.official.webhook_api.async_process_update",
        new=AsyncMock(),
    ) as process:
        resp = await async_handle_inbound_webhook_post(hass, mock_config_entry, request)
    assert resp.status == 401
    process.assert_not_called()


@pytest.mark.asyncio
async def test_inbound_short_secret_rejected(hass, mock_config_entry) -> None:
    mock_config_entry.options = {
        CONF_RECEIVE_MODE: RECEIVE_MODE_WEBHOOK,
        CONF_WEBHOOK_SECRET: "ab",
    }
    request = MagicMock()
    request.headers = {WEBHOOK_SECRET_HEADER: "ab"}
    resp = await async_handle_inbound_webhook_post(hass, mock_config_entry, request)
    assert resp.status == 401


def test_setup_stores_missing_webhook_secret(hass, mock_config_entry) -> None:
    from custom_components.max_notify import _ensure_webhook_secret_stored

    mock_config_entry.options = {CONF_RECEIVE_MODE: RECEIVE_MODE_WEBHOOK}

    def _update(entry, options):
        entry.options = options

    hass.config_entries.async_update_entry = MagicMock(side_effect=_update)
    _ensure_webhook_secret_stored(hass, mock_config_entry)
    assert webhook_secret_is_usable(mock_config_entry.options[CONF_WEBHOOK_SECRET])
    saved = mock_config_entry.options[CONF_WEBHOOK_SECRET]
    _ensure_webhook_secret_stored(hass, mock_config_entry)
    assert mock_config_entry.options[CONF_WEBHOOK_SECRET] == saved


@pytest.mark.asyncio
async def test_inbound_rejects_wrong_secret(hass, mock_config_entry) -> None:
    mock_config_entry.options = {
        CONF_RECEIVE_MODE: RECEIVE_MODE_WEBHOOK,
        CONF_WEBHOOK_SECRET: "abcdefghij",
    }
    request = MagicMock()
    request.headers = {WEBHOOK_SECRET_HEADER: "zzzzzzzzzz"}
    resp = await async_handle_inbound_webhook_post(hass, mock_config_entry, request)
    assert resp.status == 401


@pytest.mark.asyncio
async def test_inbound_accepts_matching_secret(hass, mock_config_entry) -> None:
    mock_config_entry.options = {
        CONF_RECEIVE_MODE: RECEIVE_MODE_WEBHOOK,
        CONF_WEBHOOK_SECRET: "abcdefghij",
    }
    request = MagicMock()
    request.headers = {WEBHOOK_SECRET_HEADER: "abcdefghij"}
    request.json = AsyncMock(
        return_value={"update_type": "message_created", "message": {}}
    )
    with patch(
        "custom_components.max_notify.providers.official.webhook_api.async_process_update",
        new=AsyncMock(),
    ):
        resp = await async_handle_inbound_webhook_post(hass, mock_config_entry, request)
    assert resp.status == 200
    hass.async_create_task.assert_called()
