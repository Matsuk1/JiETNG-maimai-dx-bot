"""LIFF entry point and verified session exchange."""

import logging
import secrets
from urllib.parse import urlencode

from flask import jsonify, render_template, request

from modules.bindtoken_manager import generate_bind_token, generate_settings_token, generate_unbind_token
from modules.config_loader import LIFF_CHANNEL_ID, LIFF_ENABLED, LIFF_ID
from modules.liff_auth import verify_liff_id_token
from modules.user_db import get_user, user_exists
from modules.user_manager import add_user, can_open_settings, has_full_account

logger = logging.getLogger(__name__)


def website_liff_entry():
    """LIFF primary redirect endpoint; existing handlers remain secondary URLs."""
    if not LIFF_ENABLED:
        return ("LIFF is not configured", 404)
    return render_template("liff_bootstrap.html", liff_id=LIFF_ID)


def website_liff_session():
    """Exchange a verified LIFF identity for the existing short-lived action URL."""
    trace_id = secrets.token_hex(4)
    data = request.get_json(silent=True) or {}
    action = str(data.get("action", ""))
    logger.info(
        "[LIFF] session start trace=%s action=%s has_id_token=%s",
        trace_id,
        action or "-",
        bool(data.get("id_token")),
    )

    if not LIFF_ENABLED or not LIFF_CHANNEL_ID:
        logger.error("[LIFF] session config missing trace=%s", trace_id)
        return jsonify({"error": "LIFF is not configured", "code": "SERVER_CONFIG"}), 503

    if action not in {"bind", "rebind", "settings", "unbind"}:
        logger.warning("[LIFF] invalid action trace=%s action=%s", trace_id, action or "-")
        return jsonify({"error": "Invalid action", "code": "INVALID_ACTION"}), 400

    try:
        user_id = verify_liff_id_token(str(data.get("id_token", "")), LIFF_CHANNEL_ID)
    except (ValueError, OSError) as error:
        logger.warning("[LIFF] verification failed trace=%s error=%s", trace_id, error)
        return jsonify({"error": "LIFF authentication failed", "code": "TOKEN_VERIFY"}), 401

    logger.info("[LIFF] identity verified trace=%s user_suffix=%s", trace_id, user_id[-6:])

    if action == "bind":
        if not user_exists(user_id):
            add_user(user_id)
        path = "/linebot/sega_bind"
        params = {"token": generate_bind_token(user_id)}
    else:
        user_data = get_user(user_id) or {}
        if action == "rebind":
            if not has_full_account(user_data):
                logger.warning("[LIFF] rebind denied trace=%s reason=not_bound", trace_id)
                return jsonify({"error": "No linked SEGA account", "code": "NOT_BOUND"}), 403
            path = "/linebot/sega_bind"
            params = {"token": generate_bind_token(user_id), "mode": "rebind"}
        elif action == "settings":
            if not can_open_settings(user_data):
                logger.warning("[LIFF] settings denied trace=%s reason=not_bound", trace_id)
                return jsonify({"error": "No linked account", "code": "NOT_BOUND"}), 403
            path = "/linebot/settings"
            params = {"token": generate_settings_token(user_id)}
        else:
            if not can_open_settings(user_data):
                logger.warning("[LIFF] unbind denied trace=%s reason=not_bound", trace_id)
                return jsonify({"error": "No linked account", "code": "NOT_BOUND"}), 403
            path = "/linebot/unbind"
            params = {"token": generate_unbind_token(user_id)}

    redirect_url = f"{path}?{urlencode(params)}"
    logger.info("[LIFF] session issued trace=%s action=%s path=%s", trace_id, action, path)
    return jsonify({"redirect": redirect_url})


def website_liff_client_log():
    """Record LIFF bootstrap failures that happen before session exchange."""
    data = request.get_json(silent=True) or {}
    stage = str(data.get("stage", "UNKNOWN"))[:40]
    code = str(data.get("code", "UNKNOWN"))[:80]
    message = str(data.get("message", ""))[:300].replace("\n", " ")
    logger.warning(
        "[LIFF] client failure stage=%s code=%s message=%s ua=%s",
        stage,
        code,
        message or "-",
        request.user_agent.string[:200],
    )
    return ("", 204)
