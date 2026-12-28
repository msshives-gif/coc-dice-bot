"""Characteristic rolls, core choices, arrangement, current resources and edit tracking.

Part of InvestigatorService. The same instance checks ownership, writes the
change and keeps the campaign follow-up for its caller."""
from __future__ import annotations

import random
from contextlib import contextmanager
from typing import Dict, Iterator, Mapping, Optional

from cocbot.characters import approval as grants, creation_log
from cocbot import event_kinds as ek
from engine.storage.one_tx import one_tx
from engine.table.audience import is_gm
from cocbot.characters.models import CHAR_COLUMNS, STATUS_DRAFT, STATUS_READY, Investigator
from engine.errors import InvalidState, NotFound, ValidationError
from engine.text.i18n import Msg, render
from cocbot.db.repo_skill_defs import skill_names
from cocbot.mechanics import generation, arrangement
from cocbot.mechanics.derived import CHARACTERISTICS, compute_derived
from cocbot.characters.sheet_log import log_sheet_change, follow_here, playing_campaign_id
from cocbot.characters.collection import Collection, check_current, refuse_if_playing, touch


def parse_int(value: Optional[object], field: str, lo: int, hi: int) -> Optional[int]:
    """Parse optional integer input from a form. Blank -> None."""
    if value is None:
        return None
    if isinstance(value, int):
        n = value
    else:
        s = str(value).strip()
        if s == "":
            return None
        try:
            n = int(s)
        except ValueError:
            raise ValidationError(f"{field} must be a whole number (got {s!r}).") from None
    if not lo <= n <= hi:
        raise ValidationError(f"{field} must be between {lo} and {hi} (got {n}).")
    return n


class Characteristics(Collection):
    """InvestigatorService in service.py supplies _write and _carried_gain_refusal.
    When a skill base rises, keeper_sheet.follow_change also calls its set_skill."""

    @contextmanager
    def _editing(self, actor_id: object, investigator_id: int, expect_rev: Optional[int]) -> Iterator[Investigator]:
        """As writing, but hold the write lock while comparing normalized input with the sheet.
        Check staleness first even on a no-op. Only a real change calls _start_change and writes."""
        self.sheet_changed = False
        self.sheet_follow = self.hp_receipt = None
        with one_tx(self.conn):
            inv = self.get(actor_id, investigator_id)
            check_current(self.conn, inv.id, expect_rev)
            if inv.is_archived:
                raise NotFound("That investigator is archived.")
            yield inv

    def _start_change(self, inv: Investigator) -> None:
        """Advance the revision once, before writing any sheet values."""
        touch(self.conn, inv.id, inv.rev)
        self.sheet_changed = True

    def set_characteristics(
        self, actor_id: object, investigator_id: int, values: Mapping[str, object],
        expect_rev: Optional[int] = None, *, method="creation_log_typed",
    ) -> Investigator:
        """Partial update. Keys: STR..EDU, LUCK. Blank values clear the field."""
        with self._editing(actor_id, investigator_id, expect_rev) as inv:
            changes: Dict[str, object] = {}
            for key, raw in values.items():
                k = key.upper()
                if k == "LUCK":
                    changes["luck"] = parse_int(raw, "Luck", generation.LUCK_MIN, generation.LUCK_MAX)
                elif k in CHAR_COLUMNS:         # POW and SIZ above 99 after creation
                    changes[CHAR_COLUMNS[k]] = parse_int(
                        raw, k, generation.CHARACTERISTIC_MIN, generation.investigator_max(inv, k))
                else:
                    raise ValidationError(f"Unknown characteristic {key!r}.")
            if inv.status == STATUS_READY and any(v is None for v in changes.values()):
                raise ValidationError("A finished investigator cannot have blank characteristics.")
            old = {col: inv.characteristics.get(k) for k, col in CHAR_COLUMNS.items()}
            old["luck"] = inv.luck
            if all(old[col] == value for col, value in changes.items()):
                return inv
            if "luck" in changes and changes["luck"] != inv.luck:
                refuse_if_playing(self.conn, inv)       # Luck changes in the campaign's channel while it plays
            changed = any(changes.get(c, old[c]) != old[c] for c in CHAR_COLUMNS.values())
            self._start_change(inv)
            core = inv.core_characteristic if inv.is_pulp else None
            if core and CHAR_COLUMNS[core] in changes and changes[CHAR_COLUMNS[core]] != inv.characteristics.get(core):
                changes["core_pending"] = 0       # the core value written by entry (docs/PULP.md 1.3)
            from cocbot.characters.draft_rules import _age_after_numbers  # service inherits Characteristics
            _age_after_numbers(inv, changes)      # the Age step's record no longer fits the numbers
            changes.update(_clamp_resources_for(inv, changes))
            for k, column in CHAR_COLUMNS.items():
                if column in changes:
                    log_sheet_change(self.conn, inv.id, inv.status, actor_id, ek.SHEET_CHARACTERISTIC, k,
                                     inv.characteristics.get(k), changes[column])
            self._write(inv, changes, sync=True, actor=actor_id)
            if inv.status == STATUS_DRAFT and changed:
                creation_log.numbers(self.conn, inv, changes, method)
        return self._follow(actor_id, inv, self.get(actor_id, inv.id))

    def _follow(self, actor_id: object, before: Investigator, done: Investigator) -> Investigator:
        """A finished investigator's sheet change while it plays in a campaign is followed as a
        Keeper's change is (keeper_sheet.follow_change): the bases raised, the current values lowered each with a
        history line, Permanently insane at Sanity 0, Dead at CON 0; kept in self.sheet_follow for the reply. Not
        when the caller writes those itself (a Keeper's change)."""
        self.sheet_follow = None
        if before.status != STATUS_READY:
            return done
        camp = playing_campaign_id(self.conn, before.id) if follow_here() else None
        if camp is None:
            return done
        changed = [f"{k} {before.characteristics.get(k)} → {done.characteristics.get(k)}" for k in CHAR_COLUMNS
                   if before.characteristics.get(k) != done.characteristics.get(k)]
        names = skill_names(self.conn, "en")
        changed += [f"{names.get(k, k)} {before.skills.get(k, '—')} → {done.skills.get(k, '—')}"
                    for k in sorted(set(before.skills) | set(done.skills)) if before.skills.get(k) != done.skills.get(k)]
        if not changed:
            return done
        self.follow_in_campaign(actor_id, camp, before, render("cs_p_reason", "en", what=", ".join(changed))[:200])
        return self.get(actor_id, before.id) if not self.sheet_follow.empty else done

    def follow_in_campaign(self, actor_id, campaign_id, before, reason):
        """Follow a change logged by its own writer, using its original actor and History reason."""
        from cocbot.campaigns.keeper_sheet import follow_change  # keeper_sheet imports the sheet service
        self.sheet_follow = follow_change(self.conn, actor_id, campaign_id, self, before, reason)

    def roll_characteristics(
        self, actor_id: object, investigator_id: int, rng: Optional[random.Random] = None,
        expect_rev: Optional[int] = None,
    ) -> Investigator:
        """Roll every characteristic and Luck with the RAW method of the investigator's ruleset
        (Pulp: core characteristic and Luck per docs/PULP.md 1.3, 1.5).

        Only allowed while the investigator is a draft: re-rolling a finished
        investigator would be a Keeper decision, not a player one.
        """
        with self.writing(actor_id, investigator_id, expect_rev) as inv:
            if inv.status != STATUS_DRAFT:
                raise InvalidState("Characteristics can only be rolled while the investigator is a draft.")
            core = inv.core_characteristic if inv.is_pulp else None
            rolled = generation.roll_all(rng, ruleset=inv.ruleset, core=core).values
            changes: Dict[str, object] = {CHAR_COLUMNS[k]: rolled[k] for k in CHARACTERISTICS}
            changes["luck"] = rolled["LUCK"]
            changes["creation_step"] = "occupation"
            changes["core_pending"] = 0           # the core is rolled on the core dice
            changes["age_band"] = None            # new numbers; the Age step is done again
            changes["char_rolls"] = arrangement.dump(inv.ruleset, core, {k: rolled[k] for k in CHARACTERISTICS})
            changes.update(_clamp_resources_for(inv, changes))
            self._write(inv, changes, sync=True)
            creation_log.numbers(self.conn, inv, changes, "creation_log_reroll" if inv.char_rolls else "creation_log_roll")
        return self.get(actor_id, inv.id)

    def reroll_core(self, actor_id: object, investigator_id: int, rng: Optional[random.Random] = None,
                    previous_core: Optional[str] = None, expect_rev: Optional[int] = None) -> Investigator:
        """Re-roll only the core characteristic of a Pulp draft on the core dice, (1D6+13)x5
        (docs/PULP.md 1.3). When the core has moved (``previous_core``, as reported by
        ``PulpService.set_archetype``), the old core is re-rolled on its standard dice too.
        Dice order: the new core's 1D6, then the old core's dice. Nothing else changes."""
        with self.writing(actor_id, investigator_id, expect_rev) as inv:
            self._reroll_core(inv, rng, previous_core)
        return self.get(actor_id, inv.id)

    def _reroll_core(self, inv: Investigator, rng: Optional[random.Random],
                     previous_core: Optional[str]) -> None:
        if inv.status != STATUS_DRAFT:
            raise InvalidState(Msg("not_draft"))
        if not inv.is_pulp:
            raise InvalidState(Msg("pulp_only"))
        core = inv.core_characteristic
        if not core:
            raise InvalidState(Msg("archetype_required"))
        old = None
        if previous_core is not None and str(previous_core).strip():
            old = str(previous_core).strip().upper()
            if old not in CHARACTERISTICS:
                raise ValidationError(Msg("core_previous_invalid", stat=old))
            if old == core:
                old = None
        rng = rng or random.Random()
        changes: Dict[str, object] = {
            CHAR_COLUMNS[core]: generation.roll_characteristic(core, rng, ruleset=inv.ruleset, core=True)}
        if old:
            changes[CHAR_COLUMNS[old]] = generation.roll_characteristic(old, rng, ruleset=inv.ruleset)
        changes["core_pending"] = 0
        changes["char_rolls"] = None          # a partial re-roll ends rearranging (cocbot.mechanics.arrangement)
        changes.update(_clamp_resources_for(inv, changes))
        self._write(inv, changes, sync=True)
        creation_log.numbers(self.conn, inv, changes, "creation_log_reroll")

    def arrange_characteristics(self, actor_id: object, investigator_id: int,
                                values: Mapping[str, object], expect_rev: Optional[int] = None) -> Investigator:
        """Place the numbers the bot rolled on the characteristics as the player likes (drafts only).

        ``values`` gives all eight characteristics and must hold exactly the rolled numbers. Refused
        when characteristics rolled on weaker dice would hold better numbers than were rolled for
        them (cocbot.mechanics.arrangement; docs/PULP.md, "Rearranging rolled characteristics").
        Luck is not part of it. Nothing is written on a refusal."""
        with self.writing(actor_id, investigator_id, expect_rev) as inv:   # then the rolls the screen showed
            self._arrange(inv, values)
        return self.get(actor_id, inv.id)

    def approve_arrangement(self, owner, iid, values, *, revision, record, campaign, approver):
        """Only the dice ranking can be waived, for this revision of this draft."""
        with self.writing(owner, iid, revision) as inv:
            if (revision is None or inv.creation_campaign_id != campaign or inv.char_rolls != record
                    or inv.status != STATUS_DRAFT or not record):
                raise InvalidState(Msg("arr_expired"))
            if campaign is None:
                if str(approver) != str(owner):
                    raise InvalidState(Msg("arr_expired"))
                note = "arr_player_note"
            else:
                if str(approver) == str(owner):
                    raise InvalidState(Msg("arr_other_keeper"))
                if not is_gm(self.conn, campaign, approver):
                    raise InvalidState(Msg("arr_expired"))
                note = "arr_keeper_note"
            self._arrange(inv, values, approval=note)

    def _arrange(self, inv: Investigator, values: Mapping[str, object], *, approval=None) -> None:
        if inv.status != STATUS_DRAFT:
            raise InvalidState(Msg("arr_draft_only"))
        rolls = arrangement.live_rolls(inv)
        if rolls is None:
            raise InvalidState(Msg("arr_no_rolls"))
        try:
            wanted = {str(k).upper(): parse_int(v, str(k).upper(), generation.CHARACTERISTIC_MIN,
                                                generation.CHARACTERISTIC_MAX) for k, v in values.items()}
        except ValidationError:
            raise ValidationError(Msg("arr_not_the_rolls")) from None
        if len(wanted) != len(values) or set(wanted) != set(CHARACTERISTICS) or None in wanted.values() \
                or not arrangement.same_values(rolls, wanted):
            raise ValidationError(Msg("arr_not_the_rolls"))
        core = inv.core_characteristic if inv.is_pulp else None
        refused = arrangement.problems(rolls, wanted, core)
        if refused and not approval:
            raise ValidationError(Msg("arr_refused"))
        changes: Dict[str, object] = {CHAR_COLUMNS[k]: wanted[k] for k in CHARACTERISTICS}
        from cocbot.characters.draft_rules import _age_after_numbers  # service inherits Characteristics
        _age_after_numbers(inv, changes)
        changes.update(_clamp_resources_for(inv, changes))
        if approval:
            if not refused or wanted == inv.characteristics:
                raise InvalidState(Msg("arr_expired"))
            changes["creation_notes"] = grants.granted(inv, wanted, approval)
        self._write(inv, changes, sync=True)
        creation_log.moves(self.conn, inv, changes, Msg("creation_log_moved"))

    def keep_core(self, actor_id: object, investigator_id: int, core: str,
                  expect_rev: Optional[int] = None) -> Investigator:
        """The player keeps the core characteristic's present value as it is (an explicit
        choice on the Archetype step), which clears ``core_pending``. Pulp drafts with a core value.
        ``core`` is the characteristic the choice named (the Keep button's label); refused
        (``core_keep_changed``) when the hero's core is now another one, so an old panel settles nothing."""
        with self.writing(actor_id, investigator_id, expect_rev) as inv:   # then the core the button named
            self._keep_core(inv, core)
        return self.get(actor_id, inv.id)

    def _keep_core(self, inv: Investigator, core: str) -> None:
        if inv.status != STATUS_DRAFT:
            raise InvalidState(Msg("not_draft"))
        if not inv.is_pulp:
            raise InvalidState(Msg("pulp_only"))
        named = str(core or "").strip().upper()
        core = inv.core_characteristic
        if not core:
            raise InvalidState(Msg("archetype_required"))
        if named != core:
            raise InvalidState(Msg("core_keep_changed", stat=named or "-", now=core))
        if inv.characteristics.get(core) is None:
            raise InvalidState(Msg("core_keep_empty", stat=core))
        self._write(inv, {"core_pending": 0})
        if inv.core_pending:
            creation_log.record(self.conn, inv, Msg("creation_log_kept", core=core, value=inv.characteristics[core]))

    def set_resources(self, actor_id: object, investigator_id: int, expect_rev: Optional[int] = None,
                      **values: object) -> Investigator:
        """Current HP / MP / SAN / Luck. Draft blanks follow the starting values. On a finished
        sheet blanks restore them. Only the campaign can change a participant's current values."""
        with self._editing(actor_id, investigator_id, expect_rev) as inv:
            changes = self._set_resources(inv, values)
            refuse_if_playing(self.conn, inv)
            if all(getattr(inv, k) == v for k, v in changes.items()):
                return inv
            self._carried_gain_refusal(inv, values)
            self._start_change(inv)
            self._write(inv, changes)
        return self.get(actor_id, inv.id)

    def _set_resources(self, inv: Investigator, values: Mapping[str, object]) -> Dict[str, object]:
        """Normalize the submitted fields to their stored values before comparing or writing."""
        d = inv.derived()
        limits = {
            "hp": ("HP", "hp_current", d.hp_max),
            "mp": ("MP", "mp_current", d.mp_max),
            "san": ("SAN", "san_current", d.san_max),
        }
        blank = {"hp": d.hp_max, "mp": d.mp_max,
                 "san": None if d.san_start is None
                 else max(0, min(d.san_start - inv.experience_san, d.san_max))}    # a package's Sanity
        changes: Dict[str, object] = {}
        for key, raw in values.items():
            if key == "luck":
                n = parse_int(raw, "Luck", generation.LUCK_MIN, generation.LUCK_MAX)
                if n is None:
                    raise ValidationError("Luck cannot be blank.")
                changes["luck"] = n
                continue
            if key not in limits:
                raise ValidationError(f"Unknown resource {key!r}.")
            label, column, maximum = limits[key]
            if maximum is None:
                if inv.status == STATUS_DRAFT and getattr(inv, column) is None and (raw is None or not str(raw).strip()):
                    continue
                raise InvalidState(f"Enter characteristics before tracking {label}.")
            if key == "mp" and inv.mp_current is not None:      # points above the maximum may be kept
                maximum = max(maximum, int(inv.mp_current))
            n = parse_int(raw, label, 0, maximum)
            if n is None and inv.status == STATUS_DRAFT:
                # on a draft a blank box keeps following the starting value (NULL: full HP and
                # MP, starting Sanity), so a later change of CON, SIZ or POW in creation moves it too
                changes[column] = None
                continue
            changes[column] = blank[key] if n is None else n
        return changes


def _clamp_resources_for(inv: Investigator, char_changes: Mapping[str, object]) -> Dict[str, object]:
    """Stored current HP/MP that would exceed the new maximum, lowered to it.

    ``char_changes`` may also carry "ruleset" and "low_pulp_hp" (they change the
    HP maximum). Returned changes are written in the same UPDATE (one transaction) as the
    characteristic edit. Rules:
    * NULL current values mean "at maximum" and are left NULL, so they keep
      following the derived maximum automatically;
    * values at or below the new maximum are untouched (raising a maximum
      never heals or restores MP);
    * 0 is a real value (never treated as missing) and stays 0.
    If a maximum becomes unknown (a draft characteristic cleared) nothing is
    changed; the model still caps on read once it is known again.
    """
    merged = dict(inv.characteristics)
    for key, column in CHAR_COLUMNS.items():
        if column in char_changes:
            merged[key] = char_changes[column]  # type: ignore[assignment]
    ruleset = str(char_changes.get("ruleset", inv.ruleset))
    low_pulp_hp = bool(char_changes.get("low_pulp_hp", inv.low_pulp_hp))
    d = compute_derived(merged, age=inv.age, cthulhu_mythos=inv.skills.get("cthulhu_mythos", 0),
                        ruleset=ruleset, low_pulp_hp=low_pulp_hp)
    out: Dict[str, object] = {}
    before = inv.derived().mp_max
    for column, current, maximum in (("hp_current", inv.hp_current, d.hp_max),
                                     ("mp_current", inv.mp_current, d.mp_max)):
        if column == "mp_current" and current is not None and before is not None and current > before:
            continue        # magic points above the maximum stay until spent (Keeper Rulebook p. 176)
        if current is not None and maximum is not None and current > maximum:
            out[column] = maximum
    return out
