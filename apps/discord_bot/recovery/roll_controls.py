"""Adapt old roll addresses and host the controls on the viewer's private result."""
from __future__ import annotations

from engine.discord import replies
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.text.i18n import render
from cocbot.campaigns.concealed import concealed_campaign
from cocbot.campaigns.sanity_loss import can_enter, is_sanity_roll
from cocbot.campaigns.standing import may_roll_damage
from cocbot.rolls import history
from cocbot.rolls.outcome import outcome
from cocbot.rolls.service import RollService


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


def _roll_number(message):
    """Use the roll footer, never a sheet or campaign number. Only a hint, not authorization."""
    for embed in getattr(message, "embeds", ()):
        footer = embed.footer.text or ""
        number = footer.rsplit("#", 1)[-1]
        if number.isdecimal() and any(footer.endswith(render("b16p1_w_roll_no", lang).format(id=number))
                                      for lang in ("en", "zh")):
            return number
    return None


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
    if getattr(view, "push_button", None):
        options["push"] = False
    if getattr(view, "luck_button", None):
        options["luck"] = False
    if any(isinstance(m, PatientPickView) and m.what == "treat" for m in menus):
        options["treat"] = False
    if not any(options.values()):
        return view, line
    choices = RollActionsView(db_path, roll, display_name, lang, **options)
    choices.recovery = True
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
