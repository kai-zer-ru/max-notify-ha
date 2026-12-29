"""Проверка локальных путей медиа (allowlist HA) и предупреждения по URL."""

from __future__ import annotations

import ipaddress
import os
import tempfile
from typing import Any
from urllib.parse import urlparse

from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import HomeAssistant, Event
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN
from .log import get_logger

_LOGGER = get_logger()

ISSUE_LOCAL_MEDIA_PATH = "local_media_only_config"
ISSUE_INSECURE_MEDIA_URL = "insecure_media_url"
LOCAL_FILE_OUTSIDE_CONFIG = "local_file_outside_config"
LOCAL_CONFIG_YAML_BLOCKED = "local_config_yaml_blocked"
TEMP_MEDIA_PREFIX = "max_notify_"
_YAML_EXTENSIONS = frozenset({".yaml", ".yml"})

_FILE_VALUE_KEYS = frozenset(
    {"file", "files", "filename", "image", "photo", "video", "document"}
)
_MAX_NOTIFY_FILE_ACTIONS = frozenset(
    {
        "max_notify.send_photo",
        "max_notify.send_document",
        "max_notify.send_video",
    }
)
_LOCAL_HOSTS = frozenset({"localhost", "localhost.localdomain"})
_DATA_FLAG = f"{DOMAIN}_media_security_issues"


def _realpath(path: str) -> str:
    return os.path.realpath(os.path.abspath(path))


def resolve_local_media_path(path: str, config_dir: str) -> str:
    """Абсолютный путь: относительный считается от каталога конфигурации HA."""
    raw = (path or "").strip()
    if not raw:
        return ""
    if not os.path.isabs(raw):
        raw = os.path.join(config_dir, raw)
    return _realpath(raw)


def _is_under_root(real_path: str, root: str) -> bool:
    try:
        common = os.path.commonpath([real_path, _realpath(root)])
    except ValueError:
        return False
    return common == _realpath(root)


def _is_yaml_filename(path: str) -> bool:
    """Файл с расширением .yaml/.yml без учёта регистра."""
    _, ext = os.path.splitext(path)
    return ext.lower() in _YAML_EXTENSIONS


def config_yaml_send_blocked(path: str, config_dir: str) -> bool:
    """YAML внутри каталога конфигурации HA отправлять нельзя."""
    real = resolve_local_media_path(path, config_dir)
    if not real:
        return False
    return _is_under_root(real, config_dir) and _is_yaml_filename(real)


def _hass_allows_resolved_path(hass: HomeAssistant | None, real_path: str) -> bool:
    """Штатный allowlist HA: www, media_dirs и allowlist_external_dirs."""
    if hass is None or not real_path:
        return False
    checker = getattr(getattr(hass, "config", None), "is_allowed_path", None)
    if not callable(checker):
        return False
    try:
        # Строго True: у MagicMock вызов вернёт другой Mock, его нельзя считать разрешением.
        return checker(real_path) is True
    except Exception:
        return False


def local_media_path_is_allowed(
    path: str,
    config_dir: str,
    hass: HomeAssistant | None = None,
) -> bool:
    """Локальный файл: allowlist HA (media, www, allowlist_external_dirs) или наш временный max_notify_*.

    Весь каталог конфигурации не разрешён: там лежат .storage, база и secrets.yaml.
    """
    real = resolve_local_media_path(path, config_dir)
    if not real:
        return False
    if _is_under_root(real, config_dir) and _is_yaml_filename(real):
        return False
    tmp_root = tempfile.gettempdir()
    if _is_under_root(real, tmp_root) and os.path.basename(real).startswith(
        TEMP_MEDIA_PREFIX
    ):
        return True
    return _hass_allows_resolved_path(hass, real)


def ensure_local_media_sources_allowed(
    hass: HomeAssistant, sources: list[str]
) -> None:
    """Отклонить локальные пути вне штатного allowlist HA."""
    config_dir = getattr(getattr(hass, "config", None), "config_dir", None)
    if not isinstance(config_dir, str) or not config_dir:
        return
    for src in sources:
        if not isinstance(src, str):
            continue
        val = src.strip()
        if not val or val.startswith(("http://", "https://")):
            continue
        if local_media_path_is_allowed(val, config_dir, hass):
            continue
        if config_yaml_send_blocked(val, config_dir):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="service_local_config_yaml_blocked",
                translation_placeholders={"path": val},
            )
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="service_local_file_outside_config",
            translation_placeholders={
                "path": val,
                "config_dir": config_dir,
            },
        )


def media_url_insecure_reasons(url: str) -> list[str]:
    """Причины предупреждения: http, частный/loopback IP, localhost."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return []
    reasons: list[str] = []
    if parsed.scheme == "http":
        reasons.append("http")
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        return reasons
    if host in _LOCAL_HOSTS or host.endswith(".local") or host.endswith(".lan"):
        reasons.append("local_name")
        return reasons
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return reasons
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_unspecified
    ):
        reasons.append("private_ip")
    return reasons


def warn_insecure_media_url(hass: HomeAssistant, url: str) -> None:
    """WARNING в лог и запись в «Проблемы»: http или адрес в локальной сети. Это не ошибка."""
    reasons = media_url_insecure_reasons(url)
    if not reasons:
        return
    parsed = urlparse(url)
    host = parsed.hostname or "?"
    _LOGGER.warning(
        "Это не ошибка, отправка продолжается. Проверьте, что ссылка ведёт "
        "на ваш локальный файл или устройство в локальной сети: схема=%s хост=%s "
        "причины=%s",
        parsed.scheme,
        host,
        ",".join(reasons),
    )
    registry = ir.async_get(hass)
    existing = getattr(registry, "async_get_issue", lambda *_a, **_k: None)(
        DOMAIN, ISSUE_INSECURE_MEDIA_URL
    )
    if existing:
        return
    _create_insecure_url_issue(hass, automations_list="—")


def _format_hits(hits: list[tuple[str, str]], *, empty: str) -> str:
    if not hits:
        return empty
    lines: list[str] = []
    for label, source in hits[:20]:
        lines.append(f"{label}: {source}")
    if len(hits) > 20:
        lines.append("…")
    return "\n".join(lines)


def _action_name(node: dict[str, Any]) -> str:
    raw = node.get("action") or node.get("service")
    return str(raw).strip() if raw else ""


def _collect_file_values(node: Any, into: list[str]) -> None:
    if isinstance(node, list):
        for item in node:
            _collect_file_values(item, into)
        return
    if not isinstance(node, dict):
        return
    for key, value in node.items():
        key_s = str(key)
        if key_s in _FILE_VALUE_KEYS:
            if isinstance(value, str) and value.strip():
                into.append(value.strip())
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, str) and item.strip():
                        into.append(item.strip())
        else:
            _collect_file_values(value, into)


def _walk_actions_for_files(
    node: Any, *, label: str, into: list[tuple[str, str]]
) -> None:
    if isinstance(node, list):
        for item in node:
            _walk_actions_for_files(item, label=label, into=into)
        return
    if not isinstance(node, dict):
        return
    action = _action_name(node)
    data = node.get("data")
    if action in _MAX_NOTIFY_FILE_ACTIONS or (
        action.startswith("notify.") and isinstance(data, dict)
    ):
        files: list[str] = []
        _collect_file_values(node, files)
        for src in files:
            into.append((label, src))
    for value in node.values():
        if value is data:
            continue
        _walk_actions_for_files(value, label=label, into=into)
    if isinstance(data, (dict, list)) and action not in _MAX_NOTIFY_FILE_ACTIONS:
        if not (isinstance(action, str) and action.startswith("notify.")):
            _walk_actions_for_files(data, label=label, into=into)


def _entity_label(entity: Any) -> str:
    name = getattr(entity, "name", None) or getattr(entity, "friendly_name", None)
    eid = getattr(entity, "entity_id", None)
    if name and eid:
        return f"{name} ({eid})"
    return str(name or eid or "automation")


def _iter_domain_entities(hass: HomeAssistant, domain: str) -> list[Any]:
    component = hass.data.get(domain) if isinstance(hass.data, dict) else None
    entities = getattr(component, "entities", None)
    if entities is None:
        return []
    try:
        return list(entities)
    except TypeError:
        return []


def collect_media_sources_from_automations(
    hass: HomeAssistant,
) -> list[tuple[str, str]]:
    """Пары (имя сценария, путь/URL) из автоматизаций и скриптов."""
    hits: list[tuple[str, str]] = []
    for domain in ("automation", "script"):
        for entity in _iter_domain_entities(hass, domain):
            raw = getattr(entity, "raw_config", None)
            if not isinstance(raw, dict):
                continue
            _walk_actions_for_files(raw, label=_entity_label(entity), into=hits)
    return hits


def _split_hits_for_issues(
    hass: HomeAssistant, hits: list[tuple[str, str]]
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    config_dir = getattr(getattr(hass, "config", None), "config_dir", None)
    if not isinstance(config_dir, str) or not config_dir:
        config_dir = "/config"
    outside: list[tuple[str, str]] = []
    insecure: list[tuple[str, str]] = []
    for label, src in hits:
        if src.startswith(("http://", "https://")):
            if media_url_insecure_reasons(src):
                insecure.append((label, src))
            continue
        if not local_media_path_is_allowed(src, config_dir, hass):
            outside.append((label, src))
    return outside, insecure


def _create_local_path_issue(hass: HomeAssistant, automations_list: str) -> None:
    ir.async_create_issue(
        hass,
        DOMAIN,
        ISSUE_LOCAL_MEDIA_PATH,
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="local_media_only_config",
        translation_placeholders={"automations_list": automations_list},
    )


def _create_insecure_url_issue(hass: HomeAssistant, automations_list: str) -> None:
    ir.async_create_issue(
        hass,
        DOMAIN,
        ISSUE_INSECURE_MEDIA_URL,
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="insecure_media_url",
        translation_placeholders={"automations_list": automations_list or "—"},
    )


def publish_media_security_issues(hass: HomeAssistant) -> None:
    """Записи в «Проблемы» после обновления: недопустимые пути и небезопасные URL."""
    hits = collect_media_sources_from_automations(hass)
    outside, insecure = _split_hits_for_issues(hass, hits)
    dash = "—"
    _create_local_path_issue(hass, _format_hits(outside, empty=dash))
    _create_insecure_url_issue(hass, _format_hits(insecure, empty=dash))


def async_schedule_media_security_issues(hass: HomeAssistant) -> None:
    """Один раз после старта HA, когда автоматизации уже загружены."""
    if hass.data.get(_DATA_FLAG):
        return
    hass.data[_DATA_FLAG] = True

    async def _run(_event: Event | None = None) -> None:
        publish_media_security_issues(hass)

    if getattr(hass, "is_running", False):
        hass.async_create_task(_run())
        return
    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, _run)
