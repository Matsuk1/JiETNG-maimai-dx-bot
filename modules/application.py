"""Flask application factory and service wiring for HTTP and LINE."""

import os
from pathlib import Path

from flask import Flask, current_app, g, jsonify, redirect, request, session
from flask_wtf.csrf import CSRFProtect
from werkzeug.exceptions import HTTPException

from languages.browser_errors import error_copy
from modules.api import account, public_files, settings
from modules.api.admin_api import CSRF_EXEMPT_ENDPOINTS, admin_api, configure_admin_api
from modules.api.backgrounds import background_api
from modules.api.image_api import configure_image_api
from modules.api.record_transfer_api import record_transfer_api
from modules.api.web_images import web_image_api
from modules.clients import fallback_nickname, resolve_nickname
from modules.i18n import normalize_language, register_web_i18n
from modules.images.profile import generate_profile, get_user_bg_filter
from modules.maimai_sync import admin_update
from modules.platform import channels, locale, oauth, web
from modules.record_selector import select_records
from modules.runtime import workers
from modules.runtime.status import build_admin_overview_stats
from modules.session_key import load_session_key

SCORE_RECOGNITION_API_MAX_IMAGE_BYTES = int(
    os.getenv("SCORE_RECOGNITION_API_MAX_IMAGE_BYTES", str(20 * 1024**2))
)


def payload_too_large(_error):
    return jsonify(success=False, error="Payload too large", message="Request body is too large"), 413


def http_error(exc):
    g.browser_http_error = True
    return exc.get_response()


def browser_errors(response):
    """Keep form validation in place and never turn API/fragment responses into pages."""
    status = response.status_code
    if status < 400 or request.headers.get("X-JiETNG-Fragment") or response.direct_passthrough:
        return response
    if request.path.startswith(("/api/", "/internal/", "/static/", "/jackets/", "/oauth/token", "/oauth/revoke")):
        return response
    browser = request.accept_mimetypes.best == "text/html" or request.headers.get("Sec-Fetch-Dest") == "document"
    if not browser:
        return response
    if response.is_json:
        if request.endpoint != "oauth.authorize" and status != 413:
            return response
    elif response.mimetype != "text/html" or (response.content_length and not g.get("browser_http_error")):
        return response
    # A failed database connection may have caused this error. Avoid template
    # context processors that read the session's profile or language from SQL.
    code = normalize_language(getattr(g, "player_locale", None) or session.get("ui_lang")
                              or request.accept_languages.best or "zh", "zh")
    words = error_copy(status)[code]
    html = current_app.jinja_env.get_template("error.html").render(language=code, status=status, copy=words)
    response.set_data(html)
    response.content_type = "text/html; charset=utf-8"
    response.headers["Cache-Control"] = "no-store"
    return response


def set_security_headers(response):
    """设置安全响应头。"""
    if request.path.startswith(("/account/", "/linebot/settings", "/linebot/unbind", "/linebot/sega_bind")):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "same-origin"
    # 防止 XSS 攻击
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['X-XSS-Protection'] = '1; mode=block'

    script_src = "'self' 'unsafe-inline'"
    connect_src = "'self'"
    if request.blueprint in ("player", "oauth"):
        script_src = "'self'"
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
        update_task=admin_update,
        task_queue=workers.web_tasks.queue,
        task_tracking=workers.task_tracking,
        task_tracking_lock=workers.task_tracking_lock,
    )
    configure_image_api(
        background_filter=get_user_bg_filter,
        generate_profile=generate_profile,
        select_records=select_records,
    )


def _register_routes(app):
    """Preserve legacy endpoint names used by templates, url_for and CSRF checks."""
    app.add_url_rule('/static/admin-icon.png', view_func=public_files.admin_pwa_icon)
    app.add_url_rule('/sw.js', view_func=public_files.service_worker)
    app.add_url_rule('/linebot/img/<image_id>', view_func=public_files.serve_image, methods=['GET'])
    app.add_url_rule(
        '/linebot/export/<file_id>/<friendly_name>', view_func=public_files.serve_export, methods=['GET']
    )
    app.add_url_rule('/account/bind', view_func=account.website_segaid_bind, methods=['GET', 'POST'])
    app.add_url_rule('/account/settings', view_func=settings.website_settings, methods=['GET', 'POST'])
    app.add_url_rule(
        '/account/settings/import_tokens', view_func=settings.manage_import_tokens, methods=['POST', 'DELETE']
    )

    # Bookmarks and old chat messages can only open the current viewer's own page.
    @app.get("/linebot/sega_bind")
    def legacy_binding():
        return redirect("/player/bind", 303)

    @app.get("/linebot/settings")
    @app.get("/linebot/unbind")
    @app.get("/account/unbind")
    def legacy_account_settings():
        return redirect("/player/settings", 303)


def create_app(import_name: str = "main") -> Flask:
    """Build the HTTP application without starting workers, models or schedulers."""
    app = Flask(
        import_name,
        root_path=str(Path(__file__).resolve().parents[1]),
        static_folder="assets",
        static_url_path="/static",
    )
    app.secret_key = load_session_key()
    app.config.update(
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.getenv("JIETNG_PUBLIC_URL", "").startswith("https://"),
    )
    if os.getenv("JIETNG_TRUST_PROXY") == "1":
        from werkzeug.middleware.proxy_fix import ProxyFix

        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

    # Allow multipart overhead for OCR or three 5 MiB monitor attachments.
    app.config["MAX_CONTENT_LENGTH"] = max(SCORE_RECOGNITION_API_MAX_IMAGE_BYTES, 15 * 1024**2) + 1024**2
    app.register_error_handler(HTTPException, http_error)
    app.register_error_handler(413, payload_too_large)
    register_web_i18n(app)
    csrf = CSRFProtect(app)
    # V3 OAuth is the only external application API. V2 import is upload-only.
    app.register_blueprint(background_api)
    for blueprint in (web_image_api, record_transfer_api):
        csrf.exempt(blueprint)
        app.register_blueprint(blueprint)

    @app.context_processor
    def player_language():
        return locale.context() if request.blueprint in ("player", "oauth") else {}

    app.register_blueprint(web.web)
    app.register_blueprint(oauth.oauth)
    app.register_blueprint(channels.channels)
    for view in (oauth.token, oauth.revoke, oauth.me, channels.message):
        csrf.exempt(view)
    from modules.api.console import console
    app.register_blueprint(console)
    app.register_blueprint(admin_api)
    for endpoint in CSRF_EXEMPT_ENDPOINTS:
        csrf.exempt(app.view_functions[f"admin_api.{endpoint}"])

    app.after_request(set_security_headers)
    app.after_request(browser_errors)
    _register_routes(app)
    from modules.clients.line.delivery import enabled

    if enabled():
        from modules.clients.line.adapter import line_client

        app.extensions["jietng_client"] = line_client
        app.extensions["channel_clients"] = {"line": line_client}
    if any(os.getenv("JIETNG_" + p.upper() + "_KEY") for p in channels.PROVIDERS):
        from modules.platform.commands import api

        app.register_blueprint(api)
        csrf.exempt(api)
    _configure_services()
    return app
