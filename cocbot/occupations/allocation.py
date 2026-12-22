"""Occupation, interest and archetype point allocation and manual skill reconciliation.

CreationService supplies the quick-fire checks when that skill method is active."""
from __future__ import annotations

from typing import Dict, Optional, Sequence, Tuple

from cocbot.characters.models import Investigator
from cocbot.characters.service import SKILL_MAX
from cocbot.characters.characteristics import parse_int
from engine.errors import InvalidState, NotFound, ValidationError
from cocbot.db import repo_investigators as repo
from cocbot.db.repo_skill_defs import resolve_skill, skill_display_names
from engine.text.i18n import Msg
from cocbot.characters.skill_bases import skill_bases
from cocbot.occupations.catalogue import Occupation
from cocbot.pulp import data as pulp_data
from cocbot.pulp import quick_skills as QS
from cocbot import specializations as specs
from cocbot.occupations.rules import (
    CTHULHU_MYTHOS, MODE_ADD, MODE_SET, ArchetypeBatchResult, BatchResult, evaluate_archetype_batch,
    evaluate_batch, allocation_error, alternative_stats, interest_budget, occupation_budget, occupation_skills,
)
from cocbot.occupations.choices import (
    ChoicesChanged, OccupationChoices, _extra_points, archetype_skill_keys, gate_refusal,
    load_archetype_points, load_manual_values, load_package_points, load_picks, load_points, skill_offered,
)

POINTS_MAX = 99


class BatchRejected(ValidationError):
    """A whole allocation batch was refused; nothing was saved. ``result`` explains why."""

    def __init__(self, result: BatchResult) -> None:
        self.result = result
        # Single error: keep the Msg itself so it can be localized; several: English summary
        # (the Discord layer renders ``result.errors`` individually).
        super().__init__(result.errors[0] if len(result.errors) == 1 else "\n".join(result.errors))


class ArchetypeRejected(ValidationError):
    """A whole archetype-point batch was refused; nothing was saved. ``result`` explains why."""

    def __init__(self, result: ArchetypeBatchResult) -> None:
        self.result = result
        super().__init__(result.errors[0] if len(result.errors) == 1 else "\n".join(result.errors))


class SkillAllocation(OccupationChoices):
    """CreationService in service.py supplies _quick_batch to check quick-fire point changes."""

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
            self._gate_batch(inv, result, names)
            return result
        result = evaluate_batch(occ, load_picks(self.conn, inv.id), current, proposals,
                                skill_bases(self.conn, inv), budgets, mode, self.unreconciled(inv), names, cap=cap,
                                archetype_points=_extra_points(self.conn, inv))    # package points count
        if QS.applies(inv, self.conn):      # a standard quick-fire draft, as a Pulp one
            self._quick_batch(occ, inv, result, names)
        self._gate_batch(inv, result, names)
        return result

    def _gate_batch(self, inv: Investigator, result, names: Dict[str, str]) -> None:
        """A rise of the points on a psychic skill the hero may not hold, or on a modern-only skill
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
        manual = self.unreconciled(inv)     # the same gate as the other two budgets
        for key in proposals:
            if key in manual:
                raise InvalidState(Msg("reconcile_first", names, skill=key, value=manual[key]))
        others = load_points(self.conn, inv.id)      # package points count with the other points
        for k, v in load_package_points(self.conn, inv.id).items():
            o, i = others.get(k, (0, 0))
            others[k] = (o, i + v)
        result = evaluate_archetype_batch(archetype_skill_keys(self.conn, inv, list(proposals)),
                                          load_archetype_points(self.conn, inv.id),
                                          others, proposals, skill_bases(self.conn, inv),
                                          arch.bonus_points, mode, SKILL_MAX, names, cap=self.creation_cap(inv))
        self._gate_batch(inv, result, names)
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

    # --- the quick-fire skill step (cocbot.pulp.quick_skills; Pulp Cthulhu p. 41) -------------------
    def _budget_totals(self, inv: Investigator, occ: Occupation,
                       points: Dict[str, Tuple[int, int]]) -> Tuple[Optional[int], Optional[int]]:
        """The (occupation, interest) totals the ordinary writers judge against. A quick-fire hero's occupation points
        are its quick-fire values (as many as it holds now: none to add here) and its interest the five +20s."""
        if QS.applies(inv, self.conn):
            return sum(o for o, _ in points.values()), QS.method(inv).interest_budget
        return (occupation_budget(occ, inv.characteristics, inv.skill_point_stat).total,
                interest_budget(inv.characteristics).total)

    def _hold_skill_mode(self, inv: Investigator) -> None:
        """A write of skill points keeps the step the screen showed when it was made (quick_skills.applies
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
            if why is not None:
                raise ValidationError(why)
            # archetype points already on the skill are part of the value
            arch_on = _extra_points(self.conn, inv).get(sd.key, 0)      # archetype and package points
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
            if sd.key in occupation_skills(occ, picks) and ob is not None and not QS.applies(inv, self.conn):   # values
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
