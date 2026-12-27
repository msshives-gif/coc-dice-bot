"""Talents bought with XP in play, read only: the taking each purchase added, and what stands in the way of its
Take back (core pp. 90, 102; ruling T4: a talent is never removed by itself)."""
from dataclasses import replace
import json

from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown
from imbot import corruption, talents


# A purchase in play journals its taking in its own event; a guided-creation purchase does not (imbot/starting_xp.py).
IN_PLAY = ("EXISTS (SELECT 1 FROM events e, json_each(e.lines) j WHERE e.event_id=p.event_id "
           "AND json_extract(j.value,'$.key')='talent_add')")
# The refusals that name what to take back or remove first. The XP log greys such a row with the reason.
NAMED = ("xp_dependency", "xp_talent_later", "xp_talent_missing")


def _added(raw):
    """The purchase's own taking: the first talent it added (its grants come after it)."""
    return next((line for line in json.loads(raw) if line["key"] == "talent_add"), None)


def _rows_added(tx, character, kinds=None):
    """Talent rows an event of this sheet added (or, with kinds, removed by events of those kinds)."""
    key = "talent_add" if kinds is None else "talent_drop"
    clause = "" if kinds is None else f" AND e.kind IN ({','.join('?' * len(kinds))})"
    return {row for row, in tx.execute(
        "SELECT json_extract(j.value,'$.row') FROM events e, json_each(e.lines) j "
        f"WHERE e.character_id=? AND json_extract(j.value,'$.key')=?{clause}", (character, key, *(kinds or ())))}


def takings(tx, character):
    """{log entry: (the taking it added, or None when that taking is gone or replaced, the purchase's line)} for
    every live purchase in play. A sheet's own purchase names its taking by number. A copy keeps the source's events,
    so it finds its own row of that taking, one no event of the copy added, unless the source had removed the bought
    taking by hand (a replacement copied over cannot be told from it)."""
    held = talents.rows(tx, character)
    result, own, dropped = {}, None, {}
    for entry, target, current, owner, raw in tx.execute(
            "SELECT p.entry,p.target,p.current,e.character_id,e.lines FROM im_xp_active p JOIN events e "
            "USING(event_id) WHERE p.character_id=? AND p.target LIKE 'talent:%'", (character,)).fetchall():
        added = _added(raw)
        if added is None:
            continue
        key = target.partition(":")[2]
        if owner == character:
            row = next((r for r in held if r["talent_id"] == added["row"]), None)
        else:
            own = _rows_added(tx, character) if own is None else own
            if owner not in dropped:
                dropped[owner] = _rows_added(tx, owner, ("talent",))
            row = None if added["row"] in dropped[owner] else next(
                (r for r in held if r["talent_id"] not in own and talents.label(r) == added["new"]
                 and r["entry"] == key and r["taking"] == current), None)
        if row is not None and (row["entry"], row["taking"], row["source"]) != (key, current, "xp"):
            row = None
        result[entry] = (row, added)
    return result


def paid(tx, character):
    """The rows bought with XP in play and still paid for: only Take back returns them."""
    return {row["talent_id"] for row, _ in takings(tx, character).values() if row}


def _named(row):
    return escape_markdown(f"#{row['talent_id']} {talents.label(row)}")


def lost(before, after, bought):
    """The first talent bought in play that the sheet `after` the change no longer qualifies for, as a refusal."""
    for row in after.held:
        if row["talent_id"] not in bought:
            continue
        for (was, _, _), (now, text, _) in zip(before.checks(row), after.checks(row)):
            if now is False and was is not False:
                return Msg("xp_dependency", training=escape_markdown(talents.label(row)),
                           required=escape_markdown(text))


def group(held, row):
    """The taking and the talents it granted, as Take back and Remove take them together."""
    return [r for r in held if r["talent_id"] == row["talent_id"] or r["parent_id"] == row["talent_id"]]


def blocked(tx, character, entry):
    """Why this purchase in play cannot be taken back now, naming what to undo first and where, or None.
    The one check for the log's greyed row, the first press, an award's suggestion and the locked write."""
    found = takings(tx, character).get(entry)
    if found is None:
        return None
    row, added = found
    if row is None:
        return Msg("xp_talent_missing", taking=escape_markdown(f"#{added['row']} {added['new']}"))
    sheet = talents.Sheet.read(tx, character)
    taken = group(sheet.held, row)
    if why := corruption.talent_busy(tx, character, taken):
        return why
    bought = paid(tx, character)
    later = [r for part in taken for r in sheet.held if r["entry"] == part["entry"] and r["taking"] > part["taking"]]
    if later:  # the newest by row among each talent's last taking (the one of its talent that can go first)
        last = {}
        for r in later:
            if r["entry"] not in last or r["taking"] > last[r["entry"]]["taking"]:
                last[r["entry"]] = r
        later = max(last.values(), key=lambda r: r["talent_id"])
        where = render("xp_where_log" if later["talent_id"] in bought else "xp_where_talents")
        return Msg("xp_talent_later", blocker=_named(later), where=where)
    gone = {r["talent_id"] for r in taken}
    after = replace(sheet, held=[r for r in sheet.held if r["talent_id"] not in gone])
    return lost(sheet, after, bought - gone)


def lowered(tx, character, target, value):
    """Why lowering this characteristic, skill or specialisation to `value` would leave a talent bought in play
    without its requirement, or None (core pp. 90, 102)."""
    bought = paid(tx, character)
    if not bought:
        return None
    sheet = talents.Sheet.read(tx, character)
    kind, *parts = target.split(":")
    scores, skills, special = dict(sheet.scores), dict(sheet.skills), dict(sheet.special)
    if kind == "stat":
        scores[parts[0]] = value
    elif kind == "steps":
        skills[parts[0]] = value or 0
    elif value:
        special[tuple(parts)] = value
    else:
        special.pop(tuple(parts), None)
    return lost(sheet, replace(sheet, scores=scores, skills=skills, special=special), bought)


def reminders(tx, character, row, *, back):
    """What stays for the player to do by hand when a taking is bought or taken back (core pp. 74, 112, 114)."""
    effect = talents.effects(row)
    lines = []
    if effect.get("powers"):
        first = not any(r["entry"] == row["entry"] and r["taking"] < row["taking"] for r in talents.rows(tx, character))
        lines.append(render(("xp_powers_back" if back else "xp_powers_first" if first else "xp_powers_more")))
    if back and row["rolled"]:
        lines.append(render("xp_rolled_back"))
    return lines


def taking_back(tx, character, entry):
    """The question's extra lines: the rows a Take back removes, and what stays by hand."""
    row, _ = takings(tx, character)[entry]
    taken = group(talents.rows(tx, character), row)
    return "\n" + "\n".join((render("xp_talent_removes", choices=", ".join(_named(r) for r in taken)),
                             *reminders(tx, character, row, back=True)))
