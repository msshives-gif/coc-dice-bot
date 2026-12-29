"""One locked path for a player's changes and signed Warden previews."""
from dataclasses import replace
import json

from engine.table import pings
from engine.table import contracts
from engine.table.changes import InvalidEdit
from engine.table.journal import Line
from engine.table.outcomes import refuse, sheet_done
from engine.table.records import Need, Outcome
from engine.text.i18n import render
from engine.text.post_text import escape_typed

from moshbot import campaigns, death, gear, sheet, wounds
from moshbot.content import content


def hit_count(tx, character, *, before=None):
    """Count confirmed hits only. Signed gear changes and effect payments are separate."""
    return tx.execute("SELECT count(*) FROM events WHERE character_id=? AND kind IN ('damage','fight') "
                      "AND json_extract(lines, '$[0].key')='impact' AND (? IS NULL OR event_id<?)",
                      (character, before, before)).fetchone()[0]


def cost_source(tx, character):
    # prepare() blocks the next injury until all row, effect and excess choices are paid.
    # Only a hit or its next payment can issue the current cost. Ignore other signed gear edits.
    row = tx.execute("""
        SELECT event_id FROM events WHERE character_id=? AND kind IN ('damage','fight')
        AND (json_extract(lines,'$[0].key')='impact' OR json_extract(lines,'$[0].asked') IS NOT NULL)
        ORDER BY event_id DESC LIMIT 1""", (character,)).fetchone()
    return row[0] if row else None


def change(call, change):
    from moshbot import care, changes, warden  # both dispatch combat changes here
    if not content().combat:
        return refuse("gear_missing")
    tx, n = call.tx, call.character
    gm = change.kind == "gm"
    row = sheet.sheet(tx, n)
    scores = sheet.scores(tx, n)
    suit = gear.defence(tx, n)
    previous, numbers, before = row.copy(), scores.copy(), suit.copy()
    write = finish = None
    try:
        data = change.data if gm or change.kind in ("damage", "care") else gear.inputs(change)
        move = data["move"]
        hit = move in ("damage", "bleed") or move.startswith("bleed_")
        payment = gear.payment(move)
        if payment:
            payment_key = f'{data.get("cost_revision")}:{move}'
        if payment and row["revision"] != data.get("cost_revision"):
            paid = tx.execute("SELECT kind FROM events WHERE character_id=? AND kind IN ('damage','fight') "
                              "AND json_extract(lines, '$[0].asked')=?", (n, payment_key)).fetchone()
            if paid:
                return refuse("hit_paid_gm" if paid[0] == "fight" else "hit_paid")
            return refuse("hit_gone")
        source = cost_source(tx, n) if payment else None
        if payment and data.get("cost_event", source) != source:
            return refuse("hit_gone")
        if payment and data.get("quick") and source and campaigns.departure(tx, source):
            return refuse("hit_moved", sheet=n)
        injury = hit or payment
        if injury:
            plan = wounds.prepare(call, row, suit, scores, data)
            if isinstance(plan, Outcome):
                return plan
            notes, finish = plan
        else:
            plan = gear.prepare(tx, n, suit, data)
            if isinstance(plan, Outcome):
                return plan
            text, write = plan
            notes = [text]
    except (InvalidEdit, ValueError, TypeError, KeyError, IndexError):
        return refuse("gear_invalid")

    def details():
        lines = [Line("impact" if hit and i == 0 else "combat", None, text) for i, text in enumerate(notes)]
        lines.extend(Line(k, previous[k], row[k]) for k in sheet.COUNTERS if previous[k] != row[k])
        lines.extend(Line("score:" + k, numbers[k], v) for k, v in scores.items() if numbers[k] != v)
        if before["bleeding"] != suit["bleeding"] and move != "bleeding":
            lines.append(Line("bleeding", before["bleeding"], suit["bleeding"]))
        if suit["bleeding"] and injury:
            lines.append(Line("combat", None, render("hit_rate", n=suit["bleeding"])))
        if payment:
            lines[0] = replace(lines[0], asked=payment_key)
        return tuple(lines)

    quick = payment and data.get("quick") and not move.startswith("keep_")
    if not call.confirmed and not quick and (gm or injury or move == "doff" or before["armour"] and
                               (move == "armour" or data.get("group") == "armour")):
        name = escape_typed(row["name"])
        params = dict(name=name, sheet=n, body=warden.summary(details()))
        shown = dict(revision=row["revision"])
        if hit and "prior" in data and hit_count(tx, n) > data["prior"]:
            params["body"] = render("hit_repeat", sheet=n) + "\n" + params["body"]
        elif hit and "prior" not in data and (count := hit_count(tx, n)):
            params["body"] = render("hit_check_round", n=count) + "\n" + params["body"]
        if move == "damage" and "care_event" not in data and tx.execute(
                "SELECT 1 FROM mosh_care WHERE character_id=? AND stage='hit'", (n,)).fetchone():
            shown["care_pending"] = True
            params["body"] = render("hit_separate") + "\n" + params["body"]
        if gm:
            cid = call.campaign
            shown["seat"] = campaigns.Roster(tx).membership_revision(cid, campaigns.player(tx, cid, n))
            prompt = render("warden_preview", **params, campaign=cid,
                            delivery=render("warden_public" if data["linked"] else "camp_change_unlinked"))
        else:
            prompt = render("hit_preview", **params)
        return Outcome("needs", need=Need(("combat",), prompt, shown))
    if finish:
        finish(notes)
    if write:
        write()
    death_due = suit.pop("death_due", False)
    if suit != before:
        gear.store(tx, n, suit)
        if before["bleeding"] and not suit["bleeding"]:
            care.target_cleared(tx, n, "warden" if gm else "sheet")
    if row != previous or scores != numbers:
        changes.save(tx, n, row, scores)
    else:
        contracts.revise(tx, n)
    if gm:
        event = call.journal.event("fight", n, lines=details(), follows=source)
    elif injury or move == "reload":
        event = call.journal.event("damage" if injury else "reload", n, lines=details(), follows=source)
    else:
        call.journal.event("gear", n, lines=details())
    if "care_event" in data:
        tx.execute("UPDATE mosh_care SET last_event=? WHERE event_id=?", (event, data["care_event"]))
    if death_due:
        death.offer(call, event)
    changed = row != previous or scores != numbers or suit != before or write
    notify = pings.recipients(call.actor, tx=tx, changed=(n,) if changed else (),
                               invited=(n,) if death_due else ())
    return replace(sheet_done(n), notify=notify)


def injury_post(text, notify):
    # Damage, equipment and any accompanying Death Save share one address.
    return f"<@{notify[0]}> · {text}" if notify else text


def receipts(tx, events, notify=()):
    from moshbot import warden  # same line vocabulary for signed and player changes
    for key in events:
        row = tx.execute("SELECT e.character_id, c.name, e.lines FROM events e JOIN characters c USING(character_id) "
                         "WHERE e.event_id=? AND e.kind IN ('damage','reload','care_offer','care')", (key,)).fetchone()
        if row:
            text = render("hit_receipt", sheet=row[0], name=escape_typed(row[1]),
                          body=warden.summary([Line(**item) for item in json.loads(row[2])]))
            yield injury_post(text, notify)
