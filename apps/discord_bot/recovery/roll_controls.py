"""Adapt old roll addresses and host the controls on the viewer's private result."""
from __future__ import annotations

import re
import discord

from engine.discord import action_groups, announcer, decisions, replies
from engine.table.confirmation import OfferButton
from engine.table.records import About
from engine.text import limits
from engine.text.i18n import label
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.text.i18n import render
from cocbot.campaigns.concealed import concealed_campaign
from cocbot.campaigns.sanity_loss import can_enter, is_sanity_roll
from cocbot.campaigns.standing import may_roll_damage
from cocbot.rolls import history
from cocbot.rolls.outcome import outcome
from cocbot.rolls.service import RollService
from apps.discord_bot.play.rolls.roll_actions import roll_number as _roll_number


def project(bot, interaction, number, lang):
    path, user = bot.db_path, interaction.user.id
    channel = getattr(interaction, "channel_id", None)
    if number is None:
        return history.recent(path, user, lang, channel), None, None
    view, line = recover_roll_controls(bot, user, number, channel, interaction.user.display_name, lang)
    display, line, damage = history.projection(path, user, channel, number, lang, controls=view is not None,
                                              line=line, show_luck=bool(getattr(view, "luck_button", None)))
    if damage:
        from apps.discord_bot.play.combat.damage_text import damage_text
        line = damage_text(damage, lang, luck=False, db_path=path)
    return display, line, view


def roll_hint(db_path, interaction, custom, question):
    """(the roll number to give the presser, whether a roll is behind the control). The number comes from the post's
    roll footer, a roll: id or the stored question, and is given only for the presser's own roll made in this
    channel: anyone else gets no number (it is only a hint, never authority, and not theirs to see)."""
    number = _roll_number(interaction.message)
    if not number and len(custom) == 3 and custom[0] == "roll" and custom[1].isdecimal():
        number = custom[1]
    with get_conn(db_path) as conn:
        return history.hint(conn, interaction.user.id, interaction.channel_id, number, question)


def _join(offers, lang):
    from apps.discord_bot.recovery.question_recovery import Offers, Pages
    try:
        return Offers(offers)
    except ValueError:
        return Pages(offers, lang)


def recover_roll_controls(bot, user_id: object, roll_id: int, channel_id: object, display_name: str, lang: str):
    """Add the roller's live options alongside any saved questions or unrolled damage."""
    db_path = bot.db_path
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
            return _join(offers, lang), line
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
            choices = recover_control(conn, db_path, roll, user_id, channel_id, lang, bot=bot)
            if not choices or not view:
                return choices or view, line
            offers = [(view, line), (choices, None)]
            return _join(offers, lang), line
        from apps.discord_bot.play.wounds.heal_views import HealPickView
        from apps.discord_bot.play.sanity.psychoanalysis_views import PatientPickView
        menus = [getattr(item, "question", None) for item in getattr(view, "children", ())]
        picks = [m for m in menus if isinstance(m, HealPickView)]
        listed = {iid for m in picks for iid in m.people} if picks else None
        options = history.options(conn, roll, user_id, channel_id, listed)
        if options.get("push"):
            from apps.discord_bot.play.rolls.offer_posts import choices as quoted
            options["push"] = quoted(conn, roll, detail=True).get("push")
    if getattr(view, "push_button", None):
        options["push"] = False
    if getattr(view, "luck_button", None):
        options["luck"] = False
    if any(isinstance(m, PatientPickView) and m.what == "treat" for m in menus):
        options["treat"] = False
    if not any(options.values()):
        return view, line
    choices = RollActionsView(db_path, roll, display_name, lang, recovery=True, **options)
    if view is None:
        return choices, line
    return _join([(view, line), (choices, None)], lang), line


def loss_control(conn, db_path, roll, user, channel, lang):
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
            return loss_control(conn, db_path, roll, user_id, channel_id, lang), None
        # whoever may press Roll damage on the roll's own post (its roller, a Keeper who rolled
        # it for an absent player: cocbot.campaigns.standing.may_roll_damage), and the winning side of an opposed roll
        if roll is None or not may_roll_damage(conn, roll, user_id):
            return None, None
        if history.campaign_post(conn, roll, channel_id):
            from apps.discord_bot.play.rolls.roll_views import roll_view
            recovered = roll_view(db_path, roll, roll.investigator_name, lang, recovery=True)
            if recovered:
                return recovered, render("fx17b2_wait", lang, id=roll.id) if outcome(roll).waiting else None
        try:
            damage, out, line = history.pending_damage(conn, roll, channel_id, lang)
        except CharacterError as error:
            return None, replies.error_text(error, lang, db_path)
        if out:
            line, view = opposed_damage(conn, db_path, out, lang)
            return view, line
    if damage:
        return RollActionsView(db_path, roll, display_name, lang, luck=False, damage=damage), None
    return None, line


def resume_push(path, question, data):
    async def resume(it):
        await _press(path, it, question["roll_id"], "push", replies.language(path, it),
                     line=data["line"], encoded=data.get("offer"), request_id=data["request"],
                     private_origin=data.get("private_origin", False))
    return resume


async def old_offer(path, it, raw, item, question, lang):
    """Pre-group check controls. Neither the caption nor the address grants authority."""
    modal = it.type is discord.InteractionType.modal_submit
    if not modal and (it.data or {}).get("component_type") != 2:
        return False
    if question and not modal and question["kind"] == "psychic.hit":
        from apps.discord_bot.play.rolls.push_delivery import settled_hit
        return await settled_hit(path, it, question["question_id"])
    if question and question["kind"] in ("push", "tick"):
        key, number = question["kind"], question["roll_id"]
        with get_conn(path) as tx:
            roll = RollService(tx)._get(number)
        if not roll or roll.opposed_of or key == "tick" and modal:
            return False
        if question["status"] != "open" or question["snapshot"]["data"]["version"] != roll.state_version:
            from cocbot.campaigns import questions
            from engine.errors import InvalidState
            from engine.text.i18n import Msg
            try:
                with get_conn(path) as tx, questions.answering(
                        tx, question["question_id"], it.user.id, it.channel_id, key,
                        public=not (modal or replies.on_private_control(it))):
                    raise InvalidState(Msg("roll_changed"))
            except CharacterError as error:
                await replies.reply_error(it, error, path)
            return True
        line = None
        if modal:
            values = list(decisions._typed(it.data).values())
            if len(values) != 1 or values[0] is None:
                await replies.private(it, render("action_again", lang))
                return True
            line = values[0]
        await announcer.run(it, _press, path, it, number, key, lang, line=line, question=question, control=True)
        return True
    if (modal or not item or not re.fullmatch(r"(?:roll:[0-9]{1,18}:)?[0-9a-f]{32}", raw)
            or getattr(item, "label", None) not in {label("push_button", language, limits.BUTTON_LABEL)
                                                   for language in ("en", "zh", "both")}):
        return False
    number = _roll_number(it.message)
    if not number and raw.startswith("roll:"):
        number = raw.split(":")[1]
    if not number:
        for embed in it.message.embeds:
            match = re.match(r"🎲 (?:Roll|检定) #([0-9]{1,18}) — ", embed.title or "")
            if match:
                number = match[1]
                break
    if not number or len(number) > 18:
        return False
    await announcer.run(it, _press, path, it, int(number), "push", lang, control=True)
    return True


async def _press(path, it, number, key, lang, *, line=None, question=None, encoded=None, request_id=None, private_origin=False):
    from apps.discord_bot.play.rolls.offer_posts import choices
    from apps.discord_bot.play.rolls.roll_views import RollActionsView
    from apps.discord_bot.posts.questions import Decision
    with get_conn(path) as tx:
        roll = RollService(tx)._get(number)
        offer = choices(tx, roll).get(key) if roll else None
    if not roll:
        return await replies.refuse(it, "gone", path)
    if not offer:
        # A withdrawn offer can explain the old press, never grant it.
        from apps.discord_bot.play.rolls.offer_posts import CheckPost
        from types import SimpleNamespace
        from engine.table import results
        from engine.table.records import Outcome
        with get_conn(path) as tx:
            subject, _ = results.test_subject(tx, number)
        host = CheckPost(SimpleNamespace(db_path=path), SimpleNamespace(key=key), roll, lang)
        if await host.admit(it, subject, line is not None):
            await host.refused(it, Outcome("refused", why="out_of_date"))
        return
    parent = RollActionsView(path, roll, it.user.display_name, lang, luck=False)
    parent.private_origin = private_origin
    if question:
        prior = parent.prior = Decision()
        prior.question_db, prior.question_id = path, question["question_id"]
    shown = encoded or OfferButton.shown(About("test", number), offer).encode()
    custom = action_groups.PREFIX + ("p:" if roll.private else "c:") + shown
    return await action_groups.press(it, custom, parent=parent, line=line, request_id=request_id)
