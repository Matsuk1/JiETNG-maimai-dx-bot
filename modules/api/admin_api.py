"""Admin routes, authentication and dashboard services."""

import json
import logging
import os
import queue
import re
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
from functools import wraps
from typing import Callable

from flask import Blueprint, jsonify, redirect, render_template, request, session
from werkzeug.exceptions import RequestEntityTooLarge

from modules.api import admin_content, admin_monitor, admin_operations, json_body
from modules.api.admin_users import create_edit_user_handler
from modules.catalog.checks import catalog_status, start_catalog_update
from modules.clients import current_client
from modules.config_loader import (
    ADMIN_PASSWORD,
    DXDATA_FILE,
    DXDATA_URL,
    LOG_FILE,
    read_dxdata,
)
from modules.event_tracker import get_hourly_stats
from modules.logging_config import read_log_tail
from modules.maimai import jp_access
from modules.monitoring.codex_agent import (
    release_codex_session,
    verify_service_bridge_token,
)
from modules.task_runtime import enqueue_tracked
from modules.user_db import (
    get_all_user_ids,
    get_user,
    load_all_users,
    load_user_page,
    update_user_fields,
    user_exists,
)
from modules.user_manager import (
    delete_user,
    nickname_cache,
    nickname_cache_lock,
)

logger = logging.getLogger(__name__)

admin_api = Blueprint("admin_api", __name__)

CSRF_EXEMPT_ENDPOINTS = (
    "admin_trigger_update",
    "admin_create_notice",
    "admin_update_notice",
    "admin_delete_notice",
    "admin_publish_notice",
    "notice_vote",
    "admin_create_tip_ads",
    "admin_put_tip_ads",
    "admin_delete_tip_ads",
    "admin_backgrounds",
    "admin_delete_background",
    "admin_edit_user",
    "admin_delete_user",
    "admin_clear_cache",
    "admin_get_user_data",
    "admin_load_nicknames",
    "admin_delete_backup",
    "admin_update_dxdata",
    "admin_create_backup",
    "admin_clear_notifications",
)


@dataclass(frozen=True)
class AdminServices:
    overview: Callable
    nickname: Callable
    fallback_nickname: Callable
    update_task: Callable
    task_queue: object
    task_tracking: dict
    task_tracking_lock: object


_services: AdminServices | None = None


def configure_admin_api(**services):
    global _services
    _services = AdminServices(**services)


def check_admin_auth():
    if session.get("admin_authenticated", False):
        return True
    return request.remote_addr in {"127.0.0.1", "::1"} and verify_service_bridge_token(
        request.headers.get("X-JiETNG-Monitor-Token", "")
    )


def require_admin(view):
    """Apply the shared admin check before running a protected endpoint."""

    @wraps(view)
    def authenticated_view(*args, **kwargs):
        if not check_admin_auth():
            return jsonify({'error': 'Unauthorized'}), 401
        return view(*args, **kwargs)

    return authenticated_view


def _admin_error_boundary(view):
    @wraps(view)
    def guarded_view(*args, **kwargs):
        try:
            return view(*args, **kwargs)
        except RequestEntityTooLarge:
            raise
        except Exception as exc:
            logger.exception("[Admin] %s failed", view.__name__)
            return jsonify({'success': False, 'message': str(exc)}), 500

    return guarded_view


def _register_admin(path, view, *methods):
    """Protect views defined outside this blueprint, preserving their endpoint names."""
    admin_api.add_url_rule(path, view_func=require_admin(view), methods=methods)


@admin_api.before_request
def dashboard_origin():
    expected = os.getenv("JIETNG_DASHBOARD_HOST")
    if not expected or not request.path.startswith('/admin/'):
        return
    if request.host != expected:
        if request.remote_addr in {"127.0.0.1", "::1"} and verify_service_bridge_token(
            request.headers.get("X-JiETNG-Monitor-Token", "")
        ):
            return
        return jsonify(error="Not found"), 404
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("Origin") != "https://" + expected:
        return jsonify(error="Forbidden"), 403


@admin_api.route("/admin/panel", methods=["GET", "POST"])
def admin_panel():
    if request.method == "POST":
        from modules.platform import control, store
        if control.active():
            try:
                store.limit("admin-login:" + str(request.remote_addr), 8, 300)
            except store.TooMany:
                return render_template("admin_login.html", error="尝试次数过多，请稍后重试"),429
        password = request.form.get("password", "")

        if password and password == ADMIN_PASSWORD:
            session.clear()
            session['admin_authenticated'] = True
            session.permanent = False
            return redirect("/" if request.host == os.getenv("JIETNG_DASHBOARD_HOST") else "/admin/panel")
        else:
            return render_template("admin_login.html", error="密码不正确")

    if not check_admin_auth():
        return render_template("admin_login.html")

    force_refresh = bool(request.args.get('refresh'))
    stats = _services.overview(force_refresh=force_refresh)

    logs = ""
    try:
        logs = read_log_tail(LOG_FILE)
    except Exception as e:
        logs = f"Error reading logs: {e}"

    from modules.platform.channels import connected_providers

    return render_template("admin_panel.html", total_users=stats["total_users"], stats=stats, logs=logs,
                           connected_providers=connected_providers())


@admin_api.route("/admin/api/overview", methods=["GET"])
@require_admin
def admin_api_overview():
    force_refresh = bool(request.args.get("refresh"))
    return jsonify({"success": True, "stats": _services.overview(force_refresh=force_refresh)})


@admin_api.route("/admin/logout", methods=["GET"])
def admin_logout():
    owner_id = session.pop("ai_monitor_owner_id", "")
    for conversation_id in session.pop("ai_monitor_conversations", []):
        release_codex_session(f"{owner_id}:{conversation_id}")
    session.pop('admin_authenticated', None)
    return redirect("/" if request.host == os.getenv("JIETNG_DASHBOARD_HOST") else "/admin/panel")


@admin_api.route("/admin/api/hourly", methods=["GET"])
@require_admin
def admin_api_hourly():
    date_str = request.args.get("date", "")
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date_str):
        return jsonify({"error": "Invalid date format, use YYYY-MM-DD"}), 400
    return jsonify(get_hourly_stats(date_str))


@admin_api.route("/admin/api/tasks", methods=["GET"])
@require_admin
def admin_api_tasks():
    with _services.task_tracking_lock:
        tracking = deepcopy(_services.task_tracking)
    return jsonify(
        {
            "success": True,
            "running": tracking.get("running", []),
            "queued": tracking.get("queued", []),
            "completed": tracking.get("completed", [])[:20],
        }
    )


@admin_api.route("/admin/api/users", methods=["GET"])
@require_admin
def admin_api_users():

    try:
        limit = max(1, min(100, int(request.args.get("limit", 50))))
        offset = max(0, int(request.args.get("offset", 0)))
    except ValueError:
        return jsonify({"success": False, "message": "Invalid pagination"}), 400

    query = request.args.get("q", "").strip().lower()
    rows, total = load_user_page(
        offset=offset,
        limit=limit,
        query=query,
        fallback_nickname=_services.fallback_nickname,
    )
    page = [
        {
            "user_id": user_id,
            "account_id": account_id,
            "line_id": line_id,
            "nickname": nickname,
            "json_str": json.dumps(user_info, indent=2, ensure_ascii=False),
        }
        for user_id, nickname, user_info, account_id, line_id in rows
    ]
    return jsonify(
        {
            "success": True,
            "users": page,
            "total": total,
            "offset": offset,
            "limit": limit,
            "has_more": offset + limit < total,
        }
    )


@admin_api.route("/admin/trigger_update", methods=["POST"])
@require_admin
def admin_trigger_update():
    from modules.user_db import get_user_field

    data = json_body()
    user_id = data.get('user_id')

    if not user_id:
        return jsonify({'error': 'User ID required'}), 400

    if jp_access.paused() and (get_user_field(user_id, "version") or "jp") == "jp":
        return jsonify(success=False, message=jp_access.MESSAGE, error=jp_access.MESSAGE), 429

    try:
        enqueue_tracked(
            _services.task_queue,
            _services.update_task,
            (user_id,),
            lane="admin_update",
            name="async_admin_maimai_update_task",
            user_id=user_id,
            nickname=_services.nickname(user_id, use_cache=True),
            tracking=_services.task_tracking,
            lock=_services.task_tracking_lock,
        )
        return jsonify({'success': True, 'message': f'Update task queued for user {user_id}'})
    except queue.Full:
        return jsonify({'success': False, 'message': 'Task queue is full'}), 503
    except Exception as e:
        logger.error(f"[Admin] ✗ Trigger update error: user_id={user_id}, error={e}")
        return jsonify({'success': False, 'message': str(e)}), 500


@admin_api.route("/admin/get_logs", methods=["GET"])
@require_admin
def admin_get_logs():

    try:
        logs = read_log_tail(LOG_FILE)
        return jsonify({'logs': logs})
    except Exception as e:
        return jsonify({'logs': f'Error reading logs: {e}'})


def admin_ai_monitor_query():
    return admin_monitor.submit_query(_services.overview)


_register_admin('/admin/api/ai-monitor/query', admin_ai_monitor_query, 'POST')
_register_admin(
    '/admin/api/ai-monitor/query/<job_id>', admin_monitor.admin_ai_monitor_result, 'GET', 'DELETE'
)
_register_admin('/admin/api/ai-monitor/session', admin_monitor.admin_ai_monitor_reset_session, 'DELETE')
_register_admin('/admin/api/ai-monitor/image', admin_monitor.admin_ai_monitor_image, 'GET')
_register_admin('/admin/get_notices', _admin_error_boundary(admin_content.admin_get_notices), 'GET')
_register_admin('/admin/create_notice', _admin_error_boundary(admin_content.admin_create_notice), 'POST')
_register_admin('/admin/update_notice', _admin_error_boundary(admin_content.admin_update_notice), 'POST')
_register_admin('/admin/delete_notice', _admin_error_boundary(admin_content.admin_delete_notice), 'POST')
_register_admin('/admin/publish_notice', _admin_error_boundary(admin_content.admin_publish_notice), 'POST')
_register_admin('/admin/get_notice_stats', _admin_error_boundary(admin_content.admin_get_notice_stats), 'GET')

admin_api.add_url_rule(
    '/linebot/notice_vote', view_func=_admin_error_boundary(admin_content.notice_vote), methods=['POST']
)
_register_admin('/admin/tip_ads', _admin_error_boundary(admin_content.admin_get_tip_ads), 'GET')
_register_admin('/admin/tip_ads/<tip_ad_id>', _admin_error_boundary(admin_content.admin_get_tip_ad), 'GET')
_register_admin('/admin/tip_ads', _admin_error_boundary(admin_content.admin_create_tip_ads), 'POST')
_register_admin('/admin/tip_ads/<tip_ad_id>', _admin_error_boundary(admin_content.admin_put_tip_ads), 'PUT')
_register_admin(
    '/admin/tip_ads/<tip_ad_id>', _admin_error_boundary(admin_content.admin_delete_tip_ads), 'DELETE'
)
_register_admin(
    '/admin/backgrounds', _admin_error_boundary(admin_operations.admin_backgrounds), 'GET', 'POST'
)
_register_admin(
    '/admin/backgrounds/<filename>', _admin_error_boundary(admin_operations.admin_delete_background), 'DELETE'
)

# ==================== 用户管理 API ====================

admin_edit_user = create_edit_user_handler(
    check_admin_auth=check_admin_auth,
    read_body=json_body,
    user_exists=user_exists,
    update_user_fields=update_user_fields,
)

admin_api.add_url_rule("/admin/edit_user", view_func=admin_edit_user, methods=["POST"])


@admin_api.route("/admin/delete_user", methods=["POST"])
@require_admin
@_admin_error_boundary
def admin_delete_user():

    data = json_body()
    user_id = data.get('user_id')

    if not user_id:
        return jsonify({'success': False, 'message': 'User ID required'}), 400

    if not user_exists(user_id):
        return jsonify({'success': False, 'message': f'User {user_id} not found'}), 404
    current_client().account_removed(user_id)
    from modules.user_db import ProtectedAccount

    try:
        delete_user(user_id)
    except ProtectedAccount as exc:
        return {"success": False, "message": str(exc)}, 409
    logger.info("[Admin] User deleted: user_id=%s", user_id)
    return jsonify({'success': True, 'message': f'User {user_id} deleted successfully'})


@admin_api.route("/admin/clear_cache", methods=["POST"])
@require_admin
@_admin_error_boundary
def admin_clear_cache():
    with nickname_cache_lock:
        cache_size = len(nickname_cache)
        nickname_cache.clear()
    logger.info("[Admin] Nickname cache cleared: entries=%s", cache_size)
    return jsonify({'success': True, 'message': f'Cache cleared ({cache_size} entries)'})


@admin_api.route("/admin/get_user_data", methods=["POST"])
@require_admin
@_admin_error_boundary
def admin_get_user_data():

    data = json_body()
    user_id = data.get('user_id')

    if not user_id:
        return jsonify({'success': False, 'message': 'User ID required'}), 400

    user_info = get_user(user_id)
    if not user_info:
        return jsonify({'success': False, 'message': f'User {user_id} not found'}), 404
    return jsonify(
        {
            'success': True,
            'nickname': _services.nickname(user_id, use_cache=False),
            'json_str': json.dumps(user_info, indent=2, ensure_ascii=False),
            'user_data': user_info,
        }
    )


@admin_api.route("/admin/load_nicknames", methods=["POST"])
@require_admin
@_admin_error_boundary
def admin_load_nicknames():
    refresh = bool(json_body().get('refresh'))
    if refresh:
        nicknames = {user_id: _services.nickname(user_id, use_cache=False) for user_id in get_all_user_ids()}
    else:
        nicknames = {
            user_id: data.get('nickname') or _services.fallback_nickname(user_id)
            for user_id, data in load_all_users().items()
        }
    return jsonify({'success': True, 'nicknames': nicknames, 'count': len(nicknames), 'refreshed': refresh})


_register_admin('/admin/backups', _admin_error_boundary(admin_operations.admin_create_backup), 'POST')
_register_admin('/admin/get_backups', _admin_error_boundary(admin_operations.admin_get_backups), 'GET')
_register_admin(
    '/admin/download_backup', _admin_error_boundary(admin_operations.admin_download_backup), 'GET'
)
_register_admin('/admin/delete_backup', _admin_error_boundary(admin_operations.admin_delete_backup), 'POST')


@admin_api.route("/admin/dxdata_status", methods=["GET"])
@require_admin
@_admin_error_boundary
def admin_dxdata_status():
    songs, versions = read_dxdata()
    song_types = Counter(song['type'] for song in songs)
    sheets = [sheet for song in songs if song['type'] != 'utage' for sheet in song['sheets']]
    return jsonify(
        {
            'songs': {'total': len(songs), **{kind: song_types[kind] for kind in ('std', 'dx', 'utage')}},
            'sheets': {
                'total': len(sheets),
                'jp': sum(bool(sheet['regions'].get('jp')) for sheet in sheets),
                'intl': sum(bool(sheet['regions'].get('intl')) for sheet in sheets),
            },
            'versions': len(versions),
            'update': catalog_status(),
            'version_names': [version.get('abbr', '') for version in versions],
        }
    )


@admin_api.route("/admin/update_dxdata", methods=["POST"])
@require_admin
@_admin_error_boundary
def admin_update_dxdata():
    try:
        start_catalog_update(DXDATA_URL, DXDATA_FILE)
    except ValueError:
        return jsonify(success=False, message="曲库正在更新，请稍后再试"), 409
    return jsonify(success=True, message="已开始更新曲库"), 202


_register_admin('/admin/notifications', admin_operations.admin_get_notifications, 'GET')
_register_admin('/admin/notifications', admin_operations.admin_clear_notifications, 'DELETE')
_register_admin('/admin/vapid-public-key', admin_operations.admin_vapid_public_key, 'GET')
_register_admin('/admin/push-subscription', admin_operations.admin_add_push_subscription, 'POST')
_register_admin('/admin/push-subscription', admin_operations.admin_remove_push_subscription, 'DELETE')
