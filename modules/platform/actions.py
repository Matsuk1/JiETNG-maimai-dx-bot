"""Issue an account action to a verified client identity."""

from urllib.parse import urlencode

from flask import jsonify

from modules import accounts
from modules.bindtoken_manager import generate_unbind_token
from modules.platform.service import base_url
from modules.user_db import get_user
from modules.user_manager import can_open_settings, has_full_account


def issue_action(provider, subject, action):
    if action == "login" and provider != "qq":
        from modules.platform import channels, store

        account = accounts.by_identity(provider, subject)
        try:
            store.limit("ticket:" + provider + ":" + subject, 5, 120)
        except store.TooMany:
            return jsonify(code="RATE_LIMITED"), 429
        return (
            jsonify(
                code=channels.login_ticket(provider, subject, account),
                linked=bool(account),
                language=channels.preferred(provider, subject, account),
            ),
            200,
            {"Cache-Control": "no-store"},
        )
    if action not in ("bind", "rebind", "settings", "unbind"):
        return jsonify(error="Invalid action", code="INVALID_ACTION"), 400
    account = accounts.by_identity(provider, subject)
    if not account and action == "bind":
        from modules.platform.channels import execute
        return jsonify(redirect=execute(provider, subject, action)["url"])
    user_id = account.user_id if account else None
    if not user_id:
        return jsonify({"error": "No linked account", "code": "NOT_BOUND"}), 403
    user_data = get_user(user_id) or {}
    if action == "rebind" and not has_full_account(user_data):
        return jsonify(error="No linked SEGA account", code="NOT_BOUND"), 403
    if action in ("settings", "unbind") and not can_open_settings(user_data):
        return jsonify(error="No linked account", code="NOT_BOUND"), 403
    if action == "unbind":
        return jsonify(redirect="/account/unbind?" + urlencode({"token": generate_unbind_token(user_id)}))
    return jsonify(redirect=account_entry(action))


def account_entry(action):
    return "/player/settings" if action == "settings" else "/player/bind"


def account_action_url(action, **params):
    if action == "unbind":
        return base_url() + "/account/unbind?" + urlencode(params)
    return base_url() + account_entry(action)
