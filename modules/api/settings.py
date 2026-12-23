"""User settings, import tokens and permission revocation."""

import logging
import os

from flask import jsonify, render_template, request

from modules.api import parse_int
from modules.bindtoken_manager import (
    generate_perm_token,
    get_user_id_from_perm_token,
    get_user_id_from_settings_token,
)
from modules.config_loader import BG_DIR
from modules.devtoken_manager import load_dev_tokens, save_dev_tokens
from modules.i18n import DEFAULT_WEB_LANGUAGE, language_catalog, normalize_language
from modules.i18n import error_page as _error_page
from modules.images.skins import DEFAULT_USER_SKIN, available_skins, normalize_skin
from modules.import_token_manager import (
    create_import_token,
    delete_revoked_import_token,
    list_import_tokens,
    revoke_import_token,
)
from modules.rich_menu_manager import link_bound_rich_menu
from modules.user_db import get_user, user_exists
from modules.user_manager import can_open_settings, custom_background_names, edit_user_value

logger = logging.getLogger(__name__)


def website_settings():
    token = request.args.get("token")
    if not token:
        token_missing_message = language_catalog("main.token_missing")
        return _error_page(token_missing_message)

    try:
        user_id = get_user_id_from_settings_token(token)
        if not user_exists(user_id):
            token_invalid_message = language_catalog("main.token_invalid")
            return _error_page(token_invalid_message)
    except Exception as e:
        logger.error(f"[Auth] ✗ Settings token verification failed: error={e}")
        token_invalid_message = language_catalog("main.token_invalid")
        return _error_page(token_invalid_message)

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
        link_bound_rich_menu(user_id, get_user(user_id))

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

    # 权限列表
    dev_tokens = load_dev_tokens()
    owner_token_id = user_data.get('registered_via_token', '')
    perm_list = []
    if owner_token_id and owner_token_id in dev_tokens:
        perm_list.append(
            {
                'token_id': owner_token_id,
                'note': dev_tokens[owner_token_id].get('note', owner_token_id),
                'is_owner': True,
            }
        )
    for tid, tdata in dev_tokens.items():
        if user_id in tdata.get('allowed_users', []):
            perm_list.append(
                {
                    'token_id': tid,
                    'note': tdata.get('note', tid),
                    'is_owner': False,
                }
            )

    return render_template(
        "settings.html",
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
        allow_mention_score_query=user_data.get("allow_mention_score_query", True) is not False,
        custom_bg_filenames=existing_custom_bg_files,
        perm_token=generate_perm_token(user_id),
        perm_list=perm_list,
        import_tokens=list_import_tokens(user_id) or [],
    )


def _settings_user_id_from_request():
    token = request.args.get("token")
    if not token:
        data = request.get_json(silent=True) or {}
        token = data.get("settings_token") or data.get("token")
    if not token:
        return None
    try:
        user_id = get_user_id_from_settings_token(token)
        return user_id if user_exists(user_id) else None
    except ValueError:
        return None


def manage_import_tokens():
    """settings 页面用：生成或撤销用户成绩导入 token。"""
    user_id = _settings_user_id_from_request()
    if not user_id:
        return jsonify({"error": "Invalid token", "message": "Settings token is invalid"}), 401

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


def linebot_perms_revoke():
    data = request.form.to_dict() or request.get_json(force=True, silent=True) or {}
    perm_token = data.get('perm_token', '')
    token_id_to_revoke = data.get('token_id', '')

    try:
        user_id = get_user_id_from_perm_token(perm_token)
    except ValueError:
        return jsonify({"error": "Invalid or expired token"}), 401

    _udata = get_user(user_id)
    if not _udata:
        return jsonify({"error": "User not found"}), 404

    if _udata.get('registered_via_token') == token_id_to_revoke:
        edit_user_value(user_id, "registered_via_token", None, operation=4)
        logger.info(f"[Permission] Web revoke owner: token_id={token_id_to_revoke}, user_id={user_id}")
        return jsonify({"success": True, "revoked_owner": True})

    dev_tokens = load_dev_tokens()
    if token_id_to_revoke not in dev_tokens:
        return jsonify({"error": "Token not found"}), 404

    allowed_users = dev_tokens[token_id_to_revoke].get('allowed_users', [])
    if user_id not in allowed_users:
        return jsonify({"error": "Permission not found"}), 404

    allowed_users.remove(user_id)
    dev_tokens[token_id_to_revoke]['allowed_users'] = allowed_users
    save_dev_tokens(dev_tokens)

    logger.info(f"[Permission] Web revoke: token_id={token_id_to_revoke}, user_id={user_id}")
    return jsonify({"success": True})
