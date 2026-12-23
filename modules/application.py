"""Flask application factory and service wiring for HTTP and LINE."""

import os
from pathlib import Path

from flask import Flask, jsonify, request
from flask_wtf.csrf import CSRFProtect

from modules.api import account, liff, line_webhook, public_files, settings
from modules.api.admin_api import CSRF_EXEMPT_ENDPOINTS, admin_api, configure_admin_api
from modules.api.backgrounds import background_api
from modules.api.developer_api import configure_developer_api, developer_api
from modules.api.image_api import configure_image_api, image_api
from modules.api.record_transfer_api import record_transfer_api
from modules.api.score_api import create_score_api
from modules.api.song_api import song_api
from modules.api.web_images import web_image_api
from modules.commands.registry import get_commands
from modules.commands.web_tasks import async_admin_maimai_update_task
from modules.i18n import register_web_i18n
from modules.image_orchestrator import generate_profile, get_user_bg_filter
from modules.line_client import configuration, fallback_nickname, resolve_nickname
from modules.maimai_sync import process_sega_credentials, sync_maimai_user_data
from modules.record_selector import select_records
from modules.runtime import workers
from modules.runtime.status import build_admin_overview_stats
from modules.session_key import load_session_key

SCORE_RECOGNITION_API_MAX_IMAGE_BYTES = int(
    os.getenv("SCORE_RECOGNITION_API_MAX_IMAGE_BYTES", str(20 * 1024**2))
)


def payload_too_large(_error):
    return jsonify(success=False, error="Payload too large", message="Request body is too large"), 413


def set_security_headers(response):
    """设置安全响应头。"""
    # 防止 XSS 攻击
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['X-XSS-Protection'] = '1; mode=block'

    # Content Security Policy. The LIFF bootstrap alone may load LINE's SDK
    # and contact LINE endpoints; keep every other page on the stricter policy.
    if request.path.rstrip('/') == '/linebot/liff':
        script_src = "'self' 'unsafe-inline' https://static.line-scdn.net"
        connect_src = "'self' https://*.line.me https://*.line-scdn.net"
    else:
        script_src = "'self' 'unsafe-inline'"
        connect_src = "'self'"
    response.headers['Content-Security-Policy'] = (
        "default-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        f"script-src {script_src}; "
        f"connect-src {connect_src}; "
        "img-src 'self' data: blob: https:; "
        "font-src 'self' data:;"
    )

    return response


def _configure_services():
    configure_admin_api(
        overview=build_admin_overview_stats,
        nickname=resolve_nickname,
        fallback_nickname=fallback_nickname,
        update_task=async_admin_maimai_update_task,
        task_queue=workers.web_tasks.queue,
        task_tracking=workers.task_tracking,
        task_tracking_lock=workers.task_tracking_lock,
    )
    configure_developer_api(
        configuration=configuration,
        nickname=resolve_nickname,
        process_credentials=process_sega_credentials,
        sync_user_data=sync_maimai_user_data,
        sync_timeout=workers.TASK_TIMEOUT_SECONDS,
    )
    configure_image_api(
        background_filter=get_user_bg_filter,
        generate_profile=generate_profile,
        select_records=select_records,
    )


def _register_routes(app, csrf):
    """Preserve legacy endpoint names used by templates, url_for and CSRF checks."""
    app.extensions["line_handler"] = line_webhook.create_webhook_handler()
    csrf.exempt(line_webhook.linebot_reply)
    app.add_url_rule('/linebot/webhook', view_func=line_webhook.linebot_reply, methods=['POST'])
    app.add_url_rule('/static/admin-icon.png', view_func=public_files.admin_pwa_icon)
    app.add_url_rule('/sw.js', view_func=public_files.service_worker)
    app.add_url_rule('/linebot/add', view_func=public_files.line_add_page, methods=['GET'])
    app.add_url_rule('/linebot/adding', view_func=public_files.line_add_page, methods=['GET'])
    app.add_url_rule('/linebot/img/<image_id>', view_func=public_files.serve_image, methods=['GET'])
    app.add_url_rule(
        '/linebot/export/<file_id>/<friendly_name>', view_func=public_files.serve_export, methods=['GET']
    )
    app.add_url_rule('/linebot/liff', view_func=liff.website_liff_entry, methods=['GET'])
    csrf.exempt(liff.website_liff_session)
    app.add_url_rule('/linebot/liff/session', view_func=liff.website_liff_session, methods=['POST'])
    csrf.exempt(liff.website_liff_client_log)
    app.add_url_rule('/linebot/liff/client-log', view_func=liff.website_liff_client_log, methods=['POST'])
    app.add_url_rule('/linebot/sega_bind', view_func=account.website_segaid_bind, methods=['GET', 'POST'])
    csrf.exempt(account.website_unbind)
    app.add_url_rule('/linebot/unbind', view_func=account.website_unbind, methods=['GET', 'POST'])
    app.add_url_rule('/linebot/settings', view_func=settings.website_settings, methods=['GET', 'POST'])
    csrf.exempt(settings.manage_import_tokens)
    app.add_url_rule(
        '/linebot/settings/import_tokens', view_func=settings.manage_import_tokens, methods=['POST', 'DELETE']
    )
    csrf.exempt(settings.linebot_perms_revoke)
    app.add_url_rule('/linebot/perms/revoke', view_func=settings.linebot_perms_revoke, methods=['POST'])


def create_app(import_name: str = "main") -> Flask:
    """Build the HTTP application without starting workers, models or schedulers."""
    app = Flask(
        import_name,
        root_path=str(Path(__file__).resolve().parents[1]),
        static_folder="assets",
        static_url_path="/static",
    )
    app.secret_key = load_session_key()
    # Allow multipart overhead for OCR or three 5 MiB monitor attachments.
    app.config["MAX_CONTENT_LENGTH"] = max(SCORE_RECOGNITION_API_MAX_IMAGE_BYTES, 15 * 1024**2) + 1024**2
    app.register_error_handler(413, payload_too_large)
    register_web_i18n(app)
    csrf = CSRFProtect(app)
    score_api = create_score_api(SCORE_RECOGNITION_API_MAX_IMAGE_BYTES)
    for blueprint in (
        background_api,
        web_image_api,
        song_api,
        image_api,
        record_transfer_api,
        developer_api,
        score_api,
    ):
        csrf.exempt(blueprint)
        app.register_blueprint(blueprint)
    app.register_blueprint(admin_api)
    for endpoint in CSRF_EXEMPT_ENDPOINTS:
        csrf.exempt(app.view_functions[f"admin_api.{endpoint}"])

    app.after_request(set_security_headers)
    _register_routes(app, csrf)
    get_commands()
    _configure_services()
    return app
