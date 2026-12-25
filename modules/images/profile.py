"""Profile rendering shared by all clients."""

import logging

from modules.clients import current_client
from modules.images.composition import generate_profile_image
from modules.images.skins import user_image
from modules.user_db import get_user

logger = logging.getLogger(__name__)


def get_user_bg_filter(user_id):
    udata = get_user(user_id) or {}
    if not udata.get('bg_enabled', False):
        return None
    bg_files = udata.get('bg_files', [])
    try:
        bg_blur = int(udata.get('bg_blur', 20))
    except (ValueError, TypeError):
        bg_blur = 20
    try:
        bg_overlay = int(udata.get('bg_overlay', 40))
    except (ValueError, TypeError):
        bg_overlay = 40
    return {
        "files": bg_files,
        "blur": max(0, min(40, bg_blur)),
        "overlay": max(0, min(120, bg_overlay)),
    }


@user_image
def generate_profile(user_info, scale=1, user_id=None, *, avatar=None):
    icon_url = user_info.get("icon_url") or ""
    rounded_icon = False
    if user_id and any(name in icon_url for name in ("80e228baead19c06.png", "c22d52b387e3f829.png")):
        try:
            picture = (avatar or current_client().avatar)(user_id)
            if picture:
                user_info = {**user_info, "icon_url": picture}
                rounded_icon = True
        except Exception as e:
            logger.error("[Image] ✗ Failed to load user profile image: %s", e)
    return generate_profile_image(user_info, scale=scale, rounded_icon=rounded_icon)
