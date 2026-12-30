"""Selections for checks involving another sheet."""
import time

from discord import app_commands

from engine.discord import contests, replies, roll_access, rolls, sheet_command as entry
from engine.discord.channels import at_channel
from engine.storage.connection import get_conn
from engine.text.i18n import render
from apps.eote_bot import combat
from eotebot import cards, checks, dice, fear
from eotebot.campaigns import Roster, check_table
from eotebot.content import content


def participants(it, *, helpers=False):
    with get_conn(it.client.db_path) as tx:
        table = check_table(tx, it.channel_id, it.user.id)
        cid = table.get("cid")
        roster = Roster(tx)
        current = getattr(it.namespace, "sheet", None)
        if not cid and helpers:
            return [(n, name) for n, name in tx.execute(
                "SELECT character_id, name FROM live_characters JOIN eote_sheets USING(character_id) "
                "WHERE owner=? AND finished=1 AND variant='eote' ORDER BY character_id", (str(it.user.id),)) if n != current]
        if not table.get("role"):
            return []
        return [(p.character_id, roster.sheet_name(p.character_id))
                for p in roster.active_participants(cid) if p.character_id != (current or table["sheet"])]


@at_channel(0)
async def helpers(it, current: str):
    return entry.sheet_choices(participants(it, helpers=True), current)


def choices(it, current, *, secret=False):
    rows = participants(it)
    items = []
    words = current.casefold().split()

    def add(label, value):
        if all(w in f"{label} {value}".casefold() for w in words):
            items.append(app_commands.Choice(name=label[:100], value=value))

    with get_conn(it.client.db_path) as tx:
        table = check_table(tx, it.channel_id, it.user.id)
        others = cards.listed(tx, table["cid"], acting=True) if table.get("role") in ("gm", "assistant") else []
        others = [(n, name) for n, name in others if n != getattr(it.namespace, "sheet", None)]
    data = content()
    subject = checks.skill_key(getattr(it.namespace, "subject", None))
    preferred = data.social.get(subject, ())

    def skill_for(n, name, key):
        add(f'{name[:40]} #{n} · {data.skills[key]["label"]}', f"#{n} · {key}")

    for n, name in rows + others:
        for key in preferred:
            skill_for(n, name, key)
    if not secret:
        add(render("match_any"), "competitive")
        for n, name in rows:
            add(render("match_choice", n=n, name=name), f"competitive #{n}")
    for key in data.skills:
        if key in preferred:
            continue
        for n, name in rows + others:
            skill_for(n, name, key)
            if len(items) >= 25:
                return items[:25]
    return items[:25]


async def levels(it, current: str):
    words = current.casefold().split()
    items = []
    for key, level in content().difficulties.items():
        label = dice.level_label(level)
        if all(word in f"{label} {key}".casefold() for word in words):
            items.append(app_commands.Choice(name=label, value=key))
    return items[:25]


def fear_skills(it, current):
    level = content().difficulties.get(checks.level_key(getattr(it.namespace, "difficulty", None)))
    if level and "fear" in level:
        return [app_commands.Choice(name=label, value=key) for key, label in fear.skills().items()
                if current.casefold() in f"{label} {key}".casefold()]


@at_channel(0)
async def against_choices(it, current: str):
    return choices(it, current)


@at_channel(0)
async def invitations(it, current: str):
    return contests.suggestions(it, current, int(time.time()), named=True)


async def selection(it, against, difficulty, pool, target, helper, *, secret=False):
    try:
        contest, terms = checks.parse(against)
    except ValueError:
        await replies.private(it, render("against_input"))
        return
    if error := checks.conflict(contest, terms, difficulty, pool, target, helper, secret):
        await replies.private(it, render(error))
        return
    if helper is not None:
        terms["helper"] = helper
    return contest, terms


async def answer(it, contest, subject, sheet, adjustments, reason, destiny, helper):
    if not contests.in_channel(it, contest):
        return await replies.private(it, render("match_missing"))
    named = await roll_access.invited_sheet(it, contest)
    if named is False:
        return
    if named and sheet and named != sheet:
        return await replies.private(it, render("match_sheet", n=named))
    sheet = await combat.actor(it, named or sheet, "roll_sheet")
    if sheet is None:
        return
    with get_conn(it.client.db_path) as tx:
        options = check_table(tx, it.channel_id, it.user.id)
    options.update(adjustments=adjustments, reason=reason, destiny=destiny)
    if helper is not None:
        options["helper"] = helper
    return await rolls.start(it, subject, options, character=sheet, contest=contest)
