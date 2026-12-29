"""Проверка локальных путей: allowlist HA, запрет каталога конфигурации, небезопасные URL."""

from __future__ import annotations

import os
import tempfile
from types import SimpleNamespace
from unittest.mock import MagicMock

from custom_components.max_notify.media_security import (
    local_media_path_is_allowed,
    media_url_insecure_reasons,
    _walk_actions_for_files,
)


def _hass_with_allowlist(*allowed_prefixes: str) -> SimpleNamespace:
    """Заглушка hass: is_allowed_path истинен только для заданных префиксов."""

    def is_allowed_path(path: str) -> bool:
        real = os.path.realpath(path)
        return any(
            real == prefix or real.startswith(prefix.rstrip("/") + "/")
            for prefix in allowed_prefixes
        )

    return SimpleNamespace(config=SimpleNamespace(is_allowed_path=is_allowed_path))


def test_config_dir_is_not_allowed_as_a_whole() -> None:
    hass = _hass_with_allowlist("/config/www", "/media")
    assert not local_media_path_is_allowed("/config/shots/cam.jpg", "/config", hass)
    assert not local_media_path_is_allowed("shots/cam.jpg", "/config", hass)
    assert not local_media_path_is_allowed("/config/.storage/auth", "/config", hass)
    assert not local_media_path_is_allowed(
        "/config/.storage/core.config_entries", "/config", hass
    )
    assert not local_media_path_is_allowed("/config/home-assistant_v2.db", "/config", hass)
    assert not local_media_path_is_allowed("/config/www/../.storage/auth", "/config", hass)


def test_config_www_and_relative_allowed_via_allowlist() -> None:
    hass = _hass_with_allowlist("/config/www", "/media")
    assert local_media_path_is_allowed("/config/www/cam.jpg", "/config", hass)
    assert local_media_path_is_allowed("www/cam.jpg", "/config", hass)


def test_without_hass_only_own_temp_files_allowed() -> None:
    assert not local_media_path_is_allowed("/config/www/cam.jpg", "/config")
    assert not local_media_path_is_allowed("/media/cam.jpg", "/config")
    assert not local_media_path_is_allowed("/etc/passwd", "/config")
    assert not local_media_path_is_allowed("/config/../etc/passwd", "/config")


def test_local_path_allows_ha_media_when_allowlisted() -> None:
    hass = _hass_with_allowlist("/media")
    assert local_media_path_is_allowed("/media/cam.jpg", "/config", hass)
    assert not local_media_path_is_allowed("/config/shots/cam.jpg", "/config", hass)
    assert not local_media_path_is_allowed("/etc/passwd", "/config", hass)
    assert not local_media_path_is_allowed("/media/../etc/passwd", "/config", hass)
    assert not local_media_path_is_allowed("/share/clip.mp4", "/config", hass)


def test_symlink_from_media_outside_allowlist_is_rejected(tmp_path) -> None:
    media_dir = tmp_path / "media"
    media_dir.mkdir()
    target = tmp_path / "secret.txt"
    target.write_text("nope", encoding="utf-8")
    link = media_dir / "leak.jpg"
    link.symlink_to(target)
    hass = _hass_with_allowlist(str(media_dir))
    assert not local_media_path_is_allowed(str(link), str(tmp_path / "config"), hass)


def test_local_path_allows_user_allowlist_dir() -> None:
    hass = _hass_with_allowlist("/share")
    assert local_media_path_is_allowed("/share/clip.mp4", "/config", hass)
    assert not local_media_path_is_allowed("/media/cam.jpg", "/config", hass)


def test_magicmock_is_allowed_path_does_not_open_etc() -> None:
    hass = MagicMock()
    hass.config.is_allowed_path.return_value = MagicMock()
    assert not local_media_path_is_allowed("/etc/passwd", "/config", hass)
    assert not local_media_path_is_allowed("/config/cam.jpg", "/config", hass)


def test_config_yaml_is_blocked_even_in_www() -> None:
    hass = _hass_with_allowlist("/config/www", "/media")
    assert not local_media_path_is_allowed("/config/secrets.yaml", "/config", hass)
    assert not local_media_path_is_allowed("/config/configuration.yaml", "/config", hass)
    assert not local_media_path_is_allowed("/config/www/note.yml", "/config", hass)
    assert not local_media_path_is_allowed("secrets.yaml", "/config", hass)
    assert not local_media_path_is_allowed("/config/SECRETS.YAML", "/config", hass)
    assert local_media_path_is_allowed("/config/www/cam.jpg", "/config", hass)
    assert local_media_path_is_allowed("/media/notes.yaml", "/config", hass)


def test_local_path_allows_own_temp_prefix() -> None:
    tmp = tempfile.gettempdir()
    path = os.path.join(tmp, "max_notify_abc123.jpg")
    hass = _hass_with_allowlist("/media")
    assert local_media_path_is_allowed(path, "/config")
    assert local_media_path_is_allowed(path, "/config", hass)
    other = os.path.join(tmp, "other.jpg")
    assert not local_media_path_is_allowed(other, "/config")
    assert not local_media_path_is_allowed(other, "/config", hass)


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
