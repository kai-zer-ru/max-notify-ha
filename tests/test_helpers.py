"""Тесты модуля helpers."""

from __future__ import annotations

import pytest

from custom_components.max_notify.api import normalize_access_token
from custom_components.max_notify.const import CONF_BUTTONS
from custom_components.max_notify.helpers import (
    normalize_buttons,
    normalize_service_buttons,
    normalize_commands,
    buttons_display_str,
    buttons_choice_list,
    resolve_service_inline_keyboard,
)


class TestNormalizeButtons:
    """Тесты normalize_buttons."""

    def test_empty_input_returns_empty(self) -> None:
        assert normalize_buttons(None) == []
        assert normalize_buttons([]) == []

    def test_valid_buttons(self) -> None:
        raw = [
            [{"type": "callback", "text": "Ok", "payload": "ok"}],
            [{"type": "message", "text": "Cancel"}],
        ]
        result = normalize_buttons(raw)
        assert len(result) == 2
        assert result[0][0] == {"type": "callback", "text": "Ok", "payload": "ok"}
        assert result[1][0] == {"type": "message", "text": "Cancel"}

    def test_link_button_with_url(self) -> None:
        raw = [[{"type": "link", "text": "Site", "url": "https://example.com"}]]
        assert normalize_buttons(raw) == [
            [{"type": "link", "text": "Site", "url": "https://example.com"}]
        ]

    def test_link_skipped_without_url(self) -> None:
        raw = [[{"type": "link", "text": "Site", "url": ""}]]
        assert normalize_buttons(raw) == []

    def test_defaults_to_callback(self) -> None:
        raw = [[{"text": "X"}]]  # no type
        result = normalize_buttons(raw)
        assert result[0][0]["type"] == "callback"

    def test_skips_empty_text(self) -> None:
        raw = [[{"type": "callback", "text": "", "payload": "x"}]]
        result = normalize_buttons(raw)
        assert result == []

    def test_skips_invalid_type(self) -> None:
        raw = [[{"type": "invalid", "text": "X"}]]
        result = normalize_buttons(raw)
        assert result[0][0]["type"] == "callback"  # defaults

    def test_skips_non_list_row(self) -> None:
        raw = [{"type": "callback", "text": "X"}, [{"type": "message", "text": "Y"}]]
        result = normalize_buttons(raw)
        assert len(result) == 1
        assert result[0][0]["text"] == "Y"


class TestNormalizeServiceButtons:
    """Тесты normalize_service_buttons."""

    def test_dict_format(self) -> None:
        raw = {"Button 1": "button_1", "Button 2": "button_2"}
        result = normalize_service_buttons(raw)
        assert len(result) == 1
        assert result[0][0]["text"] == "Button 1"
        assert result[0][0]["payload"] == "button_1"

    def test_flat_list_format(self) -> None:
        raw = [
            {"text": "Button 1", "payload": "button_1"},
            {"text": "Button 2", "payload": "button_2"},
        ]
        result = normalize_service_buttons(raw)
        assert len(result) == 1
        assert result[0][1]["text"] == "Button 2"

    def test_rows_format(self) -> None:
        raw = [[{"type": "callback", "text": "A", "payload": "a"}]]
        result = normalize_service_buttons(raw)
        assert result[0][0]["payload"] == "a"

    def test_link_row_format(self) -> None:
        raw = [[{"type": "link", "text": "Open", "url": "https://a.ru"}]]
        result = normalize_service_buttons(raw)
        assert result[0][0] == {
            "type": "link",
            "text": "Open",
            "url": "https://a.ru",
        }

    def test_multi_rows_list_of_mappings_format(self) -> None:
        raw = [{"A1": "a1", "A2": "a2"}, {"B1": "b1"}]
        result = normalize_service_buttons(raw)
        assert len(result) == 2
        assert result[0][0]["text"] == "A1"
        assert result[0][1]["text"] == "A2"
        assert result[1][0]["text"] == "B1"

    def test_mixed_rows_with_mapping_and_typed_dicts(self) -> None:
        raw = [
            [{"A1": "a1"}, {"text": "A2", "payload": "a2"}],
            [{"text": "B1", "payload": "b1"}],
        ]
        result = normalize_service_buttons(raw)
        assert len(result) == 2
        assert [b["text"] for b in result[0]] == ["A1", "A2"]
        assert [b["text"] for b in result[1]] == ["B1"]


class TestNormalizeCommands:
    """Тесты normalize_commands (legacy)."""

    def test_empty_returns_empty(self) -> None:
        assert normalize_commands(None) == []
        assert normalize_commands([]) == []

    def test_dict_format(self) -> None:
        raw = [{"name": "start", "description": "Start bot"}]
        result = normalize_commands(raw)
        assert result == [{"name": "start", "description": "Start bot"}]

    def test_strips_slash_from_name(self) -> None:
        raw = [{"name": "/start", "description": "X"}]
        result = normalize_commands(raw)
        assert result[0]["name"] == "start"


class TestButtonsDisplayStr:
    """Тесты buttons_display_str."""

    def test_empty_returns_empty(self) -> None:
        assert buttons_display_str(None) == ""
        assert buttons_display_str([]) == ""

    def test_with_payload(self) -> None:
        buttons = [[{"type": "callback", "text": "On", "payload": "on"}]]
        assert "On (on)" in buttons_display_str(buttons)

    def test_without_payload(self) -> None:
        buttons = [[{"type": "message", "text": "Off"}]]
        assert buttons_display_str(buttons) == "Off"

    def test_link_shows_url(self) -> None:
        buttons = [
            [{"type": "link", "text": "Go", "url": "https://example.com"}]
        ]
        assert "example.com" in buttons_display_str(buttons)
        assert "Go" in buttons_display_str(buttons)


class TestButtonsChoiceList:
    """Тесты buttons_choice_list."""

    def test_empty_returns_empty(self) -> None:
        assert buttons_choice_list(None) == []
        assert buttons_choice_list([]) == []

    def test_returns_value_label_pairs(self) -> None:
        buttons = [[{"type": "callback", "text": "A", "payload": "a"}]]
        result = buttons_choice_list(buttons)
        assert len(result) == 1
        assert result[0][0] == "0:0"
        assert "A" in result[0][1]


class TestResolveServiceInlineKeyboard:
    """Клавиатура вызова: send_keyboard включён, кнопки могут быть пустыми."""

    _saved = [[{"type": "callback", "text": "Saved", "payload": "saved"}]]

    def test_send_keyboard_on_without_any_buttons_returns_empty(self) -> None:
        assert (
            resolve_service_inline_keyboard(
                {},
                send_keyboard=True,
                buttons_provided=False,
                buttons_raw=None,
            )
            == []
        )

    def test_send_keyboard_on_empty_call_buttons_falls_back_to_saved(self) -> None:
        assert (
            resolve_service_inline_keyboard(
                {CONF_BUTTONS: self._saved},
                send_keyboard=True,
                buttons_provided=True,
                buttons_raw={},
            )
            == self._saved
        )

    def test_send_keyboard_on_empty_call_and_empty_saved_returns_empty(self) -> None:
        assert (
            resolve_service_inline_keyboard(
                {CONF_BUTTONS: []},
                send_keyboard=True,
                buttons_provided=True,
                buttons_raw=[],
            )
            == []
        )

    def test_send_keyboard_off_ignores_saved_buttons(self) -> None:
        assert (
            resolve_service_inline_keyboard(
                {CONF_BUTTONS: self._saved},
                send_keyboard=False,
                buttons_provided=False,
                buttons_raw=None,
            )
            == []
        )


class TestNormalizeAccessToken:
    """Тест normalize_access_token."""

    def test_strip_and_none(self) -> None:
        assert normalize_access_token("  ab  ") == "ab"
        assert normalize_access_token(None) == ""
        assert normalize_access_token("") == ""
