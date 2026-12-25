"""Account hooks for menu changes and asynchronous LINE notifications."""

import logging

from modules.clients import Client
from modules.clients.line.delivery import deliver
from modules.clients.line.identity import recipient
from modules.clients.line.profile import download_line_message_content, resolve_nickname
from modules.i18n import get_user_language
from modules.user_manager import can_open_settings


class LineClient(Client):
    attachment = staticmethod(download_line_message_content)
    friend_page_size = 49  # Seven swipeable groups, below the carousel payload limit.

    def valid_attachment(self, attachment):
        return attachment.isdecimal() and len(attachment) <= 64

    def push(self, user_id, message):
        subject = recipient(user_id)
        if subject:
            deliver("push", subject=subject, messages=[message], language=get_user_language(user_id))

    nickname = staticmethod(resolve_nickname)

    def _notify(self, uid, operation, **fields):
        try:
            subject = recipient(uid)
            if subject:
                deliver(operation, subject=subject, **fields)
        except Exception as exc:
            logging.getLogger(__name__).warning("Account notification failed: %s", exc)

    def account_updated(self, user_id, data):
        self._notify(user_id, "account", bound=can_open_settings(data), language=data.get("language"))

    def account_removed(self, user_id):
        self.account_updated(user_id, {})

    def disconnect(self, user_id):
        self._notify(user_id, "disconnect")

    def _profile(self, user_id):
        line_id = recipient(user_id)
        if line_id:
            return deliver("profile", subject=line_id)
        return {}

    def language(self, user_id):
        return self._profile(user_id).get("language")

    def avatar(self, user_id):
        return self._profile(user_id).get("pictureUrl")


line_client = LineClient()
