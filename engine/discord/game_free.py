"""Private answers that need neither a selected game nor its language preferences."""
from contextvars import Context
import logging

import discord

from engine.discord import tasks


log = logging.getLogger(__name__)
_LINES = {
    "unrouted": (
        "I couldn't route this request. Contact the person who runs the bot.",
        "无法处理此请求，请联系机器人管理员。"),
    "unknown": (
        "Unknown control. Please open a new screen.",
        "无法识别此控件，请重新打开界面。"),
    "earlier": (
        "This control is from an earlier version. Please open a new screen.",
        "此控件来自旧版本，请重新打开界面。"),
    "absent": (
        "This game is not on this bot. Ask the person who runs the bot.",
        "此机器人未安装该游戏，请联系机器人管理员。"),
    "failed": (
        "{title} is off on this bot: its start-up failed. Contact the person who runs the bot.",
        "{title} 启动失败，请联系机器人管理员。"),
    "disabled": (
        "{title} is off on this server. Someone with Manage Server decides which games are enabled.",
        "此服务器未启用 {title}。由有“管理服务器”权限的人决定启用哪些游戏。"),
    "server": (
        "You can use this only in a server.",
        "只能在服务器中使用。"),
}


async def reply(it, reason="unrouted", title=None):
    try:
        if it.type is discord.InteractionType.autocomplete:
            return await it.response.autocomplete([])
        chinese = str(getattr(it, "locale", "")).startswith("zh")
        line = _LINES[reason][int(chinese)].format(title=title or ("此游戏" if chinese else "This game"))
        send = it.followup.send if it.response.is_done() else it.response.send_message
        await send(line, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
    except (Exception, SystemExit) as exc:
        log.error("Private reply failed for interaction %s (%s)", it.id, type(exc).__name__)


def schedule(it, reason="unrouted", title=None):
    # A caller can be refusing a press made from another game's context.
    Context().run(tasks.schedule, reply(it, reason, title))
