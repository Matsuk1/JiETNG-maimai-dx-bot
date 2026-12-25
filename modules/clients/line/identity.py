"""Translate verified LINE subjects at the edges of the adapter."""

from modules import accounts


def sender(subject, *, create=False):
    if not subject or not accounts.LINE_SUBJECT.fullmatch(subject):
        return None
    lookup = accounts.verified_account if create else accounts.by_identity
    account = lookup("line", subject)
    return account.user_id if account else None


def recipient(user_id):
    return accounts.identity_for_user("line", user_id)
