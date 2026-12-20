"""Occupation-based creation for one investigator.

Ownership is enforced through ``InvestigatorService.get`` on every call; all
creation actions require a draft. Points live in ``investigator_skill_points``
and are mirrored into ``investigator_skills`` (source='allocation') so that
``/check`` and the sheet see base + points without knowing about creation.
"""
from __future__ import annotations

import sqlite3
from types import SimpleNamespace
from typing import Dict, List, Optional, Sequence, Tuple

from cocbot.campaigns.creation import creation_rules, talents_in_force
from cocbot.characters.models import STATUS_DRAFT, Investigator
from cocbot.characters.service import (
    SKILL_MAX,
    CharacterError,
    InvalidState,
    InvestigatorService,
    NotFound,
    UnspentPoints,
    ValidationError,
    parse_int,
)
from cocbot.db import repo_investigators as repo
from cocbot.db.repo_skill_defs import resolve_skill, skill_display_names
from cocbot.i18n import Msg, render
from cocbot.mechanics import generation
from cocbot.mechanics.derived import eval_derived_formula
from cocbot.occupations import catalogue
from cocbot.occupations.catalogue import CatalogueError, Occupation
from cocbot.rulesets import base_override, normalize
from cocbot.pulp import data as pulp_data
from cocbot.pulp import quick_skills as QS
from cocbot import specializations as specs
from cocbot.occupations.rules import (
    CTHULHU_MYTHOS,
    MODE_ADD,
    MODE_SET,
    ArchetypeBatchResult,
    Budget,
    SkillCap,
    BatchResult,
    CreationCheck,
    evaluate_archetype_batch,
    evaluate_batch,
    allocation_error,
    choice_count,
    fixed_taken,
    is_choice,
    alternative_stats,
    check_creation,
    interest_budget,
    occupation_budget,
    occupation_skills,
    pick_positions,
    slot_options,
    validate_pick,
    name_first,
)

STEPS = ("characteristics", "age", "occupation", "choices", "allocation", "review")      # age: lane AG
POINTS_MAX = 99


class UnspentPulpPoints(UnspentPoints):
    """A Pulp hero would finish with unspent points in any of the three budgets (docs/PULP.md 1.13)."""

    def __init__(self, occupation: int, interest: int, archetype: int) -> None:
        super().__init__(occupation, interest)
        self.archetype = archetype
        self.args = (Msg("unspent_points_pulp", occ=occupation, int=interest, arch=archetype),)

    def __str__(self) -> str:
        return str(self.args[0])


class BatchRejected(ValidationError):
    """A whole allocation batch was refused; nothing was saved. ``result`` explains why."""

    def __init__(self, result: BatchResult) -> None:
        self.result = result
        # Single error: keep the Msg itself so it can be localized; several: English summary
        # (the Discord layer renders ``result.errors`` individually).
        super().__init__(result.errors[0] if len(result.errors) == 1 else "\n".join(result.errors))


class ChoicesChanged(InvalidState):
    """A confirmed change of occupation choices no longer matches the saved state the player was shown
    (another panel saved in between); nothing was saved."""


class QuickRejected(ValidationError):
    """batch fifteen C: quick-fire values refused; nothing saved. ``result``: CreationService.preview_quick's."""

    def __init__(self, result) -> None:
        super().__init__(result.errors[0])
        self.result = result


class ArchetypeRejected(ValidationError):
    """A whole archetype-point batch was refused; nothing was saved. ``result`` explains why."""

    def __init__(self, result: ArchetypeBatchResult) -> None:
        self.result = result
        super().__init__(result.errors[0] if len(result.errors) == 1 else "\n".join(result.errors))


def skill_bases(conn: sqlite3.Connection, inv: Investigator) -> Dict[str, Optional[int]]:
    """Base value of every skill for this investigator (Dodge/Language (Own) derived;
    the investigator's ruleset may override a base, e.g. Pulp Computer Use 00)."""
    out: Dict[str, Optional[int]] = {}
    for r in conn.execute("SELECT key, base, is_derived, derived_formula FROM skill_defs"):
        if r["is_derived"]:
            out[r["key"]] = eval_derived_formula(r["derived_formula"] or "", inv.characteristics)[0]
        else:
            out[r["key"]] = int(r["base"])
        override = base_override(inv.ruleset, r["key"])
        if override is not None:
            out[r["key"]] = override
    return out


def all_skill_keys(conn: sqlite3.Connection, ruleset: Optional[str] = None) -> List[str]:
    """Skill keys offered under ``ruleset`` (None = standard 7e): skills with no ruleset flag
    plus those flagged for it, so the Pulp-only skills are left out of 7e lists. Specializations
    (migration 104) are left out: the lists about one investigator add the ones that investigator holds
    (cocbot.specializations.held)."""
    return [r[0] for r in conn.execute("SELECT key FROM skill_defs WHERE (ruleset IS NULL OR ruleset = ?) "
                                       "AND parent_key IS NULL ORDER BY key", (normalize(ruleset),))]


def skill_offered(conn: sqlite3.Connection, ruleset: Optional[str], key: str) -> bool:
    """Whether skill ``key`` exists under ``ruleset`` (the same rule as ``all_skill_keys``): the Pulp-only
    skills are not offered to a standard 7e investigator. Every writer of a skill value or of points
    calls it (set_skill, preview_batch, reconcile). A specialization is offered where its parent is."""
    return conn.execute("SELECT 1 FROM skill_defs c LEFT JOIN skill_defs p ON p.key = c.parent_key "
                        "WHERE c.key = ? AND (CASE WHEN c.parent_key IS NULL THEN c.ruleset ELSE p.ruleset END IS NULL "
                        "OR CASE WHEN c.parent_key IS NULL THEN c.ruleset ELSE p.ruleset END = ?)",
                        (key, normalize(ruleset))).fetchone() is not None


def load_picks(conn: sqlite3.Connection, investigator_id: int) -> Dict[Tuple[int, int], str]:
    """The occupation picks made. A pick of a family's own skill (Language (Foreign) itself; stored before
    specializations existed) counts as not made yet: the hero names it."""
    rows = conn.execute(
        "SELECT slot_index, pick_index, skill_key FROM investigator_occupation_picks WHERE investigator_id=?",
        (investigator_id,),
    ).fetchall()
    return {(int(r[0]), int(r[1])): r[2] for r in rows if not specs.is_family(r[2])}


def load_points(conn: sqlite3.Connection, investigator_id: int) -> Dict[str, Tuple[int, int]]:
    rows = conn.execute(
        "SELECT skill_key, occupation_points, interest_points FROM investigator_skill_points "
        "WHERE investigator_id=?", (investigator_id,),
    ).fetchall()
    return {r[0]: (int(r[1]), int(r[2])) for r in rows}


def load_archetype_points(conn: sqlite3.Connection, investigator_id: int) -> Dict[str, int]:
    """Pulp archetype points per skill (docs/PULP.md 1.13); kept apart from the (occupation,
    interest) pairs so the two-budget functions and their callers are unchanged."""
    rows = conn.execute(
        "SELECT skill_key, archetype_points FROM investigator_skill_points "
        "WHERE investigator_id=? AND archetype_points > 0", (investigator_id,),
    ).fetchall()
    return {r[0]: int(r[1]) for r in rows}


def load_package_points(conn: sqlite3.Connection, investigator_id: int) -> Dict[str, int]:
    """lane X: experience package points per skill (cocbot.characters.experience), kept apart like archetype points."""
    rows = conn.execute(
        "SELECT skill_key, package_points FROM investigator_skill_points "
        "WHERE investigator_id=? AND package_points > 0", (investigator_id,),
    ).fetchall()
    return {r[0]: int(r[1]) for r in rows}


def _extra_points(conn: sqlite3.Connection, inv: Investigator) -> Dict[str, int]:
    """Points already on each skill besides occupation and interest: archetype (Pulp) and experience package (lane X).
    The occupation and interest writers count them towards a skill's total."""
    out = dict(load_archetype_points(conn, inv.id)) if inv.is_pulp else {}
    for k, v in load_package_points(conn, inv.id).items():
        out[k] = out.get(k, 0) + v
    return out


def talent_starting_values(inv: Investigator) -> Dict[str, int]:
    """Skills a Pulp hero's talents set at creation (talents.json effect starting_skill, e.g.
    Mythos Knowledge: Cthulhu Mythos 10). Empty for standard 7e."""
    if not inv.is_pulp:
        return {}
    out: Dict[str, int] = {}
    for key in inv.talents:
        t = pulp_data.talent(key)
        start = (t.effects.get("starting_skill") if t else None) or None
        if start:
            out[start["skill"]] = max(out.get(start["skill"], 0), int(start["value"]))
    return out


def creation_bases(conn: sqlite3.Connection, inv: Investigator) -> Dict[str, Optional[int]]:
    """fx12b: the bases Review counts from, as sync_allocated_skills writes them: a talent's starting value
    (Mythos Knowledge) and the Mythos package's Cthulhu Mythos raise that skill's base, so Review shows the
    total Finish will write (an Occultist's elective Mythos on top of a package's)."""
    bases = dict(skill_bases(conn, inv))
    from cocbot.characters.experience import package_starting_values
    starts = talent_starting_values(inv)
    for k, v in package_starting_values(conn, inv).items():
        starts[k] = max(starts.get(k, 0), v)
    for k, v in starts.items():
        bases[k] = max(int(bases.get(k) or 0), int(v))
    return bases


def mythos_ceiling(c: "CreationCheck") -> None:
    """fx12b: Cthulhu Mythos never starts above 99 and maximum Sanity (99 - Mythos) never below 0, however the
    total is made up: one error with the numbers, in place of the general limit's line for that skill."""
    row = next((r for r in c.rows if r.key == CTHULHU_MYTHOS), None)
    if row is None or row.total <= 99:
        return
    c.errors = [e for e in c.errors if not (getattr(e, "code", "") in ("over_max", "pulp_over_limit")
                                            and getattr(e, "params", {}).get("skill") == CTHULHU_MYTHOS)]
    c.errors.append(Msg("fx12b_mythos_over", total=row.total, start=row.base,
                        points=row.total - row.base, san_max=99 - row.total))


def archetype_skill_keys(conn: sqlite3.Connection, inv: Investigator, named: Sequence[str] = ()) -> List[str]:
    """Skills the hero's archetype points may go to (group tokens expanded); [] without an archetype.

    Where the archetype lists a family's own skill (Language, Pilot, Survival), that skill stays listed
    as the entry to name one (it takes no points) and is followed by the specializations of it the hero
    holds or has just named (``named``, e.g. the keys of a batch being saved, or of one named on a screen
    and not saved yet). This is the one definition of "skills this archetype allows": every writer of
    archetype points uses it (allocate_archetype, PulpService.set_archetype)."""
    arch = pulp_data.archetype(inv.archetype_key) if inv.archetype_key else None
    if arch is None:
        return []
    offered = set(all_skill_keys(conn, inv.ruleset))
    mine = list(dict.fromkeys([*specs.held(conn, inv.id), *named]))
    out: List[str] = []
    for k in pulp_data.expand_skills(arch.skills, conn):
        if k not in offered:
            continue
        out.append(k)
        if specs.is_family(k):           # a specialization is offered where its family is
            out += [c for c in mine if specs.family_of(c) == k and c not in out]
    return list(dict.fromkeys(out))


def unlock_warnings(conn: sqlite3.Connection, skill_keys: Sequence[str], talent_keys: Sequence[str],
                    names: Optional[Dict[str, str]] = None) -> List[Msg]:
    """docs/PULP.md 1.17: points on a skill a talent unlocks (Lore; the psychic skills) without
    that talent are a warning, not an error."""
    held = set(talent_keys)
    out: List[Msg] = []
    for t in pulp_data.talents().values():
        unlocks = t.effects.get("unlocks") or []
        if not unlocks or t.key in held:
            continue
        for key in pulp_data.expand_skills(unlocks, conn):
            for spent in skill_keys:        # a talent unlocking a family (Lore) unlocks its specializations
                if spent == key or specs.family_of(spent) == key:
                    out.append(Msg("warn_needs_talent", names or {}, skill=spent, talent=t.name))
    return out


def gate_refusal(conn: sqlite3.Connection, inv: Investigator, key: str,
                 names: Optional[Dict[str, str]] = None, *, earned: bool = False) -> Optional[Msg]:
    """Why new points on ``key`` need a Keeper override: a psychic skill without the Psychic
    Power talent or its power (cocbot.pulp.psychic_points), a modern-only skill while the campaign's modern-game switch
    is off (cocbot.campaigns.modern); None when allowed. Asked only of a rise: points taken off are never refused."""
    from cocbot.campaigns import modern
    from cocbot.pulp import psychic_points
    if earned and (inv.skills.get(key) or 0) > 0:   # a roll earned improvement on a value the sheet already holds
        return None
    return psychic_points.refusal(inv, key, names) or modern.refusal(conn, inv, key, names)


def load_manual_values(conn: sqlite3.Connection, investigator_id: int) -> Dict[str, int]:
    """Skill values typed in by hand (Milestone 1 style), not produced by points."""
    rows = conn.execute(
        "SELECT skill_key, value FROM investigator_skills WHERE investigator_id=? AND source='manual' "
        "AND specialization=''", (investigator_id,),
    ).fetchall()
    return {r[0]: int(r[1]) for r in rows}


def sync_allocated_skills(conn: sqlite3.Connection, inv: Investigator) -> None:
    """Mirror allocations into investigator_skills (base + points). No commit.

    Pulp heroes add archetype points, and a talent's starting value (Mythos Knowledge) raises
    that skill's base while the hero has the talent (docs/PULP.md 1.8, 1.13). A hand-entered
    ('manual') row is never replaced here: the writers ask for it to be reconciled first."""
    if inv.status != STATUS_DRAFT:
        return  # finished investigators are frozen; progression is manual
    bases = skill_bases(conn, inv)
    points = load_points(conn, inv.id)
    arch = _extra_points(conn, inv)          # archetype and experience package points (lane X)
    starts = talent_starting_values(inv)
    from cocbot.characters.experience import package_starting_values
    package_starts = package_starting_values(conn, inv)
    for k, v in package_starts.items():                       # lane X: the Mythos package's Cthulhu Mythos
        starts[k] = max(starts.get(k, 0), v)
    values: Dict[str, int] = {}
    for key in dict.fromkeys(list(points) + list(arch) + list(starts)):
        o, i = points.get(key, (0, 0))
        a = arch.get(key, 0)
        if o + i + a <= 0 and key not in starts:
            continue
        base = int(bases.get(key) or 0)
        if key in starts:
            base = max(base, starts[key])
        values[key] = base + o + i + a
    for key, value in values.items():
        conn.execute(
            """
            INSERT INTO investigator_skills (investigator_id, skill_key, specialization, value, source)
            VALUES (?, ?, '', ?, 'allocation')
            ON CONFLICT(investigator_id, skill_key, specialization)
            DO UPDATE SET value=excluded.value, source='allocation',
                          updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
            WHERE investigator_skills.source <> 'manual'
            """,
            (inv.id, key, value),
        )
    for key in package_starts:      # lane X: the package's value wins over a lower one entered by hand before it
        conn.execute("UPDATE investigator_skills SET value=?, source='allocation', "
                     "updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE investigator_id=? AND skill_key=? "
                     "AND specialization='' AND source='manual' AND value<?", (values[key], inv.id, key, values[key]))
    keep = list(values)
    marks = ",".join("?" for _ in keep) or "''"
    conn.execute(
        f"DELETE FROM investigator_skills WHERE investigator_id=? AND source='allocation' "
        f"AND skill_key NOT IN ({marks})",
        (inv.id, *keep),
    )


def _slot_note_warnings(occ) -> List[Msg]:
    """Closing sweep P, P-8: the data's note on an elective slot (the Pulp Student/Intern's three fields of study, the
    Yogi's psychic skills) as a Review note for the Keeper; never an error. Not when the entry's issues already carry
    it (the standard entries: warn_occ_issues says it)."""
    from cocbot.ui.creation_text import slot_note
    out: List[Msg] = []
    for s in occ.slots:
        note = slot_note(s)
        if note and f"approximation: {note}" not in occ.issues:
            out.append(Msg("cs_p_slot_note_review", occupation={"en": occ.name_en, "zh": occ.name_zh or occ.name_en},
                           note=note))
    return out


class CreationService:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.investigators = InvestigatorService(conn)
        self.kept_title: Optional[str] = None      # sweep P: the typed title the last set_occupation kept

    # --- helpers ---------------------------------------------------------------
    def _draft(self, actor_id: object, investigator_id: int) -> Investigator:
        return self._require_draft(self.investigators.get(actor_id, investigator_id, include_archived=False))

    @staticmethod
    def _require_draft(inv: Investigator) -> Investigator:
        if inv.status != STATUS_DRAFT:
            raise InvalidState(Msg("not_draft"))
        return inv

    def creation_cap(self, inv: Investigator) -> Optional[SkillCap]:
        """lane Ha: the cap on starting skills in force for this draft, read now from the campaign it is made for
        (cocbot.campaigns.creation.creation_rules); None: no campaign, or the campaign has no cap."""
        cr = creation_rules(self.conn, inv)
        return SkillCap(cr.cap, cr.campaign.name) if cr.cap is not None and cr.campaign is not None else None

    def occupation_of(self, inv: Investigator) -> Optional[Occupation]:
        return catalogue.get(self.conn, inv.occupation_id) if inv.occupation_id else None

    def _require_occupation(self, inv: Investigator) -> Occupation:
        occ = self.occupation_of(inv)
        if occ is None:
            raise InvalidState(Msg("choose_occupation_first"))
        return occ

    def _commit_and_reload(self, actor_id: object, inv: Investigator, step: Optional[str] = None) -> Investigator:
        fresh = self.investigators.get(actor_id, inv.id)
        sync_allocated_skills(self.conn, fresh)
        if step:
            repo.update(self.conn, inv.id, {"creation_step": step})
        specs.drop_unused(self.conn)          # a specialization this change stopped using (docs/PULP.md)
        self.conn.commit()
        return self.investigators.get(actor_id, inv.id)

    # --- occupation ------------------------------------------------------------
    def has_occupation_progress(self, inv: Investigator) -> bool:
        if load_picks(self.conn, inv.id):
            return True
        return any(o for o, _ in load_points(self.conn, inv.id).values())

    def set_occupation(self, actor_id: object, investigator_id: int, occupation_ref: object,
                       force: bool = False, expect_rev: Optional[int] = None) -> Investigator:
        with self.investigators.writing(actor_id, investigator_id, expect_rev) as inv:
            self._require_draft(inv)
            occ = catalogue.find(self.conn, actor_id, str(occupation_ref), ruleset=inv.ruleset)
            if occ is None:
                raise NotFound(Msg("no_occupation_match", ref=repr(str(occupation_ref))))
            return self._occupation(actor_id, inv, occ, force)

    def _occupation(self, actor_id: object, inv: Investigator, occ: Occupation, force: bool) -> Investigator:
        """The write of set_occupation, in the caller's transaction (touched already)."""
        try:
            if inv.occupation_id == occ.id:
                self.conn.rollback()              # the same occupation: nothing to write
                return inv
            if inv.occupation_id and self.has_occupation_progress(inv) and not force:
                raise InvalidState(Msg("confirm_occupation_change"))
            self.conn.execute("DELETE FROM investigator_occupation_picks WHERE investigator_id=?", (inv.id,))
            self.conn.execute("DELETE FROM investigator_quick_values WHERE investigator_id=?", (inv.id,))   # fx16d
            self.conn.execute("UPDATE investigator_skill_points SET occupation_points=0 WHERE investigator_id=?",
                              (inv.id,))
            self.conn.execute("DELETE FROM investigator_skill_points WHERE investigator_id=? "
                              "AND occupation_points=0 AND interest_points=0 AND archetype_points=0 AND package_points=0", (inv.id,))
            # sweep P: a title the player typed stays (the sheet shows it with this occupation's name); a blank one,
            # or the name of the occupation chosen before, becomes this one's
            typed = (inv.occupation or "").strip()
            before = catalogue.get(self.conn, inv.occupation_id) if inv.occupation_id else None
            from cocbot.ui.creation_text import is_catalogue_name, occupation_names
            auto = (not typed or (before is not None and typed in occupation_names(before))
                    or typed in occupation_names(occ)
                    or is_catalogue_name(self.conn, typed))       # fx13p: a catalogue name is never a typed title
            self.kept_title = None if auto else typed
            repo.update(self.conn, inv.id, {"occupation_id": occ.id, "skill_point_stat": None,
                                            **({"occupation": occ.name_en[:100]} if auto else {})})
            return self._commit_and_reload(actor_id, inv, "choices" if pick_positions(occ) else "allocation")
        except Exception:
            self.conn.rollback()
            raise

    def create_homebrew(self, actor_id: object, investigator_id: int, name: str, credit_range: str,
                        formula: str, force: bool = False, expect_rev: Optional[int] = None) -> Investigator:
        """A homebrew occupation (the owner's catalogue row), then the occupation is set to it, in one
        transaction after the revision is compared (a stale form makes nothing). Like any change of occupation
        it is refused (``confirm_occupation_change``) while picks or occupation points would be cleared and
        ``force`` is not given: then nothing at all is written, and the refusal's ``homebrew`` carries what the
        form held, as (name as it would be stored, credit range, formula), so that the confirmation names it
        and its Confirm makes it with ``force`` (one transaction again)."""
        with self.investigators.writing(actor_id, investigator_id, expect_rev) as inv:
            self._require_draft(inv)
            parts = str(credit_range or "").replace("–", "-").split("-")
            try:
                lo, hi = (int(p) for p in parts) if len(parts) == 2 else (None, None)
            except ValueError:
                lo = hi = None
            if lo is None:
                raise ValidationError(Msg("credit_range_format"))
            try:
                formula_choice = catalogue.parse_formula_choice(formula)
                occ = catalogue.create_homebrew(self.conn, actor_id, name, lo, hi, formula_choice, commit=False)
            except CatalogueError as e:
                raise ValidationError(e.args[0] if e.args else str(e)) from None
            if not force and inv.occupation_id and self.has_occupation_progress(inv):
                refusal = InvalidState(Msg("confirm_occupation_change"))
                refusal.homebrew = (occ.name_en, f"{lo}-{hi}", str(formula))   # type: ignore[attr-defined]
                raise refusal                     # ask first (R6): rolled back, the occupation row too
            return self._occupation(actor_id, inv, occ, True)

    # --- choices ---------------------------------------------------------------
    def set_pick(self, actor_id: object, investigator_id: int, slot_index: int, pick_index: int,
                 skill: str, expect_rev: Optional[int] = None) -> Investigator:
        with self.investigators.writing(actor_id, investigator_id, expect_rev) as inv:
            occ = self._require_occupation(self._require_draft(inv))
            sd = resolve_skill(skill, conn=self.conn)
            if sd is None:
                raise ValidationError(Msg("unknown_skill", text=repr(str(skill))))
            picks = load_picks(self.conn, inv.id)
            err = validate_pick(occ, picks, slot_index, pick_index, sd.key, all_skill_keys(self.conn, inv.ruleset),
                                specs.slot_families(self.conn))
            if err:
                raise ValidationError(err)
            old = picks.get((slot_index, pick_index))
        try:
            self.conn.execute(
                """
                INSERT INTO investigator_occupation_picks (investigator_id, slot_index, pick_index, skill_key)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(investigator_id, slot_index, pick_index) DO UPDATE SET skill_key=excluded.skill_key
                """,
                (inv.id, slot_index, pick_index, sd.key),
            )
            if old and old != sd.key:
                self._drop_occupation_points(inv.id, old, occ, {**picks, (slot_index, pick_index): sd.key})
            done = len(load_picks(self.conn, inv.id)) == len(pick_positions(occ))
            return self._commit_and_reload(actor_id, inv, "allocation" if done else "choices")
        except Exception:
            self.conn.rollback()
            raise

    def preview_slot_picks(self, inv: Investigator, slot_index: int, keys: Sequence[str],
                           pending: Sequence[Tuple[str, str, str]] = ()
                           ) -> Tuple[List[str], List[Tuple[str, int]]]:
        """Validate a whole group of picks for one slot without saving.

        Returns (resolved keys, refunds) where refunds lists (skill, occupation
        points) that saving would return to the budget because the skill stops
        being an occupation skill. ``pending``: (key, family, label) of specializations
        named on a screen and not saved yet (cocbot.specializations); their keys need no row.
        """
        occ = self._require_occupation(inv)
        if not 0 <= slot_index < len(occ.slots) or not is_choice(occ.slots[slot_index]):
            raise ValidationError(Msg("pick_no_such"))
        slot = occ.slots[slot_index]
        count = choice_count(slot)
        resolved: List[str] = []
        named = {p[0] for p in pending}
        for k in keys:
            sd = SimpleNamespace(key=k) if k in named else resolve_skill(k, conn=self.conn)
            if sd is None:
                raise ValidationError(Msg("unknown_skill", text=repr(str(k))))
            if sd.key in resolved:
                raise ValidationError(Msg("pick_taken"))
            resolved.append(sd.key)
        if len(resolved) > count:
            raise ValidationError(Msg("group_too_many", n=count))
        picks = load_picks(self.conn, inv.id)
        others = {pos: k for pos, k in picks.items() if pos[0] != slot_index}
        new_picks = dict(others)
        all_keys = all_skill_keys(self.conn, inv.ruleset)
        families = specs.slot_families(self.conn)
        for p, key in enumerate(resolved):
            err = validate_pick(occ, new_picks, slot_index, p, key, all_keys, families)
            if err:
                raise ValidationError(err)
            new_picks[(slot_index, p)] = key
        still = set(occupation_skills(occ, new_picks))
        points = load_points(self.conn, inv.id)
        refunds = [(k, points[k][0]) for pos, k in picks.items()
                   if pos[0] == slot_index and k not in still and points.get(k, (0, 0))[0]]
        return resolved, refunds

    def set_slot_picks(self, actor_id: object, investigator_id: int, slot_index: int,
                       keys: Sequence[str], pending: Sequence[Tuple[str, str, str]] = (),
                       expect: Optional[Tuple[Sequence[str], Sequence[Tuple[str, int]]]] = None,
                       expect_rev: Optional[int] = None) -> Investigator:
        """Replace every pick of one slot at once (all or nothing).

        Occupation points on skills that leave the occupation are refunded;
        personal-interest points stay. ``pending``: specializations named on the screen, defined
        here in the same transaction (cocbot.specializations.ensure). ``expect``: (the slot's saved
        picks, the refunds) the player was shown; when the saved state no longer gives exactly
        those, nothing is saved (ChoicesChanged) and the screen is shown again. ``expect_rev``: the revision
        the screen was drawn from, compared before anything else (StaleScreen).
        """
        with self.investigators.writing(actor_id, investigator_id, expect_rev) as inv:
            occ = self._require_occupation(self._require_draft(inv))
            specs.ensure_all(self.conn, pending)
            resolved, refunds = self.preview_slot_picks(inv, slot_index, keys)
            picks = load_picks(self.conn, inv.id)
            if expect is not None:
                saved = tuple(picks[(slot_index, p)] for p in range(choice_count(occ.slots[slot_index]))
                              if (slot_index, p) in picks)
                if saved != tuple(expect[0]) or sorted(refunds) != sorted(tuple(r) for r in expect[1]):
                    raise ChoicesChanged(Msg("group_stale"))
        removed = [k for pos, k in picks.items() if pos[0] == slot_index and k not in resolved]
        try:
            self.conn.execute("DELETE FROM investigator_occupation_picks WHERE investigator_id=? AND slot_index=?",
                              (inv.id, slot_index))
            for p, key in enumerate(resolved):
                self.conn.execute("INSERT INTO investigator_occupation_picks (investigator_id, slot_index, "
                                  "pick_index, skill_key) VALUES (?, ?, ?, ?)", (inv.id, slot_index, p, key))
            new_picks = {**{pos: k for pos, k in picks.items() if pos[0] != slot_index},
                         **{(slot_index, p): k for p, k in enumerate(resolved)}}
            for k in removed:
                self._drop_occupation_points(inv.id, k, occ, new_picks)
            done = len(new_picks) == len(pick_positions(occ))
            return self._commit_and_reload(actor_id, inv, "allocation" if done else "choices")
        except Exception:
            self.conn.rollback()
            raise

    def _drop_occupation_points(self, investigator_id: int, skill_key: str, occ: Occupation, picks) -> None:
        if skill_key in occupation_skills(occ, picks):
            return
        self.conn.execute("DELETE FROM investigator_quick_values WHERE investigator_id=? AND skill_key=?",   # fx16d
                          (investigator_id, skill_key))
        self.conn.execute("UPDATE investigator_skill_points SET occupation_points=0 "
                          "WHERE investigator_id=? AND skill_key=?", (investigator_id, skill_key))
        self.conn.execute("DELETE FROM investigator_skill_points WHERE investigator_id=? AND skill_key=? "
                          "AND interest_points=0 AND archetype_points=0 AND package_points=0", (investigator_id, skill_key))

    def pick_options(self, inv: Investigator, slot_index: int, pick_index: int) -> List[str]:
        """Options still available for one pick (excludes skills used elsewhere)."""
        occ = self._require_occupation(inv)
        picks = load_picks(self.conn, inv.id)
        opts = slot_options(occ.slots[slot_index], all_skill_keys(self.conn, inv.ruleset), specs.slot_families(self.conn))
        used = set(fixed_taken(occ)) | {k for pos, k in picks.items() if pos != (slot_index, pick_index)}
        from cocbot.campaigns import modern            # batch 16, lane H: modern-only skills not offered (switch off),
        gone = modern.hidden(self.conn, inv)           # unless it is this pick already
        mine = picks.get((slot_index, pick_index))
        return [k for k in opts if k not in used and (k not in gone or k == mine)]

    # --- allocation --------------------------------------------------------------
    def allocate(self, actor_id: object, investigator_id: int, skill: str,
                 occupation_points: object = None, interest_points: object = None,
                 expect_rev: Optional[int] = None) -> Investigator:
        """Set the points on one skill. None leaves that budget unchanged; blank means 0. It checks before
        allocate_batch writes, so it compares the revision first, read-only (check_current)."""
        self.investigators.check_current(actor_id, investigator_id, expect_rev)
        inv = self._draft(actor_id, investigator_id)
        self._require_occupation(inv)
        sd = resolve_skill(skill, conn=self.conn)
        if sd is None:
            raise ValidationError(Msg("unknown_skill", text=repr(str(skill))))
        limit = SKILL_MAX if inv.is_pulp else POINTS_MAX   # Pulp: no 99 cap (docs/PULP.md 1.15)
        new_o = None if occupation_points is None else (parse_int(occupation_points, "Occupation points", 0,
                                                                    limit) or 0)
        new_i = None if interest_points is None else (parse_int(interest_points, "Interest points", 0,
                                                                limit) or 0)
        names = skill_display_names(self.conn, [sd.key])
        if skill_bases(self.conn, inv).get(sd.key) is None:
            raise InvalidState(Msg("base_unknown", names, skill=sd.key))
        manual = self.unreconciled(inv)
        if sd.key in manual:
            raise InvalidState(Msg("reconcile_first", names, skill=sd.key, value=manual[sd.key]))
        inv, _ = self.allocate_batch(actor_id, investigator_id, {sd.key: (new_o, new_i)}, MODE_SET,
                                     expect_rev=expect_rev)
        return inv

    def preview_batch(self, inv: Investigator, proposals: Dict[str, Tuple[Optional[int], Optional[int]]],
                      mode: str = MODE_SET) -> BatchResult:
        """Evaluate an allocation batch without saving anything."""
        occ = self._require_occupation(inv)
        if mode not in (MODE_SET, MODE_ADD):
            raise ValidationError(f"Unknown mode {mode!r}.")
        current = load_points(self.conn, inv.id)
        budgets = self._budget_totals(inv, occ, current)
        names = skill_display_names(self.conn, list(proposals))
        for key in proposals:
            if not skill_offered(self.conn, inv.ruleset, key):
                raise ValidationError(Msg("skill_not_in_ruleset", names, skill=key))
        cap = self.creation_cap(inv)
        if inv.is_pulp:   # archetype points count towards totals; no 99 cap (docs/PULP.md 1.13, 1.15)
            result = evaluate_batch(occ, load_picks(self.conn, inv.id), current, proposals,
                                    skill_bases(self.conn, inv), budgets, mode, self.unreconciled(inv), names,
                                    skill_max=SKILL_MAX, archetype_points=_extra_points(self.conn, inv),
                                    cap=cap)
            if QS.applies(inv, self.conn):
                self._quick_batch(occ, inv, result, names)
            self._gate_batch(inv, result, names)                # batch 16, lane H
            return result
        result = evaluate_batch(occ, load_picks(self.conn, inv.id), current, proposals,
                                skill_bases(self.conn, inv), budgets, mode, self.unreconciled(inv), names, cap=cap,
                                archetype_points=_extra_points(self.conn, inv))    # lane X: package points count
        if QS.applies(inv, self.conn):      # lane B16 P2: a standard quick-fire draft, as a Pulp one
            self._quick_batch(occ, inv, result, names)
        self._gate_batch(inv, result, names)                    # batch 16, lane H
        return result

    def _gate_batch(self, inv: Investigator, result, names: Dict[str, str]) -> None:
        """Batch 16, lane H: a rise of the points on a psychic skill the hero may not hold, or on a modern-only skill
        with the switch off, is refused in words (gate_refusal); the whole batch is then refused, nothing saved."""
        for ch in result.changes:
            new, old = ch.new, ch.old
            if (sum(new) if isinstance(new, tuple) else new) > (sum(old) if isinstance(old, tuple) else old):
                why = gate_refusal(self.conn, inv, ch.key, names)
                if why is not None and why not in result.errors:
                    result.errors.append(why)

    def allocate_batch(self, actor_id: object, investigator_id: int,
                       proposals: Dict[str, Tuple[Optional[int], Optional[int]]],
                       mode: str = MODE_SET, pending: Sequence[Tuple[str, str, str]] = (),
                       expect: Optional[Dict[str, Tuple[Optional[int], Optional[int]]]] = None,
                       expect_rev: Optional[int] = None,
                       ) -> Tuple[Investigator, BatchResult]:
        """Apply several allocation edits atomically: all of them, or none.

        ``proposals`` maps skill key -> (occupation, interest); see
        ``rules.evaluate_batch`` for the semantics of ``mode``. Raises
        ``BatchRejected`` (nothing saved) if any edit or the final budgets break
        the rules. ``pending``: specializations named on the screen, defined here in the same
        transaction as the points (cocbot.specializations.ensure). ``expect``: skill key -> the
        (occupation, interest) points a confirmation showed (None: not shown); when the saved points no
        longer are those, nothing is saved (ChoicesChanged) and the confirmation is shown again.
        ``expect_rev``: the revision the screen was drawn from, compared before anything else (StaleScreen).
        """
        with self.investigators.writing(actor_id, investigator_id, expect_rev) as inv:
            self._require_draft(inv)
            if expect is not None:
                now = load_points(self.conn, inv.id)
                for key, shown in expect.items():
                    if any(s is not None and s != c for s, c in zip(shown, now.get(key, (0, 0)))):
                        raise ChoicesChanged(Msg("points_stale"))
            specs.ensure_all(self.conn, pending)
            resolved: Dict[str, Tuple[Optional[int], Optional[int]]] = {}
            for skill, value in proposals.items():
                sd = resolve_skill(skill, conn=self.conn)
                if sd is None:
                    raise ValidationError(Msg("unknown_skill", text=repr(str(skill))))
                resolved[sd.key] = value
            result = self.preview_batch(inv, resolved, mode)
            if not result.ok:
                raise BatchRejected(result)       # the revision and any definition rolled back (writing)
        if not result.changes:
            self.conn.rollback()                  # nothing to save (a specialization named for nothing is not kept)
            return inv, result
        try:
            self._hold_skill_mode(inv)
            for ch in result.changes:
                # a hand-entered value equal to base carries no information
                self.conn.execute("DELETE FROM investigator_skills WHERE investigator_id=? AND skill_key=? "
                                  "AND source='manual' AND specialization=''", (inv.id, ch.key))
                o, i = ch.new
                if o == 0 and i == 0:
                    # a Pulp hero's archetype points on the skill stay (the row goes only when all are 0)
                    self.conn.execute("UPDATE investigator_skill_points SET occupation_points=0, interest_points=0 "
                                      "WHERE investigator_id=? AND skill_key=?", (inv.id, ch.key))
                    self.conn.execute("DELETE FROM investigator_skill_points WHERE investigator_id=? "
                                      "AND skill_key=? AND archetype_points=0 AND package_points=0", (inv.id, ch.key))
                else:
                    self.conn.execute(
                        """
                        INSERT INTO investigator_skill_points
                          (investigator_id, skill_key, occupation_points, interest_points)
                        VALUES (?, ?, ?, ?)
                        ON CONFLICT(investigator_id, skill_key)
                        DO UPDATE SET occupation_points=excluded.occupation_points,
                                      interest_points=excluded.interest_points
                        """,
                        (inv.id, ch.key, o, i),
                    )
            return self._commit_and_reload(actor_id, inv, "allocation"), result
        except Exception:
            self.conn.rollback()
            raise

    # --- review --------------------------------------------------------------------
    def check(self, actor_id: object, investigator_id: int, talents_allowed: Optional[int] = None) -> CreationCheck:
        inv = self.investigators.get(actor_id, investigator_id)
        return self.check_for(inv, talents_allowed)

    def check_for(self, inv: Investigator, talents_allowed: Optional[int] = None) -> CreationCheck:
        """Validate the whole creation. Pulp heroes (docs/PULP.md 1.2, 1.3, 1.8, 1.13-1.17) also get
        the archetype budget, the core characteristic (CX12: pending is an error, a value the core dice cannot give a warning), the archetype, talent and
        psychic problems, and no 99 cap; ``talents_allowed`` is the number of talents in force
        (None: cocbot.campaigns.creation.talents_in_force, the campaign's number or else the hero's own setting, ``Investigator.creation_talents``)."""
        occ = self._require_occupation(inv)
        manual = load_manual_values(self.conn, inv.id)
        points = load_points(self.conn, inv.id)
        from cocbot.characters import experience       # lane X: the experience package's points and checks
        pkg_points = load_package_points(self.conn, inv.id)
        if not inv.is_pulp:
            names = skill_display_names(self.conn, list(points) + occupation_skills(occ, load_picks(self.conn, inv.id))
                                        + list(manual) + list(pkg_points))
            c = check_creation(occ, inv.characteristics, load_picks(self.conn, inv.id), points,
                               creation_bases(self.conn, inv), manual, names, inv.skill_point_stat,
                               cap=self.creation_cap(inv), package_points=pkg_points)
            mythos_ceiling(c)                                   # fx12b
            experience.check(self.conn, inv, c, pkg_points, names)
            self._quick_check(inv, occ, c, points, names)       # lane B16 P2: the standard quick-fire skill step
            from cocbot.characters import age as age_rules      # lane AG: the age line in place of warn_age
            note = age_rules.review_note(self.conn, inv)
            c.warnings = [note if getattr(w, "code", None) == "warn_age" else w for w in c.warnings if note
                          or getattr(w, "code", None) != "warn_age"]
            # Lore is an uncommon skill in standard 7e (Keeper Rulebook p. 56): a note for the Keeper
            c.warnings += [Msg("warn_lore_uncommon", names, skill=k) for k, (o, i) in points.items()
                           if (o or i) and (k == "lore" or specs.family_of(k) == "lore")]
            c.warnings += self._family_warnings(inv, points, {}, manual, names)
            c.warnings += self._spec_warnings(occ, load_picks(self.conn, inv.id), names)       # sweep O
            c.warnings += self._campaign_warnings(inv)
            c.errors += self._own_twins(inv, points, {}, pkg_points, manual)                  # sweep P
            return c
        arch_points = load_archetype_points(self.conn, inv.id)
        names = skill_display_names(self.conn, list(points) + occupation_skills(occ, load_picks(self.conn, inv.id))
                                    + list(manual) + list(arch_points) + list(pkg_points))
        c = check_creation(occ, inv.characteristics, load_picks(self.conn, inv.id), points,
                           creation_bases(self.conn, inv), manual, names, inv.skill_point_stat,
                           skill_max=SKILL_MAX, archetype_points=arch_points, cap=self.creation_cap(inv),
                           package_points=pkg_points)
        mythos_ceiling(c)                                       # fx12b
        experience.check(self.conn, inv, c, pkg_points, names)
        self._quick_check(inv, occ, c, points, names)           # batch fifteen C: the quick-fire skill step
        c.warnings = [w for w in c.warnings if getattr(w, "code", None) != "warn_age"]   # docs/PULP.md 1.4
        self._pulp_checks(inv, c, points, arch_points, talents_allowed, names, occ.key)
        c.warnings += self._family_warnings(inv, points, arch_points, manual, names)
        c.warnings += self._spec_warnings(occ, load_picks(self.conn, inv.id), names)           # sweep O
        c.warnings += _slot_note_warnings(occ)                                                  # closing sweep P, P-8
        c.warnings += self._campaign_warnings(inv)
        c.errors += self._own_twins(inv, points, arch_points, pkg_points, manual)              # sweep P
        return c

    def _own_twins(self, inv: Investigator, *held) -> List[Msg]:
        """sweep P: a Language (X) picked or given points or a value where X is the own language's name: an error
        (one language, one score)."""
        keys = [k for d in (*held, dict.fromkeys(load_picks(self.conn, inv.id).values())) for k in d]
        return [specs.own_twin_msg(self.conn, inv, k) for k in specs.own_language_twins(self.conn, inv, keys)]

    def _spec_warnings(self, occ: Occupation, picks: Dict[Tuple[int, int], str], names: Dict[str, str]) -> List[Msg]:
        """sweep O: a slot for which the occupation names the specialization (the slot's ``spec``: Aviator's Pilot
        (Aircraft), Doctor's Latin, Engineer's Technical Drawing) holding another one of that family: a note for the
        Keeper at Review, kept on the finished sheet's notes. Informs only; the Keeper may agree to it."""
        fams = specs.slot_families(self.conn)
        out: List[Msg] = []
        for i, s in enumerate(occ.slots):
            if not s.spec:
                continue
            spec_families = [o for o in s.options if specs.is_family(o)] + specs.families_listed(s.options, fams)
            for p in range(choice_count(s)):
                k = picks.get((i, p))
                fam = next((f for f in spec_families if k and (specs.family_of(k) == f or k in fams.get(f, ()))), None)
                if fam is None:
                    continue           # no pick yet, or a pick of the slot's other kind (Smuggler: Drive Auto)
                wanted = [(specs.existing_skill(self.conn, fam, lab) or (specs.key_for(fam, lab),))[0]
                          for lab in s.spec]
                if k in wanted:
                    continue
                shown = [specs.display_names(self.conn, fam, lab) for lab in s.spec]
                want = {lang: render("sw_o_or", lang).join(d[lang] for d in shown) for lang in ("en", "zh")}
                have = {lang: specs.names_for(self.conn, [k], lang).get(k) or names.get(k, k) for lang in ("en", "zh")}
                out.append(Msg("sw_o_spec_other", occupation={"en": occ.name_en, "zh": occ.name_zh or occ.name_en},
                               wanted=want, have=have))
        return out

    def _campaign_warnings(self, inv: Investigator) -> List[Msg]:
        """lane Ha: a draft made for a campaign whose ruleset it does not play (and the campaign allows no other)
        gets a note pointing to the ruleset switch and the Campaign control; a warning, not an error."""
        camp = creation_rules(self.conn, inv).campaign
        if camp is None or camp.accepts(inv.ruleset):
            return []
        from cocbot.i18n import render
        rules = {lang: render("pc_rules_pulp" if camp.ruleset == "pulp" else "pc_rules_coc7e", lang)
                 for lang in ("en", "zh")}
        return [Msg("ha_warn_ruleset", campaign=camp.name, rules=rules)]

    def _family_warnings(self, inv: Investigator, points: Dict[str, Tuple[int, int]], arch_points: Dict[str, int],
                         manual: Dict[str, int], names: Dict[str, str]) -> List[Msg]:
        """Points or a hand-entered value above base on a family's own skill (rows from before
        specializations): a note to name the specialization (docs/PULP.md "Specializations")."""
        bases = skill_bases(self.conn, inv)
        out = []
        for k in dict.fromkeys([*points, *arch_points, *manual]):
            if not specs.is_family(k):
                continue
            if sum(points.get(k, (0, 0))) or arch_points.get(k, 0) or (k in manual and manual[k] != bases.get(k)):
                out.append(Msg("warn_family_points", {**names, **skill_display_names(self.conn, [k])}, skill=k))
        return out

    def _pulp_checks(self, inv: Investigator, c: CreationCheck, points: Dict[str, Tuple[int, int]],
                     arch_points: Dict[str, int], talents_allowed: Optional[int], names: Dict[str, str],
                     occupation_key: Optional[str] = None) -> None:
        from cocbot.pulp import rules as pulp_rules
        arch = pulp_data.archetype(inv.archetype_key) if inv.archetype_key else None
        if arch is None or not inv.core_characteristic:
            c.errors.append(Msg("archetype_required"))
        core = inv.core_characteristic
        core_value = inv.characteristics.get(core) if core else None
        if core and inv.core_pending:       # CX12: not yet rolled, entered or kept as the core (docs/PULP.md 1.3)
            c.errors.append(Msg("core_pending", stat=core, value=core_value))
        elif core and pulp_rules.core_value_unusual(core_value):
            c.warnings.append(Msg("warn_core_value", stat=core, value=core_value,
                                  values=", ".join(str(v) for v in pulp_rules.CORE_VALUES),
                                  quick=generation.QUICK_FIRE_CORE))
        c.archetype_budget = arch.bonus_points if arch is not None else None
        c.archetype_spent = sum(arch_points.values())
        allowed = set(archetype_skill_keys(self.conn, inv))
        for key in arch_points:
            if key not in allowed:
                c.errors.append(Msg("arch_points_off_list", names, skill=key))
        budget = c.archetype_budget or 0
        if c.archetype_spent > budget:
            c.errors.append(Msg("arch_overspent", n=c.archetype_spent - budget))
        elif c.archetype_budget is not None and c.archetype_unspent:
            c.warnings.append(Msg("warn_arch_unspent", n=c.archetype_unspent))
        rows = repo.load_talents(self.conn, inv.id)
        creation = [k for k, kind, source, _ in rows if kind == "pulp" and source == "creation"]
        allowed_n = talents_allowed if talents_allowed is not None else talents_in_force(self.conn, inv)   # lane Ha
        from cocbot.campaigns.creation import talents_bound          # sweep O: the campaign's number binds a draft
        bound = talents_allowed is None and talents_bound(self.conn, inv)
        errors, warnings = pulp_rules.talent_problems(creation, arch, allowed_n, bound)
        c.errors.extend(errors)
        c.warnings.extend(warnings)
        spent = [k for k in dict.fromkeys(list(points) + list(arch_points))
                 if sum(points.get(k, (0, 0))) + arch_points.get(k, 0) > 0]
        from cocbot.pulp import psychic_points          # batch 16, lane H: psychic points stop Finish (zero_stops)
        c.warnings.extend(unlock_warnings(self.conn, [k for k in spent if k not in psychic_points.psychic_keys()],
                                          inv.talents, names))
        # FX10: one psychic skill per Psychic Power talent (p. 25); the routes of p. 86 get a note
        on = {k for k in psychic_points.psychic_keys() if (inv.skills.get(k) or 0) > 0}
        held = pulp_rules.PSYCHIC_TALENT in inv.talents
        if held and psychic_points.chosen(inv.talents) not in on:
            c.warnings.append(Msg("warn_psychic_unused", n=0, allowed=pulp_rules.PSYCHIC_SKILLS_PER_TALENT))
        if (held or on) and not pulp_rules.psychic_route_ok(inv.archetype_key, occupation_key):
            c.warnings.append(Msg("warn_psychic_route"))
        # sweep S, S11's note on points off the talent's power is now a stop of Finish (batch 16, lane H: zero_stops)

    def next_step(self, inv: Investigator) -> str:
        if inv.missing_characteristics:
            return "characteristics"
        from cocbot.characters import age as age_rules      # lane AG: before anything uses the characteristics
        if age_rules.status(self.conn, inv) == age_rules.PENDING:
            return "age"
        occ = self.occupation_of(inv)
        if occ is None:
            return "occupation"
        if len(load_picks(self.conn, inv.id)) < len(pick_positions(occ)):
            return "choices"
        if self.unreconciled(inv):
            return "review"
        c = self.check_for(inv)
        if any(c.unspent) or c.archetype_unspent or c.package_unspent or not c.ok:
            return "allocation"
        return "review"

    # --- Pulp archetype points (docs/PULP.md 1.13) ------------------------------------
    def _pulp_draft(self, actor_id: object, investigator_id: int) -> Investigator:
        inv = self._draft(actor_id, investigator_id)
        if not inv.is_pulp:
            raise InvalidState(Msg("pulp_only"))
        return inv

    def preview_archetype_batch(self, inv: Investigator, proposals: Dict[str, Optional[int]],
                                mode: str = MODE_SET) -> ArchetypeBatchResult:
        """Evaluate archetype-point edits without saving (skill key -> points; None = unchanged)."""
        if not inv.is_pulp:
            raise InvalidState(Msg("pulp_only"))
        self._require_occupation(inv)
        if mode not in (MODE_SET, MODE_ADD):
            raise ValidationError(f"Unknown mode {mode!r}.")
        arch = pulp_data.archetype(inv.archetype_key) if inv.archetype_key else None
        if arch is None:
            raise InvalidState(Msg("archetype_required"))
        names = skill_display_names(self.conn, list(proposals))
        manual = self.unreconciled(inv)     # FX4: the same gate as the other two budgets
        for key in proposals:
            if key in manual:
                raise InvalidState(Msg("reconcile_first", names, skill=key, value=manual[key]))
        others = load_points(self.conn, inv.id)      # lane X: package points count with the other points
        for k, v in load_package_points(self.conn, inv.id).items():
            o, i = others.get(k, (0, 0))
            others[k] = (o, i + v)
        result = evaluate_archetype_batch(archetype_skill_keys(self.conn, inv, list(proposals)),
                                          load_archetype_points(self.conn, inv.id),
                                          others, proposals, skill_bases(self.conn, inv),
                                          arch.bonus_points, mode, SKILL_MAX, names, cap=self.creation_cap(inv))
        self._gate_batch(inv, result, names)                    # batch 16, lane H
        return result

    def allocate_archetype(self, actor_id: object, investigator_id: int, proposals: Dict[str, Optional[int]],
                           mode: str = MODE_SET, pending: Sequence[Tuple[str, str, str]] = (),
                           expect_rev: Optional[int] = None) -> Tuple[Investigator, ArchetypeBatchResult]:
        """Apply archetype-point edits atomically (all or none); raises BatchRejected-like
        ``ArchetypeRejected`` when any edit or the final budget breaks the rules. ``pending``: as in
        allocate_batch."""
        with self.investigators.writing(actor_id, investigator_id, expect_rev) as inv:
            if not self._require_draft(inv).is_pulp:
                raise InvalidState(Msg("pulp_only"))
            specs.ensure_all(self.conn, pending)
            resolved: Dict[str, Optional[int]] = {}
            for skill, value in proposals.items():
                sd = resolve_skill(skill, conn=self.conn)
                if sd is None:
                    raise ValidationError(Msg("unknown_skill", text=repr(str(skill))))
                resolved[sd.key] = value
            result = self.preview_archetype_batch(inv, resolved, mode)
            if not result.ok:
                raise ArchetypeRejected(result)   # the revision and any definition rolled back (writing)
        if not result.changes:
            self.conn.rollback()                  # nothing to save (a specialization named for nothing is not kept)
            return inv, result
        try:
            for ch in result.changes:
                # a hand-entered value equal to base carries no information (as in allocate_batch)
                self.conn.execute("DELETE FROM investigator_skills WHERE investigator_id=? AND skill_key=? "
                                  "AND source='manual' AND specialization=''", (inv.id, ch.key))
                self.conn.execute(
                    """
                    INSERT INTO investigator_skill_points (investigator_id, skill_key, archetype_points)
                    VALUES (?, ?, ?)
                    ON CONFLICT(investigator_id, skill_key) DO UPDATE SET archetype_points=excluded.archetype_points
                    """,
                    (inv.id, ch.key, ch.new),
                )
            self.conn.execute("DELETE FROM investigator_skill_points WHERE investigator_id=? AND occupation_points=0 "
                              "AND interest_points=0 AND archetype_points=0 AND package_points=0", (inv.id,))
            return self._commit_and_reload(actor_id, inv, "allocation"), result
        except Exception:
            self.conn.rollback()
            raise

    # --- formula choice ------------------------------------------------------------
    def set_formula_stat(self, actor_id: object, investigator_id: int, stat: Optional[str],
                         expect_rev: Optional[int] = None) -> Investigator:
        """Choose which characteristic an "X or Y" formula term uses (None = use the suggestion)."""
        with self.investigators.writing(actor_id, investigator_id, expect_rev) as inv:
            occ = self._require_occupation(self._require_draft(inv))
            alts = alternative_stats(occ)
            if stat is not None:
                stat = str(stat).upper()
                if stat not in alts:
                    raise ValidationError(Msg("formula_choice_invalid",
                                              occupation={"en": occ.name_en, "zh": occ.name_zh or occ.name_en},
                                              stats=", ".join(alts) or "—"))
            repo.update(self.conn, inv.id, {"skill_point_stat": stat})
            self.conn.commit()
        return self.investigators.get(actor_id, inv.id)

    # --- batch fifteen C: the quick-fire skill step (cocbot.pulp.quick_skills; Pulp Cthulhu p. 41) -------------------
    def _budget_totals(self, inv: Investigator, occ: Occupation,
                       points: Dict[str, Tuple[int, int]]) -> Tuple[Optional[int], Optional[int]]:
        """The (occupation, interest) totals the ordinary writers judge against. A quick-fire hero's occupation points
        are its quick-fire values (as many as it holds now: none to add here) and its interest the five +20s."""
        if QS.applies(inv, self.conn):
            return sum(o for o, _ in points.values()), QS.method(inv).interest_budget
        return (occupation_budget(occ, inv.characteristics, inv.skill_point_stat).total,
                interest_budget(inv.characteristics).total)

    def _quick_batch(self, occ: Occupation, inv: Investigator, result: BatchResult, names: Dict[str, str]) -> None:
        """An ordinary points batch of a quick-fire hero: occupation points are refused (the values have their own
        form), and the +20s are judged as Review judges them."""
        if any(ch.new[0] != ch.old[0] for ch in result.changes):
            result.errors[:] = [e for e in result.errors if getattr(e, "code", None) != "batch_occ_over"]
            result.errors.insert(0, Msg("b15c_occ_by_form", **QS.method(inv).params()))
        occ_keys = set(occupation_skills(occ, load_picks(self.conn, inv.id)))
        rows = [SimpleNamespace(key=ch.key, interest_points=ch.new[1], is_occupation_skill=ch.key in occ_keys)
                for ch in result.changes if ch.new[1] != ch.old[1]]
        result.errors.extend(QS.other_problems(rows, names, QS.method(inv)))

    def _quick_check(self, inv: Investigator, occ: Occupation, c: CreationCheck, points: Dict[str, Tuple[int, int]],
                     names: Dict[str, str]) -> None:
        """Review and Finish of a quick-fire hero: the values in place of the occupation budget (each once, on the
        occupation's skills and Credit Rating), the five +20s in place of the interest budget."""
        if not QS.applies(inv, self.conn):
            return
        drop = ("occ_overspent", "int_overspent", "warn_occ_unspent", "warn_int_unspent")
        c.errors = [e for e in c.errors if getattr(e, "code", None) not in drop]
        c.warnings = [w for w in c.warnings if getattr(w, "code", None) not in drop]
        c.occupation_budget = Budget(c.occupation_spent)
        m = QS.method(inv)                  # lane B16 P2: the draft's book's numbers
        c.interest_budget = Budget(m.interest_budget)
        if c.interest_spent > m.interest_budget:
            c.errors.append(Msg("int_overspent", n=c.interest_spent - m.interest_budget))
        elif c.interest_remaining:
            c.warnings.append(Msg("b15c_warn_others", n=-(-c.interest_remaining // m.boost), **m.params()))
        left = QS.left_out(self.conn, inv, occupation_skills(occ, load_picks(self.conn, inv.id)))   # fix FX16 D
        assigned = QS.values_now(self.conn, inv, occ)
        bases = {}
        for row in c.rows:
            if not row.is_occupation_skill or row.key == QS.CREDIT_RATING or row.key in left:
                continue
            value = assigned.get(row.key)
            bases[row.key] = row.base
            if value and value <= row.base:
                c.warnings.append(Msg("fx17a3_move", names, skill=row.key, value=value, base=row.base))
        f = QS.fit(assigned, occ.credit_max, m, left, bases)
        for key in f.high_bases:
            c.warnings.append(Msg("fx17a3_high", names, skill=key, base=bases[key]))
        c.errors += QS.problems(f, complete=True)
        c.errors += QS.other_problems(c.rows, names, m)
        import dataclasses
        c.quick = dataclasses.replace(f, others=sum(1 for r in c.rows if r.interest_points and not r.is_occupation_skill))

    def preview_quick(self, inv: Investigator, values: Dict[str, int]) -> SimpleNamespace:
        """What saving quick-fire values (skill key -> the value; 0: none) would do, nothing written: changes as
        (key, occupation points before, after) and the refusals."""
        occ = self._require_occupation(inv)
        if not QS.applies(inv, self.conn):
            raise InvalidState(Msg("b15c_not_quick"))
        names = skill_display_names(self.conn, list(values))
        bases = creation_bases(self.conn, inv)
        current = load_points(self.conn, inv.id)
        occ_keys = set(occupation_skills(occ, load_picks(self.conn, inv.id)))
        manual = self.unreconciled(inv)
        errors: List[Msg] = []
        changes: List[Tuple[str, int, int]] = []
        # fx16d: the values given to skills that start at or above them (no points say which), as stored, then as typed
        stored = QS.held_values(self.conn, inv, current, bases, list(occ_keys))
        held: Dict[str, int] = dict(stored)
        refused = {}
        final = dict(current)
        for key, value in values.items():
            v = int(value)
            if not skill_offered(self.conn, inv.ruleset, key):
                errors.append(Msg("skill_not_in_ruleset", names, skill=key))
                continue
            base = bases.get(key)
            if v and key not in occ_keys:
                errors.append(Msg("b15c_err_not_occ", names, skill=key))
                continue
            if v and specs.is_family(key):
                errors.append(name_first(key, names))
                continue
            if base is None:
                errors.append(Msg("base_unknown", names, skill=key))
                continue
            if v and v <= int(base):
                refused[key] = v
                continue
            if v and key == QS.CREDIT_RATING and not occ.credit_min <= v <= occ.credit_max:
                errors.append(Msg("credit_range", value=v, min=occ.credit_min, max=occ.credit_max))   # fx15c: as Review
                continue
            if key in manual:
                errors.append(Msg("reconcile_first", names, skill=key, value=manual[key]))
                continue
            old_o, old_i = current.get(key, (0, 0))
            new_o = v - int(base) if v else 0
            why = gate_refusal(self.conn, inv, key, names) if new_o > old_o else None
            if why is not None:                         # batch 16, lane H
                errors.append(why)
                continue
            if new_o != old_o:
                changes.append((key, old_o, new_o))
                final[key] = (new_o, old_i)
            held.pop(key, None)  # zero clears an old placement, a positive value replaces it with real points
        m = QS.method(inv)
        after = QS.assigned_values(final, bases, occ.credit_max, held, m)
        left = QS.left_out(self.conn, inv, sorted(occ_keys))
        offered = {k: bases.get(k) for k in sorted(occ_keys) if k not in left}
        f = QS.fit(after, occ.credit_max, m, left, offered)
        for key, value in refused.items():
            higher = [str(v) for v in f.missing if v > bases[key]]
            targets = [k for k, base in offered.items()
                       if k not in after and k not in manual and base is not None and base < value
                       and (k != QS.CREDIT_RATING or occ.credit_min <= value <= occ.credit_max)
                       and gate_refusal(self.conn, inv, k, names) is None]
            places = {lang: ", ".join(skill_display_names(self.conn, targets, lang).values())
                      for lang in ("en", "zh")} if targets else Msg("fx17y_none")
            errors.append(Msg("fx17y_base", names, skill=key, base=bases[key], value=value,
                              higher=", ".join(higher) or Msg("fx17y_none"), places=places))
        errors += QS.problems(f, complete=False)
        before = QS.assigned_values(current, bases, occ.credit_max, stored, m)
        pointed = {k for k, _, _ in changes}
        moved = [(k, before.get(k), after.get(k)) for k in dict.fromkeys(list(before) + list(after))
                 if k not in pointed and before.get(k) != after.get(k)]
        return SimpleNamespace(changes=changes, errors=errors, fit=f, held=held, moved=moved, bases=bases,
                               write_held=held != stored)

    def set_quick_skills(self, actor_id: object, investigator_id: int, values: Dict[str, int],
                         pending: Sequence[Tuple[str, str, str]] = (), expect_rev: Optional[int] = None) -> Investigator:
        """Save quick-fire values (preview_quick): all of them or none (QuickRejected). Stored as occupation points,
        the value less the skill's base, so every reader of points sees them."""
        with self.investigators.writing(actor_id, investigator_id, expect_rev) as inv:
            self._require_draft(inv)
            specs.ensure_all(self.conn, pending)
            resolved: Dict[str, int] = {}
            for skill, value in values.items():
                sd = resolve_skill(skill, conn=self.conn)
                if sd is None:
                    raise ValidationError(Msg("unknown_skill", text=repr(str(skill))))
                resolved[sd.key] = int(value)
            result = self.preview_quick(inv, resolved)
            if result.errors:
                raise QuickRejected(result)
        if not result.changes and not result.write_held:
            self.conn.rollback()
            return inv
        try:
            self._hold_skill_mode(inv)
            self.conn.execute("DELETE FROM investigator_quick_values WHERE investigator_id=?", (inv.id,))   # fx16d
            self.conn.executemany("INSERT INTO investigator_quick_values (investigator_id, skill_key, value) "
                                  "VALUES (?, ?, ?)", [(inv.id, k, v) for k, v in result.held.items()])
            for key, _, new_o in result.changes:
                self.conn.execute("DELETE FROM investigator_skills WHERE investigator_id=? AND skill_key=? "
                                  "AND source='manual' AND specialization=''", (inv.id, key))
                self.conn.execute(
                    "INSERT INTO investigator_skill_points (investigator_id, skill_key, occupation_points) VALUES (?, ?, ?) "
                    "ON CONFLICT(investigator_id, skill_key) DO UPDATE SET occupation_points=excluded.occupation_points",
                    (inv.id, key, new_o))
            self.conn.execute("DELETE FROM investigator_skill_points WHERE investigator_id=? AND occupation_points=0 "
                              "AND interest_points=0 AND archetype_points=0 AND package_points=0", (inv.id,))
            return self._commit_and_reload(actor_id, inv, "allocation")
        except Exception:
            self.conn.rollback()
            raise

    def switch_to_quick(self, actor_id: object, investigator_id: int, expect_rev: Optional[int] = None) -> Investigator:
        """fx15c: a draft on the quick-fire array that holds ordinary points takes the quick-fire step: its occupation
        and interest points are cleared (archetype and package points stay), through allocate_batch."""
        inv = self._draft(actor_id, investigator_id)
        if not QS.array(inv):
            raise InvalidState(Msg("b15c_not_quick"))
        zero = {k: (0, 0) for k, (o, i) in load_points(self.conn, inv.id).items() if o or i}
        if zero:
            self.allocate_batch(actor_id, investigator_id, zero, MODE_SET, expect_rev=expect_rev)
            expect_rev = None                   # the same press: its first write took the revision
        with self.investigators.writing(actor_id, investigator_id, expect_rev) as inv:   # fx15x, X-4: the choice kept
            repo.update(self.conn, inv.id, {"quick_skills": 1})
            self.conn.execute("DELETE FROM investigator_quick_values WHERE investigator_id=?", (inv.id,))   # fx16d
            self.conn.commit()
        return self.investigators.get(actor_id, investigator_id)

    def _hold_skill_mode(self, inv: Investigator) -> None:
        """fx15x, X-4: a write of skill points keeps the step the screen showed when it was made (quick_skills.applies
        on the draft before the write), so typing points never changes the step; only the switch does (and leaving the
        array: a write made off it keeps the point budgets)."""
        mode = 1 if QS.applies(inv, self.conn) else 0
        if inv.quick_skills is None or int(inv.quick_skills) != mode:
            repo.update(self.conn, inv.id, {"quick_skills": mode})

    # --- reconciling hand-entered values ------------------------------------------------
    def unreconciled(self, inv: Investigator) -> Dict[str, int]:
        """Hand-entered values that differ from base and therefore block validation."""
        bases = skill_bases(self.conn, inv)
        return {k: v for k, v in load_manual_values(self.conn, inv.id).items() if bases.get(k) != v}

    def reconcile(self, actor_id: object, investigator_id: int, skill: str, action: str,
                  expect_rev: Optional[int] = None) -> Investigator:
        """Resolve one hand-entered value: 'discard' it (back to base) or 'convert' it into points.

        Converting uses occupation points first when the skill is an occupation
        skill, then personal interest points, and only succeeds if the result
        satisfies the allocation rules. Nothing is removed without this explicit action.
        """
        with self.investigators.writing(actor_id, investigator_id, expect_rev) as inv:
            occ = self._require_occupation(self._require_draft(inv))
            sd = resolve_skill(skill, conn=self.conn)
            if sd is None:
                raise ValidationError(Msg("unknown_skill", text=repr(str(skill))))
            manual = load_manual_values(self.conn, inv.id)
            names = skill_display_names(self.conn, [sd.key])
            if sd.key not in manual:
                raise NotFound(Msg("no_manual_value", names, skill=sd.key))
            value = manual[sd.key]
            if action == "discard":
                try:
                    self.conn.execute("DELETE FROM investigator_skills WHERE investigator_id=? AND skill_key=? "
                                      "AND source='manual' AND specialization=''", (inv.id, sd.key))
                    return self._commit_and_reload(actor_id, inv)
                except Exception:
                    self.conn.rollback()
                    raise
            if action != "convert":
                raise ValidationError(Msg("reconcile_action"))
            if not skill_offered(self.conn, inv.ruleset, sd.key):
                raise ValidationError(Msg("skill_not_in_ruleset", names, skill=sd.key))

            base = skill_bases(self.conn, inv).get(sd.key)
            if base is None:
                raise InvalidState(Msg("base_unknown", names, skill=sd.key))
            if sd.key == CTHULHU_MYTHOS:
                raise ValidationError(Msg("mythos_cannot_convert"))
            why = gate_refusal(self.conn, inv, sd.key, names) if value > int(base) else None
            if why is not None:                         # batch 16, lane H
                raise ValidationError(why)
            # archetype points already on the skill are part of the value (FX4)
            arch_on = _extra_points(self.conn, inv).get(sd.key, 0)      # archetype and package points (lane X)
            needed = value - int(base) - arch_on
            if needed < 0:
                if arch_on:
                    raise ValidationError(Msg("below_base_arch", names, skill=sd.key, value=value, base=base, arch=arch_on))
                raise ValidationError(Msg("below_base", names, skill=sd.key, value=value, base=base))
            points = load_points(self.conn, inv.id)
            cur_o, cur_i = points.get(sd.key, (0, 0))
            spent_o = sum(o for k, (o, _) in points.items() if k != sd.key)
            spent_i = sum(i for k, (_, i) in points.items() if k != sd.key)
            ob, ib = self._budget_totals(inv, occ, points)
            picks = load_picks(self.conn, inv.id)
            use_o = 0
            if sd.key in occupation_skills(occ, picks) and ob is not None and not QS.applies(inv, self.conn):   # b15c: values
                use_o = max(0, min(needed, ob - spent_o))
            use_i = needed - use_o
            cap = self.creation_cap(inv)
            if inv.is_pulp:   # archetype points count; no 99 cap (docs/PULP.md 1.13, 1.15)
                err = allocation_error(occ, picks, sd.key, use_o, use_i, int(base), (ob, ib), (spent_o, spent_i),
                                       skill_max=SKILL_MAX, archetype_points=arch_on, cap=cap)
            else:
                err = allocation_error(occ, picks, sd.key, use_o, use_i, int(base), (ob, ib), (spent_o, spent_i),
                                       archetype_points=arch_on, cap=cap)
            if err:
                raise ValidationError(Msg("convert_failed", names, skill=sd.key, value=value, reason=err))
            try:
                self._hold_skill_mode(inv)
                self.conn.execute("DELETE FROM investigator_skills WHERE investigator_id=? AND skill_key=? "
                                  "AND source='manual' AND specialization=''", (inv.id, sd.key))
                self.conn.execute(
                    """
                    INSERT INTO investigator_skill_points (investigator_id, skill_key, occupation_points, interest_points)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(investigator_id, skill_key)
                    DO UPDATE SET occupation_points=excluded.occupation_points, interest_points=excluded.interest_points
                    """,
                    (inv.id, sd.key, use_o, use_i),
                )
                return self._commit_and_reload(actor_id, inv)
            except Exception:
                self.conn.rollback()
                raise


__all__ = ["ArchetypeRejected", "BatchRejected", "QuickRejected", "CharacterError", "CreationService", "MODE_ADD", "MODE_SET", "STEPS",
           "UnspentPulpPoints", "archetype_skill_keys", "load_archetype_points", "load_package_points", "load_picks", "load_points",
           "skill_bases", "skill_offered", "sync_allocated_skills", "talent_starting_values"]
