"""Buttons that died with a restart (docs/PULP.md section 7).

A press on a component (or a form submitted) that no live view of this process answers: the bot restarted since the
post was made, or the view's time ran out. The presser is told so privately, in their language, with the commands that
do the same by hand. A shared public post keeps its other decisions.

How it knows nothing answers: discord.py 2.7.1's ConnectionState.parse_interaction_create hands a component interaction
to its ViewStore (dispatch_view: a dynamic item whose pattern matches, else the item stored under the message's id, else
under no id) and a form to it (dispatch_modal: by custom id), and only then dispatches the "interaction" event, all in one
synchronous call: a view that takes the press has only had its task created, none of its code has run. CocBot.dispatch
calls catch() at that moment and repeats the store's own lookup, so a press the store hands to a live view is never
answered here, even when that view's callback stops the view before its first await. Interaction.response.is_done() is
no help: it stays False while a live callback is still working. The store is private to discord.py (there is no public
lookup of a non-persistent view): every read is guarded, and anything unexpected reads as "cannot tell", which says
nothing, never a crash or a second answer.

recover_roll_controls restores available controls under /rolls roll:<n>, including concealed and opposed checks,
stored questions, Push, Luck, healing, treatment and damage.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Optional, Set

import discord

from apps.discord_bot.posts import replies
from apps.discord_bot.posts.channels import at_channel
from apps.discord_bot.play.sanity.sanity_loss_views import loss_notice
from apps.discord_bot.keeper.adjust_commands import ADJUST_CONFIRM_PREFIX
from apps.discord_bot.recovery import opposed_recovery
from cocbot.rolls.outcome import outcome
from engine.storage.connection import get_conn
from engine.text.i18n import label, render
from cocbot.rolls.opposed import can_answer
from cocbot.rolls.service import RollService
from cocbot.campaigns.membership import KEEPER_ROLES
from cocbot.campaigns.service import CampaignService
from cocbot.campaigns.concealed import concealed_campaign
from cocbot.campaigns.sanity_loss import can_enter, is_sanity_roll
from cocbot.campaigns.standing import refusal, roll_campaign, may_roll_damage
from cocbot.combat_luck import on_a_post
from cocbot.rolls.push import can_push
from cocbot.pulp.roll_actions import heal_candidates, offer_heal
from cocbot.pulp.psychoanalysis import as_psy, recorded_patient
from cocbot.combat_damage import damage_choices, damage_gate
from cocbot import combat as C
from engine.errors import CharacterError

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


def _why(client, interaction) -> str:
    """Which of the three openings: a form, a post made before this process started, or a post whose time ran out."""
    message = interaction.message
    if interaction.type is discord.InteractionType.modal_submit or message is None:
        return "b16b_dead_form"
    started = getattr(client, "started_at", None)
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


def _legacy_id(db_path, interaction, custom, item):
    """Translate only the clicked component of a pre-upgrade post. Normal recovery checks permissions."""
    message, channel = interaction.message, interaction.channel_id
    footer = _roll_number(message)
    langs = ("en", "zh", "both")

    def named(key):
        return any(getattr(item, "label", None) == label(key, loc, 80) for loc in langs)

    if footer and named("ks_btn_post"):
        return f"concealed:{footer}"
    with get_conn(db_path) as conn:
        if named("b16s_btn_talent"):
            row = conn.execute("SELECT event_id FROM questions WHERE message_id=? AND channel_id=? "
                               "AND kind='mythos'", (message.id, str(channel))).fetchone()
            if row:
                return f"san.talent:{row[0]}:0"
        if named("rs3_btn_reduce"):
            row = conn.execute(
                "SELECT r.roll_id, q.event_id FROM questions q JOIN rolls r ON r.channel_id=q.channel_id "
                "AND json_extract(r.sanity_loss_json,'$.event_id')=q.event_id "
                "WHERE q.message_id=? AND q.channel_id=? AND q.kind IN ('int','belief.first','san.bout')",
                (message.id, str(channel))).fetchone()
            if row:
                return f"san.reduce:{row[0]}:{row[1]}"
        action = opposed_recovery.legacy_control(conn, db_path, message, channel, item, footer)
        if action:
            return f"{action[0]}:{action[1]}:{custom}"
    return custom


def _opposed_reply(db_path, interaction, custom, lang):
    closed = render("opposed_closed", lang)
    if len(custom) != 3 or not custom[1].isdecimal() or len(custom[1]) > 18:
        return None, closed
    action, number, _ = custom
    user, channel = interaction.user.id, interaction.channel_id
    with get_conn(db_path) as conn:
        svc = RollService(conn)
        roll = svc._get(int(number))
        if not roll or not roll.opposed_of or roll.private or roll.channel_id != str(channel):
            return None, closed
        if action == "fight_back":
            return None, render("opposed_weapon_resume", lang, id=roll.id) if can_answer(svc, roll, user) else closed
        view = opposed_recovery.recover_control(conn, db_path, roll, user, channel, lang,
                                             action=action, message=interaction.message)
        # A replacement may have gone out before anyone pressed the stale invitation.
        if (roll.luck_spent and not roll.opposed_by and roll.opposed_of == roll.id
                and (view or action == "opposed_luck" and roll.user_id == str(user))):
            return view, render("opposed_current_roll", lang, id=roll.id, natural=f"{roll.natural:02d}",
                                effective=f"{roll.effective:02d}")
        return view, None if view else closed


@at_channel(1, autocomplete=False)
async def reply(client, interaction) -> None:
    try:
        lang = replies.language(client.db_path, interaction)
    except Exception:  # The restart hint can still go out in English.
        log.exception("Could not read the presser's language")
        lang = "en"
    why = _why(client, interaction)
    from apps.discord_bot.recovery.question_recovery import recover
    raw = str((interaction.data or {}).get("custom_id", ""))
    message = interaction.message
    component = interaction.type is discord.InteractionType.component and message is not None
    private = getattr(getattr(message, "flags", None), "ephemeral", False)
    items = [child for row in getattr(message, "components", ()) for child in getattr(row, "children", ())]
    pressed = next((item for item in items if getattr(item, "custom_id", None) == raw), None)
    key = _legacy_id(client.db_path, interaction, raw, pressed) if component and ":" not in raw and pressed else raw
    custom = key.split(":")
    view, line = recover(client.db_path, interaction.user.id, getattr(interaction, "channel_id", None), lang,
                         custom=key)
    pressed_id = raw.split(":")
    keep_loss = False
    loss_answer = False
    if not view and line and len(custom) == 3 and custom[0] == "question" and custom[1].isdecimal():
        with get_conn(client.db_path) as conn:
            loss_answer = bool(conn.execute(
                "SELECT 1 FROM questions WHERE question_id=? AND (kind='loss' OR "
                "(kind='bout' AND json_type(snapshot,'$.data.loss') IS NOT NULL))", (custom[1],)).fetchone())
    if not view and not line and (pressed_id[0] in ("set.luck", "san.resilient") or len(pressed_id) == 1):
        from apps.discord_bot.recovery.play_control_recovery import recover_table_control
        if await recover_table_control(client.db_path, interaction, pressed_id, lang):
            return
    if (not view and not line and interaction.type is discord.InteractionType.component
            and (len(custom) == 1 or custom[0] == "concealed")):
        # Sanity loss has no stored question until someone opens its form.
        number = _roll_number(message)
        loss_button = pressed and any(
                getattr(pressed, "label", None) == label(code, loc, 80)
                for code in ("rs3_btn_loss", "tr2_loss_receipt") for loc in ("en", "zh", "both"))
        if number and len(number) <= 18 and (loss_button or (not items and len(custom) == 1)):
            with get_conn(client.db_path) as conn:
                roll = RollService(conn)._get(int(number))
                if loss_button:
                    view = _loss_control(conn, client.db_path, roll, interaction.user.id, interaction.channel_id, lang)
                if not view and is_sanity_roll(roll) and roll.channel_id == str(interaction.channel_id):
                    from cocbot.campaigns.sanity_loss import pending_bout
                    if CampaignService(conn).role_of(roll.campaign_id, interaction.user.id) not in KEEPER_ROLES:
                        keep_loss = True
                        line = render("rs3_keeper_only", lang)
                    elif pending_bout(conn, roll.id):
                        keep_loss = True
                        line = render("fx18w_keeper", lang)
                    else:
                        line = loss_notice(conn, client.db_path, interaction.user.id, roll.id, lang)
                        loss_answer = bool(line)
        # Checks sent before Post it had a stable id still have a numbered footer.
        number = custom[1] if len(custom) == 2 and custom[0] == "concealed" else None
        if number and number.isdecimal() and len(number) <= 18:
            from apps.discord_bot.keeper.sheet_and_check import recover_post
            with get_conn(client.db_path) as conn:
                view = recover_post(conn, client.db_path, interaction.user.id, interaction.channel_id,
                                    int(number), interaction.user.display_name, lang)
            if view:
                line = render("con1c_recovered", lang) + " " + render("tr3_dead_roll", lang, id=number)
        elif not _roll_number(message):
            from apps.discord_bot.recovery.screen_recovery import legacy_hint
            line = legacy_hint(interaction.message, lang)
            if not private and str(getattr(pressed, "emoji", "")) == "💥" and getattr(message, "content", None):
                with get_conn(client.db_path) as conn:
                    line = opposed_recovery.legacy_damage_hint(conn, client.db_path, message, interaction.channel_id,
                                                           interaction.user.id, lang, pressed)
            if private and any(getattr(pressed, "placeholder", None) == label(code, loc, 150)
                               for loc in ("en", "zh", "both") for code in ("b15w_pick_ph", "b15w_list_ph")):
                with get_conn(client.db_path) as conn:
                    line = opposed_recovery.legacy_weapon_hint(conn, interaction.channel_id, interaction.user.id, lang)
    if view and hasattr(view, "sanity_post_id") and message is not None and not private:
        view.sanity_post = message
    opposed = custom[0] in ("against", "opposed_luck", "opposed_damage", "fight_back")
    if opposed:
        view, line = _opposed_reply(client.db_path, interaction, custom, lang)
    if (view and getattr(view, "original_id", None) and message is not None and not private
            and str(message.id) == str(view.original_id)):
        view.original_post = message
    controls = {"view": view} if view else {}
    if custom[0] == "screen":
        from apps.discord_bot.recovery.screen_recovery import recover as recover_screen
        line, controls = recover_screen(client.db_path, interaction, custom, lang)
        if why == "b16b_dead_form":
            line = render("screen_unsaved", lang) + "\n" + line

    def specific(keeper) -> str:
        if why == "b16b_dead_form":
            return "\n".join(filter(None, (render(why, lang), line)))
        if view or line:
            return line or render("con1c_recovered", lang)
        if custom[0] == ADJUST_CONFIRM_PREFIX:
            return render("tr3_adjust_expired", lang)
        if keeper:
            return render(why, lang)
        number = _roll_number(interaction.message)
        if not number and len(custom) == 3 and custom[0] == "roll" and custom[1].isdecimal():
            number = custom[1]
        hint = render("tr3_dead_roll", lang, id=number) if number else render("b16b_dead_by_hand", lang)
        return hint + "\n" + render(why, lang)

    def text() -> str:
        if custom[0] == "screen" or loss_answer:
            return line
        with get_conn(client.db_path) as conn:
            svc = CampaignService(conn)
            camp = svc.campaign_for_channel(getattr(interaction, "channel_id", None))
            keeper = camp and svc.role_of(camp.id, interaction.user.id) in KEEPER_ROLES
        pointer = "\n" + render("wl_dead", lang).replace("\n", " / ") if keeper else ""
        return specific(keeper) + pointer
    if interaction.response.is_done():
        return
    # Leave shared public posts untouched. Re-sending their components as a plain View
    # would register callback-less buttons and prevent the next press reaching catch().
    shared = not private and any(getattr(item, "custom_id", None) != raw and not getattr(item, "disabled", False)
                                 for item in items)
    if component and not keep_loss and not shared and not opposed and custom[0] not in ("question", "san.reduce", "san.talent"):
        try:
            await interaction.response.edit_message(view=None)      # the dead buttons go from the post
        except discord.HTTPException:
            log.warning("Could not take dead buttons off a post")
    await replies.private(interaction, text(), **controls)


def recover_roll_controls(db_path: str, user_id: object, roll_id: int, channel_id: object, display_name: str, lang: str):
    """Add the roller's live options alongside any saved questions or unrolled damage."""
    from apps.discord_bot.recovery.question_recovery import Offers, Pages
    from apps.discord_bot.play.rolls.roll_views import RollActionsView
    with get_conn(db_path) as conn:
        # Keep only questions from the concealed post itself (e.g. a run).
        if concealed_campaign(conn, roll_id) is not None:
            from apps.discord_bot.recovery.question_recovery import recover
            from apps.discord_bot.keeper.sheet_and_check import recover_post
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
            from apps.discord_bot.recovery.opposed_recovery import recover_control
            from apps.discord_bot.play.rolls.luck_views import LuckConfirmView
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
        from apps.discord_bot.play.wounds.heal_views import HealPickView
        from apps.discord_bot.play.sanity.psychoanalysis_views import PatientPickView, offer_treat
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
    choices = RollActionsView(db_path, roll, display_name, lang, push=push, luck=luck, heal=heal, treat=treat)
    choices.recovery = True
    if view is None:
        return choices, line
    offers = [(view, line), (choices, None)]
    try:
        return Offers(offers), line
    except ValueError:
        return Pages(offers, lang), line


def _loss_control(conn, db_path, roll, user, channel, lang):
    from apps.discord_bot.play.rolls.roll_views import RollActionsView
    if is_sanity_roll(roll) and roll.channel_id == str(channel) and can_enter(conn, user, roll.id):
        view = RollActionsView(db_path, roll, roll.investigator_name, lang, luck=False, sanity=True)
        view.recovery = True
        return view


def _stored_controls(db_path, user_id, roll_id, channel_id, display_name, lang):
    """Recover unrolled damage and outstanding rulings in the original channel.
    Only the roller or a campaign Keeper may retrieve the controls."""
    from apps.discord_bot.play.combat.damage_views import opposed_damage
    from apps.discord_bot.play.rolls.roll_views import RollActionsView
    from apps.discord_bot.recovery.question_recovery import recover
    view, prompt = recover(db_path, user_id, channel_id, lang, roll=roll_id)
    if view:
        return view, prompt
    with get_conn(db_path) as conn:
        roll = RollService(conn)._get(int(roll_id))
        if is_sanity_roll(roll):
            return _loss_control(conn, db_path, roll, user_id, channel_id, lang), None
        # whoever may press Roll damage on the roll's own post (its roller, a Keeper who rolled
        # it for an absent player: cocbot.campaigns.standing.may_roll_damage), and the winning side of an opposed roll
        if roll is None or not may_roll_damage(conn, roll, user_id):
            return None, None
        if (not roll.private and roll.channel_id is not None and str(roll.channel_id) == str(channel_id)
                and roll.campaign_id is not None and roll.luck_scope == "campaign"):
            from apps.discord_bot.play.rolls.roll_views import roll_view
            if not refusal(conn, roll.campaign_id, roll.investigator_id):
                recovered = roll_view(db_path, roll, roll.investigator_name, lang, recovery=True)
                if recovered:
                    if outcome(roll).waiting:
                        return recovered, render("fx17b2_wait", lang, id=roll.id)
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
            return None, replies.error_text(e, lang, db_path)
        if roll.channel_id is None or str(roll.channel_id) != str(channel_id):
            return None, render("b16b_rolls_damage_elsewhere", lang, id=roll.id)
        if opposed:
            from cocbot.rolls.opposed import answered
            out = answered(RollService(conn), roll.opposed_of)
            if out is None or out.winner is None or out.winner.id != roll.id:
                return None, None
            line, view = opposed_damage(conn, db_path, out, lang)
            return view, line
    return RollActionsView(db_path, roll, display_name, lang, luck=False, damage=damage), None


__all__ = ["answered", "catch", "recover_roll_controls", "reply"]
