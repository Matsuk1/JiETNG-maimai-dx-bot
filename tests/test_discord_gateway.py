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
        from shared.channel_protocol import CHAT_COMMANDS
        assert names == {name for name, *_ in CHAT_COMMANDS} | {"jietng"}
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
            assert await channel.run(dm, "rec", b"image") == ("ok", None)
            assert channel.post.await_args_list[-2].args == ("/commands", dict(dm, text="rec"), b"image")
            channel.post.assert_awaited_with("/result", dict(subject="12", job="id"))
        finally:
            await channel.http.close()
            await client.close()

    asyncio.run(scenario())
