"""Investigator collection service: the single place that enforces ownership.

Every public method takes the *acting* Discord user ID and refuses to touch an
investigator that user does not own. "Not found" and "not yours" produce the
same error so one user cannot probe another's collection.

The service is Discord-agnostic; IDs are plain strings. Each mutating method
commits its own transaction.
"""
from __future__ import annotations

import logging
import random
import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Dict, Iterator, List, Mapping, Optional, Tuple

from cocbot.characters.models import (
    CHAR_COLUMNS,
    STATUS_ARCHIVED,
    STATUS_DRAFT,
    STATUS_READY,
    Investigator,
)
from cocbot.db import repo_investigators as repo
from cocbot.db.repo_skill_defs import resolve_skill, skill_display_names
from cocbot.i18n import Msg
from cocbot.mechanics import generation
from cocbot.mechanics.derived import CHARACTERISTICS, compute_derived
from cocbot.rulesets import PULP, default_ruleset, normalize

MAX_LIVE_INVESTIGATORS = 25   # Discord select menus hold at most 25 options
NAME_MAX = 64
TEXT_MAX = 100
NOTES_MAX = 1000
# Review notes about points left unspent: not kept with a finished hero (the finish confirmed them).
UNSPENT_NOTE_CODES = frozenset({"warn_occ_unspent", "warn_int_unspent", "warn_arch_unspent", "xp_warn_unspent"})
AGE_MIN, AGE_MAX = 1, 150
PULP_AGE_MIN, PULP_AGE_MAX = 15, 90   # docs/PULP.md 1.4 (book p. 23)
TALENTS_ALLOWED_RANGE = (0, 4)        # docs/PULP.md 1.20: 0, 1, 2 (default), 3 or 4 talents at creation
SKILL_MIN, SKILL_MAX = 0, 200  # sanity guard; 7e skills can exceed 99 via improvement

GLOBAL_SCOPE = "global"
AS_CREATED_SUFFIX = " (as created)"   # the copy saved at Finish
COPY_SUFFIX = " (copy)"               # /character copy's default name

log = logging.getLogger(__name__)


# --- errors ------------------------------------------------------------------

class CharacterError(Exception):
    """Base class. ``str(err)`` is safe to show to the user."""


class NotFound(CharacterError):
    pass


class ValidationError(CharacterError):
    pass


class Conflict(CharacterError):
    pass


class InvalidState(CharacterError):
    pass


class AgeChangeAsks(InvalidState):
    """A draft's age change that would undo its applied age band; the message says what, and asks."""


class StaleScreen(Exception):
    """A screen's write was refused because the investigator changed after the screen was drawn (another
    panel or command wrote in between): the revision the screen carried (``expected``) is not the stored
    one (``current``). Nothing was written. Not a CharacterError on purpose: the screens' ordinary error
    handling would show it as text, and a stale screen is redrawn instead (docs/PULP.md "Out-of-date
    screens")."""

    def __init__(self, investigator_id: int, expected: int, current: int) -> None:
        super().__init__(f"investigator {investigator_id}: screen drawn at revision {expected}, now {current}")
        self.investigator_id, self.expected, self.current = investigator_id, expected, current


def touch(conn: sqlite3.Connection, investigator_id: int, expect: Optional[int] = None, *,
          write: bool = True) -> None:
    """The one place that decides whether a write to one investigator's own rows may go ahead.

    Adds one to ``investigators.rev`` in a single UPDATE (with ``AND rev = expect`` when ``expect`` is
    given). Writers compare first after reading whose investigator it is (InvestigatorService.writing).
    Sheet edits compare under the write lock and increment only for a change (see _editing).
    The comparison and the write that follows are one transaction. When
    ``expect`` is given and the stored revision is another one, the transaction is rolled back and
    StaleScreen is raised; ``expect`` None (a command typed fresh, or play) always goes ahead. An
    investigator that does not exist is NotFound.

    ``write=False`` is the same decision read-only (``check_current``): nothing is written and nothing
    is rolled back; a screen's callback that checks the investigator's state itself before it calls a
    writer compares first through it, so the player hears that the screen is out of date before any
    other refusal."""
    iid = int(investigator_id)
    if write:
        if expect is None:
            cur = conn.execute("UPDATE investigators SET rev = rev + 1 WHERE investigator_id = ?", (iid,))
        else:
            cur = conn.execute("UPDATE investigators SET rev = rev + 1 WHERE investigator_id = ? AND rev = ?",
                               (iid, int(expect)))
        if cur.rowcount == 1:
            return
    row = conn.execute("SELECT rev FROM investigators WHERE investigator_id = ?", (iid,)).fetchone()
    if not write and row is not None and (expect is None or int(row[0]) == int(expect)):
        return
    if write:
        conn.rollback()
    if row is None or expect is None:
        raise NotFound("Investigator not found in your collection.")
    raise StaleScreen(iid, int(expect), int(row[0]))


def playing_campaign(conn: sqlite3.Connection, investigator_id: Optional[int]) -> Optional[str]:
    """The name of the active campaign the investigator is an active participant of (the most recently joined or
    changed one), or None. While it plays, its HP, MP, Sanity and Luck change only through that campaign's
    channels (docs/CAMPAIGNS.md)."""
    if investigator_id is None:
        return None
    r = conn.execute(
        "SELECT c.name FROM campaign_investigators ci JOIN campaigns c ON c.campaign_id = ci.campaign_id "
        "WHERE ci.investigator_id=? AND ci.status='active' AND c.status='active' "
        "ORDER BY ci.updated_at DESC LIMIT 1", (int(investigator_id),)).fetchone()
    return None if r is None else str(r[0])


# set only while /character import writes the sheet's own skill values (cocbot.export.sheet_import),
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


def refuse_if_playing(conn: sqlite3.Connection, inv: Investigator) -> None:
    """InvalidState (use the campaign's channel) when ``inv`` plays in an active campaign: for the writers of its
    HP, MP, Sanity and Luck that are not the campaign's own."""
    name = playing_campaign(conn, inv.id)
    if name is not None:
        from cocbot.i18n import Msg
        raise InvalidState(Msg("un_use_campaign", name=inv.name, campaign=name))


def check_current(conn: sqlite3.Connection, investigator_id: int, expect: Optional[int]) -> None:
    """The read-only entry point of ``touch`` (the same decision, nothing written): StaleScreen when a
    revision is given and the stored one is another. No revision: nothing to compare."""
    if expect is not None:
        touch(conn, investigator_id, expect, write=False)


class UnspentPoints(InvalidState):
    """Finishing would forfeit points; the player must confirm explicitly."""

    def __init__(self, occupation: int, interest: int) -> None:
        from cocbot.i18n import Msg
        self.occupation, self.interest = occupation, interest
        super().__init__(Msg("unspent_points", occ=occupation, int=interest))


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
        from cocbot.i18n import Msg
        raise ValidationError(Msg("pulp_age_range", lo=PULP_AGE_MIN, hi=PULP_AGE_MAX, age=age))


# --- scopes ------------------------------------------------------------------

def guild_scope(guild_id: Optional[object]) -> str:
    return f"guild:{guild_id}" if guild_id else GLOBAL_SCOPE


def resolution_scopes(guild_id: Optional[object]) -> List[str]:
    """Most specific first. Campaign scopes slot in ahead of the guild later."""
    return [guild_scope(guild_id), GLOBAL_SCOPE] if guild_id else [GLOBAL_SCOPE]


# --- validation helpers ------------------------------------------------------

def _clean_text(value: Optional[object], field: str, max_len: int = TEXT_MAX) -> Optional[str]:
    if value is None:
        return None
    s = " ".join(str(value).split())  # collapse whitespace/newlines
    if not s:
        return None
    if len(s) > max_len:
        raise ValidationError(f"{field} must be at most {max_len} characters.")
    return s


def _clean_ruleset(value: object) -> str:
    try:
        return normalize(value)
    except ValueError:
        from cocbot.i18n import Msg
        raise ValidationError(Msg("ruleset_invalid", value=str(value))) from None


def _clean_name(value: Optional[object]) -> str:
    name = _clean_text(value, "Name", NAME_MAX)
    if not name:
        raise ValidationError("Name cannot be empty.")
    if name.isdigit():
        raise ValidationError("Name cannot be only digits (digits are used to refer to investigator IDs).")
    return name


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


def _skill_value(value: Optional[object], skill: object, names) -> Optional[int]:
    """A skill's value from a command or form (blank: None), as ``parse_int``; its refusals name the skill in the
    viewer's language (``skill``: its key, or its names by language for a specialization; ``names`` as for Msg)."""
    from cocbot.i18n import Msg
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
    from cocbot.i18n import Msg
    blank = age_rules.blank_for_undo(inv, rec)
    if blank:
        raise InvalidState(Msg("ag_err_undo_blank", stats=", ".join(blank), age=rec.get("age", "?")))


def zero_stops(inv: Investigator) -> list:
    """What stops Finish however the sheet was made: CON 0 (dead, Keeper Rulebook p. 37) or a starting
    Sanity of 0 (permanently insane, p. 156; Pulp Cthulhu p. 74). Passed only by changing the numbers (ours: a Keeper
    who wants such a hero sets Sanity after the join, which marks it Permanent)."""
    from cocbot.i18n import Msg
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


class InvestigatorService:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        # set by finalize: the as-created copy it saved, False when saving it failed, None otherwise
        self.finish_copy: object = None
        # what followed the last set_characteristics / set_skill in a campaign (a
        # keeper_sheet.SheetFollow), None otherwise
        self.sheet_follow: object = None
        self.sheet_changed = False

    # --- reads -----------------------------------------------------------
    def get(self, actor_id: object, investigator_id: int, include_archived: bool = True) -> Investigator:
        too_big = not -2 ** 63 <= int(investigator_id) < 2 ** 63     # sqlite cannot hold it: not found
        inv = None if too_big else repo.get(self.conn, int(investigator_id))
        if inv is None or inv.owner_user_id != str(actor_id):
            raise NotFound("Investigator not found in your collection.")
        if inv.is_archived and not include_archived:
            raise NotFound("That investigator is archived.")
        return inv

    def list(self, actor_id: object, include_archived: bool = False) -> List[Investigator]:
        return repo.list_for_owner(self.conn, str(actor_id), include_archived)

    def find(self, actor_id: object, ref: object, include_archived: bool = False) -> Investigator:
        """Look up by ID (digits, e.g. from autocomplete) or by case-insensitive name."""
        s = str(ref).strip().lstrip("#")
        if s.isdigit():
            return self.get(actor_id, int(s), include_archived=include_archived)
        matches = [i for i in self.list(actor_id, include_archived) if i.name.lower() == s.lower()]
        if not matches:
            from cocbot.i18n import Msg
            raise NotFound(Msg("un_no_investigator_named", name=s[:80]))
        # live investigators first (names are unique among live ones)
        matches.sort(key=lambda i: i.is_archived)
        return matches[0]

    def active_with_scope(
        self, actor_id: object, guild_id: Optional[object] = None
    ) -> Tuple[Optional[Investigator], Optional[str]]:
        """The investigator /check uses here, and the scope that provided it.

        A server-specific selection (``guild:<id>``) always wins over the
        global default; the default only applies where no server selection exists.
        """
        scopes = resolution_scopes(guild_id)
        ids = repo.active_ids(self.conn, str(actor_id), scopes)
        for scope in scopes:
            if scope in ids:
                inv = repo.get(self.conn, ids[scope])
                # triggers keep this consistent, but never trust it blindly
                if inv and inv.owner_user_id == str(actor_id) and not inv.is_archived:
                    return inv, scope
        return None, None

    def active(self, actor_id: object, guild_id: Optional[object] = None) -> Optional[Investigator]:
        return self.active_with_scope(actor_id, guild_id)[0]

    def selections(self, actor_id: object, guild_id: Optional[object] = None) -> Dict[str, Optional[Investigator]]:
        """Both layers for display: {'server': ..., 'default': ...} (server only in a guild)."""
        out: Dict[str, Optional[Investigator]] = {}
        ids = repo.active_ids(self.conn, str(actor_id), resolution_scopes(guild_id))
        for label, scope in (("server", guild_scope(guild_id) if guild_id else None), ("default", GLOBAL_SCOPE)):
            if scope is None:
                continue
            inv = repo.get(self.conn, ids[scope]) if scope in ids else None
            out[label] = inv if inv and inv.owner_user_id == str(actor_id) and not inv.is_archived else None
        return out

    def active_scopes(self, actor_id: object, investigator_id: int) -> List[str]:
        return repo.active_scopes_for(self.conn, str(actor_id), investigator_id)

    # --- the start of every writer ------------------------------------------------
    def check_current(self, actor_id: object, investigator_id: int, expect_rev: Optional[int]) -> None:
        """Whose investigator it is, then the revision compared read-only (``check_current``): for a writer
        that checks before the transaction that touches opens (and the comparison is made again there)."""
        self.get(actor_id, investigator_id)
        check_current(self.conn, investigator_id, expect_rev)

    @contextmanager
    def writing(self, actor_id: object, investigator_id: int, expect_rev: Optional[int] = None,
                include_archived: bool = False) -> Iterator[Investigator]:
        """The first statement of every writer (docs/PULP.md "Out-of-date screens"): whose investigator it is
        (ownership only), then the revision (``touch``), before any check of its present state, so an
        out-of-date screen is told so before anything else. Whatever is refused inside rolls the revision
        back with everything else; the body commits what it writes."""
        inv = self.get(actor_id, investigator_id)
        touch(self.conn, inv.id, expect_rev)
        try:
            if inv.is_archived and not include_archived:
                raise NotFound("That investigator is archived.")
            yield inv
        except BaseException:
            self.conn.rollback()
            raise

    @contextmanager
    def _editing(self, actor_id: object, investigator_id: int, expect_rev: Optional[int]) -> Iterator[Investigator]:
        """As writing, but hold the write lock while comparing normalized input with the sheet.
        Check staleness first even on a no-op. Only a real change calls _start_change and writes."""
        self.sheet_changed = False
        self.sheet_follow = self.hp_receipt = None
        started = not self.conn.in_transaction
        if started:
            self.conn.execute("BEGIN IMMEDIATE")
        try:
            inv = self.get(actor_id, investigator_id)
            check_current(self.conn, inv.id, expect_rev)
            if inv.is_archived:
                raise NotFound("That investigator is archived.")
            yield inv
            if started and not self.sheet_changed:
                self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise

    def _start_change(self, inv: Investigator) -> None:
        """Advance the revision once, before writing any sheet values."""
        touch(self.conn, inv.id, inv.rev)
        self.sheet_changed = True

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
            new_id = repo.insert(self.conn, owner, fields)
            self.conn.commit()
        except sqlite3.IntegrityError:
            self.conn.rollback()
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
                return self._write(inv, changes, sync=True)
            rec = age_rules.record(inv)
            if "age" in changes and rec is not None and changes["age"] != rec.get("age"):
                import json                             # an age moved within the band is shown as moved
                moved = {**rec, "age": changes["age"]}
                if rec.get("state") == age_rules.SKIPPED:
                    band = age_rules.band_for(changes["age"])
                    moved["band"] = band.key if band else None
                changes["age_band"] = json.dumps(moved)
            return self._write(inv, changes)

    # --- the Age step (cocbot.characters.age) ---------------------------------------------------------
    def apply_age(self, actor_id: object, investigator_id: int, split: Optional[Mapping[str, object]] = None,
                  rng: Optional[random.Random] = None, expect_rev: Optional[int] = None) -> Investigator:
        """Apply the age band of a standard 7e draft once: the split the player chose (exactly the band's points,
        none below the floor), APP and the 15-19 EDU reduction, then the EDU checks and the 15-19 second Luck,
        rolled here. The record says what was done (Investigator.age_band)."""
        from cocbot.characters import age as age_rules
        from cocbot.i18n import Msg
        with self.writing(actor_id, investigator_id, expect_rev) as inv:
            self._age_draft(inv)
            s = age_rules.status(self.conn, inv)
            if s != age_rules.PENDING:
                raise InvalidState(Msg(f"ag_err_{s}"))
            band = age_rules.band_for(inv.age)
            if age_rules.room(band, inv.characteristics) < band.take:
                raise InvalidState(Msg("ag_err_cannot", keys="/".join(band.split), floor=age_rules.FLOOR,
                                       need=band.take))
            parsed, errors = age_rules.parse_split(band, inv.characteristics, dict(split or {}))
            if errors:
                raise ValidationError(Msg("ag_err_split", errors=errors))
            changes, _ = age_rules.apply_changes(inv, parsed, rng)
            changes.update(_clamp_resources_for(inv, changes))
            return self._write(inv, changes, sync=True)

    def skip_age(self, actor_id: object, investigator_id: int, expect_rev: Optional[int] = None) -> Investigator:
        """Record that a draft's hand-typed characteristics already include age (Review shows it as a note)."""
        import json
        from cocbot.characters import age as age_rules
        from cocbot.i18n import Msg
        with self.writing(actor_id, investigator_id, expect_rev) as inv:
            self._age_draft(inv)
            s = age_rules.status(self.conn, inv)
            if s in (age_rules.APPLIED, age_rules.SKIPPED):
                raise InvalidState(Msg(f"ag_err_{s}"))
            if not age_rules.hand_typed(inv):
                raise InvalidState(Msg("ag_err_rolled"))
            band = age_rules.band_for(inv.age)
            return self._write(inv, {"age_band": json.dumps({"state": age_rules.SKIPPED, "age": inv.age,
                                                              "band": band.key if band else None})})

    def undo_age(self, actor_id: object, investigator_id: int, expect_rev: Optional[int] = None) -> Investigator:
        """Put back what the Age step did (an applied band's changes; a skip is only forgotten)."""
        from cocbot.characters import age as age_rules
        from cocbot.i18n import Msg
        with self.writing(actor_id, investigator_id, expect_rev) as inv:
            self._age_draft(inv)
            rec = age_rules.record(inv)
            if rec is None:
                raise InvalidState(Msg("ag_err_nothing"))
            _refuse_blank_undo(inv, rec)
            changes = age_rules.undo_changes(inv, rec)
            changes.update(_clamp_resources_for(inv, changes))
            return self._write(inv, changes, sync=True)

    @staticmethod
    def _age_draft(inv: Investigator) -> None:
        from cocbot.i18n import Msg
        if inv.status != STATUS_DRAFT:
            raise InvalidState(Msg("not_draft"))
        if inv.is_pulp:
            raise InvalidState(Msg("ag_err_pulp"))
        if not inv.is_complete:
            raise InvalidState(Msg("enter_chars_first"))

    def set_characteristics(
        self, actor_id: object, investigator_id: int, values: Mapping[str, object],
        expect_rev: Optional[int] = None,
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
            self._start_change(inv)
            core = inv.core_characteristic if inv.is_pulp else None
            if core and CHAR_COLUMNS[core] in changes and changes[CHAR_COLUMNS[core]] != inv.characteristics.get(core):
                changes["core_pending"] = 0       # the core value written by entry (docs/PULP.md 1.3)
            _age_after_numbers(inv, changes)      # the Age step's record no longer fits the numbers
            changes.update(_clamp_resources_for(inv, changes))
            from cocbot.campaigns.sheet_log import SHEET_CHAR, log_sheet_change     # in the history
            for k, column in CHAR_COLUMNS.items():
                if column in changes:
                    log_sheet_change(self.conn, inv.id, inv.status, actor_id, SHEET_CHAR, k,
                                     inv.characteristics.get(k), changes[column])
            done = self._write(inv, changes, sync=True, actor=actor_id)
        return self._follow(actor_id, inv, done)

    def _follow(self, actor_id: object, before: Investigator, done: Investigator) -> Investigator:
        """A finished investigator's sheet change while it plays in a campaign is followed as a
        Keeper's change is (keeper_sheet.follow_change): the bases raised, the current values lowered each with a
        history line, Permanently insane at Sanity 0, Dead at CON 0; kept in self.sheet_follow for the reply. Not
        when the caller writes those itself (a Keeper's change)."""
        self.sheet_follow = None
        if before.status != STATUS_READY:
            return done
        from cocbot.campaigns.sheet_log import follow_here, playing_campaign_id
        camp = playing_campaign_id(self.conn, before.id) if follow_here() else None
        if camp is None:
            return done
        from cocbot.campaigns.keeper_sheet import follow_change
        from cocbot.i18n import render
        changed = [f"{k} {before.characteristics.get(k)} → {done.characteristics.get(k)}" for k in CHAR_COLUMNS
                   if before.characteristics.get(k) != done.characteristics.get(k)]
        from cocbot.i18n import skill_names
        names = skill_names(self.conn, "en")
        changed += [f"{names.get(k, k)} {before.skills.get(k, '—')} → {done.skills.get(k, '—')}"
                    for k in sorted(set(before.skills) | set(done.skills)) if before.skills.get(k) != done.skills.get(k)]
        if not changed:
            return done
        self.sheet_follow = follow_change(self.conn, actor_id, camp, self, before,
                                          render("cs_p_reason", "en", what=", ".join(changed))[:200])
        return self.get(actor_id, before.id) if not self.sheet_follow.empty else done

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
            from cocbot.mechanics import arrangement
            changes["char_rolls"] = arrangement.dump(inv.ruleset, core, {k: rolled[k] for k in CHARACTERISTICS})
            changes.update(_clamp_resources_for(inv, changes))
            return self._write(inv, changes, sync=True)

    def reroll_core(self, actor_id: object, investigator_id: int, rng: Optional[random.Random] = None,
                    previous_core: Optional[str] = None, expect_rev: Optional[int] = None) -> Investigator:
        """Re-roll only the core characteristic of a Pulp draft on the core dice, (1D6+13)x5
        (docs/PULP.md 1.3). When the core has moved (``previous_core``, as reported by
        ``PulpService.set_archetype``), the old core is re-rolled on its standard dice too.
        Dice order: the new core's 1D6, then the old core's dice. Nothing else changes."""
        with self.writing(actor_id, investigator_id, expect_rev) as inv:
            return self._reroll_core(inv, rng, previous_core)

    def _reroll_core(self, inv: Investigator, rng: Optional[random.Random],
                     previous_core: Optional[str]) -> Investigator:
        from cocbot.i18n import Msg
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
        return self._write(inv, changes, sync=True)

    def arrange_characteristics(self, actor_id: object, investigator_id: int,
                                values: Mapping[str, object], expect_rev: Optional[int] = None) -> Investigator:
        """Place the numbers the bot rolled on the characteristics as the player likes (drafts only).

        ``values`` gives all eight characteristics and must hold exactly the rolled numbers. Refused
        when characteristics rolled on weaker dice would hold better numbers than were rolled for
        them (cocbot.mechanics.arrangement; docs/PULP.md, "Rearranging rolled characteristics").
        Luck is not part of it. Nothing is written on a refusal."""
        with self.writing(actor_id, investigator_id, expect_rev) as inv:   # then the rolls the screen showed
            return self._arrange(inv, values)

    def _arrange(self, inv: Investigator, values: Mapping[str, object]) -> Investigator:
        from cocbot.i18n import Msg
        from cocbot.mechanics import arrangement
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
        if arrangement.problems(rolls, wanted, core):
            raise ValidationError(Msg("arr_refused"))
        changes: Dict[str, object] = {CHAR_COLUMNS[k]: wanted[k] for k in CHARACTERISTICS}
        _age_after_numbers(inv, changes)
        changes.update(_clamp_resources_for(inv, changes))
        return self._write(inv, changes, sync=True)

    def keep_core(self, actor_id: object, investigator_id: int, core: str,
                  expect_rev: Optional[int] = None) -> Investigator:
        """The player keeps the core characteristic's present value as it is (an explicit
        choice on the Archetype step), which clears ``core_pending``. Pulp drafts with a core value.
        ``core`` is the characteristic the choice named (the Keep button's label); refused
        (``core_keep_changed``) when the hero's core is now another one, so an old panel settles nothing."""
        with self.writing(actor_id, investigator_id, expect_rev) as inv:   # then the core the button named
            return self._keep_core(inv, core)

    def _keep_core(self, inv: Investigator, core: str) -> Investigator:
        from cocbot.i18n import Msg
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
        return self._write(inv, {"core_pending": 0})

    def set_ruleset(self, actor_id: object, investigator_id: int, ruleset: object,
                    expect_rev: Optional[int] = None) -> Investigator:
        """Switch a draft between standard 7e and Pulp; see ``switch_ruleset`` (which also says what
        was cleared)."""
        return self.switch_ruleset(actor_id, investigator_id, ruleset, expect_rev).investigator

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
        from cocbot.i18n import Msg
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
        from cocbot.occupations.service import sync_allocated_skills
        conn = self.conn
        with self.writing(actor_id, investigator_id, expect_rev):
            inv, plan = self._switch_plan(actor_id, investigator_id, ruleset)
        if plan is None:
            conn.rollback()                           # already that ruleset: nothing to write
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
            repo.update(conn, inv.id, plan.changes)
            fresh = repo.get(conn, inv.id)
            sync_allocated_skills(conn, fresh)       # drops talent starting-skill rows; new bases
            from cocbot.specializations import drop_unused
            drop_unused(conn)                        # specializations whose last points went
            conn.commit()
        except sqlite3.IntegrityError as e:
            conn.rollback()
            raise ValidationError(f"Rejected by the database: {e}") from None
        except Exception:
            conn.rollback()
            raise
        return RulesetSwitch(self.get(actor_id, inv.id), plan.cleared)

    def set_talents_allowed(self, actor_id: object, investigator_id: int, allowed: object,
                            expect_rev: Optional[int] = None) -> Investigator:
        """Number of pulp talents this hero takes at creation, 0-4 (default 2; docs/PULP.md 1.8,
        1.20). Pulp drafts only. Used by ``PulpService.set_creation_talents`` and ``finalize``."""
        from cocbot.i18n import Msg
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
            return self._write(inv, {"creation_talents": n})

    def set_low_pulp_hp(self, actor_id: object, investigator_id: int, enabled: bool,
                        expect_rev: Optional[int] = None) -> Investigator:
        """Per-hero optional rule: hit points (CON+SIZ)/10 instead of /5 (docs/PULP.md 1.19). Pulp
        drafts only: on a finished hero it is the Keeper's call, not a player switch."""
        from cocbot.i18n import Msg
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
            return self._write(inv, changes)

    def set_skill(self, actor_id: object, investigator_id: int, skill: str, value: object,
                  expect_rev: Optional[int] = None, base: object = None) -> Investigator:
        """Set a trained skill value. ``value`` blank/None removes it (back to base).

        A specialization may be written "<family> (<label>)" in either language: one not defined yet is
        defined for this hero in the same transaction. A family's own skill (Language, Pilot, Survival,
        Lore) is never raised above its base (or above a value it already holds from before specializations,
        which may be lowered or cleared): the player names the specialization (docs/PULP.md). ``base``: the base of a
        new Fighting, Firearms or custom skill ("Custom skill (Etiquette)") defined here.

        "Language (Own) (English)" names the investigator's own language (stored per investigator, also during
        creation); with a value it also sets Language (Own), without one it changes only the name."""
        from cocbot import specializations as specs
        with self._editing(actor_id, investigator_id, expect_rev) as inv:
            own = specs.own_language_label(self.conn, skill)
            if own is not None:
                from dataclasses import replace as _replace
                twins = specs.own_language_twins(self.conn, _replace(inv, own_language=own), [
                    *inv.skills, *(r[0] for r in self.conn.execute(
                        "SELECT skill_key FROM investigator_skill_points WHERE investigator_id=? UNION SELECT "
                        "skill_key FROM investigator_occupation_picks WHERE investigator_id=?", (inv.id, inv.id)))])
                if twins:       # the own language is not also a foreign one
                    raise ValidationError(specs.own_twin_msg(self.conn, _replace(inv, own_language=own), twins[0], True))
                if value is None or str(value).strip() == "":
                    if own == inv.own_language:
                        return inv
                    self._start_change(inv)
                    return self._write(inv, {"own_language": own})
                skill = specs.OWN_LANGUAGE
            done = self._set_skill(inv, actor_id, skill, value, specs, base, own)
            if not self.sheet_changed:
                return inv
        return self._follow(actor_id, inv, done)

    def _restricted_raise(self, why: Msg) -> None:
        """The authorized Keeper writer reports this same reason in the post instead."""
        raise ValidationError(Msg("fx17a2_refused", why=why))

    def _set_skill(self, inv: Investigator, actor_id: object, skill: str, value: object, specs,
                   base: object = None, own: Optional[str] = None) -> Investigator:
        # A refusal names the skill in the viewer's language, not in the language it was typed in (sd.display_name):
        # the English names here, the others when the message is shown; a specialization by spec_name. The
        # value's own refusals too (_skill_value).
        sd = resolve_skill(skill, conn=self.conn)
        if sd is None:
            parsed = specs.parse_name(self.conn, skill)
            if parsed is None:
                from cocbot.i18n import Msg
                raise ValidationError(Msg("b2_unknown_skill", text=str(skill).strip()))
            if _skill_value(value, specs.display_names(self.conn, *parsed), {}) is None:
                raise ValidationError(f"Unknown skill {skill!r}.")      # nothing to define it for
            sd = resolve_skill(specs.ensure(self.conn, *parsed, base), conn=self.conn)
        if specs.own_language_twins(self.conn, inv, [sd.key]) and not (value is None or str(value).strip() == ""):
            raise ValidationError(specs.own_twin_msg(self.conn, inv, sd.key))      # one language, one score
        names = skill_display_names(self.conn, [sd.key])
        spec = specs.carried(self.conn, [sd.key])
        shown = specs.display_names(self.conn, spec[0][1], spec[0][2]) if spec else sd.key
        n = _skill_value(value, shown, names)
        if n is not None:
            from cocbot.occupations.service import skill_bases, skill_offered
            if not skill_offered(self.conn, inv.ruleset, sd.key):     # Pulp-only skills (docs/PULP.md 1.16)
                from cocbot.i18n import Msg
                raise ValidationError(Msg("skill_not_in_ruleset", names, skill=shown))
            # a value already there (from before specializations) may be lowered; only raising it is refused
            ceiling = max(skill_bases(self.conn, inv).get(sd.key) or 0, inv.skills.get(sd.key) or 0)
            if specs.is_family(sd.key) and n > ceiling:
                from cocbot.occupations.rules import name_first
                raise ValidationError(name_first(sd.key, names))
            # Drafts count points above base. Finished sheets compare with the actual stored value, even a zero.
            draft = inv.status == STATUS_DRAFT
            importing = draft and inv.imported_sheet and _SHEET_VALUES.get()
            if not importing and n > (ceiling if draft else (inv.skills.get(sd.key) or 0)):
                from cocbot.occupations.service import gate_refusal
                why = gate_refusal(self.conn, inv, sd.key, names)
                if why is not None:
                    if draft:
                        raise ValidationError(why)
                    self._restricted_raise(why)
        if inv.status == STATUS_DRAFT and inv.occupation_id:
            # Occupation-based creation: every skill value must come from points, so
            # hand-entered values would bypass the rules. Progression edits resume
            # once the investigator is finished.
            from cocbot.i18n import Msg
            raise InvalidState(Msg("set_skill_during_creation", names, skill=shown))
        rename = own is not None and own != inv.own_language
        if not rename and inv.skills.get(sd.key) == n:
            return inv
        if sd.key == "cthulhu_mythos" and n is not None and n > 99:
            from cocbot.i18n import Msg
            raise ValidationError(Msg("skill_mythos_max", names, skill=sd.key))
        self._start_change(inv)
        if rename:
            repo.update(self.conn, inv.id, {"own_language": own})
        from cocbot.campaigns.sheet_log import SHEET_SKILL, log_sheet_change     # in the history
        log_sheet_change(self.conn, inv.id, inv.status, actor_id, SHEET_SKILL, sd.key, inv.skills.get(sd.key), n)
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
        self.conn.commit()
        return self.get(actor_id, inv.id)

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
            return self._write(inv, changes)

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
        with self.writing(actor_id, investigator_id, expect_rev) as inv:
            done = self._finalize(inv, confirm_unspent, talents_allowed, expect_unspent)
        # the hero as created, kept among the archived ones. Only when this call finished it (a ready
        # hero never becomes a draft again, so once per investigator); a failure leaves the finish standing.
        self.finish_copy = None
        if inv.status == STATUS_DRAFT and done.status == STATUS_READY:
            try:
                self.finish_copy = self._save_created_copy(done)
            except Exception:
                self.conn.rollback()
                log.exception("Could not save the as-created copy of investigator %s", done.id)
                self.finish_copy = False
        return done

    def _save_created_copy(self, inv: Investigator) -> Investigator:
        name = copy_name(inv.name, AS_CREATED_SUFFIX)
        new_id = repo.copy_investigator(self.conn, inv.id, {
            "name": name, "status": STATUS_ARCHIVED, "status_before_archive": STATUS_READY,
            "archived_at": _now(self.conn)})
        self.conn.commit()
        return self.get(inv.owner_user_id, new_id)

    def copy(self, actor_id: object, investigator_id: int, name: Optional[object] = None) -> Investigator:
        """/character copy: a separate live investigator with everything on the source's sheet, in
        the state the source is in (an archived source: the state it had before archiving), in no campaign
        and not active. The source is only read. Default name: "<name> (copy)"."""
        src = self.get(actor_id, investigator_id)
        from cocbot.i18n import Msg
        clean = _clean_name(name) if name is not None and str(name).strip() else copy_name(src.name, COPY_SUFFIX)
        if src.is_archived:
            status = src.status_before_archive if src.status_before_archive in (STATUS_DRAFT, STATUS_READY) \
                else STATUS_DRAFT
        else:
            status = src.status
        if repo.count_live(self.conn, src.owner_user_id) >= MAX_LIVE_INVESTIGATORS:
            raise Conflict(Msg("un_copy_limit", max=MAX_LIVE_INVESTIGATORS))
        if repo.name_taken(self.conn, src.owner_user_id, clean):
            raise Conflict(Msg("un_copy_name_taken", name=clean))
        try:
            new_id = repo.copy_investigator(self.conn, src.id, {"name": clean, "status": status})
            self.conn.commit()
        except sqlite3.IntegrityError:
            self.conn.rollback()
            raise Conflict(Msg("un_copy_name_taken", name=clean)) from None
        return self.get(actor_id, new_id)

    def _finalize(self, inv: Investigator, confirm_unspent: bool, talents_allowed: Optional[int],
                  expect_unspent: Optional[Tuple[int, ...]]) -> Investigator:
        if inv.status == STATUS_READY:
            self.conn.rollback()                      # already finished: nothing to write
            return inv
        if not inv.is_complete:
            raise InvalidState("Still missing: " + ", ".join(inv.missing_characteristics) + ".")
        zero = zero_stops(inv)             # a hero who would start dead or permanently insane
        if zero:
            from cocbot.i18n import Msg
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
                from cocbot.i18n import Msg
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
                from cocbot.i18n import Msg
                raise InvalidState(Msg("not_finished", errors=[age]))
        if inv.occupation_id:
            # Occupation-based creation: the full skill-point rules must pass.
            from cocbot.occupations.service import CreationService, UnspentPulpPoints
            check = CreationService(self.conn).check_for(inv, talents_allowed)
            if not check.ok:
                from cocbot.i18n import Msg
                raise InvalidState(Msg("not_finished", errors=list(check.errors)))
            occ_left, int_left = check.unspent
            now = (occ_left, int_left, check.archetype_unspent) if inv.is_pulp else (occ_left, int_left)
            if check.package_budget is not None:          # the experience package's points too
                now = (*now, check.package_unspent)
            if confirm_unspent and expect_unspent is not None and tuple(expect_unspent) != now:
                from cocbot.occupations.service import ChoicesChanged
                from cocbot.i18n import Msg
                raise ChoicesChanged(Msg("finish_stale"))
            if inv.is_pulp and (occ_left or int_left or check.archetype_unspent) and not confirm_unspent:
                raise UnspentPulpPoints(occ_left, int_left, check.archetype_unspent)
            if (occ_left or int_left or check.package_unspent) and not confirm_unspent:
                raise UnspentPoints(occ_left, int_left)
            # The Review notes travel with the finished hero, for the Keeper (unspent points are not kept:
            # finishing with them was confirmed just now).
            from cocbot.i18n import Msg, encode_msgs
            notes = [w for w in check.warnings if getattr(w, "code", None) not in UNSPENT_NOTE_CODES]
            # the ruleset note is kept in a wording that names no control only a draft has
            notes = [Msg("ha_note_ruleset", **w.params) if getattr(w, "code", None) == "ha_warn_ruleset" else w
                     for w in notes]
            return self._write(inv, {"status": STATUS_READY, "creation_step": None, "creation_validated": 1,
                                     "creation_notes": encode_msgs(notes), **talents})
        return self._write(inv, {"status": STATUS_READY, "creation_step": None, **talents})

    # --- lifecycle ---------------------------------------------------------------
    def _ensure_not_in_campaign(self, inv: Investigator) -> None:
        """Investigators playing in a campaign cannot be archived or deleted until they leave."""
        rows = self.conn.execute(
            "SELECT c.name FROM campaign_investigators ci JOIN campaigns c ON c.campaign_id = ci.campaign_id "
            "WHERE ci.investigator_id=? AND ci.status='active' AND c.status='active' ORDER BY c.name",
            (inv.id,)).fetchall()
        if rows:
            from cocbot.i18n import Msg
            raise InvalidState(Msg("in_campaign", name=inv.name, campaigns=", ".join(r[0] for r in rows)))

    def archive(self, actor_id: object, investigator_id: int, expect_rev: Optional[int] = None) -> Investigator:
        with self.writing(actor_id, investigator_id, expect_rev, include_archived=True) as inv:
            if inv.is_archived:
                self.conn.rollback()              # archived already: nothing to write
                return inv
            self._ensure_not_in_campaign(inv)
            # trigger trg_investigators_archive_clears_active removes active slots
            return self._write(
                inv,
                {"status": STATUS_ARCHIVED, "status_before_archive": inv.status, "archived_at": _now(self.conn)},
            )

    def restore(self, actor_id: object, investigator_id: int, expect_rev: Optional[int] = None) -> Investigator:
        with self.writing(actor_id, investigator_id, expect_rev, include_archived=True) as inv:
            if not inv.is_archived:
                self.conn.rollback()              # not archived: nothing to write
                return inv
            if repo.count_live(self.conn, inv.owner_user_id) >= MAX_LIVE_INVESTIGATORS:
                raise Conflict(f"You already have {MAX_LIVE_INVESTIGATORS} live investigators.")
            if repo.name_taken(self.conn, inv.owner_user_id, inv.name, exclude_id=inv.id):
                raise Conflict(f"Rename your other {inv.name!r} before restoring this one.")
            # Restore exactly the status it had; never infer "ready" from completeness.
            status = inv.status_before_archive if inv.status_before_archive in (STATUS_DRAFT, STATUS_READY) \
                else STATUS_DRAFT
            return self._write(inv, {"status": status, "status_before_archive": None, "archived_at": None})

    def delete(self, actor_id: object, investigator_id: int, expect_rev: Optional[int] = None) -> None:
        """Permanent deletion. Only archived investigators can be deleted."""
        from cocbot.specializations import drop_unused
        with self.writing(actor_id, investigator_id, expect_rev, include_archived=True) as inv:
            if not inv.is_archived:
                raise InvalidState("Archive the investigator first; only archived investigators can be deleted.")
            self._ensure_not_in_campaign(inv)
            repo.delete(self.conn, inv.id)
            drop_unused(self.conn)            # specializations only this investigator used
            self.conn.commit()

    # --- active selection --------------------------------------------------------
    def select(self, actor_id: object, investigator_id: int, guild_id: Optional[object] = None,
               everywhere: bool = False, expect_rev: Optional[int] = None) -> Investigator:
        """Make an investigator active in this server (default) or everywhere. The investigator it displaces
        in that scope changes too (its sheet says whether it is active), so its revision moves as well."""
        scope = GLOBAL_SCOPE if everywhere or not guild_id else guild_scope(guild_id)
        with self.writing(actor_id, investigator_id, expect_rev) as inv:
            displaced = repo.active_ids(self.conn, inv.owner_user_id, [scope]).get(scope)
            if displaced is not None and displaced != inv.id:
                touch(self.conn, displaced)
            repo.set_active(self.conn, inv.owner_user_id, scope, inv.id)
            self.conn.commit()
        return self.get(actor_id, inv.id)

    def clear_selection(self, actor_id: object, guild_id: Optional[object] = None,
                        everywhere: bool = False, expect_rev: Optional[int] = None) -> bool:
        """Remove this server's selection (default) or the global default.

        Returns whether a selection existed. Clearing a server selection makes
        the global default apply here again. The investigator that was selected is the one whose
        revision moves (``expect_rev`` is compared with it).
        """
        scope = GLOBAL_SCOPE if everywhere or not guild_id else guild_scope(guild_id)
        ids = repo.active_ids(self.conn, str(actor_id), [scope])
        existed = scope in ids
        if not existed:
            return False                      # nothing selected there: nothing to write
        touch(self.conn, ids[scope], expect_rev)
        try:
            repo.clear_active(self.conn, str(actor_id), scope)
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        return existed

    # --- internals -----------------------------------------------------------------
    def _write(self, inv: Investigator, changes: Mapping[str, object], sync: bool = False, *, actor=None) -> Investigator:
        """The rest of a writer's transaction (``writing`` has compared and raised the revision): the
        investigator's columns and, with ``sync``, the allocation-based skill values (Dodge, Language (Own))
        of a draft with an occupation, which follow the characteristics; then the commit."""
        try:
            from cocbot.campaigns.hits import sheet_update
            self.hp_receipt = sheet_update(self.conn, inv, changes, actor or inv.owner_user_id,
                                           getattr(self, "hp_reason", None))
            if sync and inv.occupation_id and inv.status == STATUS_DRAFT:
                from cocbot.occupations.service import sync_allocated_skills
                sync_allocated_skills(self.conn, repo.get(self.conn, inv.id))
            self.conn.commit()
        except sqlite3.IntegrityError as e:
            self.conn.rollback()
            raise ValidationError(f"Rejected by the database: {e}") from None
        except Exception:
            self.conn.rollback()
            raise
        return self.get(inv.owner_user_id, inv.id)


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


def copy_name(name: str, suffix: str) -> str:
    """A copy's default name: the source's name, shortened so the suffix fits the name's limit."""
    return name[:NAME_MAX - len(suffix)].rstrip() + suffix


def _now(conn: sqlite3.Connection) -> str:
    return conn.execute("SELECT strftime('%Y-%m-%dT%H:%M:%fZ','now')").fetchone()[0]
