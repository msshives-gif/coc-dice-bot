"""CreationService reviews a draft, selects the next step and handles quick-fire skills.

Occupation choices and point allocations share this instance and its ownership checks."""
from __future__ import annotations

import sqlite3
import dataclasses
from types import SimpleNamespace
from typing import Dict, List, Optional, Sequence, Tuple

from cocbot.characters import creation_log
from cocbot.campaigns.creation import creation_rules, creation_talent_problems, talents_in_force
from cocbot.characters.models import Investigator
from cocbot.characters.draft_rules import SKILL_MAX
from engine.errors import InvalidState, ValidationError
from cocbot.characters.errors import UnspentPoints
from cocbot.db import repo_investigators as repo
from cocbot.db.repo_skill_defs import resolve_skill, skill_display_names
from engine.text.i18n import Msg, render
from cocbot.mechanics import generation
from cocbot.characters.skill_bases import skill_bases
from cocbot.occupations.catalogue import Occupation
from cocbot.pulp import data as pulp_data
from cocbot.pulp import quick_skills as QS, rules as pulp_rules
from cocbot import specializations as specs
from cocbot.occupations.rules import (
    CTHULHU_MYTHOS, Budget, CreationCheck, cap_msg, choice_count, check_creation, occupation_skills, over_cap,
    pick_positions, name_first,
)
from cocbot.occupations.point_batches import MODE_SET, BatchResult
from cocbot.occupations.allocation import POINTS_MAX, SkillAllocation
from cocbot.occupations.choices import (
    _extra_points, archetype_skill_keys, creation_bases, gate_refusal, load_archetype_points,
    load_manual_values, load_package_points, load_picks, load_points, skill_offered,
)

STEPS = ("characteristics", "age", "occupation", "choices", "allocation", "review")


class UnspentPulpPoints(UnspentPoints):
    """A Pulp hero would finish with unspent points in any of the three budgets (docs/PULP.md 1.13)."""

    def __init__(self, occupation: int, interest: int, archetype: int) -> None:
        super().__init__(occupation, interest)
        self.archetype = archetype
        self.args = (Msg("unspent_points_pulp", occ=occupation, int=interest, arch=archetype),)

    def __str__(self) -> str:
        return str(self.args[0])


class QuickRejected(ValidationError):
    """Quick-fire values refused; nothing saved. ``result``: CreationService.preview_quick's."""

    def __init__(self, result) -> None:
        super().__init__(result.errors[0])
        self.result = result


def mythos_ceiling(c: "CreationCheck") -> None:
    """Cthulhu Mythos never starts above 99 and maximum Sanity (99 - Mythos) never below 0, however the
    total is made up: one error with the numbers, in place of the general limit's line for that skill."""
    row = next((r for r in c.rows if r.key == CTHULHU_MYTHOS), None)
    if row is None or row.total <= 99:
        return
    c.errors = [e for e in c.errors if not (getattr(e, "code", "") in ("over_max", "pulp_over_limit")
                                            and getattr(e, "params", {}).get("skill") == CTHULHU_MYTHOS)]
    c.errors.append(Msg("fx12b_mythos_over", total=row.total, start=row.base,
                        points=row.total - row.base, san_max=99 - row.total))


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


def _slot_note_warnings(occ) -> List[Msg]:
    """The data's note on an elective slot (the Pulp Student/Intern's three fields of study, the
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


class CreationService(SkillAllocation):
    # --- review --------------------------------------------------------------------
    def check(self, actor_id: object, investigator_id: int, talents_allowed: Optional[int] = None) -> CreationCheck:
        inv = self.investigators.get(actor_id, investigator_id)
        return self.check_for(inv, talents_allowed)

    def check_for(self, inv: Investigator, talents_allowed: Optional[int] = None) -> CreationCheck:
        """Validate the whole creation. Pulp heroes (docs/PULP.md 1.2, 1.3, 1.8, 1.13-1.17) also get
        the archetype budget, the core characteristic (pending is an error, a value the core dice cannot give a warning), the archetype, talent and
        psychic problems, and no 99 cap. Only without a binding campaign can ``talents_allowed`` override
        the hero's own setting (``Investigator.creation_talents``)."""
        occ = self._require_occupation(inv)
        manual = load_manual_values(self.conn, inv.id)
        points = load_points(self.conn, inv.id)
        from cocbot.characters import experience       # the experience package's points and checks
        pkg_points = load_package_points(self.conn, inv.id)
        if not inv.is_pulp:
            names = skill_display_names(self.conn, list(points) + occupation_skills(occ, load_picks(self.conn, inv.id))
                                        + list(manual) + list(pkg_points))
            c = check_creation(occ, inv.characteristics, load_picks(self.conn, inv.id), points,
                               creation_bases(self.conn, inv), manual, names, inv.skill_point_stat,
                               cap=self.creation_cap(inv), package_points=pkg_points)
            mythos_ceiling(c)
            experience.check(self.conn, inv, c, pkg_points, names)
            self._quick_check(inv, occ, c, points, names)       # the standard quick-fire skill step
            from cocbot.characters import age as age_rules      # the age line in place of warn_age
            note = age_rules.review_note(self.conn, inv)
            c.warnings = [note if getattr(w, "code", None) == "warn_age" else w for w in c.warnings if note
                          or getattr(w, "code", None) != "warn_age"]
            # Lore is an uncommon skill in standard 7e (Keeper Rulebook p. 56): a note for the Keeper
            c.warnings += [Msg("warn_lore_uncommon", names, skill=k) for k, (o, i) in points.items()
                           if (o or i) and (k == "lore" or specs.family_of(k) == "lore")]
            c.warnings += self._family_warnings(inv, points, {}, manual, names)
            c.warnings += self._spec_warnings(occ, load_picks(self.conn, inv.id), names)
            c.warnings += self._campaign_warnings(inv)
            c.errors += self._own_twins(inv, points, {}, pkg_points, manual)
            return c
        arch_points = load_archetype_points(self.conn, inv.id)
        names = skill_display_names(self.conn, list(points) + occupation_skills(occ, load_picks(self.conn, inv.id))
                                    + list(manual) + list(arch_points) + list(pkg_points))
        c = check_creation(occ, inv.characteristics, load_picks(self.conn, inv.id), points,
                           creation_bases(self.conn, inv), manual, names, inv.skill_point_stat,
                           skill_max=SKILL_MAX, archetype_points=arch_points, cap=self.creation_cap(inv),
                           package_points=pkg_points)
        mythos_ceiling(c)
        experience.check(self.conn, inv, c, pkg_points, names)
        self._quick_check(inv, occ, c, points, names)           # the quick-fire skill step
        c.warnings = [w for w in c.warnings if getattr(w, "code", None) != "warn_age"]   # docs/PULP.md 1.4
        self._pulp_checks(inv, c, points, arch_points, talents_allowed, names, occ.key)
        c.warnings += self._family_warnings(inv, points, arch_points, manual, names)
        c.warnings += self._spec_warnings(occ, load_picks(self.conn, inv.id), names)
        c.warnings += _slot_note_warnings(occ)
        c.warnings += self._campaign_warnings(inv)
        c.errors += self._own_twins(inv, points, arch_points, pkg_points, manual)
        return c

    def _own_twins(self, inv: Investigator, *held) -> List[Msg]:
        """A Language (X) picked or given points or a value where X is the own language's name: an error
        (one language, one score)."""
        keys = [k for d in (*held, dict.fromkeys(load_picks(self.conn, inv.id).values())) for k in d]
        return [specs.own_twin_msg(self.conn, inv, k) for k in specs.own_language_twins(self.conn, inv, keys)]

    def _spec_warnings(self, occ: Occupation, picks: Dict[Tuple[int, int], str], names: Dict[str, str]) -> List[Msg]:
        """A slot for which the occupation names the specialization (the slot's ``spec``: Aviator's Pilot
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
        """A draft made for a campaign whose ruleset it does not play (and the campaign allows no other)
        gets a note pointing to the ruleset switch and the Campaign control; a warning, not an error."""
        camp = creation_rules(self.conn, inv).campaign
        if camp is None or camp.accepts(inv.ruleset):
            return []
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
            if not specs.needs_name(k):
                continue
            if sum(points.get(k, (0, 0))) or arch_points.get(k, 0) or (k in manual and manual[k] != bases.get(k)):
                out.append(Msg("warn_family_points", {**names, **skill_display_names(self.conn, [k])}, skill=k))
        return out

    def _pulp_checks(self, inv: Investigator, c: CreationCheck, points: Dict[str, Tuple[int, int]],
                     arch_points: Dict[str, int], talents_allowed: Optional[int], names: Dict[str, str],
                     occupation_key: Optional[str] = None) -> None:
        arch = pulp_data.archetype(inv.archetype_key) if inv.archetype_key else None
        if arch is None or not inv.core_characteristic:
            c.errors.append(Msg("archetype_required"))
        core = inv.core_characteristic
        core_value = inv.characteristics.get(core) if core else None
        if core and inv.core_pending:       # not yet rolled, entered or kept as the core (docs/PULP.md 1.3)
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
            c.warnings.insert(0, Msg("warn_arch_unspent", n=c.archetype_unspent))
        allowed_n = talents_in_force(self.conn, inv, talents_allowed)
        errors, warnings = creation_talent_problems(self.conn, inv, allowed_n)
        c.errors.extend(errors)
        c.warnings.extend(warnings)
        spent = [k for k in dict.fromkeys(list(points) + list(arch_points))
                 if sum(points.get(k, (0, 0))) + arch_points.get(k, 0) > 0]
        from cocbot.pulp import psychic_points          # psychic points stop Finish (zero_stops)
        c.warnings.extend(unlock_warnings(self.conn, [k for k in spent if k not in psychic_points.psychic_keys()],
                                          inv.talents, names))
        # one psychic skill per Psychic Power talent (p. 25); the routes of p. 86 get a note
        on = {k for k in psychic_points.psychic_keys() if (inv.skills.get(k) or 0) > 0}
        held = pulp_rules.PSYCHIC_TALENT in inv.talents
        if held and psychic_points.chosen(inv.talents) not in on:
            c.warnings.append(Msg("warn_psychic_unused", n=0, allowed=pulp_rules.PSYCHIC_SKILLS_PER_TALENT))
        if (held or on) and not pulp_rules.psychic_route_ok(inv.archetype_key, occupation_key):
            c.warnings.append(Msg("warn_psychic_route"))
        # Points outside the talent's power stop Finish (zero_stops).

    def next_step(self, inv: Investigator) -> str:
        if inv.missing_characteristics:
            return "characteristics"
        from cocbot.characters import age as age_rules      # before anything uses the characteristics
        if age_rules.status(self.conn, inv) == age_rules.PENDING:
            return "age"
        occ = self.occupation_of(inv)
        if occ is None:
            return "occupation"
        if not set(pick_positions(occ)) <= load_picks(self.conn, inv.id).keys():
            return "choices"
        if self.unreconciled(inv):
            return "review"
        c = self.check_for(inv)
        if any(c.unspent) or c.archetype_unspent or c.package_unspent or not c.ok:
            return "allocation"
        return "review"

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
        m = QS.method(inv)                  # the draft's book's numbers
        c.interest_budget = Budget(m.interest_budget)
        if c.interest_spent > m.interest_budget:
            c.errors.append(Msg("int_overspent", n=c.interest_spent - m.interest_budget))
        elif c.interest_remaining:
            c.warnings.append(Msg("b15c_warn_others", n=-(-c.interest_remaining // m.boost), **m.params()))
        left = QS.left_out(self.conn, inv, occupation_skills(occ, load_picks(self.conn, inv.id)))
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
        extra = _extra_points(self.conn, inv)
        cap = self.creation_cap(inv)
        limit = SKILL_MAX if inv.is_pulp else POINTS_MAX
        occ_keys = set(occupation_skills(occ, load_picks(self.conn, inv.id)))
        manual = self.unreconciled(inv)
        errors: List[Msg] = []
        changes: List[Tuple[str, int, int]] = []
        # the values given to skills that start at or above them (no points say which), as stored, then as typed
        stored = QS.held_values(self.conn, inv, current, bases, list(occ_keys))
        held: Dict[str, int] = dict(stored)
        refused = {}
        final = dict(current)
        for key, value in values.items():
            v = int(value)
            if v < 0:
                errors.append(Msg("points_negative"))
                continue
            if not skill_offered(self.conn, inv.ruleset, key):
                errors.append(Msg("skill_not_in_ruleset", names, skill=key))
                continue
            base = bases.get(key)
            if v and key not in occ_keys:
                errors.append(Msg("b15c_err_not_occ", names, skill=key))
                continue
            if v and specs.needs_name(key):
                errors.append(name_first(key, names))
                continue
            if base is None:
                errors.append(Msg("base_unknown", names, skill=key))
                continue
            if v and v <= int(base):
                refused[key] = v
                continue
            if v and key == QS.CREDIT_RATING and not occ.credit_min <= v <= occ.credit_max:
                errors.append(Msg("credit_range", value=v, min=occ.credit_min, max=occ.credit_max))   # as Review
                continue
            if key in manual:
                errors.append(Msg("reconcile_first", names, skill=key, value=manual[key]))
                continue
            old_o, old_i = current.get(key, (0, 0))
            new_o = v - int(base) if v else 0
            why = gate_refusal(self.conn, inv, key, names) if new_o > old_o else None
            if why is not None:
                errors.append(why)
                continue
            if new_o > old_o:
                points = new_o + old_i + extra.get(key, 0)
                total = int(base) + points
                if total > limit:
                    errors.append(Msg("pulp_over_limit" if inv.is_pulp else "batch_over_max", names,
                                      skill=key, total=total, max=limit))
                elif cap and over_cap(cap, key, total, points):
                    errors.append(cap_msg("ha_over_cap", cap, key, total, names))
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
        with self.investigators.write_attempt(actor_id, investigator_id, expect_rev) as (inv, tx):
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
                tx.discard()
                return inv
            self._hold_skill_mode(inv)
            self.conn.execute("DELETE FROM investigator_quick_values WHERE investigator_id=?", (inv.id,))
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
            self._sync(actor_id, inv, "allocation")
            creation_log.points(self.conn, inv)
        return self.investigators.get(actor_id, inv.id)

    def switch_to_quick(self, actor_id: object, investigator_id: int, expect_rev: Optional[int] = None) -> Investigator:
        """A draft on the quick-fire array that holds ordinary points takes the quick-fire step: its occupation
        and interest points are cleared (archetype and package points stay), through allocate_batch."""
        inv = self._draft(actor_id, investigator_id)
        if not QS.array(inv):
            raise InvalidState(Msg("b15c_not_quick"))
        zero = {k: (0, 0) for k, (o, i) in load_points(self.conn, inv.id).items() if o or i}
        if zero:
            self.allocate_batch(actor_id, investigator_id, zero, MODE_SET, expect_rev=expect_rev)
            expect_rev = None                   # the same press: its first write took the revision
        with self.investigators.writing(actor_id, investigator_id, expect_rev) as inv:   # the choice kept
            repo.update(self.conn, inv.id, {"quick_skills": 1})
            self.conn.execute("DELETE FROM investigator_quick_values WHERE investigator_id=?", (inv.id,))
        return self.investigators.get(actor_id, investigator_id)


__all__ = [
    "QuickRejected", "CreationService", "STEPS", "UnspentPulpPoints",
]
