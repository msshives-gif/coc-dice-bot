"""Buttons that died with a restart (docs/PULP.md section 7).

A press on a component (or a form submitted) that no live view of this process answers: the bot restarted since the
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
nothing, never a crash or a second answer.

damage_again: the stored attack's Roll damage, attached again under /rolls roll:<n>.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Optional, Set

import discord

from cocbot.rolls.outcome import outcome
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


def _roll_number(message):
    """Use the roll footer, never a sheet or campaign number. Only a hint, not authorization."""
    for embed in getattr(message, "embeds", ()):
        footer = embed.footer.text or ""
        number = footer.rsplit("#", 1)[-1]
        if number.isdecimal() and any(footer.endswith(render("b16p1_w_roll_no", lang).format(id=number))
                                      for lang in ("en", "zh")):
            return number
    return None


async def reply(client, interaction) -> None:
    lang = _language(client, interaction)
    why = _why(client, interaction)
    from apps.discord_bot.questions import recover
    view, line = recover(client.db_path, interaction.user.id, getattr(interaction, "channel_id", None), lang,
                         custom=str((interaction.data or {}).get("custom_id", "")))
    custom = str((interaction.data or {}).get("custom_id", "")).split(":")
    if (not view and not line and interaction.type is discord.InteractionType.component
            and (len(custom) == 1 or custom[0] == "concealed")):
        # Checks sent before Post it had a stable id still have a numbered footer.
        number = custom[1] if len(custom) == 2 and custom[0] == "concealed" else _roll_number(interaction.message)
        if number and number.isdecimal() and len(number) <= 18:
            from apps.discord_bot.keeper_check import recover_post
            with get_conn(client.db_path) as conn:
                view = recover_post(conn, client.db_path, interaction.user.id, interaction.channel_id,
                                    int(number), interaction.user.display_name, lang)
            if view:
                line = render("con1c_recovered", lang) + " " + render("tr3_dead_roll", lang, id=number)
        elif not number:
            from apps.discord_bot.screen_recovery import legacy_hint
            line = legacy_hint(interaction.message, lang)
    if (view and hasattr(view, "sanity_post_id") and interaction.message is not None
            and not getattr(getattr(interaction.message, "flags", None), "ephemeral", False)):
        view.sanity_post = interaction.message
    opposed = custom[0] in ("against", "opposed_luck")
    # Posts already on the table at upgrade have random ids. Their roll footer
    # or a question on the comparison can still identify the public contest.
    legacy = len(custom) == 1 and interaction.message is not None
    number = custom[1] if opposed and len(custom) == 3 else None
    if legacy:
        number = _roll_number(interaction.message)
        if not number and getattr(interaction.message, "content", None):
            with get_conn(client.db_path) as conn:
                side = conn.execute(
                    "SELECT r.roll_id FROM questions q JOIN rolls post ON post.roll_id=q.roll_id "
                    "JOIN rolls r ON r.opposed_of=post.opposed_of WHERE q.message_id=? AND q.channel_id=? "
                    "AND q.kind IN ('tick','swap','defence') AND r.user_id=? LIMIT 1",
                    (getattr(interaction.message, "id", None), interaction.channel_id, interaction.user.id)).fetchone()
                if side:
                    number = str(side[0])
    if number and number.isdecimal() and len(number) <= 18:
        from apps.discord_bot.opposed_views import recover_control
        from cocbot.rolls.service import RollService
        with get_conn(client.db_path) as conn:
            roll = RollService(conn)._get(int(number))
            if roll and roll.opposed_of:
                opposed = True
                view = recover_control(conn, client.db_path, roll, interaction.user.id, interaction.channel_id,
                                       lang, action=custom[0], message=interaction.message)
                if not view:
                    line = render("opposed_closed", lang)
    if (view and getattr(view, "original_id", None) and interaction.message is not None
            and str(interaction.message.id) == str(view.original_id)
            and not getattr(getattr(interaction.message, "flags", None), "ephemeral", False)):
        view.original_post = interaction.message
    controls = {"view": view} if view else {}
    if custom[0] == "screen":
        from apps.discord_bot.screen_recovery import recover as recover_screen
        line, controls = recover_screen(client.db_path, interaction, custom, lang)
        if why == "b16b_dead_form":
            line = render("screen_unsaved", lang) + "\n" + line

    def specific(keeper) -> str:
        if why == "b16b_dead_form":
            return "\n".join(filter(None, (render(why, lang), line)))
        if view or line:
            return line or render("con1c_recovered", lang)
        if custom[0] == "tr3_adjust":
            return render("tr3_adjust_expired", lang)
        if keeper:
            return render(why, lang)
        number = _roll_number(interaction.message)
        if not number and len(custom) == 3 and custom[0] == "roll" and custom[1].isdecimal():
            number = custom[1]
        hint = render("tr3_dead_roll", lang, id=number) if number else render("b16b_dead_by_hand", lang)
        return hint + "\n" + render(why, lang)

    def text() -> str:
        if custom[0] == "screen":
            return line
        from cocbot.campaigns.service import CampaignService, KEEPER_ROLES
        with get_conn(client.db_path) as conn:
            svc = CampaignService(conn)
            camp = svc.campaign_for_channel(getattr(interaction, "channel_id", None))
            keeper = camp and svc.role_of(camp.id, interaction.user.id) in KEEPER_ROLES
        pointer = "\n" + render("wl_dead", lang).replace("\n", " / ") if keeper else ""
        return specific(keeper)[:2000 - len(pointer)] + pointer
    try:
        if interaction.response.is_done():
            return
        if (not opposed and custom[0] not in ("question", "san.reduce", "san.talent")
                and interaction.type is discord.InteractionType.component and interaction.message is not None):
            try:
                await interaction.response.edit_message(view=None)      # the dead buttons go from the post
            except discord.HTTPException:
                log.warning("Could not take dead buttons off a post")
            else:
                await interaction.followup.send(text(), ephemeral=True, **controls)
                return
        await interaction.response.send_message(text(), ephemeral=True, **controls)
    except discord.HTTPException:
        log.warning("Could not answer a press on a dead post")


def damage_again(db_path: str, user_id: object, roll_id: int, channel_id: object, display_name: str, lang: str):
    """Add the roller's live options alongside any saved questions or unrolled damage."""
    from apps.discord_bot.questions import Offers, Pages
    from apps.discord_bot.roll_views import LuckButtonView
    from cocbot.campaigns.concealed import concealed_campaign
    from cocbot.campaigns.standing import refusal, roll_campaign
    from cocbot.combat_luck import on_a_post
    from cocbot.rolls.push import can_push
    from cocbot.rolls.service import RollService
    with get_conn(db_path) as conn:
        # Keep only questions from the concealed post itself (e.g. a run).
        if concealed_campaign(conn, roll_id) is not None:
            from apps.discord_bot.questions import recover
            from apps.discord_bot.keeper_check import recover_post
            post = recover_post(conn, db_path, user_id, channel_id, roll_id, display_name, lang)
            view, line = recover(db_path, user_id, channel_id, lang, roll=roll_id)
            if not post or not view:
                return post or view, line
            offers = [(post, None), (view, line)]
            try:
                return Offers(offers), line
            except ValueError:
                return Pages(offers, lang), line
    view, line = _stored_controls(db_path, user_id, roll_id, channel_id, display_name, lang)
    with get_conn(db_path) as conn:
        svc = RollService(conn)
        roll = svc._get(roll_id)
        if roll and roll.opposed_of:
            from apps.discord_bot.opposed_views import recover_control
            from apps.discord_bot.roll_views import LuckConfirmView
            # An open menu already offers the exact prices. Keep it alongside any Tick.
            if any(isinstance(getattr(item, "question", None), LuckConfirmView)
                   for item in getattr(view, "children", ())):
                return view, line
            choices = recover_control(conn, db_path, roll, user_id, channel_id, lang)
            if not choices or not view:
                return choices or view, line
            offers = [(view, line), (choices, None)]
            try:
                return Offers(offers), line
            except ValueError:
                return Pages(offers, lang), line
        if (not roll or str(roll.user_id) != str(user_id) or str(roll.channel_id) != str(channel_id)
                or refusal(conn, roll_campaign(roll), roll.investigator_id) or on_a_post(conn, roll)):
            return view, line
        push = can_push(svc, roll) and not getattr(view, "push_button", None)
        luck = svc.luck_status(user_id, roll.id).eligible and not getattr(view, "luck_button", None)
        # A campaign patient is chosen after the roll. There may be no saved
        # question yet, and the roll can still heal after Luck and Push close.
        from apps.discord_bot.pulp_next import HealPickView, PatientPickView, heal_candidates, offer_heal, offer_treat
        from cocbot.pulp.psychoanalysis import as_psy, recorded_patient
        campaign = roll.luck_scope == "campaign" and not roll.private
        menus = [getattr(item, "question", None) for item in getattr(view, "children", ())]
        heal = campaign and offer_heal(conn, roll)
        if heal and any(isinstance(m, HealPickView) for m in menus):
            # An old menu may predate a newly injured patient.
            listed = {iid for m in menus if isinstance(m, HealPickView) for iid in m.people}
            heal = any(inv.id not in listed for inv in heal_candidates(conn, roll))
        treat = (campaign and offer_treat(conn, roll) and recorded_patient(conn, as_psy(roll)) is None
                 and not any(isinstance(m, PatientPickView) and m.what == "treat" for m in menus))
    if not (push or luck or heal or treat):
        return view, line
    choices = LuckButtonView(db_path, roll, display_name, lang, push=push, luck=luck, heal=heal, treat=treat)
    choices.recovery = True
    if view is None:
        return choices, line
    offers = [(view, line), (choices, None)]
    try:
        return Offers(offers), line
    except ValueError:
        return Pages(offers, lang), line


def _stored_controls(db_path, user_id, roll_id, channel_id, display_name, lang):
    """Recover unrolled damage and outstanding rulings in the original channel.
    Only the roller or a campaign Keeper may retrieve the controls."""
    from apps.discord_bot.combat_views import opposed_damage, damage_choices, damage_gate, may_roll_damage
    from apps.discord_bot.roll_views import LuckButtonView
    from cocbot import combat as C
    from cocbot.characters.service import CharacterError
    from cocbot.i18n import localize
    from cocbot.rolls.service import RollService
    from apps.discord_bot.questions import recover
    view, prompt = recover(db_path, user_id, channel_id, lang, roll=roll_id)
    if view:
        return view, prompt
    with get_conn(db_path) as conn:
        roll = RollService(conn)._get(int(roll_id))
        # whoever may press Roll damage on the roll's own post (its roller, a Keeper who rolled
        # it for an absent player: combat_views.may_roll_damage), and the winning side of an opposed roll
        if roll is None or not may_roll_damage(conn, roll, user_id):
            return None, None
        if (not roll.private and roll.channel_id is not None and str(roll.channel_id) == str(channel_id)
                and roll.campaign_id is not None and roll.luck_scope == "campaign"):
            from apps.discord_bot.roll_views import roll_view
            from cocbot.campaigns.standing import refusal
            if not refusal(conn, roll.campaign_id, roll.investigator_id):
                recovered = roll_view(db_path, roll, roll.investigator_name, lang, recovery=True)
                if recovered:
                    if outcome(roll).waiting:
                        return recovered, render("fx17b2_wait", lang, id=roll.id)
                    if not getattr(recovered, "run_buttons", None):
                        return recovered, None
        opposed = roll.opposed_of is not None
        damage = damage_choices(conn, roll, opposed)
        if not damage or C.damage_rolled(conn, roll.id):
            return None, None
        if C.before_picks(conn, roll):
            return None, render("fx15w_old_roll", lang)
        try:                                            # never offered once the press would be refused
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
