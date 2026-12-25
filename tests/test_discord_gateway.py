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
            assert button.url == "https://jietng.org/en/guide/commands"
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
