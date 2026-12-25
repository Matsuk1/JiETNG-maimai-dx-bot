"""Keep one-time account tokens out of chat whenever LIFF is configured."""

import os
from urllib.parse import urlencode


def account_url(action, fallback):
    app_id = os.getenv("LIFF_ID", "").strip().strip("/")
    if not app_id:
        return fallback
    return "https://liff.line.me/" + app_id + "/?" + urlencode({"action": action})
