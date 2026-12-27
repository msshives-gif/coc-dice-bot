"""An injury offers a covered roll. Only checking vitals publishes it."""
from functools import partial
import re

import discord
from discord import app_commands

from engine.discord import announcer, replies, roll_posts, rolls, sheets
from engine.storage.channel_links import thread_parent
from engine.storage.connection import get_conn
from engine.table import results
from engine.table.contracts import Change
from engine.text.i18n import render
from engine.text.post_text import escape_markdown as escape

from moshbot import death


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
    if answer == "published":
        return await replies.private(it, render("death_done", number=number))

    def check():
        with get_conn(path) as tx:
            announcer.guard_link(tx, channel, campaign=cid, require_link=cid is not None)

    try:
        data = roll_posts.Posts(it, rolls.press).draw(number, public=True)
        with get_conn(path) as tx:
            data["view"] = controls(tx, row)
        await announcer.announce(it, channel, check=check, fallback_on_forbidden=True, **data)
    except (discord.HTTPException, OSError, announcer.DestinationChanged):
        await replies.private(it, render("death_retry", number=number))


def register(bot):
    @bot.tree.command(name="vitals", description="Recover a Death Save or its remaining steps here.")
    async def vitals(interaction, sheet: app_commands.Range[int, 1]):
        it = interaction
        with get_conn(it.client.db_path) as tx:
            for row in tx.execute(death.READ + "WHERE character_id=? ORDER BY event_id", (sheet,)):
                moves = death.pending(tx, row)
                if moves and death.eligible(tx, row, it.channel_id, it.user.id, check="check" in moves):
                    text = render("death_recover", sheet=sheet, name=escape(row["name"]),
                                  step=render("death_" + moves[0]))
                    return await replies.private(it, text, controls(tx, row))
        await replies.private(it, render("death_none"))
