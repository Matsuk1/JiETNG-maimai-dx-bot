import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _setup_module():
    path = ROOT / "scripts" / "setup_rich_menu.py"
    spec = importlib.util.spec_from_file_location("setup_rich_menu_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_account_buttons_are_liff_uri_actions():
    setup = _setup_module()
    liff_id = "2009007637-test"

    start = setup.page_actions("en", "start", liff_id)
    profile = setup.page_actions("en", "profile", liff_id)

    assert start[0] == {
        "type": "uri",
        "label": "Link Account",
        "uri": f"https://liff.line.me/{liff_id}/?action=bind",
    }
    assert start[1]["data"] == "notice"
    assert profile[0]["uri"].endswith("?action=settings")
    assert [a.get("data") for a in profile] == [None, "friends", None, "notice"]
    from shared.chat_guide import command_link
    for lang in setup.LANGUAGES:
        for page in ("start", "profile"):
            action = setup.page_actions(lang, page, liff_id)[2]
            assert action["type"] == "uri" and action["uri"] == command_link(lang)[1]
            assert "data" not in action


def test_query_actions_prefill_only_the_prefix():
    actions = _setup_module().page_actions("zh", "extra", "sample")
    assert [a.get("fillInText") for a in actions] == ["song ", "rcd ", "rand ", "prog ", "plate ", "ocr"]
    for action in actions:
        assert action["data"] == "richmenu=input"
        assert action["inputOption"] == "openKeyboard"


def test_score_menu_buttons_run_directly_without_chat_commands():
    setup = _setup_module()
    actions = setup.page_actions("zh", "main", "test-liff")
    assert all(action["type"] == "postback" for action in actions)
    assert [a["data"] for a in actions] == ["b50", "update", "player:recent", "ab50", "ap50", "help best"]


def test_full_menu_matrix():
    setup = _setup_module()
    assert len(setup.MENU_KEYS) == 20
    setup.ensure_images()
    for lang, page in setup.MENU_KEYS:
        doc = setup.menu_payload(lang, page, "sample")
        assert len(setup.content_boxes(page)) == len(setup.page_actions(lang, page, "sample"))
        for area in doc["areas"]:
            bounds = area["bounds"]
            assert 0 <= bounds["x"] < bounds["x"] + bounds["width"] <= doc["size"]["width"]
            assert 0 <= bounds["y"] < bounds["y"] + bounds["height"] <= doc["size"]["height"]
            assert area["action"]["label"]


def test_menu_art_matches_actions_and_keeps_icons_distinct():
    from PIL import Image, ImageChops

    from scripts import generate_rich_menu_assets as art

    setup = _setup_module()
    icons = {}
    for lang, page in setup.MENU_KEYS:
        path = setup.image_path(lang, page)
        assert path.stat().st_size <= setup.MAX_UPLOAD_BYTES
        with Image.open(path) as image:
            for key, box, action in zip(
                art.PAGE_ITEMS[page],
                setup.content_boxes(page),
                setup.page_actions(lang, page, "test"),
                strict=True,
            ):
                assert action["label"] == art.item_label(setup.LABELS[lang], key)
                x0, y0, x1, y1 = box
                # Keep text and borders out of the sampled icon area.
                crop = image.crop((x0 + 40, y0 + 40, x1 - 40, y0 + int((y1 - y0) * 0.58)))
                bg = Image.new("RGB", crop.size, crop.getpixel((0, 0)))
                bounds = (
                    ImageChops.difference(crop, bg)
                    .convert("L")
                    .point(lambda v: 255 if v > 50 else 0)
                    .getbbox()
                )
                assert bounds, (lang, key)
                left, top, right, bottom = bounds
                assert abs(left + right - crop.width) < 12, (lang, key)
                assert min(right - left, bottom - top) >= 85, (lang, key)
                # A repeated action must use the same drawing in all locales.
                shape = crop.crop(bounds).tobytes()
                assert icons.setdefault((page, key), shape) == shape
    assert len({icons["main", key] for key in ("b50", "ab50", "ap50")}) == 3
