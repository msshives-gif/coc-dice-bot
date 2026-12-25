"""Occupation choices, draft access and the skill rows shared by creation steps.

Allocated values are mirrored into investigator_skills so checks and sheets can
read them without reconstructing the point pools."""
from __future__ import annotations

import sqlite3
from types import SimpleNamespace
from typing import Dict, List, Optional, Sequence, Tuple

from cocbot.characters import creation_log
from cocbot.campaigns.creation import creation_rules
from cocbot.characters.models import STATUS_DRAFT, Investigator
from cocbot.characters.service import InvestigatorService
from engine.errors import InvalidState, NotFound, ValidationError
from cocbot.db import repo_investigators as repo
from cocbot.db.repo_skill_defs import resolve_skill, skill_display_names
from engine.text.i18n import Msg
from cocbot.characters.skill_bases import skill_bases
from cocbot.occupations import catalogue
from cocbot.occupations.catalogue import CatalogueError, Occupation
from cocbot.rulesets import normalize
from cocbot.pulp import data as pulp_data
from cocbot import specializations as specs
from cocbot.occupations.rules import (
    SkillCap, choice_count, fixed_taken, is_choice, occupation_skills, pick_positions, slot_picks,
    weapon_families, slot_options, validate_pick,
)


def choice_slots(occ) -> List[int]:
    """Slots holding choices: every choose/any slot, and a fixed slot naming a family's own skill
    (Other Language: the hero names the language)."""
    return [i for i, s in enumerate(occ.slots) if is_choice(s)]


class ChoicesChanged(InvalidState):
    """A confirmed change of occupation choices no longer matches the saved state the player was shown
    (another panel saved in between); nothing was saved."""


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


def _stored_picks(conn: sqlite3.Connection, investigator_id: int) -> Dict[Tuple[int, int], str]:
    rows = conn.execute(
        "SELECT slot_index, pick_index, skill_key FROM investigator_occupation_picks WHERE investigator_id=?",
        (investigator_id,),
    ).fetchall()
    return {(int(r[0]), int(r[1])): r[2] for r in rows if not specs.needs_name(r[2])}


def load_picks(conn: sqlite3.Connection, investigator_id: int) -> Dict[Tuple[int, int], str]:
    """Effective picks, including plain Survival by default. An old generic pick of a family
    that requires a name still counts as missing."""
    picks = _stored_picks(conn, investigator_id)
    # Treat a fixed Survival slot as filled from the start, including on drafts already
    # in progress. Explicit choices still win and use the ordinary replacement/refund path.
    row = conn.execute("SELECT occupation_id FROM investigators WHERE investigator_id=?",
                       (investigator_id,)).fetchone()
    occ = catalogue.get(conn, row[0]) if row and row[0] else None
    if occ:
        for i, slot in enumerate(occ.slots):
            if slot.kind == "fixed" and slot.options == ("survival",):
                picks.setdefault((i, 0), "survival")
    return picks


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
    """Experience package points per skill (cocbot.characters.experience), kept apart like archetype points."""
    rows = conn.execute(
        "SELECT skill_key, package_points FROM investigator_skill_points "
        "WHERE investigator_id=? AND package_points > 0", (investigator_id,),
    ).fetchall()
    return {r[0]: int(r[1]) for r in rows}


def _extra_points(conn: sqlite3.Connection, inv: Investigator) -> Dict[str, int]:
    """Points already on each skill besides occupation and interest: archetype (Pulp) and experience package.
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
    """The bases Review counts from, as sync_allocated_skills writes them: a talent's starting value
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


def archetype_skill_keys(conn: sqlite3.Connection, inv: Investigator, named: Sequence[str] = ()) -> List[str]:
    """Skills the hero's archetype points may go to (group tokens expanded); [] without an archetype.

    Where the archetype lists a family's own skill (Language, Pilot, Survival), that skill stays listed
    as the entry to name one (Survival can take points too) and is followed by the specializations of it the hero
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
    """Skill values typed in by hand, not produced by points."""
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
    arch = _extra_points(conn, inv)          # archetype and experience package points
    starts = talent_starting_values(inv)
    from cocbot.characters.experience import package_starting_values
    package_starts = package_starting_values(conn, inv)
    for k, v in package_starts.items():                       # the Mythos package's Cthulhu Mythos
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
    for key in package_starts:      # the package's value wins over a lower one entered by hand before it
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


class OccupationChoices:
    """Occupation choices for CreationService in service.py. No subclass methods are required."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.investigators = InvestigatorService(conn)
        self.kept_title: Optional[str] = None      # the typed title the last set_occupation kept

    # --- helpers ---------------------------------------------------------------
    def _draft(self, actor_id: object, investigator_id: int) -> Investigator:
        return self._require_draft(self.investigators.get(actor_id, investigator_id, include_archived=False))

    @staticmethod
    def _require_draft(inv: Investigator) -> Investigator:
        if inv.status != STATUS_DRAFT:
            raise InvalidState(Msg("not_draft"))
        return inv

    def creation_cap(self, inv: Investigator) -> Optional[SkillCap]:
        """The cap on starting skills in force for this draft, read now from the campaign it is made for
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

    def _sync(self, actor_id: object, inv: Investigator, step: Optional[str] = None) -> None:
        fresh = self.investigators.get(actor_id, inv.id)
        sync_allocated_skills(self.conn, fresh)
        if step:
            repo.update(self.conn, inv.id, {"creation_step": step})
        specs.drop_unused(self.conn)          # a specialization this change stopped using (docs/PULP.md)

    # --- occupation ------------------------------------------------------------
    def has_occupation_progress(self, inv: Investigator) -> bool:
        if _stored_picks(self.conn, inv.id):
            return True
        return any(o for o, _ in load_points(self.conn, inv.id).values())

    def set_occupation(self, actor_id: object, investigator_id: int, occupation_ref: object,
                       force: bool = False, expect_rev: Optional[int] = None) -> Investigator:
        with self.investigators.write_attempt(actor_id, investigator_id, expect_rev) as (inv, tx):
            self._require_draft(inv)
            occ = catalogue.find(self.conn, actor_id, str(occupation_ref), ruleset=inv.ruleset)
            if occ is None:
                raise NotFound(Msg("no_occupation_match", ref=repr(str(occupation_ref))))
            if inv.occupation_id == occ.id:
                tx.discard()
                return inv
            self._occupation(actor_id, inv, occ, force)
        return self.investigators.get(actor_id, inv.id)

    def _occupation(self, actor_id: object, inv: Investigator, occ: Occupation, force: bool) -> None:
        """The write of set_occupation, in the caller's transaction (touched already)."""
        if inv.occupation_id and self.has_occupation_progress(inv) and not force:
            raise InvalidState(Msg("confirm_occupation_change"))
        self.conn.execute("DELETE FROM investigator_occupation_picks WHERE investigator_id=?", (inv.id,))
        self.conn.execute("DELETE FROM investigator_quick_values WHERE investigator_id=?", (inv.id,))
        refunded = self.conn.execute("UPDATE investigator_skill_points SET occupation_points=0 "
                                     "WHERE investigator_id=? AND occupation_points<>0", (inv.id,)).rowcount
        self.conn.execute("DELETE FROM investigator_skill_points WHERE investigator_id=? "
                          "AND occupation_points=0 AND interest_points=0 AND archetype_points=0 AND package_points=0", (inv.id,))
        # a title the player typed stays (the sheet shows it with this occupation's name); a blank one,
        # or the name of the occupation chosen before, becomes this one's
        typed = (inv.occupation or "").strip()
        before = catalogue.get(self.conn, inv.occupation_id) if inv.occupation_id else None
        from cocbot.ui.creation_text import is_catalogue_name, occupation_names
        auto = (not typed or (before is not None and typed in occupation_names(before))
                or typed in occupation_names(occ)
                or is_catalogue_name(self.conn, typed))       # a catalogue name is never a typed title
        self.kept_title = None if auto else typed
        repo.update(self.conn, inv.id, {"occupation_id": occ.id, "skill_point_stat": None,
                                        **({"occupation": occ.name_en[:100]} if auto else {})})
        creation_log.record(self.conn, inv, Msg("creation_log_job", name={
            lang: catalogue.occupation_name(occ, lang) for lang in ("en", "zh")}))
        if refunded:
            creation_log.points(self.conn, inv)
        return self._sync(actor_id, inv, "choices" if pick_positions(occ) else "allocation")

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
                raise refusal                     # ask first: rolled back, the occupation row too
            self._occupation(actor_id, inv, occ, True)
        return self.investigators.get(actor_id, inv.id)

    # --- choices ---------------------------------------------------------------
    def _log_choices(self, inv, picks):
        if not inv.creation_campaign_id:
            return
        keys = [picks[pos] for pos in sorted(picks)]
        names = {}
        for lang in ("en", "zh"):
            labels = skill_display_names(self.conn, keys, lang)
            labels.update(specs.names_for(self.conn, keys, lang, investigator=inv))
            names[lang] = ", ".join(labels.get(key, key) for key in keys) or "—"
        creation_log.record(self.conn, inv, Msg("creation_log_choices", names_list=names))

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
            self.conn.execute(
                """
                INSERT INTO investigator_occupation_picks (investigator_id, slot_index, pick_index, skill_key)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(investigator_id, slot_index, pick_index) DO UPDATE SET skill_key=excluded.skill_key
                """,
                (inv.id, slot_index, pick_index, sd.key),
            )
            if old and old != sd.key:
                if self._drop_occupation_points(inv.id, old, occ, {**picks, (slot_index, pick_index): sd.key}):
                    creation_log.points(self.conn, inv)
            picks = load_picks(self.conn, inv.id)
            self._log_choices(inv, picks)
            done = set(pick_positions(occ)) <= picks.keys()
            self._sync(actor_id, inv, "allocation" if done else "choices")
        return self.investigators.get(actor_id, inv.id)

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
        if not keys and slot.kind == "fixed" and slot.options == ("survival",):
            keys = ("survival",)
        resolved: List[str] = []
        named = {p[0] for p in pending}
        for k in keys:
            sd = SimpleNamespace(key=k) if k in named else resolve_skill(k, conn=self.conn)
            if sd is None:
                raise ValidationError(Msg("unknown_skill", text=repr(str(k))))
            if sd.key in resolved:
                raise ValidationError(Msg("pick_taken"))
            resolved.append(sd.key)
        if len(resolved) > count and not weapon_families(slot):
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
                saved = slot_picks(picks, slot_index)
                if saved != tuple(expect[0]) or sorted(refunds) != sorted(tuple(r) for r in expect[1]):
                    raise ChoicesChanged(Msg("group_stale"))
            removed = [k for pos, k in picks.items() if pos[0] == slot_index and k not in resolved]
            self.conn.execute("DELETE FROM investigator_occupation_picks WHERE investigator_id=? AND slot_index=?",
                              (inv.id, slot_index))
            for p, key in enumerate(resolved):
                self.conn.execute("INSERT INTO investigator_occupation_picks (investigator_id, slot_index, "
                                  "pick_index, skill_key) VALUES (?, ?, ?, ?)", (inv.id, slot_index, p, key))
            new_picks = {**{pos: k for pos, k in picks.items() if pos[0] != slot_index},
                         **{(slot_index, p): k for p, k in enumerate(resolved)}}
            refunded = sum(self._drop_occupation_points(inv.id, k, occ, new_picks) for k in removed)
            if refunded:
                creation_log.points(self.conn, inv)
            self._log_choices(inv, new_picks)
            done = set(pick_positions(occ)) <= new_picks.keys()
            self._sync(actor_id, inv, "allocation" if done else "choices")
        return self.investigators.get(actor_id, inv.id)

    def _drop_occupation_points(self, investigator_id: int, skill_key: str, occ: Occupation, picks) -> int:
        if skill_key in occupation_skills(occ, picks):
            return 0
        self.conn.execute("DELETE FROM investigator_quick_values WHERE investigator_id=? AND skill_key=?",
                          (investigator_id, skill_key))
        refunded = self.conn.execute("UPDATE investigator_skill_points SET occupation_points=0 "
                                     "WHERE investigator_id=? AND skill_key=? AND occupation_points<>0",
                                     (investigator_id, skill_key)).rowcount
        self.conn.execute("DELETE FROM investigator_skill_points WHERE investigator_id=? AND skill_key=? "
                          "AND interest_points=0 AND archetype_points=0 AND package_points=0", (investigator_id, skill_key))

        return refunded

    def pick_options(self, inv: Investigator, slot_index: int, pick_index: int) -> List[str]:
        """Options still available for one pick (excludes skills used elsewhere)."""
        occ = self._require_occupation(inv)
        picks = load_picks(self.conn, inv.id)
        opts = slot_options(occ.slots[slot_index], all_skill_keys(self.conn, inv.ruleset), specs.slot_families(self.conn))
        used = set(fixed_taken(occ)) | {k for pos, k in picks.items() if pos != (slot_index, pick_index)}
        from cocbot.campaigns import modern            # modern-only skills not offered (switch off),
        gone = modern.hidden(self.conn, inv)           # unless it is this pick already
        mine = picks.get((slot_index, pick_index))
        return [k for k in opts if k not in used and (k not in gone or k == mine)]
