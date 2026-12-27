"""Shared names for account entry points and their destination headers."""

from flask import request

from languages.player import STRINGS

# A public action URL may select a known screen, never inject a title or URL.
PARENTS = {
    "overview": "/",
    "security": "/player/security",
    "settings": "/player/settings",
    "records": "/player/records",
}
SCREENS = {
    "preferences": "偏好设置",
    "imports": "管理导入",
    "connect": "绑定或导入",
    "game": "绑定游戏账号",
    "update": "更换绑定",
}
DIRECT = {"settings": "设置", "bind": "绑定账号", "rebind": "更换绑定"}


def entry_keys(profile):
    return {
        "settings": "preferences" if profile["syncable"] else "imports",
        "bind": "update" if profile["syncable"] else "game" if profile["bound"] else "connect",
    }


def words(key):
    return dict(zip(("zh", "zh-tw", "ja", "ko", "en"), (key, *STRINGS[key]), strict=True))


def account_navigation(action, *, settings_entry=None):
    if action == "settings" and settings_entry:
        parent = PARENTS.get(request.args.get("from_page"), "/player/settings")
        return dict(title=words(SCREENS[settings_entry]), back=words("返回"), parent=parent)
    origin = request.args.get("source") == "player"
    parent = PARENTS.get(request.args.get("from_page"), "/player/security") if origin else "/"
    screen = request.args.get("entry") if origin else None
    valid = {"settings": ("preferences", "imports"), "bind": ("game", "connect"), "rebind": ("update",)}
    label = SCREENS[screen] if screen in valid[action] else DIRECT[action]
    return dict(title=words(label), back=words("返回"), parent=parent)


def editor_context(language, action, *, settings_entry=None):
    """Use the same navigation as the player site without passing an action token to any link."""
    import os
    from functools import partial

    from modules.platform import review, service
    from modules.platform.locale import HTML, translate

    aid = service.require_session()
    nav = account_navigation(action, settings_entry=settings_entry)
    return dict(
        nav=nav,
        title=nav["title"][language],
        lang=language,
        html_lang=HTML[language],
        t=partial(translate, code=language),
        editor=action,
        page="settings",
        site_enabled=os.getenv("JIETNG_SITE_ENABLED") == "1",
        developer_title="开发者中心" if aid and review.developer(aid) else "申请成为开发者",
    )
