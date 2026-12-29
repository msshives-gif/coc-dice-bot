"""PSG 33. Keep the last declared head count alongside the campaign supply."""
import json

from engine.storage import campaigns
from engine.table.journal import Line
from engine.table.outcomes import refuse
from engine.table.records import Need, Outcome
from engine.text.i18n import render

from moshbot import rules, upkeep
from moshbot.content import content


def current(tx, cid):
    saved = campaigns.latest_settings(tx, cid)
    return (saved[0], json.loads(saved[1])) if saved else (0, {})


def reminder(tx, cid):
    if cid and content().care and (air := current(tx, cid)[1].get("oxygen")):
        limit = air["people"] * content().care["oxygen"]["warning"]
        if air["total"] < limit:
            return render("air_roll_low", total=air["total"], limit=limit)


def summary(air):
    rule = content().care["oxygen"]
    total, people = air["total"], air["people"]
    lines = [render("air_total", total=total, people=people, hours=rule["hours"], effort=rule["effort"])]
    if total < people * rule["warning"]:
        lines.append(render("air_low", limit=people * rule["warning"]))
    if total < people * rule["check"]:
        lines.append(render("air_check_later" if content().death else "air_check", limit=people * rule["check"]))
    if not total:
        lines.append(render("air_empty"))
    lines.append(rule["note"])
    return "\n".join(lines)


def leaks(tx, cid):
    notes = upkeep.conditions(tx, cid, "low_air")
    return "\n" + "\n".join([render("ship_air_issues"), *notes]) if notes else ""


def change(call, data):
    if not content().care:
        return refuse("care_missing")
    rule = content().care["oxygen"]
    cid = call.campaign
    version, settings = current(call.tx, cid)
    old = settings.get("oxygen")
    move, amount = data["move"], data.get("amount")
    if data.get("version", version) != version:
        return refuse("air_stale")
    if not old and move not in ("set", "roll"):
        return refuse("air_start")
    people = data.get("people")
    if people is None:
        if not old:
            return refuse("air_people")
        people = old["people"]
    if move != "roll" and (data.get("advantage") or data.get("disadvantage")):
        return refuse("care_unused")
    before = old["total"] if old else 0
    extra = ""
    if move == "roll":
        if not amount or amount < 0 or amount * rule["die"] > 999999999:
            return refuse("air_start")
        edge = int(data["advantage"]) - int(data["disadvantage"])
        extra = render("air_formula", die=rule["die"], amount=amount, mark={0: "", 1: "[+]", -1: "[−]"}[edge])
        if call.confirmed:
            dice = call.dice(1 + abs(edge), rule["die"])
            kept = (min if edge < 0 else max)(dice)
            total = amount * kept
            extra += " · " + rules.single_dice(dice, kept)
        else:
            total = None
    elif move == "use" and amount is None:
        total = max(0, before - people)
    elif move == "effort" and amount and 0 < amount <= people:
        total = max(0, before - amount * rule["effort"])
        extra = render("air_charge", people=amount, cost=amount * rule["effort"])
    elif move == "set" and amount is not None and amount >= 0:
        total = amount
    elif move == "adjust" and amount is not None:
        total = max(0, before + amount)
    else:
        return refuse("air_start")
    if total is not None and total > 999999999:
        return refuse("air_start")
    air = dict(total=total, people=people)
    text = render("air_change", id=cid, move=render("air_" + move), old=before,
                  next=summary(air) if total is not None else rule["note"], extra=" · " + extra if extra else "", people=people)
    text += leaks(call.tx, cid)
    if not call.confirmed:
        delivery = render("warden_public" if data["linked"] else "camp_change_unlinked")
        return Outcome("needs", need=Need(("cast",), text + "\n" + delivery, {"version": version}))
    settings["oxygen"] = air
    campaigns.save_settings(call.tx, cid, version + 1, json.dumps(settings), call.actor)
    call.journal.event("oxygen", None, lines=(Line("care", None, text),))
    return Outcome("done")
