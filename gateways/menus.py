"""Select the deployed menu for a verified account state on the LINE gateway."""

import json
import os
import re

from shared.catalog import normalize_language


def menu_id(bound, language):
    config = json.loads(os.getenv("LINE_MENUS", "{}"))
    if not config.get("enabled"):
        return None
    menus = config.get("menus") or {}
    page = "main" if bound else "start"
    default = normalize_language(config.get("default_language", "zh"))
    code = normalize_language(language, default)
    fallback = config.get("bound_id" if bound else "unbound_id")
    menu = next((menus[k][page] for k in (code, default, *menus) if menus.get(k, {}).get(page)), fallback)
    if menu and not re.fullmatch(r"richmenu-[a-zA-Z0-9_-]{1,100}", menu):
        raise ValueError("Invalid configured rich menu")
    return menu
