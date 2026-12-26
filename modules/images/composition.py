"""Shared image composition, profile cards, and cached application icons."""

import logging
import os
import random
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from io import BytesIO
from pathlib import Path

import requests
from PIL import Image, ImageFilter

from modules.config_loader import BG_DIR, LOGO_FILE, QR_CODE_FILE
from modules.images.inputs import open_image, read_asset
from modules.images.skins import skin_config, skinnable

logger = logging.getLogger(__name__)
BACKGROUND_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp")
PROFILE_ASSET_KEYS = (
    "nameplate_url",
    "icon_url",
    "rating_block_url",
    "class_rank_url",
    "cource_rank_url",
    "trophy_url",
)
ENGLISH_SITE_HEADERS = {
    "Referer": "https://lng-tgk-aime-gw.am-all.net/common_auth/login?site_id=maimaidxex"
    "&redirect_url=https://maimaidx-eng.com/maimai-mobile/"
    "&back_url=https://maimai.sega.com/",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/127.0.0.0 Safari/537.36",
    "Host": "maimaidx-eng.com",
}


def resize_by_width(image, target_width):
    target_height = int(image.height * target_width / image.width)
    return image.resize((target_width, target_height), Image.Resampling.LANCZOS)


def _bounded_int(value, default, minimum, maximum):
    try:
        return max(minimum, min(maximum, int(value)))
    except (TypeError, ValueError):
        return default


def _select_background(selected):
    if selected is None:
        return ""
    try:
        files = [name for name in os.listdir(BG_DIR) if name.lower().endswith(BACKGROUND_EXTENSIONS)]
        candidates = (
            [name for name in selected if name in files]
            if selected
            else [name for name in files if not name.startswith("jietnguser_")]
        )
        return os.path.join(BG_DIR, random.choice(candidates)) if candidates else ""
    except (OSError, TypeError, ValueError) as exc:
        logger.warning("[ImageManager] Background unavailable: %s", exc)
        return ""


@lru_cache(maxsize=8)
def _visible_right_ratio(path):
    try:
        with Image.open(path) as image:
            box = image.convert("RGBA").getchannel("A").getbbox()
            return box[2] / image.width if box else 1.0
    except OSError:
        return 1.0


def _paste_card(canvas, image, x, y, glass):
    """Composite at native resolution without another PNG round trip through Chromium."""
    color = (36, 53, 85) if glass else (26, 25, 21)
    shadows = ((16, 10, 36), (3, 2, 18)) if glass else ((16, 4, 18), (3, 1, 10))
    pad = 48
    with image.getchannel("A") as alpha, Image.new("L", (image.width + 2 * pad, image.height + 2 * pad)) as mask:
        mask.paste(alpha, (pad, pad))
        for radius, offset, opacity in shadows:
            with mask.filter(ImageFilter.GaussianBlur(radius)) as blurred, blurred.point(
                lambda value, opacity=opacity: value * opacity / 255
            ) as shadow:
                left, top = x - pad, y - pad + offset
                canvas.paste(color, (left, top, left + mask.width, top + mask.height), shadow)
        canvas.paste(image, (x, y), alpha)


@skinnable
def compose_images(images, timezone_offset=9, bg_filter=None):
    """Compose caller-owned images with an optional background and footer."""
    from modules.images.renderer import _check_dimensions, file_uri, image_uri, render_template

    images = list(images)
    if not images:
        raise ValueError("图片列表不能为空")

    inner_width = max(image.width for image in images)
    factor = inner_width / 1700
    logo_size = max(100, min(180, int(130 * factor)))
    footer_height = max(150, min(250, int(150 * factor)), 30 + int(10 * factor) + logo_size)
    gap = max(20, int(30 * factor))
    content_height = sum(image.height for image in images) + gap * (len(images) - 1)
    width, height = inner_width + 80, content_height + footer_height + 85
    _check_dimensions(width, height)
    config = skin_config()
    glass = config.get("id") == "glass"
    # Preserve the full HTML contract for third-party skins and other image modes.
    native = config.get("id") in {"origin", "glass"} and all(im.mode == "RGBA" for im in images)
    entries, y = [], 50
    for image in images:
        if native and glass:
            # Only the opacity of the card is needed to mask the CSS backdrop.
            with Image.new("LA", image.size) as mask, image.getchannel("A") as alpha:
                mask.putalpha(alpha)
                src = image_uri(mask)
        else:
            src = "" if native else image_uri(image)
        entries.append(
            {
                "src": src,
                "x": 40 + (inner_width - image.width) // 2,
                "y": y,
                "width": image.width,
                "height": image.height,
            }
        )
        y += image.height + gap

    selected, blur, overlay = bg_filter, 20, 40
    if not config["uses_background"]:
        selected = None
    elif isinstance(bg_filter, dict):
        selected = bg_filter.get("files", [])
        blur = _bounded_int(bg_filter.get("blur"), 20, 0, 40)
        overlay = _bounded_int(bg_filter.get("overlay"), 40, 0, 120)
    background_path = _select_background(selected)

    now = datetime.now(timezone(timedelta(hours=timezone_offset)))
    sign = "+" if timezone_offset >= 0 else ""
    texts = [
        f"Generated by JiETNG at {now:%Y-%m-%d} (UTC{sign}{timezone_offset}).",
        f"© 2025 - {now.year} Matsuki (Matsuk1).",
        "All rights reserved.",
    ]
    left = 30 + max(40, min(80, int(50 * factor)))
    # Mirror the text margin against the logo's visible edge, not its padded canvas.
    logo_x = inner_width + 80 - left - round(logo_size * _visible_right_ratio(LOGO_FILE))
    qr_x = logo_x - logo_size - int(20 * factor)
    footer_y = 65 + content_height
    options = {
        "entries": [] if native and not glass else entries,
        "mask_only": native and glass,
        "background": file_uri(background_path) if background_path else "",
        "blur": blur,
        "overlay": overlay / 255,
        "texts": texts,
        "left": left,
        "text_width": max(1, qr_x - left - 20),
        "text_y": footer_y + int(20 * factor),
        "font_size": max(24, min(40, int(28 * factor))),
        "line_spacing": max(30, min(50, int(35 * factor))),
        "logo": file_uri(LOGO_FILE),
        "qr": file_uri(QR_CODE_FILE),
        "logo_size": logo_size,
        "logo_x": logo_x,
        "qr_x": qr_x,
        "logo_y": footer_y + int(10 * factor),
    }
    with render_template("composition.html", width, height, **options) as rendered:
        result = rendered.convert("RGB")
    if native:
        for image, entry in zip(images, entries, strict=True):
            _paste_card(result, image, entry["x"], entry["y"], glass)
    return result


def compose_generated_images(images, **options):
    """Compose owned source images and release them afterwards."""
    images = list(images)
    try:
        return compose_images(images, **options)
    finally:
        for image in {id(image): image for image in images}.values():
            image.close()


@skinnable
def generate_profile_image(user_info, scale=1, rounded_icon=False):
    from modules.images.renderer import file_uri, image_uri, render_template

    assets = {}
    for key in PROFILE_ASSET_KEYS:
        if key == "rating_block_url" and user_info.get("rating_block_path"):
            continue
        url = user_info.get(key)
        if not url:
            continue
        headers = ENGLISH_SITE_HEADERS if url.startswith("https://maimaidx-eng.com") else None
        try:
            with requests.get(url, headers=headers, verify=False, timeout=(5, 20), stream=True) as response:
                with BytesIO(read_asset(response)) as buffer, open_image(buffer) as source:
                    with source.convert("RGB" if key == "nameplate_url" else "RGBA") as image:
                        assets[key] = image_uri(image)
        except (requests.RequestException, OSError, ValueError) as exc:
            logger.warning("[Image] Failed to load profile asset: key=%s error=%s", key, exc)

    if rating_path := user_info.get("rating_block_path"):
        assets["rating_block_path"] = file_uri(rating_path)
    return render_template(
        "profile.html",
        int(1363 * scale),
        int(218 * scale),
        user=user_info,
        assets=assets,
        scale=scale,
        rounded_icon=rounded_icon,
        rating=str(user_info["rating"]).rjust(5),
    )


def admin_icon_png(logo_path):
    path = Path(logo_path).resolve()
    return _admin_icon_png(str(path), path.stat().st_mtime_ns)


@lru_cache(maxsize=1)
def _admin_icon_png(logo_path, modified):
    from modules.images.renderer import file_uri, render_template

    with render_template("admin_icon.html", 512, 512, logo=file_uri(logo_path)) as image:
        with BytesIO() as output, image.convert("RGB") as rgb:
            rgb.save(output, format="PNG")
            return output.getvalue()
