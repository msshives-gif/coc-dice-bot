"""Weapon profiles and the two combat sections."""
import json
import re

from engine.table import contracts as c
from engine.table.changes import InvalidEdit, text_edit
from engine.table.journal import Line
from engine.table.outcomes import refuse, sheet_done
from engine.table.records import Need, Outcome
from engine.text.names import Names
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_typed
from eotebot import gear
from eotebot.content import content
from eotebot.sheet_rows import rows
from eotebot.dice import short_name


FIELDS = dict(weapon_name=45, weapon_skill=32, profile=49, qualities=180, weapon_note=80)


def hint(key):
    book = content()
    if key == "weapon_skill" and book.combat:
        shorts = ", ".join(row["short"] for row in book.combat.skills.values())
        text = render("hint_weapon_skill", shorts=shorts)
        return text if len(text) <= 100 else text[:99].rsplit(",", 1)[0] + "…"
    if key == "weapon_skill":
        return render("fight_missing")
    return render("gear_hint" if key == "profile" and not book.gear else "hint_" + key)


def form():
    return c.Form("weapon", "section", tuple(
        c.FormField(key, hint(key),
                    required=i < 3, maximum=limit)
        for i, (key, limit) in enumerate(FIELDS.items())))


def inputs(row):
    tags = ", ".join(k + (f" {v}" if v else "") for k, v in json.loads(row["qualities"]).items())
    profile = f"{'+' if row['adds'] else ''}{row['damage']} {row['rating'] or '-'} {row['band']}"
    if row.get("encumbrance"):
        profile += f" {row['encumbrance']}"
    return dict(weapon_name=row["name"], weapon_skill=row["skill"], profile=profile,
                qualities=tags, weapon_note=row["note"])


def values(tx, n, revision, keys, purpose):
    if purpose == "edit":
        for key in FIELDS:
            if keys is None or key in keys:
                yield c.Value(key, "", "", revision, ops={"set": c.Bounds()})
    for number, row in rows(tx, n, "weapons").items():
        for key, value in inputs(row).items():
            if keys is None or key in keys:
                ops = {"set": c.Bounds(), "clear": c.Bounds()} if purpose == "edit" else {}
                yield c.Value(key, value, value, revision, row=number, ops=ops)


def word(rows, value):
    names = Names({key: (row["label"], row.get("short") or short_name(row["label"]))
                   for key, row in rows.items()})
    return names.get(value)


def bad_profile(book, fields):
    ranged = next(v for v in book.bands.values() if v["order"] == 1)
    return InvalidEdit("profile", dict(typed=escape_typed(fields.get("profile", "")),
                                       example="6 2 " + ranged["label"],
                                       bands=", ".join(v["label"] for v in book.bands.values())))


def profile(fields, book):
    match = re.fullmatch(r"(\+?)([0-9]{1,4})\s+(-|[1-9][0-9]?)\s+(.+)", fields.get("profile", ""))
    if not match:
        raise bad_profile(book, fields)
    plus, damage, rating, reach = match.groups()
    band = word(book.bands, reach)
    load = 0
    if not band and (suffix := re.fullmatch(r"(.+?)\s+([0-9]{1,9})", reach)):
        band = word(book.bands, suffix[1])
        load = int(suffix[2])
    if not band:
        raise bad_profile(book, fields)
    return int(damage), int(bool(plus)), 0 if rating == "-" else int(rating), band, load


def tags(fields, book):
    qualities = {}
    if raw := fields.get("qualities"):
        for item in raw.split(","):
            tag = re.fullmatch(r"(.+?)(?:\s+([1-9][0-9]?))?", item.strip())
            key = tag and word(book.qualities, tag[1])
            if not key or key in qualities or bool(tag[2]) != book.qualities[key]["ranked"]:
                why = "unknown" if not key else "twice" if key in qualities else "unranked" if tag[2] else "needs_rank"
                raise InvalidEdit("quality", dict(item=escape_typed(item.strip()), why=render("fight_" + why)))
            qualities[key] = int(tag[2] or 0)
    return json.dumps(qualities)


def parse(fields, book, old=None):
    original = inputs(old) if old else {}
    if not fields.get("weapon_name"):
        raise InvalidEdit("name", {})
    if old and fields["weapon_skill"] == original["weapon_skill"]:
        skill = old["skill"]
    else:
        skill = word(book.skills, fields.get("weapon_skill", ""))
    if not skill:
        raise InvalidEdit("skill", dict(typed=escape_typed(fields.get("weapon_skill", "")),
                                        skills=", ".join(v["label"] for v in book.skills.values())))
    if old and fields["profile"] == original["profile"]:
        damage, adds, rating, band, load = (old[k] for k in ("damage", "adds", "rating", "band", "encumbrance"))
    else:
        damage, adds, rating, band, load = profile(fields, book)
    if not old or skill != old["skill"] or fields["profile"] != original["profile"]:
        close = book.skills[skill]["kind"] == "close"
        if close and book.bands[band]["order"]:
            raise InvalidEdit("close", dict(skill=book.skills[skill]["label"],
                                            engaged=next(iter(book.bands.values()))["label"]))
        if not close and adds:
            raise InvalidEdit("plus", {})
    qualities = old["qualities"] if old and fields["qualities"] == original["qualities"] else tags(fields, book)
    row = dict(name=fields["weapon_name"], skill=skill, damage=damage, adds=adds, rating=rating, band=band,
               qualities=qualities, note=fields.get("weapon_note", ""), encumbrance=load)
    for k, v in inputs(row).items():
        if len(v) > FIELDS[k]:
            raise InvalidEdit(k)
    return row


def edit(call, fields):
    book = content().combat
    if not book:
        return refuse("fight_missing")
    tx, n = call.tx, call.character
    number = fields[0].row if fields else None
    old = rows(tx, n, "weapons").get(number)
    if number is not None and not old:
        return refuse("sheet_select")
    data = inputs(old) if old else {}
    try:
        for field in fields:
            if field.key not in FIELDS or field.row != number:
                return refuse("sheet_invalid")
            data[field.key] = text_edit(field, FIELDS[field.key])
        row = parse(data, book, old)
    except InvalidEdit as error:
        box, *detail = error.args
        if detail:
            return refuse("fight_bad_" + box, **detail[0])
        return refuse("fight_too_long", box=render("field_" + box))
    return save(call, row, old)


def write_profile(tx, n, row, old=None):
    if old:
        number = old["weapon_id"]
        sets = ",".join(key + "=?" for key in row)
        tx.execute(f"UPDATE eote_weapons SET {sets} WHERE weapon_id=?", (*row.values(), number))
    else:
        fields = ("name", "skill", "damage", "adds", "rating", "band", "qualities", "note", "encumbrance")
        number = tx.execute("INSERT INTO eote_weapons(character_id,name,skill,damage,adds,rating,band,"
                            "qualities,note,encumbrance,notices) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                            (n, *(row[k] for k in fields), row.get("notices", "[]"))).lastrowid
    return [Line(k, inputs(old)[k] if old else None, v, row=number) for k, v in inputs(row).items()]


def save(call, row, old=None, *, price=0, companion=None):
    tx, n = call.tx, call.character
    lines = list(gear.charge(tx, n, price))
    lines.extend(write_profile(tx, n, row, old))
    if companion:
        lines.extend(write_profile(tx, n, companion))
    c.revise(tx, n)
    call.journal.event("equip", n, lines=tuple(lines))
    return sheet_done(n)


def listed(item):
    return dict(name=item["label"], skill=item["skill"], damage=item["damage"], adds=int(item["adds"]),
                rating=item["rating"], band=item["band"], qualities=json.dumps(item["qualities"]),
                note="", encumbrance=item["encumbrance"], notices=json.dumps(item.get("notices", [])))


def stun_profile(item):
    """pp. 157, 160–161, 166. A second firing mode carries no second load."""
    if not item.get("stun_setting"):
        return None
    book = content().combat
    row = listed(item)
    suffix = render("fight_stun_suffix")
    row["name"] = item["label"][:FIELDS["weapon_name"]-len(suffix)].rstrip() + suffix
    row["encumbrance"] = 0
    if book.bands[row["band"]]["order"] > 1:
        row["band"] = next(k for k, band in book.bands.items() if band["order"] == 1)
    tags = {k: v for k, v in item["qualities"].items()
            if not (item.get("stun_no_pierce") and book.qualities[k]["role"] == "pierce")}
    tags[next(k for k, q in book.qualities.items() if q["role"] == "stun_damage")] = 0
    row["qualities"] = json.dumps(tags)
    return row


def picks(credits):
    items = content().combat.weapons if content().combat else {}
    return c.Picks(tuple(c.Entry(key, item["label"], render("fight_price", price=item["price"]))
                         for key, item in items.items()), title=render("gear_list"), note=gear.list_note(credits))


def card(entry, guided):
    if content().combat and (item := content().combat.weapons.get(entry)):
        detail = render("fight_price", price=item["price"]) + "\n" + describe(listed(item))
        return gear.offer(item, detail, guided)


def change(call, change):
    from eotebot import sheet
    row = sheet.sheet(call.tx, call.character)
    book = content().combat
    if not book or row["variant"] != "eote":
        return refuse("gear_gone")
    return gear.purchase(call, change, row, book.weapons, book.digest, weapon=True)


def remove(call, change):
    section, n, tx = change.data["section"], call.character, call.tx
    number = change.data.get("row")
    row = rows(tx, n, section).get(number)
    if not row:
        return refuse("sheet_select")
    if section == "weapons":
        if not call.confirmed:
            from eotebot import sheet
            text = render("fight_drop", name=escape_typed(row["name"]))
            return Outcome("needs", need=Need(("discard",), text, {"revision": sheet.sheet(tx, n)["revision"]}))
        tx.execute("DELETE FROM eote_weapons WHERE weapon_id=?", (number,))
        call.journal.event("unequip", n, lines=tuple(Line(k, v, None, row=number) for k, v in inputs(row).items()))
    else:
        tx.execute("DELETE FROM eote_injuries WHERE injury_id=?", (number,))
        call.journal.event("heal", n, lines=(Line("injury", row["label"], None, row=number),))
    c.revise(tx, n)
    if section == "injuries":
        return c.Outcome("done", detail=Msg("fight_healed"))
    return sheet_done(n)


def describe(row):
    book = content().combat
    tags = []
    for key, rank in json.loads(row["qualities"]).items():
        item = book.qualities[key]
        label = item["label"] + (f" {rank}" if rank else "")
        if item["active"]:
            if item["activation"] == "standard":
                label += render("fight_active", cost=item["cost"])
            else:
                label += " · " + render("activation_" + item["activation"])
        tags.append(label)
    extra = "".join(" · " + part for part in (", ".join(tags), escape_typed(row["note"])) if part)
    return render("fight_weapon", weapon=escape_typed(row["name"]), skill=book.skills[row["skill"]]["label"],
                  damage=("+" if row["adds"] else "") + str(row["damage"]), rating=row["rating"] or "-",
                  band=book.bands[row["band"]]["label"], extra=extra) + (
                      render("gear_weapon", n=row["encumbrance"]) if row.get("encumbrance") else "")


def sections(tx, n, *, group=False, player=True):
    if content().combat:
        listed_here = player and content().combat.weapons
        intro = render("fight_editor") + "\n" + render("fight_attach")
        if player and not listed_here:
            intro = render("fight_no_list") + "\n" + intro
        yield c.Section("weapons", render("fight_weapons"), tuple(
            c.Row(i, escape_typed(row["name"]), describe(row)) for i, row in rows(tx, n, "weapons").items()),
            form="weapon", add=render("fight_add"), remove=render("fight_remove"),
            pick="weapons" if listed_here else "", pick_label=render("gear_list"),
            heading=render("fight_weapons"), intro=intro, empty=render("fight_empty"))
    if group:
        return
    saved = rows(tx, n, "injuries")
    if saved or content().combat:
        yield c.Section("injuries", render("fight_injuries"), tuple(
            c.Row(i, row["label"], render("fight_row", **{k: row[k] for k in ("label", "total", "effect")},
                                         level=row["severity"] or "—")) for i, row in saved.items()),
            remove=render("fight_heal"), heading=render("fight_injuries"), empty=render("fight_clear"))
