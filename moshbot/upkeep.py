"""Open issues and the current manifest. SBT 35, 38–39."""
import json
import re

from engine.table import results
from engine.table.records import Section
from engine.text import limits
from engine.text.i18n import render
from engine.text.post_text import escape_typed as escape

from moshbot.content import content
from moshbot.upkeep_content import REMINDERS


def installed():
    return (content().ships or {}).get("upkeep")


def entries(tx, n):
    return [dict(r, effects=json.loads(r["effects"])) for r in tx.execute(
        "SELECT * FROM mosh_ship_repairs WHERE character_id=? AND status='open' ORDER BY entry", (n,))]


def started(tx, n):
    return marked(tx, n, "manual") or tx.execute(
        "SELECT 1 FROM mosh_ship_repairs WHERE character_id=? AND source='start' LIMIT 1", (n,)).fetchone() is not None


def marked(tx, n, operation):
    return tx.execute("SELECT 1 FROM events WHERE character_id=? AND kind='ship_issue' "
                      "AND json_extract(lines,'$[0].asked')=? LIMIT 1", (n, operation)).fetchone() is not None


def due(tx, n):
    for kind, lines in tx.execute("SELECT kind,lines FROM events WHERE character_id=? "
                                  "AND kind IN ('ship_damage','ship_inspection','ship_issue') ORDER BY event_id DESC", (n,)):
        first = json.loads(lines)[0]
        if kind != "ship_damage":
            if first["asked"] in ("after_battle", "dismiss_report"):
                return False
        elif first["asked"] == "hit":
            return True
        elif not first["asked"]:
            # S1 stored the signed total line only. Reasons are escaped, single-line text.
            match = re.search(r"\nMDMG (\d+) → (\d+)(?:\n|$)", first["new"])
            if match and int(match[2]) > int(match[1]):
                return True
    return False


def effective(tx, row):
    ship = dict(row, issues=entries(tx, row["character_id"]), base=row, changes={})
    divisor = 1
    for item in ship["issues"]:
        for effect in item["effects"]:
            if effect["code"] == "capacity_half":
                divisor *= 2
                field = "crew_capacity"
            elif effect["code"] == "score":
                field = effect["field"]
                ship[field] = max(0, ship[field] - effect["amount"])
            else:
                continue
            ship["changes"].setdefault(field, []).append(f'#{item["entry"]}')
    ship["crew_capacity"], rem = divmod(row["crew_capacity"], divisor)
    ship["upper"] = ship["crew_capacity"] + bool(rem)
    ship["hull"] = min(row["hull"], ship["max_hull"])
    return ship


def effects(ship, code):
    return [(item["entry"], effect) for item in ship["issues"]
            for effect in item["effects"] if effect["code"] == code]


def capacity(ship):
    low, high = ship["crew_capacity"], ship["upper"]
    return low if low == high else render("ship_round", low=low, high=high)


def change_line(ship, field):
    return render("ship_reduced", field=field, base=ship["base"][field],
                  now=capacity(ship) if field == "crew_capacity" else ship[field],
                  issues=", ".join(ship["changes"][field]))


def hazard(effect):
    key = effect["hazard"]
    if key in (content().care or {}).get("hazards", {}):
        return render("ship_exposure", hazard=key)
    return render("ship_exposure_manual")


def conditions(tx, cid, code, *, passenger=None):
    """Supply is campaign-wide. A personal reminder follows only the patient's berth."""
    from moshbot import ships
    if not cid or not content().ships or not results.active(tx, cid):
        return []
    if passenger is None:
        vessels = tx.execute(ships.READ + "WHERE campaign_id=? AND status='active' ORDER BY character_id", (cid,))
    else:
        vessels = [ships.berth(tx, passenger)]
    notes = []
    for row in vessels:
        if not row or row["campaign_id"] != cid or ships.state(row):
            continue
        for item in entries(tx, row["character_id"]):
            if any(e["code"] == code for e in item["effects"]):
                notes.append(render("ship_condition_note", ship=row["character_id"], entry=item["entry"],
                                    name=escape(item["name"]), note=escape(item["effect"])))
    return notes


def other_dice(ship):
    return bool(effects(ship, "all_rolls_sign"))


def reminder_lines(ship):
    for item in ship["issues"]:
        if item["effect"]:
            yield f'#{item["entry"]} · {escape(item["effect"])}'
    for _, effect in effects(ship, "hazard"):
        yield hazard(effect)


def affected(tx, row, *, passengers=None, closing=False, changes=None, released=False):
    """Capture the people while the old berth and the old effects still apply."""
    from moshbot import ships
    if changes is None:
        changes = [e for issue in entries(tx, row["character_id"]) for e in issue["effects"]]
    amount = sum(e["amount"] for e in changes if e["code"] == "minimum_stress")
    hazards = sorted({e["hazard"] for e in changes if e["code"] == "hazard"})
    if not amount and not hazards:
        return ""
    if passengers is None:
        passengers = ships.aboard(tx, row)[0]
    sheets = ", ".join(f"#{n}" for n in passengers) or "—"
    lines = [render("ship_affected", ship=row["character_id"], sheets=sheets)]
    if amount:
        lines.append(render("ship_floor_back" if closing else "ship_floor", amount=amount))
        if passengers and not released:
            sheet = next(iter(passengers)) if len(passengers) == 1 else "<number>"
            lines.append(render("ship_floor_route", sheet=sheet, amount=-amount if closing else amount))
        elif passengers:
            lines.append(render("ship_floor_released"))
    for key in hazards:
        label = (content().care or {}).get("hazards", {}).get(key, {}).get("name", key)
        lines.append(render("ship_exposure_end" if closing else "ship_exposure_start", hazard=label))
        if not closing:
            lines.append(hazard({"hazard": key}))
    return "\n" + "\n".join(lines)


def released(tx, cid, n):
    """leave_line runs just after the membership and berth were removed, under the same lock."""
    from moshbot import ships
    recent = tx.execute("SELECT character_id,kind,json_extract(lines,'$[0].asked') FROM events "
                        "WHERE campaign_id=? AND ((kind='ship_crew' AND json_extract(lines,'$[0].row')=?) "
                        "OR (kind IN ('join','leave','remove') AND character_id=?)) "
                        "ORDER BY event_id DESC LIMIT 1 OFFSET 1", (cid, n, n)).fetchone()
    if recent and recent[1] == "ship_crew" and recent[2] == "board":
        row = ships.card(tx, recent[0])
        if row and row["status"] != "retired":
            return affected(tx, row, passengers=[n], closing=True, released=True)
    return ""


def ending(tx, cid):
    from moshbot import ships
    for row in tx.execute(ships.READ + "WHERE campaign_id=? AND status='active' ORDER BY character_id", (cid,)):
        players = ships.aboard(tx, row)[0]
        if players and (note := affected(tx, row, passengers=players, closing=True, released=True)):
            yield note.strip()


def defect(effect):
    return render("ship_defect_" + effect["code"], **{k: v for k, v in effect.items() if k != "code"})


def preview_effect(effect):
    if effect["code"] in REMINDERS:
        return ""  # The row already includes the reminder text.
    if effect["code"] == "hazard":
        return hazard(effect)
    if effect["code"] != "score":
        return defect(effect)
    if "dice" in effect:
        return render("ship_open_loss", field=effect["field"], dice=f'{effect["dice"]}d{effect["sides"]}')
    return render("ship_fixed_loss", field=effect["field"], amount=effect["amount"])


def purpose(value):
    return render("ship_after_battle") if value == "after_battle" else value


def describe(item, *, live=True, opened=None):
    parts = [f'#{item["entry"]} · {item["kind"]} · {escape(item["name"])}', purpose(item["source"])]
    if item.get("worsened_by"):
        parts.append(render("ship_worse"))
    if item["face"] is not None:
        parts.append(render("ship_face", face=item["face"]))
    if item["effect"]:
        parts.append(escape(item["effect"]))
    routes = []
    for effect in item["effects"]:
        code = effect["code"]
        if code == "score":
            parts.append(f'{effect["field"]} −{effect["amount"]}' +
                         (f' ({effect["roll"]})' if "roll" in effect else ""))
        elif code == "hazard":
            if live:
                routes.append(hazard(effect))
        elif code not in REMINDERS:
            parts.append(defect(effect))
    if item["repeat_of"]:
        repeated = opened is None or item["repeat_of"] in opened
        parts.append(render("ship_repeat" if repeated else "ship_repeat_closed", entry=item["repeat_of"]))
    return "\n".join([" · ".join(parts), *routes])


def manifest(tx, ship, role):
    from moshbot import ships
    n = ship["character_id"]
    active = results.active(tx, ship["campaign_id"]) and not ships.state(ship) and bool(role)
    live = active and bool(installed())
    lines = [change_line(ship, key) for key in ship["changes"]]
    if ship["hull"] != ship["base"]["hull"]:
        lines.append(render("ship_capped", base=ship["base"]["hull"], now=ship["hull"]))
    if active and not installed():
        lines.append(render("ship_no_upkeep"))
    elif live and role == "warden" and not started(tx, n):
        lines.append(render("ship_start_later", ship=n))
    if live and due(tx, n):
        lines.append(render("ship_due" if role in ("warden", "crew") else "ship_pending_report", ship=n))
        if role == "warden":
            lines.append(render("ship_dismiss_report", ship=n))
    opened = {item["entry"] for item in ship["issues"]}
    for kind in ("minor", "major"):
        lines.extend(describe(item, live=active, opened=opened) for item in ship["issues"] if item["kind"] == kind)
    if active and (floors := effects(ship, "minimum_stress")):
        if role == "warden":
            lines.append(affected(tx, ship, changes=[e for _, e in floors]).strip())
        else:
            lines.append(render("ship_crew_floor", sheets=", ".join(f"#{n}" for n in ships.aboard(tx, ship)[0]) or "—"))
    if live and role == "warden":
        lines.append(render("ship_work", ship=n))
    elif live and role == "crew" and any(i["kind"] == "minor" for i in ship["issues"]):
        lines.append(render("ship_minor_route", ship=n))
    return lines


def signs(ship, key, purpose, decision, plus, minus):
    if key in ship["changes"]:
        decision.append(change_line(ship, key))
    automatic = effects(ship, "all_rolls_sign")
    if purpose == "maintenance":
        automatic += effects(ship, "maintenance_sign")
    if automatic:
        if plus or minus:
            decision.append(render("ship_options", signs=" ".join(filter(None, ("[+]" if plus else "",
                                                                                 "[−]" if minus else "")))))
        for n, effect in automatic:
            decision.append(f'#{n} · ' + render("ship_defect_" + effect["code"]))
    return minus or bool(automatic)


def sections(lines, title):
    chunks = [s[i:i+950] for s in lines for i in range(0, len(s), 950)]
    return tuple(Section(render(title), page) for page in limits.pages(
        chunks, len(chunks), measure=lambda s: len(s)+1, limit=limits.FIELD_VALUE)) if chunks else ()


def archived(text, *, damage=False):
    """Separate generated hints. An unlabelled hit reason is always the first line."""
    result = []
    total = False
    for i, line in enumerate(text.split("\n")):
        if i == 0 and damage:
            result.append(line)
            continue
        if line.startswith("↳ "):
            continue
        if damage:
            # Older impact receipts predate the hint marker. Only generated follow-ups
            # can occur after the tracker total. Breach facts come from saved calls.
            if re.fullmatch(r"MDMG \d+ → \d+", line):
                total = True
            if total and (line.startswith(("Warden · ", "Exposed players · ", "After-battle report due "))
                          or re.match(r"<@\d+> · #\d+ ", line)):
                continue
        result.append(line)
    return "\n".join(result)
