"""An injury offers a covered roll. Only checking vitals publishes it."""
from functools import partial
import re

import discord
from discord import app_commands

from engine.table import shown_ids
from engine.discord import announcer, sheet_receipts, replies, roll_posts, rolls, sheet_command, sheets
from engine.storage.channel_links import thread_parent
from engine.storage.connection import get_conn
from engine.table import results
from engine.table.contracts import Change
from engine.text.i18n import render
from engine.text.post_text import escape_typed as escape

from moshbot import death
from moshbot.content import content


def sheet_button(tx, viewer, view):
    if content().death and not view.public and (row := death.character(tx, viewer.character)):
        view.add(render("death_later"), partial(later, sheet=viewer.character, campaign=row["campaign_id"]),
                 disabled=death.outside_play(tx, row, getattr(viewer, "channel", None)))  # unknown: outside play


async def later(it, sheet, campaign):
    change = Change("vitals", sheet, (), "", dict(move="later"))
    return await sheets.change(it, change, command=True, campaign=campaign)


def controls(tx, row, view=None):
    view = view or announcer.View(timeout=900)
    for move in death.pending(tx, row):
        custom = f"vitals:{row['event_id']}:{move}"
        item = discord.ui.Button(label=render("death_" + move), custom_id=custom)
        item.callback = partial(press, custom=custom)
        view.add_item(item)
    return view if view.children else None


def on_event(tx, event, view=None):
    row = tx.execute(death.READ + "WHERE event_id=? OR seal_event=? OR duration_event=? OR loss_event=?",
                     (event,) * 4).fetchone()
    return controls(tx, row, view) if row else view


async def press(it, custom):
    match = re.fullmatch(r"vitals:([0-9]{1,19}):(seal|check|duration|loss|plus|minus)", custom)
    if not match or int(match[1]) >= 2**63 or it.type != discord.InteractionType.component:
        return await replies.private(it, render("death_stale"))
    path, channel, user = it.client.db_path, str(it.channel_id), str(it.user.id)
    event, move = int(match[1]), match[2]
    with get_conn(path) as tx:
        row = tx.execute(death.READ + "WHERE event_id=?", (event,)).fetchone()
    if not row:
        return await replies.private(it, render("death_stale"))
    cid = row["campaign_id"]
    if move != "check":
        change = Change("vitals", row["character_id"], (), "", dict(event=event, move=move))
        return await sheets.change(it, change, command=True, campaign=cid)
    number = row["test_id"]
    answer = results.unseal(path, number, channel, user, parent=thread_parent(channel))
    if answer == "denied":
        return await replies.private(it, render("death_member"))
    with get_conn(path) as tx:
        shown = shown_ids.shown(tx, number)
    if answer == "published":
        return await replies.private(it, render("death_done", number=shown))

    def check():
        with get_conn(path) as tx:
            sheet_receipts.guard_link(tx, channel, campaign=cid, require_link=cid is not None)

    try:
        data = roll_posts.Posts(it, rolls.press).draw(number, public=True)
        with get_conn(path) as tx:
            data["view"] = controls(tx, row)
        await announcer.announce(it, channel, check=check, fallback_on_forbidden=True, **data)
    except (discord.HTTPException, OSError, sheet_receipts.DestinationChanged):
        await replies.private(it, render("death_retry", number=shown, sheet=row["character_id"]))


def available(tx, it, sheet=None):
    rows = tx.execute(death.READ + """
        WHERE (? IS NULL OR d.character_id=?) AND (d.test_id IS NULL OR d.channel=?)
        ORDER BY d.event_id""", (sheet, sheet, str(it.channel_id)))
    remaining = []
    for row in rows:
        if not death.eligible(tx, row, it.channel_id, it.user.id, check=True):
            continue
        moves = death.pending(tx, row)
        if moves == ("seal",) and (not content().death or death.existing_save(
                tx, row["character_id"], row["campaign_id"])):
            continue
        if moves == ("check",):
            yield row, moves
        elif moves and death.eligible(tx, row, it.channel_id, it.user.id):
            remaining.append((row, moves))
    yield from remaining


async def suggestions(it, current: int):
    with get_conn(it.client.db_path) as tx:
        names = {row["character_id"]: row["name"] for row, _ in available(tx, it)}
        return sheet_command.sheet_choices(names.items(), str(current or "").lstrip("#"))


def register(bot):
    @bot.tree.command(name="vitals", description="Recover a Death Save or its remaining steps here.")
    @app_commands.autocomplete(sheet=suggestions)
    async def vitals(interaction, sheet: app_commands.Range[int, 1]):
        it = interaction
        with get_conn(it.client.db_path) as tx:
            for row, moves in available(tx, it, sheet):
                text = render("death_recover", sheet=sheet, name=escape(row["name"]),
                              step=render("death_" + moves[0]))
                return await replies.private(it, text, controls(tx, row))
        await replies.private(it, render("death_none"))
