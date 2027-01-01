"""Private answers that need neither a selected game nor its language preferences."""
from contextvars import Context
import logging

import discord

from engine.discord import tasks
from engine.text import limits, neutral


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
    "choose_creation_game": (
        "Choose game on /campaign create. Someone with Manage Channels can also set the game with /bot channel.",
        "请在 /campaign create 中选择 game。拥有“管理频道”权限的人也可以用 /bot channel 设置游戏。"),
    "nogame": (
        "No game is chosen for this channel. A campaign linked here determines the game. "
        "Someone with Manage Server decides which games are enabled.",
        "此频道尚未选择游戏。关联到此频道的战役决定游戏。拥有“管理服务器”权限的人决定启用哪些游戏。"),
    "conflict": (
        "This channel has several linked campaigns. A GM must keep only one link.\n{campaigns}",
        "此频道关联了多个战役。请主持人只保留一个关联。\n{campaigns}"),
    "link_disabled": (
        "The linked campaign {campaign} uses {title}. {title} is off on this server. "
        "Someone with Manage Server can switch it on so the GM can unlink or end the campaign, then switch it off again.",
        "{campaign} 是 {title} 的战役。此服务器未启用 {title}。"
        "请有“管理服务器”权限的人先启用游戏，等主持人解除关联或结束战役后再停用游戏。"),
    "other_group": (
        "That command is unavailable here. In {title}, use /{path}.",
        "此处无法使用该命令。在 {title} 中请使用 /{path}。"),
    "unreadable": (
        "{title} could not be checked just now. Try again in a moment.",
        "暂时无法检查 {title}。请稍后再试。"),
}


_ENGLISH = {
    "no_games": "No games are on. Someone with Manage Server can use /bot enable.",
    "unavailable": "This command is not available on this server. Use /bot status to see which games are on.",
    "worker_busy": "All workers for this game are busy. Please try again in a moment.",
    "busy_saved": "A change was saved before the database became busy. Check the result before repeating this action.",
    "busy": "The database is busy. Please try again in a moment.",
    "foreign": "{option} belongs to {games}. This channel plays {title}. Leave out {option}.",
    "bad_option": "Check {option} and try again with the current command.",
    "unknown_option": "Leave out {option}. It is not available for /{path} here.",
    "different": "Use either {first} or {second}, or give both the same value.",
    "missing": "{title} needs {option} for /{path}.",
    "switch": "In {title}, {option} is 0 or 1.",
    "choices": "In {title}, {option} must be one of: {values}.",
    "bound": "In {title}, {option} must be {limit}.",
    "no_leaf": "{title} has no /{path} command.{suggestion} Try a channel playing {games}.",
    "help_games": "No game is chosen for this channel. Games on this server: {games}. "
                  "Use /help in a channel playing one to see its guide. "
                  "Someone with Manage Channels can choose a game with /bot channel.",
    "choose_game": "No game is chosen for this channel. Someone with Manage Channels can choose one with /bot channel.",
    "other_game": "This channel plays {title}. Leave out game or choose a channel playing the requested game.",
}
_LINES.update({reason: (line, line) for reason, line in _ENGLISH.items()})


def escaped(value):
    return discord.utils.escape_mentions(discord.utils.escape_markdown(str(value), ignore_links=False))


def english(reason, title, **fields):
    return _LINES[reason][0].format(title=title, **fields)


def link_default(title, *, creating):
    action = "Create with link_channel: false, ask" if creating else "Ask"
    return (f"This channel plays {title} by default. {action} someone with Manage Channels to link here, "
            "or use a channel that plays your game.")


def link_unavailable(title):
    return f"{title} could not be checked just now. Nothing was changed. Try again or contact the person who runs the bot."


def link_taken(title, name, here):
    place = "here" if here else "on the parent channel"
    return f"Campaign {escaped(name)} ({title}) is linked {place}. Its GM must remove that link first."


def link_chosen(title, here):
    place = "This channel" if here else "The parent channel"
    return f"{place} plays {title}. Someone with Manage Channels can change that with /bot channel."


async def reply(it, reason="unrouted", title=None, *, text=None, view=None, choices=None, _retry=True, **fields):
    try:
        if it.type is discord.InteractionType.autocomplete:
            send, content, options = it.response.autocomplete, choices or [], {}
        else:
            chinese = str(getattr(it, "locale", "")).startswith("zh")
            content = text or _LINES[reason][int(chinese)].format(
                title=title or ("此游戏" if chinese else "This game"), **fields)
            send = it.followup.send if it.response.is_done() else it.response.send_message
            options = dict(ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
            if reason == "busy" and it.type is discord.InteractionType.application_command and it.data.get("name") == "report":
                drafts = [o.get("value") for o in it.data.get("options", ())
                          if o.get("name") == "text" and o.get("type") == 3]
                if len(drafts) == 1 and isinstance(drafts[0], str):
                    notice = (neutral.CHINESE if chinese else neutral.ENGLISH)["rep_busy"]
                    content = notice + "\n" + drafts[0][:limits.REPORT_TEXT]
                    options["suppress_embeds"] = True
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
