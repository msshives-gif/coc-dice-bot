"""Weapons, armour and encumbrance as arithmetic (core pp. 121–143). W numbers identify table rulings.

Nothing here reads the database. Rows arrive as dicts with the columns of 101_im_gear.sql, lists already
split into names; `data` is the content file's armoury (imbot/gear_content.py).
"""
from __future__ import annotations

from math import ceil
from typing import NamedTuple

from imbot.gear_content import parse_trait
from imbot.wounds import bonus


def names(text):
    """A comma-separated list as stored on a row."""
    return [part.strip() for part in (text or "").split(",") if part.strip()]


def _key(text):
    """A rated trait is one trait whatever its rating; one trait with two different conditions is two."""
    name, parameter = parse_trait(text)
    return name.casefold() if not parameter or parameter.isdecimal() else text.casefold()


def _name(text):
    return parse_trait(text)[0].casefold()


def _rating(text):
    parameter = parse_trait(text)[1]
    return int(parameter) if parameter.isdecimal() else None


def merge(traits, more, adding=()):
    """Add traits. A trait already there keeps the higher rating, except one named in ``adding`` whose ratings add
    (W36: a weapon's Penetrating and its ammunition's); nothing else is replaced (W37)."""
    out = list(traits)
    adds = {name.casefold() for name in adding}
    for text in more:
        found = next((i for i, have in enumerate(out) if _key(have) == _key(text)), None)
        if found is None:
            out.append(text)
        elif _rating(text) is not None and _rating(out[found]) is not None and _name(text) in adds:
            out[found] = f"{parse_trait(out[found])[0]} ({_rating(out[found]) + _rating(text)})"
        elif _rating(text) is not None and _rating(out[found]) is not None and _rating(text) > _rating(out[found]):
            out[found] = text
    return out


def without(traits, gone):
    gone = {name.casefold() for name in gone}
    return [text for text in traits if _name(text) not in gone]


def raised(traits, name, by):
    """A modification that raises a rating (p. 138): it goes up by `by`, or the weapon gains it at `by`."""
    for i, text in enumerate(traits):
        if _name(text) == name.casefold():
            return traits[:i] + [f"{parse_trait(text)[0]} ({(_rating(text) or 0) + by})"] + traits[i+1:]
    return [*traits, f"{name} ({by})"]


def damage_text(damage, bonus):
    """Damage as written: 4+StrB, or 4+StrB/AgB where either bonus may be used (PG 79)."""
    if damage is None:
        return "–"
    return str(damage) + ("+" + "/".join(f"{short}B" for short in bonus) if bonus else "")


def launches(launcher, item, data):
    """A launcher fires an explosive of its specialisation, also one listed for it beside another (pp. 130, 136)."""
    fires = (launcher or {}).get("fires") or ""
    return bool(fires) and item is not launcher and data["weapon_types"][item["type"]]["group"] == "explosive" and (
        fires == item["specialisation"] or fires in item["also"])


def has(traits, name):
    return any(_name(text) == name.casefold() for text in traits)


def rating(traits, name):
    return next((_rating(text) for text in traits if _name(text) == name.casefold()), None)


class Profile(NamedTuple):
    damage: int | None   # with the wielder's bonus, or None for a weapon that deals no Damage
    written: str         # how the Damage is written, such as "3+StrB"
    range: str
    magazine: int | None
    traits: tuple[str, ...]
    sl: int              # SL on tests with the weapon (qualities, sights)
    encumbrance: int
    blank: str           # a characteristic the Damage needs that is blank on the sheet


def step(ranges, band, steps):
    """A range band moved up by `steps`, never past the last (W10, p. 138)."""
    if band not in ranges or not steps:
        return band
    return ranges[min(len(ranges) - 1, ranges.index(band) + steps)]


def weapon_group(weapon, data):
    kind = data["weapon_types"].get(weapon["type"])
    if kind:
        return kind["group"]
    return "ranged" if weapon.get("magazine") is not None or weapon.get("range") else "melee"


def profile(weapon, scores, data, effects=()):
    """The weapon as it is used now: qualities, modifications and the loaded ammunition applied.

    pp. 121–122 qualities; p. 126 powered types (W32); pp. 132–134 ammunition (W36, W37);
    pp. 137–138 modifications. Unknown names are skipped: the content check reports them at startup.
    """
    traits = list(weapon["traits"])
    kind = data["weapon_types"].get(weapon["type"])
    if kind and kind["powered"] and not weapon["powered"]:
        traits = without(traits, kind["traits"])  # p. 126: these hold only while switched on
    sl, encumbrance, steps, multiplier = 0, weapon["encumbrance"], 0, 1
    damage, band, magazine = weapon["damage"], weapon["range"], weapon["magazine"]
    for name in weapon["qualities"]:
        quality = data["qualities"].get(name)
        if quality:
            sl += quality["sl"]
            encumbrance += quality["encumbrance"]
            traits = without(merge(traits, [quality["weapon_trait"]] if quality["weapon_trait"] else []),
                             [quality["loses"]] if quality["loses"] else [])
    for key in weapon["modifications"]:
        mod = data["modifications"].get(key)
        if mod:
            sl += mod["sl"]
            steps += mod["range_steps"]
            multiplier *= mod["magazine_multiplier"]
            encumbrance += mod["encumbrance"]
            traits = without(merge(traits, mod["traits"]), mod["removes"])
            for item in mod["raises"]:
                traits = raised(traits, item["trait"], item["by"])
    if magazine is not None:
        magazine *= multiplier
    ammo = data["ammunition"].get(weapon["ammunition"])
    payload = data["weapons"].get(weapon["ammunition"]) if not ammo else None
    if payload:
        # A launcher fires what it is loaded with (p. 130): that item's Damage and traits, the launcher's range.
        takes = {name.casefold(): row["takes"] for name, row in data["traits"].items()}
        damage = payload["damage"]
        traits = merge(traits, [t for t in payload["traits"] if takes.get(_name(t)) != "range"])
    if ammo:
        if damage is not None:
            damage += ammo["damage"]
        band = ammo["range"] or band
        if magazine is not None and ammo["magazine"] == "half":
            magazine = ceil(magazine / 2)  # p. 134; halves are rounded up, as prices are (p. 121)
        traits = merge(traits, ammo["traits"], data.get("adding", ()))  # W36
        traits = without(traits, [item["trait"] for item in ammo["removes"]
                                  if not item["weapons"] or weapon["entry"] in item["weapons"]])
    band = step(data["ranges"], band, steps)
    bonuses = (payload or weapon)["bonus"]
    # Talent checks use the resulting traits, including losses (pp. 102, 107, 116).
    if weapon_group(weapon, data) == "melee":
        for effect in effects:
            if "agile" in effect:
                subtle, strength, agility = effect["agile"]
                if has(traits, subtle) and strength in bonuses and agility not in bonuses:
                    bonuses = [*bonuses, agility]
            if "guard" in effect:
                style, subtle, guard = effect["guard"]
                if weapon["specialisation"] == style and not has(traits, subtle):
                    traits = merge(traits, [guard])
            if "spread" in effect:
                required, spread = effect["spread"]
                if has(traits, required):
                    traits = merge(traits, [spread])
            if "rend" in effect:
                required, name, by = effect["rend"]
                if has(traits, required):
                    traits = raised(traits, name, by)
    written = damage_text(damage, bonuses)
    blank = ""
    if damage is not None and bonuses:
        # PG 79: where the wielder may choose the bonus, the higher one is the one they would use.
        known = [bonus(scores.get(short)) for short in bonuses if scores.get(short) is not None]
        if known:
            damage += max(known)
        else:
            blank, damage = bonuses[0], None
    return Profile(damage, written, band, magazine, tuple(traits), sl, max(0, encumbrance), blank)


class Cover(NamedTuple):
    total: int
    pieces: tuple[int, ...]  # the armour rows that count here


def quality_armour(value, qualities, data):
    """A quality's change to armour (pp. 121–122): a lowering stops at 1."""
    change = sum(data["qualities"][name]["armour"] for name in qualities if name in data["qualities"])
    if change < 0:
        return max(min(value, 1), value + change)
    return value + change


def armour_traits(piece, data):
    """An armour row's traits less what its flaws take away (p. 122)."""
    lost = [data["qualities"][name]["loses"] for name in piece["qualities"]
            if name in data["qualities"] and data["qualities"][name]["loses"]]
    return without(piece["traits"], lost)


def stacks(piece, data):
    """Whether this armour adds to one other piece (p. 125), by the trait the file names for it."""
    return has(armour_traits(piece, data), data["trait_roles"]["stacks"])


def rend_losses(text):
    """Stored wear losses (the `rend` role's trait), "Location 2; Location 1", as a mapping."""
    out = {}
    for part in (text or "").split(";"):
        name, _, number = part.strip().rpartition(" ")
        if name and number.isdecimal():
            out[name] = out.get(name, 0) + int(number)
    return out


def covers(piece, data):
    """The hit locations an armour row protects."""
    return {place for area in piece["areas"] if area in data["armour_areas"]
            for place in data["armour_areas"][area]["locations"]}


def by_location(pieces, locations, data):
    """Armour on each hit location from the worn pieces (pp. 125, 139, 141; W15: the book is silent on two pieces
    that do not stack, so the licensed reading, every piece worn there adds up). Wear losses lower a piece where
    they were taken, never below 0. The pieces counted are listed pieces that do not stack first."""
    out = {}
    for place in locations:
        counted = []
        for piece in pieces:
            if piece["armour"] is None or not piece["worn"] or place not in covers(piece, data):
                continue
            value = quality_armour(piece["armour"], piece["qualities"], data)
            value = max(0, value - rend_losses(piece["rend"]).get(place, 0))
            counted.append((stacks(piece, data), piece["armour_id"], value))
        counted.sort()
        out[place] = Cover(sum(value for *_, value in counted), tuple(row for _, row, _ in counted))
    return out


def outer_choices(piece_ids, pieces):
    """The pieces wear could lower first (W16, p. 125: the outermost one): a piece marked as worn over the others,
    when exactly one is; else every piece counted there, for the player to pick from when there is more than one."""
    counted = [next(piece for piece in pieces if piece["armour_id"] == row) for row in piece_ids
               if any(piece["armour_id"] == row for piece in pieces)]
    marked = [piece["armour_id"] for piece in counted if piece["outer"]]
    return tuple(marked) if len(marked) == 1 else tuple(piece["armour_id"] for piece in counted)


def weight(piece, data):
    """What an armour row adds to the load (pp. 122, 139–141): worn or carried, and powered armour switched on is 0."""
    kind = data["armour_types"].get(piece["type"])
    if piece["worn"] and kind and kind["powered"] and piece["powered"]:
        return 0  # p. 140
    base = piece["worn_encumbrance"] if piece["worn"] else piece["carried_encumbrance"]
    change = sum(data["qualities"][name]["encumbrance"] for name in piece["qualities"] if name in data["qualities"])
    return max(0, base + change)


def item_weight(item):
    """A gear row: each one counts, and a worn one counts 1 less (p. 122)."""
    each = max(0, item["encumbrance"] - 1) if item["worn"] else item["encumbrance"]
    return each * item["quantity"]


class Load(NamedTuple):
    weapons: int
    armour: int
    gear: int
    sundries: int
    limit: int | None
    state: int  # 0 within the limit, 1 above it, 2 above twice it

    @property
    def total(self):
        return self.weapons + self.armour + self.gear + self.sundries


def limit(strength, toughness, adds, scale=1):
    """StrB + TghB (p. 122), plus one worn backpack's +4 (p. 143, W44: one counts)."""
    if strength is None or toughness is None:
        return None
    return scale * bonus(strength) + bonus(toughness) + max(adds, default=0)


def state(total, highest):
    """p. 122: above the limit is the first condition, above twice the limit the second as well (W43)."""
    if highest is None:
        return 0
    return 2 if total > 2 * highest else 1 if total > highest else 0


def load(weapons, armour, gear, sundries, strength, toughness, scale=1):
    """Encumbrance against the limit. Weapons are counted as profiled, each one carried."""
    worn_adds = [item["adds"] for item in gear if item["worn"] and item["quantity"]]
    highest = limit(strength, toughness, worn_adds, scale)
    totals = (sum(w.encumbrance * row["quantity"] for row, w in weapons), sum(armour),
              sum(map(item_weight, gear)), sundries)
    return Load(*totals, highest, state(sum(totals), highest))


def reload(magazine, loaded, spares, *, needs=1, quantity=1):
    """W31: a reload refills the magazine and uses one spare; loose rounds are not tracked (pp. 132, 209).

    A magazine multiplied by a modification takes that many spares to fill (p. 137).
    """
    if magazine is None:
        return "no_magazine"
    if not quantity:
        return "none_carried"
    if loaded is not None and loaded >= magazine:
        return "full"
    if spares < needs:
        return "no_spare"
    return None


def spares_needed(weapon, data):
    """How many spare magazines one reload uses: the product of the modifications' multipliers (p. 137)."""
    needed = 1
    for key in weapon["modifications"]:
        if key in data["modifications"]:
            needed *= data["modifications"][key]["magazine_multiplier"]
    return needed


def fitting_problem(weapon, traits, mod, data):
    """Why this modification does not fit this weapon, or "" (p. 137: each lists what it fits): "type", "kind" (its
    group) or "traits". The GM's discretion (p. 138) reaches the group and the traits, never the type."""
    group = weapon_group(weapon, data)
    if mod["types"] and weapon["type"] not in mod["types"]:
        return "type"
    if group not in mod["groups"]:
        return "kind"
    if any(not has(traits, name) for name in mod["needs"]) or any(has(traits, name) for name in mod["without"]):
        return "traits"
    return ""
