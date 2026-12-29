"""Маскировка токенов для логов и ключей в hass.data."""

from __future__ import annotations

import hashlib
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse


def redact_url_for_log(value: str) -> str:
    """URL для лога: без ``user:pass@``, значения параметров запроса скрыты."""
    if not isinstance(value, str):
        return value
    try:
        parsed = urlparse(value)
    except ValueError:
        return value
    if parsed.scheme not in ("http", "https", "ws", "wss"):
        return value
    host = parsed.hostname or ""
    if ":" in host:
        host = f"[{host}]"
    try:
        port = parsed.port
    except ValueError:
        port = None
    netloc = f"{host}:{port}" if port else host
    query = parsed.query
    if query:
        query = urlencode(
            [(key, "***") for key, _ in parse_qsl(query, keep_blank_values=True)]
        )
    return urlunparse(parsed._replace(netloc=netloc, query=query))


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
