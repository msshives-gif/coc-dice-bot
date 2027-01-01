"""Offer to spend Luck to ignore a weapon fumble or malfunction."""
from __future__ import annotations

import discord

from engine.discord import replies
from apps.discord_bot.play.rolls.roll_actions import redraw_roll, hero_refusal, remove_spent
from apps.discord_bot.posts.panels import ctx_for

from cocbot.campaigns.standing import pulp_changed
from engine.storage.connection import get_conn
from engine.errors import InvalidState
from engine.text.i18n import render
from cocbot.pulp import rules as R
from cocbot.pulp.roll_actions import hero_owns_roll, pulp_action_recorded
from cocbot.pulp.roll_talents import replaces
from cocbot.rolls.outcome import outcome
from cocbot.rolls.service import RollService


def fumble_key(roll_id: int) -> str:
    return f"nb_fumble:{roll_id}"


def fumble_chain_key(conn, roll_id: int) -> str:
    """The fumble key of the first roll of the roll's chain of after-roll talent replacements: ignoring the fumble is
    charged once per chain (a talent applied after the fumble was ignored keeps it ignored)."""
    rid, seen = int(roll_id), {int(roll_id)}
    while True:
        prev = replaces(conn, rid)
        if prev is None or prev in seen:
            return fumble_key(rid)
        seen.add(prev)
        rid = prev


def _melee_or_firearm(conn, roll) -> bool:
    """A Fighting or Firearms skill (their categories); Dodge is neither."""
    if roll.subject_kind != "skill" or not roll.subject_key:
        return False
    r = conn.execute("SELECT category_key FROM skill_defs WHERE key=?", (roll.subject_key,)).fetchone()
    return r is not None and r[0] in ("combat", "shooting")


def fumble_cost(roll) -> int:
    """What ignoring this roll's fumble costs where it was rolled (0: not allowed), as the action decides it."""
    return int(roll.rules.pulp_fumble_cost or 0) if roll.luck_scope == "campaign" else R.FUMBLE_COST


def offer_fumble(conn, roll) -> bool:
    """Ignore a weapon fumble or malfunction on a single roll, opposed side or member of a set."""
    return (hero_owns_roll(conn, roll, sides=True) and fumble_cost(roll) > 0 and _melee_or_firearm(conn, roll)
            and (outcome(roll).fumble or outcome(roll).malfunction is not None)
            and not pulp_action_recorded(conn, fumble_chain_key(conn, roll.id)))


def fumble_hint(conn, roll, lang):
    if (outcome(roll).fumble and fumble_cost(roll) and hero_owns_roll(conn, roll, sides=True)
            and not _melee_or_firearm(conn, roll)):
        return render("fumble_limit", lang)


def fumble_state(conn, roll, text, lang):
    luck = RollService(conn)._current_luck(roll) or 0
    if luck < fumble_cost(roll):
        return dict(label=render("fumble_short", lang, action=text)[:80], disabled=True)
    return dict(label=text[:80])


async def press_fumble(parent, interaction: discord.Interaction, lang: str) -> None:
    """The roller's /pulp shrug_fumble for this roll: the usual private confirmation, keyed to the roll so it is
    charged once; once confirmed the roll's message says the fumble was ignored."""
    from apps.discord_bot.play.luck.pulp_views import start_spend
    with get_conn(parent.db_path) as conn:
        roll = RollService(conn)._get(parent.roll_id)
        changed = roll and pulp_changed(conn, roll.campaign_id)
    if changed:
        await replies.private(interaction, render("fx17c_talent_rules", lang))
        return
    why = hero_refusal(parent.db_path, interaction, roll)
    if why is not None:
        await replies.reply_error(interaction, InvalidState(why), parent.db_path)
        return
    message = getattr(interaction, "message", None)

    async def then(_result) -> None:
        if getattr(parent, "spent_fumble", None):
            return await remove_spent(parent, parent.db_path, roll.id, interaction, parent.fumble_button, message)
        await redraw_roll(parent, message, interaction)
    with get_conn(parent.db_path) as conn:
        key = fumble_chain_key(conn, roll.id)
    await start_spend(interaction, ctx_for(parent.db_path, interaction, lang), "ignore_fumble",
                      request_key=key, then=then)
