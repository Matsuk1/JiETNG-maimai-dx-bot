"""LINE wire formats and public presentation settings."""

import os

from shared.catalog import localized_catalog

MESSAGE_TEXTS = localized_catalog("messages")
LINE_ACCOUNT_ID = os.getenv("LINE_ACCOUNT_ID", "")


def text_message(text):
    return {"type": "text", "text": text}


def flex_message(alt_text, contents):
    return {"type": "flex", "altText": alt_text[:400], "contents": contents}


def image_message(original_content_url, preview_image_url, quick_reply=None):
    msg = {"type": "image", "originalContentUrl": original_content_url, "previewImageUrl": preview_image_url}
    if quick_reply:
        msg["quickReply"] = quick_reply
    return msg


def friend_error(locale):
    from shared.catalog import select_text

    return text_message(select_text(MESSAGE_TEXTS["friend_error_text"], locale))


def store_error(locale):
    from shared.catalog import select_text

    return text_message(select_text(MESSAGE_TEXTS["store_error_text"], locale))
