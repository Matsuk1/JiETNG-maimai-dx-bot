import json
import subprocess
import sys
from uuid import uuid4

import pytest

from gateways import plain, qq_ui
from gateways.cards.render import messages
from gateways.commands import parse_action
from modules.messages import actions, replies
from modules.messages import results as r


def test_gateway_and_command_service_import_in_isolation():
    for code in (
        """
import sys,os
os.environ["PROVIDER"]="qq"
sys.modules["modules"]=None
from gateways.app import app
assert "gateways.line" not in sys.modules and "gateways.cards.render" not in sys.modules
""",
        """
import sys
sys.modules["modules"]=None
from gateways.app import app
from gateways.cards.render import messages
assert messages({"messages":[{"type":"help","topic":"help_index"}]})[0]["type"]=="flex"
""",
        """
import sys,os
sys.modules["gateways"]=sys.modules["linebot"]=None
os.environ["JIETNG_QQ_KEY"]="x"*40
os.environ.pop("JIETNG_LINE_GATEWAY_URL",None)
from modules.application import create_app
app=create_app()
assert "commands.invoke" in app.view_functions
assert "modules.clients.line.adapter" not in sys.modules
assert not any(name.startswith("gateways.") for name in sys.modules)
""",
    ):
        subprocess.run([sys.executable, "-c", code], check=True, timeout=15)


def test_result_expiry_and_one_use():
    slot = replies.Reply("qq", "abc", "ja", None)
    ticket = replies.register(slot)
    assert replies.collect(ticket, "qq", "abc") == dict(job=ticket)
    assert replies.collect(ticket, "wechat", "abc") is None
    replies.smart_reply("x", slot, r.text_message("ok"), addition=False)
    replies.smart_reply("x", slot, r.text_message("late"), addition=False)
    assert replies.collect(ticket, "qq", "abc") == dict(language="ja", messages=[r.text_message("ok")])
    assert replies.collect(ticket, "qq", "abc") is None
    ticket = replies.register(slot)
    slot.expires = 0
    assert replies.collect(ticket, "qq", "abc") is None


@pytest.mark.parametrize("lang", ["zh", "zh-tw", "en", "ja", "ko"])
def test_qq_line_and_text_render_same_wire_data(lang, monkeypatch):
    monkeypatch.setattr(r, "tips", lambda: [])
    monkeypatch.setattr("modules.user_manager.get_user_timezone", lambda uid: 9)
    monkeypatch.setattr(
        "modules.user_db.get_user",
        lambda uid: dict(
            version="jp",
            sega_pwd="hidden",
            personal_info=dict(name="Music", rating="15000", private="hidden"),
        ),
    )
    song = dict(id="abc123", title="Song", type="dx", artist="Music", extra="hidden")
    page = r.song_page("u", "Songs", [dict(song, id=f"{i:06d}") for i in range(31)], 2, "artist", "Music")
    assert len(page["items"]) == 15 and page["items"][0]["id"] == "000015"
    target = str(uuid4())
    monkeypatch.setattr("modules.platform.store.one", lambda *_: (target,))
    search = r.search_results("u", [song], "record", "hidden")
    assert actions.valid_action(parse_action("search-record abc123&id_use=" + target))
    assert not actions.valid_action(parse_action("search-record abc123&id_use=private"))
    assert search["target_profile"] == target
    for item in [
        r.status("Title", "Message"),
        r.account_action("bind", "https://example.com/account"),
        r.text_message("ok"),
        r.profile_result("u", account_id=str(uuid4())),
        r.service_status(
            uptime_str="1h",
            image_queue_size=1,
            web_queue_size=1,
            tasks_today=2,
            song_count=10,
            dxdata_date="2026-12-23",
        ),
        r.export_result(
            "u",
            dict(
                fmt="json",
                best_count=4,
                recent_count=1,
                ttl_minutes=30,
                url="https://example.com/file",
                size=1024,
                path="hidden",
            ),
        ),
        r.ranking("u", [dict(rank=1, name="Music", rating=15000, user_id="hidden")]),
        r.friends("u", "Friends", [dict(name="Music", rating=15000, friend_id="456")]),
        r.nearby("u", "Nearby", [dict(name="Store", distance="300 m", address="Tokyo")]),
        r.sync_result("u", "2026-12-23", 1, {"User Info": True}),
        r.song_image("abc123", "https://example.com/song"),
        search,
        page,
        r.rating(14.0, [(100.5, 300)]),
        r.recognition({"parsed": {"title": "Song", "achievement": 100}, "raw": "hidden"}),
        r.notice(dict(id="123", date="2026-12-23", content={"en": "News"}, voting_enabled=True)),
    ]:
        payload = json.loads(json.dumps(dict(language=lang, messages=[item])))
        assert "hidden" not in str(payload)
        assert plain.view(payload)["text"]
        qq = qq_ui.results(payload, private=True)
        assert qq["text"] and "hidden" not in str(qq)
        if item is search:
            assert target in qq["buttons"][0][0]["action"]["data"]
        if item["type"] == "sync":
            assert qq_ui.results(payload, private=False)["text"] == qq["text"]
        if item["type"] in {"account", "profile", "export"}:
            group = qq_ui.results(payload, private=False)
            assert not group.get("buttons") and not group["images"]
            assert "https://" not in group["text"] and "Music" not in group["text"]
        rendered = messages(payload)
        assert len(rendered) == 1 and rendered[0]["type"] in ("flex", "text", "image")
        if item is search:
            assert target in str(rendered) and target in plain.view(payload)["text"]


def test_group_jobs_never_attach_private_requests_even_if_source_omitted(monkeypatch):
    slot = replies.Reply("qq", "sender", "zh", None, scope="group")
    monkeypatch.setattr(
        replies, "user_exists", lambda uid: pytest.fail("group response attempted to add personal content")
    )
    replies.smart_reply("player", slot, r.text_message("hello"))
    assert slot.take()["messages"] == [r.text_message("hello")]


def test_cross_channel_rendering_stays_out_of_commands():
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "modules"
    for folder in ("commands", "messages"):
        for path in (root / folder).glob("*.py"):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.ImportFrom):
                    assert not (node.module or "").startswith(
                        ("gateways", "modules.clients.line", "linebot")
                    ), path
                elif isinstance(node, ast.Import):
                    assert not any(
                        n.name.startswith(("gateways", "modules.clients.line", "linebot")) for n in node.names
                    ), path
                elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                    assert node.value not in {
                        "flex",
                        "altText",
                        "quickReply",
                        "replyToken",
                        "postback",
                        "refreshmenu",
                    }, path


def test_shared_notice_reminder_is_private_and_read_once(monkeypatch):
    latest = dict(id="news", content={"zh": "命令更新"}, voting_enabled=True)
    read = set()
    monkeypatch.setattr(replies, "user_exists", lambda uid: True)
    monkeypatch.setattr(replies, "get_latest_published_notice", lambda: latest)
    monkeypatch.setattr(replies, "has_user_read_notice", lambda u, n: (u, n) in read)
    monkeypatch.setattr(replies, "record_notice_read", lambda u, n: read.add((u, n)))
    for provider, scope, expected in [("qq", "group", ["text"]), ("discord", "user", ["text", "notice"]),
                                      ("qq", "user", ["text"]), ("line", "user", ["text"])]:
        slot = replies.Reply(provider, "sender", "zh", None, scope=scope)
        replies.smart_reply("player", slot, r.text_message("ok"))
        assert [m["type"] for m in slot.take()["messages"]] == expected
    assert read == {("player", "news")}


@pytest.mark.parametrize("scope", ["group", "user"])
def test_notice_query_and_draft_vote(monkeypatch, scope):
    from types import SimpleNamespace

    from modules import notice_manager
    from modules.commands.handlers import cmd_notice

    slot = replies.Reply("qq", "sender", "zh", None, scope=scope)
    event = SimpleNamespace(user_id="player", reply_token=slot, source_type=scope)
    article = dict(id="abc", status="published", content={"zh": "版本更新"}, voting_enabled=True,
                   button=dict(type="uri", value="https://jietng.org/", label={"zh": "官网"}))
    monkeypatch.setattr(notice_manager, "_load_notices", lambda: [dict(article, status="draft"), article])
    result = cmd_notice(event)
    assert slot.notice_read == (("player", "abc") if scope == "user" else None)
    qq = qq_ui.results(dict(language="zh", messages=[result]), scope == "user")
    assert "版本更新" in qq["heading"] and "vote abc support" in qq["text"]
    url, yes, no = [b["action"] for b in qq["buttons"][0]]
    assert url["type"] == 0 and url["data"] == "https://jietng.org/"
    assert parse_action(no["data"])["vote"] == "oppose"
    monkeypatch.setattr(actions, "get_notice_by_id", lambda key: dict(article, status="draft"))
    monkeypatch.setattr(actions, "record_notice_vote", lambda *args: pytest.fail("draft vote"))
    event.action = parse_action(yes["data"])
    actions.handle_action(event)
    assert slot.messages[0]["text"] == "该投票已关闭"

def test_filter_reference_matches_parser():
    from gateways.plain import describe
    from modules.commands.command_parsers import (
        parse_filter_mode,
        parse_level_rank_progress,
        parse_plate_query,
    )
    from modules.record_manager import filter_progress_entries
    from modules.record_selector import select_records
    from shared.chat_guide import LANGS
    from shared.filter_guide import CHARTS, PROGRESS, filter_text

    for lang in LANGS:
        guide = filter_text(lang)
        assert len(guide) < 1900
        for flag, *_ in (*PROGRESS, *CHARTS):
            assert flag in guide
        for topic in ("plate", "level_rank_progress"):
            output = describe({"type": "help", "topic": topic}, lang)
            assert all(flag in output for flag, _ in PROGRESS)
    for code, *_ in CHARTS:
        _, _, info = select_records([], command=code)
        assert info, code
    entries = [dict(achieved=False, achievement_rate=None), dict(achieved=False, achievement_rate=80),
               dict(achieved=True, achievement_rate=100)]
    for flag, expected in (("-uc", entries[:2]), ("-up", entries[:1]), ("-c", entries[2:]), ("", entries)):
        query = f"prog 14 sss {flag}".strip()
        mode = parse_filter_mode(query)
        assert parse_level_rank_progress(query) == ("14", "sss")
        assert parse_plate_query(f"plate 真極 {flag}") == ("真極", mode)
        assert filter_progress_entries(entries, mode) == expected


@pytest.mark.parametrize("lang", ["zh", "zh-tw", "ja", "ko", "en"])
def test_unbound_sega_action_is_not_an_authentication_failure(monkeypatch, lang):
    from modules.messages import text

    monkeypatch.setenv("LIFF_ID", "fixture")
    monkeypatch.setattr(text, "select_text", lambda values, _: values[lang])
    missing = text.segaid_error()
    assert missing["prompt"] == "bind" and "SEGA" in missing["text"]
    reply = messages(dict(language=lang, messages=[missing]))[0]
    assert reply["type"] == "flex" and reply["contents"]["size"] == "kilo"
    action = reply["contents"]["body"]["contents"][-1]["action"]
    assert action["type"] == "uri" and action["uri"] == "https://liff.line.me/fixture/?action=bind"
    assert "prompt" not in text.sega_auth_error()


@pytest.mark.parametrize("lang", ["zh", "zh-tw", "ja", "ko", "en"])
def test_command_guide_matches_public_actions(lang):
    import json
    from pathlib import Path

    from modules.platform.command_docs import reference
    from modules.platform.control import COMMANDS, identify
    from shared.channel_protocol import PLAYER_COMMANDS

    spec = json.loads(Path("assets/openapi.json").read_text(encoding="utf-8"))
    entries = {item["name"]: item for item in reference(lang, spec)}
    assert not {"scores", "vote", "fix-ocr", "unknown", "crop"} & entries.keys()
    assert "scores" not in PLAYER_COMMANDS and "scores" not in COMMANDS
    assert "30" in entries["ocr"]["notes"][0]
    assert not entries["settings"]["private"]
    assert "rand -help" in entries["help"]["examples"]
    assert identify("rand -help") == ("random_song", True)
    assert identify("filters -help") == ("filters", True)


@pytest.mark.parametrize("lang", ["en", "ja", "zh", "zh-tw", "ko"])
def test_service_status_text_and_flex_agree(lang):
    from gateways.service_status import snapshot

    stats = dict(uptime_str="1d 0h 3m", image_queue_size=2, web_queue_size=4,
                 tasks_today=1234, song_count=1900, region="intl", dxdata_date="2026-12-25")
    item = dict(type="service", stats=stats, tips=[])
    status = snapshot(stats, lang)
    assert status.waiting and "2" in status.queue and "4" in status.queue
    text = plain.describe(item, lang)
    card, = messages(dict(language=lang, messages=[item]))
    assert card["contents"]["size"] == "kilo"
    flex = json.dumps(card["contents"], ensure_ascii=False)
    for value in (status.title, status.queue, "1,234", "1,900", "INTL", "2026-12-25"):
        assert value in flex and value in text
    stats.update(uptime_str="0d 0h 0m", image_queue_size=0, web_queue_size=0, song_count=0)
    idle = snapshot(stats, lang)
    assert not idle.waiting and idle.queue != status.queue
    assert idle.rows[0][1] and "0d" not in idle.text()
    assert "2026-12-25" not in idle.text() and "INTL" not in idle.text()
