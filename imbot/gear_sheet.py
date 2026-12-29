"""The Weapons, Armour and Gear pages, their sections, their form values and the lists the picker offers."""
from __future__ import annotations

from engine.table import contracts as c
from engine.text.i18n import render
from engine.text.post_text import escape_markdown

from imbot import gear, talents
from imbot.content import content
from imbot.gear_content import parse_trait

PAGES = ("weapons", "armour", "gear")
ROW_LIMIT = 50  # rows in one section, so a sheet stays readable on a phone
WEAPON = ("w_name", "w_type", "w_skill", "w_damage", "w_range")
WEAPON_MORE = ("w_traits", "w_qualities", "w_modifications", "w_encumbrance", "w_note")
WEAPON_LOAD = ("w_magazine", "w_loaded", "w_spares", "w_ammunition", "w_quantity")
ARMOUR = ("a_name", "a_areas", "a_armour", "a_encumbrance", "a_traits")
ARMOUR_MORE = ("a_qualities", "a_rend", "a_field", "a_note")
ITEM = ("g_name", "g_quantity", "g_encumbrance", "g_note")
MONEY = ("solars", "sundries")
FORMS = {"weapon": WEAPON, "weapon_more": WEAPON_MORE, "weapon_load": WEAPON_LOAD, "armour": ARMOUR,
         "armour_more": ARMOUR_MORE, "item": ITEM}
ROW_KEYS = tuple(key for keys in FORMS.values() for key in keys)
TABLES = {"weapons": ("im_weapons", "weapon_id"), "armour": ("im_armour", "armour_id"), "gear": ("im_gear", "gear_id")}
FIELDS = "~fields"  # the picker's category key for force fields, kept apart from armour type names by its mark


def armoury():
    return content().armoury


def import_matches(section, name):
    """A PDF row starts with the unique catalogue match, or with a typed row."""
    shelves = (section, "force_fields") if section == "armour" else (section,)
    return [(key, item) for shelf in shelves for key, item in armoury()[shelf].items()
            if item["name"].casefold() == name.casefold()]


def starting_spares(weapon):
    return int(weapon.get("magazine") is not None and weapon["reload"] == "magazine")


def _split(row, *keys):
    out = dict(row)
    for key in keys:
        out[key] = gear.names(out[key])
    return out


def weapons(tx, character):
    rows = tx.execute("SELECT * FROM im_weapons WHERE character_id=? ORDER BY weapon_id", (character,)).fetchall()
    return [_split(row, "traits", "qualities", "modifications", "bonus") for row in rows]


def armour(tx, character):
    rows = tx.execute("SELECT * FROM im_armour WHERE character_id=? ORDER BY armour_id", (character,)).fetchall()
    return [_split(row, "traits", "qualities", "areas") for row in rows]


def items(tx, character):
    return [dict(row) for row in tx.execute("SELECT * FROM im_gear WHERE character_id=? ORDER BY gear_id", (character,))]


def strength_bonus(tx, character):
    """Strength a worn, switched-on powered suit adds (p. 140), with the suit's name, or (0, "")."""
    found = (0, "")
    for piece in armour(tx, character):
        kind = armoury()["armour_types"].get(piece["type"])
        if kind and kind["strength"] and piece["worn"] and piece["powered"] and not piece["protection"]:
            found = max(found, (kind["strength"], piece["name"]))
    return found


def scores(tx, character):
    """The characteristics as gear counts them: a powered suit's Strength is added (p. 140)."""
    stats = dict(tx.execute("SELECT short_name,score FROM im_characteristics WHERE character_id=?", (character,)))
    extra, _ = strength_bonus(tx, character)
    short = content().wound_scores["strength"]
    if extra and stats.get(short) is not None:
        stats[short] += extra
    return stats


def _money(tx, character):
    return tx.execute("SELECT solars, sundries FROM im_sheets WHERE character_id=?", (character,)).fetchone()


def benefits(tx, character):
    return [talents.effects(row) for row in talents.rows(tx, character)]


def load(tx, character):
    """Encumbrance against the limit, as the Gear page and the writes see it (pp. 122–123, 143)."""
    stats, roles = scores(tx, character), content().wound_scores
    profiled = [(row, gear.profile(row, stats, armoury())) for row in weapons(tx, character)]
    worn = [gear.weight(piece, armoury()) for piece in armour(tx, character)]
    scale = max((e.get("carry", 1) for e in benefits(tx, character)), default=1)  # p. 114
    return gear.load(profiled, worn, items(tx, character), _money(tx, character)[1],
                     stats.get(roles["strength"]), stats.get(roles["toughness"]), scale)


def _bonus_text(row):
    return "".join(f"+{short}" for short in row["bonus"][:1]) + "".join(f"/{s}" for s in row["bonus"][1:])


def skill_text(row):
    return f"{row['skill']} ({row['specialisation']})" if row["specialisation"] else row["skill"]


def _number(value):
    return "" if value is None else str(value)


def _modification_names(keys):
    return [armoury()["modifications"][key]["name"] if key in armoury()["modifications"] else key for key in keys]


def _ammo_name(key):
    data = armoury()
    found = data["ammunition"].get(key) or data["weapons"].get(key)
    return found["name"] if found else key


def ammunition_for(row):
    """The loads this weapon can take by the lists: ammunition that fits it, or what a launcher fires."""
    data = armoury()
    names = [a["name"] for a in data["ammunition"].values() if ammo_fits(row, a)]
    entry = data["weapons"].get(row["entry"])
    names += [w["name"] for w in data["weapons"].values() if gear.launches(entry, w, data)]
    return names


def ammo_fits(row, ammo):
    """By the ammunition's own list (pp. 133–134): the weapon's type, not excluded, with any trait it needs."""
    traits = gear.profile({**row, "ammunition": ""}, {}, armoury()).traits
    return ((not ammo["types"] or row["type"] in ammo["types"]) and row["entry"] not in ammo["excludes"]
            and (not ammo["needs"] or gear.has(traits, ammo["needs"])))


def form_values(tx, character):
    """Every row's typed values, as the forms show them: {(key, row): text}."""
    out = {}
    for row in weapons(tx, character):
        n = row["weapon_id"]
        damage = "" if row["damage"] is None else f"{row['damage']}{_bonus_text(row)}"
        for key, value in zip(ROW_KEYS[:15], (
                row["name"], row["type"], skill_text(row) if row["skill"] else "", damage, row["range"],
                ", ".join(row["traits"]), ", ".join(row["qualities"]), ", ".join(_modification_names(row["modifications"])),
                str(row["encumbrance"]), row["note"], _number(row["magazine"]), _number(row["loaded"]), str(row["spares"]),
                _ammo_name(row["ammunition"]), str(row["quantity"]))):
            out[key, n] = value
    for row in armour(tx, character):
        n = row["armour_id"]
        field = f"{row['protection']} / {row['overload']}" if row["protection"] else ""
        for key, value in zip(ARMOUR + ARMOUR_MORE, (
                row["name"], ", ".join(row["areas"]), _number(row["armour"]),
                f"{row['worn_encumbrance']} ({row['carried_encumbrance']})", ", ".join(row["traits"]),
                ", ".join(row["qualities"]), row["rend"], field, row["note"])):
            out[key, n] = value
    for row in items(tx, character):
        n = row["gear_id"]
        for key, value in zip(ITEM, (row["name"], str(row["quantity"]), str(row["encumbrance"]), row["note"])):
            out[key, n] = value
    return out


def value_items(tx, character, rev, put):
    """Hand read_values the gear keys: blanks for a new row, then each row's values, then the money."""
    for key in ROW_KEYS:
        put(key, None)
    for (key, row), value in form_values(tx, character).items():
        put(key, value, number=row)
    solars, sundries = _money(tx, character)
    put("solars", solars, low=0, blank=0)
    put("sundries", sundries, low=0, blank=0)


def definitions():
    return (*(c.Definition(key, "text", True) for key in ROW_KEYS),
            c.Definition("solars", "counter"), c.Definition("sundries", "counter"))


def forms(add_form):
    add_form("money", MONEY)
    for key, keys in FORMS.items():
        add_form(key, keys, when="section")


# --- rows ---------------------------------------------------------------------------------------------------------

def _traits_line(traits):
    return ", ".join(traits) or render("gear_no_traits")


def _summaries(traits):
    known = {name.casefold(): row for name, row in armoury()["traits"].items()}
    out = []
    for text in traits:
        row = known.get(parse_trait(text)[0].casefold())
        if row:
            out.append(render("gear_trait", trait=escape_markdown(text), summary=escape_markdown(row["summary"])))
    return out


def recharges(row):
    """A weapon that recharges instead of reloading (PG 85): no magazines to buy and no spares to count."""
    entry = armoury()["weapons"].get(row["entry"])
    return bool(entry) and entry["reload"] == "recharge"


def type_note(kind):
    """A weapon type's note, said to be about the type, not this one weapon."""
    return render("gear_type_note", type=escape_markdown(kind["name"]), note=escape_markdown(kind["note"]))


def _mag_text(row, shown):
    if shown.magazine is None:
        return ""
    loaded = "—" if row["loaded"] is None else row["loaded"]
    if recharges(row):
        return render("gear_charge", loaded=loaded, size=shown.magazine)
    return render("gear_magazine", loaded=loaded, size=shown.magazine, spares=row["spares"])


def weapon_row(row, stats, effects=()):
    data = armoury()
    shown = gear.profile(row, stats, data, effects)
    entry = data["weapons"].get(row["entry"])
    damage = render("gear_damage", written=shown.written,
                    total="" if shown.damage is None or not row["bonus"] else render("gear_damage_total",
                                                                                  total=shown.damage))
    head = " · ".join(part for part in (escape_markdown(skill_text(row)) if row["skill"] else "", damage) if part)
    parts = [head, escape_markdown(shown.range), _mag_text(row, shown)]
    if row["quantity"] != 1:
        parts.insert(0, render("gear_count", count=row["quantity"]))
    line = " · ".join(p for p in parts if p) + " · " + escape_markdown(_traits_line(shown.traits))
    detail = []
    if shown.blank:
        detail.append(render("gear_damage_blank", name=escape_markdown(content().characteristics[shown.blank])))
    if shown.sl:
        detail.append(render("gear_sl", sl=f"{shown.sl:+d}"))
    # What a quality, a modification or the ammunition does beyond its numbers is said here (pp. 121–122, 133–138).
    for name in row["qualities"]:
        quality = data["qualities"].get(name)
        detail.append(render("gear_part", name=escape_markdown(name),
                             note=escape_markdown(quality["summary"] if quality else render("gear_unlisted"))))
    for key in row["modifications"]:
        mod = data["modifications"].get(key)
        if not mod:
            continue
        detail.append(render("gear_part", name=escape_markdown(mod["name"]), note=escape_markdown(mod["note"] or mod["fits"])))
        if gear.fitting_problem(row, gear.profile({**row, "modifications": [], "ammunition": ""}, {}, data).traits, mod, data):
            detail.append(render("gear_fits_gm" if mod["fits"] else "gear_fits_gm_bare", name=escape_markdown(mod["name"]),
                                 fits=escape_markdown(mod["fits"].rstrip("."))))
    if row["modifications"]:
        detail.append(escape_markdown(data["gear_notes"]["fitting"]))
    ammo = data["ammunition"].get(row["ammunition"])
    payload = data["weapons"].get(row["ammunition"])
    if ammo:
        detail.append(render("gear_part", name=escape_markdown(ammo["name"]), note=escape_markdown(ammo["note"]))
                      if ammo["note"] else render("gear_ammo_loaded", name=escape_markdown(ammo["name"])))
        if not ammo_fits(row, ammo):
            detail.append(render("gear_ammo_unlisted", name=escape_markdown(ammo["name"])))
    elif payload:
        detail.append(render("gear_payload", name=escape_markdown(payload["name"])))
        if payload["note"]:
            detail.append(escape_markdown(payload["note"]))
    elif entry and entry["fires"]:
        detail.append(render("gear_payload_none"))
    detail.append(render("gear_encumbrance_each", value=shown.encumbrance))
    detail += _summaries(shown.traits)
    kind = data["weapon_types"].get(row["type"])
    if kind and kind["note"]:
        detail.append(type_note(kind))
    if kind and kind["powered"] and not row["powered"]:
        detail.append(render("gear_switched_off", traits=escape_markdown(", ".join(kind["traits"]))))
    if entry and entry["note"]:
        detail.append(escape_markdown(entry["note"]))
    if row["rolled"]:
        detail.append(render("gear_rolled_kept", result=escape_markdown(row["rolled"])))
    if row["note"]:
        detail.append(escape_markdown(row["note"]))
    if kind and kind["group"] == "explosive":
        detail.append(render("gear_count_by_hand"))
    recharge = entry and entry["reload"] == "recharge"
    actions, greyed = [], ()
    if shown.magazine is not None:
        actions.append(("reload", render("gear_recharged" if recharge else "gear_reload")))
        # A full weapon shows Reload (or Mark recharged) greyed, by the rule its press is refused by. Full is
        # decided before spares, so the spares a fill needs do not matter here.
        if gear.reload(shown.magazine, row["loaded"], row["spares"], needs=0, quantity=row["quantity"]) == "full":
            greyed = ("reload",)
    if kind and kind["powered"]:
        actions.append(("power", render("gear_switch_off" if row["powered"] else "gear_switch_on")))
    if entry and entry["table"] and not row["rolled"]:  # a table rolled for each use is never kept (PG 89)
        actions.append(("roll", render("gear_roll", table=entry["table"])))
    elif row["rolled"]:
        actions.append(("unroll", render("gear_unroll")))
    brief = " · ".join(p for p in (skill_text(row) if row["skill"] else "", render("gear_damage", written=shown.written,
                                                                                     total="")) if p)
    return c.Row(row["weapon_id"], escape_markdown(row["name"]), line, tuple(actions), tuple(detail), brief, greyed)


def _areas_text(piece):
    return ", ".join(piece["areas"])


def armour_row(piece):
    data = armoury()
    kind = data["armour_types"].get(piece["type"])
    parts, actions, detail = [], [], []
    if piece["protection"]:
        parts.append(render("gear_field", protection=piece["protection"], overload=piece["overload"]))
        parts.append(render("gear_on" if piece["powered"] else "gear_collapsed" if piece["collapsed"] else "gear_off"))
        actions.append(("power", render("gear_switch_off" if piece["powered"] else "gear_switch_repaired"
                                        if piece["collapsed"] else "gear_switch_on")))
        detail.append(escape_markdown(data["gear_notes"]["field"]))
    elif piece["armour"] is None and gear.has(piece["traits"], data["trait_roles"]["shield"]):
        shield = gear.rating(piece["traits"], data["trait_roles"]["shield"])
        parts.append(render("gear_shield", trait=escape_markdown(data["trait_roles"]["shield"]),
                            rating="—" if shield is None else shield))
    elif piece["armour"] is None:
        parts.append(render("gear_no_value"))
    else:
        value = gear.quality_armour(piece["armour"], piece["qualities"], data)
        parts.append(render("gear_cover", areas=escape_markdown(_areas_text(piece)), value=value))
    parts.append(render("gear_worn" if piece["worn"] else "gear_carried",
                        weight=gear.weight(piece, data)))
    if not piece["protection"]:
        actions.append(("wear", render("gear_take_off" if piece["worn"] else "gear_put_on")))
    if piece["armour"] is not None:  # W16: the piece worn over the others is the one wear takes
        actions.append(("outer", render("gear_under" if piece["outer"] else "gear_over")))
        if piece["outer"]:
            parts.append(render("gear_outer"))
    if kind and kind["powered"] and not piece["protection"]:
        actions.append(("power", render("gear_switch_off" if piece["powered"] else "gear_switch_on")))
        detail.append(render("gear_powered_on" if piece["powered"] else "gear_powered_off"))
        if kind["strength"]:
            detail.append(render("gear_strength_counted", strength=kind["strength"]))
    traits = gear.armour_traits(piece, data)
    if traits:
        parts.append(escape_markdown(", ".join(traits)))
    for name in piece["qualities"]:
        quality = data["qualities"].get(name)
        detail.append(render("gear_part", name=escape_markdown(name),
                             note=escape_markdown(quality["summary"] if quality else render("gear_unlisted"))))
    if piece["rend"]:
        detail.append(render("gear_rend", trait=escape_markdown(data["trait_roles"]["rend"]),
                             losses=escape_markdown(piece["rend"])))
    detail += _summaries(traits)
    if kind and kind["note"]:
        detail.append(escape_markdown(kind["note"]))
    entry = data["armour"].get(piece["entry"]) or data["force_fields"].get(piece["entry"])
    if entry and entry["note"]:
        detail.append(escape_markdown(entry["note"]))
    if piece["note"]:
        detail.append(escape_markdown(piece["note"]))
    return c.Row(piece["armour_id"], escape_markdown(piece["name"]), " · ".join(parts), tuple(actions), tuple(detail),
                 " · ".join(parts[:2]))


def item_row(item, counted=True, *, reading=False):
    parts = [render("gear_count", count=item["quantity"]) if item["quantity"] != 1 else "",
             render("gear_each", value=item["encumbrance"]),
             render("gear_worn_item", value=gear.item_weight({**item, "quantity": 1})) if item["worn"] else ""]
    if item["adds"]:
        parts.append(render("gear_adds", value=item["adds"]) if counted else render("gear_adds_not", value=item["adds"]))
    entry = armoury()["gear"].get(item["entry"])
    detail = []
    # Starting tool variants retain their exact kit label in the row note (core p. 122, Guide p. 57).
    name = item["note"].rsplit(" · ", 1)[-1] if item["note"].startswith("Starting kit · ") else ""
    kit = content().creation["kit_entries"].get(name)
    if kit and kit["entry"] == item["entry"]:
        for quality in kit["qualities"]:
            detail.append(escape_markdown(quality+" · "+armoury()["qualities"][quality]["summary"]))
        for uses in content().creation["kit_uses"]:
            if uses["name"] == name:
                detail.append(f"Kit starts with {uses['count']} uses instead of the standard supply. Track in Notes.")
    if entry and entry["note"]:
        detail.append(escape_markdown(entry["note"]))
    if not reading and item["note"]:
        detail.append(escape_markdown(item["note"]))
    actions = (("wear", render("gear_take_off" if item["worn"] else "gear_put_on")),)
    return c.Row(item["gear_id"], escape_markdown(item["name"]), " · ".join(p for p in parts if p), actions,
                 tuple(detail))


# --- pages --------------------------------------------------------------------------------------------------------

def _full(rows):
    return render("gear_full", limit=ROW_LIMIT) if len(rows) >= ROW_LIMIT else ""


def _section(key, rows, form, add, edits=(), buttons=()):
    return c.Section(key, render(f"gear_{key}_title"), tuple(rows), form, render(f"gear_{key}_none"), add,
                     render("row_remove"), pick=key, pick_label=render("gear_pick"), edits=edits, buttons=buttons,
                     full=_full(rows))


def load_line(tx, character):
    """The encumbrance against the limit, and what it brings (p. 122)."""
    weight = load(tx, character)
    if weight.limit is None:
        return weight, render("gear_load_blank", total=weight.total, which=escape_markdown(missing_limit(tx, character)))
    return weight, render("gear_load_value", total=weight.total, limit=weight.limit)


def missing_limit(tx, character):
    """The blank characteristics the encumbrance limit needs, by name."""
    roles = content().wound_scores
    return ", ".join(content().characteristics[roles[r]] for r in ("strength", "toughness")
                     if scores(tx, character).get(roles[r]) is None)


def page(tx, character, key, title, footer, pages, *, reading=False):
    def visible(rows):
        return [dict(row, note="") for row in rows] if reading else rows

    stats = scores(tx, character)
    weight, total = load_line(tx, character)
    fields = [(render("gear_load_title"), total)]
    lines = []
    if key == "weapons":
        rows = visible(weapons(tx, character))
        effects = benefits(tx, character)
        sections = (_section("weapons", [weapon_row(row, stats, effects) for row in rows], "weapon", render("gear_weapons_add"),
                             (("weapon_more", render("gear_weapon_more")), ("weapon_load", render("gear_weapon_load")))),)
    elif key == "armour":
        pieces = visible(armour(tx, character))
        cover = gear.by_location(pieces, content().hit_locations, armoury())
        fields += [(escape_markdown(place), str(found.total) if found.pieces else "—") for place, found in cover.items()]
        lines += armour_lines(pieces)
        sections = (_section("armour", [armour_row(piece) for piece in pieces], "armour", render("gear_armour_add"),
                             (("armour_more", render("gear_armour_more")),)),)
    else:
        solars, sundries = _money(tx, character)
        fields += [(render("field_solars"), str(solars)), (render("field_sundries"), str(sundries))]
        lines.append(render("gear_load_parts", weapons=weight.weapons, armour=weight.armour, gear=weight.gear,
                            sundries=weight.sundries))
        extra, suit = strength_bonus(tx, character)
        if extra:
            lines.append(render("gear_limit_strength", strength=extra, name=escape_markdown(suit)))
        lines += state_lines(tx, character)
        rows = items(tx, character)
        # W44: one worn bag adds to the limit; the others say they do not.
        best = max((item for item in rows if item["worn"] and item["adds"] and item["quantity"]),
                   key=lambda item: item["adds"], default=None)
        sections = (_section("gear", [item_row(item, item is best or not item["worn"], reading=reading)
                                      for item in rows], "item",
                             render("gear_gear_add"), buttons=(("form:money", render("form_money")),)),)
    return c.Page(title, tuple(fields), tuple(lines), footer, pages, sections)


def state_lines(tx, character):
    """The load's conditions as the sheet carries them, not as the load would bring them (p. 122)."""
    out = []
    for key in ("over", "double"):
        name = armoury()["encumbrance"][key]
        found = tx.execute("SELECT grade, load FROM im_conditions WHERE character_id=? AND name=?",
                           (character, name)).fetchone()
        if found:
            steps = content().conditions[name]["steps"]
            label = name + (f" ({steps[found['grade'] - 1]['label']})" if len(steps) > 1 else "")
            out.append(render("gear_state_held" if found["load"] else "gear_state", name=escape_markdown(label),
                              effect=escape_markdown(steps[found["grade"] - 1]["effect"])))
    return out


def armour_lines(pieces):
    """Shields, force fields and the traits of what is worn, said once each (pp. 124–125, 142)."""
    data, out, said = armoury(), [], set()
    for piece in pieces:
        if not piece["worn"]:
            continue
        for text in gear.armour_traits(piece, data):
            name = parse_trait(text)[0].casefold()
            if name not in said:
                said.add(name)
                out += _summaries([text])
        kind = data["armour_types"].get(piece["type"])
        if kind and kind["powered"] and piece["powered"] and kind["note"] and kind["name"] not in said:
            said.add(kind["name"])
            out.append(escape_markdown(kind["note"]))
    return out


# --- the picker's lists -------------------------------------------------------------------------------------------

def _price(entry):
    if entry.get("cost") is None:
        return ""
    return render("gear_price", cost=entry["cost"])


def _weapon_line(entry):
    damage = gear.damage_text(entry["damage"], entry["bonus"])
    spec = f"{entry['skill']} ({entry['specialisation']})" if entry["specialisation"] else entry["skill"]
    parts = (spec, render("gear_damage", written=damage, total=""), entry["range"],
             render("gear_size", size=entry["magazine"]) if entry["magazine"] is not None else "",
             _price(entry), entry["availability"])
    return " · ".join(p for p in parts if p)


def _armour_line(entry):
    if "protection" in entry:
        parts = (render("gear_field", protection=entry["protection"], overload=entry["overload"]), _price(entry))
    elif entry["armour"] is None:
        parts = (", ".join(entry["traits"]), _price(entry))
    else:
        parts = (render("gear_cover", areas=", ".join(entry["areas"]), value=entry["armour"]), _price(entry),
                 entry["availability"])
    return " · ".join(p for p in parts if p)


def pick_list(tx, key, character, viewer):
    data = armoury()
    if key == "weapons":
        entries = tuple(c.Entry(k, e["name"], _weapon_line(e), e["type"]) for k, e in data["weapons"].items())
        categories = tuple((name, name) for name in data["weapon_types"]
                           if any(e["type"] == name for e in data["weapons"].values()))
    elif key == "armour":
        entries = tuple(c.Entry(k, e["name"], _armour_line(e), e["type"]) for k, e in data["armour"].items())
        entries += tuple(c.Entry(k, e["name"], _armour_line(e), FIELDS) for k, e in data["force_fields"].items())
        categories = tuple((name, name) for name in data["armour_types"]
                           if any(e["type"] == name for e in data["armour"].values()))
        categories += ((FIELDS, render("gear_fields")),) if data["force_fields"] else ()
    elif key == "gear":
        entries = tuple(c.Entry(k, e["name"], " · ".join(p for p in (render("gear_each", value=e["encumbrance"]),
                                                                       _price(e), e["availability"]) if p),
                                e["category"]) for k, e in data["gear"].items())
        categories = tuple((name, name) for name in dict.fromkeys(e["category"] for e in data["gear"].values()))
    else:
        return c.Picks(())
    return c.Picks(entries, categories, render(f"gear_{key}_list"))


def pick_card(tx, key, entry, character, viewer):
    data = armoury()
    if key == "weapons" and entry in data["weapons"]:
        found = data["weapons"][entry]
        kind = data["weapon_types"][found["type"]]
        lines = [f"**{escape_markdown(found['name'])}** · {escape_markdown(found['type'])}",
                 escape_markdown(_weapon_line(found))]
        if found["magazine_cost"] is not None and found["reload"] != "recharge":
            lines.append(render("gear_magazine_cost", cost=found["magazine_cost"]))
        lines.append(render("gear_encumbrance_each", value=found["encumbrance"]))
        lines += _summaries(found["traits"])
        lines += ([type_note(kind)] if kind["note"] else []) + ([escape_markdown(found["note"])] if found["note"] else [])
        for name in found["qualities"]:
            lines.append(render("gear_part", name=escape_markdown(name),
                                note=escape_markdown(data["qualities"][name]["summary"])))
        if found["table"]:
            lines.append(render("gear_card_table", table=escape_markdown(found["table"])))
        if found["fires"]:
            lines.append(render("gear_card_launcher"))
        elif found["magazine"] is not None:
            lines.append(render("gear_card_recharge" if found["reload"] == "recharge" else "gear_card_loaded"))
        return tuple(lines)
    if key == "armour" and entry in data["armour"]:
        found = data["armour"][entry]
        kind = data["armour_types"][found["type"]]
        carried = found["carried"] if found["carried"] is not None else found["worn"]
        lines = [f"**{escape_markdown(found['name'])}** · {escape_markdown(found['type'])}",
                 escape_markdown(_armour_line(found)), render("gear_card_weight", worn=found["worn"], carried=carried)]
        lines += _summaries(found["traits"])
        lines += [escape_markdown(t) for t in (kind["note"], found["note"]) if t]
        return tuple(lines)
    if key == "armour" and entry in data["force_fields"]:
        found = data["force_fields"][entry]
        return (f"**{escape_markdown(found['name'])}**", escape_markdown(_armour_line(found)),
                render("gear_encumbrance_each", value=found["encumbrance"]),
                *([escape_markdown(found["note"])] if found["note"] else []), render("gear_card_field"))
    if key == "gear" and entry in data["gear"]:
        found = data["gear"][entry]
        lines = [f"**{escape_markdown(found['name'])}** · {escape_markdown(found['category'])}",
                 render("gear_each", value=found["encumbrance"]), escape_markdown(_price(found))]
        if found["limit"]:
            lines.append(render("gear_adds", value=found["limit"]))
        if found["note"]:
            lines.append(escape_markdown(found["note"]))
        return tuple(line for line in lines if line)
    return None
