"""The optional experienced-investigator packages (Investigator Handbook pp. 61-62; docs/PULP.md
"Experience packages"). Offered in both rulesets (for Pulp heroes it is this bot's choice).

A package changes five things: the age it needs, starting Sanity (one roll, kept), what the backstory should hold (a
reminder only), a pool of bonus points spent only on its skills, and a note for the Keeper on the sheet. The Mythos
package instead sets Cthulhu Mythos to an agreed value and, for a believer, takes that much Sanity.

Storage (migration 115): investigators.experience_package (the key), experience_json (the War variant, the Sanity
roll of every package taken on this investigator and the Mythos package's kept roll, the Mythos value and "believer",
and "san_taken": what the package took from current Sanity) and experience_san (the starting Sanity it takes away;
Investigator.san subtracts it while current Sanity is still the starting value), and
investigator_skill_points.package_points.

Sanity, one rule: "san_taken" is current Sanity with no package less current Sanity with it (its roll, a believer's
loss, the maximum falling with Cthulhu Mythos). Changing or dropping the package gives exactly that back to a stored
current Sanity, whatever was saved in between; a current Sanity still not stored follows by itself. The data is data/experience_packages.json.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from functools import lru_cache
from typing import Dict, List, Mapping, Optional, Sequence, Tuple, Union

from cocbot.characters import creation_log
from engine.rolling.dice import current_rng
from cocbot.characters.models import STATUS_DRAFT, Investigator
from cocbot.characters.service import InvestigatorService
from engine.errors import InvalidState, ValidationError
from engine.config import private_path, settings
from cocbot.db import repo_investigators as repo
from engine.text.i18n import Msg
from cocbot.db.repo_skill_defs import skill_names
from cocbot.pulp.data import expand_skills
from cocbot.pulp import data as pulp_data
from cocbot import specializations as specs
from cocbot.specializations import names_for
from cocbot.characters.skill_bases import skill_bases

MYTHOS = "mythos"
CTHULHU_MYTHOS = "cthulhu_mythos"
MYTHOS_SUGGESTED = "1D10+5"
SAN_DIE = 10



@dataclass(frozen=True)
class Group:
    """Points may go on at most 'pick' of these skills (group tokens such as @science expanded)."""
    pick: int
    of: Tuple[str, ...]


Entry = Union[str, Group]


@dataclass(frozen=True)
class Variant:
    key: str
    name: Mapping[str, str]
    skills: Tuple[Entry, ...]


@dataclass(frozen=True)
class Package:
    key: str
    name: Mapping[str, str]
    age_min: Optional[int]
    age_war: bool                      # War: the age follows the war and the game's year (no number to check)
    sanity: Optional[str]              # "1D10" or "1D10+5"; None for Mythos
    backstory_count: int
    backstory_of: Tuple[str, ...]
    how_known: bool                    # Mythos: also how the investigator knows of the Mythos
    points: int
    skills: Tuple[Entry, ...]
    variants: Tuple[Variant, ...]
    note: Optional[Mapping[str, str]]
    mythos: bool

    def variant(self, key: Optional[str]) -> Optional[Variant]:
        return next((v for v in self.variants if v.key == key), None)


def _entries(raw) -> Tuple[Entry, ...]:
    return tuple(Group(int(e["pick"]), tuple(e["of"])) if isinstance(e, dict) else str(e) for e in raw or ())


@lru_cache(maxsize=None)
def packages() -> Tuple[Package, ...]:
    data = json.loads(private_path(settings.DATA_DIR / "experience_packages.json").read_text(encoding="utf-8"))
    if data.get("schema") != 1:
        raise ValueError("experience_packages.json: unsupported schema")
    out = []
    for p in data["packages"]:
        story = p.get("backstory") or {}
        out.append(Package(
            key=p["key"], name=p["name"], age_min=p.get("age_min"), age_war=bool(p.get("age_war")),
            sanity=p.get("sanity"), backstory_count=int(story.get("count", 0)), backstory_of=tuple(story.get("of", ())),
            how_known=bool(story.get("how_known")), points=int(p.get("points", 0)), skills=_entries(p.get("skills")),
            variants=tuple(Variant(v["key"], v["name"], _entries(v["skills"])) for v in p.get("variants", ())),
            note=p.get("note"), mythos=bool(p.get("mythos"))))
    return tuple(out)


def package(key: Optional[str]) -> Optional[Package]:
    return next((p for p in packages() if p.key == key), None)


def choices() -> List[Tuple[str, Package, Optional[Variant]]]:
    """Every choice a player can make: (value, package, variant), War once per variant ("war:officer")."""
    out: List[Tuple[str, Package, Optional[Variant]]] = []
    for p in packages():
        if p.variants:
            out += [(f"{p.key}:{v.key}", p, v) for v in p.variants]
        else:
            out.append((p.key, p, None))
    return out


def choice_label(p: Package, v: Optional[Variant]) -> Dict[str, str]:
    """The package's name per language, with the War variant in brackets."""
    return {lang: (f"{p.name[lang]} ({v.name[lang]})" if v is not None else p.name[lang]) for lang in ("en", "zh")}


# --- what an investigator has -----------------------------------------------------------------------------------

@dataclass(frozen=True)
class Taken:
    package: Package
    variant: Optional[Variant]
    roll: Optional[Mapping[str, object]]     # {"dice": [..], "plus": n, "total": n} of its Sanity roll
    mythos: Optional[int] = None
    believer: bool = False
    mythos_roll: Optional[Mapping[str, object]] = None

    @property
    def label(self) -> Dict[str, str]:
        return choice_label(self.package, self.variant)

    @property
    def skills(self) -> Tuple[Entry, ...]:
        return self.variant.skills if self.variant is not None else self.package.skills


def _state(conn: sqlite3.Connection, investigator_id: int) -> dict:
    r = conn.execute("SELECT experience_json FROM investigators WHERE investigator_id=?", (int(investigator_id),)).fetchone()
    try:
        data = json.loads(r[0]) if r and r[0] else {}
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def taken(conn: sqlite3.Connection, inv: Investigator) -> Optional[Taken]:
    p = package(inv.experience_package)
    if p is None:
        return None
    s = _state(conn, inv.id)
    m = s.get("mythos") or {}
    return Taken(p, p.variant(s.get("variant")), (s.get("rolls") or {}).get(p.key),
                 m.get("value") if p.mythos else None, bool(m.get("believer")) if p.mythos else False,
                 m.get("roll") if p.mythos else None)


def package_label(conn: sqlite3.Connection, inv: Investigator) -> Dict[str, str]:
    t = taken(conn, inv)
    return t.label if t is not None else {"en": str(inv.experience_package), "zh": str(inv.experience_package)}


def package_starting_values(conn: sqlite3.Connection, inv: Investigator) -> Dict[str, int]:
    """Skills the package sets at creation: the Mythos package's Cthulhu Mythos."""
    if inv.experience_package != MYTHOS:
        return {}
    t = taken(conn, inv)
    return {CTHULHU_MYTHOS: int(t.mythos)} if t is not None and t.mythos else {}


def _expand(conn: sqlite3.Connection, tokens: Sequence[str]) -> List[str]:
    return expand_skills(tokens, conn)


def fixed_tokens(t: Taken) -> List[str]:
    return [e for e in t.skills if isinstance(e, str)]


def groups(t: Taken) -> List[Group]:
    return [e for e in t.skills if isinstance(e, Group)]


def allowed_keys(conn: sqlite3.Connection, inv: Investigator, named: Sequence[str] = ()) -> List[str]:
    """Skills the package's points may go to, in the data's order; a family's own skill (Language, Survival) stays as
    the entry to name one, followed by the specializations of it the investigator holds or has just named (as
    cocbot.occupations.choices.archetype_skill_keys)."""
    from cocbot.occupations.choices import all_skill_keys
    t = taken(conn, inv)
    if t is None:
        return []
    from cocbot.campaigns import modern          # not the modern-only skills (switch off)
    offered = set(all_skill_keys(conn, inv.ruleset)) - modern.hidden(conn, inv)
    mine = list(dict.fromkeys([*specs.held(conn, inv.id), *named]))
    tokens: List[str] = []
    for e in t.skills:
        tokens += list(e.of) if isinstance(e, Group) else [e]
    out: List[str] = []
    for k in _expand(conn, tokens):
        if k not in offered or k == CTHULHU_MYTHOS:
            continue
        out.append(k)
        if specs.is_family(k):
            out += [c for c in mine if specs.family_of(c) == k and c not in out]
    return list(dict.fromkeys(out))


def _in(conn: sqlite3.Connection, key: str, keys: Sequence[str]) -> bool:
    return key in keys or specs.family_of(key) in keys


def group_problems(conn: sqlite3.Connection, t: Taken, final: Mapping[str, int],
                   names: Optional[Mapping[str, str]] = None) -> List[Msg]:
    """A "one of" / "two of" group with points on more of its skills than it allows. A skill the package also lists
    on its own does not count against a group."""
    fixed = _expand(conn, fixed_tokens(t))
    out: List[Msg] = []
    for i, g in enumerate(groups(t)):
        keys = _expand(conn, g.of)
        used = [k for k, v in final.items() if v and _in(conn, k, keys) and not _in(conn, k, fixed)]
        if len(used) > g.pick:
            shown = {}
            for lang in ("en", "zh"):
                n = skill_names(conn, lang)
                n.update(names_for(conn, used, lang))
                shown[lang] = ", ".join(n.get(k, k) for k in used)
            out.append(Msg("xp_group_full", n=g.pick, skills=shown, group=i))     # group: which one (Review's key)
    return out


# --- the Review check -------------------------------------------------------------------------------------------

def campaign_allows(conn: sqlite3.Connection, inv: Investigator) -> Tuple[bool, Optional[str]]:
    """(allowed, campaign name): the campaign the draft is made for decides; no campaign: allowed (the Keeper's say)."""
    from cocbot.campaigns.creation import creation_rules
    camp = creation_rules(conn, inv).campaign
    if camp is None:
        return True, None
    return bool(camp.packages), camp.name


def age_problem(inv: Investigator, p: Package) -> Optional[Msg]:
    if p.age_min is None:
        return None
    if inv.age is None:
        return Msg("xp_age_unset", package=dict(p.name), min=p.age_min)
    if int(inv.age) < p.age_min:
        return Msg("xp_age_low", package=dict(p.name), min=p.age_min, age=inv.age)
    return None


def check(conn: sqlite3.Connection, inv: Investigator, c, points: Mapping[str, int],
          names: Optional[Mapping[str, str]] = None) -> None:
    """Add the package's budget, errors and warnings to a CreationCheck (cocbot.occupations.service.CreationService.check_for)."""
    t = taken(conn, inv)
    if t is None:
        if any(points.values()):                    # left by an older state: nothing may hold them
            c.errors.append(Msg("xp_points_without"))
        return
    ok, camp = campaign_allows(conn, inv)
    if not ok:
        c.errors.append(Msg("xp_campaign_refuses", campaign=camp, package=t.label))
    age = age_problem(inv, t.package)
    if age is not None:
        c.errors.append(age)
    if t.believer and never_believer(inv):         # a believer taken before the archetype was the Scholar
        c.errors.append(Msg("sw_o_scholar_believer_taken"))
    if not t.package.points:
        return
    c.package_budget = t.package.points
    c.package_spent = sum(int(v) for v in points.values())
    allowed = set(allowed_keys(conn, inv))
    for key, v in points.items():
        if v and key not in allowed:
            c.errors.append(Msg("xp_off_list", names or {}, skill=key))
    c.errors += group_problems(conn, t, points, names)
    if c.package_spent > c.package_budget:
        c.errors.append(Msg("xp_overspent", n=c.package_spent - c.package_budget))
    elif c.package_unspent:
        c.warnings.append(Msg("xp_warn_unspent", n=c.package_unspent))


def belief_at_finish(conn, inv: Investigator) -> bool:
    """A bot PDF can carry a later conversion, even for a Scholar."""
    if inv.imported_sheet:
        from cocbot.export.sheet_import import record
        saved = record(inv).get("believer")
        if isinstance(saved, bool):
            return saved
    choice = taken(conn, inv) if inv.experience_package == MYTHOS else None
    return not never_believer(inv) and (choice is None or choice.believer)


def never_believer(inv: Investigator) -> bool:
    """A Pulp hero whose archetype always starts as a non-believer (the Scholar, Pulp Cthulhu p. 21): the
    Mythos package's believer answer is not offered, and current Sanity is not lowered for it."""
    if not getattr(inv, "is_pulp", False) or not getattr(inv, "archetype_key", None):
        return False
    a = pulp_data.archetype(inv.archetype_key)
    return bool(a and a.non_believer)


def backstory_asks(t, rest) -> Tuple[str, ...]:
    """Only the still-empty alternatives for each outstanding package request."""
    if t is None:
        return ()
    boxes = t.package.backstory_of
    missing = [k for k in boxes if not (rest.backstory.get(k) or "").strip()]
    if len(boxes) - len(missing) >= max(1, t.package.backstory_count):
        missing.clear()
    if t.package.how_known and not (rest.backstory.get("tomes") or "").strip() and "tomes" not in missing:
        missing.append("tomes")
    return tuple(missing)


# --- the writers -------------------------------------------------------------------------------------------------

def _roll(expr: str) -> Dict[str, object]:
    """'1D10' or '1D10+5' rolled once with the bot's dice (engine.rolling.dice.current_rng)."""
    count, rest = expr.upper().split("D", 1)
    sides, _, plus = rest.partition("+")
    dice = [current_rng().randint(1, int(sides)) for _ in range(int(count or 1))]
    bonus = int(plus or 0)
    return {"expr": expr, "dice": dice, "plus": bonus, "total": sum(dice) + bonus}


def swap_sanity(conn: sqlite3.Connection, inv: Investigator, key: str) -> Msg:
    """What changing to the package ``key`` does to starting Sanity, in one clause: the current package's cost is
    given back and the new one's is taken (its kept roll, or a roll made when it is taken; the Mythos package's only
    from a believer), or, when both cost the same, that starting Sanity stays."""
    old = int(inv.experience_san or 0)
    back = Msg("sw_p_san_back", old=old) if old else Msg("sw_p_san_none")
    p = package(key)
    if p is not None and p.mythos:
        return Msg("sw_p_discard_san_mythos", back=back)
    roll = (_state(conn, inv.id).get("rolls") or {}).get(key)
    if roll is None:
        return Msg("sw_p_discard_san_roll", back=back, dice=(p.sanity if p else None) or "1D10")
    new = min(99, int(roll["total"]))
    return Msg("sw_p_discard_san_same", n=new) if new == old else Msg("sw_p_discard_san", back=back, new=new)


def _creation_line(conn: sqlite3.Connection, inv: Investigator, old: Optional[Taken], new: Dict[str, str],
                   san: int) -> None:
    """Log a take or swap with its starting cost, without a dice breakdown."""
    cost = Msg("creation_log_xp_san", n=san) if san else Msg("creation_log_xp_no_san")
    if old is not None and old.label != new:
        creation_log.record(conn, inv, Msg("creation_log_xp_swap", package=new, old=old.label), cost)
    else:
        creation_log.record(conn, inv, Msg("creation_log_xp_take", package=new), cost)


class ExperienceService:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.investigators = InvestigatorService(conn)
        self.restore: Optional[Dict[str, int]] = None     # hand-entered values to put back (_undo)
        self.restored: Dict[str, int] = {}                # what the last write put back
        self.drop_cost: Optional[Msg] = None

    def _gate(self, inv: Investigator) -> None:
        if inv.status != STATUS_DRAFT:
            raise InvalidState(Msg("xp_finished"))
        ok, camp = campaign_allows(self.conn, inv)
        if not ok:
            raise InvalidState(Msg("xp_campaign_off", campaign=camp))

    def _undo(self, inv: Investigator, state: dict) -> Optional[int]:
        """Take the current package's points and Sanity back (no commit); the current Sanity to store. A stored
        current Sanity gets back what the package took (state "san_taken", module docstring), whether it was stored
        before the package was taken or after; one still not stored follows experience_san by itself."""
        refunded = self.conn.execute("UPDATE investigator_skill_points SET package_points=0 "
                                     "WHERE investigator_id=? AND package_points>0", (inv.id,)).rowcount
        if refunded:
            creation_log.points(self.conn, inv)
        self.conn.execute("DELETE FROM investigator_skill_points WHERE investigator_id=? AND occupation_points=0 "
                          "AND interest_points=0 AND archetype_points=0 AND package_points=0", (inv.id,))
        san = inv.san_current
        taken_from = state.pop("san_taken", None)
        if san is not None and taken_from:
            san = min(99, int(san) + int(taken_from))
        # never above the starting Sanity with no package (POW), a hand-typed Sanity in between or not
        start = inv.derived().san_start
        if san is not None and start is not None:
            san = min(int(san), int(start))
        # a Cthulhu Mythos typed by hand that the Mythos package replaced comes back once it goes
        self.restore = state.pop("kept_manual", None) if inv.experience_package == MYTHOS else None
        return san

    @staticmethod
    def _lower(san: Optional[int], loss: int) -> Optional[int]:
        return None if san is None else int(san) - min(int(san), loss)

    def _write(self, inv: Investigator, changes: Mapping[str, object]) -> Investigator:
        """Write the columns, follow them with the skills and clamp a stored current Sanity to the maximum; the
        investigator as it now reads (no commit)."""
        from cocbot.occupations.choices import sync_allocated_skills
        repo.update(self.conn, inv.id, changes)
        sync_allocated_skills(self.conn, repo.get(self.conn, inv.id))   # the Mythos package's Cthulhu Mythos, points
        fresh = repo.get(self.conn, inv.id)
        top = fresh.derived().san_max                     # Maximum Sanity falls with Cthulhu Mythos
        if fresh.san_current is not None and top is not None and fresh.san_current > top:
            repo.update(self.conn, inv.id, {"san_current": top})
            fresh = repo.get(self.conn, inv.id)
        return fresh

    def _save(self, actor_id: object, inv: Investigator, changes: Mapping[str, object],
              state: Optional[dict] = None, undone: Optional[int] = None) -> None:
        """Save a package change. With ``state`` (taking one): the investigator is first written with no package and
        ``undone`` as its current Sanity, then with the package, and what that took from current Sanity is kept as
        state "san_taken" (module docstring)."""
        if state is not None:
            before = self._write(inv, {"experience_package": None, "experience_san": 0,
                                       "san_current": undone}).san
            state.pop("san_taken", None)
            after = self._write(inv, {**changes, "experience_json": json.dumps(state)}).san
            state["san_taken"] = max(0, before - after) if before is not None and after is not None else 0
            repo.update(self.conn, inv.id, {"experience_json": json.dumps(state)})
        else:
            self._write(inv, changes)
        self.restored = {}
        if self.restore and changes.get("experience_package") != MYTHOS:
            for key, value in self.restore.items():     # the hand-entered value, as it was typed
                self.conn.execute(
                    "INSERT INTO investigator_skills (investigator_id, skill_key, specialization, value, source) "
                    "VALUES (?, ?, '', ?, 'manual') ON CONFLICT(investigator_id, skill_key, specialization) DO "
                    "UPDATE SET value=excluded.value, source='manual', "
                    "updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')", (inv.id, key, int(value)))
                self.restored[key] = int(value)
        specs.drop_unused(self.conn)

    def take(self, actor_id: object, investigator_id: int, choice: str,
             expect_rev: Optional[int] = None) -> Investigator:
        """Take (or change to) a package other than Mythos: 'police', 'war:officer'. Its Sanity roll is made the first
        time the package is taken on this investigator and kept; changing or dropping it gives its points and Sanity
        back."""
        with self.investigators.write_attempt(actor_id, investigator_id, expect_rev) as (inv, tx):
            self._gate(inv)
            key, _, var = str(choice).partition(":")
            p = package(key)
            if p is None or p.mythos:
                raise ValidationError(Msg("xp_unknown", text=str(choice)))
            v = p.variant(var) if p.variants else None
            if p.variants and v is None:
                raise ValidationError(Msg("xp_variant_needed", package=dict(p.name)))
            age = age_problem(inv, p)
            if age is not None:
                raise ValidationError(age)
            state = _state(self.conn, inv.id)
            if inv.experience_package == p.key and state.get("variant") == (v.key if v else None):
                tx.discard()
                return inv
            old = taken(self.conn, inv)
            san = self._undo(inv, state)
            rolls = state.setdefault("rolls", {})
            if p.key not in rolls:
                rolls[p.key] = _roll(p.sanity or "1D10")
            loss = int(rolls[p.key]["total"])
            state["variant"] = v.key if v else None
            state.pop("mythos", None)
            self._save(actor_id, inv, {"experience_package": p.key, "experience_san": min(99, loss),
                                       "san_current": self._lower(san, loss)}, state, san)
            _creation_line(self.conn, inv, old, choice_label(p, v), min(99, loss))
        return self.investigators.get(actor_id, inv.id)

    def take_mythos(self, actor_id: object, investigator_id: int, value: Optional[object], believer: bool,
                    expect_rev: Optional[int] = None) -> Investigator:
        """The Mythos package: Cthulhu Mythos at the agreed value (None or blank: rolled, 1D10+5), and for a believer
        as much current Sanity lost. Taken again, the new value and answer replace the old; a blank value uses the
        roll kept from the first time it was rolled on this investigator, as the other packages keep their Sanity roll."""
        with self.investigators.writing(actor_id, investigator_id, expect_rev) as inv:
            self._gate(inv)
            state = _state(self.conn, inv.id)
            roll = None
            text = "" if value is None else str(value).strip()
            if not text:
                rolls = state.setdefault("rolls", {})
                if MYTHOS not in rolls:
                    rolls[MYTHOS] = _roll(MYTHOS_SUGGESTED)
                roll = rolls[MYTHOS]
                n = int(roll["total"])
            else:
                try:
                    n = int(text)
                except ValueError:
                    n = 0
                if not 1 <= n <= 99:
                    raise ValidationError(Msg("xp_mythos_range", text=text))
            if believer and never_believer(inv):      # the Scholar is never a believer
                raise ValidationError(Msg("sw_o_scholar_believer"))
            row = self.conn.execute("SELECT value FROM investigator_skills WHERE investigator_id=? AND skill_key=? AND "
                                    "specialization='' AND source='manual'", (inv.id, CTHULHU_MYTHOS)).fetchone()
            old = taken(self.conn, inv)
            san = self._undo(inv, state)
            kept = self.restore or ({CTHULHU_MYTHOS: int(row[0])} if row is not None and int(row[0]) < n else None)
            if kept:                 # the package replaces a lower hand-entered value; kept to put back
                state["kept_manual"] = kept
                self.restore = None
            loss = n if believer else 0
            state["variant"] = None
            state["mythos"] = {"value": n, "believer": bool(believer), "roll": roll}
            self._save(actor_id, inv, {"experience_package": MYTHOS, "experience_san": loss,
                                       "san_current": self._lower(san, loss)}, state, san)
            _creation_line(self.conn, inv, old, choice_label(package(MYTHOS), None), loss)
        return self.investigators.get(actor_id, inv.id)

    def drop(self, actor_id: object, investigator_id: int, expect_rev: Optional[int] = None) -> Investigator:
        """No package: its points and its Sanity back. The Sanity rolls stay, so taking one again reuses its roll."""
        with self.investigators.write_attempt(actor_id, investigator_id, expect_rev) as (inv, tx):
            if inv.status != STATUS_DRAFT:
                raise InvalidState(Msg("xp_finished"))
            if not inv.experience_package:
                tx.discard()
                return inv
            old = taken(self.conn, inv)
            state = _state(self.conn, inv.id)
            state["variant"] = None
            state.pop("mythos", None)
            san = self._undo(inv, state)
            self._save(actor_id, inv, {"experience_package": None, "experience_san": 0,
                                       "experience_json": json.dumps(state), "san_current": san})
            self.drop_cost = (Msg("xp_cost_removed", n=inv.experience_san) if inv.experience_san
                              else Msg("creation_log_xp_no_san"))
            if old is not None:
                creation_log.record(self.conn, inv, Msg("creation_log_xp_drop", old=old.label), self.drop_cost)
        return self.investigators.get(actor_id, inv.id)

    # --- the package's points ----------------------------------------------------------------------------------
    def preview_batch(self, inv: Investigator, proposals: Mapping[str, Optional[int]], mode: str = "set"):
        """Evaluate package-point edits without saving (as CreationService.preview_archetype_batch): only the
        package's skills, its "one of" groups, its budget, the skill's total within the limit and the campaign's cap."""
        from cocbot.db.repo_skill_defs import skill_display_names
        from cocbot.occupations.rules import SKILL_CREATION_MAX
        from cocbot.occupations.point_batches import evaluate_archetype_batch
        from cocbot.occupations.service import CreationService
        from cocbot.occupations.choices import load_archetype_points, load_package_points, load_points
        from cocbot.characters.draft_rules import SKILL_MAX
        t = taken(self.conn, inv)
        if t is None or not t.package.points:
            raise InvalidState(Msg("xp_no_points"))
        creation = CreationService(self.conn)
        names = skill_display_names(self.conn, list(proposals))
        manual = creation.unreconciled(inv)
        for key in proposals:
            if key in manual:
                raise InvalidState(Msg("reconcile_first", names, skill=key, value=manual[key]))
        others = load_points(self.conn, inv.id)
        if inv.is_pulp:
            for k, a in load_archetype_points(self.conn, inv.id).items():
                o, i = others.get(k, (0, 0))
                others[k] = (o, i + a)
        result = evaluate_archetype_batch(allowed_keys(self.conn, inv, list(proposals)),
                                          load_package_points(self.conn, inv.id), others, proposals,
                                          skill_bases(self.conn, inv), t.package.points, mode,
                                          SKILL_MAX if inv.is_pulp else SKILL_CREATION_MAX, names,
                                          cap=creation.creation_cap(inv))
        swap = {"arch_not_allowed": "xp_not_allowed", "arch_over": "xp_over"}
        result.errors = [Msg(swap[e.code], names, **e.params) if getattr(e, "code", None) in swap else e
                         for e in result.errors]
        if result.changes:
            result.errors += group_problems(self.conn, t, result.final_points, names)
        creation._gate_batch(inv, result, names)
        return result

    def allocate(self, actor_id: object, investigator_id: int, proposals: Mapping[str, Optional[int]],
                 mode: str = "set", pending: Sequence[Tuple[str, str, str]] = (),
                 expect_rev: Optional[int] = None):
        """Apply package-point edits atomically (all or none); ArchetypeRejected-like PackageRejected otherwise.
        pending: specializations named on the screen, defined in the same transaction."""
        from cocbot.db.repo_skill_defs import resolve_skill
        from cocbot.occupations.service import CreationService
        with self.investigators.write_attempt(actor_id, investigator_id, expect_rev) as (inv, tx):
            if inv.status != STATUS_DRAFT:
                raise InvalidState(Msg("xp_finished"))
            specs.ensure_all(self.conn, pending)
            resolved: Dict[str, Optional[int]] = {}
            for skill, value in proposals.items():
                sd = resolve_skill(skill, conn=self.conn)
                if sd is None:
                    raise ValidationError(Msg("unknown_skill", text=repr(str(skill))))
                resolved[sd.key] = value
            result = self.preview_batch(inv, resolved, mode)
            if not result.ok:
                raise PackageRejected(result)
            if not result.changes:
                tx.discard()
                return inv, result
            for ch in result.changes:
                self.conn.execute("DELETE FROM investigator_skills WHERE investigator_id=? AND skill_key=? "
                                  "AND source='manual' AND specialization=''", (inv.id, ch.key))
                self.conn.execute(
                    "INSERT INTO investigator_skill_points (investigator_id, skill_key, package_points) VALUES (?, ?, ?) "
                    "ON CONFLICT(investigator_id, skill_key) DO UPDATE SET package_points=excluded.package_points",
                    (inv.id, ch.key, ch.new))
            self.conn.execute("DELETE FROM investigator_skill_points WHERE investigator_id=? AND occupation_points=0 "
                              "AND interest_points=0 AND archetype_points=0 AND package_points=0", (inv.id,))
            CreationService(self.conn)._sync(actor_id, inv, "allocation")
            creation_log.points(self.conn, inv)
        return self.investigators.get(actor_id, inv.id), result


class PackageRejected(ValidationError):
    """A whole package-point batch was refused; nothing was saved. result explains why."""

    def __init__(self, result) -> None:
        self.result = result
        super().__init__(result.errors[0] if len(result.errors) == 1 else "\n".join(result.errors))


__all__ = ["ExperienceService", "Group", "MYTHOS", "MYTHOS_SUGGESTED", "Package", "PackageRejected", "Taken",
           "Variant", "allowed_keys", "backstory_asks", "campaign_allows", "check", "choice_label", "choices",
           "group_problems", "package", "package_label", "package_starting_values", "packages", "taken"]
