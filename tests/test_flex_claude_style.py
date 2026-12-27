from pathlib import Path
from unittest.mock import patch

from gateways.cards import layout, notices, profiles, service, songs
from gateways.cards.help import generate_help_index_flex
from gateways.cards.stores import generate_store_buttons
from gateways.line_ui import group_welcome


def walk(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk(child)


def test_shared_flex_palette_uses_warm_claude_accent():
    assert layout.COLOR_BRAND == "#C96442"
    assert layout.COLOR_BRAND_SOFT == "#F6E7E0"
    assert layout.COLOR_SURFACE == "#FFFDF9"


def test_product_header_is_sparse_not_a_nested_card():
    header = layout.standard_product_header("Profile", "JiETNG")
    assert header["contents"][0]["text"] == "Profile"
    assert [node.get("text") for node in walk(header) if node.get("type") == "text"] == ["Profile"]
    assert "cornerRadius" not in header
    assert "borderColor" not in header
    assert "backgroundColor" not in header


def test_copy_actions_render_as_compact_icons_without_visible_labels():
    user = {
        "sega_id": "example",
        "version": "jp",
        "personal_info": {"name": "Player", "rating": 15000},
    }
    with (
        patch.object(profiles, "normalize_language", return_value="ja"),
    ):
        profile = profiles.generate_user_info_flex("ja", account_id="U123", user_data=user)
        export = service.generate_export_flex(
            "ja",
            {
                "size": 2048,
                "fmt": "json",
                "best_count": 50,
                "recent_count": 10,
                "ttl_minutes": 15,
                "url": "https://example.test/export",
            },
        )

    for payload in (profile, export):
        clipboard_box = next(
            node for node in walk(payload) if node.get("action", {}).get("type") == "clipboard"
        )
        assert clipboard_box["width"] == "32px"
        assert clipboard_box["height"] == "32px"
        assert clipboard_box["contents"][0]["text"] == "⧉"
        visible_text = [node.get("text") for node in walk(clipboard_box) if node.get("type") == "text"]
        assert visible_text == ["⧉"]


def test_export_flex_is_a_compact_metric_sheet_with_icon_only_actions():
    payload = service.generate_export_flex(
        "ja",
        {
            "size": 707584,
            "fmt": "json",
            "best_count": 1192,
            "recent_count": 50,
            "ttl_minutes": 30,
            "url": "https://example.test/export",
        },
    )

    nodes = list(walk(payload))
    title = next(node for node in nodes if node.get("adjustMode") == "shrink-to-fit")
    visible_text = [node.get("text") for node in nodes if node.get("type") == "text"]
    action_icons = [
        node["contents"][0]["text"]
        for node in nodes
        if node.get("action", {}).get("type") in {"uri", "clipboard"} and node.get("contents")
    ]

    assert title["size"] == "md"
    assert title["wrap"] is False
    assert title["adjustMode"] == "shrink-to-fit"
    assert {"Best", "Recent", "JSON", "691 KB"}.issubset(visible_text)
    assert "説明" not in visible_text
    assert "注意" not in visible_text
    assert "·" not in visible_text
    assert set(action_icons) == {"↓", "⧉"}
    assert not any(node.get("type") == "button" for node in nodes)

    expiry = next(node for node in nodes if node.get("text") == "リンクは 30 分後に自動で失効します")
    assert expiry["align"] == "start"

    icon_row = next(
        node
        for node in nodes
        if node.get("type") == "box"
        and node.get("layout") == "horizontal"
        and [child.get("width") for child in node.get("contents", [])] == ["32px", "32px"]
    )
    assert icon_row["alignItems"] == "center"
    assert [child["height"] for child in icon_row["contents"]] == ["32px", "32px"]


def test_profile_flex_uses_dividers_instead_of_gray_row_cards():
    user = {
        "sega_id": "example",
        "version": "jp",
        "personal_info": {"name": "Player", "rating": 15000},
    }
    with (
        patch.object(profiles, "normalize_language", return_value="en"),
    ):
        payload = profiles.generate_user_info_flex("en", account_id="U123", user_data=user)

    nodes = list(walk(payload))
    colors = {node.get("backgroundColor") for node in nodes if node.get("backgroundColor")}
    assert "#3C7FE8" not in colors
    assert "#F8FAFC" not in colors
    assert layout.COLOR_SURFACE in colors
    assert any(node.get("type") == "separator" and node.get("color") == layout.COLOR_BORDER for node in nodes)


def test_profile_line_id_stays_on_one_adaptive_line_before_copy_icon():
    line_id = "U0b3989b7f797f4d22d2bd1b89ca530b3"
    with (
        patch.object(profiles, "normalize_language", return_value="ja"),
    ):
        payload = profiles.generate_user_info_flex("ja", account_id=line_id, user_data=None)

    line_id_text = next(
        node for node in walk(payload) if node.get("type") == "text" and node.get("text") == line_id
    )
    assert line_id_text["size"] == "xs"
    assert line_id_text["wrap"] is False
    assert line_id_text["adjustMode"] == "shrink-to-fit"


def test_tip_ad_content_keeps_space_below_its_divider():
    tip_box = notices.generate_tip_ad_box(
        {"type": "tip", "text": {"ja": "Support JiETNG"}},
        "ja",
    )

    assert tip_box["contents"][0]["type"] == "separator"
    assert tip_box["contents"][1]["margin"] == "lg"
    assert tip_box["spacing"] == "none"
    assert tip_box["paddingBottom"] == "8px"


def test_all_flex_generators_reject_legacy_generic_blue_and_cold_gray():
    root = Path(__file__).resolve().parents[1]
    sources = [
        *sorted((root / "gateways/cards").glob("*.py")),
    ]
    legacy_tokens = ("#3C7FE8", "#315B7D", "#007AFF", "#E8EEF5", "#F8FAFC")
    combined = "\n".join(path.read_text() for path in sources)
    for token in legacy_tokens:
        assert token not in combined


def test_representative_flex_families_build_with_the_warm_contract():
    user = {
        "sega_id": "example",
        "version": "jp",
        "personal_info": {"name": "Player", "rating": 15000},
    }
    export_meta = {
        "size": 2048,
        "fmt": "json",
        "best_count": 50,
        "recent_count": 10,
        "ttl_minutes": 15,
        "url": "https://example.test/export",
    }
    with (
        patch.object(profiles, "normalize_language", return_value="en"),
        patch.object(profiles, "tip_ad_boxes", return_value=[]),
    ):
        messages = [
            service.generate_status_flex("Status", "Ready"),
            service.generate_account_action_flex("settings", "https://example.test/settings"),
            *group_welcome(),
            service.generate_export_flex("user", export_meta),
            notices.generate_notice_flex({"content": "Notice", "date": "2026-10-27"}, "user"),
            profiles.generate_user_info_flex("en", account_id="user", user_data=user),
            profiles.generate_update_result_flex("user", "2026-10-27", 1.2, {"User Info": True}),
            songs.generate_song_list_flex(
                "user",
                "Songs",
                [{"id": "000001", "title": "Song", "artist": "Artist"}],
                1,
                "search-song",
                "Song",
            ),
            profiles.generate_ranking_flex(
                "user", [{"rank": 1, "name": "Player", "rating": 15000, "is_user": True}]
            ),
            profiles.generate_friend_buttons(
                "user", "Friends", [{"name": "Friend", "rating": 14000, "friend_id": "123456789012345"}]
            ),
            songs.generate_rc_flex(14.0, [(100.5, 300)]),
            profiles.generate_bot_status_flex("1h", 0, 0, 10, 1000, "2026-10-27"),
            generate_store_buttons(
                "user",
                "Nearby stores",
                [
                    {
                        "name": "Arcade",
                        "address": "Tokyo",
                        "distance": "1.2 km",
                        "lat": 35.0,
                        "lng": 139.0,
                    }
                ],
            ),
        ]

    for message in messages:
        payload = message
        serialized = str(payload)
        assert payload["type"] == "flex"
        assert "#3C7FE8" not in serialized
        assert "#315B7D" not in serialized
        assert "#007AFF" not in serialized


def test_shared_metric_and_utility_primitives_are_flat_not_pills():
    metric = layout.metric_card("Uptime", "1h")
    utility = layout.round_icon_action("→", {"type": "message", "label": "Open", "text": "open"})
    page_action = layout.pill_action_box("Next", {"type": "message", "label": "Next", "text": "next"})

    assert "backgroundColor" not in metric
    assert "cornerRadius" not in metric
    assert utility["width"] == utility["height"] == "32px"
    assert utility["cornerRadius"] == "8px"
    assert page_action["cornerRadius"] == "8px"


def test_help_uses_the_same_menu_and_copyable_examples_in_every_language(monkeypatch):
    import json

    from gateways import line_ui
    from gateways.cards.help import command_help_message
    from gateways.commands import parse_action
    from modules.commands.command_help import HELP_TOPICS

    monkeypatch.setenv("SUPPORT_PAGE", "https://example.invalid/docs")
    for lang in line_ui.CODES:
        menu = generate_help_index_flex(lang)
        assert line_ui.view(dict(command="help", language=lang, origin="",text="old")) == [menu]
        assert menu["contents"]["type"] == "bubble"
        [action] = [node["action"] for node in walk(menu) if "action" in node]
        assert action["type"] == "uri"
        assert action["uri"] == f"https://jietng.org/player/commands?lang={lang}"
        assert "quickReply" not in menu
        for key in ("best", "filters"):
            card = command_help_message(key, lang)
            assert len(json.dumps(card["contents"], ensure_ascii=False).encode()) < 50000
            pages = card["contents"]["contents"]
            assert len(pages) <= 12
            for page in pages:
                assert page["size"] == "mega"
                footer = page["footer"]
                assert footer["layout"] == "vertical"
                [link] = footer["contents"]
                [label] = link["contents"]
                assert label["text"] == link["action"]["label"] + "  ↗"
                assert label["align"] == "center" and not label["wrap"]
                assert len(json.dumps(page, ensure_ascii=False).encode()) < 12000
                assert link["action"]["uri"] == f"https://jietng.org/player/commands?lang={lang}"
            assert not any(n.get("type") == "message" or n.get("data","").startswith("help ") for n in walk(card))
            assert any(n.get("clipboardText") for n in walk(card))
        assert parse_action("help filters")["topic"] in HELP_TOPICS
    from shared.channel_protocol import CHAT_RANKS
    all_scores = command_help_message("best", "zh")
    assert "unknown" not in str(all_scores)
    assert set(CHAT_RANKS) <= {n.get("data") for n in walk(all_scores)}
    policy = {"best50":{"prefix":"!"},"best40":{"hidden":True}}
    card = command_help_message("best","zh",policy)
    samples = [n.get("data") for n in walk(card)]
    assert "!b50" in samples and "b40" not in samples and "ab35" in samples


def test_notice_and_tip_keep_the_same_localized_action():
    for kind, field, value in [('uri', 'uri', 'https://example.test'), ('message', 'text', 'help')]:
        button = {'type': kind, 'value': value, 'label': {'ja': '開く', 'en': 'Open'}}
        with patch.object(notices, 'normalize_language', return_value='en'):
            notice = notices.generate_notice_flex({'content': 'Notice', 'button': button})
        tip = notices.generate_tip_ad_box({'text': {'en': 'Tip'}, 'type': 'tip', 'button': button}, 'en')
        expected = {'type': kind, field: value, 'label': 'Open →'}
        for payload in (notice, tip):
            assert any(node.get('action') == expected for node in walk(payload))

def test_song_navigation_is_one_row_and_vote_actions_have_no_empty_footer():
    page = songs.generate_song_list_flex("zh", "Songs", [dict(id="000001", title="Song")],
                                         2, "artist", "Example", total=35)
    controls = page["contents"]["body"]["contents"][-1]
    assert controls["layout"] == "horizontal"
    actions = [box["contents"][0]["action"] for box in controls["contents"]]
    assert actions[0]["data"] == "artist Example 1"
    assert actions[1]["type"] == "uri"
    assert actions[2]["data"] == "artist Example 3"
    notice = notices.generate_notice_flex(dict(content="Test", voting_enabled=True, id="news"), "zh")
    assert "footer" not in notice["contents"]
    assert len(notice["contents"]["body"]["contents"][-1]["contents"]) == 2


def test_original_result_and_friend_card_layouts():
    from gateways.cards.render import render
    from shared.catalog import language_codes

    for lang in language_codes():
        for success in (True, False):
            result = render(dict(type="sync", update_time="12:34", elapsed_time=1.25,
                                 func_status={"Best Records": success}, success=success, timezone=9,
                                 tips=[dict(type="tip", text={lang: "Test tip"})]), lang)["contents"]
            assert result["size"] == "mega" and result["body"]["paddingAll"] == "18px"
            header, metrics, *rest = result["body"]["contents"]
            assert header["paddingBottom"] == "11px" and header["contents"][0]["size"] == "lg"
            update, divider, elapsed = metrics["contents"][0]["contents"]
            assert "(UTC+9)" in update["contents"][0]["text"]
            assert update["contents"][1]["text"] == "12:34" and divider["type"] == "separator"
            assert elapsed["contents"][1]["text"] == "1.25s"
            assert elapsed["contents"][1]["color"] == (layout.COLOR_SUCCESS if success else layout.COLOR_DANGER)
            assert len(rest) == (1 if success else 3) and "Test tip" in str(rest[-1])

        ocr = render(dict(type="recognition", items=[dict(parsed=dict(title="Demo", achievement=100))]), lang)
        assert ocr["contents"]["body"]["paddingAll"] == "18px"
        assert ocr["contents"]["body"]["contents"][0]["paddingBottom"] == "13px"

        roster = [dict(name="Player", rating=15000, friend_id=f"{i:015}") for i in range(13)]
        cards = render(dict(type="friends", items=roster, title="Friends"), lang)["contents"]
        assert cards["type"] == "carousel"
        assert [len(c["body"]["contents"][::2]) for c in cards["contents"]] == [7, 6]
        for card in cards["contents"]:
            assert card["size"] == "mega" and card["body"]["paddingAll"] == "16px"
            assert card["header"]["contents"][-1]["width"] == "32px"
            assert "Rating: 15000" in str(card)
        assert [v["fillInText"] for v in walk(cards) if "fillInText" in v] == [
            "fr " + row["friend_id"] for row in roster
        ]
