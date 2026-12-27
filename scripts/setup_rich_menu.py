#!/usr/bin/env python3
"""
Create JiETNG multilingual advanced LINE rich menus.

Five languages, with welcome, scores, discovery and account pages.
BCD pages have a top switch bar backed by LINE rich menu aliases.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import requests
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config.json"
ASSET_DIR = ROOT / "assets" / "richmenu"
UPLOAD_DIR = ASSET_DIR / "_upload"

WIDTH = 2500
SHORT_HEIGHT = 843
TALL_HEIGHT = 1686
MAX_UPLOAD_BYTES = 1024 * 1024
LINE_API = "https://api.line.me/v2/bot"
LINE_DATA_API = "https://api-data.line.me/v2/bot"

LANGUAGES = ("zh", "zh-tw", "en", "ja", "ko")
SWITCH_PAGES = ("main", "extra", "profile")
MENU_KEYS = tuple((lang, page) for lang in LANGUAGES for page in ("start", *SWITCH_PAGES))
IMAGE_DIR_BY_LANG = {"zh": "zh", "zh-tw": "zh_tw", "en": "en", "ja": "ja", "ko": "ko"}
IMAGE_FILE_BY_PAGE = {
    "start": "A_start.png",
    "main": "B_main.png",
    "extra": "C_extra.png",
    "profile": "D_profile.png",
}

PAGE_ITEMS = {
    "start": ("bind", "notice", "help"),
    "main": ("b50", "update", "recent", "ab50", "ap50", "best"),
    "extra": ("song", "record", "random", "prog", "plate", "ocr"),
    "profile": ("settings", "friends", "help", "notice"),
}
LABELS = {lang: {} for lang in LANGUAGES}
for key, translations in {
    "tab_main": ("成绩", "成績", "Scores", "スコア", "기록"),
    "tab_extra": ("查歌", "查歌", "Songs", "楽曲", "곡 검색"),
    "tab_profile": ("账号", "帳號", "Account", "アカウント", "계정"),
    "bind": ("绑定账号", "綁定帳號", "Link Account", "連携", "계정 연결"),
    "help": ("命令指南", "指令指南", "Guide", "ガイド", "명령어 안내"),
    "update": ("更新成绩", "更新成績", "Update", "更新", "기록 갱신"),
    "recent": ("最近游玩", "最近遊玩", "Recent", "プレイ履歴", "최근 플레이"),
    "best": ("更多成绩图", "更多成績圖", "More scores", "その他の画像", "기록 더보기"),
    "song": ("搜索曲目", "搜尋曲目", "Find a song", "楽曲検索", "곡 검색"),
    "record": ("单曲成绩", "單曲成績", "Song scores", "曲別スコア", "곡별 기록"),
    "random": ("随机选曲", "隨機選曲", "Random", "おまかせ", "랜덤 선곡"),
    "prog": ("达成进度", "達成進度", "Progress", "達成状況", "달성 현황"),
    "plate": ("姓名框进度", "姓名框進度", "Plates", "プレート", "플레이트"),
    "ocr": ("截图识别", "截圖辨識", "Scan score", "画像認識", "기록 인식"),
    "settings": ("账号设置", "帳號設定", "Settings", "設定", "설정"),
    "friends": ("游戏好友", "遊戲好友", "Friends", "フレンド", "게임 친구"),
    "notice": ("公告", "公告", "News", "お知らせ", "공지"),
}.items():
    for lang, translation in zip(LANGUAGES, translations, strict=True):
        LABELS[lang][key] = translation

PAGE_SIZE = {"start": (WIDTH, SHORT_HEIGHT), **{k: (WIDTH, TALL_HEIGHT) for k in SWITCH_PAGES}}
SWITCH_BOXES = [(WIDTH*i//3, 0, WIDTH*(i+1)//3, 256) for i in range(3)]
CONTENT_BOXES = {
    "start": [(left, 70, left + 764, 773) for left in (60, 868, 1676)],
    **{page: [(left, top, left+764, top+638) for top in (310, 992) for left in (60, 868, 1676)]
       for page in ("main", "extra")},
    "profile": [(60, 310, 1228, 948), (1272, 310, 2440, 948),
                (60, 992, 1228, 1630), (1272, 992, 2440, 1630)],
}


def load_config() -> dict:
    if not CONFIG_PATH.exists():
        raise SystemExit("config.json not found. Start the app once or create config.json first.")
    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_config(config: dict) -> None:
    with CONFIG_PATH.open("w", encoding="utf-8") as f:
        json.dump(config, f, indent=4, ensure_ascii=False)
        f.write("\n")


def alias_id(lang: str, page: str) -> str:
    return f"jietng-{lang}-{page}".lower()


def switch_action(lang: str, page: str) -> dict:
    return {
        "type": "richmenuswitch",
        "label": LABELS[lang][f"tab_{page}"],
        "richMenuAliasId": alias_id(lang, page),
        "data": f"richmenu={page}&lang={lang}",
    }


def command_action(label: str, data: str) -> dict:
    return {"type": "postback", "label": label, "data": data}


def liff_uri_action(label: str, liff_id: str, action: str) -> dict:
    return {
        "type": "uri",
        "label": label,
        "uri": f"https://liff.line.me/{liff_id}/?action={action}",
    }


def page_actions(lang: str, page: str, liff_id: str) -> list[dict]:
    commands = {
        "recent": "player:recent",
        "best": "help best",
    }
    actions = []
    for key in PAGE_ITEMS[page]:
        label = LABELS[lang].get(key, key.upper())
        if key in ("settings", "bind"):
            action = liff_uri_action(label, liff_id, key)
        elif key == "help":
            action = {"type": "uri", "label": label, "uri": f"https://jietng.org/player/commands?lang={lang}"}
        elif key in ("song", "record", "random", "prog", "plate", "ocr"):
            # Keyboard-only postbacks use the same silent channel as tab switches.
            action = command_action(label, "richmenu=input")
            prefix = {"record": "rcd ", "random": "rand ", "ocr": "ocr"}.get(key, key + " ")
            action.update(inputOption="openKeyboard", fillInText=prefix)
        else:
            action = command_action(label, commands.get(key, key))
        actions.append(action)
    return actions


def content_boxes(page: str) -> list[tuple[int, int, int, int]]:
    return CONTENT_BOXES[page]


def image_path(lang: str, page: str) -> Path:
    return ASSET_DIR / IMAGE_DIR_BY_LANG[lang] / IMAGE_FILE_BY_PAGE[page]


def ensure_images() -> dict[str, dict[str, Path]]:
    images = {}
    for lang, page in MENU_KEYS:
        images.setdefault(lang, {})
        path = image_path(lang, page)
        if not path.exists():
            raise SystemExit(f"Missing rich menu image: {path}")
        with Image.open(path) as img:
            expected_size = PAGE_SIZE[page]
            if img.size != expected_size:
                raise SystemExit(
                    f"{path} must be {expected_size[0]}x{expected_size[1]}px, got {img.size[0]}x{img.size[1]}px"
                )
            if img.format not in ("PNG", "JPEG"):
                raise SystemExit(f"{path} must be PNG or JPEG, got {img.format}")
        images[lang][page] = path
    return images


def prepare_upload_image(source: Path, lang: str, page: str) -> tuple[Path, str]:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    if source.stat().st_size <= MAX_UPLOAD_BYTES and source.suffix.lower() in (".png", ".jpg", ".jpeg"):
        content_type = "image/png" if source.suffix.lower() == ".png" else "image/jpeg"
        return source, content_type

    target = UPLOAD_DIR / f"{lang}_{page}.jpg"
    with Image.open(source) as img:
        rgb = img.convert("RGB")
        for quality in (92, 88, 84, 80, 76, 72, 68):
            rgb.save(target, "JPEG", quality=quality, optimize=True, progressive=True)
            if target.stat().st_size <= MAX_UPLOAD_BYTES:
                return target, "image/jpeg"
    raise SystemExit(f"Could not compress {source} below 1MB for LINE upload")


def request_json(method: str, url: str, token: str, **kwargs) -> dict:
    headers = kwargs.pop("headers", {})
    headers["Authorization"] = f"Bearer {token}"
    resp = requests.request(method, url, headers=headers, timeout=20, **kwargs)
    if not (200 <= resp.status_code < 300):
        raise RuntimeError(f"{method} {url} failed: {resp.status_code} {resp.text}")
    if not resp.text:
        return {}
    return resp.json()


def menu_payload(lang: str, page: str, liff_id: str) -> dict:
    areas = []
    if page in SWITCH_PAGES:
        for box, switch_page in zip(SWITCH_BOXES, SWITCH_PAGES, strict=False):
            x0, y0, x1, y1 = box
            areas.append(
                {
                    "bounds": {"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0},
                    "action": switch_action(lang, switch_page),
                }
            )

    actions = page_actions(lang, page, liff_id)
    for box, action in zip(content_boxes(page), actions, strict=True):
        x0, y0, x1, y1 = box
        areas.append({"bounds": {"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0}, "action": action})

    return {
        "size": {"width": PAGE_SIZE[page][0], "height": PAGE_SIZE[page][1]},
        "selected": True,
        "name": f"JiETNG {lang} {page}",
        "chatBarText": "JiETNG",
        "areas": areas,
    }


def create_menu(token: str, lang: str, page: str, payload: dict, path: Path) -> str:
    created = request_json(
        "POST",
        f"{LINE_API}/richmenu",
        token,
        headers={"Content-Type": "application/json"},
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
    )
    rich_menu_id = created["richMenuId"]
    upload_path, content_type = prepare_upload_image(path, lang, page)
    with upload_path.open("rb") as f:
        request_json(
            "POST",
            f"{LINE_DATA_API}/richmenu/{rich_menu_id}/content",
            token,
            headers={"Content-Type": content_type},
            data=f.read(),
        )
    print(f"{lang}/{page}: {rich_menu_id} ({upload_path.stat().st_size} bytes)")
    return rich_menu_id


def create_or_update_alias(token: str, rich_menu_alias_id: str, rich_menu_id: str) -> None:
    body = {"richMenuAliasId": rich_menu_alias_id, "richMenuId": rich_menu_id}
    headers = {"Content-Type": "application/json"}
    try:
        request_json(
            "POST",
            f"{LINE_API}/richmenu/alias",
            token,
            headers=headers,
            data=json.dumps(body).encode("utf-8"),
        )
        print(f"alias created: {rich_menu_alias_id}")
    except RuntimeError as e:
        error_text = str(e)
        is_conflict = "409" in error_text or "conflict richmenu alias id" in error_text
        if not is_conflict:
            raise
        update_body = {"richMenuId": rich_menu_id}
        request_json(
            "POST",
            f"{LINE_API}/richmenu/alias/{rich_menu_alias_id}",
            token,
            headers=headers,
            data=json.dumps(update_body).encode("utf-8"),
        )
        print(f"alias updated: {rich_menu_alias_id}")


def delete_rich_menu(token: str, rich_menu_id: str) -> None:
    if not rich_menu_id:
        return
    resp = requests.delete(
        f"{LINE_API}/richmenu/{rich_menu_id}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=20,
    )
    if resp.status_code in (200, 404):
        print(f"rich menu deleted: {rich_menu_id}")
        return
    raise RuntimeError(f"DELETE {LINE_API}/richmenu/{rich_menu_id} failed: {resp.status_code} {resp.text}")


def has_complete_menu_config(config: dict) -> bool:
    menus = (config.get("rich_menu", {}) or {}).get("menus", {})
    return all(menus.get(lang, {}).get(page) for lang, page in MENU_KEYS)


def build_aliases() -> dict[str, dict[str, str]]:
    return {lang: {page: alias_id(lang, page) for page in SWITCH_PAGES} for lang in LANGUAGES}


def existing_menu_ids(config: dict) -> list[str]:
    rich_menu = config.get("rich_menu", {}) or {}
    ids = []
    for pages in (rich_menu.get("menus", {}) or {}).values():
        ids.extend(rich_menu_id for rich_menu_id in pages.values() if rich_menu_id)
    ids.extend(
        rich_menu_id
        for rich_menu_id in (rich_menu.get("unbound_id"), rich_menu.get("bound_id"))
        if rich_menu_id
    )
    return list(dict.fromkeys(ids))


def write_rich_menu_config(config: dict, menus: dict, aliases: dict, support_url: str) -> None:
    config.setdefault("rich_menu", {})
    config["rich_menu"].update(
        {
            "enabled": True,
            "default_language": "zh",
            "menus": menus,
            "aliases": aliases,
            "unbound_id": menus.get("en", {}).get("start", ""),
            "bound_id": menus.get("zh", {}).get("main", ""),
            "support_url": support_url,
        }
    )
    save_config(config)


def update_aliases(token: str, menus: dict, aliases: dict) -> None:
    for lang in LANGUAGES:
        for page in SWITCH_PAGES:
            rich_menu_id = menus.get(lang, {}).get(page)
            if not rich_menu_id:
                raise SystemExit(f"Missing rich menu id for {lang}/{page}; cannot update aliases.")
            create_or_update_alias(token, aliases[lang][page], rich_menu_id)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--stage-new",
        action="store_true",
        help="Create a separate complete menu set and save candidate IDs. Leave active aliases and config unchanged.",
    )
    parser.add_argument("--dry-run", action="store_true", help="generate images and print payloads only")
    parser.add_argument(
        "--aliases-only",
        action="store_true",
        help="only create/update aliases from config.json; do not create menus",
    )
    parser.add_argument(
        "--delete-existing",
        action="store_true",
        help="delete menu IDs currently recorded in config.json before rebuilding",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="rebuild menus; requires --delete-existing when config already has a complete set",
    )
    args = parser.parse_args()

    os.chdir(ROOT)
    config = load_config()
    token = config.get("line_channel", {}).get("access_token", "")
    liff_id = str((config.get("liff", {}) or {}).get("id", "")).strip()
    if not liff_id:
        raise SystemExit("liff.id is empty in config.json; rich menu account links require LIFF")
    domain = config.get("domain", "").rstrip("/")
    urls = config.get("urls", {})
    support_url = (
        (config.get("rich_menu", {}) or {}).get("support_url")
        or urls.get("support_page")
        or f"https://{domain}/"
    )

    images = ensure_images()
    payloads = {}
    for lang, page in MENU_KEYS:
        payloads.setdefault(lang, {})[page] = menu_payload(lang, page, liff_id)

    if args.dry_run:
        print(json.dumps(payloads, indent=2, ensure_ascii=False))
        print("Images:")
        for lang, page in MENU_KEYS:
            print(f"- {images[lang][page]}")
        return 0

    if not token:
        raise SystemExit("line_channel.access_token is empty in config.json")
    aliases = build_aliases()
    existing_menus = (config.get("rich_menu", {}) or {}).get("menus", {}) or {}

    if args.stage_new:
        if args.aliases_only or args.force or args.delete_existing:
            raise SystemExit("--stage-new cannot be used with existing-menu actions")
        candidate = ROOT / "rich-menu-candidate.json"
        menus = json.loads(candidate.read_text()) if candidate.exists() else {}
        for lang, page in MENU_KEYS:
            group = menus.setdefault(lang, {})
            if not group.get(page):
                group[page] = create_menu(token, lang, page, payloads[lang][page], images[lang][page])
                candidate.write_text(json.dumps(menus, indent=2) + "\n")
        print("Candidate created. Active menu aliases and config unchanged.")
        return 0

    if args.aliases_only:
        if not has_complete_menu_config(config):
            raise SystemExit("config.json does not have complete rich_menu.menus; cannot run --aliases-only.")
        update_aliases(token, existing_menus, aliases)
        write_rich_menu_config(config, existing_menus, aliases, support_url)
        print("Aliases updated from existing config.json menu IDs.")
        return 0

    if has_complete_menu_config(config) and not args.force:
        print("config.json already has a complete rich_menu.menus set; updating aliases only.")
        print("Use --force --delete-existing to delete the recorded menus and rebuild them.")
        update_aliases(token, existing_menus, aliases)
        write_rich_menu_config(config, existing_menus, aliases, support_url)
        return 0

    if has_complete_menu_config(config) and args.force and not args.delete_existing:
        raise SystemExit(
            "--force would create another full set. Use --force --delete-existing to rebuild without leaving recorded old menus."
        )

    if args.delete_existing:
        if not args.force:
            raise SystemExit("--delete-existing must be used together with --force.")
        for rich_menu_id in existing_menu_ids(config):
            delete_rich_menu(token, rich_menu_id)
        existing_menus = {}
        write_rich_menu_config(config, {}, aliases, support_url)

    menus: dict[str, dict[str, str]] = {lang: dict(existing_menus.get(lang, {})) for lang in LANGUAGES}
    for lang, page in MENU_KEYS:
        menus.setdefault(lang, {})
        if menus[lang].get(page):
            print(f"{lang}/{page}: reuse {menus[lang][page]}")
            continue
        menus[lang][page] = create_menu(token, lang, page, payloads[lang][page], images[lang][page])
        write_rich_menu_config(config, menus, aliases, support_url)

    update_aliases(token, menus, aliases)
    write_rich_menu_config(config, menus, aliases, support_url)
    print("config.json updated. Restart the bot to load the new rich menu IDs.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
