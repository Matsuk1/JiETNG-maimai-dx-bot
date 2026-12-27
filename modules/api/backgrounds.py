"""User settings for selecting, uploading and removing personal backgrounds."""

import base64
import logging
import os
from contextlib import closing

from flask import Blueprint, jsonify, request
from PIL import ImageOps

from modules.bindtoken_manager import get_user_id_from_settings_token
from modules.config_loader import BG_DIR
from modules.images.inputs import BACKGROUND_EXTENSIONS, MAX_BACKGROUND_BYTES, open_background
from modules.user_db import get_user_field, user_exists
from modules.user_manager import custom_background_names, edit_user_value

logger = logging.getLogger(__name__)
background_api = Blueprint("background_api", __name__)
MAX_ENCODED_BYTES = 4 * ((MAX_BACKGROUND_BYTES + 2) // 3)
MAX_REQUEST_BYTES = MAX_ENCODED_BYTES + 64 * 1024  # JSON fields and file name


@background_api.route("/linebot/settings/custom_bg", methods=["POST", "DELETE"])
@background_api.route("/account/settings/custom_bg", methods=["POST", "DELETE"])
def manage_custom_bg():
    """上传或删除用户自定义背景图"""
    token = request.args.get("token")
    if not token:
        return jsonify({"success": False, "message": "Token not provided"}), 400

    try:
        user_id = get_user_id_from_settings_token(token)
        if not user_exists(user_id):
            return jsonify({"success": False, "message": "Invalid token"}), 400
    except ValueError:
        return jsonify({"success": False, "message": "Invalid token"}), 400

    custom_bg_filenames = custom_background_names(user_id)

    if request.method == "DELETE":
        delete_all = request.args.get("all") == "1"
        requested_filename = request.args.get("filename")
        if requested_filename and requested_filename not in custom_bg_filenames:
            return jsonify({"success": False, "message": "Invalid filename"}), 400
        delete_filenames = (
            custom_bg_filenames
            if delete_all
            else [
                requested_filename
                or next(
                    (
                        filename
                        for filename in custom_bg_filenames
                        if os.path.exists(os.path.join(BG_DIR, filename))
                    ),
                    custom_bg_filenames[0],
                )
            ]
        )
        for custom_bg_filename in delete_filenames:
            try:
                os.remove(os.path.join(BG_DIR, custom_bg_filename))
                logger.info("[Settings] Deleted custom bg: user_id=%s", user_id)
            except FileNotFoundError:
                pass
            except OSError:
                logger.exception("[Settings] Failed to delete custom bg: user_id=%s", user_id)
                return jsonify({"success": False, "message": "Failed to delete"}), 500

        bg_files = get_user_field(user_id, "bg_files", [])
        updated_bg_files = [filename for filename in bg_files if filename not in delete_filenames]
        if updated_bg_files != bg_files:
            bg_files = updated_bg_files
            edit_user_value(user_id, "bg_files", bg_files)

        return jsonify({"success": True}), 200

    # POST: 上传（接收 base64 JSON）
    custom_bg_filename = next(
        (filename for filename in custom_bg_filenames if not os.path.exists(os.path.join(BG_DIR, filename))),
        None,
    )
    if not custom_bg_filename:
        return jsonify({"success": False, "message": "Maximum of 2 images reached"}), 409
    custom_bg_path = os.path.join(BG_DIR, custom_bg_filename)

    request.max_content_length = min(request.max_content_length or MAX_REQUEST_BYTES, MAX_REQUEST_BYTES)
    body = request.get_json(silent=True, cache=False)
    if (
        not isinstance(body, dict)
        or not isinstance(body.get("filename"), str)
        or not isinstance(body.get("data"), str)
    ):
        return jsonify({"success": False, "message": "No file provided"}), 400

    original_ext = os.path.splitext(body['filename'])[1].lower()
    if original_ext not in BACKGROUND_EXTENSIONS:
        return jsonify({"success": False, "message": "Unsupported format"}), 400

    if len(body["data"]) > MAX_ENCODED_BYTES:
        return jsonify({"success": False, "message": "File too large"}), 400
    try:
        file_data = base64.b64decode(body["data"], validate=True)
    except ValueError:
        return jsonify({"success": False, "message": "Invalid data"}), 400

    if len(file_data) > MAX_BACKGROUND_BYTES:
        return jsonify({"success": False, "message": "File too large"}), 400

    try:
        with open_background(file_data) as source:
            ImageOps.exif_transpose(source, in_place=True)
            with closing(source.convert("RGB")) as image:
                image.save(custom_bg_path, "WEBP", quality=85)
        logger.info(
            "[Settings] Uploaded custom bg: user_id=%s ext=%s size=%s", user_id, original_ext, len(file_data)
        )
    except (OSError, ValueError, SyntaxError):
        logger.exception("[Settings] Invalid custom bg: user_id=%s ext=%s", user_id, original_ext)
        return jsonify({"success": False, "message": "Invalid image"}), 400

    return jsonify({"success": True, "filename": custom_bg_filename}), 201
