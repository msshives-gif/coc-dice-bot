"""Buttons that died with a restart (docs/PULP.md section 7).

A press on a component (or a form submitted) that no live view of this process answers: the bot restarted since the
post was made, or the view's time ran out. The presser is told so privately, in their language, with the commands that
do the same by hand. A shared public post keeps its other decisions.

The engine checks the generation and live view store before calling catch().
"""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Set

import discord

from engine.table import shown_ids
from engine.discord import decisions, delivery, menu_reset, recovery, replies
from apps.discord_bot.creation.creation_display import unsaved_entries
from apps.discord_bot.creation.places import LEGACY_STEPS
from engine.discord.controls import bare, on_message
from engine.discord.channels import at_channel
from apps.discord_bot.play.sanity.sanity_loss_views import loss_notice
from apps.discord_bot.keeper.adjust_commands import ADJUST_CONFIRM_PREFIX
from apps.discord_bot.keeper import party_status
from apps.discord_bot.recovery import contest_ids, sheet_ids
from apps.discord_bot.play.rolls.comparisons import RULINGS
from apps.discord_bot.posts.questions import Receipt
from engine.storage.connection import busy, get_conn
from engine.storage.one_tx import one_tx
from engine.text.i18n import label, render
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


def _form_route(message, items, lang):
    """A modal submit has no title. Use the source only for directions, never to load a sheet."""
    captions = {getattr(item, "label", None) for item in items}
    for loc in ("en", "zh", "both"):
        if label("hc_btn_type", loc, 80) in captions:
            return render("hc_reopen", lang)
        if label("nt_btn_condition", loc, 80) in captions:
            return render("nt_manual_mark", lang) + " → " + label("kp_btn_add_condition", lang, 80)
        if label("kp_btn_add_condition", loc, 80) in captions:
            return render("screen_console", lang)
        empty = render("b15a_empty_ask", loc, weapon="{}").split("{}")[-1]
        if empty and (getattr(message, "content", "") or "").endswith(empty):
            return " → ".join(("`/character edit`", label("b1_btn_weapons", lang, 80),
                               label("b15a_btn_sheet_reload", lang, 80)))
    return render("restart_legacy_form", lang)


def _other_reader(interaction):
    """Only a known different reader prevents cleanup of a private card."""
    message = interaction.message
    channel = getattr(message, "channel", None)
    direct = getattr(channel, "type", None) in (discord.ChannelType.private, discord.ChannelType.group)
    if not direct and not replies.on_private_control(interaction):
        return False
    meta = getattr(message, "interaction_metadata", None) or getattr(message, "interaction", None)
    reader = getattr(getattr(meta, "user", None), "id", None)
    if reader is None and direct:
        reader = getattr(getattr(channel, "recipient", None), "id", None)
    return reader is not None and str(reader) != str(interaction.user.id)


async def _clear_dead(interaction, private, items, raw):
    # Leave shared public posts untouched. Re-sending their components as a plain View
    # would register callback-less buttons and prevent the next press reaching catch().
    shared = not private and any(bare(getattr(item, "custom_id", None) or "") != raw and not getattr(item, "disabled", False)
                                 for item in items)
    if not shared and not _other_reader(interaction):
        try:
            await interaction.response.edit_message(view=None)      # the dead buttons go from the post
            delivery.not_an_answer(interaction)                     # the reply below is the answer
        except discord.HTTPException:
            log.warning("Could not take dead buttons off a post")


async def restore_step(it, channel, place):
    await reply(it.client, it, at=place)


async def _legacy_step(it, custom):
    await reply(it.client, it)


def _issued(bot, custom):
    return bool(re.fullmatch(r"screen:[a-z]+:[0-9]{1,20}:[0-9]{1,18}:[^:]*:[a-f0-9]+", custom))


for _step in LEGACY_STEPS:
    recovery.claim(f"screen:{_step}:", "sheet_edit", _issued, _legacy_step)


@at_channel(1, autocomplete=False)
async def reply(client, interaction, *, at=None) -> None:
    try:
        lang = replies.language(client.db_path, interaction)
    except Exception as exc:
        if busy(exc):
            raise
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
    if private and menu_reset.is_menu(interaction) and menu_reset.live_host(interaction) is not None:
        # An obsolete menu ID on a still-live panel. Never clear its replacement.
        return await replies.private(interaction, render("screen_menu_redrawn", lang))
    items = [child for row in getattr(message, "components", ()) for child in getattr(row, "children", ())]
    pressed = next((item for item in items if bare(getattr(item, "custom_id", None) or "") == raw), None)
    custom = raw.split(":")
    if component and private and len(custom) == 6 and custom[:2] == ["screen", "share"]:
        from apps.discord_bot.posts.panels import ctx_for, service
        from apps.discord_bot.sheet.editor import sharing
        from cocbot.characters.models import STATUS_DRAFT
        from engine.errors import CharacterError
        ctx = ctx_for(client.db_path, interaction, lang)
        page, _, viewer = custom[4].partition(".")
        if not viewer or viewer == str(interaction.user.id):
            await _clear_dead(interaction, private, items, raw)
        if custom[2] != str(ctx.channel_id):
            return await replies.refuse(interaction, "wrong_channel")
        if not viewer:
            return await replies.private(interaction, render("share_reopen", lang))
        if viewer != str(interaction.user.id):
            return await replies.refuse(interaction, "not_yours", hidden=True)
        if custom[3].isdecimal() and len(custom[3]) <= 18 and page in ("editor", "review"):
            try:
                with service(ctx) as svc:
                    inv = svc.get(ctx.owner_id, int(custom[3]), include_archived=False)
            except CharacterError:
                return await replies.refuse(interaction, "not_yours", hidden=True)
            if inv.status == STATUS_DRAFT:
                return await sharing(interaction, ctx, inv.id, inv.rev, review=page == "review", recovered=True)
        return await replies.refuse(interaction, "gone")
    if component and len(custom) == 3 and custom[0] == "week":
        from cocbot.campaigns import wounds
        if not await replies.admit(interaction, audience.ACTOR, audience.About(actor=custom[1], private=True)):
            return
        with get_conn(client.db_path) as conn:
            camp = CampaignService(conn).campaign_for_channel(interaction.channel_id)
            latest = wounds.latest_post(conn, camp.id) if camp else None
        code = "s3_rec_newer" if latest and str(latest) != custom[2] else "s3_rec_expired"
        return await replies.private(interaction, render(code, lang))
    if component and pressed and re.fullmatch(r"(?:roll:\d+:)?[0-9a-f]{32}", raw):
        # Older versions saved neither the confirmation nor the draw. A caption can
        # explain how to continue, never authorize a second post or another roll.
        for code, hint in (("s3_btn_rec_again", "s3_rec_expired"), ("fx18z_cast_btn", "cast_expired")):
            if any(getattr(pressed, "label", None) == label(code, loc, 80) for loc in ("en", "zh", "both")):
                return await replies.private(interaction, render(hint, lang))
        from apps.discord_bot.recovery.roll_controls import expired_action
        if recovered := expired_action(client.db_path, interaction, pressed, items, lang):
            line, view = recovered
            await _clear_dead(interaction, private, items, raw)
            return await replies.private(interaction, line, view=view)
    if component and not private and custom[0] in ("screen", "question"):
        if receipt := party_status.finished_receipt(client.db_path, interaction, raw, lang):
            return await replies.private(interaction, receipt, allowed_mentions=discord.AllowedMentions.none())
    if component and private and custom[0] == "weapon" and len(custom) == 4 and on_message(interaction, raw):
        # These buttons died with their view. Only point to work that was actually saved.
        from cocbot.combat import damage_by_key
        _, action, number, opener = custom
        if not await replies.admit(interaction, audience.ACTOR, audience.About(actor=opener, private=True),
                                   client.db_path):
            return
        if action in ("same", "two"):
            with get_conn(client.db_path) as tx:
                saved = damage_by_key(tx, f"shots:{number}")
                shown = shown_ids.shown(tx, saved.roll_id) if saved else None
            if not saved:
                return await replies.private(interaction, render("b15a_targets_closed", lang))
            return await replies.private(interaction, render("tr3_dead_roll", lang, id=shown))
        if action in ("add", "skip") and number.isdecimal():
            with get_conn(client.db_path) as tx:
                shown = shown_ids.shown_many(tx, (int(number),)).get(int(number))
            if not shown:
                return await replies.private(interaction, render("jr_missing", lang))
            return await replies.private(interaction, render("b15a_add_closed", lang, id=shown))
    question = None
    if len(custom) == 3 and custom[0] == "question" and custom[1].isdecimal() and len(custom[1]) <= 18:
        if custom[2].startswith("reopen-") and not await replies.admit(
                interaction, *audience.private_copy(custom[2][7:])):
            return
        with get_conn(client.db_path) as conn:
            question = store.get(conn, int(custom[1]))
            if question and question["kind"] == "receipt" and interaction.type is discord.InteractionType.modal_submit:
                if why_not := store.refusal(conn, question, interaction.user.id, interaction.channel_id):
                    return await replies.refuse(interaction, why_not, audience=store.rule_of(question), hidden=True)
                if question["status"] in ("open", "stale"):
                    from engine.errors import CharacterError
                    try:
                        store.check(conn, question)
                    except CharacterError as error:
                        return await replies.reply_error(interaction, error, client.db_path)
                code = "tg_form_restart" if question["status"] == "open" else "nb_used"
                return await replies.private(interaction, render(code, lang))
            if (private and pressed and question and question["kind"] == "bout"
                    and "table" in (question["snapshot"].get("data") or {})):
                from apps.discord_bot.play.sanity.table_views import stale_bout
                with one_tx(conn) as tx:
                    stale = stale_bout(tx, question["question_id"], interaction.user.id, interaction.channel_id)
                if stale:
                    return await replies.in_place(interaction, replies.error_text(stale, lang, client.db_path))
    if question and question["kind"] == "damage.armour" and interaction.type is discord.InteractionType.modal_submit:
        from apps.discord_bot.play.combat.damage_offers import old_form
        return await old_form(interaction, client.db_path, raw, question)
    if await sheet_ids.old_question(client, interaction, question):
        return
    from apps.discord_bot.recovery.roll_controls import old_offer
    if await old_offer(client.db_path, interaction, raw, pressed, question, lang):
        return
    view, line = recover(client.db_path, interaction.user.id, getattr(interaction, "channel_id", None), lang,
                         custom=raw)
    if (private and pressed and question and question["kind"] == "join.offer"
            and (view or line == render("fxcc_ended", lang))):
        # Restore both destinations when the creation and channel campaigns differ.
        from apps.discord_bot.campaigns.join_views import JoinOfferView
        offers = []
        for item in items:
            other = bare(getattr(item, "custom_id", None) or "")
            if other == raw:
                if view:
                    offers.append(view)
            elif other.startswith("question:"):
                sibling, _ = recover(client.db_path, interaction.user.id, interaction.channel_id, lang, custom=other)
                if isinstance(sibling, JoinOfferView) and sibling.investigator_id == question["investigator_id"]:
                    offers.append(sibling)
        if offers:
            return await offers[0].reopen(interaction, offers, notice=line if not view else None)
    if question and question["kind"] == "sheet.package" and interaction.type is discord.InteractionType.modal_submit:
        fields = decisions.form_values(interaction.data)
        typed = "\n".join(v or "" for v in fields.values())
        if typed.strip():
            line = unsaved_entries(lang, "", typed, host=line or "")
        elif line:
            line += "\n" + render("creation_press_no_save", lang)
    if not view and not line and question is not None:
        # A stored question its presser is not in the audience of: say who can act, never a /rolls hint.
        with get_conn(client.db_path) as conn:
            why_not = store.refusal(conn, question, interaction.user.id, getattr(interaction, "channel_id", None))
        if why_not:
            line = refusals.text(why_not, lang, store.rule_of(question))
        elif question["status"] != "open":
            from apps.discord_bot.recovery.closed_controls import closed
            if outcome := closed(client.db_path, interaction, question, lang):
                view, line = outcome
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
                for code in ("rs3_btn_loss", "tr2_loss_receipt", "san_loss_check") for loc in ("en", "zh", "both"))
        if number and len(number) <= 18 and (loss_button or (not items and len(custom) == 1)):
            with get_conn(client.db_path) as conn:
                key = shown_ids.resolve(conn, number)
                roll = RollService(conn)._get(key) if key else None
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
        if not number and private and contest_ids.unbound_menu(pressed):
            # No old menu's caption is evidence of which weapon was chosen.
            with get_conn(client.db_path) as conn:
                line = contest_ids.open_contests(conn, interaction.channel_id, interaction.user.id, lang)
        number = custom[1] if len(custom) == 2 and custom[0] == "concealed" else None
        if number and number.isdecimal() and len(number) <= 18:
            from apps.discord_bot.keeper.sheet_and_check import recover_post
            with get_conn(client.db_path) as conn:
                view = recover_post(conn, client.db_path, interaction.user.id, interaction.channel_id,
                                    int(number), interaction.user.display_name, lang)
                shown = shown_ids.shown(conn, int(number)) if view else None
            if view:
                line = render("con1c_recovered", lang) + " " + render("tr3_dead_roll", lang, id=shown)
    if view and hasattr(view, "sanity_post_id") and message is not None and not private:
        view.sanity_post = message
    opposed = custom[0] in contest_ids.FAMILY
    if opposed:
        view, line = contest_ids.restore(client.db_path, interaction, custom, lang)
    if view and (opposed or question and question["kind"] in RULINGS):
        if await contest_ids.resume(interaction, raw, view, lang):
            return
    if (view and getattr(view, "original_id", None) and message is not None and not private
            and str(message.id) == str(view.original_id)):
        view.original_post = message
    controls = {"view": view} if view else {}
    if custom[0] == "screen":
        from apps.discord_bot.recovery.screen_recovery import recover as recover_screen
        closed = None
        if (len(custom) == 6 and custom[1] == "arrange" and custom[3].isdecimal() and len(custom[3]) <= 18
                and custom[2] in ("0", str(interaction.channel_id))):
            from apps.discord_bot.creation.arrangement_requests import close_changed
            from apps.discord_bot.posts.panels import ctx_for
            ctx = ctx_for(client.db_path, interaction, lang)
            detail = custom[4]
            if detail.startswith("w"):
                if not detail[1:].isdecimal() or len(detail) > 20 or int(detail[1:]) >= 2**63:
                    return await replies.private(interaction, render("screen_gone", lang))
                closed = await close_changed(interaction, ctx, int(custom[3]), int(detail[1:]))
            else:
                closed = await close_changed(interaction, ctx, int(custom[3]))
        line, controls = recover_screen(client.db_path, interaction, custom, lang,
                                        at=at, form=why == "b16b_dead_form")
        if closed:
            line = closed + "\n" + line
            if private and component and not _other_reader(interaction):
                return await replies.edit_private(interaction, line, clear_embed="embed" not in controls,
                                                  fallback=True, **controls)
        if why == "b16b_dead_form":
            from apps.discord_bot.recovery.screen_recovery import return_entries
            if raw.startswith("screen:award:"):
                if getattr(controls.get("view"), "unsaved", None) is None:
                    return await return_entries(interaction, line, controls)
            elif raw.startswith(("screen:jstep:", "screen:create:")) or custom[1:2] and custom[1] in LEGACY_STEPS:
                return await return_entries(interaction, line, controls)
            else:
                line = render("screen_unsaved", lang) + "\n" + line
    elif why == "b16b_dead_form" and len(custom) == 1 and interaction.data.get("components"):
        from apps.discord_bot.recovery.screen_recovery import return_entries
        return await return_entries(interaction, _form_route(message, items, lang), {})

    def specific(keeper) -> str:
        if opposed and isinstance(line, Receipt):
            return line
        if why == "b16b_dead_form":
            key = "browse_retry" if contest_ids.search_retry(custom[0]) else why
            return "\n".join(filter(None, (render(key, lang), line)))
        if view or line:
            return line or render("con1c_recovered", lang)
        if custom[0] == ADJUST_CONFIRM_PREFIX:
            return render("tr3_adjust_expired", lang)
        if private and pressed and len(custom) == 1:
            # Untagged copies from before sharing and award screens had addresses.
            captions = {getattr(item, "label", None) for item in items}
            for loc in ("en", "zh", "both"):
                if label("build_open", loc, 80) in captions and label("action_cancel", loc, 80) in captions:
                    return render("share_reopen", lang)
                if (getattr(pressed, "label", None) == label("hc_btn_type", loc, 80)
                        or getattr(pressed, "placeholder", None) in
                        (label("hc_ph_pick", loc, 150), label("hc_choose_ph", loc, 150))):
                    return render("hc_reopen", lang)
        number, rolled = roll_hint(client.db_path, interaction, custom, question)
        # "Keep the original result, don't reroll" only where a roll is behind the control.
        ended = render(why if rolled else PLAIN[why], lang)
        if keeper:
            return ended
        if not number:
            if rolled:
                return ended
            if question and question["status"] != "open":
                return render("nb_used" if question["status"] == "answered" else "action_gone", lang)
            return ended + "\n" + render("b16b_dead_by_hand", lang)
        hint = render("tr3_dead_roll", lang, id=number)
        return hint + "\n" + ended

    def text() -> str:
        if question and question["kind"] == "console" and isinstance(line, Receipt):
            return line  # The request has an answer. Don't point the Keeper at waiting questions.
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
    if component and not keep_loss and not opposed and custom[0] not in ("question", "san.reduce", "san.talent"):
        await _clear_dead(interaction, private, items, raw)
    await replies.private(interaction, text(), **controls)


__all__ = ["catch", "reply"]
