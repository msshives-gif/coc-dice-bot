"""An injury offers a covered roll. Only checking vitals publishes it."""
from functools import partial
import re

import discord
from discord import app_commands

from engine.table import pings
from engine.discord import announcer, post_views, sheet_receipts, replies, roll_posts, rolls, sheet_command, sheets
from engine.storage.channel_links import thread_parent
from engine.storage.connection import get_conn
from engine.table import audience, results, shown_ids
from engine.table.contracts import Change
from engine.text.i18n import render
from engine.text.post_text import escape_typed as escape

from apps.mosh_bot import receipt_posts
from moshbot import campaigns, death
from moshbot.content import content


def sheet_button(tx, viewer, view):
    if content().death and not view.public and (row := death.character(tx, viewer.character)):
        owed = death.carried(tx, viewer.character)
        if owed and str(viewer.user) != row["owner"]:
            return
        view.add(render("death_owed" if owed else "death_later"),
                 partial(later, sheet=viewer.character, campaign=row["campaign_id"], owed=owed and owed[0]),
                 disabled=death.outside_play(tx, row, getattr(viewer, "channel", None)))  # unknown: outside play


async def later(it, sheet, campaign, owed=None):
    data = dict(move="later")
    if owed:
        data["event"] = owed
    change = Change("vitals", sheet, (), "", data)
    return await sheets.change(it, change, command=True, campaign=campaign)


def controls(tx, row, view=None):
    view = view or announcer.View(timeout=900)
    for move in death.pending(tx, row):
        if move == "seal" and death.departure(tx, row):
            move = "owed"
        custom = f"vitals:{row['event_id']}:{move}"
        item = discord.ui.Button(label=render("death_" + move), custom_id=custom)
        item.callback = partial(press, custom=custom)
        view.add_item(item)
    return view if view.children else None


def on_event(tx, it, event, payment_view):
    source = tx.execute("SELECT follows FROM events WHERE event_id=? AND kind IN ('damage','fight') "
                        "AND follows IS NOT NULL", (event,)).fetchone()
    if source and not campaigns.departure(tx, source[0]):
        previous = tx.execute(death.READ + "WHERE event_id=? AND test_id IS NULL", source).fetchone()
        receipt_posts.clear(tx, it, source[0], "wound", view=controls(tx, previous) if previous else None)
    view = payment_view(tx, event)
    row = tx.execute(death.READ + "WHERE event_id=? OR seal_event=? OR duration_event=? OR loss_event=?",
                     (event,) * 4).fetchone()
    if not row:
        if view:
            return receipt_posts.remember(view, it.client.db_path, event, kind="wound")
        return
    if row["seal_event"] == event:
        if (row["event_id"] != event and not death.departure(tx, row)
                and results.receipt_address(tx, row["event_id"], "wound")):
            notice = render("death_rolled", sheet=row["character_id"])
            receipt_posts.clear(tx, it, row["event_id"], "wound",
                                text=receipt_posts.injury_text(tx, row, notice),
                                view=payment_view(tx, row["event_id"]))
        kind = "covered"
    elif row["event_id"] == event:
        kind = "wound"
    else:
        # The latest receipt carries all remaining choices, even when answered through /vitals.
        previous = row["duration_event"] if row["loss_event"] == event else row["loss_event"]
        receipt_posts.refresh_vitals(tx, it, row, previous)
        kind = "remaining"
    view = controls(tx, row, view)
    if view:
        return receipt_posts.remember(view, it.client.db_path, event, kind=kind)


async def press(it, custom):
    match = re.fullmatch(r"vitals:([0-9]{1,19}):(seal|owed|check|duration|loss|plus|minus)", custom)
    if not match or int(match[1]) >= 2**63 or it.type != discord.InteractionType.component:
        return await replies.private(it, render("death_stale"))
    path, channel, user = it.client.db_path, str(it.channel_id), str(it.user.id)
    event, move = int(match[1]), match[2]
    with get_conn(path) as tx:
        row = tx.execute(death.READ + "WHERE event_id=?", (event,)).fetchone()
        if (row and move in ("duration", "loss", "plus", "minus") and row["campaign_id"]
                and not results.active(tx, row["campaign_id"])):
            if (channel == row["channel"] and (user == row["owner"] or audience.is_gm(tx, row["campaign_id"], user))
                    and move in death.pending(tx, row)):
                return await replies.private(it, render("death_rolled_end"))
            return await replies.private(it, render("death_closed"))
        if row and move == "seal" and (notice := death.departure(tx, row)):
            return await replies.private(it, notice)
        if row and move == "owed":
            owner_sheet = death.character(tx, row["character_id"])
            if owner_sheet:
                return await later(it, row["character_id"], owner_sheet["campaign_id"], event)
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
            data["notify"] = pings.recipients(user, tx=tx, invited=(row["character_id"],))
            receipt_posts.clear(tx, it, row["seal_event"], "covered")
        sent = await announcer.announce(it, channel, check=check, fallback_on_forbidden=True, **data)
        if view := data["view"]:
            receipt_posts.remember(view, path, row["seal_event"], kind="revealed")
            post_views.hold(view, sent)
    except (discord.HTTPException, OSError, sheet_receipts.DestinationChanged):
        await replies.private(it, render("death_retry", number=shown, sheet=row["character_id"]))


def available(tx, it, sheet=None):
    rows = tx.execute(death.READ + """
        WHERE (? IS NULL OR d.character_id=?) AND (d.test_id IS NULL OR d.channel=?)
        ORDER BY d.event_id""", (sheet, sheet, str(it.channel_id)))
    remaining = []
    for row in rows:
        if not row["test_id"] and death.departure(tx, row):
            n = row["character_id"]
            current = death.character(tx, n)
            if (content().death and current and death.eligible(
                    tx, dict(current, channel=str(it.channel_id), test_id=None), it.channel_id, it.user.id)
                    and (due := death.carried(tx, n)) and due[0] == row["event_id"]
                    and not death.existing_save(tx, n, current["campaign_id"])):
                remaining.append((row, ("owed",)))
            continue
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
