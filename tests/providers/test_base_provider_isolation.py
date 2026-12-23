"""Проверка изоляции base-провайдера от official-пакета."""

from __future__ import annotations

from pathlib import Path


def test_config_subentry_flow_has_no_a161_import() -> None:
    from custom_components.max_notify import config_subentry_flow

    source = Path(config_subentry_flow.__file__ or "").read_text(encoding="utf-8")
    assert "notify_a161" not in source


def test_config_flow_has_no_a161_remote_caps_attr() -> None:
    from custom_components.max_notify import config_flow

    source = Path(config_flow.__file__ or "").read_text(encoding="utf-8")
    assert "_a161_remote_caps" not in source


def test_base_provider_has_no_official_imports() -> None:
    from custom_components.max_notify.providers import base

    source = Path(base.__file__ or "").read_text(encoding="utf-8")
    assert "providers.official" not in source
    assert "from .official" not in source
