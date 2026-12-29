"""Маскировка секретов в логах: токен в curl и пароли/токены в URL."""

from __future__ import annotations

from custom_components.max_notify.providers.updates_service import (
    _format_updates_debug_curl,
)
from custom_components.max_notify.secret_redact import redact_url_for_log


def test_updates_curl_masks_authorization() -> None:
    token = "very-secret-access-token-1234"
    curl = _format_updates_debug_curl(
        "https://platform-api2.max.ru/updates",
        {"Authorization": token},
        {"limit": 100},
    )
    assert token not in curl
    assert "very****1234" in curl
    assert "limit=" in curl


def test_redact_url_strips_userinfo_and_query_values() -> None:
    out = redact_url_for_log("http://cam:s3cret@192.168.1.10:8080/snap.jpg?token=abc&x=1")
    assert "s3cret" not in out
    assert "cam" not in out
    assert "abc" not in out
    assert out.startswith("http://192.168.1.10:8080/snap.jpg?")
    assert "token=" in out and "x=" in out


def test_redact_url_keeps_plain_url_and_paths() -> None:
    assert redact_url_for_log("https://cdn.example.com/a.jpg") == "https://cdn.example.com/a.jpg"
    assert redact_url_for_log("/media/door.jpg") == "/media/door.jpg"
    assert redact_url_for_log("wss://example.com/ws?access_token=zzz").endswith(
        "access_token=%2A%2A%2A"
    )
