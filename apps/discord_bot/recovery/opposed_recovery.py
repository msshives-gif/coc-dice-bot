"""Recover opposed checks, Luck and damage from current and pre-upgrade posts."""
from __future__ import annotations

import re
from datetime import timedelta

import discord

from apps.discord_bot.play.combat.damage_views import opposed_damage
from apps.discord_bot.play.rolls.opposed_views import ComparisonView, OpposedView
from apps.discord_bot.play.rolls.roll_views import public_rolls
from cocbot import combat
from cocbot.campaigns.standing import may_roll_damage, refusal, roll_campaign
from cocbot.characters.service import CharacterError
from cocbot.combat_damage import damage_gate
from cocbot.i18n import label, render
from cocbot.rolls.opposed import answered, can_answer
from cocbot.rolls.service import RollService


def legacy_weapon_hint(conn, channel, user, lang):
    """An old weapon select doesn't say whether it was a reply. List open contests as possibilities only."""
    svc = RollService(conn)
    rows = conn.execute(
        "SELECT roll_id FROM rolls WHERE channel_id=? AND opposed_of=roll_id "
        "AND utc_epoch(created_at) >= utc_epoch(strftime('%Y-%m-%dT%H:%M:%fZ','now','-30 minutes')) ORDER BY roll_id",
        (str(channel),))
    choices = [render("wl_roll", lang, n=row[0]) for row in rows if can_answer(svc, svc._get(row[0]), user)]
    if choices:
        return render("opposed_old_weapon", lang, rolls=", ".join(choices))


def legacy_damage_hint(conn, db_path, message, channel, user, lang, item):
    """A separate damage follow-up predates roll IDs. Suggest matching rolls, never guess which one to roll."""
    # Only a comparison with a Tick sent damage separately, on the same 15-minute interaction token.
    earliest = discord.utils.snowflake_time(message.id) - timedelta(minutes=15)
    rows = conn.execute(
        "SELECT DISTINCT r.opposed_of FROM questions q JOIN rolls r ON r.roll_id=q.roll_id "
        "WHERE q.kind='tick' AND q.channel_id=? AND r.opposed_of IS NOT NULL "
        "AND CAST(q.message_id AS INTEGER) BETWEEN ? AND ?",
        (str(channel), discord.utils.time_snowflake(earliest), message.id - 1))
    choices = []
    for row in rows:
        out = answered(RollService(conn), row[0])
        if not out or not out.winner or out.winner.private or out.winner.channel_id != str(channel):
            continue
        for loc in ("en", "zh", "both"):
            note, view = opposed_damage(conn, db_path, out, loc)
            if view and note == message.content and view.damage_buttons[0].label == item.label:
                if recover_control(conn, db_path, out.winner, user, channel, lang, action="opposed_damage"):
                    choices.append(render("wl_roll", lang, n=out.winner.id))
                break
    if choices:
        return render("opposed_damage_resume", lang, rolls=", ".join(choices))


def legacy_control(conn, db_path, message, channel, item, footer):
    """Old IDs identify a component only on this post. Match its actual label, never infer it from the presser."""
    text = getattr(item, "label", None)
    if not text or getattr(getattr(message, "flags", None), "ephemeral", False):
        return None
    languages = ("en", "zh", "both")
    if footer:
        if len(footer) > 18 or not conn.execute(
                "SELECT 1 FROM rolls WHERE roll_id=? AND opposed_of=roll_id AND channel_id=?",
                (int(footer), str(channel))).fetchone():
            return None
        for action, code in (("against", "po_button"), ("opposed_luck", "luck_button")):
            if any(text == label(code, lang, 80) for lang in languages):
                return action, footer
        return None
    # A comparison with neither a tick nor a ruling has only its printed roll numbers.
    row = conn.execute(
        "SELECT r.opposed_of FROM questions q JOIN rolls r ON r.roll_id=q.roll_id "
        "WHERE q.message_id=? AND q.channel_id=? AND q.kind IN ('tick','swap','defence') "
        "AND r.opposed_of IS NOT NULL LIMIT 1", (message.id, str(channel))).fetchone()
    first = row[0] if row else None
    second = None
    if not first:
        for line in (getattr(message, "content", "") or "").splitlines():
            ids = re.findall(r"#([0-9]{1,18})", line)
            if len(ids) == 2 and any(line == render("po_header", loc, a=ids[0], b=ids[1]) for loc in languages):
                first, second = map(int, ids)
                break
    out = answered(RollService(conn), first) if first else None
    if not out or out.first.channel_id != str(channel) or (second and out.second.id != second):
        return None
    sides = [r for r in (out.first, out.second) if any(
        text == label("b15l_btn_side_luck", loc, 80, name=r.investigator_name or "?") for loc in languages)]
    if len(sides) == 1:
        return "opposed_luck", str(sides[0].id)
    if len(sides) == 2:
        # Equal names: side_buttons added the starter's button first when both were eligible.
        matching = [b for row in message.components for b in row.children if getattr(b, "label", None) == text]
        if len(matching) == 2:
            return "opposed_luck", str(sides[matching.index(item)].id)
    if out.winner and str(getattr(item, "emoji", "")) == "💥":
        for loc in languages:
            _, damage = opposed_damage(conn, db_path, out, loc)
            if damage and text == damage.damage_buttons[0].label:
                return "opposed_damage", str(out.winner.id)
    return None


def recover_control(conn, db_path, roll, user, channel, lang, *, action=None, message=None):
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
    live = public_rolls.get(("opposed", db_path, roll.opposed_of))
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
