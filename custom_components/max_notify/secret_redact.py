"""Маскировка токенов для логов и ключей в hass.data."""

from __future__ import annotations

import hashlib


def fingerprint_token(token: str) -> str:
    """Короткий хэш токена: один бакет на токен, без сырого секрета в логах."""
    raw = (token or "").encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:12]


def mask_token_for_log(token: str) -> str:
    """Маска вида abcd****wxyz; короткий токен целиком скрыт."""
    value = token or ""
    if len(value) <= 8:
        return "***"
    return f"{value[:4]}****{value[-4:]}"
