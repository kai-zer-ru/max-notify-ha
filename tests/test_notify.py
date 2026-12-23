"""Тесты модуля notify."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest
from homeassistant.exceptions import ServiceValidationError

from custom_components.max_notify.const import (
    CONF_INTEGRATION_TYPE,
    CONF_RECIPIENT_ID,
    INTEGRATION_TYPE_NOTIFY_A161,
)
from custom_components.max_notify.notify import (
    MaxNotifyEntity,
    _recipient_preview,
    delete_last_outgoing_message,
    delete_message,
    delete_messages,
    edit_message,
    list_message_ids_in_period,
    recipient_dict_from_subentry,
    send_message,
    send_plain_message,
    upload_document_and_send,
    upload_image_and_send,
)
from custom_components.max_notify.message_state import set_stored_recipient_id
from custom_components.max_notify.providers.notify_outbound import (
    _extract_message_id_from_messages_item,
    _extract_message_id_from_response,
    _extract_url_auth_source,
    _message_id_candidates,
    _normalize_buttons_for_api,
    entity_send_plain_message,
)


class TestRecipientPreview:
    """Краткая подпись получателя для атрибута recipient_preview."""

    def test_user_from_recipient_id(self) -> None:
        assert _recipient_preview({"recipient_id": 123}, "ignored") == "User 123"

    def test_chat_from_recipient_id(self) -> None:
        assert _recipient_preview({"recipient_id": -456}, "ignored") == "Chat -456"

    def test_fallback_user_id(self) -> None:
        assert _recipient_preview({"user_id": 99}, "t") == "User 99"

    def test_fallback_chat_id(self) -> None:
        assert _recipient_preview({"chat_id": -1}, "t") == "Chat -1"

    def test_fallback_subentry_title(self) -> None:
        assert _recipient_preview({}, "  My title  ") == "My title"

    def test_unresolved(self) -> None:
        assert _recipient_preview({}, None) == "Unresolved"
        assert _recipient_preview({}, "") == "Unresolved"
        assert _recipient_preview({}, "   ") == "Unresolved"


class TestNormalizeButtonsForApi:
    """Тесты _normalize_buttons_for_api."""

    def test_empty_input(self) -> None:
        assert _normalize_buttons_for_api([]) == []

    def test_converts_to_api_format(self) -> None:
        buttons = [
            [{"type": "callback", "text": "A", "payload": "a"}],
            [{"type": "message", "text": "B"}],
        ]
        result = _normalize_buttons_for_api(buttons)
        assert len(result) == 2
        assert result[0][0] == {"type": "callback", "text": "A", "payload": "a"}
        assert result[1][0] == {"type": "message", "text": "B"}

    def test_skips_invalid_dict(self) -> None:
        buttons = [[{"type": "callback", "text": "X"}, "not-a-dict"]]
        result = _normalize_buttons_for_api(buttons)
        assert len(result) == 1
        assert len(result[0]) == 1

    def test_adds_payload_only_for_callback(self) -> None:
        buttons = [[{"type": "message", "text": "M", "payload": "p"}]]
        result = _normalize_buttons_for_api(buttons)
        assert "payload" not in result[0][0]

    def test_link_with_https(self) -> None:
        buttons = [[{"type": "link", "text": "Open", "url": "https://example.com/path"}]]
        result = _normalize_buttons_for_api(buttons)
        assert result[0][0] == {
            "type": "link",
            "text": "Open",
            "url": "https://example.com/path",
        }

    def test_link_http_allowed(self) -> None:
        buttons = [[{"type": "link", "text": "H", "url": "http://a.example/"}]]
        result = _normalize_buttons_for_api(buttons)
        assert result[0][0]["url"] == "http://a.example/"

    def test_link_non_http_raises(self) -> None:
        buttons = [[{"type": "link", "text": "Bad", "url": "homeassistant://hassio/ingress"}]]
        with pytest.raises(ServiceValidationError) as exc:
            _normalize_buttons_for_api(buttons)
        assert exc.value.translation_key == "link_button_url_http_https_only"


class TestExtractMessageIdFromResponse:
    """Тесты _extract_message_id_from_response."""

    def test_from_message_id(self) -> None:
        body = '{"message_id":"mid.abc123"}'
        assert _extract_message_id_from_response(body) == "abc123"

    def test_from_message_body_mid(self) -> None:
        body = '{"message":{"body":{"mid":"mid.ffffbf7771c43fbd"}}}'
        assert _extract_message_id_from_response(body) == "ffffbf7771c43fbd"

    def test_from_result_message_body_mid(self) -> None:
        body = '{"result":{"message":{"body":{"mid":"mid.xyz987"}}}}'
        assert _extract_message_id_from_response(body) == "xyz987"


class TestExtractMessageIdFromMessagesItem:
    """Тесты извлечения ID из элементов messages[] (GET /messages)."""

    def test_from_top_level_body_mid(self) -> None:
        item = {"body": {"mid": "mid.ffffbd6ce8b257bd019dbd45ca355188"}}
        assert (
            _extract_message_id_from_messages_item(item)
            == "ffffbd6ce8b257bd019dbd45ca355188"
        )


class TestExtractUrlAuthSource:
    """Тесты URL user:pass@host и явных url_auth_login/password."""

    def test_uses_basic_auth_from_url(self) -> None:
        url, user, password = _extract_url_auth_source(
            "http://admin:12345678@192.168.2.253/cgi-bin/snapshot.cgi?channel=1",
            auth_login=None,
            auth_password=None,
        )
        assert url == "http://192.168.2.253/cgi-bin/snapshot.cgi?channel=1"
        assert user == "admin"
        assert password == "12345678"


class TestMessageIdCandidates:
    """Тесты запасных кандидатов message_id."""

    def test_mid_prefixed(self) -> None:
        assert _message_id_candidates("mid.abc") == "mid.abc"

    def test_without_prefix(self) -> None:
        assert _message_id_candidates("abc") == "mid.abc"

    def test_empty(self) -> None:
        assert _message_id_candidates("   ") is None


class TestRecipientDictFromSubentry:
    """Тесты recipient_dict_from_subentry (пустой data + unique_id)."""

    def test_uses_recipient_id_when_present(self) -> None:
        sub = MagicMock()
        sub.data = {CONF_RECIPIENT_ID: 3391555}
        sub.unique_id = "user_3391555"
        assert recipient_dict_from_subentry(sub) == {
            CONF_RECIPIENT_ID: 3391555,
            "user_id": 3391555,
        }

    def test_fills_from_user_unique_id(self) -> None:
        sub = MagicMock()
        sub.data = {}
        sub.unique_id = "user_3391555"
        assert recipient_dict_from_subentry(sub) == {
            CONF_RECIPIENT_ID: 3391555,
            "user_id": 3391555,
        }

    def test_fills_from_chat_unique_id(self) -> None:
        sub = MagicMock()
        sub.data = {}
        sub.unique_id = "chat_-73199518591043"
        assert recipient_dict_from_subentry(sub) == {
            CONF_RECIPIENT_ID: -73199518591043,
            "chat_id": -73199518591043,
        }

    def test_fills_from_legacy_prefixed_user_unique_id(self) -> None:
        sub = MagicMock()
        sub.data = {}
        sub.unique_id = "notify_a161_ru_user_72936537541960"
        assert recipient_dict_from_subentry(sub) == {
            CONF_RECIPIENT_ID: 72936537541960,
            "user_id": 72936537541960,
        }

    def test_fills_from_legacy_prefixed_chat_unique_id_without_minus(self) -> None:
        sub = MagicMock()
        sub.data = {}
        sub.unique_id = "polling_2_chat_7371606622"
        assert recipient_dict_from_subentry(sub) == {
            CONF_RECIPIENT_ID: -7371606622,
            "chat_id": -7371606622,
        }

    def test_fills_from_subentry_title_when_unique_id_is_unknown(self) -> None:
        sub = MagicMock()
        sub.data = {}
        sub.unique_id = "legacy_unknown_pattern"
        sub.title = "Chat -7371606622"
        assert recipient_dict_from_subentry(sub) == {
            CONF_RECIPIENT_ID: -7371606622,
            "chat_id": -7371606622,
        }

    def test_empty_without_unique_id(self) -> None:
        sub = MagicMock()
        sub.data = {}
        sub.unique_id = None
        assert recipient_dict_from_subentry(sub) == {}

    def test_uses_stored_recipient_id_when_data_and_unique_are_invalid(self, hass) -> None:
        sub = MagicMock()
        sub.data = {}
        sub.unique_id = "legacy_unknown_pattern"
        sub.title = "Unknown"
        sub.subentry_id = "sub-legacy-1"
        set_stored_recipient_id(hass, "entry-1", "sub-legacy-1", -7371606622)
        assert recipient_dict_from_subentry(
            sub, hass=hass, entry_id="entry-1"
        ) == {
            CONF_RECIPIENT_ID: -7371606622,
            "chat_id": -7371606622,
        }

    def test_stores_recipient_id_when_resolved_from_unique_id(self, hass) -> None:
        sub = MagicMock()
        sub.data = {}
        sub.unique_id = "notify_a161_ru_user_72936537541960"
        sub.subentry_id = "sub-legacy-2"
        resolved = recipient_dict_from_subentry(sub, hass=hass, entry_id="entry-2")
        assert resolved[CONF_RECIPIENT_ID] == 72936537541960
        assert recipient_dict_from_subentry(
            sub, hass=hass, entry_id="entry-2"
        )[CONF_RECIPIENT_ID] == 72936537541960


@pytest.mark.asyncio
class TestDeleteMessage:
    """Тесты delete_message."""

    async def test_success(self, hass, mock_config_entry) -> None:
        mock_config_entry.data = {"access_token": "token", "message_format": "text"}
        with patch(
            "custom_components.max_notify.providers.notify_outbound.async_get_clientsession"
        ) as mock_session:
            mock_resp = AsyncMock()
            mock_resp.status = 200
            mock_resp.text = AsyncMock(return_value="{}")
            mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
            mock_resp.__aexit__ = AsyncMock(return_value=None)

            mock_ctx = MagicMock()
            mock_ctx.post = MagicMock()
            mock_ctx.delete = MagicMock(return_value=mock_resp)
            mock_session.return_value = mock_ctx

            result = await delete_message(hass, mock_config_entry, "msg-123")
            assert result is True
            mock_ctx.delete.assert_called_once()

    async def test_no_token_raises(self, hass, mock_config_entry) -> None:
        mock_config_entry.data = {}
        with pytest.raises(ServiceValidationError) as exc:
            await delete_message(hass, mock_config_entry, "msg-1")
        assert exc.value.translation_key == "delete_message_no_access_token"

    async def test_normalizes_to_mid_prefix(self, hass, mock_config_entry) -> None:
        mock_config_entry.data = {"access_token": "token", "message_format": "text"}
        with patch(
            "custom_components.max_notify.providers.notify_outbound.async_get_clientsession"
        ) as mock_session:
            ok = AsyncMock()
            ok.status = 200
            ok.text = AsyncMock(return_value="{}")
            ok.__aenter__ = AsyncMock(return_value=ok)
            ok.__aexit__ = AsyncMock(return_value=None)

            mock_ctx = MagicMock()
            mock_ctx.delete = MagicMock(return_value=ok)
            mock_session.return_value = mock_ctx

            result = await delete_message(hass, mock_config_entry, "abc")
            assert result is True
            called_url = mock_ctx.delete.call_args[0][0]
            assert "message_id=mid.abc" in called_url

    async def test_api_403_permission_raises(self, hass, mock_config_entry) -> None:
        mock_config_entry.data = {"access_token": "token", "message_format": "text"}
        with patch(
            "custom_components.max_notify.providers.notify_outbound.async_get_clientsession"
        ) as mock_session:
            mock_resp = AsyncMock()
            mock_resp.status = 403
            mock_resp.text = AsyncMock(
                return_value='{"code":"access.denied","message":"Insufficient permissions to delete message"}'
            )
            mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
            mock_resp.__aexit__ = AsyncMock(return_value=None)

            mock_ctx = MagicMock()
            mock_ctx.delete = MagicMock(return_value=mock_resp)
            mock_session.return_value = mock_ctx

            with pytest.raises(ServiceValidationError) as exc:
                await delete_message(hass, mock_config_entry, "mid-1")
            assert exc.value.translation_key == "delete_message_permission_denied"

    async def test_http_200_success_false_permission_raises(
        self, hass, mock_config_entry
    ) -> None:
        mock_config_entry.data = {"access_token": "token", "message_format": "text"}
        with patch(
            "custom_components.max_notify.providers.notify_outbound.async_get_clientsession"
        ) as mock_session:
            mock_resp = AsyncMock()
            mock_resp.status = 200
            mock_resp.text = AsyncMock(
                return_value=(
                    '{"success":false,"code":"access.denied",'
                    '"message":"Insufficient permissions to delete message"}'
                )
            )
            mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
            mock_resp.__aexit__ = AsyncMock(return_value=None)

            mock_ctx = MagicMock()
            mock_ctx.delete = MagicMock(return_value=mock_resp)
            mock_session.return_value = mock_ctx

            with pytest.raises(ServiceValidationError) as exc:
                await delete_message(hass, mock_config_entry, "mid-1")
            assert exc.value.translation_key == "delete_message_permission_denied"

    async def test_http_200_success_false_not_found_raises(
        self, hass, mock_config_entry
    ) -> None:
        mock_config_entry.data = {"access_token": "token", "message_format": "text"}
        with patch(
            "custom_components.max_notify.providers.notify_outbound.async_get_clientsession"
        ) as mock_session:
            mock_resp = AsyncMock()
            mock_resp.status = 200
            mock_resp.text = AsyncMock(
                return_value='{"success":false,"code":"not.found","message":"Resource not found"}'
            )
            mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
            mock_resp.__aexit__ = AsyncMock(return_value=None)

            mock_ctx = MagicMock()
            mock_ctx.delete = MagicMock(return_value=mock_resp)
            mock_session.return_value = mock_ctx

            with pytest.raises(ServiceValidationError) as exc:
                await delete_message(hass, mock_config_entry, "mid-1")
            assert exc.value.translation_key == "delete_message_not_found"


@pytest.mark.asyncio
class TestDeleteMessages:
    """Несколько id: по одному DELETE; глобальный пейсинг между запросами."""

    async def test_official_deletes_one_by_one(self, hass, mock_config_entry) -> None:
        mock_config_entry.data = {"access_token": "token", "message_format": "text"}
        with patch(
            "custom_components.max_notify.providers.notify_outbound.async_get_clientsession"
        ) as mock_session:
            mock_resp = AsyncMock()
            mock_resp.status = 200
            mock_resp.text = AsyncMock(return_value='{"success": true}')
            mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
            mock_resp.__aexit__ = AsyncMock(return_value=None)

            mock_ctx = MagicMock()
            mock_ctx.delete = MagicMock(return_value=mock_resp)
            mock_session.return_value = mock_ctx

            result = await delete_messages(hass, mock_config_entry, ["a", "b"])
            assert result == ["mid.a", "mid.b"]
            assert mock_ctx.delete.call_count == 2

    async def test_a161_deletes_sequentially(self, hass, mock_config_entry) -> None:
        mock_config_entry.data = {
            "access_token": "token",
            "message_format": "text",
            CONF_INTEGRATION_TYPE: INTEGRATION_TYPE_NOTIFY_A161,
        }
        with patch(
            "custom_components.max_notify.providers.notify_outbound.async_get_clientsession"
        ) as mock_session:
            mock_resp = AsyncMock()
            mock_resp.status = 200
            mock_resp.text = AsyncMock(return_value="{}")
            mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
            mock_resp.__aexit__ = AsyncMock(return_value=None)

            mock_ctx = MagicMock()
            mock_ctx.delete = MagicMock(return_value=mock_resp)
            mock_session.return_value = mock_ctx

            result = await delete_messages(hass, mock_config_entry, ["x", "y"])
            assert result == ["mid.x", "mid.y"]
            assert mock_ctx.delete.call_count == 2


@pytest.mark.asyncio
class TestListMessageIdsInPeriod:
    """Период удаления: HA from/to → GET /messages after/before."""

    async def test_maps_ha_from_to_to_api_after_before(
        self, hass, mock_config_entry
    ) -> None:
        from custom_components.max_notify.providers.notify_outbound import (
            list_message_ids_in_period as outbound_list,
        )

        mock_config_entry.data = {"access_token": "token", "message_format": "text"}
        with (
            patch(
                "custom_components.max_notify.providers.notify_outbound._get_message_url_and_recipient",
                new=AsyncMock(
                    return_value=(
                        "https://platform-api2.max.ru/messages?chat_id=-100",
                        {"chat_id": -100},
                    )
                ),
            ),
            patch(
                "custom_components.max_notify.providers.notify_outbound.async_get_clientsession"
            ) as mock_session,
            patch(
                "custom_components.max_notify.providers.notify_outbound.async_acquire_outbound_api_slot",
                new=AsyncMock(),
            ),
        ):
            mock_resp = AsyncMock()
            mock_resp.status = 200
            mock_resp.text = AsyncMock(
                return_value='{"messages":[{"body":{"mid":"mid.abc123"}}]}'
            )
            mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
            mock_resp.__aexit__ = AsyncMock(return_value=None)

            mock_ctx = MagicMock()
            mock_ctx.get = MagicMock(return_value=mock_resp)
            mock_session.return_value = mock_ctx

            ids = await outbound_list(
                hass,
                mock_config_entry,
                {CONF_RECIPIENT_ID: -100},
                ts_from=1_000,
                ts_to=2_000,
            )
            assert ids == ["abc123"]
            params = mock_ctx.get.call_args.kwargs["params"]
            assert params["after"] == "1000"
            assert params["before"] == "2000"
            assert "from" not in params
            assert "to" not in params
            assert params.get("chat_id") == "-100"
            assert params.get("count") == "100"

    async def test_personal_chat_rejected_before_http(
        self, hass, mock_config_entry
    ) -> None:
        from custom_components.max_notify.providers.notify_outbound import (
            list_message_ids_in_period as outbound_list,
        )

        mock_config_entry.data = {"access_token": "token", "message_format": "text"}
        with (
            patch(
                "custom_components.max_notify.providers.notify_outbound._get_message_url_and_recipient",
                new=AsyncMock(),
            ) as mock_resolve,
            patch(
                "custom_components.max_notify.providers.notify_outbound.async_get_clientsession"
            ) as mock_session,
        ):
            with pytest.raises(ServiceValidationError) as exc:
                await outbound_list(
                    hass,
                    mock_config_entry,
                    {CONF_RECIPIENT_ID: 3391555},
                    ts_from=1_000,
                    ts_to=2_000,
                )
        assert exc.value.translation_key == "delete_by_period_group_only"
        mock_resolve.assert_not_called()
        mock_session.assert_not_called()


@pytest.mark.asyncio
class TestNotifyA161DeletePeriodAndLastOutgoing:
    """notify.a161.ru: удаление по периоду и последнее исходящее доступны."""

    async def test_list_message_ids_in_period_delegates(
        self, hass, mock_config_entry
    ) -> None:
        mock_config_entry.data = {
            "access_token": "token",
            "message_format": "text",
            CONF_INTEGRATION_TYPE: INTEGRATION_TYPE_NOTIFY_A161,
        }
        with patch(
            "custom_components.max_notify.providers.notify_outbound.list_message_ids_in_period",
            new=AsyncMock(return_value=["mid.1"]),
        ) as mock_list:
            ids = await list_message_ids_in_period(
                hass,
                mock_config_entry,
                {CONF_RECIPIENT_ID: -1},
                ts_from=1,
                ts_to=2,
            )
        assert ids == ["mid.1"]
        mock_list.assert_awaited_once()

    async def test_delete_last_outgoing_group_delegates(
        self, hass, mock_config_entry
    ) -> None:
        mock_config_entry.data = {
            "access_token": "token",
            "message_format": "text",
            CONF_INTEGRATION_TYPE: INTEGRATION_TYPE_NOTIFY_A161,
        }
        with (
            patch(
                "custom_components.max_notify.providers.notify_outbound.find_last_outgoing_message_id",
                new=AsyncMock(return_value="mid.last"),
            ),
            patch(
                "custom_components.max_notify.providers.notify_outbound.delete_message",
                new=AsyncMock(return_value=True),
            ) as mock_delete,
        ):
            result = await delete_last_outgoing_message(
                hass,
                mock_config_entry,
                {CONF_RECIPIENT_ID: -100},
                scan_count=5,
            )
        assert result is True
        mock_delete.assert_awaited_once_with(hass, mock_config_entry, "mid.last")


@pytest.mark.asyncio
class TestEditMessage:
    """Тесты edit_message."""

    async def test_no_changes_returns_false(self, hass, mock_config_entry) -> None:
        mock_config_entry.data = {"access_token": "t", "message_format": "text"}
        result = await edit_message(hass, mock_config_entry, "msg-1")
        assert result is False

    async def test_text_only(self, hass, mock_config_entry) -> None:
        mock_config_entry.data = {"access_token": "t", "message_format": "text"}
        with patch(
            "custom_components.max_notify.providers.notify_outbound.async_get_clientsession"
        ) as mock_session:
            mock_resp = AsyncMock()
            mock_resp.status = 200
            mock_resp.text = AsyncMock(return_value="{}")
            mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
            mock_resp.__aexit__ = AsyncMock(return_value=None)

            mock_ctx = MagicMock()
            mock_ctx.put = MagicMock(return_value=mock_resp)
            mock_session.return_value = mock_ctx

            result = await edit_message(
                hass, mock_config_entry, "msg-1", text="New text"
            )
            assert result is True
            call_args = mock_ctx.put.call_args
            assert call_args[1]["json"]["text"] == "New text"

    async def test_remove_buttons(self, hass, mock_config_entry) -> None:
        mock_config_entry.data = {"access_token": "t", "message_format": "text"}
        with patch(
            "custom_components.max_notify.providers.notify_outbound.async_get_clientsession"
        ) as mock_session:
            mock_resp = AsyncMock()
            mock_resp.status = 200
            mock_resp.text = AsyncMock(return_value="{}")
            mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
            mock_resp.__aexit__ = AsyncMock(return_value=None)

            mock_ctx = MagicMock()
            mock_ctx.put = MagicMock(return_value=mock_resp)
            mock_session.return_value = mock_ctx

            result = await edit_message(
                hass, mock_config_entry, "msg-1", remove_buttons=True
            )
            assert result is True
            call_args = mock_ctx.put.call_args
            assert call_args[1]["json"]["attachments"] == []

    async def test_empty_buttons_clears_keyboard_instead_of_empty_payload(
        self, hass, mock_config_entry
    ) -> None:
        mock_config_entry.data = {"access_token": "t", "message_format": "text"}
        with patch(
            "custom_components.max_notify.providers.notify_outbound.async_get_clientsession"
        ) as mock_session:
            mock_resp = AsyncMock()
            mock_resp.status = 200
            mock_resp.text = AsyncMock(return_value="{}")
            mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
            mock_resp.__aexit__ = AsyncMock(return_value=None)

            mock_ctx = MagicMock()
            mock_ctx.put = MagicMock(return_value=mock_resp)
            mock_session.return_value = mock_ctx

            result = await edit_message(
                hass, mock_config_entry, "msg-1", text="New text", buttons=[]
            )
            assert result is True
            payload = mock_ctx.put.call_args[1]["json"]
            assert payload["text"] == "New text"
            assert payload["attachments"] == []

    async def test_normalizes_to_mid_prefix(self, hass, mock_config_entry) -> None:
        mock_config_entry.data = {"access_token": "t", "message_format": "text"}
        with patch(
            "custom_components.max_notify.providers.notify_outbound.async_get_clientsession"
        ) as mock_session:
            ok = AsyncMock()
            ok.status = 200
            ok.text = AsyncMock(return_value="{}")
            ok.__aenter__ = AsyncMock(return_value=ok)
            ok.__aexit__ = AsyncMock(return_value=None)

            mock_ctx = MagicMock()
            mock_ctx.put = MagicMock(return_value=ok)
            mock_session.return_value = mock_ctx

            result = await edit_message(
                hass, mock_config_entry, "abc", text="New text"
            )
            assert result is True
            called_url = mock_ctx.put.call_args[0][0]
            assert "message_id=mid.abc" in called_url

    async def test_http_200_success_false_returns_false(
        self, hass, mock_config_entry
    ) -> None:
        mock_config_entry.data = {"access_token": "t", "message_format": "text"}
        with patch(
            "custom_components.max_notify.providers.notify_outbound.async_get_clientsession"
        ) as mock_session:
            mock_resp = AsyncMock()
            mock_resp.status = 200
            mock_resp.text = AsyncMock(
                return_value='{"success":false,"code":"proto.payload","message":"Bad request"}'
            )
            mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
            mock_resp.__aexit__ = AsyncMock(return_value=None)

            mock_ctx = MagicMock()
            mock_ctx.put = MagicMock(return_value=mock_resp)
            mock_session.return_value = mock_ctx

            result = await edit_message(
                hass, mock_config_entry, "msg-1", text="New text"
            )
            assert result is False


@pytest.mark.asyncio
class TestUploadDispatch:
    """Тесты маршрутизации upload_* в notify.py."""

    async def test_upload_image_routes_to_provider(self, hass, mock_config_entry) -> None:
        with patch(
            "custom_components.max_notify.notify.get_provider"
        ) as mock_get_provider:
            provider = MagicMock()
            provider.ensure_can_upload_image = MagicMock()
            provider.async_upload_image_and_send = AsyncMock()
            mock_get_provider.return_value = provider

            await upload_image_and_send(
                hass,
                mock_config_entry,
                {"recipient_id": 1},
                "/tmp/photo.jpg",
                file_paths_or_urls=["/tmp/photo.jpg", "/tmp/photo2.jpg"],
                caption="cap",
            )

            provider.async_upload_image_and_send.assert_awaited_once()
            call = provider.async_upload_image_and_send.await_args
            assert call.kwargs["file_paths_or_urls"] == ["/tmp/photo.jpg", "/tmp/photo2.jpg"]

    async def test_upload_document_routes_to_provider(self, hass, mock_config_entry) -> None:
        with patch(
            "custom_components.max_notify.notify.get_provider"
        ) as mock_get_provider:
            provider = MagicMock()
            provider.ensure_can_upload_document = MagicMock()
            provider.async_upload_document_and_send = AsyncMock()
            mock_get_provider.return_value = provider

            await upload_document_and_send(
                hass,
                mock_config_entry,
                {"recipient_id": 1},
                "/tmp/doc.pdf",
                file_paths_or_urls=["/tmp/doc.pdf"],
                caption="doc",
            )

            provider.async_upload_document_and_send.assert_awaited_once()

    async def test_send_message_with_buttons_routes_to_provider(
        self, hass, mock_config_entry
    ) -> None:
        with patch("custom_components.max_notify.notify.get_provider") as mock_get_provider:
            provider = MagicMock()
            provider.ensure_can_send_message = MagicMock()
            provider.async_send_message = AsyncMock()
            mock_get_provider.return_value = provider

            buttons = [[{"type": "callback", "text": "A", "payload": "a"}]]
            await send_message(
                hass,
                mock_config_entry,
                {"recipient_id": 1},
                "hi",
                buttons=buttons,
            )

            provider.ensure_can_send_message.assert_called_once_with(
                hass, mock_config_entry, {"recipient_id": 1}, with_buttons=True
            )
            provider.async_send_message.assert_awaited_once()
            call = provider.async_send_message.await_args
            assert call.kwargs["notify"] is True

    async def test_send_plain_message_routes_to_provider(self, hass, mock_config_entry) -> None:
        with patch("custom_components.max_notify.notify.get_provider") as mock_get_provider:
            provider = MagicMock()
            provider.ensure_can_send_message = MagicMock()
            provider.async_send_message = AsyncMock()
            mock_get_provider.return_value = provider

            await send_plain_message(
                hass,
                mock_config_entry,
                {"recipient_id": 1},
                "plain",
            )

            provider.ensure_can_send_message.assert_called_once_with(
                hass, mock_config_entry, {"recipient_id": 1}, with_buttons=False
            )
            provider.async_send_message.assert_awaited_once()

    async def test_send_message_routes_notify_flag_to_provider(
        self, hass, mock_config_entry
    ) -> None:
        with patch("custom_components.max_notify.notify.get_provider") as mock_get_provider:
            provider = MagicMock()
            provider.ensure_can_send_message = MagicMock()
            provider.async_send_message = AsyncMock()
            mock_get_provider.return_value = provider

            await send_message(
                hass,
                mock_config_entry,
                {"recipient_id": 1},
                "hi",
                notify=False,
            )

            provider.async_send_message.assert_awaited_once()
            call = provider.async_send_message.await_args
            assert call.kwargs["notify"] is False

    async def test_upload_document_rejects_without_capability(
        self, hass, mock_config_entry
    ) -> None:
        with patch("custom_components.max_notify.notify.get_provider") as mock_get_provider:
            provider = MagicMock()
            provider.ensure_can_upload_document = MagicMock(
                side_effect=ServiceValidationError(
                    translation_domain="max_notify",
                    translation_key="provider_feature_not_supported",
                )
            )
            provider.async_upload_document_and_send = AsyncMock()
            mock_get_provider.return_value = provider

            with pytest.raises(ServiceValidationError) as exc:
                await upload_document_and_send(
                    hass,
                    mock_config_entry,
                    {"recipient_id": 1},
                    "/tmp/doc.pdf",
                )
            assert exc.value.translation_key == "provider_feature_not_supported"
            provider.async_upload_document_and_send.assert_not_called()

    async def test_send_plain_message_rejects_group_without_capability(
        self, hass, mock_config_entry
    ) -> None:
        with patch("custom_components.max_notify.notify.get_provider") as mock_get_provider:
            provider = MagicMock()
            provider.ensure_can_send_message = MagicMock(
                side_effect=ServiceValidationError(
                    translation_domain="max_notify",
                    translation_key="provider_feature_not_supported",
                )
            )
            provider.async_send_message = AsyncMock()
            mock_get_provider.return_value = provider

            with pytest.raises(ServiceValidationError) as exc:
                await send_plain_message(
                    hass,
                    mock_config_entry,
                    {"recipient_id": -100500},
                    "test",
                )

            assert exc.value.translation_key == "provider_feature_not_supported"
            provider.async_send_message.assert_not_called()

    async def test_entity_send_message_applies_provider_guard(
        self, hass, mock_config_entry
    ) -> None:
        with patch("custom_components.max_notify.notify.get_provider") as mock_get_provider:
            provider = MagicMock()
            provider.ensure_can_send_message = MagicMock()
            provider.async_entity_send_plain_message = AsyncMock()
            mock_get_provider.return_value = provider

            subentry = MagicMock()
            subentry.subentry_id = "sub-1"
            subentry.title = "Recipient"
            entity = MaxNotifyEntity(
                hass,
                mock_config_entry,
                recipient={"recipient_id": -100},
                subentry=subentry,
            )
            entity.hass = hass

            await entity.async_send_message("hello")

            provider.ensure_can_send_message.assert_called_once_with(
                hass,
                mock_config_entry,
                {"recipient_id": -100},
                with_buttons=False,
            )
            provider.async_entity_send_plain_message.assert_awaited_once()


def test_apply_notify_sets_json_body() -> None:
    from custom_components.max_notify.providers.message_payload_builders import (
        apply_notify,
    )

    payload: dict = {"text": "hi"}
    apply_notify(payload, True)
    assert payload["notify"] is True
    apply_notify(payload, False)
    assert payload["notify"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("notify_flag", [True, False])
async def test_send_message_passes_notify_in_json_body(
    hass, mock_config_entry, notify_flag: bool
) -> None:
    """notify уходит в JSON-тело POST /messages, не в query."""
    from custom_components.max_notify.providers.notify_outbound import (
        send_message as outbound_send_message,
    )

    captured: dict[str, object] = {}

    async def capture_payload(
        hass_inner,
        entry,
        session,
        url,
        headers,
        payload,
        retry_delays,
        log_label,
        **kwargs,
    ):
        captured["payload"] = payload
        captured["url"] = url
        return True

    with (
        patch(
            "custom_components.max_notify.providers.notify_outbound._get_message_url_and_recipient",
            new=AsyncMock(return_value=("https://example.invalid/messages?user_id=1", {})),
        ),
        patch(
            "custom_components.max_notify.providers.notify_outbound.async_get_clientsession",
            return_value=MagicMock(),
        ),
        patch(
            "custom_components.max_notify.providers.notify_outbound._post_message_with_retry",
            new=capture_payload,
        ),
    ):
        await outbound_send_message(
            hass,
            mock_config_entry,
            {"recipient_id": 1},
            "hello",
            notify=notify_flag,
        )

    assert captured["payload"]["notify"] is notify_flag
    assert "notify" not in str(captured["url"])


@pytest.mark.asyncio
@pytest.mark.parametrize("notify_flag", [True, False])
async def test_entity_send_plain_message_always_includes_notify(
    hass, mock_config_entry, notify_flag: bool
) -> None:
    posted_json: dict[str, object] | None = None

    resp = AsyncMock()
    resp.status = 200
    resp.text = AsyncMock(return_value="{}")

    post_cm = MagicMock()
    post_cm.__aenter__ = AsyncMock(return_value=resp)
    post_cm.__aexit__ = AsyncMock(return_value=None)

    posted_url: str | None = None

    def capture_post(url, json=None, headers=None, timeout=None):
        nonlocal posted_json, posted_url
        posted_json = json
        posted_url = url
        return post_cm

    async def pace_run(hass_inner, entry_inner, run):
        return await run()

    with (
        patch(
            "custom_components.max_notify.providers.notify_outbound._get_message_url_and_recipient",
            new=AsyncMock(return_value=("https://example.invalid/messages", {})),
        ),
        patch(
            "custom_components.max_notify.providers.notify_outbound.async_get_clientsession"
        ) as mock_sess,
        patch(
            "custom_components.max_notify.providers.notify_outbound.async_acquire_outbound_api_slot",
            new=AsyncMock(),
        ),
        patch(
            "custom_components.max_notify.providers.notify_outbound._run_with_send_pace_lock",
            new=pace_run,
        ),
    ):
        session = MagicMock()
        session.post = MagicMock(side_effect=capture_post)
        mock_sess.return_value = session

        await entity_send_plain_message(
            hass,
            mock_config_entry,
            recipient={CONF_RECIPIENT_ID: 1},
            message="quiet",
            title=None,
            notify=notify_flag,
        )

    assert posted_json is not None
    assert posted_json["notify"] is notify_flag
    assert posted_url is not None
    assert "notify=" not in posted_url


@pytest.mark.asyncio
async def test_entity_send_plain_message_raises_ui_error_after_retries(
    hass, mock_config_entry
) -> None:
    with (
        patch(
            "custom_components.max_notify.providers.notify_outbound._get_message_url_and_recipient",
            new=AsyncMock(return_value=("https://example.invalid/messages", {})),
        ),
        patch(
            "custom_components.max_notify.providers.notify_outbound.async_get_clientsession"
        ) as mock_session,
        patch(
            "custom_components.max_notify.providers.notify_outbound.asyncio.sleep",
            new=AsyncMock(),
        ),
    ):
        session = MagicMock()
        session.post = MagicMock(side_effect=aiohttp.ClientError("network down"))
        mock_session.return_value = session

        with pytest.raises(ServiceValidationError) as exc:
            await entity_send_plain_message(
                hass,
                mock_config_entry,
                recipient={CONF_RECIPIENT_ID: 1},
                message="test message",
                title=None,
            )

    assert exc.value.translation_key == "send_message_failed_after_retries"
