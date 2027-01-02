"""Run with python -m gateways.discord_client."""

import logging
import os
import re
import time

import discord
from discord import app_commands

from shared.channel_protocol import COMMAND_START_WINDOW, RANK_COMMANDS, chat_command, discord_public

from ..commands import event_context
from ..recent_images import RecentImages, is_ocr
from .interactions import SCORE_QUERIES, Translator, deliver, envelope, install, private_prompt, sent_time
from .transport import Channel

log = logging.getLogger("jietng.gateway")


class Gateway(discord.Client):
    def __init__(self):
        intents = discord.Intents.none()
        intents.guilds = intents.guild_messages = intents.dm_messages = True
        super().__init__(intents=intents, allowed_mentions=discord.AllowedMentions.none(), max_messages=None)
        self.screenshots = RecentImages()
        self.routes = app_commands.CommandTree(self)
        install(self.routes, self)
        self.channel = None

    async def setup_hook(self):
        self.channel = Channel(os.environ["CORE_URL"], os.environ["CHANNEL_KEY"])
        await self.routes.set_translator(Translator())
        target = os.getenv("JIETNG_DISCORD_GUILD_ID")
        guild = discord.Object(id=int(target)) if target else None
        if guild:
            self.routes.copy_global_to(guild=guild)
        registered = await self.routes.sync(guild=guild)
        log.info("Registered %d Discord commands", len(registered))

    async def close(self):
        if self.channel:
            await self.channel.http.close()
        await super().close()

    async def on_ready(self):
        log.info("Discord gateway ready (gateways.discord_client)")

        await self.sync_guilds(self.guilds)

    async def on_guild_update(self, before, after):
        if before.name != after.name or before.icon != after.icon:
            await self.sync_guilds([after])

    async def sync_guilds(self, guilds):
        # Metadata only. No history requests, member enumeration or channel joins.
        for guild in guilds:
            if guild.unavailable:
                continue
            rooms = [*guild.text_channels, *guild.threads]
            try:
                for start in range(0, len(rooms), 100):
                    await self.channel.post("/rooms", {
                        "rooms": [
                            dict(channel=str(c.id), title=f"{guild.name[:46]} · #{c.name[:30]}",
                                 picture=str(guild.icon or ""))
                            for c in rooms[start:start + 100]
                        ]
                    })
            except Exception as exc:
                log.warning("Room metadata unavailable (%s)", type(exc).__name__)

    async def on_message(self, message):
        if not self.user or message.webhook_id or message.author.bot:
            return
        now = time.time()
        stamp = min(now, sent_time(message) or now)
        if now - stamp >= COMMAND_START_WINDOW:
            return
        with event_context(stamp):
            await self.handle_message(message)

    async def handle_message(self, message):
        text, count = re.subn(rf"<@!?{self.user.id}>", "", message.content)
        if message.guild and not count:
            return
        event = envelope(message.author, message.channel, message.id, bool(count), message.guild)
        command = text.strip()
        if message.guild and "<@" in command:
            # Only accept a single actual user mention resolved by Discord.
            targets = {str(user.id) for user in message.mentions if not user.bot}
            if len(targets) != 1:
                return
            target = targets.pop()
            command, count = re.subn(rf"<@!?{target}>", "", command)
            command = command.strip()
            head = chat_command(command).lower().lstrip("/").partition(" ")[0]
            if (not count or "<@" in command or
                    (head not in SCORE_QUERIES | {"rank", "ranking"}
                     and not any(head in aliases for aliases in RANK_COMMANDS))):
                return
            event["target"] = target
        attachment = next(iter(message.attachments), None)
        if attachment and attachment.content_type in {"image/jpeg", "image/png", "image/webp"}:
            pending = self.screenshots.remember(
                message.channel.id, message.author.id, message.id, attachment,
                sent_at=sent_time(message), match=not command,
            )
            if pending:
                command, follow_up = pending
                if follow_up:
                    return await follow_up(event, attachment)
        if not command and (message.attachments or message.stickers):
            kind = "sticker" if message.stickers else "file"
            image = None
            if attachment:
                mime = attachment.content_type or ""
                if mime.startswith(("audio/", "video/")):
                    kind = mime.split("/")[0]
                elif mime in {"image/jpeg", "image/png", "image/webp", "image/gif"}:
                    kind = "image"
                    if 0 < attachment.size <= 8388608:
                        try:
                            image = await attachment.read()
                        except discord.HTTPException:
                            pass
            await self.channel.post("/event", dict(event, text=f"[{kind}]"), image)
            return
        if not attachment and is_ocr(command):
            if message.reference:
                source = message.reference.resolved
                if (isinstance(source, discord.Message) and source.author.id == message.author.id
                        and source.channel.id == message.channel.id):
                    attachment = next(iter(source.attachments), None)
                if not attachment:
                    event["image_error"] = "unavailable"
            else:
                attachment = self.screenshots.latest(message.channel.id, message.author.id, sent_at=sent_time(message))
        if is_ocr(command):
            if attachment or event.get("image_error"):
                self.screenshots.cancel(message.channel.id, message.author.id)
            elif event["scope"] == "user":
                self.screenshots.wait_for_image(
                    message.channel.id, message.author.id, message.id, (command, None), sent_at=sent_time(message)
                )
        if event["scope"] != "user":
            if event.get("target") or attachment or not discord_public(command or "help"):
                locale = getattr(message.guild, "preferred_locale", None)
                await message.channel.send(view=private_prompt(
                    self.channel, event, command, attachment, locale, screenshots=self.screenshots
                ))
                return
            event["public_only"] = True
        async with message.channel.typing():
            await deliver(
                self.channel,
                event,
                command or "help",
                attachment,
                message.channel.send,
            )

    async def on_raw_message_delete(self, event):
        self.screenshots.forget(event.channel_id, event.message_id)
        if self.user:
            await self.channel.post(
                "/event",
                dict(
                    subject=str(self.user.id),
                    conversation=str(event.channel_id),
                    scope="group" if event.guild_id else "user",
                    unsend=str(event.message_id),
                ),
            )

    async def on_error(self, event_method, *args, **kwargs):
        log.warning("Discord event failed (%s)", event_method)


def main():
    logging.basicConfig(level=logging.INFO)
    Gateway().run(os.environ["DISCORD_BOT_TOKEN"], log_handler=None)


if __name__ == "__main__":
    main()
