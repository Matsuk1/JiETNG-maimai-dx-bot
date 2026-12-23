"""Admin service bridge and supported operations."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from modules.config_loader import (
    AI_MONITOR_ENABLED,
    MAIMAI_VERSION,
    PLUGIN_CONFIG,
    R2_ENABLED,
    RICH_MENU_DEFAULT_LANGUAGE,
    RICH_MENU_ENABLED,
    RICH_MENU_MENUS,
    TEMP_VERSION,
    VAPID_PUBLIC_KEY,
)
from modules.monitoring.file_access import PROJECT_ROOT
from modules.monitoring.tool_policy import _bounded, _contains_sensitive_data, _safe_error


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, new_url):
        return None


_BRIDGE_OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    _NoRedirect(),
)


def _bridge_request(
    method: str,
    path: str,
    *,
    query: dict[str, Any] | None = None,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    base_url = os.getenv("JIETNG_MONITOR_BRIDGE_URL", "").rstrip("/")
    token = os.getenv("JIETNG_MONITOR_BRIDGE_TOKEN", "")
    if not base_url or not token:
        return {"error": "live service bridge is unavailable"}
    parsed_base = urllib.parse.urlsplit(base_url)
    if (
        parsed_base.scheme != "http"
        or parsed_base.hostname not in {"127.0.0.1", "::1", "localhost"}
        or parsed_base.username
        or parsed_base.password
        or parsed_base.query
        or parsed_base.fragment
    ):
        return {"error": "live service bridge must use a local HTTP address"}
    url = base_url + path
    if query:
        url += "?" + urllib.parse.urlencode(query)
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        url,
        data=body,
        method=method,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-JiETNG-Monitor-Token": token,
        },
    )
    try:
        with _BRIDGE_OPENER.open(request, timeout=80) as response:
            raw = response.read(2 * 1024 * 1024 + 1)
            status = response.status
    except urllib.error.HTTPError as exc:
        raw = exc.read(2 * 1024 * 1024 + 1)
        status = exc.code
    except (OSError, TimeoutError) as exc:
        return {"error": _safe_error(exc)}
    if len(raw) > 2 * 1024 * 1024:
        return {"error": "service response exceeded the 2MB limit"}
    try:
        result = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {"error": f"service returned a non-JSON response (HTTP {status})"}
    sanitized = _bounded(result)
    if not isinstance(sanitized, dict):
        sanitized = {"result": sanitized}
    sanitized["http_status"] = status
    return sanitized


def inspect_admin_service(
    resource: str,
    item_id: str = "",
    limit: int = 50,
) -> dict[str, Any]:
    """Inspect live admin state without exposing credentials.

    Resources: capabilities, configuration, plugins, overview, tasks, notices,
    notice_stats, tip_ads, backups, dxdata, notifications, or backgrounds. item_id is required for
    notice_stats and optionally selects one tip_ad. Results are recursively redacted.
    """
    resource = resource.strip().lower()
    limit = max(1, min(int(limit), 100))
    item_id = item_id.strip()
    if item_id and not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", item_id):
        return {"error": "item_id is invalid"}
    capabilities = {
        "resources": [
            "configuration",
            "plugins",
            "overview",
            "tasks",
            "notices",
            "notice_stats",
            "tip_ads",
            "backups",
            "dxdata",
            "notifications",
            "backgrounds",
        ],
        "actions": [
            "sync_user",
            "clear_nickname_cache",
            "clear_notifications",
            "create_backup",
            "update_dxdata",
            "create_notice",
            "update_notice",
            "publish_notice",
            "delete_notice",
            "create_tip_ad",
            "update_tip_ad",
            "delete_tip_ad",
        ],
        "excluded": [
            "credentials",
            "tokens",
            "cookies",
            "arbitrary SQL",
            "arbitrary shell",
            "user deletion",
            "account binding",
            "developer-token management",
        ],
    }
    if resource == "capabilities":
        return capabilities

    if resource == "configuration":
        return {
            "maimai_versions": _bounded(MAIMAI_VERSION),
            "temporary_version": _bounded(TEMP_VERSION),
            "rich_menu": {
                "enabled": RICH_MENU_ENABLED,
                "default_language": RICH_MENU_DEFAULT_LANGUAGE,
                "languages": sorted(str(key) for key in RICH_MENU_MENUS),
            },
            "r2_enabled": R2_ENABLED,
            "web_push_configured": bool(VAPID_PUBLIC_KEY),
            "plugins_enabled": bool(PLUGIN_CONFIG.get("enabled", True)),
            "ai_monitor_enabled": AI_MONITOR_ENABLED,
        }
    if resource == "plugins":
        files = []
        for raw_directory in PLUGIN_CONFIG.get("directories") or ["./plugins"]:
            if len(files) >= 100:
                break
            directory = Path(str(raw_directory)).expanduser()
            if not directory.is_absolute():
                directory = PROJECT_ROOT / directory
            try:
                directory = directory.resolve()
                directory.relative_to(PROJECT_ROOT)
            except (OSError, RuntimeError, ValueError):
                continue
            if not directory.is_dir():
                continue
            for path in sorted(directory.rglob("*.py")):
                if path.is_symlink() or any(part.startswith(".") for part in path.parts):
                    continue
                files.append(str(path.relative_to(PROJECT_ROOT)))
                if len(files) >= 100:
                    break
        return {
            "enabled": bool(PLUGIN_CONFIG.get("enabled", True)),
            "files": files,
            "truncated": len(files) == 100,
        }

    if resource == "overview":
        result = _bridge_request("GET", "/admin/api/overview")
    elif resource == "tasks":
        result = _bridge_request("GET", "/admin/api/tasks")
    elif resource == "notices":
        result = _bridge_request("GET", "/admin/get_notices")
    elif resource == "notice_stats":
        if not item_id:
            return {"error": "item_id is required for notice_stats"}
        result = _bridge_request(
            "GET",
            "/admin/get_notice_stats",
            query={"notice_id": item_id},
        )
    elif resource == "tip_ads":
        path = "/admin/tip_ads"
        if item_id:
            path += "/" + urllib.parse.quote(item_id, safe="")
        result = _bridge_request("GET", path)
    elif resource == "backups":
        result = _bridge_request("GET", "/admin/get_backups")
    elif resource == "dxdata":
        result = _bridge_request("GET", "/admin/dxdata_status")
    elif resource == "notifications":
        result = _bridge_request("GET", "/admin/notifications")
    elif resource == "backgrounds":
        result = _bridge_request("GET", "/admin/backgrounds")
    else:
        return {"error": "unsupported resource", **capabilities}

    for key in ("notices", "tip_ads", "backups", "backgrounds", "result"):
        if isinstance(result.get(key), list):
            result[key] = result[key][:limit]
    return result


_SERVICE_ACTION_FIELDS = {
    "sync_user": {"user_id"},
    "clear_nickname_cache": set(),
    "clear_notifications": set(),
    "create_backup": set(),
    "update_dxdata": set(),
    "create_notice": {
        "content",
        "status",
        "voting_enabled",
        "button_type",
        "button_label",
        "button_value",
    },
    "update_notice": {
        "notice_id",
        "content",
        "status",
        "voting_enabled",
        "button_type",
        "button_label",
        "button_value",
        "remove_button",
    },
    "publish_notice": {"notice_id"},
    "delete_notice": {"notice_id"},
    "create_tip_ad": {"type", "text", "enabled", "button_type", "button_label", "button_value"},
    "update_tip_ad": {
        "tip_ad_id",
        "type",
        "text",
        "enabled",
        "button_type",
        "button_label",
        "button_value",
        "remove_button",
    },
    "delete_tip_ad": {"tip_ad_id"},
}

_SERVICE_ITEM_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


def operate_admin_service(
    action: str,
    parameters: dict[str, Any] | None = None,
    confirmed: bool = False,
) -> dict[str, Any]:
    """Run an allow-listed admin action against the live service.

    Only call after the current admin message explicitly requests this exact action,
    then set confirmed=true. Call with confirmed=false to inspect required fields.
    Update actions are partial: send only fields that should change. Localized content
    and button_label dictionaries may contain only the language codes being updated.
    Credentials, tokens, cookies, account binding, user edits, and user deletion are forbidden.
    """
    action = action.strip().lower()
    if action not in _SERVICE_ACTION_FIELDS:
        return {
            "error": "unsupported action",
            "actions": {key: sorted(fields) for key, fields in _SERVICE_ACTION_FIELDS.items()},
        }
    fields = _SERVICE_ACTION_FIELDS[action]
    if not confirmed:
        return {
            "error": "confirmed=true is required after an explicit admin request",
            "action": action,
            "allowed_fields": sorted(fields),
        }
    parameters = dict(parameters or {})
    unexpected = sorted(set(parameters) - fields)
    if unexpected:
        return {"error": "unexpected parameters", "fields": unexpected, "allowed_fields": sorted(fields)}
    if _contains_sensitive_data(parameters):
        return {"error": "sensitive fields are not accepted"}
    if len(json.dumps(parameters, ensure_ascii=False).encode("utf-8")) > 50_000:
        return {"error": "parameters exceed the 50KB limit"}

    if action == "sync_user":
        user_id = str(parameters.get("user_id", "")).strip()
        if not _SERVICE_ITEM_ID.fullmatch(user_id):
            return {"error": "user_id is invalid"}
        parameters["user_id"] = user_id
        method, path, payload = "POST", "/admin/trigger_update", parameters
    elif action == "clear_nickname_cache":
        method, path, payload = "POST", "/admin/clear_cache", {}
    elif action == "clear_notifications":
        method, path, payload = "DELETE", "/admin/notifications", None
    elif action == "create_backup":
        method, path, payload = "POST", "/admin/backups", {}
    elif action == "update_dxdata":
        method, path, payload = "POST", "/admin/update_dxdata", {}
    elif action == "create_notice":
        method, path, payload = "POST", "/admin/create_notice", parameters
    elif action in {"update_notice", "publish_notice", "delete_notice"}:
        notice_id = str(parameters.get("notice_id", "")).strip()
        if not _SERVICE_ITEM_ID.fullmatch(notice_id):
            return {"error": "notice_id is invalid"}
        parameters["notice_id"] = notice_id
        path = {
            "update_notice": "/admin/update_notice",
            "publish_notice": "/admin/publish_notice",
            "delete_notice": "/admin/delete_notice",
        }[action]
        method, payload = "POST", parameters
    else:
        tip_ad_id = str(parameters.pop("tip_ad_id", "")).strip()
        if action == "create_tip_ad":
            method, path, payload = "POST", "/admin/tip_ads", parameters
        else:
            if not _SERVICE_ITEM_ID.fullmatch(tip_ad_id):
                return {"error": "tip_ad_id is invalid"}
            path = "/admin/tip_ads/" + urllib.parse.quote(tip_ad_id, safe="")
            method = "PUT" if action == "update_tip_ad" else "DELETE"
            payload = parameters if method == "PUT" else None

    result = _bridge_request(method, path, payload=payload)
    result["action"] = action
    return result
