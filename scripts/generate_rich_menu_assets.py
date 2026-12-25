#!/usr/bin/env python3
"""Generate JiETNG's multilingual LINE rich-menu artwork.

The click geometry remains owned by setup_rich_menu.py. This script only draws
the corresponding visual layer, so artwork and actions cannot silently drift.
"""

from __future__ import annotations

import importlib.util
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SETUP_PATH = ROOT / "scripts" / "setup_rich_menu.py"
FONT_PATH = ROOT / "assets" / "noteshub" / "line_seed_jietng.ttf"

PAPER = "#F4F1E9"
SURFACE = "#FFFEFA"
INK = "#20201D"
LINE = "#D9D3CA"


def load_setup():
    spec = importlib.util.spec_from_file_location("jietng_rich_menu_setup", SETUP_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@lru_cache(maxsize=1)
def simplified_font():
    for path in (
        *Path("/System/Library/AssetsV2").glob("com_apple_MobileAsset_Font*/**/PingFang.ttc"),
        Path("/System/Library/Fonts/PingFang.ttc"),
    ):
        for index in range(24):
            try:
                if ImageFont.truetype(str(path), 48, index=index).getname() == ("PingFang SC", "Semibold"):
                    return path, index
            except OSError:
                break
    raise RuntimeError(
        "Generating zh menus requires PingFang SC Semibold on macOS. Prebuilt menus are in assets/richmenu/zh."
    )


def font(size: int, lang=None):
    path, index = simplified_font() if lang == "zh" else (FONT_PATH, 0)
    return ImageFont.truetype(str(path), size, index=index)


def rounded(draw: ImageDraw.ImageDraw, box, radius, fill, outline=LINE, width=4):
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def fit_text(draw, text: str, max_width: int, initial: int, minimum: int = 34, lang=None):
    size = initial
    while size > minimum:
        candidate = font(size, lang)
        if draw.textbbox((0, 0), text, font=candidate)[2] <= max_width:
            return candidate
        size -= 2
    return font(minimum, lang)


# Each key is also the action label key in setup_rich_menu. Keep the artwork
# on a 24-unit grid, with rounded joins and open counters at phone sizes.
PAGE_ITEMS = {
    "start": ("bind", "login", "lang"),
    "main": ("update", "b50", "ap50", "b40", "recent"),
    "extra": ("ranking", "friends", "random", "lang"),
    "profile": ("login", "settings", "rebind", "help"),
}

ICONS = {
    "bind": (
        '<circle cx="9" cy="7.5" r="4.1"/>'
        '<path d="M2 20.5v-1a6 5.2 0 0 1 6-5.2h2a6 5.2 0 0 1 6 5.2v1M19 7v6m-3-3h6"/>'
    ),
    "login": '<path d="M11 3h7a3 3 0 0 1 3 3v12a3 3 0 0 1-3 3h-7M2.5 12H15m-5-5 5 5-5 5"/>',
    "lang": '<circle cx="12" cy="12" r="9.4"/><ellipse cx="12" cy="12" rx="4" ry="9.4"/><path d="M2.6 12h18.8"/>',
    # The arrows are half-turn copies. Each arc ends tangent to the tip.
    "update": (
        '<path stroke-width="2" d="M2.35 10.3a9.8 9.8 0 0 1 16.58-5.23l2.55 2.55m0-5.2v5.2h-5.2'
        'M21.65 13.7a9.8 9.8 0 0 1-16.58 5.23l-2.55-2.55m0 5.2v-5.2h5.2"/>'
    ),
    "b50": (
        '<path d="M6.5 3h11v6.5a5.5 5.5 0 0 1-11 0zM6.5 5H2.3v1.2a6 6 0 0 0 5 5.9'
        'M17.5 5h4.2v1.2a6 6 0 0 1-5 5.9M12 15v3.2q0 2.8-3 2.8h-2m5-2.8q0 2.8 3 2.8h2M9 21h6"/>'
    ),
    "ap50": (
        '<path d="M10.2 4.8C11.4 10.5 12.9 12 18.6 13.2C12.9 14.4 11.4 15.9 10.2 21.6'
        'C9 15.9 7.5 14.4 1.8 13.2C7.5 12 9 10.5 10.2 4.8ZM18.6 2.2v6.2m-3.1-3.1h6.2"/>'
    ),
    "b40": (
        '<path d="M8.5 10.2 3.5 2.5h5.8l4.2 6.8M15.8 10.2l4.7-7.7h-5.6l-2.8 4.4"/>'
        '<circle cx="12" cy="15.5" r="6.2"/>'
        '<path stroke="none" fill="black" d="m12 12 1.12 2.27 2.51.37-1.82 1.77.43 2.5L12 17.73l-2.24 1.18.43-2.5-1.82-1.77 2.51-.37z"/>'
    ),
    "recent": '<path d="M2.3 3.8v5.6h5.6M2.6 9.4a9.4 9.4 0 1 1 .7 7M12 6.8v5.4l3.5 2.1"/>',
    "ranking": (
        '<path d="M2 20.5V11a1 1 0 0 1 1-1h5.5m7 3H21a1 1 0 0 1 1 1v6.5H2'
        'M8.5 20.5v-16a1 1 0 0 1 1-1h5a1 1 0 0 1 1 1v16"/>'
    ),
    "friends": (
        '<circle cx="8.7" cy="7.6" r="4"/>'
        '<path d="M1.8 20.4v-.8c0-3.2 2.8-5.2 6.9-5.2s6.9 2 6.9 5.2v.8'
        'M16 3.9a3.9 3.9 0 0 1 0 7.6m2.7 3.5c2.3.9 3.5 2.6 3.5 4.8v.6"/>'
    ),
    "random": (
        '<rect x="3" y="3" width="18" height="18" rx="4"/>'
        '<path stroke-width="2.7" d="M7.5 7.5h.01M16.5 7.5h.01M12 12h.01M7.5 16.5h.01M16.5 16.5h.01"/>'
    ),
    "settings": (
        '<path d="M2.5 7h3m5.5 0h10.5M2.5 17H13m5.5 0h3"/>'
        '<circle cx="8.25" cy="7" r="2.75"/><circle cx="15.75" cy="17" r="2.75"/>'
    ),
    "rebind": (
        '<path d="M9.6 14.4a4.8 4.8 0 0 1 0-6.8l3.7-3.7a4.8 4.8 0 0 1 6.8 6.8l-1.7 1.7'
        'M14.4 9.6a4.8 4.8 0 0 1 0 6.8l-3.7 3.7a4.8 4.8 0 0 1-6.8-6.8l1.7-1.7"/>'
    ),
    "help": (
        '<circle cx="12" cy="12" r="9.5"/>'
        '<path d="M9.2 9a2.9 2.6 0 1 1 4.7 2.2c-1.3 1-1.9 1.3-1.9 2.5"/>'
        '<path stroke-width="2.45" d="M12 17h.01"/>'
    ),
}


@lru_cache(maxsize=1)
def icon_masks():
    """Rasterize all local SVGs once with the project's Chromium renderer."""
    from playwright.sync_api import sync_playwright

    side, columns = 576, 4
    rows = (len(ICONS) + columns - 1) // columns
    markup = "".join(
        f'<svg width="{side}" height="{side}" viewBox="0 0 24 24" fill="none" stroke="black" '
        f'stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">{svg}</svg>'
        for svg in ICONS.values()
    )
    with sync_playwright() as driver:
        browser = driver.chromium.launch()
        sheet = browser.new_page(viewport={"width": side * columns, "height": side * rows})
        sheet.set_content(
            f'<body style="margin:0;display:grid;grid-template-columns:repeat({columns},1fr)">' + markup
        )
        png = sheet.screenshot(omit_background=True)
        browser.close()
    alpha = Image.open(BytesIO(png)).getchannel("A")
    masks = {}
    for i, name in enumerate(ICONS):
        x, y = i % columns * side, i // columns * side
        mask = alpha.crop((x, y, x + side, y + side))
        bounds = mask.getbbox()
        if not bounds or min(bounds[:2]) <= 0 or max(bounds[2:]) >= side:
            raise ValueError(f"Missing or clipped rich-menu icon: {name}")
        masks[name] = mask
    return masks


@lru_cache(maxsize=32)
def icon_mask(name, size):
    return icon_masks()[name].resize((size, size), Image.Resampling.LANCZOS)


def item_label(labels: dict, key: str) -> str:
    return labels.get(key, key.upper())


def draw_tab(draw, box, label, selected, lang):
    x0, y0, x1, y1 = box
    rounded(draw, box, 75, INK if selected else SURFACE, INK if selected else LINE, 3)
    draw.text(
        ((x0 + x1) // 2, (y0 + y1) // 2),
        label,
        fill=PAPER if selected else INK,
        font=fit_text(draw, label, x1 - x0 - 80, 57, lang=lang),
        anchor="mm",
    )


def draw_card(draw, box, label, icon_name, lang, primary=False):
    x0, y0, x1, y1 = box
    cx = (x0 + x1) // 2
    cy = int(y0 + (y1 - y0) * 0.39)
    size = min(182, round((y1 - y0) * 0.264))
    selected = primary and y1 - y0 > 800
    rounded(draw, box, 72, INK if selected else SURFACE, INK if selected else LINE, 4)
    color = "#F4F1E9" if selected else "#B74A2B"
    if selected:
        size = 260
        cy = round(y0 + (y1 - y0) * 0.425)
    draw.bitmap((cx - size // 2, cy - size // 2), icon_mask(icon_name, size), fill=color)
    draw.text(
        (cx, int(y0 + (y1 - y0) * (0.645 if selected else 0.73))),
        label,
        fill=PAPER if selected else INK,
        font=fit_text(
            draw, label, x1 - x0 - 75, 82 if selected else 67, lang=lang if not label.isascii() else None
        ),
        anchor="mm",
    )


def generate(setup, lang: str, page: str):
    width, height = setup.PAGE_SIZE[page]
    image = Image.new("RGB", (width, height), PAPER)
    draw = ImageDraw.Draw(image)
    labels = setup.LABELS[lang]
    if page in setup.SWITCH_PAGES:
        for box, tab in zip(setup.SWITCH_BOXES, setup.SWITCH_PAGES, strict=True):
            draw_tab(draw, box, labels[f"tab_{tab}"], tab == page, lang)

    for index, (key, box) in enumerate(zip(PAGE_ITEMS[page], setup.CONTENT_BOXES[page], strict=True)):
        draw_card(draw, box, item_label(labels, key), key, lang, primary=(index == 0))

    target = setup.image_path(lang, page)
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(target, optimize=True)
    return target


def main() -> int:
    setup = load_setup()
    for lang, page in setup.MENU_KEYS:
        print(generate(setup, lang, page))
    setup.ensure_images()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
