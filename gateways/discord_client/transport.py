"""Asynchronous loopback transport for Core channel events."""

import asyncio
import json
import re

import aiohttp

from gateways.commands import event_headers, parse_action
from gateways.plain import HELP, view
from shared.channel_protocol import ACCOUNT_ALIASES
from shared.chat_guide import command_link, label


class Channel:
    def __init__(self, origin, key):
        if not re.fullmatch(r"http://(?:127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}", origin) or len(key) < 32:
            raise ValueError("Expected loopback CORE_URL and a dedicated CHANNEL_KEY")
        self.url = origin + "/internal/v3/channels/discord"
        self.http = aiohttp.ClientSession(
            headers={"Authorization": f"Bearer {key}"}, timeout=aiohttp.ClientTimeout(total=120, connect=4)
        )

    async def post(self, path, payload, image=None):
        options = {"json": payload}
        if image:
            form = aiohttp.FormData()
            form.add_field("request", json.dumps(payload))
            form.add_field("image", image, filename="score", content_type="application/octet-stream")
            options = {"data": form}
        async with self.http.post(self.url + path, **options, headers=event_headers(), allow_redirects=False) as response:
            if response.status == 204:
                return {}
            if image and response.status in (413, 415):
                result = await response.json()
                if result.get("messages"):
                    return result
            if response.status not in (200, 202):
                raise RuntimeError(f"Channel HTTP {response.status}")
            return await response.json()

    async def run(self, event, text, image=None):
        query = text.strip().removeprefix("/").strip()
        query = ACCOUNT_ALIASES.get(query.lower(), query)
        head = query.partition(" ")[0].lower()
        if head == "nearby":
            return HELP, None
        if not image and not query.lower().endswith("-help") and (
            head
            in {
                "settings",
                "bind",
                "song",
                "recent",
            }
            or query.lower() == "help"
        ):
            result = await self.post("", dict(event, text=query, private=event["scope"] == "user"))
            if result.get("suppressed"):
                return "", None
            if result.get("discord_bind") or (result.get("prompt") and result.get("url")):
                return result, None
            if result.get("url"):
                if result.get("command") in ("bind", "settings"):
                    return dict(result, prompt=label(result["command"] + "_hint", result["language"])), None
                return result["note"], result["url"]
            if result.get("songs"):
                return dict(language=result["language"], messages=[dict(type="search", items=result["songs"])]), None
            if result.get("records"):
                return dict(language=result["language"], messages=[dict(
                    type="recent", items=result["records"], page=result["offset"] // 5 + 1,
                    pages=(result["total"] + 4) // 5,
                )]), None
            if result.get("command") == "help":
                return command_link(result["language"])
            return result.get("text", ""), None

        operation = parse_action(query) if not image else None
        request = dict(event, text=query)
        if operation:
            request = dict(event, operation="action", action=operation)
        elif query.lower() == "sync":
            request.update(text="update", trigger=query)
        result = await self.post("/commands", request, image)
        while result.get("job"):
            await asyncio.sleep(0.1)
            result = await self.post("/result", dict(subject=event["subject"], job=result["job"]))
        if result.get("suppressed") or not result.get("messages"):
            return "", None
        if result.get("player", {}).get("discord_bind"):
            return result["player"], None
        if any(m.get("prompt") == "bind" for m in result["messages"]):
            action = await self.post("", dict(event, text="bind", private=event["scope"] == "user"))
            if action.get("url") or action.get("discord_bind"):
                return dict(action, prompt=view(result)["text"]), None
        if any(m["type"] in ("notice", "friends", "search", "songs", "image", "sync", "ranking", "export")
               or m.get("topic") == "help_index"
               for m in result["messages"]):
            return dict(result, query=query), None
        return view(result)["text"], None
