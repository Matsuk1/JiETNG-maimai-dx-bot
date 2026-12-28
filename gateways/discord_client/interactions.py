"""Native slash commands and user-visible replies."""

import asyncio
import logging
import re

import aiohttp
import discord
from discord import app_commands

from gateways import plain
from gateways.recent_images import OCR_WINDOW, is_ocr
from gateways.service_status import snapshot
from shared.catalog import select_text
from shared.channel_protocol import CHAT_COMMANDS, CHAT_RANKS, SCREENSHOT_LIMIT, discord_public, short_name
from shared.chat_guide import command_link, label

log = logging.getLogger("jietng.gateway")
LABELS = {
    "player": ("Player who shares their scores", "已允许访问成绩的玩家", "已允許存取成績的玩家", "スコアを公開しているプレイヤー", "기록을 공개한 플레이어"),
    "only": ("Only the requester can do this.", "仅发起人可操作。", "僅發起人可操作。", "リクエストした本人のみ操作できます。", "요청자만 사용할 수 있습니다."),
    "private": ("View privately", "仅自己查看", "僅自己檢視", "自分だけに表示", "나만 보기"),
    "edit": ("Edit command", "编辑命令", "編輯指令", "コマンドを編集", "명령어 편집"),
    "again": ("Draw again", "再抽一首", "再抽一首", "もう一曲", "다시 뽑기"),
    "chart": ("Choose a score image", "选择成绩图", "選擇成績圖", "スコア画像を選択", "기록 이미지 선택"),
    "settings": ("Account settings", "账号设置", "帳號設定", "アカウント設定", "계정 설정"),
    "bind": ("Link account", "绑定账号", "綁定帳號", "アカウント連携", "계정 연동"),
    "filters": ("Filter reference", "筛选参数", "篩選參數", "絞り込み", "필터 옵션"),
    "options": ("Example: -lv 13+ -diff mas. See /filters", "示例 -lv 13+ -diff mas，详见 /filters", "範例 -lv 13+ -diff mas，詳見 /filters", "例 -lv 13+ -diff mas。詳細は /filters", "예시 -lv 13+ -diff mas. 자세한 내용은 /filters"),
    "mode": ("End with -uc, -up or -c. See /filters", "末尾可选 -uc、-up 或 -c，详见 /filters", "末尾可選 -uc、-up 或 -c，詳見 /filters", "末尾に -uc、-up、-c のいずれか。詳細は /filters", "끝에 -uc, -up 또는 -c. 자세한 내용은 /filters"),
    "rank": ("Leaderboard", "排名", "排名", "ランキング", "순위"),
    "update": ("Sync scores", "同步成绩", "同步成績", "スコア同期", "기록 동기화"),
    "fr": ("Friend scores", "好友成绩", "好友成績", "フレンドのスコア", "친구 기록"),
    "friends": ("Friends", "好友", "好友", "フレンド", "친구"),
    "recent": ("Recent plays", "最近游玩", "最近遊玩", "プレイ履歴", "최근 플레이"),
    "help": ("Help", "帮助", "幫助", "ヘルプ", "도움말"),
    "random": ("Random song", "随机选曲", "隨機選曲", "ランダム選曲", "랜덤 선곡"),
    "song": ("Find songs", "查歌", "查歌", "楽曲検索", "곡 검색"),
    "notice": ("Latest notice", "最新公告", "最新公告", "最新のお知らせ", "최신 공지"),
    "info": ("Chart details", "谱面详情", "譜面詳情", "譜面詳細", "채보 정보"),
    "records": ("Scores by level", "等级成绩", "等級成績", "レベル別スコア", "레벨별 기록"),
    "ver": ("Songs by release", "版本曲目", "版本曲目", "バージョン別楽曲", "버전별 곡"),
    "lv": ("Charts by level", "等级列表", "等級列表", "レベル別譜面", "레벨별 채보"),
    "record": ("Song scores", "单曲成绩", "單曲成績", "楽曲スコア", "곡 기록"),
    "prog": ("Progress", "达成进度", "達成進度", "達成状況", "달성 현황"),
    "plate": ("Plate progress", "姓名框进度", "姓名框進度", "プレート進捗", "플레이트 진행도"),
    "ocr": (
        "Attach a screenshot or send one within 30 seconds before or after /ocr. Mention the bot in channels.",
        "附上成绩截图，或在命令前后 30 秒内发图。频道内发图请 @机器人。",
        "附上成績截圖，或在指令前後 30 秒內傳圖。頻道內傳圖請 @機器人。",
        "画像を添付するか、コマンドの前後 30 秒以内に送信してください。チャンネルではボットをメンションしてください。",
        "이미지를 첨부하거나 명령 전후 30초 안에 보내세요. 채널에서는 봇을 멘션하세요.",
    ),
    "jietng": ("Run a command", "执行命令", "執行指令", "コマンド実行", "명령 실행"),
}
SCORE_QUERIES = {"record", "records", "prog", "plate"}
QUERIES = {name for name, _, arg, _ in CHAT_COMMANDS if arg and name != "random"}


class Translator(app_commands.Translator):
    async def translate(self, string, locale, context):
        descriptions = LABELS.get(string.extras.get("command"))
        if descriptions:
            return descriptions[{"zh-CN": 1, "zh-TW": 2, "ja": 3, "ko": 4}.get(locale.value, 0)]


def envelope(author, channel, message_id, mentioned, guild=None):
    guild = guild or getattr(channel, "guild", None)
    if guild and not getattr(channel, "name", None):
        channel = guild.get_channel_or_thread(channel.id) or channel
    dm = channel.type == discord.ChannelType.private
    title = author.display_name if dm else getattr(channel, "name", None) or str(channel.id)
    if guild:
        title = f"{guild.name[:46]} · #{title[:30]}"
    avatar = str(author.display_avatar)
    return dict(
        subject=str(author.id),
        message_id=str(message_id),
        mentioned=mentioned,
        scope="user" if dm else "group" if guild else "room",
        conversation=None if dm else str(channel.id),
        display=dict(
            title=title,
            sender=author.display_name,
            avatar=avatar,
            picture=avatar if dm else str(getattr(guild or channel, "icon", None) or ""),
        ),
    )


async def send_text(send, body):
    for start in range(0, len(body), 1900):
        await send(body[start:start+1900])


def caption(key, lang):
    return LABELS[key][{"zh": 1, "zh-tw": 2, "ja": 3, "ko": 4}.get(lang, 0)]


def interaction_event(ctx):
    return envelope(ctx.user, ctx.channel, ctx.id, True, ctx.guild)


async def authorized(ctx, owner, lang):
    if owner is None or str(ctx.user.id) == owner:
        return True
    await ctx.response.send_message(caption("only", lang), ephemeral=True)
    return False


class CommandDraft(discord.ui.Modal):
    def __init__(self, channel, subject, lang, draft, title):
        super().__init__(title=title[:45], timeout=300)
        self.channel, self.subject, self.lang = channel, subject, lang
        self.command = discord.ui.TextInput(label=caption("edit", lang), default=draft[:512], max_length=512)
        self.add_item(self.command)

    async def on_submit(self, ctx):
        if await authorized(ctx, self.subject, self.lang):
            await ctx.response.defer(ephemeral=True, thinking=True)
            await private_reply(ctx, self.channel, interaction_event(ctx), self.command.value.strip())


def add_command(view, channel, lang, title, command, *, owner=None, draft=False, style=discord.ButtonStyle.secondary):
    button = discord.ui.Button(label=title[:80], style=style)

    async def click(ctx):
        if not await authorized(ctx, owner, lang):
            return
        if draft:
            return await ctx.response.send_modal(CommandDraft(channel, str(ctx.user.id), lang, command, title))
        await ctx.response.defer(ephemeral=True, thinking=True)
        await private_reply(ctx, channel, interaction_event(ctx), command)

    button.callback = click
    view.add_item(button)


def notice_view(channel, notice, lang):
    actions = discord.ui.View(timeout=900)
    if action := plain.notice_action(notice, lang):
        if notice["button"]["type"] == "uri":
            actions.add_item(discord.ui.Button(label=action[0][:80], url=action[1]))
        else:
            add_command(actions, channel, lang, *action, draft=True, style=discord.ButtonStyle.primary)
    if notice.get("voting_enabled"):
        for choice in ("support", "oppose"):
            add_command(actions, channel, lang, label(choice, lang), f"vote {notice['id']} {choice}")
    return actions


def page_controls(view, channel, subject, item, lang):
    page, pages = item.get("page", 1), item.get("pages", 1)
    if pages <= 1:
        return
    prefix = item["type"]
    if prefix == "songs":
        prefix = f"{item['command']} {item['query']}"

    for target, button_text in ((page - 1, "‹"), (page, f"{page} / {pages}"), (page + 1, "›")):
        button = discord.ui.Button(label=button_text, disabled=target == page or not 1 <= target <= pages, row=1)

        async def navigate(ctx, target=target):
            if not await authorized(ctx, subject, lang):
                return
            await ctx.response.defer()
            event = interaction_event(ctx)
            event["ephemeral"] = True
            try:
                body, url = await asyncio.wait_for(channel.run(event, f"{prefix} {target}"), timeout=155)
            except Exception as exc:
                log.warning("Discord page request failed (%s)", type(exc).__name__)
                return await ctx.followup.send("JiETNG · ⚠️ /help", ephemeral=True)
            # Replace only the requested list. Errors, sign-in and notices go privately.
            async def send(text, **kwargs):
                await ctx.followup.send(text, ephemeral=True, allowed_mentions=discord.AllowedMentions.none(), **kwargs)

            if isinstance(body, dict) and body.get("messages"):
                first, *rest = body["messages"]
                if first["type"] == item["type"] and first.get("items"):
                    await ctx.edit_original_response(**result_card(channel, subject, first, body["language"]))
                    if not rest:
                        return
                    body = dict(body, messages=rest)
            await render(channel, event, body, url, send, ephemeral=True)

        button.callback = navigate
        view.add_item(button)


def result_card(channel, subject, item, lang):
    """Use opaque option indexes. Public song menus always query the clicking member."""
    kind = item["type"]
    friends, recent = kind == "friends", kind == "recent"
    personal = friends or recent or kind == "songs" or item.get("mode") == "record" or item.get("target_profile")
    title = item.get("title") or (caption(kind, lang) if friends or recent else label("songs", lang))
    if kind == "songs":
        item = dict(item, pages=(item["total"] + 14) // 15)
    view = discord.ui.View(timeout=900)
    options, commands = [], []
    embed = None
    if recent:
        embed = discord.Embed(title=title, colour=ACCENT)
    for row in item["items"]:
        if friends:
            name, detail = row["name"], f'Rating {row["rating"]}'
            command = f'fr {row["friend_id"]}'
        elif recent:
            name = row["name"]
            detail = f'{row["type"].upper()} · {row["difficulty"].upper()}'
            embed.add_field(name=discord.utils.escape_markdown(name[:90]),
                            value=f'{detail} · **{row["score"]}** · Rating {row["ra"]}', inline=False)
            if not row.get("song_id"):
                continue
            command = "search-record " + row["song_id"]
        else:
            name = row["title"]
            detail = f'{row["type"].upper()} · #{row["id"]}'
            if row.get("artist"):
                detail += " · " + row["artist"]
            command = "search-" + ("record" if item.get("mode") == "record" else "song") + " " + row["id"]
            if item.get("target_profile"):
                command += "&id_use=" + item["target_profile"]
        options.append(discord.SelectOption(label=name[:100] or "—", description=detail[:100], value=str(len(commands))))
        commands.append(command)

    if options:
        select = discord.ui.Select(placeholder=(caption("record", lang) if recent else title)[:150], options=options)

        async def select_result(ctx):
            if personal and not await authorized(ctx, subject, lang):
                return
            command = commands[int(select.values[0])]
            if friends:
                return await ctx.response.send_modal(CommandDraft(channel, subject, lang, command, caption("fr", lang)))
            await ctx.response.defer(ephemeral=True, thinking=True)
            await private_reply(ctx, channel, interaction_event(ctx), command)

        select.callback = select_result
        view.add_item(select)
    page_controls(view, channel, subject, item, lang)
    return dict(embed=embed, view=view)


ACCENT = 0xA65335


def image_view(channel, subject, item, lang, query):
    view = discord.ui.View(timeout=900)
    head = query.split(maxsplit=1)[0].lower() if query else ""
    if item.get("song_id"):
        action = item["action"]["name"]
        title = caption("record" if action == "record" else "info", lang)
        add_command(view, channel, lang, title, f"search-{action} {item['song_id']}")
    if head in ("rand", "random"):
        add_command(view, channel, lang, caption("again", lang), "rand" + query[len(head):], draft=True)
    if head in CHAT_RANKS:
        select = discord.ui.Select(placeholder=caption("chart", lang), options=[
            discord.SelectOption(label=name.upper(), value=name, default=name == head) for name in CHAT_RANKS
        ])

        async def change(ctx):
            if await authorized(ctx, subject, lang):
                draft = select.values[0] + query[len(head):]
                await ctx.response.send_modal(CommandDraft(channel, subject, lang, draft, caption("chart", lang)))

        select.callback = change
        view.add_item(select)
        add_command(view, channel, lang, caption("filters", lang), "help filters", owner=subject)
    return view


async def send_cards(send, channel, data, subject):
    lang = data["language"]
    for item in data["messages"]:
        if item.get("topic") == "help_index":
            await send(None, view=link_view(*command_link(lang)))
            continue
        kind = item["type"]
        if kind in ("friends", "search", "songs", "recent") and 0 < len(item["items"]) <= 25:
            card = result_card(channel, subject, item, lang)
            try:
                await send(None, **card)
            except discord.Forbidden:
                if kind != "recent":
                    raise
                await send("\n".join(f"{field.name} · {field.value}" for field in card["embed"].fields),
                           view=card["view"])
            continue
        if kind == "export":
            await send(None, view=link_view(item["file"]["fmt"].upper(), item["file"]["url"]))
            continue
        embed = view = None
        if kind == "notice":
            notice = item["notice"]
            content = select_text(notice["content"], language=lang)
            view = notice_view(channel, notice, lang)
            if not 0 < len(content) <= 4096:
                await send_text(send, content)
                await send(plain.notice_title(notice, lang), view=view)
                continue
            embed = discord.Embed(title=plain.notice_title(notice, lang), description=content, colour=ACCENT)
        elif kind == "image" and item.get("url"):
            embed = discord.Embed(colour=ACCENT).set_image(url=item["url"])
            view = image_view(channel, subject, item, lang, data.get("query", ""))
        elif kind == "sync":
            title, _, details = plain.describe(item, lang).partition(" · ")
            embed = discord.Embed(title=title, description=details, colour=ACCENT if item["success"] else 0xAF4037)
            view = discord.ui.View(timeout=900)
            if item["success"]:
                add_command(view, channel, lang, "B50", "b50", owner=subject)
                add_command(view, channel, lang, caption("recent", lang), "recent", owner=subject)
            else:
                add_command(view, channel, lang, caption("settings", lang), "settings", owner=subject)
        elif kind == "service":
            status = snapshot(item["stats"], lang)
            embed = discord.Embed(title=status.title, description=status.queue,
                                  colour=0xBA7932 if status.waiting else 0x388268)
            for name, value in status.rows[:3]:
                embed.add_field(name=name, value=value)
            embed.set_footer(text=" · ".join(status.rows[3]))
        elif kind == "ranking":
            title = caption("rank", lang) + " · " + item["region"].upper()
            embed = discord.Embed(title=title, colour=ACCENT)

            def format_rank(row):
                name = discord.utils.escape_markdown(row["name"][:80])
                if row.get("is_user"):
                    name = f"**{name}**"
                return f'`{row["rank"]:>2}`  {name}  **{row["rating"]}**'

            embed.description = "\n".join(plain.ranking_lines(item, format_rank))
        if embed:
            try:
                if view and view.children:
                    await send(None, embed=embed, view=view)
                else:
                    await send(None, embed=embed)
            except discord.Forbidden:
                if kind == "image":
                    text = item["url"]
                elif kind == "notice":
                    text = embed.title + "\n" + embed.description
                else:
                    text = plain.describe(item, lang)
                if view and view.children and len(text) <= 1900:
                    await send(text, view=view)
                else:
                    await send_text(send, text)
            continue
        await send_text(send, plain.describe(item, lang))


def link_view(label, url):
    actions = discord.ui.View(timeout=None)
    actions.add_item(discord.ui.Button(label=label[:80] or "JiETNG", url=url))
    return actions


def binding_prompt(subject, binding, lang):
    """A normal channel message cannot be ephemeral. Only post an interaction button."""
    actions = discord.ui.View(timeout=300)
    button = discord.ui.Button(label=binding["label"], style=discord.ButtonStyle.primary)

    async def show_link(ctx):
        if str(ctx.user.id) != subject:
            await ctx.response.send_message(label("owner_hint", lang), ephemeral=True)
            return
        await ctx.response.send_message(
            label("bind_hint", lang), view=link_view(binding["note"], binding["url"]), ephemeral=True
        )

    button.callback = show_link
    actions.add_item(button)
    return actions


async def read_attachment(attachment):
    if attachment.size > SCREENSHOT_LIMIT:
        return None, "too_large"
    if attachment.size <= 0 or attachment.content_type not in {"image/png", "image/jpeg", "image/webp"}:
        return None, "invalid"
    try:
        data = await attachment.read()
    except (discord.NotFound, discord.Forbidden):
        return None, "unavailable"
    except (discord.HTTPException, aiohttp.ClientError, OSError, asyncio.TimeoutError):
        return None, "download"
    if not data:
        return None, "download"
    if len(data) > SCREENSHOT_LIMIT:
        return None, "too_large"
    return data, None


async def deliver(channel, event, command, attachment, send, *, ephemeral=False):
    try:
        content = None
        command = re.sub(r"^/?ocr\s+-flex$", "ocr -details", command, flags=re.I)
        if attachment:
            content, reason = await read_attachment(attachment)
            if reason:
                event = dict(event, image_error=reason)
        body, url = await asyncio.wait_for(channel.run(event, command, content), timeout=155)
    except Exception as exc:
        log.warning("Core request failed (%s)", type(exc).__name__)
        body, url = "JiETNG · ⚠️ /help", None
    return await render(channel, event, body, url, send, ephemeral=ephemeral)


async def render(channel, event, body, url, send, *, ephemeral):
    if isinstance(body, dict) and body.get("discord_bind"):
        binding = body["discord_bind"]
        lang = body.get("language", "en")
        view = (link_view(binding["note"], binding["url"]) if ephemeral
                else binding_prompt(event["subject"], binding, lang))
        await send(body.get("prompt") or label("bind_hint", lang), view=view)
    elif isinstance(body, dict) and body.get("prompt") and body.get("url"):
        await send(body["prompt"], view=link_view(body["note"], body["url"]))
    elif isinstance(body, dict):
        await send_cards(send, channel, body, event["subject"])
    elif url:
        await send(None, view=link_view(body, url))
    else:
        await send_text(send, body)
    return bool(url or body)


async def private_reply(ctx, channel, event, command, attachment=None):
    await interaction_reply(ctx, channel, dict(event, ephemeral=True), command, attachment, ephemeral=True)


async def interaction_reply(ctx, channel, event, command, attachment, *, ephemeral):
    async def send(text, **kwargs):
        await ctx.followup.send(
            text, ephemeral=ephemeral, allowed_mentions=discord.AllowedMentions.none(), **kwargs
        )

    if not await deliver(channel, event, command, attachment, send, ephemeral=ephemeral):
        await ctx.delete_original_response()


def sent_time(message):
    created = getattr(message, "created_at", None)
    return created.timestamp() if created else None


async def private_command(ctx, channel, event, command, attachment, screenshots):
    if screenshots is None or not is_ocr(command) or event.get("image_error"):
        return await private_reply(ctx, channel, event, command, attachment)
    room, sender = ctx.channel.id, ctx.user.id
    when = sent_time(ctx)
    if attachment is None:
        attachment = screenshots.latest(room, sender, sent_at=when)
    if attachment is not None:
        screenshots.cancel(room, sender)
        return await private_reply(ctx, channel, event, command, attachment)

    # Follow up on the original private interaction, never in the public channel.
    ready = asyncio.Event()

    async def follow_up(image_event, image):
        await ready.wait()
        await private_reply(ctx, channel, image_event, command, image)

    screenshots.wait_for_image(room, sender, ctx.id, (command, follow_up), sent_at=when)
    asyncio.get_running_loop().call_later(OCR_WINDOW + 1, screenshots.forget, room, ctx.id)
    try:
        await private_reply(ctx, channel, event, command, None)
    finally:
        ready.set()


def private_prompt(channel, event, command, attachment, locale=None, *, screenshots=None):
    """Regular mentions have no interaction token. Reveal no query or result until the owner clicks."""
    lang = {"zh-CN": "zh", "zh-TW": "zh-tw", "ja": "ja", "ko": "ko"}.get(str(locale), "en")
    view = discord.ui.View(timeout=900)
    button = discord.ui.Button(label=caption("private", lang), emoji="🔒", style=discord.ButtonStyle.primary)

    async def reveal(ctx):
        if await authorized(ctx, event["subject"], lang):
            await ctx.response.defer(ephemeral=True, thinking=True)
            request = interaction_event(ctx)
            if event.get("target"):
                request["target"] = event["target"]
            if event.get("image_error"):
                request["image_error"] = event["image_error"]
            await private_command(ctx, channel, request, command, attachment, screenshots)

    button.callback = reveal
    view.add_item(button)
    return view


def install(tree, gateway):
    async def respond(ctx, command, attachment=None, *, player=None):
        public = player is None and ctx.channel.type != discord.ChannelType.private and attachment is None and discord_public(command)
        await ctx.response.defer(ephemeral=not public, thinking=True)
        guild = ctx.guild or (gateway.get_guild(ctx.guild_id) if ctx.guild_id else None)
        event = envelope(ctx.user, ctx.channel, ctx.id, True, guild)

        if player is not None:
            event["target"] = str(player.id)
        if public:
            return await interaction_reply(ctx, gateway.channel, dict(event, public_only=True),
                                           command, None, ephemeral=False)
        await private_command(ctx, gateway.channel, event, command, attachment, gateway.screenshots)

    def description(name):
        return app_commands.locale_str(LABELS[name][0], command=name)

    def add(name, spelling):
        if name == "rank":
            @app_commands.choices(region=[app_commands.Choice(name=v.upper(), value=v) for v in ("jp", "intl")])
            async def invoke(ctx: discord.Interaction, region: str = "", player: discord.Member = None):
                await respond(ctx, f"rank {region}".strip(), player=player)
        elif name in SCORE_QUERIES:

            async def invoke(ctx: discord.Interaction, query: str, player: discord.Member = None):
                await respond(ctx, f"{name} {query.strip()}", player=player)
        elif name in QUERIES:

            async def invoke(ctx: discord.Interaction, query: str):
                await respond(ctx, f"{name} {query.strip()}")
        elif name in CHAT_RANKS:

            async def invoke(ctx: discord.Interaction, options: str = "", player: discord.Member = None):
                await respond(ctx, f"{name} {options}".strip(), player=player)
        elif name == "random":

            async def invoke(ctx: discord.Interaction, options: str = ""):
                await respond(ctx, f"{name} {options}".strip())
        else:

            async def invoke(ctx: discord.Interaction):
                await respond(ctx, name)

        if name in CHAT_RANKS or name in SCORE_QUERIES or name == "rank":
            app_commands.describe(player=description("player"))(invoke)
        if name in CHAT_RANKS:
            app_commands.describe(options=description("options"))(invoke)
        if name in ("prog", "plate"):
            app_commands.describe(query=description("mode"))(invoke)
        tree.command(name=spelling, description=name.upper() if name in CHAT_RANKS else description(name))(invoke)

    for name, *_ in CHAT_COMMANDS:
        if name != "ocr":
            add(name, short_name(name))
            if short_name(name) != name:
                add(name, name)  # Existing slash invocations remain valid.

    @tree.command(name="filters", description=description("filters"))
    async def filters(ctx: discord.Interaction):
        await respond(ctx, "help filters")

    @tree.command(name="ocr", description=description("ocr"))
    async def recognize(ctx: discord.Interaction, image: discord.Attachment | None = None):
        await respond(ctx, "ocr", image)

    @tree.command(name="jietng", description=description("jietng"))
    async def custom(ctx: discord.Interaction, command: str, image: discord.Attachment | None = None):
        await respond(ctx, command, image)
