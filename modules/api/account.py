"""Binding, rebinding and unlinking a SEGA account."""

import asyncio
import logging
from datetime import datetime
from uuid import uuid4

from flask import flash, jsonify, redirect, render_template, request

from modules.api import parse_int
from modules.bindtoken_manager import get_user_id_from_token, get_user_id_from_unbind_token
from modules.clients import current_client
from modules.event_tracker import track_event
from modules.i18n import (
    DEFAULT_LANGUAGE,
    DEFAULT_WEB_LANGUAGE,
    language_catalog,
    normalize_language,
    select_text,
)
from modules.i18n import error_page as _error_page
from modules.import_token_manager import create_import_token
from modules.maimai_sync import fetch_all_aime_candidates, process_sega_credentials
from modules.portal_navigation import editor_context
from modules.user_db import get_user, update_user_fields, user_exists
from modules.user_manager import can_open_settings, has_full_account

logger = logging.getLogger(__name__)


def _aime_preview(user_id, segaid, password, language):
    def error(key, status):
        message = select_text(language_catalog(key), language=language, default_language=DEFAULT_WEB_LANGUAGE)
        return jsonify(success=False, message=message), status

    try:
        candidates = asyncio.run(fetch_all_aime_candidates(user_id, segaid, password))
    except Exception:
        logger.warning("[Auth] Aime lookup unavailable")
        return error("main.candidates_failed", 500)
    if candidates == "RATE_LIMITED":
        return error("main.login_rate_limited", 429)
    if candidates == "MAINTENANCE":
        return error("main.maintenance", 503)
    if not candidates:
        return error("main.invalid_credentials", 401)
    return jsonify(success=True, candidates=candidates)


def website_segaid_bind():
    token = request.args.get("token")
    mode = request.args.get("mode", "bind")
    from modules.portal_navigation import words

    if mode not in ("bind", "rebind"):
        return _error_page(words("链接已使用或已过期，请重新获取"))
    profile_id = None
    if token is None and request.path == "/account/bind" and request.args.get("source") == "player":
        from modules.platform import service, store

        aid = service.require_session()
        profile = store.profile(aid) if aid else None
        if not profile or (request.method == "POST" and request.form.get("profile_id") != profile.id):
            return _error_page(words("账号关联已改变，请重新登录"), status=401)
        user_id, profile_id = profile.uid, profile.id
    else:
        if not token:
            return _error_page(language_catalog("main.token_missing"))
        try:
            user_id = get_user_id_from_token(token)
        except ValueError:
            if request.method=="GET":
                return redirect("/player/bind",303)
            return _error_page(words("链接已使用或已过期，请重新获取"), status=410)
        if not user_exists(user_id):
            return _error_page(words("链接已使用或已过期，请重新获取"), status=410)

    if request.method == "POST":
        bind_type = request.form.get("bind_type", "sega")
        segaid = request.form.get("segaid")
        password = request.form.get("password")
        user_version = request.form.get("ver", "jp")
        if user_version not in ("jp", "intl"):
            user_version = "jp"
        aime = request.form.get("aime", "0")

        # 获取用户数据
        user_data = get_user(user_id) or {}

        if mode == "rebind":
            # rebind 模式下保持现有 timezone 和 language 不变
            user_timezone = str(user_data.get("timezone", 9))
            user_language = normalize_language(user_data.get("language"), DEFAULT_WEB_LANGUAGE)
        else:
            user_timezone = request.form.get("timezone", "9")
            user_language = normalize_language(
                request.form.get("language", user_data.get("language")),
                DEFAULT_WEB_LANGUAGE,
            )

        # 检查用户是否已经绑定账号（仅在 bind 模式下检查）
        has_account = has_full_account(user_data)
        if mode == "bind" and has_account:
            error_messages = language_catalog("main.account_already_bound")
            return _error_page(error_messages, user_language)

        if mode == "bind" and bind_type == "import_token":
            timezone_int = parse_int(user_timezone, 9)

            fields = {
                "language": user_language,
                "timezone": timezone_int,
                "version": user_version,
                "game_revision": str(uuid4()),
                "auth_type": "import_token",
                "import_only": True,
                "import_only_created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
            if not update_user_fields(user_id, fields, revision=user_data.get("game_revision", "legacy")):
                return _error_page(words("绑定保存失败，请重试。"), user_language, 503)
            user_data.update(fields)

            token_result = create_import_token(user_id, note="bookmarklet")
            if not token_result:
                return _error_page("Failed to create import token.", user_language, 500)

            track_event('user_bind', user_id=user_id, metadata={'version': user_version, 'import_only': True})
            current_client().account_updated(user_id, user_data)
            return render_template(
                "success.html",
                language=user_language,
                mode="import_token",
                import_token=token_result["token"],
                import_token_id=token_result["token_id"],
            )

        # 在 rebind 模式下，验证 segaid 必须与现有的一致
        if mode == "rebind":
            if not has_account:
                error_messages = language_catalog("main.account_not_linked")
                return _error_page(error_messages, user_language)

            if segaid != user_data.get('sega_id'):
                error_messages = language_catalog("main.sega_id_immutable")
                return _error_page(error_messages, user_language)

        if not segaid or not password:
            missing_fields_messages = language_catalog("main.fields_required")
            return _error_page(missing_fields_messages, user_language)

        if request.form.get("aime_preview") == "1":
            return _aime_preview(user_id, segaid, password, user_language)

        timezone_int = parse_int(user_timezone, 9)
        aime_int = parse_int(aime, 0)

        result = asyncio.run(
            process_sega_credentials(
                user_id,
                segaid,
                password,
                user_version,
                user_language,
                timezone_int,
                aime_int,
                revision=user_data.get("game_revision", "legacy"),
            )
        )
        if result == "SAVE_FAILED":
            return _error_page(words("绑定保存失败，请重试。"), user_language, 503)
        if result == "RATE_LIMITED":
            return _error_page(language_catalog("main.login_rate_limited"), user_language, 429)
        if result == "MAINTENANCE":
            maintenance_messages = language_catalog("main.maintenance")
            return _error_page(maintenance_messages, user_language, 503)
        elif result:
            notice = "绑定成功，成绩同步未完成，请稍后在首页重试。" if result == "SYNC_INCOMPLETE" else None
            saved = get_user(user_id) or {}
            track_event(
                "user_rebind" if mode == "rebind" else "user_bind",
                user_id=user_id,
                metadata={"version": user_version, "via_token": "registered_via_token" in saved},
            )
            current_client().account_updated(user_id, saved)
            if request.args.get("source") == "player" and request.headers.get("X-JiETNG-Fragment") == "bind":
                from modules.platform import service, store

                aid = service.require_session()
                if aid and store.profile(aid).uid == user_id:
                    if notice:
                        flash(notice)
                    return jsonify(complete=True)
            return render_template(
                "success.html", language=user_language, mode=mode,
                sync_notice=words(notice)[user_language] if notice else None,
            )
        else:
            invalid_credentials_messages = language_catalog("main.invalid_credentials")
            return _error_page(invalid_credentials_messages, user_language, 500)

    # GET 请求时，从用户数据中获取语言设置和其他信息
    user_data = get_user(user_id) or {}
    stored_language = user_data.get("language")
    if stored_language:
        user_language = normalize_language(stored_language, DEFAULT_LANGUAGE)
    else:
        try:
            user_language = normalize_language(current_client().language(user_id), DEFAULT_LANGUAGE)
        except Exception:
            user_language = DEFAULT_LANGUAGE

    # 在 rebind 模式下，传递现有账号数据到模板（不含 timezone/language/权限）
    if mode == "rebind":
        return render_template(
            "bind_form.html",
            **editor_context(user_language, "rebind"),
            profile_id=profile_id,
            user_language=user_language,
            mode="rebind",
            segaid=user_data.get('sega_id', ''),
            password='',
            version=user_data.get('version', 'jp'),
            aime=user_data.get('aime', 0),
        )
    else:
        return render_template(
            "bind_form.html",
            **editor_context(user_language, "bind"),
            profile_id=profile_id,
            user_language=user_language,
            mode="bind",
            version=user_data.get("version", "jp"),
        )


def website_unbind():
    from modules.portal_navigation import words

    token = request.args.get("token") or request.form.get("token")
    if not token:
        return _error_page(language_catalog("main.token_missing"))

    try:
        user_id = get_user_id_from_unbind_token(token)
    except Exception as e:
        logger.error(f"[Unbind] ✗ Token verification failed: error={e}")
        return _error_page(language_catalog("main.unbind_token_invalid"))

    user_data = get_user(user_id) or {}
    user_language = normalize_language(user_data.get("language"), DEFAULT_WEB_LANGUAGE)
    if not can_open_settings(user_data):
        return _error_page(language_catalog("main.no_linked_account"), user_language)

    if request.method == "POST":
        from modules.platform import service, store

        try:
            service.disconnect_game(user_id, request.form.get("game_revision"))
        except store.Invalid:
            return _error_page(words("账号已改变，请刷新页面后重试"), user_language, 409)
        current_client().account_updated(user_id, get_user(user_id) or {})
        track_event('user_unbind', user_id=user_id, metadata={'source': 'web'})
        return render_template("success.html", language=user_language, mode="unbind")

    return render_template(
        "unbind_form.html",
        language=user_language,
        token=token,
        game_revision=user_data.get("game_revision", "legacy"),
        version=user_data.get("version", "-"),
        segaid=user_data.get("sega_id", ""),
        import_only=bool(user_data.get("import_only") or user_data.get("auth_type") == "import_token"),
    )
