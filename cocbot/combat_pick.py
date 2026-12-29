"""The weapon picked for a weapon-skill roll, before the dice (docs/ROLLS.md "Combat").

A participant's or a personal investigator's roll of a weapon skill (a Fighting or Firearms skill, Bow, Throw: a skill
cocbot.combat.family names; never Dodge or an ordinary skill) is asked first which weapon: one of the sheet's weapons
for that skill, unarmed (Brawl), one from the weapons list (cocbot.weapon_list), or none. /check weapon: answers it up
front. The pick is stored with the roll (combat_picks, migration 130) once per roll chain, keyed by the chain's first
roll, so a talent's replacement roll, a Luck spend and every later reader see the same weapon. Every reader takes the
weapon from here: the malfunction number, the chainsaw's doubled fumble, the damage, the range line, Push.

A pick keeps the weapon's values as they were at the roll (a list weapon's for the roller's ruleset). The ammunition
count is the one exception: a sheet weapon's count is read from the sheet when a round comes off (as before).
No Discord here: apps/discord_bot/play/combat/weapon_pick_views.py asks the question.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass, replace
from typing import List, Optional

from engine.errors import InvalidState
from engine.table.records import Option
from engine.text.i18n import Msg
from cocbot.characters.sheet_values import Weapon, load_weapons

SHEET, LIST, UNARMED, NONE = "sheet", "list", "unarmed", "none"
UNARMED_SKILL = "brawl"         # unarmed fighting is Brawl (Keeper Rulebook p. 64)
SHEET_PREFIX, LIST_PREFIX = "w", "list:"


@dataclass(frozen=True)
class Pick:
    """The weapon a roll was made with. source: sheet, list, unarmed or none; the values are those at the roll."""
    source: str
    name: str = ""
    weapon_id: Optional[int] = None
    list_id: Optional[str] = None
    skill: Optional[str] = None
    damage: Optional[str] = None
    attacks: Optional[str] = None
    range: Optional[str] = None
    ammo: Optional[str] = None
    malfunction: Optional[int] = None
    impales: Optional[int] = None
    db_share: Optional[str] = None
    listed: bool = False        # a sheet weapon reached through the list's entry of its name
    dual: bool = False          # made under the dual-wielding option (Pulp Cthulhu p. 71)
    long_weapon: bool = False   # K p. 127. Older rolls gave the die to every weapon.

    @property
    def armed(self) -> bool:
        """A weapon that deals damage (unarmed too); False for none."""
        return self.source != NONE

    def weapon(self):
        """The pick as a sheet weapon (cocbot.characters.sheet_values.Weapon) for the damage code; None when unarmed or
        none. A list weapon's id is 0 (it is on no sheet)."""
        if self.source not in (SHEET, LIST):
            return None
        return Weapon(int(self.weapon_id or 0), self.name, self.skill or "", self.damage, self.attacks, self.range,
                      self.ammo, self.malfunction, self.impales, self.db_share)


def modern_game(plan) -> bool:
    return bool(plan.campaign and plan.rules.modern_game and (plan.context or plan.target.kind == "numeric"))


def check_era(plan, pick) -> None:
    from cocbot import weapon_list as WL
    if pick.source == LIST:
        WL.require(WL.get(pick.list_id), modern_game(plan), _ruleset(plan))


def needs(conn: sqlite3.Connection, plan) -> bool:
    """The plan is a weapon-skill roll by an investigator, so the weapon is asked before the dice."""
    from cocbot import combat as C
    t = plan.target
    if t.kind != "skill" or t.investigator is None:
        return False
    # Both skills have period list entries as well as modern ones.
    return t.key in ("artillery", "demolitions") or C.family(conn, t.key) is not None


def _ruleset(plan) -> Optional[str]:
    inv = plan.target.investigator
    return getattr(inv, "ruleset", None) if inv is not None else plan.rules.ruleset


def check_options(tx=None, character=None):
    """The available sheet rows by skill, and the actions each counted row supports."""
    from cocbot import combat_ammo as ammo  # ammunition uses the saved Pick
    if character is None:
        return ()
    skills = {}
    options = []
    for row in load_weapons(tx, character):
        skills.setdefault(row.skill_key, []).append(row.id)
        if not ammo.reload_blocked(tx, row):
            mode = ammo.reload_mode(tx, row)
            options.append(Option(f"reload_{row.id}", row.name, "choice", None,
                                  (0, 1, 2) if mode == "loose" else (0,)))
    return tuple(Option(key, key, "choice", None, tuple(ids)) for key, ids in skills.items()) + tuple(options)


def menu_picks(tx, character, skill, options):
    """Use the declared order and keep the displayed values for the later same-weapon check."""
    rows = {w.id: w for w in sheet_weapons(tx, character, skill)}
    return [from_sheet(rows[key]) for opt in options if opt.key == skill for key in opt.choices]


def sheet_weapons(conn: sqlite3.Connection, investigator_id: int, skill_key: str) -> list:
    return [w for w in load_weapons(conn, int(investigator_id)) if w.skill_key == skill_key]


def from_sheet(w) -> Pick:
    from cocbot import weapon_list as WL
    return Pick(SHEET, w.name, int(w.id), None, w.skill_key, w.damage, w.attacks, w.range, w.ammo,
                None if w.malfunction is None else int(w.malfunction), w.impales, w.db_share,
                long_weapon=WL.long_weapon(w.skill_key, w.name))


def from_list(entry: dict, ruleset: Optional[str], lang: str) -> Pick:
    """A weapons-list entry as picked: its values for the ruleset (cocbot.weapon_list.sheet_fields, the writer's own)."""
    from cocbot import weapon_list as WL
    f = WL.sheet_fields(entry, ruleset, lang)
    imp = f.get("impales")
    return Pick(LIST, str(f["name"]), None, entry["id"], str(f["skill"]), f.get("damage"), f.get("attacks"),
                f.get("weapon_range"), f.get("ammo"), None if f.get("malfunction") is None else int(f["malfunction"]),
                None if imp is None else (1 if imp in ("yes", 1, True) else 0), f.get("db_share"),
                long_weapon=WL.long_weapon(f["skill"], f["name"], entry))


def list_skill(entry: dict, ruleset: Optional[str]) -> str:
    from cocbot import weapon_list as WL
    return str(WL.values(entry, ruleset)["skill"])


def check_list_skill(entry: dict, ruleset: Optional[str], skill_key: str, lang: str = "en") -> None:
    """A list weapon used with another skill than the one rolled is refused in words naming the skill to roll."""
    own = list_skill(entry, ruleset)
    if own != skill_key:
        from cocbot import weapon_list as WL
        v = WL.values(entry, ruleset)
        raise InvalidState(Msg("b15w_wrong_skill", weapon={"en": v["en"], "zh": v["zh"]}, skill=own))


def resolve(conn: sqlite3.Connection, plan, value: str, lang: str = "en") -> Pick:
    """The pick a typed or chosen value names for this plan: "w<id>" or a sheet weapon's name (the roller's sheet
    weapons for the skill), "unarmed" (Brawl), "list:<id>" or a list weapon's name or id. A list weapon for another
    skill is refused naming the skill to roll; a weapon on a roll that is neither a weapon skill nor a number is
    refused. Raises InvalidState in words."""
    from cocbot import weapon_list as WL
    t = plan.target
    text = str(value or "").strip()
    modern = modern_game(plan)
    ruleset = _ruleset(plan)
    if t.kind == "skill" and needs(conn, plan):
        ws = sheet_weapons(conn, t.investigator.id, t.key)
        low = text.casefold()
        if text.startswith(SHEET_PREFIX) and text[1:].isdigit():
            hit = next((w for w in ws if w.id == int(text[1:])), None)
        else:
            matches = [w for w in ws if w.name.strip().casefold() == low]
            if len(matches) > 1:
                raise InvalidState(Msg("weapon_ambiguous"))
            hit = next(iter(matches), None)
        if hit is not None:
            return from_sheet(hit)
        if low in (UNARMED, "unarmed", "徒手") and t.key == UNARMED_SKILL:
            return Pick(UNARMED, "", skill=UNARMED_SKILL, damage="1D3+DB")
    entry = list_entry(text, modern, ruleset)
    if entry is not None:
        # An exact alias can name a gun added under its full catalogue name
        # (e.g. AK-47 or AKM). Explicit list picks still require the switch.
        if (t.kind == "skill" and t.investigator is not None and not text.startswith(LIST_PREFIX) and WL.named(entry, text)
                and list_skill(entry, ruleset) == t.key and not WL.offered(entry, modern, ruleset)):
            owned = from_list_or_sheet(conn, t.investigator.id, entry, ruleset, lang)
            if owned.source == SHEET:
                return owned
        WL.require(entry, modern, ruleset)
    elif not modern:
        matches = WL.search(text)
        if matches and not WL.available(matches, modern, ruleset):
            raise InvalidState(Msg("fx17b2_modern"))
    if t.kind != "numeric" and not needs(conn, plan):
        raise InvalidState(Msg("b15w_not_weapon_skill", skill=t.label))
    if entry is None:
        raise InvalidState(Msg("b15w_unknown_weapon", text=text[:60]))
    if t.kind == "skill":
        check_list_skill(entry, ruleset, t.key, lang)
        return from_list_or_sheet(conn, t.investigator.id, entry, ruleset, lang)
    return from_list(entry, ruleset, lang)


def from_list_or_sheet(conn: sqlite3.Connection, investigator_id: Optional[int], entry: dict, ruleset: Optional[str],
                       lang: str) -> Pick:
    """(the bot's own reading): a list weapon the sheet already holds IS the sheet's weapon: a sheet
    weapon for the entry's skill whose name is the entry's English or Chinese name or blast alias (no list id; the
    same test as the add-to-sheet offer's) is picked as that sheet weapon (its count, its refusal when empty), marked
    listed. Otherwise the list weapon."""
    from cocbot import weapon_list as WL
    pick = from_list(entry, ruleset, lang)
    if investigator_id is None:
        return pick
    v = WL.values(entry, ruleset)
    names = {str(v["en"]).strip().casefold(), str(v["zh"]).strip().casefold()}
    hit = next((w for w in sheet_weapons(conn, int(investigator_id), pick.skill or "")
                if w.name.strip().casefold() in names or (WL.blast_radius(entry) and WL.named(entry, w.name))), None)
    if hit is None:
        return pick
    return replace(from_sheet(hit), listed=True)


def list_entry(text: str, modern: bool = False, ruleset: Optional[str] = None) -> Optional[dict]:
    """The weapons-list entry a value names: "list:<id>", an id, a whole English or Chinese name, else the one entry a
    search finds (None: none, or several)."""
    from cocbot import weapon_list as WL
    t = str(text or "").strip()
    if t.startswith(LIST_PREFIX):
        return WL.get(t[len(LIST_PREFIX):])
    e = WL.get(t)
    if e is not None and WL.offered(e, modern, ruleset):
        return e
    matches = WL.search(t)
    found = WL.available(matches, modern, ruleset) or matches
    exact = [w for w in matches if WL.named(w, t)]
    if exact:
        found = WL.available(exact, modern, ruleset) or exact
    return found[0] if len(found) == 1 else e


def unarmed_allowed(skill_key: Optional[str]) -> bool:
    return skill_key == UNARMED_SKILL


def store(conn: sqlite3.Connection, roll_id: int, pick: Optional[Pick]) -> None:
    """Inside the roll's transaction: the pick of a new roll (the first of its chain)."""
    if pick is None:
        return
    from engine.storage.questions import record_choice_test
    record_choice_test(conn, roll_id)
    snap = {k: v for k, v in asdict(pick).items() if k not in ("source", "name", "weapon_id", "list_id", "listed")}
    conn.execute("INSERT OR IGNORE INTO combat_picks (roll_id, source, weapon_id, list_id, name, snapshot_json) "
                 "VALUES (?,?,?,?,?,?)", (int(roll_id), pick.source, pick.weapon_id, pick.list_id, pick.name or "",
                                          json.dumps(snap, ensure_ascii=False, sort_keys=True)))


def of_roll(conn: sqlite3.Connection, roll_id: Optional[int]) -> Optional[Pick]:
    """The pick of the roll's chain (read at its first roll); None: the roll was made without the question (not a
    weapon skill, or a path that does not ask)."""
    if roll_id is None:
        return None
    from cocbot.pulp.roll_talents import chain
    root = chain(conn, int(roll_id))[0]
    r = conn.execute("SELECT source, weapon_id, list_id, name, snapshot_json FROM combat_picks WHERE roll_id=?",
                     (int(root),)).fetchone()
    if r is None:
        return None
    snap = json.loads(r[4] or "{}")
    fields = {k: snap.get(k) for k in ("skill", "damage", "attacks", "range", "ammo", "malfunction", "impales",
                                       "db_share")}
    return Pick(r[0], r[3] or "", None if r[1] is None else int(r[1]), r[2], **fields, dual=bool(snap.get("dual")),
                long_weapon=bool(snap.get("long_weapon")))


def live_weapon(conn: sqlite3.Connection, investigator_id: Optional[int], pick: Optional[Pick]):
    """The sheet weapon a sheet pick names, as the sheet holds it now (its ammunition count); None when it is gone or the
    pick is not from the sheet."""
    if pick is None or pick.source != SHEET or investigator_id is None or pick.weapon_id is None:
        return None
    return next((w for w in load_weapons(conn, int(investigator_id)) if w.id == pick.weapon_id), None)


def _what(p: Pick) -> tuple:
    return (p.name, p.skill, p.damage, p.attacks, p.range, p.malfunction, p.impales, p.db_share)


def same_weapon(pick: Pick, live) -> bool:
    """The sheet weapon ``live`` is still the weapon ``pick`` was drawn from (every value but its
    ammunition count, which play changes)."""
    return live is not None and _what(from_sheet(live)) == _what(pick)


def check_live(conn: sqlite3.Connection, investigator_id: Optional[int], pick: Optional[Pick]) -> None:
    """Before a roll is made with a sheet pick, its row is read again: gone, or edited since it was
    picked, the roll is refused in words (InvalidState) and nothing is written."""
    if pick is None or pick.source != SHEET or investigator_id is None or pick.weapon_id is None:
        return
    if not same_weapon(pick, live_weapon(conn, investigator_id, pick)):
        raise InvalidState(Msg("fx15w_weapon_changed", weapon=pick.name))


def check_replaced(conn: sqlite3.Connection, investigator_id: Optional[int], pick: Optional[Pick]) -> None:
    """Before a talent's replacement of a roll made with a sheet pick, the pick's row is read again:
    gone, or no longer the weapon the pick stored (its name and skill), the replacement is refused in words
    (InvalidState) and nothing is written."""
    if pick is None or pick.source != SHEET or investigator_id is None or pick.weapon_id is None:
        return
    live = live_weapon(conn, investigator_id, pick)
    if live is None or (live.name, live.skill_key) != (pick.name, pick.skill):
        raise InvalidState(Msg("fx15y_weapon_changed", weapon=pick.name))


def on_sheet(conn: sqlite3.Connection, investigator_id: int, pick: Pick) -> bool:
    """A weapon of that name for that skill is on the sheet."""
    from cocbot import weapon_list as WL
    entry = WL.get(pick.list_id or "")
    ws = sheet_weapons(conn, investigator_id, pick.skill or "")
    if WL.blast_radius(entry):
        return any(WL.named(entry, w.name) for w in ws)
    return any(w.name.strip().casefold() == (pick.name or "").strip().casefold() for w in ws)


def list_for_skill(skill_key: str, ruleset: Optional[str]) -> List[dict]:
    from cocbot import weapon_list as WL
    return [w for w in WL.weapons() if list_skill(w, ruleset) == skill_key]


__all__ = ["LIST", "NONE", "Pick", "SHEET", "UNARMED", "check_list_skill", "check_live", "check_replaced", "same_weapon", "from_list", "from_list_or_sheet", "from_sheet", "list_entry",
           "list_for_skill", "live_weapon", "needs", "of_roll", "on_sheet", "resolve", "sheet_weapons", "store",
           "unarmed_allowed"]
