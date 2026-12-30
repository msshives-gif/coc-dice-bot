"""Call of Cthulhu's free commands, its /help (starting cards and topics), and restart work."""
from __future__ import annotations

from engine.storage.one_tx import one_tx
from apps.discord_bot.play.rolls import check_command, deadlines, push_delivery
from engine.discord import announcer
# Load the whole restart path during setup so a broken import fails before the first press.
from apps.discord_bot.recovery import question_recovery, screen_recovery  # noqa: F401
from apps.discord_bot.recovery.roll_controls import project
from engine.discord import rolls
from cocbot.campaigns.questions import expire
from cocbot.rolls.service import RollService
from engine.storage.connection import get_conn
from engine.text.i18n import Msg
from engine.discord.help import Help, Page, Start, Topic
from cocbot import help_situation
from discord.utils import escape_markdown


def register_check(bot) -> None:
    check = check_command.register_check(bot)
    check_command.register_check_autocompletes(bot, check)


def register_rolls(bot) -> None:
    rolls.register_history(bot, "Your recent checks (private)", "Show one roll in detail (its number, e.g. 12)",
                           project=project, missing=RollService.missing, after=push_delivery.resume)


async def expire_questions(bot) -> None:
    with get_conn(bot.db_path) as conn, one_tx(conn):
        expire(conn)


async def sweep(bot) -> None:
    await push_delivery.sweep(bot)
    await announcer.sweep(bot.db_path, bot=bot)
    await deadlines.sweep(bot)


# /help's topics in menu order (engine/discord/help.py), the text of docs/GUIDE.md by topic: tests/test_bug_reports.py
# checks every command, option and caption a page names. Pulp is for a Pulp hero or a Pulp campaign here; the Keeper's
# tools for a Keeper or assistant of any active campaign.
def _pages(*keys):
    return tuple(Page(f"help_{key}_text", f"help_{key}" if key.startswith("kp_") else "") for key in keys)


TOPICS = (
    Topic("make", "help_make", _pages("make", "make_more")),
    Topic("sheet", "help_sheet", _pages("sheet"), giving=True),
    Topic("campaigns", "help_campaigns", _pages("campaigns"), pings=True),
    Topic("rolling", "help_rolling", _pages("rolling", "rolling_more")),
    Topic("fights", "help_fights", _pages("fights")),
    Topic("sanity", "help_sanity", _pages("sanity")),
    Topic("wounds", "help_wounds", _pages("wounds")),
    Topic("improve", "help_improve", _pages("improve")),
    Topic("pulp", "help_pulp", _pages("pulp"), when="pulp"),
    Topic("keeper", "help_keeper", _pages("kp_setup", "kp_first", "kp_people", "kp_rules", "kp_creation",
                                          "kp_pulp_rules", "kp_console", "kp_rolls", "kp_change", "kp_fights",
                                          "kp_rest", "kp_awards"), when="gm", pings=True),
    Topic("wrong", "help_wrong", _pages("wrong", "wrong_more")),
)


def _start(conn, asker) -> Start:
    """The starting card for this asker here, the most useful first, and one line for the next one (if any)."""
    s = help_situation.read(conn, asker.user, asker.channel)
    names = {k: escape_markdown(v) for k, v in (("campaign", s.campaign), ("playing", s.playing),
                                                 ("draft", s.draft), ("ready", s.ready)) if v}
    keeper = s.runs_here or (s.campaign is None and s.runs_any)
    cards = []
    if s.invitation:
        name, number = s.invitation
        params = {"name": escape_markdown(name), "number": number}
        if s.ready:
            cards.append(("help_start_invited_ready", dict(params, hero=names["ready"], investigator=s.ready_id)))
        elif s.draft:
            cards.append(("help_start_invited_draft", dict(params, hero=names["draft"], investigator=s.draft_id)))
        else:
            cards.append(("help_start_invited_full" if s.full else "help_start_invited", params))
    if s.runs_here:
        cards.append(("help_start_keeper", {"campaign": names["campaign"]}))
    elif keeper and not cards:
        cards.append(("help_start_keeper_away", {}))
    if s.playing:
        key = "help_start_play" if s.luck_spending else "help_start_play_no_luck"
        cards.append((key, {"name": names["playing"], "campaign": names["campaign"]}))
    if s.draft:
        key = "help_start_draft_editor" if s.draft_editor else "help_start_draft"
        name = names["draft"]
        if s.shared_channel:
            name = Msg("help_draft_shared", name=name, channel=s.shared_channel)
        cards.append((key, {"name": name, "number": s.draft_id}))
    if not s.playing and not s.runs_here and not s.invitation:
        if s.ready:
            params = {"name": names["ready"], "number": s.ready_id}
            cards.append(("help_start_join", dict(params, campaign=names["campaign"])) if s.campaign
                         else ("help_start_ready", params))
        elif s.blocked:
            cards.append(("help_start_blocked", {"campaign": names["campaign"]}))
    # Keep the current table's controls first when the invitation belongs elsewhere.
    if s.invitation and (s.playing or s.runs_here):
        return Start(*cards[1], *cards[0], flags=_flags(s))
    also = [("help_also" + key[len("help_start"):], params) for key, params in cards[1:]]
    if s.runs_any and (not keeper or s.invitation):
        also.append(("help_also_keeper", {}))
    card, params = cards[0] if cards else ("help_start_new", {})
    return Start(card, params, *(also[0] if also else ("", {})), flags=_flags(s))


def _flags(s):
    return frozenset({"gm"} if s.runs_any else ()) | frozenset({"pulp"} if s.pulp_here or s.pulp_owned else ())


def help_page() -> Help:
    """/help (engine/discord/help.py): a starting card for the asker's situation here, and the topics."""
    return Help("help_command", "help_title", 0x2E5E4E, _start, TOPICS)
