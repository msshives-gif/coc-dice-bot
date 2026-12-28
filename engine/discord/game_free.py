"""Private answers that need neither a selected game nor its language preferences."""
from contextvars import Context
import logging

import discord

from engine.discord import tasks


log = logging.getLogger(__name__)
_LINES = {
    "unrouted": (
        "I couldn't route this request. Contact the person who runs the bot.",
        "无法处理此请求，请联系负责运行此机器人的人。"),
    "unknown": (
        "Unknown control. Please open a new screen.",
        "无法识别此控件，请重新打开界面。"),
    "earlier": (
        "This control is from an earlier version. Please open a new screen.",
        "此控件来自旧版本，请重新打开界面。"),
    "absent": (
        "This game is not on this bot. Ask the person who runs the bot.",
        "此机器人未安装该游戏，请联系负责运行此机器人的人。"),
    "failed": (
        "{title} is off on this bot: its start-up failed. Contact the person who runs the bot.",
        "{title} 启动失败，请联系负责运行此机器人的人。"),
    "disabled": (
        "{title} is off on this server. Someone with Manage Server decides which games are enabled.",
        "此服务器未启用 {title}。由有“管理服务器”权限的人决定启用哪些游戏。"),
    "server": (
        "You can use this only in a server.",
        "只能在服务器中使用。"),
    "stale": (
        "Commands here are being updated. Try again in a few minutes.",
        "这里的命令正在更新。请几分钟后再试。"),
    "nogame": (
        "No game is chosen for this channel. A campaign linked here determines the game. "
        "Someone with Manage Server decides which games are enabled.",
        "此频道尚未选择游戏。关联到此频道的战役决定游戏。拥有“管理服务器”权限的人决定启用哪些游戏。"),
    "conflict": (
        "This channel has several linked campaigns. A GM must keep only one link.\n{campaigns}",
        "此频道关联了多个战役。请主持人只保留一个关联。\n{campaigns}"),
    "link_disabled": (
        "{campaign} is a {title} campaign. {title} is off on this server. "
        "Someone with Manage Server decides which games are enabled.",
        "{campaign} 是 {title} 的战役。此服务器未启用 {title}。拥有“管理服务器”权限的人决定启用哪些游戏。"),
    "not_here": (
        "{title} has no /{name} command.",
        "{title} 没有 /{name} 命令。"),
    "unreadable": (
        "{title} could not be checked just now. Try again in a moment.",
        "暂时无法检查 {title}。请稍后再试。"),
}


async def reply(it, reason="unrouted", title=None, *, text=None, view=None, _retry=True, **fields):
    try:
        if it.type is discord.InteractionType.autocomplete:
            send, content, options = it.response.autocomplete, [], {}
        else:
            chinese = str(getattr(it, "locale", "")).startswith("zh")
            content = text or _LINES[reason][int(chinese)].format(
                title=title or ("此游戏" if chinese else "This game"), **fields)
            send = it.followup.send if it.response.is_done() else it.response.send_message
            options = dict(ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
            if view is not None:
                options["view"] = view
        await send(content, **options)
    except (Exception, SystemExit) as exc:
        if tasks.critical(it, exc):
            # One fallback if recursion stopped the first send before Discord accepted it.
            if _retry and not it.response.is_done():
                await reply(it, _retry=False)
        else:
            log.error("Private reply failed for interaction %s (%s)", it.id, type(exc).__name__)


async def guard(it, answer):
    """A refusal or an error reply can itself fail in a library-owned task."""
    try:
        await answer
    except Exception as exc:
        if not tasks.critical(it, exc):
            raise
        await reply(it)


def schedule(it, reason="unrouted", title=None, fields=None):
    # A caller can be refusing a press made from another game's context.
    Context().run(tasks.schedule, reply(it, reason, title, **(fields or {})))
