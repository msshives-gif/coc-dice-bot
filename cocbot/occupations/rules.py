"""CoC 7e occupation skill-point rules (pure functions, no database).

Standard rules (Keeper Rulebook ch. 3):
* occupation skill points come from the occupation's formula;
* personal interest points = INT × 2;
* occupation points may be spent only on the occupation's skills and Credit Rating;
* personal interest points may be spent on any skill except Cthulhu Mythos;
* Credit Rating must end within the occupation's range;
* no skill may exceed 99; Cthulhu Mythos stays at 0 during creation.

Choices where the rules leave room are documented in docs/OCCUPATIONS.md §6.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from cocbot.i18n import Msg
from cocbot.occupations.catalogue import NOT_SELECTABLE, Occupation, SlotDef
from cocbot.pulp.rules import FAMILY_MEMBERS
from cocbot.specializations import families_listed, family_of, is_family, suggestions

SKILL_CREATION_MAX = 99
CREDIT_RATING = "credit_rating"
CTHULHU_MYTHOS = "cthulhu_mythos"


@dataclass(frozen=True)
class SkillCap:
    """lane Ha: a campaign's cap on starting skill values in force for a draft (cocbot.campaigns.creation)."""
    value: int
    campaign: str


def over_cap(cap: Optional[SkillCap], key: str, total: int, points: int) -> bool:
    """lane Ha, the one rule of the cap on starting skills (docs/PULP.md "Making a character for a campaign"): a
    skill is over it when it has points (occupation, interest or archetype) and its base plus all its points is
    above the cap. A skill with no points never is, whatever its base (Language (Own) is EDU); Credit Rating follows
    its occupation's range instead, and Cthulhu Mythos keeps its own rule. Beside the per-ruleset maximum, not
    instead of it."""
    return (cap is not None and key not in (CREDIT_RATING, CTHULHU_MYTHOS) and int(points) > 0
            and int(total) > cap.value)


def cap_msg(code: str, cap: SkillCap, key: str, total: int, names: Optional[Mapping[str, str]] = None) -> Msg:
    return Msg(code, dict(names or {}), skill=key, total=total, cap=cap.value, campaign=cap.campaign)


LIST_MOST = 8          # lane Ha2: a list of skills over a cap names at most this many, then "and N more"


def over_cap_list(entries: Sequence[Tuple[object, int]], most: int = LIST_MOST) -> Msg:
    """lane Ha2, the one place every message listing skills over a cap uses (Review, the join note and its
    history line): "A 85, B 90 and N more", naming at most ``most`` of ``entries`` ((skill, value) pairs; a skill
    is a key, localized when the message is shown, or its name per language), counting the rest in the reader's
    language. ``most`` 0: only the count."""
    shown = [Msg("ha_list_item", skill=k, total=int(v)) for k, v in list(entries)[:max(0, most)]]
    if not shown:
        return Msg("ha_list_count", n=len(entries))
    out = shown[0]
    for item in shown[1:]:
        out = Msg("ha_list_join", first=out, next=item)
    rest = len(entries) - len(shown)
    return Msg("ha_list_more", items=out, n=rest) if rest else out


def fit_over_cap_list(make: Callable[[Msg], str], entries: Sequence[Tuple[object, int]], room: int) -> str:
    """lane Ha2: ``make(over_cap_list(...))`` for a place with a hard length (the join event's reason): as many
    names as fit in ``room`` characters, then the count of the rest; never a cut word, never silent about the rest."""
    for most in range(min(LIST_MOST, len(entries)), 0, -1):
        text = make(over_cap_list(entries, most))
        if len(text) <= room:
            return text
    return make(over_cap_list(entries, 0))


@dataclass(frozen=True)
class BudgetTerm:
    stat: str
    mult: int
    value: int
    alternatives: Tuple[str, ...] = ()   # non-empty when the player could choose
    chosen: bool = False                 # True: player's choice; False: suggestion


@dataclass(frozen=True)
class Budget:
    total: Optional[int]                 # None when a needed characteristic is missing
    terms: Tuple[BudgetTerm, ...] = ()
    missing: Tuple[str, ...] = ()

    @property
    def explanation(self) -> str:
        """English summary (the UI renders localized text from ``terms``)."""
        if self.total is None:
            return f"needs {', '.join(self.missing)}"
        parts = []
        for t in self.terms:
            note = ""
            if t.alternatives:
                alts = "/".join(t.alternatives)
                note = f" (chosen from {alts})" if t.chosen else f" (suggested: higher of {alts})"
            parts.append(f"{t.stat}×{t.mult}{note} = {t.value * t.mult}")
        return " + ".join(parts)


def alternative_stats(occ: Occupation) -> Tuple[str, ...]:
    """Characteristics the player may choose between (e.g. STR or DEX), or () if none."""
    for term in occ.skill_points:
        if len(term["stats"]) > 1:
            return tuple(term["stats"])
    return ()


def suggested_stat(occ: Occupation, chars: Mapping[str, Optional[int]]) -> Optional[str]:
    """The alternative giving the most points (the default suggestion)."""
    alts = [(s, chars.get(s)) for s in alternative_stats(occ)]
    known = [(s, v) for s, v in alts if v is not None]
    return max(known, key=lambda kv: kv[1])[0] if known and len(known) == len(alts) else None


def occupation_budget(occ: Occupation, chars: Mapping[str, Optional[int]],
                      chosen_stat: Optional[str] = None) -> Budget:
    """Sum of formula terms. For a term with alternatives the player's choice is
    used; without a (valid) choice the higher value is suggested and used."""
    total, terms = 0, []
    for term in occ.skill_points:
        values = {s: chars.get(s) for s in term["stats"]}
        known = {s: v for s, v in values.items() if v is not None}
        if len(known) < len(values):
            return Budget(None, missing=tuple(s for s, v in values.items() if v is None))
        alts = tuple(term["stats"]) if len(values) > 1 else ()
        if alts and chosen_stat in values:
            stat, value, chosen = chosen_stat, known[chosen_stat], True
        else:
            (stat, value), chosen = max(known.items(), key=lambda kv: kv[1]), False
        total += value * term["mult"]
        terms.append(BudgetTerm(stat, term["mult"], value, alts, chosen))
    return Budget(total, tuple(terms))


def interest_budget(chars: Mapping[str, Optional[int]]) -> Budget:
    v = chars.get("INT")
    if v is None:
        return Budget(None, missing=("INT",))
    return Budget(v * 2, (BudgetTerm("INT", 2, v),))


# --- picks -----------------------------------------------------------------------

def named_slot(slot: SlotDef) -> bool:
    """A fixed slot whose skill is a family's own (Other Language, Pilot, Survival, Lore): the hero
    names the specialization, so it is a choice with one pick (docs/PULP.md "Specializations")."""
    return slot.kind == "fixed" and bool(slot.options) and is_family(slot.options[0])


def is_choice(slot: SlotDef) -> bool:
    """Whether the slot holds picks the player makes."""
    return slot.kind != "fixed" or named_slot(slot)


def choice_count(slot: SlotDef) -> int:
    """Required positions only. Extra weapon specializations share the first position's group."""
    return 1 if named_slot(slot) else slot.count


def weapon_families(slot: SlotDef) -> List[str]:
    """K p. 36, H p. 50. A complete family in a choice means an unspecified weapon skill."""
    if slot.kind != "choose" or slot.count != 1 or slot.spec:
        return []
    return families_listed(slot.options, FAMILY_MEMBERS)


def slot_picks(picks: Mapping[Tuple[int, int], str], slot_index: int) -> Tuple[str, ...]:
    return tuple(picks[pos] for pos in sorted(picks) if pos[0] == slot_index)


def fixed_taken(occ: Occupation) -> List[str]:
    """Fixed skills no pick may repeat (a family's own skill is not one: it is named in its slot)."""
    return [s.options[0] for s in occ.slots if s.kind == "fixed" and not named_slot(s)]


def name_first(key: str, names: Optional[Mapping[str, str]] = None) -> Msg:
    """Refusal for points on a family's own skill: name the specialization (with the book's
    suggestions where it has a list)."""
    sug = suggestions(key)
    if sug:
        return Msg("spec_points_name", dict(names or {}), skill=key, examples=", ".join(sug))
    return Msg("spec_points_name_free", dict(names or {}), skill=key)


def slot_options(slot: SlotDef, all_skills: Sequence[str],
                 families: Optional[Mapping[str, frozenset]] = None) -> List[str]:
    """The skills a slot offers. A choose slot listing every fixed member of a family (all the Art/Crafts:
    ``families``, cocbot.specializations.slot_families) offers that family too, as the way to name one."""
    if slot.kind == "any":          # sweep O: the Occultist's elective may be Cthulhu Mythos (slot.mythos_max)
        return [k for k in all_skills if k not in NOT_SELECTABLE or (k == CTHULHU_MYTHOS and slot.mythos_max)]
    extra = [f for f in families_listed(slot.options, families or {}) if f in all_skills and f not in slot.options]
    return [k for k in [*slot.options, *extra] if k not in NOT_SELECTABLE]


def mythos_allowance(occ: Occupation, picks: Mapping[Tuple[int, int], str]) -> Optional[int]:
    """sweep O: the most occupation points Cthulhu Mythos may take, when it is the pick of a slot that allows it (the
    Occultist's elective, with the Keeper's agreement: 10 in the Handbook, 20 in Pulp); None otherwise."""
    for (i, _), k in picks.items():
        if k == CTHULHU_MYTHOS and 0 <= i < len(occ.slots) and occ.slots[i].mythos_max:
            return int(occ.slots[i].mythos_max)
    return None


def _mythos_points_ok(occ: Occupation, picks: Mapping[Tuple[int, int], str], occ_points: int, other: int) -> bool:
    """sweep O: points on Cthulhu Mythos are allowed only as occupation points within mythos_allowance."""
    most = mythos_allowance(occ, picks)
    return most is not None and int(other) == 0 and 0 <= int(occ_points) <= most


def pick_positions(occ: Occupation) -> List[Tuple[int, int]]:
    """(slot_index, pick_index) for every choice the player must make."""
    return [(i, p) for i, s in enumerate(occ.slots) if is_choice(s) for p in range(choice_count(s))]


def occupation_skills(occ: Occupation, picks: Mapping[Tuple[int, int], str]) -> List[str]:
    """Fixed skills, chosen skills (in slot order) and Credit Rating. A fixed slot naming a family's own
    skill contributes the specialization picked for it, never the family's own skill."""
    out: List[str] = []
    for i, s in enumerate(occ.slots):
        if not is_choice(s):
            out.append(s.options[0])
        else:
            out.extend(slot_picks(picks, i))
    out.append(CREDIT_RATING)
    return list(dict.fromkeys(out))


def validate_pick(occ: Occupation, picks: Mapping[Tuple[int, int], str], slot_index: int, pick_index: int,
                  skill_key: str, all_skills: Sequence[str],
                  families: Optional[Mapping[str, frozenset]] = None) -> Optional[str]:
    """Error message, or None if the pick is allowed."""
    if not 0 <= slot_index < len(occ.slots):
        return Msg("pick_no_such")
    slot = occ.slots[slot_index]
    if not is_choice(slot) or pick_index < 0:
        return Msg("pick_no_such")
    same = slot_picks(picks, slot_index)
    groups = weapon_families(slot)
    if pick_index >= choice_count(slot) and (not groups or pick_index > len(same)):
        return Msg("pick_no_such")
    options = slot_options(slot, all_skills, families)
    if skill_key not in options and family_of(skill_key) not in options:    # a specialization of a listed family
        return Msg("pick_not_option")
    if is_family(skill_key):                     # the pick stored is the specialization, never the family
        return Msg("spec_pick_name", skill=skill_key)
    taken = set(fixed_taken(occ)) | {k for pos, k in picks.items() if pos != (slot_index, pick_index)}
    if skill_key in taken:
        return Msg("pick_taken")
    # Also check replacement of the first pick. Fighting OR Firearms cannot hold both.
    if groups:
        group = [k for p, k in enumerate(same) if p != pick_index] + [skill_key]
        if len(group) > 1 and not any(all(k in FAMILY_MEMBERS[f] or family_of(k) == f for k in group)
                                      for f in groups):
            return Msg("fx18u_one_family")
    return None


# --- allocation summary ------------------------------------------------------------

@dataclass(frozen=True)
class SkillRow:
    key: str
    base: int
    occupation_points: int
    interest_points: int
    is_occupation_skill: bool
    archetype_points: int = 0       # Pulp third budget (docs/PULP.md 1.13); 0 for standard 7e
    package_points: int = 0         # lane X: experience package points (cocbot.characters.experience)

    @property
    def total(self) -> int:
        return self.base + self.occupation_points + self.interest_points + self.archetype_points + self.package_points


@dataclass
class CreationCheck:
    occupation_budget: Budget
    interest_budget: Budget
    occupation_spent: int
    interest_spent: int
    rows: List[SkillRow]
    picks_missing: int
    errors: List[str] = field(default_factory=list)      # block finishing
    warnings: List[str] = field(default_factory=list)    # shown, do not block
    # Pulp archetype points (docs/PULP.md 1.13), shown separately; None for standard 7e.
    archetype_budget: Optional[int] = None
    archetype_spent: int = 0
    # lane X: an experience package's points (None: no package with points)
    package_budget: Optional[int] = None
    package_spent: int = 0
    # batch fifteen C: a quick-fire Pulp hero's skill step (cocbot.pulp.quick_skills.Fit); None: the ordinary budgets
    quick: Optional[object] = None

    @property
    def package_unspent(self) -> int:
        return 0 if self.package_budget is None else max(0, self.package_budget - self.package_spent)

    @property
    def archetype_remaining(self) -> Optional[int]:
        t = self.archetype_budget
        return None if t is None else t - self.archetype_spent

    @property
    def archetype_unspent(self) -> int:
        """Archetype points left over (0 for standard 7e); finishing with any requires confirmation."""
        return max(0, self.archetype_remaining or 0)

    @property
    def occupation_remaining(self) -> Optional[int]:
        t = self.occupation_budget.total
        return None if t is None else t - self.occupation_spent

    @property
    def interest_remaining(self) -> Optional[int]:
        t = self.interest_budget.total
        return None if t is None else t - self.interest_spent

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def unspent(self) -> Tuple[int, int]:
        """(occupation, interest) points left over; finishing with any requires confirmation."""
        return max(0, self.occupation_remaining or 0), max(0, self.interest_remaining or 0)


def check_creation(
    occ: Occupation,
    chars: Mapping[str, Optional[int]],
    picks: Mapping[Tuple[int, int], str],
    points: Mapping[str, Tuple[int, int]],          # skill -> (occupation, interest)
    bases: Mapping[str, Optional[int]],             # skill -> base (derived bases resolved)
    manual_values: Mapping[str, int] = None,  # type: ignore[assignment]
    skill_names: Optional[Mapping[str, str]] = None,
    chosen_stat: Optional[str] = None,
    skill_max: int = SKILL_CREATION_MAX,
    archetype_points: Optional[Mapping[str, int]] = None,
    cap: Optional[SkillCap] = None,
    package_points: Optional[Mapping[str, int]] = None,
) -> CreationCheck:
    """Validate a whole occupation-based creation.

    Every trained value must be explained by base + points: a value entered by
    hand (``manual_values``) that differs from the skill's base is an error
    until the player reconciles it (convert it into points, or discard it).
    """
    names = dict(skill_names or {})

    ob, ib = occupation_budget(occ, chars, chosen_stat), interest_budget(chars)
    occ_skills = occupation_skills(occ, picks)
    missing = len(pick_positions(occ)) - sum(1 for pos in pick_positions(occ) if picks.get(pos))

    arch = {k: int(v) for k, v in (archetype_points or {}).items() if v}
    pkg = {k: int(v) for k, v in (package_points or {}).items() if v}
    keys = list(dict.fromkeys(list(occ_skills) + [k for k in points] + list(arch) + list(pkg)))
    rows: List[SkillRow] = []
    for k in keys:
        o, i = points.get(k, (0, 0))
        rows.append(SkillRow(k, int(bases.get(k) or 0), int(o), int(i), k in occ_skills, arch.get(k, 0), pkg.get(k, 0)))
    spent_o = sum(r.occupation_points for r in rows)
    spent_i = sum(r.interest_points for r in rows)

    c = CreationCheck(ob, ib, spent_o, spent_i, rows, missing)
    if ob.total is None or ib.total is None:
        missing_stats = list(dict.fromkeys(ob.missing + ib.missing))
        c.errors.append(Msg("enter_characteristics", stats=", ".join(missing_stats)))
    if missing:
        c.errors.append(Msg("picks_missing", n=missing))
    if ob.total is not None and spent_o > ob.total:
        c.errors.append(Msg("occ_overspent", n=spent_o - ob.total))
    if ib.total is not None and spent_i > ib.total:
        c.errors.append(Msg("int_overspent", n=spent_i - ib.total))
    capped: List[Tuple[str, int]] = []
    for r in rows:
        if r.occupation_points and not r.is_occupation_skill:
            c.errors.append(Msg("not_occ_skill_has_points", names, skill=r.key))
        if r.key == CTHULHU_MYTHOS and (r.occupation_points or r.interest_points or r.archetype_points
                                        or r.package_points):
            most = mythos_allowance(occ, picks)
            other = r.interest_points + r.archetype_points + r.package_points
            if most is None or other:
                c.errors.append(Msg("mythos_no_raise"))
            elif r.occupation_points > most:              # sweep O: the book's advised starting maximum
                c.errors.append(Msg("sw_o_mythos_over", n=r.occupation_points, max=most))
            else:
                c.warnings.append(Msg("sw_o_mythos_keeper", n=r.occupation_points, max=most))
        if r.total > skill_max:
            c.errors.append(Msg(_over_code("over_max", skill_max), names, skill=r.key, total=r.total, max=skill_max))
        elif over_cap(cap, r.key, r.total, r.total - r.base):
            capped.append((r.key, r.total))
    if capped:          # lane Ha2: one error for every skill over the cap, its list bounded (over_cap_list)
        c.errors.append(Msg("ha_over_cap_review", names, cap=cap.value, campaign=cap.campaign,  # type: ignore[union-attr]
                            skills=over_cap_list(capped)))
    cr = next(r for r in rows if r.key == CREDIT_RATING)
    if not occ.credit_min <= cr.total <= occ.credit_max:
        c.errors.append(Msg("credit_range", value=cr.total, min=occ.credit_min, max=occ.credit_max))

    if (c.occupation_remaining or 0) > 0:
        c.warnings.append(Msg("warn_occ_unspent", n=c.occupation_remaining))
    if (c.interest_remaining or 0) > 0:
        c.warnings.append(Msg("warn_int_unspent", n=c.interest_remaining))
    for key, value in sorted((manual_values or {}).items()):
        base = bases.get(key)
        if key == CTHULHU_MYTHOS and value:
            c.errors.append(Msg("manual_mythos", value=value))
        elif base is None or value != base:
            c.errors.append(Msg("manual_value", names, skill=key, value=value,
                                base=base if base is not None else "?"))
    if occ.issues:
        c.warnings.append(Msg("warn_occ_issues", issues="; ".join(occ.issues[:3])))
    c.warnings.append(Msg("warn_age"))
    return c


def allocation_error(
    occ: Occupation,
    picks: Mapping[Tuple[int, int], str],
    skill_key: str,
    new_occ: int,
    new_int: int,
    base: int,
    budgets: Tuple[Optional[int], Optional[int]],
    spent_elsewhere: Tuple[int, int],
    skill_max: int = SKILL_CREATION_MAX,
    archetype_points: int = 0,
    cap: Optional[SkillCap] = None,
) -> Optional[str]:
    """Validate one skill's allocation at the moment it is entered (used when converting).

    ``archetype_points`` already on the skill (Pulp) count towards its total. ``cap`` (lane Ha): refused over it
    (converting a hand-entered value: the skill has no points before it, so there is nothing to lower; lane Ha2)."""
    if new_occ < 0 or new_int < 0:
        return Msg("points_negative")
    if skill_key == CTHULHU_MYTHOS and (new_occ or new_int) and not _mythos_points_ok(occ, picks, new_occ, new_int):
        most = mythos_allowance(occ, picks)
        return Msg("sw_o_mythos_over", n=new_occ, max=most) if most is not None and not new_int else Msg("mythos_no_raise")
    if is_family(skill_key) and (new_occ or new_int):
        return name_first(skill_key)
    if new_occ and skill_key not in occupation_skills(occ, picks):
        return Msg("occ_points_not_allowed")
    total = base + new_occ + new_int + int(archetype_points)
    if total > skill_max:
        return Msg(_over_code("over_max_creation", skill_max), total=total, max=skill_max)
    if over_cap(cap, skill_key, total, new_occ + new_int + int(archetype_points)):
        return cap_msg("ha_over_cap", cap, skill_key, total)     # type: ignore[arg-type]
    ob, ib = budgets
    if ob is None or ib is None:
        return Msg("budgets_unknown")
    if spent_elsewhere[0] + new_occ > ob:
        return Msg("occ_left", n=ob - spent_elsewhere[0])
    if spent_elsewhere[1] + new_int > ib:
        return Msg("int_left", n=ib - spent_elsewhere[1])
    if skill_key == CREDIT_RATING and total > occ.credit_max:
        return Msg("credit_max", max=occ.credit_max)
    return None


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
    by this batch) count towards each skill's total, and ``skill_max`` replaces the 99 cap. ``cap`` (lane Ha):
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
        if is_family(key) and (new_o > old_o or new_i > old_i):   # lowering old points stays allowed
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
            most = mythos_allowance(occ, picks)        # sweep O: the Occultist's elective, within its limit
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


def _over_code(code: str, skill_max: int) -> str:
    """The 99 creation cap is a rule; any other limit (Pulp: the bot's 0-200 skill range) is a
    technical limit and is worded as one."""
    return code if skill_max == SKILL_CREATION_MAX else "pulp_over_limit"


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
        if is_family(key) and new > old:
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
        elif over_cap(cap, key, total, int(o) + int(i) + new) and new >= old:     # lane Ha: as in evaluate_batch
            errors.append(cap_msg("ha_over_cap", cap, key, total, names))     # type: ignore[arg-type]
        final[key] = new
        changes.append(ArchetypeChange(key, int(base), int(o) + int(i), old, new))
    before = sum(int(v) for v in current.values())
    after = sum(final.values())
    if after > budget and after > before:
        errors.append(Msg("arch_over", over=after - budget, after=after, total=budget, left=budget - before))
    return ArchetypeBatchResult(changes, errors, budget, before, after, {k: v for k, v in final.items() if v})
