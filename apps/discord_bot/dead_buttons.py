"""Batch 16, lane B: buttons that died with a restart (docs/PULP.md section 7).

B-1. A press on a component (or a form submitted) that no live view of this process answers: the bot restarted since the
post was made, or the view's time ran out. The presser is told so privately, in their language, with the commands that
do the same by hand, and the dead buttons are taken off the post.

How it knows nothing answers: discord.py 2.7.1's ConnectionState.parse_interaction_create hands a component interaction
to its ViewStore (dispatch_view: a dynamic item whose pattern matches, else the item stored under the message's id, else
under no id) and a form to it (dispatch_modal: by custom id), and only then dispatches the "interaction" event, all in one
synchronous call: a view that takes the press has only had its task created, none of its code has run. CocBot.dispatch
calls catch() at that moment and repeats the store's own lookup, so a press the store hands to a live view is never
answered here, even when that view's callback stops the view before its first await. Interaction.response.is_done() is
no help: it stays False while a live callback is still working. The store is private to discord.py (there is no public
lookup of a non-persistent view): every read is guarded, and anything unexpected reads as "cannot tell", which says
nothing (the behaviour before this lane), never a crash or a second answer.

B-2. damage_again: the stored attack's Roll damage, attached again under /rolls roll:<n>.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Optional, Set

import discord

from cocbot.db.connection import get_conn
from cocbot.i18n import render

log = logging.getLogger("cocbot")

_TASKS: Set[asyncio.Task] = set()


def answered(client, interaction) -> Optional[bool]:
    """True when a live view, form or dynamic item of the client's view store takes this interaction, False when none
    does, None when it cannot be told (not a component or form, or the store is not as discord.py 2.7 keeps it)."""
    try:
        kind = interaction.type
        if kind not in (discord.InteractionType.component, discord.InteractionType.modal_submit):
            return None
        store = getattr(getattr(client, "_connection", None), "_view_store", None)
        views = getattr(store, "_views", None)
        modals = getattr(store, "_modals", None)
        dynamic = getattr(store, "_dynamic_items", None)
        if not isinstance(views, dict) or not isinstance(modals, dict) or not isinstance(dynamic, dict):
            return None
        data = interaction.data if isinstance(interaction.data, dict) else {}
        custom_id = data.get("custom_id")
        if not isinstance(custom_id, str):
            return None
        if kind is discord.InteractionType.modal_submit:
            return custom_id in modals
        component_type = data.get("component_type")
        if not isinstance(component_type, int):
            return None
        for pattern in dynamic:
            if pattern.fullmatch(custom_id):
                return True
        key = (component_type, custom_id)
        message = interaction.message
        if message is not None and key in (views.get(message.id) or {}):
            return True
        return key in (views.get(None) or {})
    except Exception:                      # noqa: BLE001 - a library change: say nothing, as before
        log.exception("Could not tell whether a press has a live view")
        return None


def catch(client, interaction) -> None:
    """Called synchronously as the "interaction" event is dispatched (CocBot.dispatch): a press nothing answers gets
    its reply in a task of its own."""
    if answered(client, interaction) is not False:
        return
    task = asyncio.get_running_loop().create_task(reply(client, interaction))
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)


def _language(client, interaction) -> str:
    try:
        from cocbot.preferences import get_language
        with get_conn(client.db_path) as conn:
            return get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
    except Exception:                      # noqa: BLE001 - the reply still goes, in the default language
        log.exception("Could not read the presser's language")
        return "en"


def _why(client, interaction) -> str:
    """Which of the three openings: a form, a post made before this process started, or a post whose time ran out."""
    message = interaction.message
    if interaction.type is discord.InteractionType.modal_submit or message is None:
        return "b16b_dead_form"
    started = getattr(client, "b16b_started_at", None)
    shown = getattr(message, "edited_at", None) or message.created_at
    if started is not None and shown < started:
        return "b16b_dead_restarted"
    return "b16b_dead_expired"


async def reply(client, interaction) -> None:
    lang = _language(client, interaction)
    why = _why(client, interaction)
    langs = ("en", "zh") if lang == "both" else (lang,)       # bilingual: the whole English text, then the Chinese
    view = line = None
    custom = str((interaction.data or {}).get("custom_id", "")).split(":")
    if len(custom) == 3 and custom[0] == "blast_apply" and custom[1].isdecimal() and len(custom[1]) <= 18:
        from cocbot.combat import damage_by_id
        with get_conn(client.db_path) as conn:
            d = damage_by_id(conn, int(custom[1]))
            if d and d.roll_id:
                view, line = _blast_again(conn, client.db_path, interaction.user.id, d.roll_id,
                                          interaction.channel_id, lang, d.id)
    controls = {"view": view} if view else {}

    def text(removed: bool) -> str:
        parts = []
        for l in langs:
            opening = render(why, l) + (f" {render('b16b_dead_taken_off', l)}" if removed else "")
            parts.append(f"{opening}\n{render('b16b_dead_by_hand', l)}")
        return ((line + "\n" if line else "") + "\n\n".join(parts))[:2000]
    try:
        if interaction.response.is_done():
            return
        if interaction.type is discord.InteractionType.component and interaction.message is not None:
            try:
                await interaction.response.edit_message(view=None)      # the dead buttons go from the post
            except discord.HTTPException:
                log.warning("Could not take dead buttons off a post")
            else:
                await interaction.followup.send(text(True), ephemeral=True, **controls)
                return
        await interaction.response.send_message(text(False), ephemeral=True, **controls)
    except discord.HTTPException:
        log.warning("Could not answer a press on a dead post")


def _blast_again(conn, db_path, user_id, roll_id, channel_id, lang, damage_id=None):
    """Return only the Keeper's Apply control, never somebody else's roll details."""
    from apps.discord_bot.combat_views import DamageView, _blast_lines
    from cocbot.campaigns.service import CampaignService, KEEPER_ROLES
    from cocbot.combat import damage_by_id
    svc = CampaignService(conn)
    camp = svc.campaign_for_channel(channel_id)
    if not camp or svc.role_of(camp.id, user_id) not in KEEPER_ROLES:
        return None, None
    rows = conn.execute("SELECT d.damage_id FROM combat_damage d JOIN rolls r ON r.roll_id=d.roll_id "
                        "WHERE d.roll_id=? AND d.campaign_id=? AND r.campaign_id=? AND r.channel_id=? "
                        "AND r.visibility='public'", (roll_id, camp.id, camp.id, str(channel_id)))
    for row in rows:
        if damage_id is not None and damage_id != row[0]:
            continue
        d = damage_by_id(conn, row[0])
        if d and d.detail.get("blast_yards") and len(d.hits) == 1:
            from cocbot.pulp.tough_guy import _standing
            claimed = d.detail.get("applied_hits", {})
            receipts = d.detail.get("tough", {})
            for participant in svc.roster(user_id, camp.id):
                key = str(participant.investigator.id)
                if key not in claimed or not _standing(conn, receipts.get(key, [None])[0]):
                    return DamageView(db_path, d.id, lang, recovery=True), _blast_lines(d, lang)[0]
    return None, None


def damage_again(db_path: str, user_id: object, roll_id: int, channel_id: object, display_name: str, lang: str):
    """Recover unrolled damage and outstanding rulings in the original channel.
    Only the roller or a campaign Keeper may retrieve the controls."""
    from apps.discord_bot.combat_views import opposed_damage, damage_choices, damage_gate, may_roll_damage
    from apps.discord_bot.roll_views import LuckButtonView
    from cocbot import combat as C
    from cocbot.characters.service import CharacterError
    from cocbot.i18n import localize
    from cocbot.rolls.service import RollService
    with get_conn(db_path) as conn:
        roll = RollService(conn)._get(int(roll_id))
        if roll and not roll.private and roll.campaign_id and str(roll.channel_id) == str(channel_id):
            blast, line = _blast_again(conn, db_path, user_id, roll.id, channel_id, lang)
            if blast:
                return blast, line
        # fix run FX16 A, FA-5: whoever may press Roll damage on the roll's own post (its roller, a Keeper who rolled
        # it for an absent player: combat_views.may_roll_damage), and the winning side of an opposed roll
        if roll is None or not may_roll_damage(conn, roll, user_id):
            return None, None
        if (not roll.private and roll.channel_id is not None and str(roll.channel_id) == str(channel_id)
                and roll.campaign_id is not None and roll.luck_scope == "campaign"):
            from apps.discord_bot.roll_views import roll_view
            from cocbot.campaigns.standing import refusal
            from cocbot.pulp import runs
            if not refusal(conn, roll.campaign_id, roll.investigator_id):
                recovered = roll_view(db_path, roll, roll.investigator_name, lang, recovery=True)
                if recovered:
                    if runs.augmented(conn, roll) == runs.WAIT:
                        return recovered, render("fx17b2_wait", lang, id=roll.id)
                    if not getattr(recovered, "run_buttons", None):
                        return recovered, None
        opposed = roll.opposed_of is not None
        damage = damage_choices(conn, roll, opposed)
        if not damage or C.damage_rolled(conn, roll.id):
            return None, None
        if C.before_picks(conn, roll):
            return None, render("fx15w_old_roll", lang)
        try:                                            # X-A 3: never offered once the press would be refused
            damage_gate(conn, roll)
        except CharacterError as e:
            return None, f"⚠️ {localize(e.args[0] if e.args else str(e), lang)}"
        if roll.channel_id is None or str(roll.channel_id) != str(channel_id):
            return None, render("b16b_rolls_damage_elsewhere", lang, id=roll.id)
        if opposed:
            from cocbot.rolls.opposed import answered
            out = answered(RollService(conn), roll.opposed_of)
            if out is None or out.winner is None or out.winner.id != roll.id:
                return None, None
            line, view = opposed_damage(conn, db_path, out, lang)
            return view, line
    return LuckButtonView(db_path, roll, display_name, lang, luck=False, damage=damage), None


__all__ = ["answered", "catch", "damage_again", "reply"]
