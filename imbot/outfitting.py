"""Starting equipment (core pp. 81, 119, 122, 132, 137, 143–157, Guide p. 94)."""
from dataclasses import dataclass

from engine.table.exceptions_log import Flag, warning
from engine.table import contracts as c
from engine.table.records import Outcome
from engine.table.steps import Control, Panel
from engine.text.i18n import Msg, render
from imbot import gear, gear_sheet
from imbot.content import content


PURCHASE = "Starting purchase"
KIT = "Starting kit · "


@dataclass(frozen=True)
class Offer:
    section: str
    entry: str
    name: str
    cost: int
    band: str

    @property
    def key(self):
        return f"{self.section}:{self.entry}:{self.cost}:{self.band}"


def offers():
    """C16. Printed prices only, with a single limited purchase across all categories."""
    data = content().armoury
    bands = data["availability"]
    for section in ("weapons", "armour", "gear", "force_fields", "modifications"):
        for key, row in data[section].items():
            band = row["availability"]
            if row["cost"] and band in bands[:2]:
                yield Offer(section, key, row["name"], row["cost"], band)
            if section != "weapons" or not row["magazine_cost"]:
                continue
            disputed = key in content().creation["manual_loads"]  # Core pp. 132–133
            if not disputed and band in bands[:3]:
                # Core p. 132. A standard load is one availability band easier, down to the first.
                yield Offer("load", key, row["name"]+" · magazine", row["magazine_cost"],
                            bands[max(0, bands.index(band)-1)])
            weapon = dict(row, entry=key, powered=True, modifications=[])
            for ammo, load in data["ammunition"].items():
                if not disputed and load["availability"] in bands[:2] and gear_sheet.ammo_fits(weapon, load):
                    yield Offer("load", key+"."+ammo, row["name"]+" · "+load["name"],
                                row["magazine_cost"]*load["cost"], load["availability"])
            # Core p. 137. The supply with a multiplied capacity is priced as the linked weapon.
            for part, mod in data["modifications"].items():
                if (mod["cost"] is None and mod["magazine_multiplier"] > 1 and band in bands[:2]
                        and row["cost"] and not gear.fitting_problem(weapon, row["traits"], mod, data)):
                    yield Offer("modifications", key+"."+part, row["name"]+" · "+mod["name"], row["cost"], band)
    for section in ("implants", "supplies"):
        for row in content().creation[section]:
            if row["availability"] in bands[:2]:
                yield Offer(section, row["name"], row["name"], row["cost"], row["availability"])


def bought(tx, n):
    return tx.execute("SELECT name,cost,limited FROM im_purchases WHERE character_id=? ORDER BY ordinal",
                      (n,)).fetchall()


def cash(tx, n):
    return tx.execute("SELECT solars FROM im_sheets WHERE character_id=?", (n,)).fetchone()[0]


def _kit_parts(name):
    data = content().creation
    parts = name.split(" + ") if name in data["kit_bundles"] else [name]
    return parts if all(part in data["kit_entries"] for part in parts) else []


def manual(tx, n, *, guided):
    """Core pp. 110, 121–122, 132–133, 137, 152. No automatic fitting or custom pricing."""
    yield "Check kit tools in Gear after handoff. Track special uses and apply tool flaws on tests by hand."
    yield "Agree improved or flawed versions with the GM. Both price and availability change."
    yield ("Augmetics normally stop at Toughness Bonus. A talent can double the limit. "
           "Agree fitting and its extra cost with the GM. Fit kit augmetics and assign loose modifications by hand.")
    yield ("After handoff add loose magazines under Weapons → Ammunition, then reduce or remove the loose "
           "Gear row so you count them only once. Set weights and record other effects in Notes.")
    for key in content().creation["manual_loads"]:
        yield content().armoury["weapons"][key]["name"]+" · conflicting refill prices. Agree the cost with the GM."
    loose = tx.execute("SELECT name FROM im_gear WHERE character_id=? AND entry='' AND note LIKE ? ORDER BY gear_id",
                       (n, KIT+"%")).fetchall()
    if guided:
        loose = [row for row in loose if not _kit_parts(row[0])]
    if loose:
        yield ("Starting kit placeholders · set weights and replace weapons and armour from the catalogue. "
               "Placeholder guns cannot fire. Remove replaced rows. Fit or assign other items by hand.")
        yield from (name for name, in loose)


def panel(tx, n):
    purchases = bought(tx, n)
    first, second = content().armoury["availability"][:2]
    entries = tuple(c.Entry(o.key, o.name, render("build_kit_cost", cost=o.cost, band=o.band)) for o in offers())
    lines = [render("build_kit_offer", first=first, second=second),
             render("build_kit_return"),
             *manual(tx, n, guided=True)]
    lines.extend(f"{name} · {price}" for name, price, _ in purchases)
    return Panel((Control("buy", render("build_equipment_buy"), choices=entries),
                  Control("redo", render("build_again"), disabled=not purchases, kind="plain"),
                  Control("done", render("build_equipment_ready"), kind="commit")),
                 c.Page("", (), tuple(lines), "", ()))


def remove(tx, n, prefix):
    for table, _ in gear_sheet.TABLES.values():
        tx.execute(f"DELETE FROM {table} WHERE character_id=? AND (note=? OR note LIKE ?)",
                   (n, prefix, prefix+" · %"))


def _insert(call, section, key, note, kit=None):
    from imbot import gear_changes  # the writer uses the sheet, which draws this panel
    if section == "force_fields":
        section = "armour"
    if section not in gear_sheet.TABLES:
        return Outcome("refused", Msg("build_input"))
    table, column = gear_sheet.TABLES[section]
    if gear_changes._count(call, section) >= gear_sheet.ROW_LIMIT:
        return Outcome("refused", Msg("build_full"))
    line = gear_changes.insert_item(call, section, key)
    if isinstance(line, Outcome):
        return line
    tx = call.tx
    if kit:
        if section != "gear" and kit["qualities"]:
            tx.execute(f"UPDATE {table} SET qualities=? WHERE {column}=?", (", ".join(kit["qualities"]), line.row))
        if kit["mod"]:
            tx.execute("UPDATE im_weapons SET modifications=? WHERE weapon_id=?", (kit["mod"], line.row))
        note += " · "+kit["name"]
    tx.execute(f"UPDATE {table} SET note=? WHERE {column}=?", (note, line.row))


def equip(call):
    """Upgrade known placeholders once, including those from existing unfinished drafts."""
    from imbot import gear_changes  # sheet cycle
    tx, n = call.tx, call.character
    for number, name, note in tx.execute("SELECT gear_id,name,note FROM im_gear WHERE character_id=? "
                                         "AND entry='' AND note LIKE ? ORDER BY gear_id", (n, KIT+"%")).fetchall():
        if parts := _kit_parts(name):
            tx.execute("DELETE FROM im_gear WHERE gear_id=?", (number,))
            for part in parts:
                kit = content().creation["kit_entries"][part]
                if issue := _insert(call, kit["section"], kit["entry"], note, kit):
                    if getattr(issue.why, "code", "") == "build_full":
                        return Outcome("refused", Msg("build_kit_full"))
                    return issue
    gear_changes.settle(call)


def change(call, key, choice):
    from imbot import gear_changes  # sheet cycle
    tx, n = call.tx, call.character
    rows = bought(tx, n)
    if key == "redo":
        remove(tx, n, PURCHASE)
        tx.execute("UPDATE im_sheets SET solars=solars+? WHERE character_id=?", (sum(r[1] for r in rows), n))
        tx.execute("DELETE FROM im_purchases WHERE character_id=?", (n,))
    else:
        item = next(o for o in offers() if o.key == choice)
        limited = item.band == content().armoury["availability"][1]
        if item.cost > cash(tx, n):
            return Outcome("refused", Msg("build_money", cost=item.cost, left=cash(tx, n)))
        if limited and any(r[2] for r in rows):
            note = render("build_limited_note", name=item.name, band=item.band)
            if issue := warning(call, [Flag(note, "limited", item.name)]):
                return issue
        if item.section in ("load", "implants", "supplies", "modifications"):
            if gear_changes._count(call, "gear") >= gear_sheet.ROW_LIMIT:
                return Outcome("refused", Msg("build_full"))
            tx.execute("INSERT INTO im_gear(character_id,name,note) VALUES (?,?,?)",
                       (n, item.name, PURCHASE+" · "+render("build_kit_fit")))
        elif issue := _insert(call, item.section, item.entry, PURCHASE):
            return issue
        tx.execute("UPDATE im_sheets SET solars=solars-? WHERE character_id=?", (item.cost, n))
        tx.execute("INSERT INTO im_purchases VALUES(?,?,?,?,?)", (n, len(rows)+1, item.name, item.cost, limited))
    gear_changes.settle(call)
