"""Occupation and archetype point batches are evaluated against the current allocation."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from engine.text.i18n import Msg
from cocbot.occupations.catalogue import Occupation
from cocbot.specializations import needs_name
from cocbot.occupations.rules import (
    SKILL_CREATION_MAX, CREDIT_RATING, CTHULHU_MYTHOS, SkillCap, over_cap, cap_msg, name_first, mythos_allowance,
    _mythos_points_ok, occupation_skills, _over_code,
)

# --- atomic batch allocation --------------------------------------------------------------

MODE_SET = "set"      # values are the new totals per budget
MODE_ADD = "add"      # values are signed deltas per budget


@dataclass(frozen=True)
class AllocationChange:
    key: str
    base: int
    old: Tuple[int, int]      # (occupation, interest) before
    new: Tuple[int, int]      # after

    @property
    def old_total(self) -> int:
        return self.base + sum(self.old)

    @property
    def new_total(self) -> int:
        return self.base + sum(self.new)


@dataclass
class BatchResult:
    changes: List[AllocationChange]
    errors: List[Msg]
    budgets: Tuple[Optional[int], Optional[int]]
    spent_before: Tuple[int, int]
    spent_after: Tuple[int, int]
    final_points: Dict[str, Tuple[int, int]]

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def remaining_after(self) -> Tuple[Optional[int], Optional[int]]:
        ob, ib = self.budgets
        return (None if ob is None else ob - self.spent_after[0],
                None if ib is None else ib - self.spent_after[1])


def evaluate_batch(
    occ: Occupation,
    picks: Mapping[Tuple[int, int], str],
    current: Mapping[str, Tuple[int, int]],
    proposals: Mapping[str, Tuple[Optional[int], Optional[int]]],
    bases: Mapping[str, Optional[int]],
    budgets: Tuple[Optional[int], Optional[int]],
    mode: str = MODE_SET,
    unreconciled: Optional[Mapping[str, int]] = None,
    names: Optional[Mapping[str, str]] = None,
    skill_max: int = SKILL_CREATION_MAX,
    archetype_points: Optional[Mapping[str, int]] = None,
    cap: Optional[SkillCap] = None,
) -> BatchResult:
    """Validate a whole set of allocation edits against the *final* state.

    ``proposals`` maps skill -> (occupation, interest); ``None`` leaves that
    budget unchanged. In MODE_SET the numbers are new totals, in MODE_ADD
    signed deltas. Budgets are checked on final totals only, so moving points
    from one skill to another in one batch works even when the budget was
    fully spent. A budget may stay over its limit (e.g. after EDU was lowered)
    as long as the batch does not increase its spending. Nothing is written
    here; the caller applies ``final_points`` only if ``ok``. Pulp: ``archetype_points`` (unchanged
    by this batch) count towards each skill's total, and ``skill_max`` replaces the 99 cap. ``cap``:
    a campaign's cap on starting skills; an edit leaving a skill over it is refused unless it lowers that skill's
    points (a Keeper may have lowered the cap: the player can always spend down).
    """
    names = dict(names or {})
    arch = archetype_points or {}
    errors: List[Msg] = []
    final: Dict[str, Tuple[int, int]] = {k: (int(o), int(i)) for k, (o, i) in current.items()}
    occ_skills = set(occupation_skills(occ, picks))
    changes: List[AllocationChange] = []

    for key, (po, pi) in proposals.items():
        old_o, old_i = final.get(key, (0, 0))
        if mode == MODE_ADD:
            new_o = old_o + (po or 0)
            new_i = old_i + (pi or 0)
            for delta, have in ((po, old_o), (pi, old_i)):
                if delta is not None and have + delta < 0:
                    errors.append(Msg("batch_remove_too_many", names, skill=key, n=-delta, have=have))
            new_o, new_i = max(0, new_o), max(0, new_i)
        else:
            new_o = old_o if po is None else po
            new_i = old_i if pi is None else pi
            if new_o < 0 or new_i < 0:
                errors.append(Msg("points_negative"))
                continue
        if (new_o, new_i) == (old_o, old_i):
            continue
        if needs_name(key) and (new_o > old_o or new_i > old_i):   # lowering old points stays allowed
            errors.append(name_first(key, names))
            continue
        base = bases.get(key)
        if base is None:
            errors.append(Msg("base_unknown", names, skill=key))
            continue
        if unreconciled and key in unreconciled:
            errors.append(Msg("reconcile_first", names, skill=key, value=unreconciled[key]))
            continue
        if key == CTHULHU_MYTHOS and (new_o or new_i) and not _mythos_points_ok(occ, picks, new_o,
                                                                               new_i + int(arch.get(key, 0))):
            most = mythos_allowance(occ, picks)        # the Occultist's elective, within its limit
            errors.append(Msg("sw_o_mythos_over", n=new_o, max=most) if most is not None and not new_i
                          else Msg("batch_mythos"))
        if new_o and key not in occ_skills:
            errors.append(Msg("batch_occ_not_allowed", names, skill=key))
        total = int(base) + new_o + new_i + int(arch.get(key, 0))
        if total > skill_max:
            errors.append(Msg(_over_code("batch_over_max", skill_max), names, skill=key, total=total, max=skill_max))
        elif over_cap(cap, key, total, new_o + new_i + int(arch.get(key, 0))) and new_o + new_i >= old_o + old_i:
            errors.append(cap_msg("ha_over_cap", cap, key, total, names))     # type: ignore[arg-type]
        elif key == CREDIT_RATING and total > occ.credit_max:
            errors.append(Msg("batch_credit_max", total=total, max=occ.credit_max))
        final[key] = (new_o, new_i)
        changes.append(AllocationChange(key, int(base), (old_o, old_i), (new_o, new_i)))

    before = (sum(o for o, _ in current.values()), sum(i for _, i in current.values()))
    after = (sum(o for o, _ in final.values()), sum(i for _, i in final.values()))
    ob, ib = budgets
    if changes and (ob is None or ib is None) and (after[0] > before[0] or after[1] > before[1]):
        errors.append(Msg("budgets_unknown"))
    if ob is not None and after[0] > ob and after[0] > before[0]:
        errors.append(Msg("batch_occ_over", over=after[0] - ob, after=after[0], total=ob, left=ob - before[0]))
    if ib is not None and after[1] > ib and after[1] > before[1]:
        errors.append(Msg("batch_int_over", over=after[1] - ib, after=after[1], total=ib, left=ib - before[1]))

    final = {k: v for k, v in final.items() if v != (0, 0)}
    return BatchResult(changes, errors, (ob, ib), before, after, final)


# --- Pulp archetype points (docs/PULP.md 1.13) -------------------------------------------------

@dataclass(frozen=True)
class ArchetypeChange:
    key: str
    base: int
    other: int                # occupation + interest points on the skill
    old: int                  # archetype points before
    new: int                  # after

    @property
    def new_total(self) -> int:
        return self.base + self.other + self.new


@dataclass
class ArchetypeBatchResult:
    changes: List[ArchetypeChange]
    errors: List[Msg]
    budget: int
    spent_before: int
    spent_after: int
    final_points: Dict[str, int]

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def remaining_after(self) -> int:
        return self.budget - self.spent_after


def evaluate_archetype_batch(
    allowed: Sequence[str],
    current: Mapping[str, int],
    others: Mapping[str, Tuple[int, int]],
    proposals: Mapping[str, Optional[int]],
    bases: Mapping[str, Optional[int]],
    budget: int,
    mode: str = MODE_SET,
    skill_max: int = SKILL_CREATION_MAX,
    names: Optional[Mapping[str, str]] = None,
    cap: Optional[SkillCap] = None,
) -> ArchetypeBatchResult:
    """Validate archetype-point edits against the final state (same semantics as
    ``evaluate_batch``): only the archetype's skills (``allowed``, group tokens already expanded),
    never Cthulhu Mythos, the budget checked on the final total (a batch may move points), and
    each skill's total base + occupation + interest + archetype within ``skill_max``."""
    names = dict(names or {})
    errors: List[Msg] = []
    final: Dict[str, int] = {k: int(v) for k, v in current.items() if v}
    allowed_set = set(allowed)
    changes: List[ArchetypeChange] = []
    for key, p in proposals.items():
        if p is None:
            continue
        old = final.get(key, 0)
        if mode == MODE_ADD:
            if old + p < 0:
                errors.append(Msg("batch_remove_too_many", names, skill=key, n=-p, have=old))
            new = max(0, old + p)
        else:
            new = int(p)
            if new < 0:
                errors.append(Msg("points_negative"))
                continue
        if new == old:
            continue
        if needs_name(key) and new > old:
            errors.append(name_first(key, names))
            continue
        base = bases.get(key)
        if base is None:
            errors.append(Msg("base_unknown", names, skill=key))
            continue
        if key == CTHULHU_MYTHOS and new:
            errors.append(Msg("batch_mythos"))
        elif new and key not in allowed_set:
            errors.append(Msg("arch_not_allowed", names, skill=key))
        o, i = others.get(key, (0, 0))
        total = int(base) + int(o) + int(i) + new
        if total > skill_max:
            errors.append(Msg(_over_code("batch_over_max", skill_max), names, skill=key, total=total, max=skill_max))
        elif over_cap(cap, key, total, int(o) + int(i) + new) and new >= old:     # as in evaluate_batch
            errors.append(cap_msg("ha_over_cap", cap, key, total, names))     # type: ignore[arg-type]
        final[key] = new
        changes.append(ArchetypeChange(key, int(base), int(o) + int(i), old, new))
    before = sum(int(v) for v in current.values())
    after = sum(final.values())
    if after > budget and after > before:
        errors.append(Msg("arch_over", over=after - budget, after=after, total=budget, left=budget - before))
    return ArchetypeBatchResult(changes, errors, budget, before, after, {k: v for k, v in final.items() if v})
