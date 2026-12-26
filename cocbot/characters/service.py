"""InvestigatorService creates and edits investigators, switches rulesets and validates Finish.

Collection owns access and selection. Characteristics edits the numbers. Both use
this service's _write to apply sheet changes inside their transaction."""
from __future__ import annotations

import logging
import random
import sqlite3
import json                             # an age moved within the band is shown as moved
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace as _replace
from typing import Dict, List, Mapping, Optional, Tuple

from cocbot.characters import creation_log
from cocbot import event_kinds as ek, specializations as specs
from engine.storage.one_tx import one_tx
from cocbot.characters.models import CHAR_COLUMNS, STATUS_DRAFT, STATUS_READY, Investigator
from cocbot.db import repo_investigators as repo
from cocbot.db.repo_skill_defs import resolve_skill, skill_display_names
from engine.errors import InvalidState, ValidationError
from cocbot.characters.errors import AgeChangeAsks, Conflict, UnspentPoints
from engine.text.i18n import Msg, decode_msgs, encode_msgs
from cocbot.rulesets import PULP, default_ruleset, normalize
from cocbot.characters.sheet_log import log_sheet_change
from cocbot.characters.skill_bases import BASE_OF, skill_bases
from cocbot.specializations import drop_unused
from cocbot.characters.collection import MAX_LIVE_INVESTIGATORS, _clean_name, _clean_text
from cocbot.characters.characteristics import Characteristics, _clamp_resources_for, parse_int

NOTES_MAX = 1000

# Review notes about points left unspent: not kept with a finished hero (the finish confirmed them).
UNSPENT_NOTE_CODES = frozenset({"warn_occ_unspent", "warn_int_unspent", "warn_arch_unspent", "xp_warn_unspent"})
AGE_MIN, AGE_MAX = 1, 150
PULP_AGE_MIN, PULP_AGE_MAX = 15, 90   # docs/PULP.md 1.4 (book p. 23)
TALENTS_ALLOWED_RANGE = (0, 4)        # docs/PULP.md 1.20: 0, 1, 2 (default), 3 or 4 talents at creation
SKILL_MIN, SKILL_MAX = 0, 200  # sanity guard; 7e skills can exceed 99 via improvement

log = logging.getLogger(__name__)

# set only while /character import writes the sheet's own skill values (cocbot.export.import_draft),
# the one writer the new-skill gates let through on an imported draft: what a sheet brought in is kept, and
# Finish stops on what it must; every later route that sets a skill on that draft is gated as on any other draft
_SHEET_VALUES: ContextVar[bool] = ContextVar("sheet_values", default=False)


@contextmanager
def sheet_values():
    token = _SHEET_VALUES.set(True)
    try:
        yield
    finally:
        _SHEET_VALUES.reset(token)


DEFAULT_CREATION_TALENTS = 2          # investigators.creation_talents default (docs/PULP.md 1.8)


@dataclass(frozen=True)
class RulesetSwitch:
    """Result of ``InvestigatorService.switch_ruleset``: the hero and what the switch cleared, as codes:
    characteristics, luck, current_values, archetype, low_pulp_hp, talents_allowed, talents,
    archetype_points, occupation, ruleset_skills (only those that held something)."""
    investigator: Investigator
    cleared: Tuple[str, ...]


@dataclass(frozen=True)
class _SwitchPlan:
    """A ruleset switch computed but not written (``InvestigatorService._switch_plan``)."""
    ruleset: str
    changes: Dict[str, object]
    cleared: Tuple[str, ...]
    drop_occupation: bool


# Skills of a ruleset other than the bound one (a parameter): rows on them go with a switch.
_OTHER_RULESET_SKILLS = "SELECT key FROM skill_defs WHERE ruleset IS NOT NULL AND ruleset <> ?"


def _check_pulp_age(age: Optional[object]) -> None:
    """docs/PULP.md 1.4 (book p. 23): a Pulp hero's age, when given, is 15 to 90."""
    if age is not None and not PULP_AGE_MIN <= int(age) <= PULP_AGE_MAX:  # type: ignore[arg-type]
        raise ValidationError(Msg("pulp_age_range", lo=PULP_AGE_MIN, hi=PULP_AGE_MAX, age=age))


def _clean_ruleset(value: object) -> str:
    try:
        return normalize(value)
    except ValueError:
        from engine.text.i18n import Msg
        raise ValidationError(Msg("ruleset_invalid", value=str(value))) from None


def _skill_value(value: Optional[object], skill: object, names) -> Optional[int]:
    """A skill's value from a command or form (blank: None), as ``parse_int``; its refusals name the skill in the
    viewer's language (``skill``: its key, or its names by language for a specialization; ``names`` as for Msg)."""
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
            raise ValidationError(Msg("skill_value_whole", names, skill=skill, text=s)) from None
    if not SKILL_MIN <= n <= SKILL_MAX:
        raise ValidationError(Msg("skill_value_range", names, skill=skill, lo=SKILL_MIN, hi=SKILL_MAX, n=n))
    return n


def _age_after_numbers(inv: Investigator, changes: Dict[str, object]) -> None:
    """Characteristics written again: the Age step's record goes stale when the write changes numbers it
    was done for (cocbot.characters.age.after_new_numbers), so the step asks to be done again."""
    from cocbot.characters import age as age_rules
    new = {k: changes[col] for k, col in CHAR_COLUMNS.items() if col in changes}     # type: ignore[misc]
    stale = age_rules.after_new_numbers(inv, new)
    if stale is not None:
        changes["age_band"] = stale


def _refuse_blank_undo(inv: Investigator, rec) -> None:
    """An undo never writes into a characteristic that is blank now: refused, saying what to enter."""
    from cocbot.characters import age as age_rules
    blank = age_rules.blank_for_undo(inv, rec)
    if blank:
        raise InvalidState(Msg("ag_err_undo_blank", stats=", ".join(blank), age=rec.get("age", "?")))


def zero_stops(inv: Investigator) -> list:
    """What stops Finish however the sheet was made: CON 0 (dead, Keeper Rulebook p. 37) or a starting
    Sanity of 0 (permanently insane, p. 156; Pulp Cthulhu p. 74). Passed only by changing the numbers (ours: a Keeper
    who wants such a hero sets Sanity after the join, which marks it Permanent)."""
    out = []
    if inv.characteristics.get("CON") is not None and int(inv.characteristics["CON"]) <= 0:
        out.append(Msg("sw_p_con_zero"))
    if inv.is_complete and inv.san is not None and int(inv.san) <= 0:
        out.append(Msg("sw_p_san_zero", san=int(inv.san)))
    elif inv.is_complete and starting_sanity(inv) is not None and int(starting_sanity(inv)) <= 0:
        out.append(Msg("sw_p_san_zero", san=int(starting_sanity(inv))))     # the starting Sanity Finish
    from cocbot.pulp.psychic_points import stops          # psychic points need the talent (P p. 20)
    return out + stops(inv)                                                   # stores, whatever Sanity was typed


def starting_sanity(inv: Investigator) -> Optional[int]:
    """The starting Sanity Finish keeps: POW less what the experience package's Mythos takes; None
    without POW."""
    pow_ = inv.characteristics.get("POW")
    return None if pow_ is None else max(0, int(pow_) - int(inv.experience_san or 0))


class InvestigatorService(Characteristics):
    # --- create / edit ---------------------------------------------------------
    def create(self, actor_id: object, name: object, ruleset: Optional[object] = None, *,
               creation_campaign_id: Optional[int] = None, **bio: object) -> Investigator:
        """A new draft. ``creation_campaign_id``: the campaign it is made for, as /character create decided
        it (the command checks that the player may choose it); None: no campaign. A campaign that is not open (no
        such row, or archived) means no campaign (the one rule, cocbot.campaigns.creation)."""
        owner = str(actor_id)
        clean_name = _clean_name(name)
        clean_ruleset = _clean_ruleset(ruleset or default_ruleset())
        if repo.count_live(self.conn, owner) >= MAX_LIVE_INVESTIGATORS:
            raise Conflict(
                f"You already have {MAX_LIVE_INVESTIGATORS} investigators. Archive one before creating another."
            )
        if repo.name_taken(self.conn, owner, clean_name):
            raise Conflict(f"You already have an investigator named {clean_name!r}.")
        fields = {"name": clean_name, "status": STATUS_DRAFT, "creation_step": "characteristics",
                  "ruleset": clean_ruleset}
        if creation_campaign_id is not None:
            from cocbot.campaigns.creation import campaign_for_creation
            if campaign_for_creation(self.conn, int(creation_campaign_id)) is not None:
                fields["creation_campaign_id"] = int(creation_campaign_id)
        fields.update(self._clean_bio(bio, clean_ruleset))
        try:
            with one_tx(self.conn):
                new_id = repo.insert(self.conn, owner, fields)
        except sqlite3.IntegrityError:
            raise Conflict(f"You already have an investigator named {clean_name!r}.") from None
        return self.get(owner, new_id)

    def _clean_bio(self, bio: Mapping[str, object], ruleset: Optional[str] = None) -> Dict[str, object]:
        out: Dict[str, object] = {}
        for key, value in bio.items():
            if key == "age":
                out["age"] = parse_int(value, "Age", AGE_MIN, AGE_MAX)
                if ruleset == PULP:
                    _check_pulp_age(out["age"])
            elif key == "notes":
                out["notes"] = _clean_text(value, "Notes", NOTES_MAX)
            elif key in ("occupation", "pronouns", "residence", "birthplace"):
                out[key] = _clean_text(value, key.capitalize())
            else:
                raise ValidationError(f"Unknown field {key!r}.")
        return out

    def update_bio(self, actor_id: object, investigator_id: int, expect_rev: Optional[int] = None,
                   undo_age: bool = False, **fields: object) -> Investigator:
        """A draft's age moved out of the band its Age step applied is refused (AgeChangeAsks, saying
        what would be undone and done again) unless ``undo_age``: then the band's changes are undone with it."""
        with self._editing(actor_id, investigator_id, expect_rev) as inv:
            changes: Dict[str, object] = {}
            if "name" in fields:
                new_name = _clean_name(fields.pop("name"))
                if new_name.lower() != inv.name.lower() and repo.name_taken(
                    self.conn, inv.owner_user_id, new_name, exclude_id=inv.id
                ):
                    raise Conflict(f"You already have an investigator named {new_name!r}.")
                changes["name"] = new_name
            changes.update(self._clean_bio(fields, inv.ruleset))
            if all(getattr(inv, k) == v for k, v in changes.items()):
                return inv
            self._start_change(inv)
            from cocbot.characters import age as age_rules
            ask = age_rules.change_question(inv, changes["age"]) if "age" in changes else None
            if ask is not None:
                if not undo_age:
                    raise AgeChangeAsks(ask)
                _refuse_blank_undo(inv, age_rules.record(inv) or {})
                undo = age_rules.undo_changes(inv, age_rules.record(inv) or {})
                undo.update(_clamp_resources_for(inv, undo))
                changes.update(undo)
            else:
                rec = age_rules.record(inv)
                if "age" in changes and rec is not None and changes["age"] != rec.get("age"):
                    moved = {**rec, "age": changes["age"]}
                    if rec.get("state") == age_rules.SKIPPED:
                        band = age_rules.band_for(changes["age"])
                        moved["band"] = band.key if band else None
                    changes["age_band"] = json.dumps(moved)
            self._write(inv, changes, sync=ask is not None)
            if ask is not None:
                creation_log.moves(self.conn, inv, changes, Msg("creation_log_undo"), hp=True)
        return self.get(actor_id, inv.id)

    # --- the Age step (cocbot.characters.age) ---------------------------------------------------------
    def apply_age(self, actor_id: object, investigator_id: int, split: Optional[Mapping[str, object]] = None,
                  rng: Optional[random.Random] = None, expect_rev: Optional[int] = None) -> Investigator:
        """Apply the age band of a standard 7e draft once: the split the player chose (exactly the band's points,
        none below the floor), APP and the 15-19 EDU reduction, then the EDU checks and the 15-19 second Luck,
        rolled here. The record says what was done (Investigator.age_band). Applied again after the numbers were
        typed over, what is still as the earlier application left it is put back first (age.put_back); the split is
        judged on those numbers, and the campaign log says what was put back, then the moves from there."""
        from cocbot.characters import age as age_rules
        with self.writing(actor_id, investigator_id, expect_rev) as inv:
            self._age_draft(inv)
            s = age_rules.status(self.conn, inv)
            if s != age_rules.PENDING:
                raise InvalidState(Msg(f"ag_err_{s}"))
            band = age_rules.band_for(inv.age)
            base = age_rules.before_age(inv)
            if age_rules.room(band, base.characteristics) < band.take:
                raise InvalidState(Msg("ag_err_cannot", keys="/".join(band.split), floor=age_rules.FLOOR,
                                       need=band.take))
            parsed, errors = age_rules.parse_split(band, base.characteristics, dict(split or {}))
            if errors:
                raise ValidationError(Msg("ag_err_split", errors=errors))
            changes, rec = age_rules.apply_changes(inv, parsed, rng)
            after = {col: changes.get(col, inv.characteristics.get(k)) for k, col in CHAR_COLUMNS.items()}
            after["luck"] = changes.get("luck", inv.luck)
            changes = age_rules.with_hp(changes, inv.hp_current, _clamp_resources_for(inv, changes))
            self._write(inv, changes, sync=True)
            creation_log.moves(self.conn, base, after, age_rules.log_heading(rec), unchanged=not rec.get("restored"))
        return self.get(actor_id, inv.id)

    def skip_age(self, actor_id: object, investigator_id: int, expect_rev: Optional[int] = None) -> Investigator:
        """Record that a draft's hand-typed characteristics already include age (Review shows it as a note)."""
        from cocbot.characters import age as age_rules
        with self.writing(actor_id, investigator_id, expect_rev) as inv:
            self._age_draft(inv)
            s = age_rules.status(self.conn, inv)
            if s in (age_rules.APPLIED, age_rules.SKIPPED):
                raise InvalidState(Msg(f"ag_err_{s}"))
            if not age_rules.hand_typed(inv):
                raise InvalidState(Msg("ag_err_rolled"))
            self._write(inv, age_rules.skip_changes(inv))
            creation_log.record(self.conn, inv, Msg("creation_log_skip"))
        return self.get(actor_id, inv.id)

    def undo_age(self, actor_id: object, investigator_id: int, expect_rev: Optional[int] = None) -> Investigator:
        """Put back what the Age step did (an applied band's changes; a skip is only forgotten)."""
        from cocbot.characters import age as age_rules
        with self.writing(actor_id, investigator_id, expect_rev) as inv:
            self._age_draft(inv)
            rec = age_rules.record(inv)
            if rec is None:
                raise InvalidState(Msg("ag_err_nothing"))
            _refuse_blank_undo(inv, rec)
            changes = age_rules.undo_changes(inv, rec)
            creation_log.moves(self.conn, inv, changes, Msg("creation_log_undo"), hp=True)
            changes.update(_clamp_resources_for(inv, changes))
            self._write(inv, changes, sync=True)
        return self.get(actor_id, inv.id)

    @staticmethod
    def _age_draft(inv: Investigator) -> None:
        if inv.status != STATUS_DRAFT:
            raise InvalidState(Msg("not_draft"))
        if inv.is_pulp:
            raise InvalidState(Msg("ag_err_pulp"))
        if not inv.is_complete:
            raise InvalidState(Msg("enter_chars_first"))

    def preview_switch_ruleset(self, actor_id: object, investigator_id: int, ruleset: object) -> Tuple[str, ...]:
        """What ``switch_ruleset`` would clear, as the same codes, without writing anything. Same
        refusals (``ruleset_draft_only``, an unknown ruleset, ``pulp_age_range``); () for the ruleset the
        draft already has. The switch decides again when it runs."""
        _, plan = self._switch_plan(actor_id, investigator_id, ruleset)
        return plan.cleared if plan is not None else ()

    def _switch_plan(self, actor_id: object, investigator_id: int,
                     ruleset: object) -> Tuple[Investigator, Optional["_SwitchPlan"]]:
        """Read-only: the draft, and what a switch to ``ruleset`` changes and clears (None when it is
        already that ruleset). Raises the switch's refusals."""
        from cocbot.occupations import catalogue
        inv = self.get(actor_id, investigator_id, include_archived=False)
        if inv.status != STATUS_DRAFT:
            raise InvalidState(Msg("ruleset_draft_only"))
        new = _clean_ruleset(ruleset)
        if new == inv.ruleset:
            return inv, None
        if new == PULP:
            _check_pulp_age(inv.age)
        changes: Dict[str, object] = {"ruleset": new, "creation_step": "characteristics", "char_rolls": None,
                                      "age_band": None}       # the characteristics go, so does the step
        cleared: List[str] = []
        if any(v is not None for v in inv.characteristics.values()):
            changes.update({column: None for column in CHAR_COLUMNS.values()})
            cleared.append("characteristics")
        if inv.luck is not None:
            changes["luck"] = None
            cleared.append("luck")
        if any(v is not None for v in (inv.hp_current, inv.mp_current, inv.san_current)):
            changes.update({"hp_current": None, "mp_current": None, "san_current": None})
            cleared.append("current_values")
        if inv.archetype_key or inv.core_characteristic:
            changes.update({"archetype_key": None, "core_characteristic": None, "core_pending": 0})
            cleared.append("archetype")
        if inv.low_pulp_hp:
            changes["low_pulp_hp"] = 0
            cleared.append("low_pulp_hp")
        if inv.creation_talents != DEFAULT_CREATION_TALENTS:
            changes["creation_talents"] = DEFAULT_CREATION_TALENTS
            cleared.append("talents_allowed")
        conn = self.conn
        if conn.execute("SELECT 1 FROM investigator_talents WHERE investigator_id=? LIMIT 1", (inv.id,)).fetchone():
            cleared.append("talents")
        if conn.execute("SELECT 1 FROM investigator_skill_points WHERE investigator_id=? AND archetype_points > 0 "
                        "LIMIT 1", (inv.id,)).fetchone():
            cleared.append("archetype_points")
        drop_occupation = False
        if inv.occupation_id:
            occ = catalogue.get(conn, inv.occupation_id)
            if occ is None or catalogue.find(conn, inv.owner_user_id, str(occ.id), ruleset=new) is None:
                drop_occupation = True
                changes.update({"occupation_id": None, "skill_point_stat": None})
                if occ is not None and inv.occupation == occ.name_en[:100]:
                    changes["occupation"] = None      # the name set_occupation wrote
                cleared.append("occupation")
        # rows on skills the new ruleset lacks (picks and points are gone already when the occupation goes)
        tables = (("investigator_skills",) if drop_occupation else
                  ("investigator_occupation_picks", "investigator_skill_points", "investigator_skills"))
        if any(conn.execute(f"SELECT 1 FROM {t} WHERE investigator_id=? AND skill_key IN ({_OTHER_RULESET_SKILLS}) "
                            f"LIMIT 1", (inv.id, new)).fetchone() for t in tables):
            cleared.append("ruleset_skills")
        return inv, _SwitchPlan(new, changes, tuple(cleared), drop_occupation)

    def switch_ruleset(self, actor_id: object, investigator_id: int, ruleset: object,
                       expect_rev: Optional[int] = None) -> "RulesetSwitch":
        """Switch a draft between standard 7e and Pulp, clearing everything that depends on the
        ruleset: characteristics, Luck and stored current values (rolled on the other
        dice), archetype and core, talents (with their starting-skill rows), archetype points, the
        low-pulp flag, the creation talents setting, the occupation with its picks and points when
        the new ruleset does not offer it, and picks, points and hand-entered values on skills the
        new ruleset does not have. Switching to the ruleset the draft already has changes nothing.
        A switch to Pulp is refused while the age is outside 15-90 (docs/PULP.md 1.4).
        ``preview_switch_ruleset`` gives the same codes without writing (the same plan)."""
        conn = self.conn
        with self.write_attempt(actor_id, investigator_id, expect_rev) as (_, tx):
            inv, plan = self._switch_plan(actor_id, investigator_id, ruleset)
            if plan is None:
                tx.discard()
                return RulesetSwitch(inv, ())
            try:
                conn.execute("DELETE FROM investigator_talents WHERE investigator_id=?", (inv.id,))
                conn.execute("UPDATE investigator_skill_points SET archetype_points=0 WHERE investigator_id=? "
                             "AND archetype_points > 0", (inv.id,))
                if plan.drop_occupation:
                    conn.execute("DELETE FROM investigator_occupation_picks WHERE investigator_id=?", (inv.id,))
                    conn.execute("DELETE FROM investigator_skill_points WHERE investigator_id=?", (inv.id,))
                    conn.execute("DELETE FROM investigator_quick_values WHERE investigator_id=?", (inv.id,))
                for table in ("investigator_occupation_picks", "investigator_skill_points", "investigator_skills"):
                    conn.execute(f"DELETE FROM {table} WHERE investigator_id=? AND skill_key IN ({_OTHER_RULESET_SKILLS})",
                                 (inv.id, plan.ruleset))
                conn.execute("DELETE FROM investigator_skill_points WHERE investigator_id=? AND occupation_points=0 "
                             "AND interest_points=0 AND archetype_points=0 AND package_points=0", (inv.id,))
                self._write(inv, plan.changes, sync=True)
                drop_unused(conn)                        # specializations whose last points went
            except sqlite3.IntegrityError as e:
                raise ValidationError(f"Rejected by the database: {e}") from None
        return RulesetSwitch(self.get(actor_id, inv.id), plan.cleared)

    def set_talents_allowed(self, actor_id: object, investigator_id: int, allowed: object,
                            expect_rev: Optional[int] = None) -> Investigator:
        """Number of pulp talents this hero takes at creation, 0-4 (default 2; docs/PULP.md 1.8,
        1.20). Pulp drafts only. Used by ``PulpService.set_creation_talents`` and ``finalize``."""
        with self.writing(actor_id, investigator_id, expect_rev) as inv:
            if not inv.is_pulp:
                raise InvalidState(Msg("pulp_only"))
            if inv.status != STATUS_DRAFT:
                raise InvalidState(Msg("not_draft"))
            lo, hi = TALENTS_ALLOWED_RANGE
            try:
                if isinstance(allowed, bool):
                    raise ValueError(allowed)
                n = int(str(allowed).strip())
            except ValueError:
                n = None
            if n is None or not lo <= n <= hi:
                raise ValidationError(Msg("talents_allowed_range", lo=lo, hi=hi))
            self._write(inv, {"creation_talents": n})
        return self.get(actor_id, inv.id)

    def set_low_pulp_hp(self, actor_id: object, investigator_id: int, enabled: bool,
                        expect_rev: Optional[int] = None) -> Investigator:
        """Per-hero optional rule: hit points (CON+SIZ)/10 instead of /5 (docs/PULP.md 1.19). Pulp
        drafts only: on a finished hero it is the Keeper's call, not a player switch."""
        with self.writing(actor_id, investigator_id, expect_rev) as inv:
            if not inv.is_pulp:
                raise InvalidState(Msg("low_pulp_pulp_only"))
            if inv.status != STATUS_DRAFT:
                raise InvalidState(Msg("not_draft"))
            from cocbot.campaigns.creation import creation_rules, low_hp_in_force
            if low_hp_in_force(self.conn, inv) is not None:     # its campaign decides it at Finish
                raise InvalidState(Msg("fx13p_low_hp_decided", campaign=creation_rules(self.conn, inv).campaign.name))
            changes: Dict[str, object] = {"low_pulp_hp": 1 if enabled else 0}
            changes.update(_clamp_resources_for(inv, changes))
            self._write(inv, changes)
        return self.get(actor_id, inv.id)

    def set_skill(self, actor_id: object, investigator_id: int, skill: str, value: object,
                  expect_rev: Optional[int] = None, base: object = None) -> Investigator:
        """Set a trained skill value. ``value`` blank/None removes it (back to base).

        A specialization may be written "<family> (<label>)" in either language: one not defined yet is
        defined for this hero in the same transaction. A family that requires a name (Language, Pilot,
        Lore) is never raised above its base (or above a value it already holds from before specializations,
        which may be lowered or cleared): the player names the specialization (docs/PULP.md). ``base``: the base of a
        new Fighting, Firearms or custom skill ("Custom skill (Etiquette)") defined here.

        "Language (Own) (English)" names the investigator's own language (stored per investigator, also during
        creation); with a value it also sets Language (Own), without one it changes only the name."""
        with self._editing(actor_id, investigator_id, expect_rev) as inv:
            own = specs.own_language_label(self.conn, skill)
            name_only = own is not None and (value is None or str(value).strip() == "")
            if own is not None:
                twins = specs.own_language_twins(self.conn, _replace(inv, own_language=own), [
                    *inv.skills, *(r[0] for r in self.conn.execute(
                        "SELECT skill_key FROM investigator_skill_points WHERE investigator_id=? UNION SELECT "
                        "skill_key FROM investigator_occupation_picks WHERE investigator_id=?", (inv.id, inv.id)))])
                if twins:       # the own language is not also a foreign one
                    raise ValidationError(specs.own_twin_msg(self.conn, _replace(inv, own_language=own), twins[0], True))
                if name_only:
                    if own == inv.own_language:
                        return inv
                    self._start_change(inv)
                    self._write(inv, {"own_language": own})
                skill = specs.OWN_LANGUAGE
            if not name_only:
                self._set_skill(inv, actor_id, skill, value, specs, base, own)
                if not self.sheet_changed:
                    return inv
        done = self.get(actor_id, inv.id)
        return done if name_only else self._follow(actor_id, inv, done)

    def _restricted_raise(self, why: Msg) -> None:
        """The authorized Keeper writer reports this same reason in the post instead."""
        raise ValidationError(Msg("fx17a2_refused", why=why))

    def _set_skill(self, inv: Investigator, actor_id: object, skill: str, value: object, specs,
                   base: object = None, own: Optional[str] = None) -> None:
        # A refusal names the skill in the viewer's language, not in the language it was typed in (sd.display_name):
        # the English names here, the others when the message is shown; a specialization by spec_name. The
        # value's own refusals too (_skill_value).
        sd = resolve_skill(skill, conn=self.conn)
        if sd is None:
            parsed = specs.parse_name(self.conn, skill)
            if parsed is None:
                raise ValidationError(Msg("b2_unknown_skill", text=str(skill).strip()))
            if _skill_value(value, specs.display_names(self.conn, *parsed), {}) is None:
                raise ValidationError(Msg("skill_clear_unknown", text=skill))      # nothing to define it for
            sd = resolve_skill(specs.ensure(self.conn, *parsed, base), conn=self.conn)
        if specs.own_language_twins(self.conn, inv, [sd.key]) and not (value is None or str(value).strip() == ""):
            raise ValidationError(specs.own_twin_msg(self.conn, inv, sd.key))      # one language, one score
        names = skill_display_names(self.conn, [sd.key])
        spec = specs.carried(self.conn, [sd.key])
        shown = specs.display_names(self.conn, spec[0][1], spec[0][2]) if spec else sd.key
        n = _skill_value(value, shown, names)
        if n is not None:
            from cocbot.occupations.choices import skill_offered
            if not skill_offered(self.conn, inv.ruleset, sd.key):     # Pulp-only skills (docs/PULP.md 1.16)
                raise ValidationError(Msg("skill_not_in_ruleset", names, skill=shown))
            # a value already there (from before specializations) may be lowered; only raising it is refused
            ceiling = max(skill_bases(self.conn, inv).get(sd.key) or 0, inv.skills.get(sd.key) or 0)
            if specs.needs_name(sd.key) and n > ceiling:
                from cocbot.occupations.rules import name_first
                raise ValidationError(name_first(sd.key, names))
            # Drafts count points above base. Finished sheets compare with the actual stored value, even a zero.
            draft = inv.status == STATUS_DRAFT
            importing = draft and inv.imported_sheet and _SHEET_VALUES.get()
            if not importing and n > (ceiling if draft else (inv.skills.get(sd.key) or 0)):
                from cocbot.occupations.choices import gate_refusal
                why = gate_refusal(self.conn, inv, sd.key, names)
                if why is not None:
                    if draft:
                        raise ValidationError(why)
                    self._restricted_raise(why)
        if inv.status == STATUS_DRAFT and inv.occupation_id:
            # Occupation-based creation: every skill value must come from points, so
            # hand-entered values would bypass the rules. Progression edits resume
            # once the investigator is finished.
            raise InvalidState(Msg("set_skill_during_creation", names, skill=shown))
        rename = own is not None and own != inv.own_language
        if not rename and inv.skills.get(sd.key) == n:
            return
        if sd.key == "cthulhu_mythos" and n is not None and n > 99:
            raise ValidationError(Msg("skill_mythos_max", names, skill=sd.key))
        self._start_change(inv)
        if rename:
            repo.update(self.conn, inv.id, {"own_language": own})
        log_sheet_change(self.conn, inv.id, inv.status, actor_id, ek.SHEET_SKILL, sd.key, inv.skills.get(sd.key), n)
        if n is None:
            repo.remove_skill(self.conn, inv.id, sd.key)
        else:
            # on a draft the value is hand-entered, so the creation writers treat it as such (reconcile)
            repo.set_skill(self.conn, inv.id, sd.key, n, source="manual" if inv.status == STATUS_DRAFT else None)
        if sd.key == "cthulhu_mythos":
            # Maximum SAN = 99 - Cthulhu Mythos: a stored current SAN above the
            # new maximum is lowered to it (the implicit value is capped in the model).
            san_max = 99 - (n or 0)
            if inv.san_current is not None and inv.san_current > san_max:
                repo.update(self.conn, inv.id, {"san_current": san_max})
        specs.drop_unused(self.conn)          # a specialization whose last value went

    def _carried_gain_refusal(self, inv: Investigator, values: Mapping[str, object]) -> None:
        """No Sanity gain while a carried Permanently insane mark holds (sanity_day.gain_refusal, which
        reads the carried marks for an investigator in no campaign); a blank SAN box is a gain too when it raises it."""
        if "san" not in values or inv.status == STATUS_DRAFT:
            return
        raw = values["san"]
        d = inv.derived()
        try:
            new = parse_int(raw, "SAN", 0, d.san_max) if d.san_max is not None else None
        except ValidationError:
            return                              # the writer refuses it in its own words
        if new is None:
            new = None if d.san_start is None else max(0, min(d.san_start - inv.experience_san, d.san_max))
        if new is None or (inv.san is not None and int(new) <= int(inv.san)):
            return
        from cocbot.campaigns.sanity_day import gain_refusal
        why = gain_refusal(self.conn, None, inv.id, inv.name)
        if why is not None:
            raise InvalidState(why)

    def finalize(self, actor_id: object, investigator_id: int, confirm_unspent: bool = False,
                 talents_allowed: Optional[int] = None,
                 expect_unspent: Optional[Tuple[int, ...]] = None,
                 expect_rev: Optional[int] = None) -> Investigator:
        """Finish creation. A Pulp hero with an occupation also needs an archetype and a core
        characteristic that is not pending (rolled, entered or kept as the core), passes the talent checks
        and confirms unspent archetype points too. Every Pulp draft follows its campaign's exact talent count.
        Only without a binding campaign can ``talents_allowed`` override the hero's own setting
        (docs/PULP.md 1.2, 1.3, 1.8, 1.13). ``expect_unspent``: the unspent points a confirmation showed
        (occupation, interest, and archetype for a Pulp hero); when they are no longer those, nothing is
        saved (ChoicesChanged) and the confirmation is shown again. ``expect_rev``: the revision the screen
        was drawn from, compared first (StaleScreen)."""
        with self.write_attempt(actor_id, investigator_id, expect_rev) as (inv, tx):
            if inv.status == STATUS_READY:
                self.finish_copy = None
                tx.discard()
                return inv
            self._finalize(inv, confirm_unspent, talents_allowed, expect_unspent)
        done = self.get(actor_id, inv.id)
        # the hero as created, kept among the archived ones. Only when this call finished it (a ready
        # hero never becomes a draft again, so once per investigator); a failure leaves the finish standing.
        self.finish_copy = None
        if inv.status == STATUS_DRAFT and done.status == STATUS_READY:
            try:
                self.finish_copy = self._save_created_copy(done)
            except Exception:
                log.exception("Could not save the as-created copy of investigator %s", done.id)
                self.finish_copy = False
        return done

    def _finalize(self, inv: Investigator, confirm_unspent: bool, talents_allowed: Optional[int],
                  expect_unspent: Optional[Tuple[int, ...]]) -> None:
        if not inv.is_complete:
            raise InvalidState("Still missing: " + ", ".join(inv.missing_characteristics) + ".")
        zero = zero_stops(inv)             # a hero who would start dead or permanently insane
        if zero:
            raise InvalidState(Msg("not_finished", errors=zero))
        # the current values as numbers from now on (an empty one would follow later changes of the characteristics)
        from cocbot.campaigns.creation import hp_in_force, low_hp_in_force       # the campaign's hit points rule
        low = low_hp_in_force(self.conn, inv)
        inv = hp_in_force(self.conn, inv)                           # as the sheet and PDF show it
        talents: Dict[str, object] = {"hp_current": inv.hp, "mp_current": inv.mp, "san_current": inv.san,
                                      "luck_starting": inv.luck}      # kept apart from later changes
        from cocbot.characters import experience
        talents["believer"] = int(experience.belief_at_finish(self.conn, inv))
        if starting_sanity(inv) is not None:                    # starting Sanity too (migration 127)
            talents["san_starting"] = starting_sanity(inv)
        if low is not None:
            talents["low_pulp_hp"] = 1 if low else 0
        if inv.is_pulp:      # the number of talents in force is kept as the hero's own setting
            from cocbot.campaigns.creation import creation_talent_problems, talents_in_force
            n = talents_in_force(self.conn, inv, talents_allowed)
            if n != inv.creation_talents:
                talents["creation_talents"] = n
            # Basic sheets and imports may skip the full review, but never a campaign's exact count.
            if inv.imported_sheet or not inv.occupation_id:
                errors, _ = creation_talent_problems(self.conn, inv, n, full_review=False)
                if errors:
                    raise InvalidState(Msg("not_finished", errors=errors))
        if inv.imported_sheet:     # an imported sheet finishes with its warnings, once confirmed
            from cocbot.export.sheet_import import finish_imported
            return finish_imported(self, inv, talents, confirm_unspent, expect_unspent)
        if not inv.occupation_id and inv.experience_package:
            # a basic sheet skips the creation checks, but not its experience package's age, which may
            # have changed since the package was taken (the occupation's checks include it)
            from cocbot.characters import experience
            p = experience.package(inv.experience_package)
            age = experience.age_problem(inv, p) if p is not None else None
            if age is not None:
                raise InvalidState(Msg("not_finished", errors=[age]))
        if inv.occupation_id:
            # Occupation-based creation: the full skill-point rules must pass.
            from cocbot.occupations.service import CreationService, UnspentPulpPoints
            check = CreationService(self.conn).check_for(inv, talents_allowed)
            if not check.ok:
                raise InvalidState(Msg("not_finished", errors=list(check.errors)))
            occ_left, int_left = check.unspent
            now = (occ_left, int_left, check.archetype_unspent) if inv.is_pulp else (occ_left, int_left)
            if check.package_budget is not None:          # the experience package's points too
                now = (*now, check.package_unspent)
            if confirm_unspent and expect_unspent is not None and tuple(expect_unspent) != now:
                from cocbot.occupations.choices import ChoicesChanged
                raise ChoicesChanged(Msg("finish_stale"))
            if inv.is_pulp and (occ_left or int_left or check.archetype_unspent) and not confirm_unspent:
                raise UnspentPulpPoints(occ_left, int_left, check.archetype_unspent)
            if (occ_left or int_left or check.package_unspent) and not confirm_unspent:
                raise UnspentPoints(occ_left, int_left)
            # The Review notes travel with the finished hero, for the Keeper (unspent points are not kept:
            # finishing with them was confirmed just now).
            notes = [w for w in check.warnings if getattr(w, "code", None) not in UNSPENT_NOTE_CODES]
            # the ruleset note is kept in a wording that names no control only a draft has
            notes = [Msg("ha_note_ruleset", **w.params) if getattr(w, "code", None) == "ha_warn_ruleset" else w
                     for w in notes]
            creation_log.record(self.conn, inv, Msg("creation_log_finish"), *check.warnings)
            if inv.quick_skills and check.quick is None:
                talents = {**talents, "quick_skills": 0}
            notes = decode_msgs(inv.creation_notes) + notes
            return self._write(inv, {"status": STATUS_READY, "creation_step": None, "creation_validated": 1,
                                     "creation_notes": encode_msgs(notes), **talents})
        creation_log.record(self.conn, inv, Msg("creation_log_finish"))
        return self._write(inv, {"status": STATUS_READY, "creation_step": None, **talents})

    # --- internals -----------------------------------------------------------------
    def _write(self, inv: Investigator, changes: Mapping[str, object], sync: bool = False, *, actor=None) -> None:
        """The rest of a writer's transaction (``writing`` has compared and raised the revision): the
        investigator's columns and, with ``sync``, the draft skills that follow characteristics."""
        try:
            from cocbot.campaigns.hits import sheet_update
            self.hp_receipt = sheet_update(self.conn, inv, changes, actor or inv.owner_user_id,
                                           getattr(self, "hp_reason", None))
            if sync and inv.status == STATUS_DRAFT:
                self._sync_draft_skills(inv, changes)
        except sqlite3.IntegrityError as e:
            raise ValidationError(f"Rejected by the database: {e}") from None

    def _sync_draft_skills(self, before: Investigator, changes: Mapping[str, object]) -> None:
        from cocbot.occupations.choices import load_manual_values, sync_allocated_skills  # imports this service
        # As in allocation, a typed copy of the base carries no training. Compare
        # against the old sheet so a distinct manual total stays for Review.
        affected = [skill for char, skill in BASE_OF.items() if skill in before.skills
                    and CHAR_COLUMNS[char] in changes and changes[CHAR_COLUMNS[char]] != before.characteristics.get(char)]
        if affected:
            manual = load_manual_values(self.conn, before.id)
            bases = skill_bases(self.conn, before)
            for skill in affected:
                if skill in manual and manual[skill] == bases[skill]:
                    repo.remove_skill(self.conn, before.id, skill)
        if before.occupation_id or "ruleset" in changes:  # a switch also drops talent starting values
            sync_allocated_skills(self.conn, repo.get(self.conn, before.id))
