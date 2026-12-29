"""Post resource changes with the wound and Sanity controls they open."""
from __future__ import annotations

import logging
import sqlite3
from typing import Optional

import discord

from engine.discord.post_views import join_views
from engine.discord import announcer, sheet_receipts, replies
from engine.storage.connection import busy, get_conn
from engine.text.i18n import render
from cocbot.pulp.states import DEAD, held
from cocbot.pulp.con_checks import con_roll_due
from cocbot.rulesets import PULP
from cocbot.ui.quick_adjust_text import result_text, armour_note


async def post_adjustment(db_path: str, interaction: discord.Interaction, res, lang: str, public: bool,
                actor: Optional[object] = None, said: Optional[str] = None,
                tough: bool = True, console: bool = False, assessed=None, *, request=None, refresh=None) -> None:
    """Only called after the adjustment commits. Retrying can duplicate questions."""
    actor = interaction.user.id if actor is None else actor
    try:
        key = interaction.id if request is None else request
        text, joined = post_content(db_path, res, lang, public, actor, str(key),
                                    tough=tough, assessed=assessed)
        if refresh:
            await refresh()
        if request is not None:  # A signed post from the Console.
            await announcer.post(interaction, "\n".join(filter(None, (said, text))), joined, signed=True, fallback=False)
        else:
            await _send(interaction, res, lang, public, said, text, joined, console, fallback=False)
    except (sqlite3.OperationalError, discord.HTTPException, PermissionError) as exc:
        if not busy(exc):
            logging.getLogger(__name__).exception("Posting a committed adjustment failed")
        if not (res.written or res.states or res.hp_event_id):
            notice = result_text(res, lang) or render("qa_nothing", lang)
        else:
            player = str(interaction.user.id) == str(res.investigator.owner_user_id)
            notice = render("adjust_saved_player" if player else "adjust_saved", lang)
        await replies.private(interaction, notice)


async def _send(interaction, res, lang, public, said, text, joined, console=False, *, fallback=True):
    if console and not interaction.response.is_done():
        await replies.private(interaction, render("kp_applied", lang))
    # A stopped shortfall has its own line and no sheet write to annotate.
    receipt = sheet_receipts.Receipt(interaction, character_id=res.investigator.id, asked={c.field: c.asked for c in res.changes if c.applied})
    if not receipt.text and not public:
        await replies.private(interaction, "\n".join(filter(None, (said, text))))
    elif text or joined or said or (receipt.req and receipt.req.quiet) or any(c.stopped for c in res.changes):
        await announcer.post(interaction, "\n".join(filter(None, (said, text))), joined, receipt=receipt, fallback=fallback)


def post_content(db_path, res, lang, public, actor, key, tough=True, assessed=None):
    from apps.discord_bot.play.wounds.wound_followups import con_view, dying_view
    from apps.discord_bot.play.sanity.sanity_day_views import follow, with_lines
    lines, view, news = follow(
        db_path, actor, res.campaign.id, res.investigator.id, res.san_event, lang, public=public, assessed=assessed)
    states = res.states
    marks = None
    if res.prior_hp or res.zero_hit:
        # The second hit may have killed a patient the first left dying.
        with get_conn(db_path) as conn:
            marks = held(conn, res.campaign.id, res.investigator.id)
        states = tuple(s for s in states if s.added and s.key in marks and (DEAD not in marks or s.key == DEAD))
    dying = dying_view(db_path, states, lang, key) if public else None
    hit = res.hp_event_id
    if public and res.prior_hp:
        # At most one of the two hits can take half the maximum and leave the hero above zero.
        if res.ruleset == PULP:
            with get_conn(db_path) as conn:
                due = con_roll_due(conn, res.campaign.id, res.investigator.id)
            hit = due if due in (hit, res.prior_hp.hp_event_id) else None
        elif dying:
            hit = None  # the standard Major Wound or Dying view already owns this check
    con = con_view(db_path, res.campaign.id, res.investigator.id, hit, lang, key) \
        if public else None                 # a big hit above 0: the player's Roll CON (as /pulp wound's)
    text = with_lines(result_text(res, lang, insanity_line=news is None, final=marks), lines).strip()
    hit_receipt = (res.prior_hp or res).receipt
    if hit_receipt and hit_receipt.damage:
        with get_conn(db_path) as conn:
            note = armour_note(conn, res.investigator.id, res.investigator.name, lang, hit_receipt.source)
        if note:
            text += "\n" + note
    tg = None
    if public and tough and hit_receipt and hit_receipt.policy.tough:
        from apps.discord_bot.play.combat.pulp_tough_guy import typed_view
        tg = typed_view(db_path, res.prior_hp or res, lang)
    try:
        joined = join_views(dying, con, view, tg)
    except ValueError:                      # no room left: the post keeps its other buttons
        joined = join_views(dying, con, view)
    return text, joined


async def post_result(db_path: str, interaction: discord.Interaction, res, lang: str, said: Optional[str] = None,
                      *, first_hit: bool = False) -> None:
    """Only the first application of a hit offers Tough Guy. Reductions keep the original controls."""
    text, joined = post_content(db_path, res, lang, True, interaction.user.id, str(interaction.id), tough=first_hit)
    await _send(interaction, res, lang, True, said, text, joined)
