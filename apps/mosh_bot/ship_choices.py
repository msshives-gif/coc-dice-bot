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
from moshbot import bankruptcy, enemies, engagements, fittings, resupply, ship_moves, ships, upkeep


async def offer(it, n, cid, move, data):
    path = it.client.db_path
    with get_conn(path) as conn, one_tx(conn) as tx:
        row = ships.card(tx, n)
        role = ships.authority(tx, row, it.user.id) if row else None
        if not row or ships.membership(tx, it.channel_id, it.user.id) != cid or ships.state(row) or not (
                role == "warden" or role == "crew" and move in ("fuel", "move")):
            return False
        if move == "fit":
            if ships.blocked(tx, row, move, role, data):
                return False
            readings = fittings.readings(tx, row, data)
        elif move == "move":
            from moshbot import engagements
            if (data.get("winner") or ships.blocked(tx, row, move, role, data)
                    or engagements.validate(tx, row, data, engagements.current(tx, n))):
                return False
            readings = ship_moves.readings(upkeep.effective(tx, row), "fuel",
                                           dict(operation="spend", amount=data["fuel"]))
        else:
            readings = ship_moves.readings(upkeep.effective(tx, row), move, data)
        if move == "damage" and (item := fittings.special(tx, n, "ignore_hit")):
            if ship_moves.invalid_hit(data, (data["dice"] or "").strip().lower()):
                return False
            readings = readings or [("take_hit", render("eco_take"), False)]
            readings.append(("shield", render("eco_shield", item=item["name"]), False))
        if not readings:
            return False
        terms = dict(move=move, data=data, readings=readings, title=ships.title(row), revision=row["revision"])
        key = questions.ask(tx, "ship_reading", json.dumps(terms), audience.ACTOR, user=str(it.user.id),
                            campaign=cid, channel=str(it.channel_id), character=n)
    await decisions.send(it, path, [key], "en")
    return True


def draw(ask, viewer, lang):
    data = ask.snapshot
    if "offers" in data:
        choices = [dt.Choice(o["code"], o["name"]) for o in data["offers"]]
        choices.append(dt.Choice("cancel", render("action_cancel"), withdraws=True))
        lines = [data["title"], render("eco_pick"), *map(bankruptcy.describe, data["offers"])]
        return dt.Drawn("\n".join(lines), tuple(choices))
    if "impacts" in data:
        from apps.mosh_bot import battle
        return battle.draw(data)
    prompt = "eco_rule" if data.get("data", {}).get("subject") == "bankruptcy" else "ship_choose"
    lines = [data["title"], render(prompt)]
    choices = []
    for key, text, disabled in data["readings"]:
        label = render("ship_choice_" + key)
        warning = "eco_over" if data["move"] == "fit" else "ship_insufficient"
        lines.append(label + " · " + text + (" " + render(warning) if disabled else ""))
        choices.append(dt.Choice(key, label, disabled=disabled))
    choices.append(dt.Choice("cancel", render("action_cancel"), withdraws=True))
    return dt.Drawn("\n".join(lines), tuple(choices))


async def complete(it, path, ask, lang, outcome, host):
    if not outcome:
        return await replies.private(it, render("action_cancelled"))
    terms = ask.snapshot
    if terms["move"] == "check":
        from apps.mosh_bot import ships as ui
        if terms["data"].get("subject") == "bankruptcy":
            return await ui.change(it, ask.character, "check", **terms["data"], issue_choice=outcome.result,
                                   issue_revision=terms["revision"])
        return await ui.change(it, ask.character, "check", **terms["data"], supply_choice=outcome.result)
    if outcome.result == "pay":
        with get_conn(path) as conn, one_tx(conn) as tx:
            terms.pop("offers")
            terms["readings"] = [(k, render("eco_" + k), False) for k in ("shared", "each")]
            key = questions.ask(tx, "ship_reading", json.dumps(terms), audience.ACTOR, user=ask.user,
                                campaign=ask.campaign, channel=ask.channel, character=ask.character)
        return await decisions.send(it, path, [key], "en")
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
    if ship and test.history[0].record.get("profit"):
        if not viewer or ships.authority(tx, ship, viewer.user) in ("crew", "warden"):
            disabled = not results.active(tx, test.campaign) or bool(bankruptcy.status(tx, test, ship))
            code = f"ship:profit:{test.id}"
            item = discord.ui.Button(label=render("eco_button"), custom_id=code, disabled=disabled)
            from apps.mosh_bot import ships as ui
            item.callback = partial(ui.press, custom=code)
            yield item
        return
    if not ship or viewer and ships.authority(tx, ship, viewer.user) != "warden":
        return
    active = results.active(tx, test.campaign) and not ships.state(ship) and upkeep.installed()
    opened = {r["entry"] for r in upkeep.entries(tx, test.character)}
    for n in test.history[0].record["repeats"]:
        yield same(test.character, n, not active or n not in opened)


async def business(it, n, cid, data):
    path = it.client.db_path
    with get_conn(path) as conn, one_tx(conn) as tx:
        row = ships.card(tx, n)
        if (not row or row["campaign_id"] != cid or ships.membership(tx, it.channel_id, it.user.id) != cid
                or ships.blocked(tx, row, "check", ships.authority(tx, row, it.user.id), data, "bankruptcy")
                or not upkeep.effects(upkeep.effective(tx, row), "all_rolls_sign")):
            return False
        terms = dict(move="check", data=data, title=ships.title(row), revision=row["revision"],
                     readings=[(k, render("eco_" + k), False) for k in ("include", "business")])
        key = questions.ask(tx, "ship_reading", json.dumps(terms), audience.ACTOR, user=str(it.user.id),
                            campaign=cid, channel=str(it.channel_id), character=n)
    await decisions.send(it, path, [key], "en")
    return True


async def opponent(it, row, data):
    path = it.client.db_path
    n, cid = row["character_id"], row["campaign_id"]
    with get_conn(path) as conn, one_tx(conn) as tx:
        fight = engagements.current(tx, n)
        if (not resupply.question(tx, fight) or enemies.state(row) or data.get("purpose")
                or data.get("helper") or data.get("skill") or data.get("helper_effects") is not None
                or engagements.check_block(tx, row, "battle", data, True)):
            return False
        target = ships.card(tx, fight["ship_id"])
        options = dict(data, open_event=fight["open_event"], target_revision=target["revision"])
        terms = dict(move="check", kind="enemy", data=options, title=enemies.title(row), revision=row["revision"],
                     readings=[(k, render("eco_" + k), False) for k in ("automatic", "ordinary")])
        key = questions.ask(tx, "ship_reading", json.dumps(terms), audience.ACTOR, user=str(it.user.id),
                            campaign=cid, channel=str(it.channel_id), character=n)
    await decisions.send(it, path, [key], "en")
    return True


async def profit(it, custom):
    path = it.client.db_path
    raw = custom.split(":")[-1]
    if not raw.isdecimal() or len(raw) > 18:
        return await replies.private(it, render("ship_place"))
    with get_conn(path) as conn, one_tx(conn) as tx:
        key = ask_profit(tx, it, int(raw))
    if isinstance(key, str):
        return await replies.private(it, key)
    return await decisions.send(it, path, [key], "en")


def ask_profit(tx, it, number):
    try:
        test = results.recorded_test(tx, number)
    except results.Unreadable:
        return render("ship_place")
    if not test or not test.history[0].record.get("profit"):
        return render("ship_place")
    cid, n = test.campaign, test.character
    if not results.active(tx, cid):
        return render("camp_closed")
    row = ships.card(tx, n)
    if not row or ships.membership(tx, it.channel_id, it.user.id) != cid:
        return render("ship_place")
    role = ships.authority(tx, row, it.user.id)
    why = ships.blocked(tx, row, "outcome", role, {}) or bankruptcy.status(tx, test, row)
    if why:
        return str(why)
    terms = dict(move="outcome", data=dict(profit_test=test.id), title=ships.title(row),
                 offers=test.history[0].record["profit"], revision=row["revision"])
    return questions.ask(tx, "ship_reading", json.dumps(terms), audience.ACTOR, user=str(it.user.id),
                         campaign=cid, channel=str(it.channel_id), character=n)
