"""Undo the current Apply, including purchases no longer in the loadout."""
from collections import Counter
import json

from engine.table.journal import Line
from engine.text.post_text import escape_typed as escape

from eotebot import foundation as f, sheet, sheet_rows
from eotebot.content import content
from eotebot.creation import word


def since_apply(tx, n):
    rows = tx.execute("""
        SELECT kind,lines FROM events WHERE character_id=? AND event_id >= (
            SELECT max(event_id) FROM events e WHERE character_id=? AND kind='creation'
            AND EXISTS (SELECT 1 FROM json_each(e.lines) WHERE json_extract(value,'$.key')='foundation')
        ) ORDER BY event_id
    """, (n, n))
    for kind, stored in rows:
        yield kind, json.loads(stored)


def corrections(tx, n):
    ranks, items = set(), set()
    for kind, lines in since_apply(tx, n):
        if kind == "edit":
            ranks.update(line["row"] for line in lines if line["key"] in ("rank", "career_skill"))
        if kind == "gear" and not any(line["key"] == "credits" for line in lines):
            items.update(line["row"] for line in lines if line["key"] in ("gear_name", "quantity")
                         and line["new"] is not None and line["new"] != line["old"])
    if ranks:
        yield "xp_step", word("manual_skills", count=len(ranks))
    if items:
        yield "shopping", word("manual_items", count=len(items))


def purchases(tx, n):
    # Remember the skill at acquisition so removal cannot hide its price.
    skills = {}
    for kind, lines in since_apply(tx, n):
        entries = {line["key"]: line for line in lines}
        for line in lines:
            if line["key"] == "skill" and line["new"]:
                skills[line["row"]] = line["new"]
        if kind == "gear" and "credits" in entries:
            cost = entries["credits"]
            yield word("return_item", label=escape(entries["gear_name"]["new"]), cost=cost["old"] - cost["new"])
        if kind != "advance" or "experience" not in entries:
            continue
        cost = entries["experience"]
        if "rank" in entries:
            rank = entries["rank"]
            label = f.skill(skills[rank["row"]]) + " " + str(rank["new"])
        elif "specialisations" in entries:
            label = escape(entries["specialisations"]["new"].split(", ")[-1])
        elif "talent" in entries:
            label = escape(entries["talent"]["new"])
        else:
            score = next(line for line in lines if line["key"].startswith("score:"))
            label = content().characteristics[score["key"][6:]] + " " + str(score["new"])
        yield word("return_xp", label=label, cost=cost["old"] - cost["new"])


def preview(tx, n, a, row):
    xp, credits = f.funds(a)
    lines = [word("undo_terms"), *f.foundation(a)]
    lines.append(word("refund", xp=xp - row["experience"], credits=credits - row["credits"]))
    for label, count in Counter(purchases(tx, n)).items():
        lines.append(label + (f" × {count}" if count > 1 else ""))
    if items := sheet_rows.rows(tx, n, "gear"):
        lines.append(word("lose_gear", items=", ".join(f'{escape(r["name"])} × {r["quantity"]}'
                                                       for r in items.values())))
    return "\n".join(lines)


def clear(tx, n, *, preview=False):
    row = sheet.sheet(tx, n)
    blank = dict(species="", career="", specialisations="", earned=0, experience=0, credits=0,
                 wound_threshold=None, strain_threshold=None)
    lines = [Line(k, row[k], v) for k, v in blank.items() if row[k] != v]
    lines.extend(Line("score:" + code, value, None) for code, value in sheet.scores(tx, n).items())
    for key, item in sheet.skills(tx, n).items():
        for field, value in (("skill", key), ("rank", item["rank"]), ("career_skill", item["career_skill"])):
            lines.append(Line(field, value, None, row=item["skill_id"]))
    for group, field in (("gear", "gear_name"), ("talents", "talent")):
        for number, item in sheet_rows.rows(tx, n, group).items():
            lines.append(Line(field, item["name"], None, row=number))
            if preview:
                lines.extend(Line(key, value, None, row=number) for key, value in item.items()
                             if key not in ("name", "character_id") and not key.endswith("_id") and value)
    if preview:
        return lines
    for table in ("scores", "skills", "talents", "gear"):
        tx.execute(f"DELETE FROM eote_{table} WHERE character_id=?", (n,))
    tx.execute("UPDATE eote_sheets SET species='',career='',specialisations='',earned=0,experience=0,credits=0,"
               "wound_threshold=NULL,strain_threshold=NULL WHERE character_id=?", (n,))
    return lines
