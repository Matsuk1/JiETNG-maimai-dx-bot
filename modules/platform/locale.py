"""One preference per active player profile, plus a pre-login browser choice."""

from flask import g, has_request_context, request, session

from languages.player import STRINGS
from modules.i18n import normalize_language
from modules.platform import service, store
from modules.user_db import get_user_field, update_user_field

HTML = {"zh": "zh-CN", "zh-tw": "zh-TW", "ja": "ja", "ko": "ko", "en": "en"}
OPTIONS = {"zh": "简体中文", "zh-tw": "繁體中文", "ja": "日本語", "ko": "한국어", "en": "English"}


def current():
    if not has_request_context():
        return "zh"
    if not hasattr(g, "player_locale"):
        default = session.get("ui_lang") or normalize_language(request.accept_languages.best or "zh", "zh")
        aid = service.require_session()
        if aid:
            default = get_user_field(store.profile(aid).uid, "language", default)
        g.player_locale = normalize_language(default, "zh")
    return g.player_locale


def set_language(code):
    if code not in HTML:
        raise store.Invalid("操作无效")
    aid = service.require_session()
    if aid:
        save_preference(store.profile(aid).uid, code)
    session["ui_lang"] = code


def translate(text, code=None):
    lang = code or current()
    if not isinstance(text, str) or lang == "zh" or text.strip() not in STRINGS:
        return text
    value = STRINGS[text.strip()][("zh-tw", "ja", "ko", "en").index(lang)]
    return value + text[len(text.rstrip()) :]


def context():
    lang = current()
    return dict(t=translate, lang=lang, html_lang=HTML[lang], locale_options=OPTIONS)


def save_preference(uid, code):
    from modules.clients import current_client
    from modules.user_db import get_user

    update_user_field(uid, "language", code)
    if has_request_context():
        current_client().account_updated(uid, get_user(uid) or {})
