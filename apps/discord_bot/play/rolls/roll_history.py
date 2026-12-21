"""Show recent checks and reopen a stored roll with /rolls."""
from __future__ import annotations

import dataclasses
from typing import Optional

import discord
from discord import app_commands

from apps.discord_bot.posts.panels import reply_error
from cocbot.characters.service import CharacterError
from cocbot.preferences import get_language

from apps.discord_bot.play.rolls.check_post import campaign_name, outsider_line
from cocbot.db.connection import get_conn
from cocbot.i18n import render
from cocbot.rolls.service import RollService
from cocbot.ui.roll_text import detail_fields, recent_line
from cocbot.pulp.runs import history_grade
from cocbot.pulp.roll_talents import chain_rows
from cocbot.ui.pulp_text import roll_talent_field
from cocbot.rolls.improvement import opposed_earns
from apps.discord_bot.play.wounds.pulp_psychic import detail_line


def recent_embed(db_path: str, user_id: int, lang: str) -> discord.Embed:
    with get_conn(db_path) as conn:
        rolls = RollService(conn).recent(user_id, limit=10)
        names = {}
        outside = {r.id for r in rolls if outsider_line(conn, r, "", lang) is not None}
        for r in rolls:
            if r.campaign_id and r.campaign_id not in names:
                names[r.campaign_id] = campaign_name(conn, r) or "?"
        grades = {r.id: history_grade(conn, r, lang) for r in rolls}
    rolls = [dataclasses.replace(r, campaign_id=None, rules_version=None) if r.id in outside else r for r in rolls]
    lines = [recent_line(r, lang, names) + grades[r.id] for r in rolls] or [render("rolls_empty", lang)]
    while len("\n".join(lines)) > 4000 and len(lines) > 1:
        lines.pop()
    return discord.Embed(title=render("rolls_title", lang)[:256], description="\n".join(lines),
                         color=discord.Color.blurple())


def detail_embed(db_path: str, user_id: int, roll_id: int, lang: str, *, show_luck=True) -> discord.Embed:
    with get_conn(db_path) as conn:
        svc = RollService(conn)
        roll = svc.get(user_id, roll_id)               # NotFound unless it is the caller's
        events = svc.events(user_id, roll_id)
        status = svc.luck_status(user_id, roll_id)
        if status.eligible and not show_luck:
            status = None
        name = campaign_name(conn, roll)
        if outsider_line(conn, roll, "", lang) is not None:     # shown as the result shows it
            name, roll = None, dataclasses.replace(roll, rules_version=None)
        grade = history_grade(conn, roll, lang)
    e = discord.Embed(title=render("rolls_detail_title", lang, id=roll.id, subject=roll.subject_label)[:256],
                      description=recent_line(roll, lang, {roll.campaign_id: name} if name else None) + grade,
                      color=discord.Color.blurple())
    with get_conn(db_path) as conn:
        talents = roll_talent_field(chain_rows(conn, roll.id), roll, lang)
        side = opposed_earns(conn, roll)                                        # the comparison decides
    for n, v in detail_fields(roll, events, status, lang, name, opposed_earns=side):
        e.add_field(name=n, value=v or "—", inline=False)
    if talents:
        e.add_field(name=render("rt_field", lang)[:256], value=talents[:1024], inline=False)
    cost = detail_line(db_path, roll.id, lang)          # what a psychic power's cost took
    if cost:
        e.add_field(name=render("ps_detail_field", lang)[:256], value=cost[:1024], inline=False)
    return e


def register_rolls(bot, damage_again) -> None:
    tree = bot.tree

    @tree.command(name="rolls", description="Your recent checks (private)")
    @app_commands.describe(roll="Show one roll in detail (its number, e.g. 12)")
    async def rolls(interaction: discord.Interaction, roll: Optional[app_commands.Range[int, 1]] = None) -> None:
        with get_conn(bot.db_path) as conn:
            lang = get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
        view = line = None
        if roll is not None:            # a stored attack's Roll damage, attached again
            view, line = damage_again(bot.db_path, interaction.user.id, roll, getattr(interaction, "channel_id", None),
                                      interaction.user.display_name, lang)
        try:
            embed = (recent_embed(bot.db_path, interaction.user.id, lang) if roll is None
                     else detail_embed(bot.db_path, interaction.user.id, roll, lang,
                                       show_luck=bool(getattr(view, "luck_button", None))))
        except CharacterError as e:
            if view is None and line is None:
                from apps.discord_bot.play.combat.apply_views import finished_damage
                receipt = finished_damage(bot.db_path, interaction.user.id, getattr(interaction, "channel_id", None),
                                          lang, roll=roll)
                if receipt:
                    from apps.discord_bot.play.sanity.sanity_day_views import send_parts
                    await send_parts(interaction.response.send_message, interaction.followup.send, receipt, None,
                                     ephemeral=True)
                    return
                await reply_error(interaction, e)
                return
            from cocbot.i18n import render
            from cocbot.campaigns.service import CampaignService, KEEPER_ROLES
            embed = None
            with get_conn(bot.db_path) as conn:
                subject = conn.execute("SELECT campaign_id FROM rolls WHERE roll_id=?", (roll,)).fetchone()
                keeper = (subject and subject[0] and
                          CampaignService(conn).role_of(subject[0], interaction.user.id) in KEEPER_ROLES)
            code = "fx16a_rolls_keeper" if keeper else "con1c_on_roll"
            line = "\n".join(x for x in (render(code, lang, id=roll), line) if x)
        kwargs = {"embed": embed, "ephemeral": True} if embed is not None else {"ephemeral": True}
        if view is not None:
            kwargs["view"] = view
        if line is not None:
            kwargs["content"] = line
        await interaction.response.send_message(**kwargs)
