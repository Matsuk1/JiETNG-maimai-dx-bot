"""Resolve the account language for core services and browser pages."""

from contextvars import ContextVar
from typing import Any, Mapping

from shared.catalog import DEFAULT_LANGUAGE as DEFAULT_LANGUAGE
from shared.catalog import DEFAULT_WEB_LANGUAGE as DEFAULT_WEB_LANGUAGE
from shared.catalog import IMAGE_LANGUAGES as IMAGE_LANGUAGES
from shared.catalog import LANGUAGES as LANGUAGES
from shared.catalog import Language as Language
from shared.catalog import format_catalog as format_catalog
from shared.catalog import image_language as image_language
from shared.catalog import image_text as image_text
from shared.catalog import language_catalog as language_catalog
from shared.catalog import language_codes as language_codes
from shared.catalog import language_label as language_label
from shared.catalog import language_options as language_options
from shared.catalog import localized_catalog as localized_catalog
from shared.catalog import normalize_language as normalize_language
from shared.catalog import register_language as register_language
from shared.catalog import select_text as translated

command_language = ContextVar("command_language", default=None)


def get_user_language(user_id: str | None, default=DEFAULT_LANGUAGE) -> str:
    if command_language.get():
        return command_language.get()
    if not user_id:
        return normalize_language(default)

    from modules.user_db import get_user_field, user_exists

    language = get_user_field(user_id, "language", default) if user_exists(user_id) else default
    return normalize_language(language, default)


def select_text(
    text: Any, user_id: str | None = None, language: str | None = None, default_language=DEFAULT_LANGUAGE
) -> str:
    if language is None and user_id and isinstance(text, Mapping):
        language = get_user_language(user_id, default_language)
    return translated(text, language=language, default_language=default_language)


def register_web_i18n(app):
    from modules.portal_navigation import account_navigation, words

    @app.context_processor
    def language_context():
        return {
            "default_language": DEFAULT_WEB_LANGUAGE,
            "i18n_catalog": language_catalog,
            "i18n_section": localized_catalog,
            "language_options": language_options(),
            "i18n_select": select_text,
            "account_navigation": account_navigation,
            "portal_words": words,
        }


def localized_payload(data, key, *, partial=False):
    values = data.get(key)
    if isinstance(values, dict):
        return {str(code): str(value or "").strip() for code, value in values.items()}
    if partial:
        return {
            code: str(data.get(f"{key}_{code.replace('-', '_')}", "") or "").strip()
            for code in language_codes()
            if f"{key}_{code.replace('-', '_')}" in data
        }
    return {
        code: str(data.get(f"{key}_{code.replace('-', '_')}", "") or "").strip() for code in language_codes()
    }


def error_page(message, language=DEFAULT_WEB_LANGUAGE, status=400):
    from flask import jsonify, render_template, request

    from languages.browser_errors import error_copy

    translations = None
    if isinstance(message, dict):
        translations = {
            code: select_text(
                message,
                language=code,
                default_language=DEFAULT_WEB_LANGUAGE,
            )
            for code in language_codes()
        }

    language = normalize_language(language, DEFAULT_WEB_LANGUAGE)
    selected_message = select_text(
        translations or message,
        language=language,
        default_language=DEFAULT_WEB_LANGUAGE,
    )
    if request.method == "POST" and request.headers.get("X-JiETNG-Fragment") in ("settings", "bind"):
        return jsonify(error=selected_message), status
    return render_template(
        "error.html",
        message=selected_message,
        status=status, copy=error_copy(status)[language],
        language=language,
    ), status
