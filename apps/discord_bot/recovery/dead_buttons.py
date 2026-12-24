"""Buttons that died with a restart (docs/PULP.md section 7).

A press on a component (or a form submitted) that no live view of this process answers: the bot restarted since the
post was made, or the view's time ran out. The presser is told so privately, in their language, with the commands that
do the same by hand. A shared public post keeps its other decisions.

The engine checks the generation and live view store before calling catch().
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
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.text.i18n import label, render
from cocbot.rolls.opposed import can_answer
from cocbot.rolls.service import RollService
from cocbot.campaigns.service import CampaignService
from cocbot.campaigns import questions as store
from cocbot.campaigns.sanity_loss import is_sanity_roll
from apps.discord_bot.recovery.roll_controls import _roll_number, loss_control, roll_hint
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
                                             action=action, message=interaction.message, bot=getattr(interaction, "client", None))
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
            if (private and pressed and question and question["kind"] == "bout"
                    and "table" in (question["snapshot"].get("data") or {})):
                from apps.discord_bot.play.sanity.table_views import stale_bout
                with one_tx(conn) as tx:
                    stale = stale_bout(tx, question["question_id"], interaction.user.id, interaction.channel_id)
                if stale:
                    return await replies.in_place(interaction, replies.error_text(stale, lang, client.db_path))
    if await sheet_ids.old_question(client, interaction, question):
        return
    from apps.discord_bot.recovery.roll_controls import old_offer
    if await old_offer(client.db_path, interaction, raw, pressed, question, lang):
        return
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
                    view = loss_control(conn, client.db_path, roll, interaction.user.id, interaction.channel_id, lang)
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
        number, rolled = roll_hint(client.db_path, interaction, custom, question)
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


__all__ = ["catch", "reply"]
