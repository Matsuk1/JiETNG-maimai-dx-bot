"""User settings and upload-only import tokens."""

import logging
import os

from flask import jsonify, redirect, render_template, request

from modules.api import parse_int
from modules.clients import current_client
from modules.config_loader import BG_DIR
from modules.i18n import DEFAULT_WEB_LANGUAGE, language_catalog, normalize_language
from modules.i18n import error_page as _error_page
from modules.images.skins import DEFAULT_USER_SKIN, available_skins, normalize_skin
from modules.import_token_manager import (
    create_import_token,
    delete_revoked_import_token,
    list_import_tokens,
    revoke_import_token,
)
from modules.platform import service
from modules.portal_navigation import editor_context, words
from modules.user_db import get_user
from modules.user_manager import (
    can_open_settings,
    custom_background_names,
    edit_user_value,
    has_full_account,
    shares_scores,
)

logger = logging.getLogger(__name__)


def website_settings():
    if "token" in request.args or "settings_token" in request.args:
        if request.method == "GET":
            return redirect("/player/settings", 303)
        return jsonify(error="Expired settings link"), 410
    profile = service.browser_profile()
    if not profile and request.method == "GET":
        return redirect("/player/settings", 303)
    if not profile or (request.method == "POST" and request.form.get("profile_id") != profile.id):
        return _error_page(words("账号关联已改变，请重新登录"), status=401)
    user_id = profile.uid
    user_data = get_user(user_id) or {}

    if not can_open_settings(user_data):
        error_messages = language_catalog("main.account_not_linked")
        user_language = normalize_language(user_data.get("language"), DEFAULT_WEB_LANGUAGE)
        return _error_page(error_messages, user_language)

    custom_bg_filenames = custom_background_names(user_id)

    if request.method == "POST":
        user_language = normalize_language(
            request.form.get("language", user_data.get("language")),
            DEFAULT_WEB_LANGUAGE,
        )
        user_timezone = request.form.get("timezone", "9")
        bg_files_str = request.form.get("bg_files", "")
        bg_blur_raw = request.form.get("bg_blur", user_data.get("bg_blur", 20))
        bg_overlay_raw = request.form.get("bg_overlay", user_data.get("bg_overlay", 40))
        participate_global_ranking = request.form.get("participate_global_ranking") == "1"
        allow_mention_score_query = request.form.get("allow_mention_score_query") == "1"

        timezone_int = parse_int(user_timezone, 9)

        # 解析背景图列表
        if bg_files_str.strip():
            bg_files_list = [f.strip() for f in bg_files_str.split(",") if f.strip()]
        else:
            bg_files_list = []

        # Old browser tabs can still submit the owner's previous slot names.
        aliases = dict(zip((f"jietnguser_{user_id}{tail}.webp" for tail in ("", "_2")), custom_bg_filenames, strict=False))
        bg_files_list = [aliases.get(name, name) for name in bg_files_list
                         if not name.startswith("jietnguser_") or name in aliases or name in custom_bg_filenames]

        # 处理背景图开关
        bg_enabled = request.form.get("bg_enabled_hidden", "0") == "1"

        bg_blur = parse_int(bg_blur_raw, 20, 0, 40)
        bg_overlay = parse_int(bg_overlay_raw, 40, 0, 120)

        image_skin = normalize_skin(
            request.form.get("image_skin", user_data.get("image_skin", DEFAULT_USER_SKIN))
        )

        # 保存设置
        edit_user_value(user_id, "image_skin", image_skin)
        edit_user_value(user_id, "language", user_language)
        edit_user_value(user_id, "timezone", timezone_int)
        edit_user_value(user_id, "bg_files", bg_files_list)
        edit_user_value(user_id, "bg_enabled", bg_enabled)
        edit_user_value(user_id, "bg_blur", bg_blur)
        edit_user_value(user_id, "bg_overlay", bg_overlay)
        edit_user_value(user_id, "participate_global_ranking", participate_global_ranking)
        edit_user_value(user_id, "allow_mention_score_query", allow_mention_score_query)
        current_client().account_updated(user_id, get_user(user_id))

        if request.headers.get("X-JiETNG-Fragment") == "settings":
            from modules.platform.locale import translate

            return jsonify(saved=translate("已保存", user_language))
        return render_template("success.html", language=user_language, mode="settings")

    # GET: 准备数据
    user_language = normalize_language(user_data.get("language"), DEFAULT_WEB_LANGUAGE)

    # 扫描背景图目录
    try:
        other_bg_files = sorted(
            [
                f
                for f in os.listdir(BG_DIR)
                if f.lower().endswith(('.png', '.jpg', '.jpeg', '.webp')) and not f.startswith('jietnguser_')
            ]
        )
        existing_custom_bg_files = [
            filename for filename in custom_bg_filenames if os.path.exists(os.path.join(BG_DIR, filename))
        ]
        all_bg_files = existing_custom_bg_files + other_bg_files
    except OSError:
        logger.exception("[Settings] Failed to scan background directory")
        all_bg_files = []
        existing_custom_bg_files = []

    user_bg_files = user_data.get("bg_files", [])
    bg_enabled = user_data.get("bg_enabled", False)
    bg_blur = parse_int(user_data.get("bg_blur"), 20, 0, 40)
    bg_overlay = parse_int(user_data.get("bg_overlay"), 40, 0, 120)

    return render_template(
        "settings.html",
        **editor_context(user_language, "settings", settings_entry="preferences" if has_full_account(user_data) else "imports"),
        profile_id=profile.id,
        user_language=user_language,
        image_skins=available_skins(),
        image_skin=normalize_skin(user_data.get("image_skin", DEFAULT_USER_SKIN)),
        timezone=user_data.get('timezone', 9),
        bg_files=all_bg_files,
        user_bg_files=user_bg_files,
        bg_enabled=bg_enabled,
        bg_blur=bg_blur,
        bg_overlay=bg_overlay,
        participate_global_ranking=user_data.get("participate_global_ranking", True) is not False,
        allow_mention_score_query=shares_scores(user_data),
        custom_bg_filenames=existing_custom_bg_files,
        import_tokens=list_import_tokens(user_id) or [],
    )


def settings_owner():
    """Check both the session and the page that initiated this write, including stale tabs."""
    if "token" in request.args or "settings_token" in request.args:
        return None
    profile = service.browser_profile()
    if not profile or request.headers.get("X-JiETNG-Profile") != profile.id:
        return None
    return profile.uid if can_open_settings(get_user(profile.uid) or {}) else None


def manage_import_tokens():
    """Manage upload-only credentials for the signed-in player."""
    user_id = settings_owner()
    if not user_id:
        return jsonify(error="Authentication required"), 401

    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        note = str(data.get("title") or data.get("note") or "").strip()[:120] or "custom"
        result = create_import_token(user_id, note=note)
        if not result:
            return jsonify({"error": "User not found"}), 404
        return jsonify(
            {
                "success": True,
                "user_id": user_id,
                "token_id": result["token_id"],
                "token": result["token"],
                "note": result["note"],
                "created_at": result["created_at"],
                "message": "Import token generated. This token is shown only once.",
            }
        ), 201

    data = request.get_json(silent=True) or {}
    token_id = data.get("token_id")
    if not token_id:
        return jsonify({"error": "Missing parameter", "message": "token_id is required"}), 400
    if data.get("action") == "delete":
        deleted = delete_revoked_import_token(user_id, token_id)
        if not deleted:
            return jsonify(
                {"error": "Token not found", "message": "Only revoked import tokens can be deleted"}
            ), 404
        return jsonify({"success": True, "user_id": user_id, "token_id": token_id, "deleted": True})
    revoked = revoke_import_token(user_id, token_id=token_id)
    if not revoked:
        return jsonify({"error": "Token not found", "message": "No active import token was revoked"}), 404
    return jsonify({"success": True, "user_id": user_id, "token_id": token_id, "revoked": revoked})
