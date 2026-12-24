"""Buttons that died with a restart (docs/PULP.md section 7).

A press on a component (or a form submitted) that no live view of this process answers: the bot restarted since the
post was made, or the view's time ran out. The presser is told so privately, in their language, with the commands that
do the same by hand. A shared public post keeps its other decisions.

The engine checks the generation and live view store before calling catch().

recover_roll_controls restores available controls under /rolls roll:<n>, including concealed and opposed checks,
stored questions, Push, Luck, healing, treatment and damage.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Set

import discord

from engine.discord import delivery, replies
from engine.discord.controls import bare
from engine.discord.channels import at_channel
from apps.discord_bot.play.sanity.sanity_loss_views import loss_notice
from apps.discord_bot.keeper.adjust_commands import ADJUST_CONFIRM_PREFIX
from apps.discord_bot.recovery import opposed_recovery, sheet_ids
from apps.discord_bot.posts.questions import Receipt
from cocbot.rolls.outcome import outcome
from engine.storage.connection import get_conn
from engine.text.i18n import label, render
from cocbot.rolls.opposed import can_answer
from cocbot.rolls.service import RollService
from cocbot.campaigns.service import CampaignService
from cocbot.campaigns import questions as store
from cocbot.campaigns.concealed import concealed_campaign
from cocbot.campaigns.sanity_loss import can_enter, is_sanity_roll, roll_of_loss
from cocbot.campaigns.standing import refusal, roll_campaign, may_roll_damage
from cocbot.combat_luck import on_a_post
from cocbot.rolls.push import can_push
from cocbot.pulp.roll_actions import heal_candidates, offer_heal
from cocbot.pulp.psychoanalysis import as_psy, recorded_patient
from cocbot.combat_damage import damage_choices, damage_gate
from cocbot import combat as C
from engine.errors import CharacterError
from engine.table import audience
from engine.text import refusals

log = logging.getLogger("cocbot")

_TASKS: Set[asyncio.Task] = set()


def catch(client, interaction) -> None:
    """Schedule the game reply for an admitted control without a live owner."""
    task = asyncio.get_running_loop().create_task(answer(client, interaction))
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)


async def answer(client, interaction) -> None:
    """The reply with the same net as a live press: an error gets reply_error, and a press that showed nothing gets
    the one note (engine/discord/replies.py::settle). Also for buttons a recovered control puts back."""
    delivery.watch(interaction, control=True)
    try:
        await reply(client, interaction)
    except Exception as error:
        await replies.reply_error(interaction, error, client.db_path)
    else:
        await replies.settle(interaction, "dead control", client.db_path)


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


# The opening without a roll behind it: the same news, without the advice about a roll's result.
PLAIN = {"b16b_dead_restarted": "dead_button_restarted", "b16b_dead_expired": "dead_button_expired"}


def _roll_number(message):
    """Use the roll footer, never a sheet or campaign number. Only a hint, not authorization."""
    for embed in getattr(message, "embeds", ()):
        footer = embed.footer.text or ""
        number = footer.rsplit("#", 1)[-1]
        if number.isdecimal() and any(footer.endswith(render("b16p1_w_roll_no", lang).format(id=number))
                                      for lang in ("en", "zh")):
            return number
    return None


# The Sanity follow-ups whose stored event is a loss, or an insanity naming its loss.
SANITY_FOLLOW_UPS = ("int", "san.bout", "mythos", "san.talent", "san.add")


def _question_roll(conn, q):
    """The roll a stored question belongs to: its own, or for a Sanity follow-up the roll whose loss it follows."""
    if q["roll_id"] is not None:
        return q["roll_id"]
    if q["kind"] in SANITY_FOLLOW_UPS and q["event_id"] and q["campaign_id"] and q["investigator_id"]:
        return roll_of_loss(conn, q["campaign_id"], q["investigator_id"], q["event_id"])
    return None


def _roll_hint(db_path, interaction, custom, question):
    """(the roll number to give the presser, whether a roll is behind the control). The number comes from the post's
    roll footer, a roll: id or the stored question, and is given only for the presser's own roll made in this
    channel: anyone else gets no number (it is only a hint, never authority, and not theirs to see)."""
    number = _roll_number(interaction.message)
    if not number and len(custom) == 3 and custom[0] == "roll" and custom[1].isdecimal():
        number = custom[1]
    with get_conn(db_path) as conn:
        if not number and question is not None:
            found = _question_roll(conn, question)
            number = None if found is None else str(found)
        roll = RollService(conn)._get(int(number)) if number and len(number) <= 18 else None
    if roll is None:
        return None, False
    own = str(roll.user_id) == str(interaction.user.id) and str(roll.channel_id) == str(interaction.channel_id)
    return (number if own else None), True


def _marked(text):
    """Every refusal of an old control is marked once; a receipt or a pointer to the working command is not."""
    if isinstance(text, Receipt) or text.startswith("⚠️"):
        return text
    return "⚠️ " + text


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
            return None, Receipt(render("opposed_weapon_resume", lang, id=roll.id)) if can_answer(svc, roll, user) else closed
        view = opposed_recovery.recover_control(conn, db_path, roll, user, channel, lang,
                                             action=action, message=interaction.message)
        # A replacement may have gone out before anyone pressed the stale invitation.
        if (roll.luck_spent and not roll.opposed_by and roll.opposed_of == roll.id
                and (view or action == "opposed_luck" and roll.user_id == str(user))):
            return view, Receipt(render("opposed_current_roll", lang, id=roll.id, natural=f"{roll.natural:02d}",
                                        effective=f"{roll.effective:02d}"))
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
    if raw.startswith("screen:") and await sheet_ids.answer(client, interaction, raw.split(":")):
        return                                  # an older sheet page, answered by the shared sheet
    message = interaction.message
    component = interaction.type is discord.InteractionType.component and message is not None
    private = getattr(getattr(message, "flags", None), "ephemeral", False)
    items = [child for row in getattr(message, "components", ()) for child in getattr(row, "children", ())]
    pressed = next((item for item in items if bare(getattr(item, "custom_id", None) or "") == raw), None)
    custom = raw.split(":")
    question = None
    if len(custom) == 3 and custom[0] == "question" and custom[1].isdecimal() and len(custom[1]) <= 18:
        with get_conn(client.db_path) as conn:
            question = store.get(conn, int(custom[1]))
    view, line = recover(client.db_path, interaction.user.id, getattr(interaction, "channel_id", None), lang,
                         custom=raw)
    if not view and not line and question is not None:
        # A stored question its presser is not in the audience of: say who can act, never a /rolls hint.
        with get_conn(client.db_path) as conn:
            why_not = store.refusal(conn, question, interaction.user.id, getattr(interaction, "channel_id", None))
        if why_not:
            line = refusals.text(why_not, lang, store.rule_of(question))
    keep_loss = False
    loss_answer = False
    if not view and line and len(custom) == 3 and custom[0] == "question" and custom[1].isdecimal():
        with get_conn(client.db_path) as conn:
            loss_answer = bool(conn.execute(
                "SELECT 1 FROM questions WHERE question_id=? AND (kind='loss' OR "
                "(kind='bout' AND json_type(snapshot,'$.data.loss') IS NOT NULL))", (custom[1],)).fetchone())
    # A free table draw can predate the undo that restores its insanity.
    free_add = (component and not private and len(custom) == 1 and bool(getattr(pressed, "label", None))
                and str(getattr(pressed, "emoji", "")) == "✨")
    if not view and not line and (free_add or custom[0] in ("set.luck", "san.resilient")):
        from apps.discord_bot.recovery.play_control_recovery import recover_table_control
        if await recover_table_control(client.db_path, interaction, custom, lang, free_add=free_add):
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
                    if not audience.is_gm(conn, roll.campaign_id, interaction.user.id):
                        keep_loss = True
                        line = render("rs3_keeper_only", lang)
                    elif pending_bout(conn, roll.id):
                        keep_loss = True
                        line = render("fx18w_keeper", lang)
                    else:
                        line = loss_notice(conn, client.db_path, interaction.user.id, roll.id, lang)
                        loss_answer = bool(line)
        if not number and private and any(
                getattr(pressed, "placeholder", None) == label(code, loc, 150)
                for loc in ("en", "zh", "both") for code in ("b15w_pick_ph", "b15w_list_ph")):
            # Ordinary weapon menus still have random IDs. Offer the existing list of possible contests.
            with get_conn(client.db_path) as conn:
                line = opposed_recovery.open_contests(conn, interaction.channel_id, interaction.user.id, lang)
        number = custom[1] if len(custom) == 2 and custom[0] == "concealed" else None
        if number and number.isdecimal() and len(number) <= 18:
            from apps.discord_bot.keeper.sheet_and_check import recover_post
            with get_conn(client.db_path) as conn:
                view = recover_post(conn, client.db_path, interaction.user.id, interaction.channel_id,
                                    int(number), interaction.user.display_name, lang)
            if view:
                line = render("con1c_recovered", lang) + " " + render("tr3_dead_roll", lang, id=number)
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
            key = "browse_retry" if custom[0] in ("weapon_search", "fight_back") else why
            return "\n".join(filter(None, (render(key, lang), line)))
        if view or line:
            return line or render("con1c_recovered", lang)
        if custom[0] == ADJUST_CONFIRM_PREFIX:
            return render("tr3_adjust_expired", lang)
        number, rolled = _roll_hint(client.db_path, interaction, custom, question)
        # "Keep the original result, don't reroll" only where a roll is behind the control.
        ended = render(why if rolled else PLAIN[why], lang)
        if keeper:
            return ended
        hint = render("tr3_dead_roll", lang, id=number) if number else render("b16b_dead_by_hand", lang)
        return hint + "\n" + ended

    def text() -> str:
        if custom[0] == "screen":
            return line
        if loss_answer:
            return _marked(line)
        with get_conn(client.db_path) as conn:
            svc = CampaignService(conn)
            camp = svc.campaign_for_channel(getattr(interaction, "channel_id", None))
            keeper = camp and audience.is_gm(svc.conn, camp.id, interaction.user.id)
        pointer = "\n" + render("wl_dead", lang).replace("\n", " / ") if keeper else ""
        body = specific(keeper)
        return (body if view else _marked(body)) + pointer
    if interaction.response.is_done():
        return
    # Leave shared public posts untouched. Re-sending their components as a plain View
    # would register callback-less buttons and prevent the next press reaching catch().
    shared = not private and any(bare(getattr(item, "custom_id", None) or "") != raw and not getattr(item, "disabled", False)
                                 for item in items)
    if component and not keep_loss and not shared and not opposed and custom[0] not in ("question", "san.reduce", "san.talent"):
        try:
            await interaction.response.edit_message(view=None)      # the dead buttons go from the post
            delivery.not_an_answer(interaction)                     # the reply below is the answer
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


__all__ = ["catch", "recover_roll_controls", "reply"]
