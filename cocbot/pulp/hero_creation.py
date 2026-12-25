"""Pulp draft archetypes, creation talents and starting skill checks."""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from cocbot.characters import creation_log
from engine.storage.one_tx import one_tx
from cocbot.characters.collection import touch
from cocbot.characters.models import Investigator, STATUS_DRAFT
from cocbot.db import repo_investigators as repo
from cocbot.db.repo_skill_defs import skill_display_names
from engine.errors import InvalidState, ValidationError
from engine.text.i18n import Msg
from cocbot.occupations.choices import archetype_skill_keys, load_archetype_points, sync_allocated_skills
from cocbot.occupations.service import CreationService
from cocbot.pulp import data, rules as R
from cocbot.specializations import drop_unused


def creation_talents(conn, investigator_id: int) -> List[str]:
    """The hero's creation talents, in the order chosen."""
    return [k for k, kind, source, _ in repo.load_talents(conn, investigator_id)
            if kind == "pulp" and source == "creation"]


@dataclass(frozen=True)
class ArchetypeResult:
    investigator: Investigator
    archetype_key: Optional[str]
    core: Optional[str]
    dropped: Tuple[Tuple[str, int], ...]      # (skill, archetype points) removed by the change
    # the core value present is not a core roll (the core was set or moved over filled
    # characteristics); core_reroll lists what InvestigatorService.reroll_core would roll (the new
    # core, then the old core when it moved and has a value), previous_core is the old core when it moved.
    core_unrolled: bool = False
    core_reroll: Tuple[str, ...] = ()
    previous_core: Optional[str] = None


@dataclass(frozen=True)
class TalentsResult:
    investigator: Investigator
    talents: Tuple[str, ...]                  # the hero's creation talents now, in order
    problems: Tuple[Msg, ...]                 # block finishing (too few, a required talent missing)
    warnings: Tuple[Msg, ...]


class HeroCreation:
    """HeroTalents.__init__ supplies conn and investigators. No subclass methods are called."""

    # =============================================================================================
    # creation
    # =============================================================================================
    def _pulp(self, actor_id: object, investigator_id: int, draft: bool) -> Investigator:
        inv = self.investigators.get(actor_id, investigator_id, include_archived=False)
        if draft and inv.status != STATUS_DRAFT:
            raise InvalidState(Msg("not_draft"))
        if not inv.is_pulp:
            raise InvalidState(Msg("pulp_only"))
        return inv

    def _finish(self, actor_id: object, inv: Investigator) -> None:
        """Re-sync allocation-backed skills, lower stored SAN above the new maximum within the writer."""
        fresh = self.investigators.get(actor_id, inv.id)
        sync_allocated_skills(self.conn, fresh)
        fresh = self.investigators.get(actor_id, inv.id)
        san_max = fresh.derived().san_max
        if fresh.san_current is not None and san_max is not None and fresh.san_current > san_max:
            repo.update(self.conn, inv.id, {"san_current": san_max})
        drop_unused(self.conn)                 # a specialization whose last points went (docs/PULP.md)

    def _drop_archetype_points(self, inv: Investigator, keep: Sequence[str]) -> Tuple[Tuple[str, int], ...]:
        dropped = tuple((k, v) for k, v in sorted(load_archetype_points(self.conn, inv.id).items()) if k not in keep)
        for k, _ in dropped:
            self.conn.execute("UPDATE investigator_skill_points SET archetype_points=0 WHERE investigator_id=? "
                              "AND skill_key=?", (inv.id, k))
        self.conn.execute("DELETE FROM investigator_skill_points WHERE investigator_id=? AND occupation_points=0 "
                          "AND interest_points=0 AND archetype_points=0 AND package_points=0", (inv.id,))
        if dropped:
            creation_log.points(self.conn, inv)
        return dropped

    def set_archetype(self, actor_id: object, investigator_id: int, archetype_key: str,
                      core: Optional[str] = None, expect_rev: Optional[int] = None) -> ArchetypeResult:
        """docs/PULP.md 1.2, 1.3: choose the archetype and its core characteristic (draft Pulp heroes).

        ``core`` must be one of the archetype's options and may be left out only when there is
        exactly one. Archetype points on skills the new archetype does not list are removed and
        reported in ``dropped``. The core characteristic is used when characteristics are rolled.
        """
        self.investigators.check_current(actor_id, investigator_id, expect_rev)    # first: out of date before anything
        inv = self._pulp(actor_id, investigator_id, draft=True)
        arch = data.archetype(str(archetype_key or "").strip().lower())
        if arch is None:
            raise ValidationError(Msg("archetype_unknown", key=str(archetype_key)))
        options = " / ".join(arch.core)
        if core is None or not str(core).strip():
            if len(arch.core) != 1:
                raise ValidationError(Msg("archetype_core_required", options=options))
            chosen = arch.core[0]
        else:
            chosen = str(core).strip().upper()
            if chosen not in arch.core:
                raise ValidationError(Msg("archetype_core_invalid", core=chosen, options=options))
        old_core = inv.core_characteristic
        moved = chosen != old_core
        reroll = tuple(k for k in (chosen, old_core) if moved and k and inv.characteristics.get(k) is not None)
        changes: Dict[str, object] = {"archetype_key": arch.key, "core_characteristic": chosen}
        if moved:
            # a core chosen or moved over a filled value was not rolled as the core (docs/PULP.md 1.3);
            # the same core keeps its flag.
            changes["core_pending"] = 1 if inv.characteristics.get(chosen) is not None else 0
        with one_tx(self.conn):
            touch(self.conn, inv.id, expect_rev)
            # the skills the new archetype allows, by the one definition (its specializations included)
            keep = archetype_skill_keys(self.conn, dataclasses.replace(inv, archetype_key=arch.key))
            dropped = self._drop_archetype_points(inv, keep)
            repo.update(self.conn, inv.id, changes)
            creation_log.record(self.conn, inv, Msg("creation_log_arch", name=arch.name, core=chosen))
            self._finish(actor_id, inv)
        fresh = self.investigators.get(actor_id, inv.id)
        return ArchetypeResult(fresh, arch.key, chosen, dropped,
                               core_unrolled=moved and inv.characteristics.get(chosen) is not None,
                               core_reroll=reroll, previous_core=old_core if moved else None)

    def clear_archetype(self, actor_id: object, investigator_id: int,
                        expect_rev: Optional[int] = None) -> ArchetypeResult:
        """Remove the archetype and core characteristic; all archetype points go with them."""
        self.investigators.check_current(actor_id, investigator_id, expect_rev)    # first: out of date before anything
        inv = self._pulp(actor_id, investigator_id, draft=True)
        with one_tx(self.conn):
            touch(self.conn, inv.id, expect_rev)
            dropped = self._drop_archetype_points(inv, ())
            creation_log.record(self.conn, inv, Msg("creation_log_arch", name="—", core="—"))
            repo.update(self.conn, inv.id, {"archetype_key": None, "core_characteristic": None, "core_pending": 0})
            self._finish(actor_id, inv)
        fresh = self.investigators.get(actor_id, inv.id)
        return ArchetypeResult(fresh, None, None, dropped)

    # --- talents ---------------------------------------------------------------------------------
    def set_creation_talents(self, actor_id: object, investigator_id: int, talent_keys: Sequence[str],
                             allowed: Optional[int] = None, expect_rev: Optional[int] = None) -> TalentsResult:
        """docs/PULP.md 1.8, 1.9, 1.20: the hero's creation talents become exactly ``talent_keys``.
        ``allowed`` None (the default) is the hero's own setting (``Investigator.creation_talents``,
        set with ``InvestigatorService.set_talents_allowed``); a number overrides it for this call.
        A newly chosen talent with a starting skill (Mythos Knowledge) is refused while that skill
        has an unreconciled hand-entered value (``reconcile_first``).

        Rejects (nothing saved) more than ``allowed`` (unless the set adds nothing to the creation
        talents held, a pure removal, which is always accepted), unknown keys, duplicates and a talent the
        hero already has from another source. Fewer than ``allowed`` and a missing required
        talent are returned as ``problems`` (they block finishing, not saving).
        """
        self.investigators.check_current(actor_id, investigator_id, expect_rev)    # first: out of date before anything
        inv = self._pulp(actor_id, investigator_id, draft=True)
        bound = False
        if allowed is None:          # the campaign's number when it decides it, else the hero's own setting
            from cocbot.campaigns.creation import talents_bound, talents_in_force
            allowed = talents_in_force(self.conn, inv)
            bound = talents_bound(self.conn, inv)
        allowed = int(allowed)
        keys = [str(k).strip().lower() for k in talent_keys]
        known = data.talents()
        for k in keys:
            if k not in known:
                raise ValidationError(Msg("talent_unknown", key=k))
        for k in keys:
            if keys.count(k) > 1:
                raise ValidationError(Msg("talent_duplicate", key=known[k].name))
        held = repo.load_talents(self.conn, inv.id)
        # a set that adds nothing to the creation talents held (a pure removal) is always accepted, so a
        # hero whose campaign lowered its number can come down to it; a set that adds anything is judged as before
        creation_held = {k for k, kind, source, _ in held if kind == "pulp" and source == "creation"}
        removal = set(keys) <= creation_held
        if len(keys) > int(allowed) and not removal:
            if len(creation_held) > int(allowed):      # the refusal says what to do (take talents away)
                raise ValidationError(Msg("ha_talent_take_away_first", n=int(allowed)))
            raise ValidationError(Msg("ha_talent_too_many_1" if allowed == 1 else "talent_too_many", n=int(allowed)))
        others = {k for k, kind, source, _ in held if not (kind == "pulp" and source == "creation")}
        for k in keys:
            if k in others:
                raise ValidationError(Msg("talent_already_held", key=known[k].name))
        starts = self._start_gate(inv, [k for k in keys if k not in inv.talents])
        with one_tx(self.conn):
            touch(self.conn, inv.id, expect_rev)
            self._clear_base_values(inv, starts)
            notes = {k: n for k, _, _, n in held}           # a talent kept keeps its choice
            self.conn.execute("DELETE FROM investigator_talents WHERE investigator_id=? AND kind='pulp' "
                              "AND source='creation'", (inv.id,))
            for k in keys:
                repo.add_talent(self.conn, inv.id, k, "pulp", "creation", notes.get(k))
            self._finish(actor_id, inv)
            if creation_held != set(keys):
                names = ", ".join(known[k].name for k in keys) or "—"
                creation_log.record(self.conn, inv, Msg("creation_log_talents", names_list=names))
        fresh = self.investigators.get(actor_id, inv.id)
        arch = data.archetype(fresh.archetype_key) if fresh.archetype_key else None
        problems, warnings = R.talent_problems(keys, arch, allowed, bound)
        return TalentsResult(fresh, tuple(keys), tuple(problems), tuple(warnings))

    def _start_gate(self, inv: Investigator, keys: Sequence[str]) -> List[str]:
        """During creation a talent's starting skill never replaces a hand-entered value. Returns
        the starting skills of ``keys`` (drafts only); raises ``reconcile_first`` when one of them has an
        unreconciled hand-entered value. A finished hero keeps the higher value (``_apply_start``)."""
        if inv.status != STATUS_DRAFT:
            return []
        skills = []
        for key in keys:
            t = data.talent(key)
            start = t.effects.get("starting_skill") if t else None
            if start:
                skills.append(start["skill"])
        if not skills:
            return []
        manual = CreationService(self.conn).unreconciled(inv)
        for skill in skills:
            if skill in manual:
                raise InvalidState(Msg("reconcile_first", skill_display_names(self.conn, [skill]), skill=skill,
                                       value=manual[skill]))
        return skills

    def _clear_base_values(self, inv: Investigator, skills: Sequence[str]) -> None:
        """Remove hand-entered values equal to base on ``skills`` (they carry no information; the
        unreconciled ones were refused by ``_start_gate``), so the starting value can be written."""
        for skill in skills:
            self.conn.execute("DELETE FROM investigator_skills WHERE investigator_id=? AND skill_key=? "
                              "AND source='manual' AND specialization=''", (inv.id, skill))
