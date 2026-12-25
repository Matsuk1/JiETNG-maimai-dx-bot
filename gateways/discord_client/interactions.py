"""Native slash commands and user-visible replies."""

import asyncio
import logging

import discord
from discord import app_commands

log = logging.getLogger("jietng.gateway")
RANKS = "b50 b40 b35 b15 ab35 ab50 ap50 fdx50 r50 idlb50 s50 unknown".split()
LABELS = {
    "account": (
        "Sign in with Discord on JiETNG",
        "在网页用 Discord 登录",
        "在網頁用 Discord 登入",
        "Discord でウェブにログイン",
        "Discord로 웹 로그인",
    ),
    "settings": ("Account settings", "账号设置", "帳號設定", "アカウント設定", "계정 설정"),
    "bind": ("Link game data", "绑定游戏账号", "綁定遊戲帳號", "ゲーム連携", "게임 연동"),
    "rebind": ("Change game account", "更换绑定", "更換綁定", "連携を変更", "연동 변경"),
    "unbind": ("Unlink game account", "解除绑定", "解除綁定", "連携解除", "연동 해제"),
    "profile": ("Profile", "账号详情", "帳號詳情", "アカウント詳細", "계정 정보"),
    "sync": ("Sync scores", "同步成绩", "同步成績", "スコア同期", "기록 동기화"),
    "friends": ("Friends", "好友", "好友", "フレンド", "친구"),
    "recent": ("Recent plays", "最近游玩", "最近遊玩", "プレイ履歴", "최근 플레이"),
    "help": ("Help", "帮助", "幫助", "ヘルプ", "도움말"),
    "status": ("Service status", "服务状态", "服務狀態", "稼働状況", "서비스 상태"),
    "song": ("Find songs", "查歌", "查歌", "楽曲検索", "곡 검색"),
    "info": ("Song details", "曲目详情", "曲目詳情", "楽曲詳細", "곡 정보"),
    "record": ("Song scores", "单曲成绩", "單曲成績", "楽曲スコア", "곡 기록"),
    "achievement": ("Progress", "达成进度", "達成進度", "達成状況", "달성 현황"),
    "plate": ("Plate progress", "姓名框进度", "姓名框進度", "プレート進捗", "플레이트 진행도"),
    "lang": ("Language", "语言", "語言", "言語", "언어"),
    "rec": ("Read a screenshot", "识别成绩截图", "辨識成績截圖", "スコア画像認識", "기록 이미지 인식"),
    "export": ("Export scores", "导出成绩", "匯出成績", "スコア出力", "기록 내보내기"),
    "jietng": ("Run a command", "执行命令", "執行指令", "コマンド実行", "명령 실행"),
}
QUERIES = {
    "song": "song {}",
    "info": "{} info",
    "record": "{} record",
    "achievement": "{} prog",
    "plate": "{} plate",
    "lang": "lang {}",
}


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


async def deliver(channel, event, command, attachment, send):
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
    if url:
        actions = discord.ui.View(timeout=None)
        actions.add_item(discord.ui.Button(label=body[:80] or "JiETNG", url=url))
        await send("JiETNG", view=actions)
    else:
        for start in range(0, len(body), 1900):
            await send(body[start : start + 1900])
    return bool(url or body)


def install(tree, gateway):
    async def respond(ctx, command, attachment=None):
        await ctx.response.defer(ephemeral=True, thinking=True)
        guild = ctx.guild or (gateway.get_guild(ctx.guild_id) if ctx.guild_id else None)
        event = envelope(ctx.user, ctx.channel, ctx.id, True, guild)

        async def send(text, **kwargs):
            await ctx.followup.send(
                text, ephemeral=True, allowed_mentions=discord.AllowedMentions.none(), **kwargs
            )

        if not await deliver(gateway.channel, event, command, attachment, send):
            await ctx.delete_original_response()

    def description(name):
        return app_commands.locale_str(LABELS[name][0], command=name)

    def add(name):
        if name in QUERIES:

            async def invoke(ctx: discord.Interaction, query: str):
                await respond(ctx, QUERIES[name].format(query.strip()))
        elif name in RANKS:

            async def invoke(ctx: discord.Interaction, options: str = ""):
                await respond(ctx, f"{name} {options}".strip())
        else:

            async def invoke(ctx: discord.Interaction):
                await respond(ctx, name)

        tree.command(name=name, description=name.upper() if name in RANKS else description(name))(invoke)

    for name in [*RANKS, *LABELS]:
        if name not in {"rec", "export", "jietng"}:
            add(name)

    @tree.command(name="rec", description=description("rec"))
    async def recognize(ctx: discord.Interaction, image: discord.Attachment):
        await respond(ctx, "rec", image)

    @tree.command(name="export", description=description("export"))
    @app_commands.choices(format=[app_commands.Choice(name=x.upper(), value=x) for x in ("json", "xml")])
    async def download(ctx: discord.Interaction, format: str = "json"):
        await respond(ctx, "export " + format)

    @tree.command(name="jietng", description=description("jietng"))
    async def custom(ctx: discord.Interaction, command: str, image: discord.Attachment | None = None):
        await respond(ctx, command, image)
