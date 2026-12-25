"""Native slash commands and user-visible replies."""

import asyncio
import logging

import discord
from discord import app_commands

from gateways import plain
from gateways.recent_images import is_ocr
from shared.catalog import select_text
from shared.channel_protocol import CHAT_COMMANDS, CHAT_RANKS, short_name
from shared.chat_guide import command_link, label

log = logging.getLogger("jietng.gateway")
LABELS = {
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
    "ocr": ("Read a screenshot", "识别成绩截图", "辨識成績截圖", "スコア画像認識", "기록 이미지 인식"),
    "jietng": ("Run a command", "执行命令", "執行指令", "コマンド実行", "명령 실행"),
}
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


def notice_view(channel, notice, lang):
    actions = discord.ui.View(timeout=900)
    if (action := plain.notice_action(notice, lang)) and notice["button"]["type"] == "uri":
        actions.add_item(discord.ui.Button(label=action[0][:80], url=action[1]))
    if notice.get("voting_enabled"):
        for choice in ("support", "oppose"):
            button = discord.ui.Button(label=label(choice, lang), style=discord.ButtonStyle.secondary)

            async def vote(ctx, choice=choice):
                await ctx.response.defer(ephemeral=True, thinking=True)
                voter = envelope(ctx.user, ctx.channel, ctx.id, True, ctx.guild)
                await private_reply(ctx, channel, voter, f"vote {notice['id']} {choice}")

            button.callback = vote
            actions.add_item(button)
    return actions


class FriendDraft(discord.ui.Modal):
    def __init__(self, channel, subject, lang, draft):
        title = LABELS["fr"][("en", "zh", "zh-tw", "ja", "ko").index(lang)]
        super().__init__(title=title, timeout=300)
        self.channel, self.subject, self.lang = channel, subject, lang
        self.command = discord.ui.TextInput(label="fr", default=draft, max_length=512)
        self.add_item(self.command)

    async def on_submit(self, ctx):
        if str(ctx.user.id) != self.subject:
            return await ctx.response.send_message(label("owner_hint", self.lang), ephemeral=True)
        await ctx.response.defer(ephemeral=True, thinking=True)
        event = envelope(ctx.user, ctx.channel, ctx.id, True, ctx.guild)
        await private_reply(ctx, self.channel, event, self.command.value.strip())


def results_view(channel, subject, item, lang):
    """Keep identifiers server-side. Only the requester can open a personal result."""
    friends = item["type"] == "friends"
    title = item.get("title") or label("play" if friends else "songs", lang)
    page, pages = item.get("page", 1), item.get("pages", 1)
    if pages > 1:
        title += f" · {page}/{pages}"
    options, commands = [], []
    for index, row in enumerate(item["items"]):
        if friends:
            name, detail = row["name"], f'Rating {row["rating"]}'
            command = f'fr {row["friend_id"]}'
        else:
            name, detail = row["title"], f'{row["type"].upper()} · #{row["id"]}'
            command = "search-" + ("record" if item.get("mode") == "record" else "song") + " " + row["id"]
            if item.get("target_profile"):
                command += "&id_use=" + item["target_profile"]
        commands.append(command)
        options.append(discord.SelectOption(label=name[:100] or "—", description=detail[:100], value=str(index)))

    select = discord.ui.Select(placeholder=title[:150], options=options)

    async def select_result(ctx):
        if str(ctx.user.id) != subject:
            await ctx.response.send_message(label("owner_hint", lang), ephemeral=True)
            return
        command = commands[int(select.values[0])]
        if friends:
            return await ctx.response.send_modal(FriendDraft(channel, subject, lang, command))
        await ctx.response.defer(ephemeral=True, thinking=True)
        event = envelope(ctx.user, ctx.channel, ctx.id, True, ctx.guild)
        await private_reply(ctx, channel, event, command)

    select.callback = select_result
    view = discord.ui.View(timeout=900).add_item(select)
    for target, caption in ((page - 1, f"← {page-1}"), (page + 1, f"{page+1} →")):
        if not 1 <= target <= pages:
            continue
        button = discord.ui.Button(label=caption, style=discord.ButtonStyle.secondary)

        async def navigate(ctx, target=target):
            if str(ctx.user.id) != subject:
                return await ctx.response.send_message(label("owner_hint", lang), ephemeral=True)
            await ctx.response.defer(ephemeral=True, thinking=True)
            event = envelope(ctx.user, ctx.channel, ctx.id, True, ctx.guild)
            await private_reply(ctx, channel, event, f"friends {target}")

        button.callback = navigate
        view.add_item(button)
    return view


async def send_cards(send, channel, data, subject):
    lang = data["language"]
    for item in data["messages"]:
        if item.get("topic") == "help_index":
            await send(None, view=link_view(*command_link(lang)))
            continue
        if item["type"] in ("friends", "search") and 0 < len(item["items"]) <= 25:
            await send(None, view=results_view(channel, subject, item, lang))
            continue
        if item["type"] == "notice":
            notice = item["notice"]
            content = select_text(notice["content"], language=lang)
            if (action := plain.notice_action(notice, lang)) and notice["button"]["type"] == "message":
                content += "\n\n" + " · ".join(action)
            if 0 < len(content) <= 4096:
                embed = discord.Embed(title=plain.notice_title(notice, lang), description=content, colour=0xA65335)
                try:
                    await send(None, embed=embed, view=notice_view(channel, notice, lang))
                    continue
                except discord.Forbidden:
                    pass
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


async def deliver(channel, event, command, attachment, send, *, ephemeral=False):
    try:
        content = None
        if attachment:
            if not (
                0 < attachment.size <= 8388608
                and attachment.content_type in {"image/png", "image/jpeg", "image/webp"}
            ):
                await send("PNG / JPEG / WebP · ≤ 8 MiB")
                return True
            content = await attachment.read()
            if not content or len(content) > 8388608:
                raise ValueError("Invalid attachment")
        body, url = await asyncio.wait_for(channel.run(event, command, content), timeout=155)
    except Exception as exc:
        log.warning("Core request failed (%s)", type(exc).__name__)
        body, url = "JiETNG · ⚠️ /help", None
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
    async def send(text, **kwargs):
        await ctx.followup.send(
            text, ephemeral=True, allowed_mentions=discord.AllowedMentions.none(), **kwargs
        )

    if not await deliver(channel, event, command, attachment, send, ephemeral=True):
        await ctx.delete_original_response()


def install(tree, gateway):
    async def respond(ctx, command, attachment=None):
        await ctx.response.defer(ephemeral=True, thinking=True)
        guild = ctx.guild or (gateway.get_guild(ctx.guild_id) if ctx.guild_id else None)
        event = envelope(ctx.user, ctx.channel, ctx.id, True, guild)

        if attachment is None and is_ocr(command):
            attachment = gateway.screenshots.latest(ctx.channel.id, ctx.user.id)
        await private_reply(ctx, gateway.channel, event, command, attachment)

    def description(name):
        return app_commands.locale_str(LABELS[name][0], command=name)

    def add(name, spelling):
        if name == "rank":
            @app_commands.choices(region=[app_commands.Choice(name=v.upper(), value=v) for v in ("jp", "intl")])
            async def invoke(ctx: discord.Interaction, region: str = ""):
                await respond(ctx, f"rank {region}".strip())
        elif name in QUERIES:

            async def invoke(ctx: discord.Interaction, query: str):
                await respond(ctx, f"{name} {query.strip()}")
        elif name in CHAT_RANKS or name == "random":

            async def invoke(ctx: discord.Interaction, options: str = ""):
                await respond(ctx, f"{name} {options}".strip())
        else:

            async def invoke(ctx: discord.Interaction):
                await respond(ctx, name)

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
