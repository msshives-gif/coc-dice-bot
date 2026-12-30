"""Manifest imports are signed corrections. They never move crew or execute damage effects."""
from engine.forms import Omission
from engine.table import contracts, shown_ids
from engine.table.outcomes import refuse
from engine.table.records import Need, Outcome
from engine.text.i18n import render
from engine.text.post_text import escape_typed as escape

from moshbot import cards, economy, engagements, ship_moves, ships, upkeep
from moshbot.content import content
from moshbot.form_map import TRACK
from moshbot.sheet_forms import mapping
from moshbot.pdf_values import export, label, number, packed, parse, report, unpack

TEXT = dict(make=65, model=32, **ship_moves.TEXT)
NUMBERS = tuple(k for k in ships.FIELDS if k != "others")
COLUMNS = (*TEXT, *NUMBERS, "transponder")
ITEMS = ship_moves.ITEMS


def _items(tx, n):
    groups = {key: [] for key in ITEMS}
    for kind, name, bonus in tx.execute("SELECT kind,name,bonus FROM mosh_ship_items "
                                        "WHERE character_id=? ORDER BY item_id", (n,)):
        groups[kind + "s"].append([name, bonus])
    return groups


def values(tx, row, viewer):
    row = upkeep.effective(tx, row)
    record = {k: row[k] for k in (*COLUMNS, "status", "output")}
    players, hires = ships.aboard(tx, row, viewer=viewer)
    table = mapping("ship")
    for kind in ("minor", "major"):
        key = kind + "_repairs"
        # A shared box uses one labelled line per key.
        separator = ", " if any(key in keys and len(keys) > 1 for keys in table.bindings.values()) else "\n"
        record[key] = separator.join(f'#{i["entry"]} {i["name"]}' for i in row["issues"] if i["kind"] == kind)
    if table.bound("crew_count"):
        record["crew_count"] = ships.headcount(row, players, hires)
    if table.bound("battle_total"):
        record["battle_total"] = row["battle"]
    if table.bound(TRACK[0]) and row["mdmg"]:
        record[TRACK[min(row["mdmg"], len(TRACK)) - 1]] = True
    crew = list((players | hires).values())
    if row["others"]:
        crew.append(render("ship_other_people", n=row["others"]))
    record["aboard"] = ", ".join(crew)
    for key, items in _items(tx, row["character_id"]).items():
        record[key] = packed(items)
        record[key[:-1] + "_count"] = len(items)
    if row["upper"] != row["crew_capacity"]:
        record.pop("crew_capacity")
    fields, notes = export("ship", record)
    if economy.installed() and (debt := economy.terms(tx, row["character_id"])["debt"]):
        notes.append(Omission(render("eco_debt", amount=economy.credits(debt)),
                              render("pdf_ship_balance", amount=debt), "pdf_ship_debt"))
    if "crew_capacity" not in record:
        notes.append(Omission(label("crew_capacity"), upkeep.capacity(row), "ship_rounding"))
    for key in row["changes"]:
        notes.append(Omission(label(key), upkeep.change_line(row, key), "ship_pdf_base"))
    if row["hull"] != row["base"]["hull"]:
        notes.append(Omission(label("hull"), render("ship_capped", now=row["hull"], base=row["base"]["hull"]),
                              "ship_pdf_base"))
    for entry, effect in upkeep.effects(row, "score"):
        loss = effect.get("roll", str(effect["amount"]))
        notes.append(Omission(f'#{entry} · {label(effect["field"])}', loss, "ship_pdf_loss"))
    if row["status"] == "retired" and row["retired_reason"]:
        notes.append(Omission(render("pdf_retirement"), row["retired_reason"], "pdf_discord"))
    if air := ships.campaign_supply(tx, row["campaign_id"]):
        notes.append(Omission(render("pdf_oxygen"), str(air["total"]), "pdf_supply"))
    return row["name"], fields, notes


def _read_items(key, value):
    items = unpack(value)
    for pair in items:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError
        name, bonus = pair
        if (not cards.valid_text(name, 60) or not name.strip() or type(bonus) is not int
                or not 0 <= bonus <= (99 if key == "weapons" else 0)):
            raise ValueError
    return items


def _read(key, value):
    if key in NUMBERS:
        return number(value, 0, ships.FIELDS[key])
    if key in TEXT:
        if not ship_moves.valid_text(key, value, TEXT[key]):
            raise ValueError
        return value
    if key == "transponder":
        return int(value) if type(value) is bool else number(value, 0, 1)
    if key in ITEMS:
        return _read_items(key, value)
    raise ValueError


def _damage(data):
    """One current result. The last box is open-ended, so keep the exact counter too."""
    marks = [key for key in TRACK if data.values.get(key)]
    if not marks:
        return
    first = TRACK.index(marks[0]) + 1
    if len(marks) == 1 and "mdmg" not in data.disputed:
        if "mdmg" not in data.values and first < len(TRACK):
            data.values["mdmg"] = str(first)
            data.boxes["mdmg"] = data.boxes[marks[0]]
            return
        try:
            total = number(data.values.get("mdmg", ""), 0, ships.FIELDS["mdmg"])
            if min(total, len(TRACK)) == first:
                return
        except ValueError:
            pass
    for key in marks:
        data.notes.append(Omission(data.boxes[key], str(TRACK.index(key) + 1), "pdf_track"))
    if "mdmg" in data.values:
        data.skip("mdmg", "pdf_track")
        del data.values["mdmg"]


def _proposal(raw, old, affected=()):
    data = parse("ship", raw)
    for name, value in data.extras:
        data.notes.append(Omission(name, value, "pdf_unstored"))
    _damage(data)
    changes = {}
    for key, value in data.values.items():
        if key in ("minor_repairs", "major_repairs"):
            data.skip(key, "ship_pdf_issues" if upkeep.installed() else "ship_no_upkeep")
        elif key in affected:
            data.skip(key, "ship_pdf_base")
        elif key in ("aboard", "crew_count"):
            data.skip(key, "pdf_crew")
        elif key in TRACK or key in ("status", "output", "weapon_count", "upgrade_count", "battle_total"):
            continue
        else:
            try:
                changes[key] = _read(key, value)
            except (ValueError, RecursionError):
                data.skip(key)
    if not old:
        for key in ("hull", "fuel"):
            if "max_" + key not in changes and key in changes:
                changes["max_" + key] = changes[key]
        if "battle_base" not in changes and "battle" in changes:
            changes["battle_base"] = changes["battle"] - sum(v for _, v in changes.get("weapons", []))
    baseline = old or {**dict.fromkeys(NUMBERS, 0), **dict.fromkeys(TEXT, ""), "transponder": 1,
                       "weapons": [], "upgrades": [], "output": "0", "status": "active"}
    proposed = baseline | changes
    data.compare("battle_total", proposed["battle"])
    for key in ("output", "status"):
        data.compare(key, baseline[key])
    for key in ITEMS:
        data.compare(key[:-1] + "_count", len(proposed[key]))
    notes = report(data.notes)
    if {"minor_repairs", "major_repairs"}.intersection(data.values.keys() | data.disputed):
        guide = render("ship_pdf_restore")
        if upkeep.installed():
            guide += " " + render("ship_pdf_recreate")
        notes = guide + "\n" + notes
    return proposed, changes, notes


def _conflicts(p):
    for key, limit in (ship_moves.PAIRS | ITEMS).items():
        value = len(p[key]) if key in ITEMS else p[key]
        if not 0 <= value <= p[limit]:
            yield render("pdf_pair_limit", key=label(key), value=value, limit=label(limit), maximum=p[limit])


def _item_name(name):
    # Quote delimiters and the empty-list marker, escaping quotes inside the name too.
    if any(c in name for c in ',"→') or name.strip() == "—" or name != name.strip():
        return escape(packed(name))
    return escape(name)


def _show(key, value):
    if key == "transponder":
        return render("pdf_on" if value else "pdf_off")
    if key in ITEMS:
        return ", ".join(_item_name(name) + (f" +{bonus}" if key == "weapons" else "")
                         for name, bonus in value) or "—"
    return escape(str(value)) or "—"


def _battle_notice(tx, n):
    fight = engagements.current(tx, n)
    hit = engagements.pending_hit(tx, n)
    parts = []
    if fight:
        parts.append(render("pdf_engaged", pair=engagements.summary(tx, fight)))
    if hit:
        parts.append(render("pdf_pending_hit", roll=shown_ids.shown(tx, hit["test_id"])))
        if not fight or fight["open_event"] != hit["open_event"]:
            parts.append(engagements.summary(tx, hit))
    return " · ".join(parts)


def propose(call, data, row=None):
    table = (content().sheet_forms or {}).get("ship")
    if not table or not table.accepts(data["pdf"]) or (row and row["revision"] != data["revision"]):
        return refuse("pdf_stale")
    old = {k: row[k] for k in (*COLUMNS, "status", "output")} | _items(call.tx, call.character) if row else {}
    affected = set(upkeep.effective(call.tx, row)["changes"]) if row else set()
    if "max_hull" in affected:
        affected.add("hull")
    p, changes, notes = _proposal(data["pdf"], old, affected)
    conflicts = list(_conflicts(p))
    missing = [] if row else [label(k) for k in ("name", *ships.STATS) if k not in changes]
    if not row and "transponder" not in changes:
        for name in table.choices:
            if table.bindings[name] == ("transponder",):
                missing.append(render("pdf_switch", box=escape(name)))
    if conflicts or missing:
        problems = "\n".join(filter(None, (*conflicts, notes)))
        if missing:
            return refuse("pdf_required", fields=", ".join(missing), notes=problems)
        return refuse("pdf_bounds", notes=problems)
    bonus = sum(v for _, v in p["weapons"])
    if p["battle_base"] + bonus != p["battle"]:
        warning = render("pdf_battle", base=p["battle_base"], bonus=bonus, battle=p["battle"])
        notes = "\n".join(filter(None, (warning, notes)))
    if not row:
        lines = [render("pdf_pair", key=label(k), value=_show(k, p[k])) for k in (*COLUMNS, *ITEMS, "status", "output")]
        text = "\n".join([render("pdf_new"), *lines, render("ship_typed")])
        if not call.confirmed:
            shown = dict(record=p, text=text)
            return Outcome("needs", need=Need(("manifest",), "\n".join(filter(None, (text, notes))), shown))
        return contracts.start_sheet(call, p["name"], "ship", limit=100)
    keys = [k for k in (*COLUMNS, *ITEMS) if old[k] != p[k]]
    if not keys:
        return refuse("pdf_same", notes=notes)
    text = "\n".join(render("roll_change", field=label(k), old=_show(k, old[k]), new=_show(k, p[k])) for k in keys)
    if any(k in keys for k in ITEMS) and call.tx.execute(
            "SELECT 1 FROM mosh_ship_fittings JOIN mosh_ship_items USING(item_id) WHERE character_id=? AND "
            "kind IN (?,?)", (call.character, "weapon" if "weapons" in keys else "",
                               "upgrade" if "upgrades" in keys else "")).fetchone():
        text = render("eco_import") + "\n" + text
    if not call.confirmed:
        notice = _battle_notice(call.tx, call.character)
        return ship_moves.preview(row, "\n".join(filter(None, (notice, text, notes))), record=p)
    players, hires = ships.aboard(call.tx, row)
    if players or hires:
        text += "\n" + render("pdf_aboard", roster=ships.names(players | hires))
    _write(call, p, keys)
    ships.record(call, row, "import", text)
    return Outcome("done")


def _write(call, p, keys):
    tx, n = call.tx, call.character
    if "name" in keys:
        tx.execute("UPDATE characters SET name=? WHERE character_id=?", (p["name"], n))
    # A maximum and its current value must change in the same statement.
    columns = [k for k in COLUMNS if k != "name" and k in keys]
    if columns:
        setters = ",".join(f"{k}=?" for k in columns)
        tx.execute(f"UPDATE mosh_ships SET {setters} WHERE character_id=?", (*(p[k] for k in columns), n))
    for key in ITEMS:
        if key in keys:
            tx.execute("DELETE FROM mosh_ship_items WHERE character_id=? AND kind=?", (n, key[:-1]))
            tx.executemany("INSERT INTO mosh_ship_items(character_id,kind,name,bonus) VALUES(?,?,?,?)",
                           [(n, key[:-1], *pair) for pair in p[key]])


def profile(p):
    """Use the typed ship initializer. Preserve current values distinct from their maxima."""
    return dict(p, name="", crew=p["crew_capacity"], upgrades=p["upgrade_slots"], needs_weapon=True,
                weapons=[dict(name=name, bonus=bonus) for name, bonus in p["weapons"]],
                installed=[name for name, _ in p["upgrades"]], note=p["notes"])


def complete(call, p):
    _write(call, p, ("max_hull", "max_fuel", "mdmg", "transponder", "cargo"))
