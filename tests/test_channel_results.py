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
        if item["type"] in {"account", "profile", "sync", "export"}:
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
