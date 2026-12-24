"""Recover opposed checks, Luck and damage from numbered controls."""
from __future__ import annotations

import discord

from apps.discord_bot.play.combat.damage_views import opposed_damage
from apps.discord_bot.play.rolls.opposed_views import ComparisonView, OpposedView
from engine.table import results
from apps.discord_bot.posts.questions import Receipt
from cocbot import combat
from cocbot.campaigns.standing import may_roll_damage, refusal, roll_campaign
from engine.errors import CharacterError
from cocbot.combat_damage import damage_gate
from engine.text.i18n import label, render
from cocbot.rolls.opposed import answered, can_answer
from cocbot.rolls.service import RollService


def open_contests(conn, channel, user, lang):
    """A private weapon menu without a contest number can only suggest rolls to reopen."""
    svc = RollService(conn)
    rows = conn.execute(
        "SELECT roll_id FROM rolls WHERE channel_id=? AND opposed_of=roll_id "
        "AND utc_epoch(created_at) >= utc_epoch(strftime('%Y-%m-%dT%H:%M:%fZ','now','-30 minutes')) ORDER BY roll_id",
        (str(channel),))
    choices = [render("wl_roll", lang, n=row[0]) for row in rows if can_answer(svc, svc._get(row[0]), user)]
    if choices:
        return Receipt(render("opposed_old_weapon", lang, rolls=", ".join(choices)))


def recover_control(conn, db_path, roll, user, channel, lang, *, action=None, message=None, bot=None):
    """Private copy of just the requested action, never the other roller's detail."""
    from apps.discord_bot.play.combat.combat_luck_views import open_luck, recovered_after
    if (not roll or not roll.opposed_of or roll.private or channel is None
            or roll.channel_id != str(channel) or refusal(conn, roll_campaign(roll), roll.investigator_id)):
        return None
    if getattr(getattr(message, "flags", None), "ephemeral", False):
        message = None
    svc = RollService(conn)
    if action == "opposed_damage":
        if not may_roll_damage(conn, roll, user) or combat.damage_rolled(conn, roll.id):
            return None
        out = answered(svc, roll.opposed_of)
        if not out or not out.winner or out.winner.id != roll.id or combat.before_picks(conn, roll):
            return None
        try:
            damage_gate(conn, roll)
        except CharacterError:
            return None
        return opposed_damage(conn, db_path, out, lang)[1]
    first = svc._get(roll.opposed_of)
    post = results.post_id(conn, first.opposed_by or first.id, str(channel))
    live = getattr(bot, "_opposed_posts", {}).get(int(post)) if post else None
    if first.opposed_by and not getattr(live, "side_luck_buttons", None):
        live = None
    if live is not None:
        if action is None and roll.user_id == str(user) and not live.is_finished():
            return None  # Spend from the starter or comparison while its buttons are live.
        if message is None or isinstance(live, OpposedView) and roll.luck_spent:
            message = getattr(live, "message", None) or message
    if action in (None, "against") and can_answer(svc, roll, user):
        view = OpposedView(db_path, roll, f"<@{roll.user_id}>", lang, recovery=True)
        view.original = message
        return view
    if (action not in (None, "opposed_luck") or roll.user_id != str(user) or not roll.investigator_id
            or not svc.luck_status(user, roll.id).eligible):
        return None
    out = answered(svc, roll.opposed_of)
    if out and out.by == "firearm":
        return None
    view = ComparisonView()
    button = discord.ui.Button(label=label("luck_button", lang, 80), emoji="🍀")
    button.custom_id = f"opposed_luck:{roll.id}:{button.custom_id}"
    after = recovered_after(svc, db_path, roll, lang, message)
    if not out:
        after.starter_message = message

    async def spend(interaction):
        await open_luck(interaction, db_path, roll.id, after)

    button.callback = spend
    view.luck_button = button
    view.add_item(button)
    return view
