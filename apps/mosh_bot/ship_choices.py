"""Private readings before the common Confirm, and the repeat action on public receipts."""
from functools import partial
import json

import discord

from engine.discord import announcer, decisions, decision_types as dt, replies, sheets
from engine.errors import InvalidState
from engine.storage import questions
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table import audience, results
from engine.table.contracts import Change
from engine.text.i18n import Msg, render
from moshbot import enemies, ship_moves, ships, upkeep


async def offer(it, n, cid, move, data):
    path = it.client.db_path
    with get_conn(path) as conn, one_tx(conn) as tx:
        row = ships.card(tx, n)
        role = ships.authority(tx, row, it.user.id) if row else None
        if not row or ships.membership(tx, it.channel_id, it.user.id) != cid or ships.state(row) or not (
                role == "warden" or role == "crew" and move in ("fuel", "move")):
            return False
        if move == "move":
            from moshbot import engagements
            if (data.get("winner") or ships.blocked(tx, row, move, role, data)
                    or engagements.validate(tx, row, data, engagements.current(tx, n))):
                return False
            readings = ship_moves.readings(upkeep.effective(tx, row), "fuel",
                                           dict(operation="spend", amount=data["fuel"]))
        else:
            readings = ship_moves.readings(upkeep.effective(tx, row), move, data)
        if not readings:
            return False
        terms = dict(move=move, data=data, readings=readings, title=ships.title(row), revision=row["revision"])
        key = questions.ask(tx, "ship_reading", json.dumps(terms), audience.ACTOR, user=str(it.user.id),
                            campaign=cid, channel=str(it.channel_id), character=n)
    await decisions.send(it, path, [key], "en")
    return True


def draw(ask, viewer, lang):
    data = ask.snapshot
    if "impacts" in data:
        from apps.mosh_bot import battle
        return battle.draw(data)
    lines = [data["title"], render("ship_choose")]
    choices = []
    for key, text, disabled in data["readings"]:
        label = render("ship_choice_" + key)
        lines.append(label + " · " + text + (" " + render("ship_insufficient") if disabled else ""))
        choices.append(dt.Choice(key, label, disabled=disabled))
    choices.append(dt.Choice("cancel", render("action_cancel"), withdraws=True))
    return dt.Drawn("\n".join(lines), tuple(choices))


async def complete(it, path, ask, lang, outcome, host):
    if not outcome:
        return await replies.private(it, render("action_cancelled"))
    terms = ask.snapshot
    if outcome.result == "separate":
        from apps.mosh_bot import battle
        action = "end" if terms["data"]["end"] else "hit"
        return await battle.impact(it, terms["data"]["hit_test"], action, partner=0)
    data = dict(terms["data"], move=terms["move"], reading=outcome.result, quoted=terms["revision"],
                question=ask.key)
    kind = terms.get("kind", "ship")
    change = Change(kind, ask.character, (), "", data)
    return await sheets.change(it, change, command=kind != "enemy", campaign=ask.campaign)


def summary(tx, ask, lang):
    # Only the matching follow-up confirmation can establish that the work was saved.
    follow = tx.execute("SELECT status,answer FROM question_records WHERE kind='confirm' AND user_id=? "
                        "AND json_extract(CASE WHEN json_valid(snapshot) THEN snapshot END, "
                        "'$.terms.change.data.question')=? ORDER BY question_id DESC LIMIT 1",
                        (ask.user, ask.key)).fetchone()
    if follow and follow[0] == "withdrawn":
        return render("action_already_cancelled", lang)
    event = "enemy" if ask.snapshot.get("kind") == "enemy" else "ship_" + ask.snapshot["move"]
    if follow and follow[0] == "answered" and tx.execute(
            "SELECT 1 FROM events WHERE request=? AND character_id=? AND kind=?",
            (follow[1], ask.character, event)).fetchone():
        return render("ship_saved", lang)
    return render("ship_chosen", lang)


def ended(ask, lang):
    if ask.answer == "campaign.end":
        return render("camp_closed", lang)
    if ask.status == "answered":
        return render("ship_chosen", lang)


def validate(tx, ask, channel):
    if "impacts" in ask.snapshot and not enemies.authority(tx, ask.campaign, ask.user):
        raise InvalidState(Msg("refuse_gm"))


def kind():
    return dt.Kind("ship_reading", audience.ACTOR, draw, lambda *_: None,
                   lambda call: dt.Outcome("", result=call.choice), lambda *_: None, complete=complete,
                   summary=summary, ended=ended, validate=validate)


def same(n, entry, disabled=False):
    from apps.mosh_bot import ships as ui
    code = f"ship:same:{n}:{entry}"
    button = discord.ui.Button(label=render("ship_same_issue", entry=entry), custom_id=code, disabled=disabled)
    button.callback = partial(ui.press, custom=code)
    return button


def on_event(tx, event):
    rows = tx.execute("SELECT character_id,entry FROM mosh_ship_repairs WHERE event_id=? AND repeat_of IS NOT NULL "
                      "AND status='open' ORDER BY entry", (event,)).fetchall()
    if rows:
        view = announcer.View(timeout=900)
        for n, entry in rows:
            view.add_item(same(n, entry))
        return view


def on_roll(tx, test, viewer):
    ship = ships.card(tx, test.character)
    if not ship or viewer and ships.authority(tx, ship, viewer.user) != "warden":
        return
    active = results.active(tx, test.campaign) and not ships.state(ship) and upkeep.installed()
    opened = {r["entry"] for r in upkeep.entries(tx, test.character)}
    for n in test.history[0].record["repeats"]:
        yield same(test.character, n, not active or n not in opened)
