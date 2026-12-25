"""Normalize spacing after the client has removed platform-specific mention spans."""

import re


def clean_message_text(text):
    multiline = re.sub(r"[ \t]+", " ", text.replace("\ufffd", ""))
    multiline = re.sub(r" *\r?\n *", "\n", multiline).strip()
    return re.sub(r"\s+", " ", multiline).strip(), multiline
