"""Pulp Cthulhu book data: archetypes, talents, roll tables and the occupation file.

Pure module: reads the JSON files under ``data/pulp/`` and resolves skill keys against
``skill_defs``. No Discord, no database writes. The files hold names, numbers and
own-words summaries only (see docs/PULP.md).
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple, Union

from engine.config import private_path, settings
from engine.text.i18n import render

CHARACTERISTICS = ("STR", "CON", "SIZ", "DEX", "APP", "INT", "POW", "EDU")
GROUP_TOKENS: Dict[str, str] = {
    "@combat": "combat",
    "@shooting": "shooting",
    "@craft": "craft",
    "@science": "science",
    "@psychic": "psychic",
}
EFFECT_KEYS = ("healing_per_day", "luck_recovery_bonus", "starting_skill", "unlocks", "psychic_costs", "damage_reduction")
# a psychic power's magic-point cost (Psychic Power's "psychic_costs"): dice like 1D6+1, a number, or "varies"
# (the amount depends on the task: the player enters it); "push": the extra cost of a pushed roll, when one is given.
PSYCHIC_COST_RE = r"^(?:[1-9]D[1-9][0-9]*(?:\+[1-9][0-9]?)?|[1-9][0-9]?|varies)$"
# Talent parts (docs/PULP.md "Talents in play"): one object per separately taggable effect.
PART_MODES = ("auto", "manual", "creation")       # the bot applies it / the table applies it / acts at creation
PART_MOMENTS = ("talent_luck", "wound", "sanity_loss", "heal", "luck_recovery", "talent_add",
                "any_skill_check")                 # plus check:<SUBJECT>; any_skill_check: every skill /check
ANY_SKILL_CHECK = "any_skill_check"
CHECK_PREFIX = "check:"
CHECK_EXTRA_SUBJECTS = ("SAN", "LUCK")           # besides skill keys and the eight characteristics
PART_APPLY = ("bonus_die", "easier", "drop_penalty")
PART_FIELDS = ("id", "mode", "text", "on", "apply", "declare", "luck", "on_fail", "no_improvement", "how", "except",
               "resource", "label", "versus", "fail_san", "fail_bout", "chosen")
# what a talent asks for when it is taken (talents.json "choice"), stored in investigator_talents.note:
# "skill" one skill key of its "from" tokens; "lore" a Lore specialization's name; "text" a short free text.
CHOICE_KINDS = ("skill", "lore", "text")
# A manual part whose "how" has someone change one of the hero's resources names it: the line then
# says who changes it, the Keeper for a hero in a campaign, the player outside one.
PART_RESOURCES = ("hp", "mp", "san", "luck")
LABEL_MAX = 40                                    # a part's label fits a button beside the talent's name
# Named rolls on a characteristic that /check tells apart from the characteristic itself (CheckTarget.alias):
# a part's "except" lists the ones it does not cover (Sharp Witted: INT, but not Idea).
NAMED_ROLLS: Dict[str, str] = {"idea": "INT", "know": "EDU"}
SLOT_KINDS = ("fixed", "choose", "any")


def data_dir() -> Path:
    return private_path(settings.DATA_DIR / "pulp")


def occupations_path() -> Path:
    """The Pulp occupation catalogue (same schema as data/occupations/occupations.json)."""
    return private_path(data_dir() / "occupations.json")


@dataclass(frozen=True)
class Archetype:
    key: str
    code: int  # Published preview address. Assign an unused code to each new entry and never renumber.
    name: str
    page: int
    core: Tuple[str, ...]
    bonus_points: int
    skills: Tuple[str, ...]
    talent_count: int
    required_talents: Tuple[str, ...]
    recommended_talents: Tuple[str, ...]
    suggested_occupations: Tuple[str, ...]
    special: Optional[str]
    issues: Tuple[str, ...]
    traits: Tuple[str, ...] = ()            # the suggested traits, names only (book pp. 15-22)
    non_believer: bool = False              # always starts as a non-believer (Scholar, p. 21)


@dataclass(frozen=True)
class Part:
    """One separately taggable effect of a talent (data/pulp talents.json, tables.json insane_talents).

    ``mode``: auto (the bot applies it), manual (the table applies it) or creation (acts when the hero is
    made). ``on``: the moments it matters (PART_MOMENTS, or "check:<SUBJECT>"). For a manual part on a
    check, ``apply`` (bonus_die / easier / drop_penalty; two entries: the Keeper chooses), ``declare`` (said
    before the roll: it has a cost or a risk), ``luck`` (its Luck cost), ``on_fail`` (the consequence of a
    failed roll) and ``no_improvement`` (a success through it earns no improvement check, p. 62).
    ``how``: what the player does by hand when there is no ``apply``. ``except_aliases`` (data key "except"):
    named rolls (NAMED_ROLLS) its check moments do not cover, e.g. an INT part that is not for Idea rolls.
    ``resource``: the hero resource (PART_RESOURCES) its ``how`` has someone change. ``label``: a short name
    in our own words for the part, required when the talent has two or more parts a player can declare or apply.
    ``versus``: for a declared part, the number its roll is judged against by hand (Insane language: 75); the
    consequence line follows the roll's number against it at the required difficulty. A declared part with no
    ``apply`` changes nothing on the dice: declaring it records it, so its ``on_fail`` is shown on a failure."""
    id: str
    mode: str
    text: str
    on: Tuple[str, ...] = ()
    apply: Tuple[str, ...] = ()
    declare: bool = False
    luck: Optional[int] = None
    on_fail: Optional[str] = None
    no_improvement: bool = False
    how: Optional[str] = None
    except_aliases: Tuple[str, ...] = ()
    resource: Optional[str] = None
    label: Optional[str] = None       # tells two parts of one talent apart wherever a player chooses
    versus: Optional[int] = None      # the number a declared part's roll is judged against by hand
    fail_san: Optional[int] = None    # the fixed Sanity its failure costs (applied with the bout)
    fail_bout: bool = False           # its failure calls for a bout of madness
    chosen: bool = False              # on a check only of the skill the talent's choice names, once chosen

    @property
    def subjects(self) -> Tuple[str, ...]:
        """The check subjects of its "check:" moments, in order."""
        return tuple(m[len(CHECK_PREFIX):] for m in self.on if m.startswith(CHECK_PREFIX))


def _parts(raw: Optional[Iterable[dict]]) -> Tuple[Part, ...]:
    """Parts as loaded (lenient: ``validate`` reports what is wrong)."""
    out = []
    for p in raw or ():
        out.append(Part(
            id=str(p.get("id", "")), mode=str(p.get("mode", "")), text=str(p.get("text", "")),
            on=tuple(p.get("on", ())), apply=tuple(p.get("apply", ())), declare=bool(p.get("declare", False)),
            luck=p.get("luck"), on_fail=p.get("on_fail"), no_improvement=bool(p.get("no_improvement", False)),
            how=p.get("how"), except_aliases=tuple(p.get("except", ())), resource=p.get("resource"),
            label=p.get("label"), versus=p.get("versus"),
            fail_san=p.get("fail_san"), fail_bout=bool(p.get("fail_bout", False)), chosen=bool(p.get("chosen", False)),
        ))
    return tuple(out)


def _subjects(parts: Iterable[Part], mode: str) -> Tuple[str, ...]:
    return tuple(dict.fromkeys(s for p in parts if p.mode == mode for s in p.subjects))


@dataclass(frozen=True)
class Talent:
    key: str
    name: str
    table: str
    roll: int
    page: int
    summary: str
    luck_cost: Union[None, int, str]
    effects: Dict[str, Any] = field(compare=False, hash=False)
    issues: Tuple[str, ...] = ()
    parts: Tuple[Part, ...] = ()
    choice: Optional[Dict[str, Any]] = field(default=None, compare=False, hash=False)   # (CHOICE_KINDS)

    # Derived from the parts (the one source): the check subjects of its automatic parts (the bonus die
    # the bot adds) and of its manual parts (shown, never applied).
    @property
    def bonus_die(self) -> Tuple[str, ...]:
        return _subjects(self.parts, "auto")

    @property
    def reminder(self) -> Tuple[str, ...]:
        return _subjects(self.parts, "manual")


# what a table entry sets in motion, as data (docs/PULP.md "Table results carried through").
TABLE_DICE_UNITS = ("rounds", "minutes", "hours", "days", "years", "hp", "san", "pow")
TABLE_CHANGE_FIELDS = ("hp", "mp", "san", "pow")
TABLE_PICKS = ("phobia", "mania")


@dataclass(frozen=True)
class TableDice:
    """Dice the entry names, rolled when it comes up: ``roll`` (e.g. 1D10) and what the number is (``unit``)."""
    id: str
    roll: str
    unit: str


@dataclass(frozen=True)
class TableChange:
    """A change to a number the bot holds: ``sign`` times the dice ``dice`` rolled, or ``halve`` (current HP halved)."""
    field: str
    sign: int = -1
    dice: Optional[str] = None
    halve: bool = False


@dataclass(frozen=True)
class TableCondition:
    """A state that lasts, added as a Keeper-panel condition: ``label`` (own words), the rolled duration ``dice``,
    and ``pick`` when the Keeper names which phobia or mania."""
    label: str
    dice: Optional[str] = None
    pick: Optional[str] = None


@dataclass(frozen=True)
class TableEntry:
    low: int
    high: int
    name: str
    summary: str
    parts: Tuple[Part, ...] = ()          # insane talents only
    dice: Tuple[TableDice, ...] = ()
    changes: Tuple[TableChange, ...] = ()
    condition: Optional[TableCondition] = None
    luck_roll: bool = False               # the result names a Luck roll (Robbed): its press is offered


@dataclass(frozen=True)
class RollTable:
    key: str
    name: str
    page: int
    die: str
    entries: Tuple[TableEntry, ...]


@lru_cache(maxsize=None)
def _raw(name: str) -> dict:
    data = json.loads(private_path(data_dir() / name).read_text(encoding="utf-8"))
    if data.get("schema") != 1:
        raise ValueError(f"{name}: unsupported schema {data.get('schema')}")
    if name == "tables.json":
        # Keep both the typed entries and the localized table posts on the same catalog meanings.
        for key in ("phobias", "manias"):
            for row in data["tables"][key]["entries"]:
                code = f"fx18y_{key}_{row['roll'][0]}"
                row["summary"] = render(code, "en")
                row["zh"]["summary"] = render(code, "zh")
    return data


def _check_archetype_codes(entries: Iterable[dict]) -> None:
    seen = set()
    for entry in entries:
        code = entry.get("code")
        if type(code) is not int or not 1 <= code <= 255:
            raise ValueError(f"archetype {entry['key']}: code must be an integer from 1 to 255")
        if code in seen:
            raise ValueError(f"archetype {entry['key']}: duplicate code {code}")
        seen.add(code)


@lru_cache(maxsize=None)
def _archetypes() -> Tuple[Archetype, ...]:
    entries = _raw("archetypes.json")["archetypes"]
    _check_archetype_codes(entries)
    out = []
    for a in entries:
        t = a["talents"]
        out.append(Archetype(
            key=a["key"], code=a["code"], name=a["name"], page=int(a["page"]), core=tuple(a["core"]),
            bonus_points=int(a["bonus_points"]), skills=tuple(a["skills"]), talent_count=int(t["count"]),
            required_talents=tuple(t["required"]), recommended_talents=tuple(t["recommended"]),
            suggested_occupations=tuple(a["suggested_occupations"]), special=a.get("special"),
            issues=tuple(a.get("issues", [])), traits=tuple(a.get("traits", [])),
            non_believer=bool(a.get("non_believer")),
        ))
    return tuple(out)


@lru_cache(maxsize=None)
def _talents() -> Tuple[Talent, ...]:
    return tuple(
        Talent(
            key=t["key"], name=t["name"], table=t["table"], roll=int(t["roll"]), page=int(t["page"]),
            summary=t["summary"], luck_cost=t["luck_cost"], effects=dict(t.get("effects", {})),
            issues=tuple(t.get("issues", [])), parts=_parts(t.get("parts")), choice=t.get("choice"),
        )
        for t in _raw("talents.json")["talents"]
    )


@lru_cache(maxsize=None)
def _tables() -> Tuple[RollTable, ...]:
    out = []
    for key, t in _raw("tables.json")["tables"].items():
        entries = tuple(TableEntry(int(e["roll"][0]), int(e["roll"][1]), e["name"], e["summary"],
                                   _parts(e.get("parts")),
                                   tuple(TableDice(str(d["id"]), str(d["roll"]), str(d["unit"]))
                                         for d in e.get("dice", ())),
                                   tuple(TableChange(str(c["field"]), int(c.get("sign", -1)), c.get("dice"),
                                                     bool(c.get("halve", False))) for c in e.get("changes", ())),
                                   (TableCondition(str(e["condition"]["label"]), e["condition"].get("dice"),
                                                   e["condition"].get("pick")) if e.get("condition") else None),
                                   luck_roll=bool(e.get("luck_roll", False)))
                        for e in t["entries"])
        out.append(RollTable(key=key, name=t["name"], page=int(t["page"]), die=t["die"], entries=entries))
    return tuple(out)


def archetypes() -> Dict[str, Archetype]:
    return {a.key: a for a in _archetypes()}


def talents() -> Dict[str, Talent]:
    return {t.key: t for t in _talents()}


def tables() -> Dict[str, RollTable]:
    return {t.key: t for t in _tables()}


def archetype(key: str) -> Optional[Archetype]:
    return archetypes().get(key)


def archetype_key(code: int) -> str:
    for entry in archetypes().values():
        if entry.code == code:
            return entry.key
    raise ValueError("Unknown archetype code")


def talent(key: str) -> Optional[Talent]:
    return talents().get(key)


def _skill_rows(conn: sqlite3.Connection) -> List[Tuple[str, str]]:
    # catalogue skills only: a specialization players named (migration 104) is no group member here; the lists
    # about one investigator add that investigator's own (cocbot.specializations.held)
    return [(r[0], r[1]) for r in conn.execute("SELECT key, category_key FROM skill_defs WHERE parent_key IS NULL "
                                               "ORDER BY key")]


def expand_skills(tokens: Iterable[str], conn: sqlite3.Connection) -> List[str]:
    """Skill keys for a list of keys and group tokens (``@combat`` = every combat skill).

    Order is kept, duplicates dropped. A plain key is passed through unchecked; an
    unknown group token raises ValueError.
    """
    rows = _skill_rows(conn)
    out: List[str] = []
    for tok in tokens:
        if tok.startswith("@"):
            if tok not in GROUP_TOKENS:
                raise ValueError(f"unknown skill group {tok}")
            keys = [k for k, cat in rows if cat == GROUP_TOKENS[tok]]
        else:
            keys = [tok]
        for k in keys:
            if k not in out:
                out.append(k)
    return out


def _tiles(ranges: Iterable[Tuple[int, int]], n: int) -> bool:
    expected = 1
    for lo, hi in sorted(ranges):
        if lo != expected or hi < lo:
            return False
        expected = hi + 1
    return expected == n + 1


def _die_size(die: str) -> Optional[int]:
    m = re.fullmatch(r"1D(\d+)", die or "")
    return int(m.group(1)) if m else None


def _dupes(keys: List[str]) -> List[str]:
    seen, out = set(), []
    for k in keys:
        if k in seen and k not in out:
            out.append(k)
        seen.add(k)
    return out


def validate(conn: sqlite3.Connection) -> List[str]:
    """Problems in the Pulp data files, checked against this database's skill_defs.

    Unknown skills are reported as ``<where>: unknown skill '<key>'`` (group tokens
    with no skills in their category the same way), so callers can filter by key.
    """
    rows = _skill_rows(conn)
    known = {k for k, _ in rows}
    categories = {c for _, c in rows}
    problems: List[str] = []

    def check_skill(where: str, tok: str, allow_stats: bool = False) -> None:
        if tok.startswith("@"):
            if tok not in GROUP_TOKENS or GROUP_TOKENS[tok] not in categories:
                problems.append(f"{where}: unknown skill '{tok}'")
        elif tok not in known and not (allow_stats and tok in CHARACTERISTICS):
            problems.append(f"{where}: unknown skill '{tok}'")

    arch = _raw("archetypes.json")["archetypes"]
    try:
        _check_archetype_codes(arch)
    except ValueError as exc:
        problems.append(str(exc))
    tal = _raw("talents.json")["talents"]
    talent_keys = {t["key"] for t in tal}
    for k in _dupes([a["key"] for a in arch]):
        problems.append(f"archetypes: duplicate key '{k}'")
    for a in arch:
        where = f"archetype {a['key']}"
        for tok in a["skills"]:
            check_skill(where, tok)
        for c in a["core"]:
            if c not in CHARACTERISTICS:
                problems.append(f"{where}: bad core characteristic '{c}'")
        for t in a["talents"]["required"] + a["talents"]["recommended"]:
            if t not in talent_keys:
                problems.append(f"{where}: unknown talent '{t}'")

    def check_parts(where: str, parts: Any) -> None:
        """The closed lists for parts (modes, moments, apply, check subjects) and their shape."""
        if not parts:
            problems.append(f"{where}: no parts")
            return
        for k in _dupes([str(p.get("id", "")) for p in parts]):
            problems.append(f"{where}: duplicate part '{k}'")
        choosable = [p for p in parts if p.get("mode") == "manual" and (p.get("apply") or p.get("declare"))]
        if len(choosable) >= 2:             # two parts a player chooses between are told apart
            for p in choosable:
                if not str(p.get("label") or "").strip():
                    problems.append(f"{where} part {p.get('id', '?')}: no label (the talent has two parts to choose)")
        for p in parts:
            pw = f"{where} part {p.get('id', '?')}"
            for k in p:
                if k not in PART_FIELDS:
                    problems.append(f"{pw}: unknown field '{k}'")
            if not p.get("id"):
                problems.append(f"{pw}: no id")
            if p.get("mode") not in PART_MODES:
                problems.append(f"{pw}: unknown mode '{p.get('mode')}'")
            if not str(p.get("text", "")).strip():
                problems.append(f"{pw}: no text")
            for m in p.get("on", []):
                if m.startswith(CHECK_PREFIX):
                    subj = m[len(CHECK_PREFIX):]
                    if subj not in known and subj not in CHARACTERISTICS and subj not in CHECK_EXTRA_SUBJECTS:
                        problems.append(f"{pw}: unknown subject '{subj}'")
                elif m not in PART_MOMENTS:
                    problems.append(f"{pw}: unknown moment '{m}'")
            for a in p.get("apply", []):
                if a not in PART_APPLY:
                    problems.append(f"{pw}: unknown apply '{a}'")
            if p.get("mode") == "manual" and not p.get("apply") and not p.get("how"):
                problems.append(f"{pw}: manual part with neither apply nor how")
            res = p.get("resource")
            if res is not None and (res not in PART_RESOURCES or p.get("mode") != "manual" or not p.get("how")):
                problems.append(f"{pw}: resource '{res}' needs a manual part with how, and one of {PART_RESOURCES}")
            vs = p.get("versus")
            if vs is not None and (isinstance(vs, bool) or not isinstance(vs, int) or not 1 <= vs <= 100
                                   or p.get("mode") != "manual" or not p.get("declare") or p.get("apply")):
                # never beside an effect the bot applies (the bot's dice would not be what is judged)
                problems.append(f"{pw}: versus '{vs}' needs a whole number 1-100 on a manual declare part with no "
                                f"effect the bot applies")
            lab = p.get("label")
            if lab is not None and (not isinstance(lab, str) or not lab.strip() or len(lab) > LABEL_MAX):
                problems.append(f"{pw}: label is not a non-empty string of at most {LABEL_MAX} characters")
            exc = p.get("except", [])
            if not isinstance(exc, list):
                problems.append(f"{pw}: except is not a list")
                exc = []
            subjects = [m[len(CHECK_PREFIX):] for m in p.get("on", []) if m.startswith(CHECK_PREFIX)]
            for a in exc:
                if a not in NAMED_ROLLS:
                    problems.append(f"{pw}: unknown named roll '{a}' in except")
                elif NAMED_ROLLS[a] not in subjects:
                    problems.append(f"{pw}: except '{a}' names a roll on {NAMED_ROLLS[a]}, not one of its subjects")

    for k in _dupes([t["key"] for t in tal]):
        problems.append(f"talents: duplicate key '{k}'")
    by_table: Dict[str, List[int]] = {}
    for t in tal:
        where = f"talent {t['key']}"
        by_table.setdefault(t["table"], []).append(int(t["roll"]))
        check_parts(where, t.get("parts"))
        ch = t.get("choice")
        if ch is not None:
            if not isinstance(ch, dict) or ch.get("kind") not in CHOICE_KINDS:
                problems.append(f"{where}: bad choice {ch}")
            elif ch["kind"] == "skill":
                if not ch.get("from"):
                    problems.append(f"{where}: a skill choice with no 'from'")
                for tok in ch.get("from", []):
                    check_skill(where, tok)
        for p in t.get("parts", []):
            if p.get("chosen") and not (ch and ch.get("kind") == "skill" and p.get("on")):
                problems.append(f"{where} part {p.get('id', '?')}: chosen needs a skill choice and check moments")
        eff = t.get("effects", {})
        for ek in eff:
            if ek not in EFFECT_KEYS:
                problems.append(f"{where}: unknown effect '{ek}'")
        for tok in eff.get("unlocks", []):
            check_skill(where, tok)
        if "starting_skill" in eff:
            check_skill(where, eff["starting_skill"]["skill"])
        if "damage_reduction" in eff and (isinstance(eff["damage_reduction"], bool)
                                          or not isinstance(eff["damage_reduction"], int) or eff["damage_reduction"] < 1):
            problems.append(f"{where}: bad damage_reduction")
        for skill, c in eff.get("psychic_costs", {}).items():
            check_skill(where, skill)
            push = c.get("push")
            if (not re.match(PSYCHIC_COST_RE, str(c.get("cost", ""))) or set(c) - {"cost", "push"}
                    or (push is not None and (isinstance(push, bool) or not isinstance(push, int) or push < 1))):
                problems.append(f"{where}: bad psychic cost for '{skill}'")
    for name, rolls in by_table.items():
        if not _tiles(((r, r) for r in rolls), 10):
            problems.append(f"talent table {name}: rolls do not tile 1-10")

    for key, t in _raw("tables.json")["tables"].items():
        n = _die_size(t["die"])
        if n is None:
            problems.append(f"table {key}: bad die '{t['die']}'")
        elif not _tiles(((int(e["roll"][0]), int(e["roll"][1])) for e in t["entries"]), n):
            problems.append(f"table {key}: rolls do not tile 1-{n}")
        if key == "insane_talents":
            for e in t["entries"]:
                check_parts(f"insane talent {e['name']}", e.get("parts"))
        for e in t["entries"]:          # dice, changes and a condition refer to each other by id
            where = f"table {key} {e['name']}"
            ids = [str(d.get("id")) for d in e.get("dice", ())]
            for d in e.get("dice", ()):
                if not re.fullmatch(r"[1-9]D[1-9][0-9]*", str(d.get("roll", ""))) or d.get("unit") not in TABLE_DICE_UNITS:
                    problems.append(f"{where}: bad dice {d}")
            for c in e.get("changes", ()):
                if c.get("field") not in TABLE_CHANGE_FIELDS or (not c.get("halve") and c.get("dice") not in ids):
                    problems.append(f"{where}: bad change {c}")
            cond = e.get("condition")
            if cond and (not cond.get("label") or (cond.get("dice") and cond["dice"] not in ids)
                         or (cond.get("pick") and cond["pick"] not in TABLE_PICKS)):
                problems.append(f"{where}: bad condition {cond}")

    occ = json.loads(occupations_path().read_text(encoding="utf-8"))["occupations"]
    for k in _dupes([o["key"] for o in occ]):
        problems.append(f"occupations: duplicate key '{k}'")
    for o in occ:
        where = f"occupation {o['key']}"
        for slot in o["slots"]:
            if slot["kind"] not in SLOT_KINDS:
                problems.append(f"{where}: bad slot kind '{slot['kind']}'")
            for k in slot.get("options", []):
                check_skill(where, k)
        for term in o["skill_points"]:
            if not set(term["stats"]) <= set(CHARACTERISTICS):
                problems.append(f"{where}: bad formula term {term}")
    return problems


__all__ = [
    "ANY_SKILL_CHECK", "Archetype", "CHOICE_KINDS", "CHARACTERISTICS", "PART_RESOURCES", "NAMED_ROLLS", "CHECK_EXTRA_SUBJECTS", "CHECK_PREFIX", "GROUP_TOKENS", "PART_APPLY",
    "PART_MODES", "PART_MOMENTS", "Part", "RollTable", "TableEntry", "Talent",
    "archetype", "archetype_key", "archetypes", "data_dir", "expand_skills", "occupations_path", "talent", "talents",
    "tables", "validate",
]
