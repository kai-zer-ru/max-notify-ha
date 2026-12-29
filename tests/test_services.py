"""Тесты модуля services (логика сервисов, вспомогательные функции)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from datetime import datetime
from homeassistant.exceptions import ServiceValidationError

from custom_components.max_notify.const import CONF_RECIPIENT_ID


@pytest.mark.asyncio
async def test_delete_message_handler_accepts_multiple_ids(hass, mock_config_entry) -> None:
    from custom_components.max_notify.services import async_delete_message_handler

    hass.bus = MagicMock()
    hass.bus.async_fire = MagicMock()
    hass.config_entries = MagicMock()
    hass.config_entries.async_entries = MagicMock(return_value=[mock_config_entry])
    hass.config_entries.async_get_entry = MagicMock(return_value=mock_config_entry)

    service = SimpleNamespace(
        hass=hass,
        data={"message_ids": ["msg-1", "msg-2"], "config_entry_id": mock_config_entry.entry_id},
    )

    with (
        patch(
            "custom_components.max_notify.services.get_capabilities",
            return_value=SimpleNamespace(supports_delete_message=True),
        ),
        patch(
            "custom_components.max_notify.services.delete_messages",
            new=AsyncMock(return_value=["mid.msg-1", "mid.msg-2"]),
        ) as mock_delete,
    ):
        await async_delete_message_handler(service)

    assert mock_delete.await_count == 1
    assert mock_delete.await_args[0][2] == ["msg-1", "msg-2"]
    assert hass.bus.async_fire.call_count == 2


@pytest.mark.asyncio
async def test_delete_message_handler_accepts_csv_message_id(
    hass, mock_config_entry
) -> None:
    from custom_components.max_notify.services import async_delete_message_handler

    hass.bus = MagicMock()
    hass.bus.async_fire = MagicMock()
    hass.config_entries = MagicMock()
    hass.config_entries.async_entries = MagicMock(return_value=[mock_config_entry])
    hass.config_entries.async_get_entry = MagicMock(return_value=mock_config_entry)

    service = SimpleNamespace(
        hass=hass,
        data={"message_id": "msg-1, msg-2", "config_entry_id": mock_config_entry.entry_id},
    )

    with (
        patch(
            "custom_components.max_notify.services.get_capabilities",
            return_value=SimpleNamespace(supports_delete_message=True),
        ),
        patch(
            "custom_components.max_notify.services.delete_messages",
            new=AsyncMock(return_value=["mid.msg-1", "mid.msg-2"]),
        ) as mock_delete,
    ):
        await async_delete_message_handler(service)

    assert mock_delete.await_count == 1
    assert mock_delete.await_args[0][2] == ["msg-1", "msg-2"]


@pytest.mark.asyncio
async def test_delete_message_handler_accepts_period_and_deletes_found_ids(
    hass, mock_config_entry
) -> None:
    from custom_components.max_notify.services import async_delete_message_handler

    hass.bus = MagicMock()
    hass.bus.async_fire = MagicMock()
    hass.config_entries = MagicMock()
    hass.config_entries.async_entries = MagicMock(return_value=[mock_config_entry])
    hass.config_entries.async_get_entry = MagicMock(return_value=mock_config_entry)

    registry = MagicMock()
    entity_entry = SimpleNamespace(
        config_entry_id=mock_config_entry.entry_id,
        config_subentry_id="sub-1",
        domain="notify",
        platform="max_notify",
    )
    registry.async_get = MagicMock(return_value=entity_entry)
    registry.entities = {"notify.test_chat": entity_entry}
    subentry = SimpleNamespace(data={CONF_RECIPIENT_ID: -100500})
    mock_config_entry.subentries = {"sub-1": subentry}

    service = SimpleNamespace(
        hass=hass,
        data={
            "entity_id": ["notify.test_chat"],
            "from": 1714020000,
            "to": 1714023600,
        },
    )

    with (
        patch("custom_components.max_notify.services.er.async_get", return_value=registry),
        patch(
            "custom_components.max_notify.services.get_capabilities",
            return_value=SimpleNamespace(
                supports_delete_message=True,
                supports_delete_message_by_period=True,
            ),
        ),
        patch(
            "custom_components.max_notify.services.list_message_ids_in_period",
            new=AsyncMock(side_effect=[["mid.1", "mid.2"], []]),
        ) as mock_list,
        patch(
            "custom_components.max_notify.services.delete_messages",
            new=AsyncMock(return_value=["mid.1", "mid.2"]),
        ) as mock_delete,
    ):
        await async_delete_message_handler(service)

    assert mock_list.await_count == 2
    assert mock_delete.await_count == 1
    assert mock_delete.await_args[0][2] == ["mid.1", "mid.2"]


@pytest.mark.asyncio
async def test_delete_message_handler_accepts_date_field(
    hass, mock_config_entry
) -> None:
    from custom_components.max_notify.services import async_delete_message_handler

    hass.bus = MagicMock()
    hass.bus.async_fire = MagicMock()
    hass.config_entries = MagicMock()
    hass.config_entries.async_entries = MagicMock(return_value=[mock_config_entry])
    hass.config_entries.async_get_entry = MagicMock(return_value=mock_config_entry)

    registry = MagicMock()
    entity_entry = SimpleNamespace(
        config_entry_id=mock_config_entry.entry_id,
        config_subentry_id="sub-1",
        domain="notify",
        platform="max_notify",
    )
    registry.async_get = MagicMock(return_value=entity_entry)
    registry.entities = {"notify.test_chat": entity_entry}
    subentry = SimpleNamespace(data={CONF_RECIPIENT_ID: -100500})
    mock_config_entry.subentries = {"sub-1": subentry}

    service = SimpleNamespace(
        hass=hass,
        data={
            "entity_id": ["notify.test_chat"],
            "date": "2026-01-15",
        },
    )

    with (
        patch("custom_components.max_notify.services.er.async_get", return_value=registry),
        patch(
            "custom_components.max_notify.services.get_capabilities",
            return_value=SimpleNamespace(
                supports_delete_message=True,
                supports_delete_message_by_period=True,
            ),
        ),
        patch(
            "custom_components.max_notify.services.list_message_ids_in_period",
            new=AsyncMock(side_effect=[["mid.1", "mid.2"], []]),
        ) as mock_list,
        patch(
            "custom_components.max_notify.services.delete_messages",
            new=AsyncMock(return_value=["mid.1", "mid.2"]),
        ) as mock_delete,
    ):
        await async_delete_message_handler(service)

    assert mock_list.await_count == 2
    assert mock_delete.await_count == 1
    assert mock_delete.await_args[0][2] == ["mid.1", "mid.2"]
    first_call = mock_list.await_args_list[0]
    ts_from, ts_to = first_call.kwargs["ts_from"], first_call.kwargs["ts_to"]
    assert ts_from is not None and ts_to is not None
    assert ts_from < ts_to


@pytest.mark.asyncio
async def test_delete_message_handler_rejects_wrong_config_entry_with_entity(
    hass, mock_config_entry
) -> None:
    """config_entry_id должен совпадать с записью выбранной сущности notify."""
    from custom_components.max_notify.services import async_delete_message_handler

    mock_config_entry.entry_id = "entry-correct"
    wrong_entry = MagicMock()
    wrong_entry.entry_id = "entry-wrong"
    wrong_entry.domain = mock_config_entry.domain

    hass.config_entries = MagicMock()
    hass.config_entries.async_get_entry = MagicMock(
        side_effect=lambda eid: wrong_entry if eid == "entry-wrong" else mock_config_entry
    )

    registry = MagicMock()
    entity_entry = SimpleNamespace(
        config_entry_id="entry-correct",
        config_subentry_id="sub-1",
        domain="notify",
        platform="max_notify",
    )
    registry.async_get = MagicMock(return_value=entity_entry)
    registry.entities = {"notify.test_chat": entity_entry}

    service = SimpleNamespace(
        hass=hass,
        data={
            "entity_id": ["notify.test_chat"],
            "config_entry_id": "entry-wrong",
            "from": 1714020000,
            "to": 1714023600,
        },
    )

    with patch("custom_components.max_notify.services.er.async_get", return_value=registry):
        with pytest.raises(ServiceValidationError) as exc:
            await async_delete_message_handler(service)
    assert exc.value.translation_key == "config_entry_entity_mismatch"


@pytest.mark.asyncio
async def test_delete_message_handler_requires_mode_not_entity_only(
    hass, mock_config_entry
) -> None:
    from custom_components.max_notify.services import async_delete_message_handler

    hass.config_entries = MagicMock()
    service = SimpleNamespace(
        hass=hass,
        data={
            "entity_id": ["notify.test_chat"],
            "config_entry_id": mock_config_entry.entry_id,
        },
    )
    with pytest.raises(ServiceValidationError) as exc:
        await async_delete_message_handler(service)
    assert exc.value.translation_key == "delete_requires_id_date_or_period"


@pytest.mark.asyncio
async def test_delete_message_handler_rejects_from_without_to(
    hass, mock_config_entry
) -> None:
    from custom_components.max_notify.services import async_delete_message_handler

    hass.config_entries = MagicMock()
    service = SimpleNamespace(
        hass=hass,
        data={
            "entity_id": ["notify.test_chat"],
            "from": "2026-01-01",
            "config_entry_id": mock_config_entry.entry_id,
        },
    )
    with pytest.raises(ServiceValidationError) as exc:
        await async_delete_message_handler(service)
    assert exc.value.translation_key == "delete_from_to_both_required"


@pytest.mark.asyncio
async def test_delete_message_handler_allows_incomplete_from_to_with_message_id(
    hass, mock_config_entry
) -> None:
    from custom_components.max_notify.services import async_delete_message_handler

    hass.bus = MagicMock()
    hass.bus.async_fire = MagicMock()
    hass.config_entries = MagicMock()
    hass.config_entries.async_entries = MagicMock(return_value=[mock_config_entry])
    hass.config_entries.async_get_entry = MagicMock(return_value=mock_config_entry)

    service = SimpleNamespace(
        hass=hass,
        data={
            "message_id": "mid-x",
            "from": "2026-01-01",
            "config_entry_id": mock_config_entry.entry_id,
        },
    )

    with (
        patch(
            "custom_components.max_notify.services.get_capabilities",
            return_value=SimpleNamespace(supports_delete_message=True),
        ),
        patch(
            "custom_components.max_notify.services.delete_messages",
            new=AsyncMock(return_value=["mid.mid-x"]),
        ) as mock_delete,
    ):
        await async_delete_message_handler(service)

    assert mock_delete.await_count == 1


@pytest.mark.asyncio
async def test_delete_last_outgoing_message_handler(hass, mock_config_entry) -> None:
    from custom_components.max_notify.services import (
        async_delete_last_outgoing_message_handler,
    )

    hass.config_entries = MagicMock()
    hass.config_entries.async_get_entry = MagicMock(return_value=mock_config_entry)
    hass.config_entries.async_entries = MagicMock(return_value=[mock_config_entry])

    registry = MagicMock()
    entity_entry = SimpleNamespace(
        config_entry_id=mock_config_entry.entry_id,
        config_subentry_id="sub-1",
        domain="notify",
        platform="max_notify",
    )
    registry.async_get = MagicMock(return_value=entity_entry)
    subentry = SimpleNamespace(data={CONF_RECIPIENT_ID: -100500})
    mock_config_entry.subentries = {"sub-1": subentry}

    service = SimpleNamespace(
        hass=hass,
        data={"entity_id": ["notify.test_chat"], "scan_count": 25},
    )

    with (
        patch("custom_components.max_notify.services.er.async_get", return_value=registry),
        patch(
            "custom_components.max_notify.services.delete_last_outgoing_message",
            new=AsyncMock(return_value=True),
        ) as mock_delete_last,
    ):
        await async_delete_last_outgoing_message_handler(service)

    mock_delete_last.assert_awaited_once()
    assert mock_delete_last.await_args.kwargs["scan_count"] == 25


def test_services_helpers_importable() -> None:
    from custom_components.max_notify.services import _resolve_entity_ids

    assert callable(_resolve_entity_ids)


def test_resolve_entity_ids_accepts_legacy_entity_id(hass, mock_config_entry) -> None:
    from custom_components.max_notify.services import _resolve_entity_ids

    hass.config_entries = MagicMock()
    hass.config_entries.async_entries = MagicMock(return_value=[mock_config_entry])
    hass.config_entries.async_get_entry = MagicMock(return_value=mock_config_entry)

    subentry = SimpleNamespace(
        data={CONF_RECIPIENT_ID: 72936537541960},
        unique_id="user_72936537541960",
    )
    mock_config_entry.subentries = {"sub-1": subentry}

    current_entity = SimpleNamespace(
        entity_id="notify.max_notify_user_72936537541960",
        domain="notify",
        platform="max_notify",
        config_entry_id=mock_config_entry.entry_id,
        config_subentry_id="sub-1",
    )
    registry = SimpleNamespace(
        async_get=MagicMock(return_value=None),
        entities={current_entity.entity_id: current_entity},
    )
    with patch("custom_components.max_notify.services.er.async_get", return_value=registry):
        resolved = _resolve_entity_ids(
            hass,
            entity_ids=["notify.max_notify_notify_a161_ru_user_72936537541960"],
        )
    assert resolved == ["notify.max_notify_user_72936537541960"]


def test_resolve_entity_ids_accepts_legacy_user_suffix_for_group(hass, mock_config_entry) -> None:
    from custom_components.max_notify.services import _resolve_entity_ids

    hass.config_entries = MagicMock()
    hass.config_entries.async_entries = MagicMock(return_value=[mock_config_entry])
    hass.config_entries.async_get_entry = MagicMock(return_value=mock_config_entry)

    subentry = SimpleNamespace(
        data={CONF_RECIPIENT_ID: -72936537541960},
        unique_id="chat_-72936537541960",
    )
    mock_config_entry.subentries = {"sub-1": subentry}

    current_entity = SimpleNamespace(
        entity_id="notify.max_notify_chat_72936537541960",
        domain="notify",
        platform="max_notify",
        config_entry_id=mock_config_entry.entry_id,
        config_subentry_id="sub-1",
    )
    registry = SimpleNamespace(
        async_get=MagicMock(return_value=None),
        entities={current_entity.entity_id: current_entity},
    )
    with patch("custom_components.max_notify.services.er.async_get", return_value=registry):
        resolved = _resolve_entity_ids(
            hass,
            entity_ids=["notify.max_notify_notify_a161_ru_user_72936537541960"],
        )
    assert resolved == ["notify.max_notify_chat_72936537541960"]


def test_resolve_entity_ids_filters_by_recipient_id(hass, mock_config_entry) -> None:
    """config_entry_id без entity_id: выбор одного чата по recipient_id (событие max_notify_received)."""
    from custom_components.max_notify.services import _resolve_entity_ids

    hass.config_entries = MagicMock()
    hass.config_entries.async_entries = MagicMock(return_value=[mock_config_entry])
    hass.config_entries.async_get_entry = MagicMock(return_value=mock_config_entry)

    mock_config_entry.subentries = {
        "sub-a": SimpleNamespace(
            data={CONF_RECIPIENT_ID: 111},
            unique_id="user_111",
        ),
        "sub-b": SimpleNamespace(
            data={CONF_RECIPIENT_ID: 222},
            unique_id="user_222",
        ),
    }
    ent_a = SimpleNamespace(
        entity_id="notify.max_a",
        domain="notify",
        platform="max_notify",
        config_entry_id=mock_config_entry.entry_id,
        config_subentry_id="sub-a",
    )
    ent_b = SimpleNamespace(
        entity_id="notify.max_b",
        domain="notify",
        platform="max_notify",
        config_entry_id=mock_config_entry.entry_id,
        config_subentry_id="sub-b",
    )
    by_eid = {"notify.max_a": ent_a, "notify.max_b": ent_b}
    registry = MagicMock()
    registry.entities = {"notify.max_a": ent_a, "notify.max_b": ent_b}
    registry.async_get = MagicMock(side_effect=lambda eid: by_eid.get(eid))

    with patch("custom_components.max_notify.services.er.async_get", return_value=registry):
        resolved = _resolve_entity_ids(
            hass,
            config_entry_id=mock_config_entry.entry_id,
            recipient_id=111,
        )
    assert resolved == ["notify.max_a"]


def test_coerce_service_datetime_to_unix_normalizes_to_milliseconds() -> None:
    from custom_components.max_notify.services import _coerce_service_datetime_to_unix

    assert (
        _coerce_service_datetime_to_unix(
            1714020000, field_name="from", is_to_bound=False
        )
        == 1714020000000
    )
    assert (
        _coerce_service_datetime_to_unix(
            1714020000000, field_name="from", is_to_bound=False
        )
        == 1714020000000
    )
    expected_ms = int(datetime.fromisoformat("2026-04-25T00:00:00+08:00").timestamp() * 1000)
    assert (
        _coerce_service_datetime_to_unix(
            "2026-04-25T00:00:00+08:00", field_name="from", is_to_bound=False
        )
        == expected_ms
    )


def test_resolve_delete_period_swaps_reversed_bounds() -> None:
    from custom_components.max_notify.services import _resolve_delete_period

    ts_from, ts_to = _resolve_delete_period(
        {"from": 1714023600, "to": 1714020000}
    )
    assert ts_from == 1714020000000
    assert ts_to == 1714023600000


def test_resolve_delete_period_date_only_sets_day_bounds() -> None:
    from custom_components.max_notify.services import _local_tz, _resolve_delete_period

    ts_from, ts_to = _resolve_delete_period(
        {"from": "2026-04-21", "to": "2026-04-22"}
    )
    local_tz = _local_tz()
    expected_from = int(
        datetime(2026, 4, 21, 0, 0, 0, tzinfo=local_tz).timestamp() * 1000
    )
    expected_to = int(
        datetime(2026, 4, 22, 23, 59, 59, tzinfo=local_tz).timestamp() * 1000
    )
    assert ts_from == expected_from
    assert ts_to == expected_to


@pytest.mark.asyncio
async def test_send_photo_always_materializes_url_before_send(
    hass, mock_config_entry
) -> None:
    """URL всегда скачивается во временный файл, даже для одного получателя."""
    from custom_components.max_notify.services import _send_photo

    mock_config_entry.subentries = {
        "sub-1": SimpleNamespace(data={CONF_RECIPIENT_ID: 111}),
        "sub-2": SimpleNamespace(data={CONF_RECIPIENT_ID: 222}),
    }
    hass.config_entries = MagicMock()
    hass.config_entries.async_get_entry = MagicMock(return_value=mock_config_entry)

    ent1 = SimpleNamespace(
        config_entry_id=mock_config_entry.entry_id,
        config_subentry_id="sub-1",
    )
    ent2 = SimpleNamespace(
        config_entry_id=mock_config_entry.entry_id,
        config_subentry_id="sub-2",
    )
    reg = MagicMock()
    reg.async_get = MagicMock(side_effect=lambda eid: {"n1": ent1, "n2": ent2}[eid])

    local_path = "/tmp/max_notify_cached.jpg"
    hass.async_add_executor_job = AsyncMock(side_effect=lambda func, *args: func(*args))
    with (
        patch(
            "custom_components.max_notify.services._resolve_entity_ids",
            return_value=["n1", "n2"],
        ),
        patch(
            "custom_components.max_notify.services.er.async_get",
            return_value=reg,
        ),
        patch(
            "custom_components.max_notify.services.get_capabilities",
            return_value=SimpleNamespace(
                supports_send_photo=True,
                supports_inline_keyboard=True,
            ),
        ),
        patch(
            "custom_components.max_notify.services.resolve_service_inline_keyboard",
            return_value=None,
        ),
        patch(
            "custom_components.max_notify.services.async_materialize_remote_file_sources",
            new=AsyncMock(return_value=([local_path], [local_path])),
        ) as mock_materialize,
        patch(
            "custom_components.max_notify.services.upload_image_and_send",
            new=AsyncMock(),
        ) as mock_upload,
        patch(
            "custom_components.max_notify.services.cleanup_temp_file_paths",
        ) as mock_cleanup,
        patch(
            "custom_components.max_notify.services.recipient_dict_from_subentry",
            side_effect=lambda sub, **_kw: {"user_id": sub.data[CONF_RECIPIENT_ID]},
        ),
    ):
        await _send_photo(
            hass,
            {
                "file": "https://example.com/photo.jpg",
                "entity_id": ["n1", "n2"],
            },
        )

    mock_materialize.assert_awaited_once()
    assert mock_materialize.await_args.kwargs["media_kind"] == "image"
    assert "enabled" not in mock_materialize.await_args.kwargs
    assert mock_upload.await_count == 2
    for call in mock_upload.await_args_list:
        assert call.args[3] == local_path
        assert call.kwargs["file_paths_or_urls"] == [local_path]
    hass.async_add_executor_job.assert_awaited_once_with(mock_cleanup, [local_path])
    mock_cleanup.assert_called_once_with([local_path])


def test_sanitize_service_data_redacts_url_password() -> None:
    from custom_components.max_notify.const import CONF_URL_AUTH_PASSWORD
    from custom_components.max_notify.services import _sanitize_service_data_for_log

    out = _sanitize_service_data_for_log(
        {
            "file": "https://cam:s3cret@192.168.1.10/snap.jpg?token=qsecret",
            CONF_URL_AUTH_PASSWORD: "hunter2",
            "message": "ok",
        }
    )
    assert "s3cret" not in str(out)
    assert "hunter2" not in str(out)
    assert "qsecret" not in str(out)
    assert out["file"] == "https://192.168.1.10/snap.jpg?token=%2A%2A%2A"
    assert out[CONF_URL_AUTH_PASSWORD] == "***"
    assert out["message"] == "ok"


def test_normalize_url_auth_keeps_password_spaces() -> None:
    from custom_components.max_notify.const import (
        CONF_URL_AUTH_LOGIN,
        CONF_URL_AUTH_PASSWORD,
        CONF_URL_AUTH_TOKEN,
        CONF_URL_AUTH_TYPE,
    )
    from custom_components.max_notify.services import _normalize_url_auth_data

    auth_type, login, password, token = _normalize_url_auth_data(
        {
            CONF_URL_AUTH_TYPE: "basic",
            CONF_URL_AUTH_LOGIN: "cam",
            CONF_URL_AUTH_PASSWORD: " pass with space ",
        },
        "https://example.com/a.jpg",
    )
    assert auth_type == "basic"
    assert login == "cam"
    assert password == " pass with space "

    _, _, _, token = _normalize_url_auth_data(
        {
            CONF_URL_AUTH_TYPE: "bearer",
            CONF_URL_AUTH_TOKEN: " tok ",
        },
        "https://example.com/a.jpg",
    )
    assert token == " tok "


@pytest.mark.asyncio
async def test_send_message_keyboard_on_without_buttons_sends_plain(
    hass, mock_config_entry
) -> None:
    from custom_components.max_notify.services import async_send_message_handler

    mock_config_entry.options = {}
    hass.config_entries = MagicMock()
    hass.config_entries.async_get_entry = MagicMock(return_value=mock_config_entry)
    subentry = SimpleNamespace(data={CONF_RECIPIENT_ID: 111})
    mock_config_entry.subentries = {"sub-1": subentry}
    entity_entry = SimpleNamespace(
        config_entry_id=mock_config_entry.entry_id,
        config_subentry_id="sub-1",
    )
    registry = MagicMock()
    registry.async_get = MagicMock(return_value=entity_entry)
    service = SimpleNamespace(
        hass=hass,
        data={
            "message": "hello",
            "entity_id": ["notify.max_notify_user_111"],
            "send_keyboard": True,
        },
    )

    with (
        patch(
            "custom_components.max_notify.services._resolve_entity_ids",
            return_value=["notify.max_notify_user_111"],
        ),
        patch(
            "custom_components.max_notify.services.er.async_get",
            return_value=registry,
        ),
        patch(
            "custom_components.max_notify.services.send_message",
            new=AsyncMock(),
        ) as mock_send,
        patch(
            "custom_components.max_notify.services.recipient_dict_from_subentry",
            return_value={"recipient_id": 111},
        ),
    ):
        await async_send_message_handler(service)

    mock_send.assert_awaited_once()
    assert mock_send.await_args.kwargs["buttons"] is None


@pytest.mark.asyncio
async def test_edit_message_empty_buttons_without_saved_keyboard_removes_buttons(
    hass, mock_config_entry
) -> None:
    from custom_components.max_notify.services import async_edit_message_handler

    mock_config_entry.options = {}
    hass.bus = MagicMock()
    hass.config_entries = MagicMock()
    hass.config_entries.async_get_entry = MagicMock(return_value=mock_config_entry)
    hass.config_entries.async_entries = MagicMock(return_value=[mock_config_entry])
    service = SimpleNamespace(
        hass=hass,
        data={
            "message_id": "msg-1",
            "text": "hello",
            "config_entry_id": mock_config_entry.entry_id,
            "send_keyboard": True,
            "buttons": {},
        },
    )

    with (
        patch(
            "custom_components.max_notify.services.get_capabilities",
            return_value=SimpleNamespace(
                supports_edit_message=True,
                supports_inline_keyboard=True,
            ),
        ),
        patch(
            "custom_components.max_notify.services.edit_message",
            new=AsyncMock(return_value=True),
        ) as mock_edit,
        patch(
            "custom_components.max_notify.services._resolve_entity_ids",
            return_value=[],
        ),
        patch(
            "custom_components.max_notify.services.er.async_get",
            return_value=MagicMock(),
        ),
    ):
        await async_edit_message_handler(service)

    mock_edit.assert_awaited_once()
    assert mock_edit.await_args.kwargs["buttons"] is None
    assert mock_edit.await_args.kwargs["remove_buttons"] is True


@pytest.mark.asyncio
async def test_edit_message_empty_buttons_uses_saved_keyboard(
    hass, mock_config_entry
) -> None:
    from custom_components.max_notify.services import async_edit_message_handler

    saved = [[{"type": "callback", "text": "Ok", "payload": "ok"}]]
    mock_config_entry.options = {"buttons": saved}
    hass.bus = MagicMock()
    hass.config_entries = MagicMock()
    hass.config_entries.async_get_entry = MagicMock(return_value=mock_config_entry)
    hass.config_entries.async_entries = MagicMock(return_value=[mock_config_entry])
    service = SimpleNamespace(
        hass=hass,
        data={
            "message_id": "msg-1",
            "text": "hello",
            "config_entry_id": mock_config_entry.entry_id,
            "send_keyboard": True,
            "buttons": {},
        },
    )

    with (
        patch(
            "custom_components.max_notify.services.get_capabilities",
            return_value=SimpleNamespace(
                supports_edit_message=True,
                supports_inline_keyboard=True,
            ),
        ),
        patch(
            "custom_components.max_notify.services.edit_message",
            new=AsyncMock(return_value=True),
        ) as mock_edit,
        patch(
            "custom_components.max_notify.services._resolve_entity_ids",
            return_value=[],
        ),
        patch(
            "custom_components.max_notify.services.er.async_get",
            return_value=MagicMock(),
        ),
    ):
        await async_edit_message_handler(service)

    mock_edit.assert_awaited_once()
    assert mock_edit.await_args.kwargs["buttons"] == saved
    assert mock_edit.await_args.kwargs["remove_buttons"] is False
