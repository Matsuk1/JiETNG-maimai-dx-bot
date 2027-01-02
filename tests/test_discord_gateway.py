"""Offline contract tests for the Discord interaction client."""

import asyncio
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest

discord = pytest.importorskip("discord")

from gateways.discord_client.__main__ import Gateway  # noqa: E402
from gateways.discord_client.interactions import deliver, envelope  # noqa: E402
from gateways.discord_client.transport import Channel  # noqa: E402


def test_discord_client():
    async def scenario():
        client = Gateway()
        assert not client.intents.message_content
        names = {cmd.name for cmd in client.routes.get_commands()}
        assert not {"login", "unknown"} & names
        from shared.channel_protocol import CHAT_COMMANDS, short_name
        assert names == {word for name, *_ in CHAT_COMMANDS for word in (name, short_name(name))} | {"jietng", "filters"}
        user = NS(id=12, display_name="m", display_avatar="https://cdn.discordapp.com/avatars/x")
        guild = NS(id=13, guild=NS(name="a", icon=None), name="b", type=discord.ChannelType.text)
        event = envelope(user, guild, 123, True)
        assert event["display"]["title"] == "a · #b" and event["scope"] == "group"
        assert event["display"]["picture"] == ""
        server = NS(name="Studio", icon="https://cdn.discordapp.com/icons/123/test.png",
                    get_channel_or_thread=lambda channel_id: guild if channel_id == guild.id else None)
        partial = envelope(user, NS(id=guild.id), 124, True, server)
        assert partial["display"]["title"] == "Studio · #b"
        assert partial["display"]["picture"] == server.icon
        dm = envelope(user, NS(id=2, type=discord.ChannelType.private), 1, False)
        assert dm["display"]["picture"] == user.display_avatar
        channel = Channel("http://127.0.0.1:5000", "x" * 32)
        try:
            url = "https://jietng.org/account/discord"
            channel.post = AsyncMock(return_value=dict(url=url, note="Discord"))
            send = AsyncMock()
            await deliver(channel, event, "account", None, send)
            assert send.await_args.kwargs["view"].children[0].url == url
            assert channel.post.await_args.args[1]["private"] is False
            assert await channel.run(dm, "link") == ("Discord", url)
            assert channel.post.await_args.args[1]["text"] == "bind"
            from shared.channel_protocol import RANK_COMMANDS
            channel.post.return_value = dict(messages=[])
            for aliases in RANK_COMMANDS:
                for alias in aliases:
                    for suffix in ("", " -diff master"):
                        await channel.run(dm, "/" + alias + suffix)
                        channel.post.assert_awaited_with("/commands", dict(dm, text=alias + suffix), None)
            channel.post.side_effect = [
                dict(job="id"),
                dict(language="zh", messages=[dict(type="text", text="ok")]),
            ]
            assert await channel.run(dm, "ocr", b"image") == ("ok", None)
            assert channel.post.await_args_list[-2].args == ("/commands", dict(dm, text="ocr"), b"image")
            channel.post.assert_awaited_with("/result", dict(subject="12", job="id"))
        finally:
            await channel.http.close()
            await client.close()

    asyncio.run(scenario())


def test_help_embed_and_notice_vote_use_the_clicking_member():
    async def scenario():
        channel = Channel("http://127.0.0.1:5000", "x" * 32)
        try:
            send = AsyncMock()
            guild = NS(id=13, guild=NS(name="a", icon=None), name="b", type=discord.ChannelType.text)
            author = NS(id=12, display_name="m", display_avatar="https://example.org/avatar")
            event = envelope(author, guild, 123, True)
            channel.post = AsyncMock(return_value=dict(language="en", command="help"))
            await deliver(channel, event, "help", None, send)
            assert send.await_args.args == (None,)
            [button] = send.await_args.kwargs["view"].children
            assert button.url == "https://jietng.org/player/commands?lang=en"
            channel.post.return_value = dict(language="en", messages=[dict(type="text", text="result"),
                dict(type="notice", notice=dict(id="news", content={"en": "Update"}, voting_enabled=True))])
            await deliver(channel, event, "notice", None, send)
            assert send.await_args_list[-2].args == ("result",)
            assert send.await_args.kwargs["embed"].description == "Update"
            ctx = NS(channel=guild, guild=guild.guild, user=NS(id=42, display_name="voter", display_avatar=""),
                     id=789, response=AsyncMock(), followup=AsyncMock())
            channel.post.return_value = dict(language="en", messages=[dict(type="text", text="ok")])
            await send.await_args.kwargs["view"].children[0].callback(ctx)
            vote = channel.post.await_args.args[1]
            assert vote["subject"] == "42"
            assert vote["action"] == dict(name="vote", vote="support", notice_id="news")
            assert ctx.followup.send.await_args.kwargs["ephemeral"]
            binding = dict(label="Link", note="Link account", url="https://jietng.org/player/bind")
            channel.post.return_value = dict(language="en", player=dict(discord_bind=binding),
                                             messages=[dict(type="text", text="Link")])
            await send.await_args.kwargs["view"].children[0].callback(ctx)
            private = ctx.followup.send.await_args.kwargs
            assert private["ephemeral"] and private["view"].children[0].url == binding["url"]
        finally:
            await channel.http.close()

    asyncio.run(scenario())


def test_discord_group_bind_owner_and_slash_visibility():
    async def scenario():
        client = Gateway()
        channel = Channel("http://127.0.0.1:5000", "x" * 32)
        client.channel = channel
        user = NS(id=12, display_name="sender", display_avatar="")
        guild = NS(name="Studio", icon=None)
        room = NS(id=13, name="chat", type=discord.ChannelType.text, guild=guild)
        event = envelope(user, room, 101, True, guild)
        url = "https://jietng.org/account/discord?to=bind"
        binding = dict(label="Link account", note="Sign in", url=url)
        response = dict(text="/bind", discord_bind=binding)
        channel.post = AsyncMock(return_value=response)
        try:
            ctx = NS(user=user, guild=guild, channel=room, id=101, response=AsyncMock(), followup=AsyncMock())
            await client.routes.get_command("bind").callback(ctx)
            ctx.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
            private = ctx.followup.send.await_args.kwargs
            assert private["ephemeral"] and private["view"].children[0].url == url
            request = channel.post.await_args.args[1]
            assert request["scope"] == "group" and not request["private"] and request["subject"] == "12"

            channel.post.side_effect = [
                dict(language="zh", messages=[dict(type="text", prompt="bind", text="尚未绑定 SEGA 账号。")]),
                response,
            ]
            send = AsyncMock()
            await deliver(channel, event, "b50", None, send, ephemeral=True)
            assert send.await_args.args == ("尚未绑定 SEGA 账号。",)
            assert send.await_args.kwargs["view"].children[0].url == url
            channel.post.side_effect = None

            for command in ("bind", "link", "!connect"):
                if command.startswith("!"):
                    channel.post.return_value = dict(messages=[dict(type="text", text="/bind")], player=response)
                send = AsyncMock()
                await deliver(channel, event, command, None, send)
                view = send.await_args.kwargs["view"]
                assert not view.children[0].url and url not in str(view.to_components())
                assert "Link your account" in send.await_args.args[0]
                other = NS(user=NS(id=42), response=AsyncMock())
                await view.children[0].callback(other)
                assert "/bind" in other.response.send_message.await_args.args[0]
                assert other.response.send_message.await_args.kwargs == {"ephemeral": True}
                owner = NS(user=user, response=AsyncMock())
                await view.children[0].callback(owner)
                result = owner.response.send_message.await_args.kwargs
                assert result["ephemeral"] and result["view"].children[0].url == url
        finally:
            await client.close()

    asyncio.run(scenario())

def test_discord_result_selection_is_private_and_owner_only():
    async def scenario():
        channel = NS(run=AsyncMock())
        send = AsyncMock()
        item = dict(type="friends", title="Friends", items=[dict(name="Player", rating=1234, friend_id="001234567890123")])
        channel.run.return_value = (dict(language="en", messages=[item]), None)
        await deliver(channel, dict(subject="12"), "friends", None, send)
        view = send.await_args.kwargs["view"]
        assert "001234567890123" not in str(view.to_components())
        select = view.children[0]
        assert select.options[0].label == "Player"
        ctx = NS(user=NS(id=13, display_name="User", display_avatar=""), response=AsyncMock(),
                 followup=AsyncMock(), id=123, guild=None, channel=NS(id=1, type=discord.ChannelType.private))
        await select.callback(ctx)
        assert ctx.response.send_message.await_args.kwargs["ephemeral"]
        assert channel.run.await_count == 1
        ctx.user.id = 12
        channel.run.return_value = ("Done", None)
        from unittest.mock import PropertyMock, patch
        with patch.object(type(select), "values", new_callable=PropertyMock, return_value=["0"]):
            await select.callback(ctx)
        assert channel.run.await_count == 1
        modal = ctx.response.send_modal.await_args.args[0]
        assert modal.command.default == "fr 001234567890123"
        with patch.object(type(modal.command), "value", new_callable=PropertyMock, return_value="fr 001234567890123 ab50"):
            await modal.on_submit(ctx)
        assert channel.run.await_args.args[1] == "fr 001234567890123 ab50"
        assert ctx.followup.send.await_args.kwargs["ephemeral"]

    asyncio.run(scenario())


def test_ocr_slash_can_use_sender_screenshot_or_explicit_upload(monkeypatch):
    async def scenario():
        client = Gateway()
        handler = client.routes.get_command("ocr")
        assert not handler.parameters[0].required
        user = NS(id=12, display_name="sender", display_avatar="")
        room = NS(id=13, type=discord.ChannelType.private)
        ctx = NS(user=user, guild=None, guild_id=None, channel=room, id=1, response=AsyncMock())
        reply = AsyncMock()
        monkeypatch.setattr("gateways.discord_client.interactions.private_reply", reply)
        client.screenshots.remember(room.id, user.id, 1, "mine")
        client.screenshots.remember(room.id, 22, 2, "other")
        await handler.callback(ctx)
        assert reply.await_args.args[-1] == "mine"
        await handler.callback(ctx, "explicit")
        assert reply.await_args.args[-1] == "explicit"
        client.screenshots.forget(room.id, 1)
        await handler.callback(ctx)
        assert reply.await_args.args[-1] is None

    asyncio.run(scenario())


def interaction(uid=12):
    guild = NS(name="Guild", icon=None)
    return NS(user=NS(id=uid, display_name="Player", display_avatar=""), guild=guild, guild_id=111,
              channel=NS(id=20, type=discord.ChannelType.text, name="general", guild=guild), id=51,
              response=AsyncMock(), followup=AsyncMock(), edit_original_response=AsyncMock())


def test_discord_slash_visibility_selected_before_deferral():
    async def scenario():
        client = Gateway()
        try:
            client.channel = NS(run=AsyncMock(return_value=("ok", None)), http=NS(close=AsyncMock()))
            for name, args, public in [
                ("help", (), True), ("filters", (), True), ("notice", (), True), ("info", ("L9",), True),
                ("ver", ("PRiSM",), True), ("song", ("L9",), True), ("rand", ("14+",), True),
                ("rank", ("jp",), True), ("rank", (), False), ("lv", ("13",), False),
                ("friends", (), False), ("fr", ("12345654321",), False), ("sync", (), False),
                ("settings", (), False), ("recent", (), False), ("b50", (), False), ("rcd", ("L9",), False),
                ("jietng", ("export json",), False), ("jietng", ("!custom",), False),
            ]:
                ctx = interaction()
                await client.routes.get_command(name).callback(ctx, *args)
                ctx.response.defer.assert_awaited_once_with(ephemeral=not public, thinking=True)
                assert ctx.followup.send.await_args.kwargs["ephemeral"] is not public
                event = client.channel.run.await_args.args[0]
                assert event["scope"] == "group" and event["conversation"] == "20"
                assert event.get("ephemeral", False) is not public
                assert event.get("public_only", False) is public
        finally:
            await client.close()

    asyncio.run(scenario())


def test_discord_roster_and_recent_update_same_message():
    from gateways.discord_client.interactions import result_card

    async def scenario():
        roster = [dict(name=f"Player {i}", rating=15000, friend_id=f"{i:015}") for i in range(25)]
        for kind, rows in (("friends", roster), ("recent", [
            dict(name="Test", score="100.0000%", ra=302, type="dx", difficulty="master", song_id="001234")
        ])):
            page = dict(type=kind, items=rows, page=1, pages=2)
            channel = NS(run=AsyncMock(return_value=(dict(language="zh", messages=[dict(page, page=2)]), None)))
            card = result_card(channel, "12", page, "zh")
            assert len(card["view"].children[0].options) == len(rows)
            assert "000000000000001" not in str(card["view"].to_components())
            if kind == "recent":
                assert "100.0000%" in card["embed"].fields[0].value
            next_page = card["view"].children[-1]
            await next_page.callback(interaction(13))
            channel.run.assert_not_awaited()
            ctx = interaction()
            await next_page.callback(ctx)
            ctx.response.defer.assert_awaited_once_with()
            event, cmd = channel.run.await_args.args
            assert cmd == kind + " 2" and event["ephemeral"]
            assert ctx.edit_original_response.await_args.kwargs["view"].children[-1].disabled
            ctx.followup.send.assert_not_awaited()
            channel.run.return_value = ("Error", None)
            await next_page.callback(ctx)
            assert ctx.followup.send.await_args.kwargs["ephemeral"]
            assert ctx.edit_original_response.await_count == 1

    asyncio.run(scenario())


def test_discord_song_selection_scores_and_announcements():
    from unittest.mock import PropertyMock, patch

    async def scenario():
        channel = Channel("http://127.0.0.1:5000", "x" * 32)
        try:
            send = AsyncMock()
            event = interaction()
            source = envelope(event.user, event.channel, 112, True)
            channel.post = AsyncMock(return_value=dict(language="zh", songs=[
                dict(id="001234", title="Test", type="dx", artist="Artist")
            ]))
            await deliver(channel, source, "song Test", None, send)
            select = send.await_args.kwargs["view"].children[0]
            assert "Artist" in select.options[0].description
            image = dict(type="image", url="https://test.invalid/song.jpg", action={"name": "record"}, song_id="001234")
            channel.post.return_value = dict(language="zh", messages=[image])
            other = interaction(37)
            with patch.object(type(select), "values", new_callable=PropertyMock, return_value=["0"]):
                await select.callback(other)
            request = channel.post.await_args.args[1]
            assert request["subject"] == "37" and request["ephemeral"] and request["action"]["name"] == "song"
            details = other.followup.send.await_args.kwargs
            assert details["ephemeral"] and details["embed"].image.url == image["url"]
            await details["view"].children[0].callback(other)
            request = channel.post.await_args.args[1]
            assert request["subject"] == "37" and request["ephemeral"] and request["action"]["name"] == "record"

            await deliver(channel, source, "rand 14+", None, send)
            await send.await_args.kwargs["view"].children[-1].callback(other)
            assert other.response.send_modal.await_args.args[0].command.default == "rand 14+"

            channel.post.return_value = dict(language="zh", messages=[dict(type="image", url=image["url"])])
            await deliver(channel, source, "b50 -lv 13+", None, send)
            selector = send.await_args.kwargs["view"].children[0]
            with patch.object(type(selector), "values", new_callable=PropertyMock, return_value=["ab50"]):
                await selector.callback(event)
            assert event.response.send_modal.await_args.args[0].command.default == "ab50 -lv 13+"

            notice = dict(id="notice", content={"zh": "Vote"}, voting_enabled=True,
                          button=dict(type="message", label={"zh": "查成绩"}, value="b50"))
            channel.post.return_value = dict(language="zh", messages=[dict(type="notice", notice=notice)])
            await deliver(channel, source, "notice", None, send)
            buttons = send.await_args.kwargs["view"].children
            assert len(buttons) == 3
            await buttons[0].callback(other)
            assert other.response.send_modal.await_args.args[0].command.default == "b50"
        finally:
            await channel.http.close()

    asyncio.run(scenario())


def test_ordinary_mention_requires_the_author_to_open_private_result():
    async def scenario():
        client = Gateway()
        client._connection.user = NS(id=99)
        client.channel = NS(run=AsyncMock(return_value=("secret", None)), http=NS(close=AsyncMock()))
        try:
            ctx = interaction()
            room = ctx.channel
            room.send = AsyncMock()
            message = NS(content="<@99> friends", webhook_id=None, author=NS(id=12, bot=False, display_name="user",
                         display_avatar=""), guild=ctx.guild, channel=room, id=1, attachments=[], stickers=[])
            await client.on_message(message)
            assert not room.send.await_args.args and list(room.send.await_args.kwargs) == ["view"]
            button = room.send.await_args.kwargs["view"].children[0]
            await button.callback(interaction(13))
            client.channel.run.assert_not_awaited()
            await button.callback(ctx)
            assert client.channel.run.await_args.args[0]["ephemeral"]
            assert ctx.followup.send.await_args.kwargs["ephemeral"]
            assert ctx.followup.send.await_args.args == ("secret",)
        finally:
            await client.close()

    asyncio.run(scenario())


def test_discord_sync_actions_and_ranking_embed():
    from gateways.discord_client.interactions import send_cards

    async def scenario():
        send = AsyncMock()
        channel = NS(run=AsyncMock(return_value=("ok", None)))
        sync = dict(type="sync", update_time="2026-12-25", success=True, func_status={})
        await send_cards(send, channel, dict(language="zh", messages=[sync]), "12")
        buttons = send.await_args.kwargs["view"].children
        assert [b.label for b in buttons] == ["B50", "最近游玩"]
        await buttons[1].callback(interaction(45))
        channel.run.assert_not_awaited()
        ctx = interaction()
        await buttons[1].callback(ctx)
        assert channel.run.await_args.args[1] == "recent"
        assert ctx.followup.send.await_args.kwargs["ephemeral"]
        ranking = dict(type="ranking", region="jp", leaders=[dict(name="P", rank=1, rating=15000)], nearby=[])
        await send_cards(send, channel, dict(language="zh", messages=[ranking]), "12")
        assert "view" not in send.await_args.kwargs
        description = send.await_args.kwargs["embed"].description
        assert "15000" in description and "▶" not in description and "· · ·" not in description
        ranking["nearby"] = [dict(name="Me", rank=44, rating=15000, is_user=True)]
        await send_cards(send, channel, dict(language="zh", messages=[ranking]), "12")
        lines = send.await_args.kwargs["embed"].description.splitlines()
        assert lines[0] == description and lines[1].startswith("· · ·")
        assert lines[2] == "▶ `44`  **Me**  **15000**"
        ranking.update(leaders=ranking["nearby"], nearby=[])
        await send_cards(send, channel, dict(language="zh", messages=[ranking]), "12")
        assert send.await_args.kwargs["embed"].description == lines[2]

    asyncio.run(scenario())


def test_discord_ocr_waits_for_own_photo_and_replies_privately():
    async def scenario():
        client = Gateway()
        client._connection.user = NS(id=99)
        client.channel = NS(run=AsyncMock(return_value=("ok", None)), post=AsyncMock(), http=NS(close=AsyncMock()))
        try:
            ctx = interaction()
            ctx.channel.send = AsyncMock()
            await client.routes.get_command("ocr").callback(ctx)
            image = NS(content_type="image/png", size=5, read=AsyncMock(return_value=b"photo"))
            async def photo(uid, mid):
                author = NS(id=uid, bot=False, display_name="sender", display_avatar="")
                await client.on_message(NS(content="<@99>", webhook_id=None, author=author,
                    guild=ctx.guild, channel=ctx.channel, id=mid, attachments=[image], stickers=[]))

            await photo(13, 52)
            assert client.channel.run.await_count == 1
            await photo(12, 53)
            assert client.channel.run.await_args.args[1:] == ("ocr", b"photo")
            assert client.channel.run.await_args.args[0]["message_id"] == "53"
            assert ctx.followup.send.await_count == 2
            assert all(call.kwargs["ephemeral"] for call in ctx.followup.send.await_args_list)
            await photo(12, 54)
            assert client.channel.run.await_count == 2
            ctx.channel.send.assert_not_awaited()
        finally:
            await client.close()

    asyncio.run(scenario())


def test_service_embed():
    from gateways.discord_client.interactions import send_cards

    stats = dict(uptime_str="0d 2h 0m", image_queue_size=0, web_queue_size=0,
                 tasks_today=14, song_count=1800, region="jp", dxdata_date="2026-12-25")
    send = AsyncMock()
    data = dict(language="zh", messages=[dict(type="service", stats=stats)])
    asyncio.run(send_cards(send, None, data, "12"))
    card = send.await_args.kwargs["embed"]
    assert card.description == "当前无需排队"
    assert [field.value for field in card.fields] == ["2小时", "14", "1,800 首 (JP)"]
    assert card.footer.text.endswith(stats["dxdata_date"])


def test_discord_score_targets_are_private_and_survive_confirmation():
    async def scenario():
        client = Gateway()
        client._connection.user = NS(id=99)
        client.channel = NS(run=AsyncMock(return_value=("ok", None)), http=NS(close=AsyncMock()))
        try:
            target = NS(id=34, bot=False)
            for name, query in [("b50", ""), ("rank", "jp"), ("rcd", "L9"), ("prog", "14 sss")]:
                ctx = interaction()
                cmd = client.routes.get_command(name)
                assert not cmd.get_parameter("player").required
                await cmd.callback(ctx, query, target)
                ctx.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
                event = client.channel.run.await_args.args[0]
                assert event["target"] == "34" and event["ephemeral"] and not event.get("public_only")
            ctx.channel.send = AsyncMock()
            msg = NS(content="<@99> b50 <@!34>", mentions=[target], webhook_id=None,
                     author=NS(id=12, bot=False, display_name="user", display_avatar=""),
                     guild=ctx.guild, channel=ctx.channel, id=1, attachments=[], stickers=[])
            await client.on_message(msg)
            await ctx.channel.send.await_args.kwargs["view"].children[0].callback(ctx)
            event, text, _ = client.channel.run.await_args.args
            assert event["target"] == "34" and event["ephemeral"] and text == "b50"
        finally:
            await client.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("error,reason", [
    (discord.NotFound(NS(status=404, reason="Missing"), "missing"), "unavailable"),
    (discord.Forbidden(NS(status=403, reason="Forbidden"), "blocked"), "unavailable"),
    (asyncio.TimeoutError(), "download"), (OSError(), "download"),
    (None, "too_large"),
])
def test_discord_ocr_recovery_preserves_private_response(error, reason):
    async def scenario():
        channel = NS(run=AsyncMock(return_value=("再送", None)))
        send = AsyncMock()
        image = NS(content_type="image/png", size=5 if error else 9000000, read=AsyncMock(side_effect=error))
        event = dict(subject="42", scope="group", ephemeral=True)
        await deliver(channel, event, "ocr -flex", image, send, ephemeral=True)
        channel.run.assert_awaited_once_with(dict(event, image_error=reason), "ocr -details", None)
        assert "再送" in str(send.await_args)
        if not error:
            image.read.assert_not_awaited()

    asyncio.run(scenario())


def test_discord_discards_old_messages_before_dispatch():
    from datetime import datetime, timedelta, timezone

    async def scenario():
        client = NS(user=object(), handle_message=AsyncMock())
        now = datetime.now(timezone.utc)
        message = NS(webhook_id=None, author=NS(bot=False), created_at=now - timedelta(minutes=2))
        await Gateway.on_message(client, message)
        client.handle_message.assert_not_awaited()
        message.created_at = now
        await Gateway.on_message(client, message)
        client.handle_message.assert_awaited_once_with(message)

    asyncio.run(scenario())
