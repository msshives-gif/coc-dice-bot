from __future__ import annotations

import dataclasses

import discord

from apps.discord_bot.roll_views import campaign_name, outsider_line
from cocbot.db.connection import get_conn
from cocbot.i18n import render
from cocbot.rolls.service import RollService
from cocbot.ui.roll_text import detail_fields, recent_line


def recent_embed(db_path: str, user_id: int, lang: str) -> discord.Embed:
    with get_conn(db_path) as conn:
        rolls = RollService(conn).recent(user_id, limit=10)
        names = {}
        outside = {r.id for r in rolls if outsider_line(conn, r, "", lang) is not None}
        for r in rolls:
            if r.campaign_id and r.campaign_id not in names:
                names[r.campaign_id] = campaign_name(conn, r) or "?"
        from cocbot.pulp.runs import history_grade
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
        from cocbot.pulp.runs import history_grade
        grade = history_grade(conn, roll, lang)
    e = discord.Embed(title=render("rolls_detail_title", lang, id=roll.id, subject=roll.subject_label)[:256],
                      description=recent_line(roll, lang, {roll.campaign_id: name} if name else None) + grade,
                      color=discord.Color.blurple())
    from cocbot.pulp.roll_talents import chain_rows
    from cocbot.ui.pulp_text import roll_talent_field
    from cocbot.rolls.improvement import opposed_earns
    with get_conn(db_path) as conn:
        talents = roll_talent_field(chain_rows(conn, roll.id), roll, lang)
        side = opposed_earns(conn, roll)                                        # the comparison decides
    for n, v in detail_fields(roll, events, status, lang, name, opposed_earns=side):
        e.add_field(name=n, value=v or "—", inline=False)
    if talents:
        e.add_field(name=render("rt_field", lang)[:256], value=talents[:1024], inline=False)
    from apps.discord_bot.pulp_psychic import detail_line
    cost = detail_line(db_path, roll.id, lang)          # what a psychic power's cost took
    if cost:
        e.add_field(name=render("ps_detail_field", lang)[:256], value=cost[:1024], inline=False)
    return e
