"""Optional presentation hooks, selected per Flask app, never per process."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from flask import current_app, has_app_context


def fallback_nickname(user_id):
    return f"User {user_id[:8]}..."


class Client:
    def valid_attachment(self, attachment):
        return False

    def attachment(self, attachment):
        raise ValueError("Attachments unavailable")

    def loading(self, user_id):
        pass

    def disconnect(self, user_id):
        pass

    def nickname(self, user_id, use_cache=True):
        from modules.user_db import get_user_field

        return get_user_field(user_id, "nickname") or fallback_nickname(user_id)

    def language(self, user_id):
        return None

    def avatar(self, user_id):
        return None

    def account_updated(self, user_id, data):
        pass

    def account_removed(self, user_id):
        pass


_default = Client()


_active = ContextVar("command_client", default=None)


@contextmanager
def using_client(client, language=None):
    from modules.i18n import command_language

    locale_token = command_language.set(language)
    token = _active.set(client)
    try:
        yield
    finally:
        _active.reset(token)
        command_language.reset(locale_token)


def client_for(provider):
    if has_app_context():
        return current_app.extensions.get("channel_clients", {}).get(provider, _default)
    return _default


def current_client():
    if _active.get() is not None:
        return _active.get()
    return current_app.extensions.get("jietng_client", _default) if has_app_context() else _default


def resolve_nickname(user_id, use_cache=True):
    return current_client().nickname(user_id, use_cache)


def show_loading(uid):
    current_client().loading(uid)


@dataclass(frozen=True, slots=True)
class UploadedImage:
    content: bytes = field(repr=False)


def download_attachment(attachment):
    if isinstance(attachment, UploadedImage):
        return attachment.content
    return current_client().attachment(attachment)
