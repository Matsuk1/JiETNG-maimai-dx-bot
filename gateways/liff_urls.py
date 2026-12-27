"""Use LIFF for LINE account actions or fall back to the browser session."""

import os
from urllib.parse import urlencode


def account_url(action, fallback):
    app_id = os.getenv("LIFF_ID", "").strip().strip("/")
    if not app_id:
        return fallback
    return "https://liff.line.me/" + app_id + "/?" + urlencode({"action": action})
