"""Проверка путей /config и признаков небезопасного URL медиа."""

from __future__ import annotations

import os
import tempfile

from custom_components.max_notify.media_security import (
    local_media_path_is_allowed,
    media_url_insecure_reasons,
    _walk_actions_for_files,
)


def test_local_path_allows_config_and_relative() -> None:
    config_dir = "/config"
    assert local_media_path_is_allowed("/config/www/cam.jpg", config_dir)
    assert local_media_path_is_allowed("www/cam.jpg", config_dir)


def test_local_path_rejects_media_and_etc() -> None:
    config_dir = "/config"
    assert not local_media_path_is_allowed("/media/cam.jpg", config_dir)
    assert not local_media_path_is_allowed("/etc/passwd", config_dir)
    assert not local_media_path_is_allowed("/config/../etc/passwd", config_dir)


def test_local_path_allows_own_temp_prefix() -> None:
    tmp = tempfile.gettempdir()
    path = os.path.join(tmp, "max_notify_abc123.jpg")
    assert local_media_path_is_allowed(path, "/config")
    other = os.path.join(tmp, "other.jpg")
    assert not local_media_path_is_allowed(other, "/config")


def test_url_reasons_http_and_private() -> None:
    assert "http" in media_url_insecure_reasons("http://example.com/a.jpg")
    assert "private_ip" in media_url_insecure_reasons("https://192.168.1.10/snap.jpg")
    assert "local_name" in media_url_insecure_reasons("https://cam.local/snap.jpg")
    assert media_url_insecure_reasons("https://cdn.example.com/a.jpg") == []


def test_walk_finds_send_photo_file() -> None:
    hits: list[tuple[str, str]] = []
    _walk_actions_for_files(
        {
            "alias": "Cam",
            "action": "max_notify.send_photo",
            "data": {"file": "/media/door.jpg"},
        },
        label="Cam",
        into=hits,
    )
    assert ("Cam", "/media/door.jpg") in hits
