"""Improvement ticks and the development phase (docs/ROLLS.md "Improvement").

* A roll that earns an improvement check (``Roll.improvement_eligible``, which follows the campaign's tick rule) offers
  its roller a "Tick" button for the Luck window; pressing it writes a row of ``investigator_ticks`` (migration 114)
  naming the roll, never a skill value. On an opposed roll the book's rule ticks the winning side only; the failure
  house rule judges each side's own roll. The tick is taken back if that roll stops earning it (withdraw_unearned).
* The development phase rolls 1D100 for each ticked skill (its value, or its base when it has none): over it, or over
  95, adds 1D10 up to SKILL_MAX, then clears the tick. A skill that reaches 90 this way gives 2D6 Sanity, up to the maximum (KRB p. 94). In a campaign the
  phase records each attempt in history, even when the skill stays unchanged.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, Optional, Tuple

from cocbot import event_kinds as ek, specializations as specs
from engine.storage.one_tx import one_tx
from cocbot.rolls.outcome import outcome
from cocbot.characters.models import STATUS_DRAFT, STATUS_READY, Investigator
from cocbot.characters.draft_rules import SKILL_MAX
from cocbot.characters.collection import playing_campaign, touch
from engine.errors import InvalidState, NotFound, ValidationError
from cocbot.db import repo_investigators as repo
from engine.text.i18n import Msg, age_seconds, localize
from cocbot.rolls.rules import LUCK_WINDOW_SECONDS, NO_IMPROVEMENT_SKILLS
from cocbot.rolls.service import Roll, RollService, _utcnow
from cocbot.characters.skill_bases import skill_bases
from cocbot.specializations import (needs_name, own_language_twins, own_twin_msg, drop_unused, OWN_LANGUAGE,
                                    is_own_language_name)
from engine.table import audience, recovery

TICK_WINDOW_SECONDS = LUCK_WINDOW_SECONDS       # the tick is offered with the roll's other buttons
SANITY_SKILL_LEVEL = 90


# --- ticks -------------------------------------------------------------------------------------------------------
# A tick is a row of investigator_ticks (migration 114), never a skill value: ticking or unticking writes no skill row,
# so it changes no value, no "trained" and no base that follows a characteristic; it outlives its skill's value being
# changed or cleared; a copy of the investigator has none (repo_investigators.SHEET_TABLES leaves the table out).
def ticks(conn: sqlite3.Connection, investigator_id: int) -> Dict[str, Optional[int]]:
    """The investigator's ticked skill keys, each with the roll that set it (None: by hand)."""
    return {str(r[0]): (None if r[1] is None else int(r[1])) for r in conn.execute(
        "SELECT skill_key, roll_id FROM investigator_ticks WHERE investigator_id=? ORDER BY skill_key",
        (int(investigator_id),))}


def ticked(conn: sqlite3.Connection, investigator_id: int) -> Dict[str, int]:
    """The investigator's ticked skills and the value each has now (its own value, else its base): the one reader of
    ticks, for the sheet, the Keeper's sheet, the roll message and the development phase."""
    keys = list(ticks(conn, investigator_id))
    if not keys:
        return {}
    inv = repo.get(conn, int(investigator_id))
    if inv is None:
        return {}
    bases = skill_bases(conn, inv)
    return {k: int(inv.skills[k]) if k in inv.skills else int(bases.get(k) or 0) for k in keys}


def is_ticked(conn: sqlite3.Connection, investigator_id: int, skill_key: str) -> bool:
    """A manual tick that development would skip must not hide a fresh roll's Tick button."""
    marks = ticks(conn, investigator_id)
    if skill_key not in marks:
        return False
    if marks[skill_key] is not None:
        return True
    inv = repo.get(conn, investigator_id)
    return inv is not None and holding_refusal(conn, inv, skill_key) is None


def holding_refusal(conn: sqlite3.Connection, inv: Investigator, key: str, *, earned: bool = False, pending=None) -> Optional[Msg]:
    """Why this investigator cannot tick or develop the skill. Only a tick backed by a roll may improve
    an existing value that the player could no longer assign by hand."""
    from cocbot.db.repo_skill_defs import skill_display_names
    from cocbot.occupations.choices import gate_refusal, skill_offered
    if key in NO_IMPROVEMENT_SKILLS:
        return Msg("b3_tick_never", skill=key)
    if not skill_offered(conn, inv.ruleset, pending[0] if pending else key):
        return Msg("skill_not_in_ruleset", skill_display_names(conn, [key]), skill=key)
    if needs_name(key):
        from cocbot.occupations.rules import name_first
        return name_first(key, skill_display_names(conn, [key]))
    if pending and pending[0] == "language_foreign" and specs.is_own_language_name(inv, pending[1]):
        return Msg("sw_p_own_twin", name=specs.display_names(conn, *pending), own=inv.own_language)
    if own_language_twins(conn, inv, [key]):      # Language (English) for an English speaker: one language,
        return own_twin_msg(conn, inv, key)       # one score (Language (Own) is ticked and developed instead)
    if inv.status == STATUS_READY or earned:     # preview the gates on a draft, but allow paper imports
        why = gate_refusal(conn, inv, key, earned=earned)
        if why is not None:
            return Msg("fx17a2_refused", why=why)
    return None


def _side_ok(conn: sqlite3.Connection, roll: Roll) -> bool:
    """An opposed roll, once answered. The book's rule: only the winner's side (none on an impasse). The failure house
    rule (ours): judged like any other roll, so the side whose own roll failed earns it whoever won, an impasse too
    (``improvement_eligible`` has already said whether this side's roll failed)."""
    if roll.opposed_of is None:
        return True
    from cocbot.rolls.opposed import answered
    out = answered(RollService(conn), roll.opposed_of)
    if out is None:
        return False
    if roll.rules.improvement_on == "failure":
        return True
    return out.winner is not None and out.winner.id == roll.id


def opposed_earns(conn: sqlite3.Connection, roll: Roll) -> Optional[bool]:
    """For the roll's detail: None when it is not an opposed roll; else whether the comparison lets this side earn it."""
    return None if roll.opposed_of is None else _side_ok(conn, roll)


def earns(conn: sqlite3.Connection, roll: Roll) -> bool:
    """The roll itself earns a tick now (its result, the campaign's rule, the opposed comparison)."""
    return bool(roll.improvement_eligible) and _side_ok(conn, roll)


def qualifies(conn: sqlite3.Connection, roll: Roll, pending=None) -> bool:
    """The roll earns a tick for its roller's own finished investigator, on a skill it can hold."""
    if not roll.improvement_eligible or roll.investigator_id is None or not roll.subject_key:
        return False
    return _holds(conn, roll, roll.subject_key, pending)


def tick_keys(conn: sqlite3.Connection, roll: Roll, pending=None) -> list:
    """Every skill this roll earns a tick for: its own (qualifies) and, on a combined roll, the second
    skill when it itself succeeded (cocbot.rolls.combined.second_earns)."""
    keys = [roll.subject_key] if qualifies(conn, roll, pending) else []
    c = getattr(roll, "combined", None)
    if c is not None and roll.investigator_id is not None:
        from cocbot.rolls.combined import second_earns
        if second_earns(roll) and _holds(conn, roll, c.key, pending):
            keys.append(c.key)
    return keys


def _holds(conn: sqlite3.Connection, roll: Roll, key: str, pending=None) -> bool:
    inv = repo.get(conn, int(roll.investigator_id))
    if inv is None or str(inv.owner_user_id) != str(roll.user_id) or inv.status != STATUS_READY:
        return False
    if holding_refusal(conn, inv, key, earned=True, pending=pending and pending.get(key)) is not None:
        return False
    if outcome(roll).malfunction is not None:      # the gun did not fire: no tick
        return False
    return _side_ok(conn, roll)


def _age(roll: Roll, now: Optional[datetime]) -> float:
    return age_seconds(roll.created_at, now or _utcnow())


def expired(roll: Roll, now: Optional[datetime] = None) -> bool:
    return _age(roll, now) > TICK_WINDOW_SECONDS


# Membership at a particular phase event e. A leave followed by a new
# invitation must not change which personal rolls a past phase closed.
_SEATED = ("(SELECT s.kind FROM campaign_events s WHERE s.campaign_id=e.campaign_id "
           "AND s.investigator_id=r.investigator_id AND s.event_id<e.event_id "
           "AND s.kind IN (?,?,?) ORDER BY s.event_id DESC LIMIT 1)=?")
_SEAT_EVENTS = (ek.JOIN, ek.LEAVE, ek.REMOVE, ek.JOIN)


def before_phase(conn: sqlite3.Connection, roll: Roll) -> bool:
    """A phase closes the seated investigator's personal rolls too. Use the seat at
    the event, so leaving and rejoining cannot bring a spent success back."""
    row = conn.execute(
        "SELECT 1 FROM campaign_events e JOIN rolls r ON r.roll_id = ? "
        "LEFT JOIN development_roll_order d ON d.event_id=e.event_id WHERE e.kind=? "
        "AND e.reverted_by_event_id IS NULL AND (utc_epoch(e.created_at) > utc_epoch(r.created_at) OR "
        "(utc_epoch(e.created_at) = utc_epoch(r.created_at) AND (d.event_id IS NULL OR r.roll_id <= d.last_roll_id))) "
        f"AND (e.campaign_id=r.campaign_id OR {_SEATED}) LIMIT 1",
        (roll.id, ek.DEVELOPMENT_PHASE, *_SEAT_EVENTS)).fetchone()
    return row is not None


def offer(conn: sqlite3.Connection, roll: Roll, now: Optional[datetime] = None, *, pending=None) -> bool:
    """Whether the roll's message carries the Tick button now."""
    return not expired(roll, now) and bool(outstanding(conn, roll, pending))


def current_keys(conn, roll, pending=None):
    """Earned skills still in this development interval, marked or not."""
    keys = tick_keys(conn, roll, pending)
    if not keys or before_phase(conn, roll) or recovery.forfeited(conn, roll.id) or developed(conn, roll.id):
        return []
    return keys


def outstanding(conn, roll, pending=None):
    return [key for key in current_keys(conn, roll, pending) if not is_ticked(conn, roll.investigator_id, key)]


def pending_skills(conn, campaign, investigator):
    """Unmarked skills at the phase boundary, one entry per skill. Hide private evidence."""
    from cocbot.campaigns import standing
    svc = RollService(conn)
    found = {}
    for number, in conn.execute(
            "SELECT r.roll_id FROM rolls r WHERE r.investigator_id=? "
            "AND (r.campaign_id IS NULL OR r.campaign_id=?) "
            "AND r.visibility<>'concealed' AND (r.subject_kind='skill' OR EXISTS (SELECT 1 FROM roll_combined b "
            "WHERE b.roll_id IN (r.roll_id,r.parent_roll_id))) AND NOT EXISTS ("
            "SELECT 1 FROM development_roll_order d JOIN campaign_events e USING(event_id) "
            "WHERE e.campaign_id=? AND e.reverted_by_event_id IS NULL AND r.roll_id<=d.last_roll_id "
            f"AND (e.campaign_id=r.campaign_id OR {_SEATED}))",
            (investigator, campaign, campaign, *_SEAT_EVENTS)):
        roll = svc._get(number, links=False)
        if roll.replaced_by or standing.refusal(conn, standing.roll_campaign(roll), investigator):
            continue
        public = not roll.private and roll.visibility == "public" and roll.campaign_id == campaign
        for key in outstanding(conn, roll):
            found[key] = public or found.get(key, False)
    return found


def lapsed(conn, roll):
    return outstanding(conn, roll) if expired(roll) else []


def shows_ticked(conn: sqlite3.Connection, roll: Roll) -> bool:
    """Whether the roll's message says its skill is ticked (by this roll or before it)."""
    return any(is_ticked(conn, roll.investigator_id, k) for k in tick_keys(conn, roll))     # type: ignore[arg-type]


def _mark(conn: sqlite3.Connection, inv: Investigator, key: str, on: bool, roll_id: Optional[int] = None) -> bool:
    """Set or clear a tick. Only a manual tick that no longer qualifies can be replaced by a roll."""
    if on:
        cur = conn.execute("INSERT OR IGNORE INTO investigator_ticks (investigator_id, skill_key, roll_id) "
                           "VALUES (?, ?, ?)", (inv.id, key, roll_id))
        if not cur.rowcount and roll_id is not None and not is_ticked(conn, inv.id, key):
            cur = conn.execute("UPDATE investigator_ticks SET roll_id=? WHERE investigator_id=? AND skill_key=? "
                               "AND roll_id IS NULL", (roll_id, inv.id, key))
    else:
        cur = conn.execute("DELETE FROM investigator_ticks WHERE investigator_id=? AND skill_key=?", (inv.id, key))
        drop_unused(conn)                     # a specialization the tick alone kept defined
    return bool(cur.rowcount)


def developed(conn: sqlite3.Connection, roll_id: int) -> bool:
    return conn.execute("SELECT 1 FROM developed_rolls WHERE roll_id=?", (roll_id,)).fetchone() is not None


def withdraw_unearned(conn: sqlite3.Connection, roll_id: int) -> Optional[str]:
    """The tick this roll's Tick button set, taken back when the roll no longer earns it (Luck spent on it afterwards,
    a talent replacing it): the skill key when it was taken back, else None. A tick set by hand or by another roll is
    not touched. In the caller's transaction; no commit."""
    # This also runs for the *other* side of a changed contest. Its tick
    # remains valid if it still wins (or still qualifies on a failure).
    if developed(conn, roll_id) and not earns(conn, RollService(conn)._get(roll_id)):
        raise InvalidState(Msg("fx17c_developed"))
    found = conn.execute("SELECT investigator_id, skill_key FROM investigator_ticks WHERE roll_id=? ORDER BY skill_key",
                         (int(roll_id),)).fetchall()
    if not found:
        return None
    roll = RollService(conn)._get(int(roll_id))
    keep = set()
    if roll is not None and outcome(roll).malfunction is None:      # nor a malfunction
        keep = ({roll.subject_key} if earns(conn, roll) else set())
        if getattr(roll, "combined", None) is not None:                 # each skill by its own result
            keep |= set(tick_keys(conn, roll))
    gone = [r for r in found if str(r[1]) not in keep]
    if not gone:
        return None
    for r in gone:
        conn.execute("DELETE FROM investigator_ticks WHERE roll_id=? AND skill_key=?", (int(roll_id), str(r[1])))
    touch(conn, int(gone[0][0]))              # the sheet's tick list changed
    drop_unused(conn)
    return "+".join(str(r[1]) for r in gone)     # a combined roll's skills, "+"-joined


def missing_names(conn: sqlite3.Connection, roll: Roll):
    """A specialization rolled untrained ("/check Survival (Sea)": cocbot.characters.check_target) has a
    definition only while something uses it, so another writer may have tidied it away since the roll; its tick, the
    first use, names it again from the roll's own label. The label without its detail ("(base)"), and
    on a combined roll both subjects alike. No commit (the caller's transaction)."""
    from cocbot.rolls.combined import first_name
    names = [(roll.subject_key, first_name(roll))] if roll.subject_kind == "skill" else []
    c = getattr(roll, "combined", None)
    if c is not None and c.kind == "skill":
        names.append((c.key, c.label))
    for key, name in names:
        if not key or not specs.family_of(key):
            continue
        if conn.execute("SELECT 1 FROM skill_defs WHERE key = ?", (key,)).fetchone():
            continue
        parsed = specs.parse_name(conn, name)
        if parsed is not None and specs.key_for(*parsed) == key:
            yield key, parsed


def _named_again(conn, roll):
    for key, parsed in missing_names(conn, roll):
        try:
            specs.ensure(conn, *parsed)
        except ValidationError:
            pass


def draft_tick(conn, roll, key, inv=None, *, history=False):
    """Explain this skill as it stands now, including ticks copied from paper."""
    if roll.investigator_id is None:
        return None
    inv = inv or repo.get(conn, roll.investigator_id)
    if (not inv or inv.status != STATUS_DRAFT or str(inv.owner_user_id) != str(roll.user_id)
            or outcome(roll).malfunction is not None or not _side_ok(conn, roll)):
        return None
    if key in ticks(conn, inv.id):
        return Msg("tick_earned_marked")
    return holding_refusal(conn, inv, key, earned=True) or Msg(
        "tick_earned_draft" if history else "tick_draft", name=inv.name)


def unheld(conn: sqlite3.Connection, roll: Roll) -> list:
    """[(skill key, why: a Msg)] for each subject whose own result earns a tick on this roll but that the
    investigator cannot hold now (holding_refusal), so the Tick press says which and why instead of dropping it."""
    if roll is None or roll.investigator_id is None:
        return []
    inv = repo.get(conn, int(roll.investigator_id))
    if inv is None:
        return []
    earned = [roll.subject_key] if roll.subject_key and earns(conn, roll) else []
    c = getattr(roll, "combined", None)
    if c is not None:
        from cocbot.rolls.combined import second_earns
        if second_earns(roll):
            earned.append(c.key)
    kept = set(tick_keys(conn, roll))
    out = []
    for key in earned:
        if key in kept:
            continue
        why = draft_tick(conn, roll, key, inv) or holding_refusal(conn, inv, key, earned=True)
        if why is not None and why.code != "tick_earned_marked":
            out.append((key, why))
    return out


def tick_message(conn, roll, key, code):
    from cocbot import skill_names
    names = {lang: skill_names.skill_name(conn, key, lang) for lang in ("en", "zh")}
    return Msg(code, iid=roll.investigator_id, name=roll.investigator_name or "?", skill=names)


def expired_message(conn, roll):
    if before_phase(conn, roll) or developed(conn, roll.id):
        return Msg("b16p1_tick_before_phase")
    items = [tick_message(conn, roll, k, "tick_earned_late") for k in outstanding(conn, roll)]
    if len(items) == 1:
        return items[0]
    return Msg("b3_tick_expired", items={lang: "\n".join(localize(item, lang) for item in items)
                                        for lang in ("en", "zh")})


def tick_from_roll(conn: sqlite3.Connection, user_id: object, roll_id: int,
                   now: Optional[datetime] = None) -> Tuple[Roll, bool]:
    """The roller's Tick press: (the roll, whether it set the tick now; False: it was already ticked). Others get
    NotFound (RollService.get)."""
    with one_tx(conn):
        roll = RollService(conn).get(user_id, roll_id)
        from cocbot.campaigns.standing import require_player_roll
        require_player_roll(conn, roll)
        _named_again(conn, roll)
        if roll.luck_spent:                             # (KRB p. 99; Pulp Cthulhu p. 61)
            raise InvalidState(Msg("b16p1_tick_luck"))
        keys = tick_keys(conn, roll)                # a combined roll ticks each skill that earned it
        if not keys:
            raise InvalidState(Msg("b3_tick_not_earned"))
        if expired(roll, now):
            raise InvalidState(expired_message(conn, roll))
        if before_phase(conn, roll) or developed(conn, roll.id):
            raise InvalidState(Msg("b16p1_tick_before_phase"))
        inv = repo.get(conn, int(roll.investigator_id))            # type: ignore[arg-type]
        new = False
        for key in keys:
            new = _mark(conn, inv, key, True, roll.id) or new      # type: ignore[arg-type]
        if new:
            touch(conn, inv.id)
    return roll, new


def skill_rolls(conn, inv, key):
    """The owner's rolls for this skill, including the second skill of a combined check."""
    from cocbot.campaigns import standing
    svc = RollService(conn)
    for (number,) in conn.execute(
            "SELECT roll_id FROM rolls WHERE investigator_id=? AND user_id=? "
            "AND (subject_key=? OR EXISTS (SELECT 1 FROM roll_combined b WHERE b.subject_key=? "
            "AND b.roll_id IN (rolls.roll_id, rolls.parent_roll_id))) ORDER BY roll_id DESC",
            (inv.id, inv.owner_user_id, key, key)):
        roll = svc._get(number, links=False)
        if not roll.replaced_by and not standing.refusal(conn, standing.roll_campaign(roll), inv.id):
            yield roll


def _earned_sources(conn, inv, key):
    """Development needs the source ID too, for a skill barred from manual entry."""
    for roll in skill_rolls(conn, inv, key):
        if key in outstanding(conn, roll):
            yield roll.id


def set_tick(conn: sqlite3.Connection, actor_id: object, investigator_id: int, skill: str, on: bool
             ) -> Tuple[Investigator, str, bool]:
    """The player's own tick set or cleared by hand: (investigator, skill key, whether it changed). Setting one is
    refused for a skill the investigator cannot hold (holding_refusal); clearing one never is."""
    from cocbot.characters.service import InvestigatorService
    from cocbot.db.repo_skill_defs import resolve_skill
    svc = InvestigatorService(conn)
    with svc.writing(actor_id, investigator_id) as inv:
        from cocbot.characters.check_target import names_own_language
        if is_own_language_name(inv, skill) or names_own_language(conn, inv, str(skill)):   # one language
            skill = OWN_LANGUAGE
        sd = resolve_skill(skill, conn=conn)
        if sd is None:
            raise ValidationError(Msg("b3_tick_unknown", skill=str(skill)))
        if inv.status != STATUS_READY:
            raise InvalidState(Msg("b3_not_finished", name=inv.name))
        why = holding_refusal(conn, inv, sd.key) if on else None
        source = next(_earned_sources(conn, inv, sd.key), None) if why is not None else None
        if source is not None:
            why = holding_refusal(conn, inv, sd.key, earned=True)
        if why is not None:
            raise ValidationError(why)
        changed = _mark(conn, inv, sd.key, on, source)
    return svc.get(actor_id, inv.id), sd.key, changed


# --- the development phase ---------------------------------------------------------------------------------------
def deferred_ticks(conn, campaign_id, investigator_id, phase) -> Tuple[str, ...]:
    """Marks already rolled since this campaign's phase event, regardless of the mark's source."""
    if phase is None:
        return ()
    return tuple(row[0] for row in conn.execute(
        "SELECT skill_key FROM investigator_ticks WHERE investigator_id=? AND skill_key IN ("
        "SELECT field FROM campaign_events WHERE campaign_id=? AND investigator_id=? AND kind=? AND event_id>?) "
        "ORDER BY skill_key", (investigator_id, campaign_id, investigator_id, ek.DEVELOPMENT_SKILL, phase)))


@dataclass(frozen=True)
class Gain:
    skill: str
    roll: int           # the 1D100
    old: int
    new: int            # old when it did not improve
    die: int = 0        # the 1D10 rolled, before the limit
    sanity: int = 0     # 2D6 Sanity for reaching 90


@dataclass(frozen=True)
class Development:
    investigator: Investigator          # as read before the phase
    gains: Tuple[Gain, ...]             # one entry per roll, including unchanged values
    san_before: Optional[int] = None
    san_after: Optional[int] = None
    campaign_id: Optional[int] = None
    skipped: Tuple[Tuple[str, Msg], ...] = ()       # skill and reason at the press, cleared without rolling
    san_max: Optional[int] = None
    san_held: bool = False              # the 2D6 was not written (Permanently insane holds)
    deferred: Tuple[str, ...] = ()      # marks retained for the next phase

    @property
    def san_rolled(self) -> int:
        return sum(g.sanity for g in self.gains)


def develop(conn: sqlite3.Connection, actor_id: object, investigator_id: int, rng, *,
            campaign_id: Optional[int] = None, channel_id: object = None) -> Development:
    """Roll eligible marks, write the gains, clear the processed ticks and give the Sanity in one
    transaction. Outside a campaign only the owner, and not while it plays in one (its campaign's phase does it); in a
    campaign only in a channel linked to it (``channel_id``: where the press was made), by its player or one of the
    campaign's Keepers, while it is an active participant there."""
    with one_tx(conn):
        inv = repo.get(conn, int(investigator_id))
        if inv is None or inv.is_archived:
            raise NotFound(Msg("b3_dev_not_found"))
        svc = None
        phase = None
        if campaign_id is None:
            if inv.owner_user_id != str(actor_id):
                raise NotFound(Msg("b3_dev_not_found"))
            where = playing_campaign(conn, inv.id)
            if where is not None:
                raise InvalidState(Msg("b3_dev_in_campaign", name=inv.name, campaign=where))
        else:
            from cocbot.campaigns.self_help import phase_event
            from cocbot.campaigns.service import CampaignService
            svc = CampaignService(conn)
            here = svc.campaign_for_channel(channel_id)
            if here is None or here.id != int(campaign_id):     # the channel was unlinked since the post
                raise InvalidState(Msg("b3_dev_unlinked"))
            camp = svc.campaign(campaign_id)
            p = svc.participant(campaign_id, inv.id)
            if camp is None or camp.status != "active" or p is None or p.status != "active":
                raise InvalidState(Msg("not_in_campaign"))
            if inv.owner_user_id != str(actor_id) and not audience.is_gm(svc.conn, campaign_id, actor_id):
                raise InvalidState(Msg("b3_dev_not_yours", name=inv.name))
            phase = phase_event(conn, campaign_id)
        if inv.status != STATUS_READY:
            raise InvalidState(Msg("b3_not_finished", name=inv.name))
        marks = ticked(conn, inv.id)
        deferred = deferred_ticks(conn, campaign_id, inv.id, phase)
        for key in deferred:
            del marks[key]
        if not marks:
            return Development(inv, (), campaign_id=campaign_id, deferred=deferred)
        touch(conn, inv.id)
        sources = ticks(conn, inv.id)
        gains, skipped = [], []
        for key, value in marks.items():
            why = holding_refusal(conn, inv, key, earned=sources[key] is not None)
            if why is not None:
                skipped.append((key, why))
                continue
            d = int(rng.randint(1, 100))
            die = int(rng.randint(1, 10)) if d > value or d > 95 else 0
            # An old sheet already over the limit must not lose points during development.
            new = value + min(die, max(0, SKILL_MAX - value))
            san = 0
            if die and value < SANITY_SKILL_LEVEL <= new:
                san = int(rng.randint(1, 6)) + int(rng.randint(1, 6))
            if new > value:                     # a skill at its base gets its first value here: base + the gain
                repo.set_skill(conn, inv.id, key, new)
            # The attempt spends this phase's roll even when the skill did not increase (KRB p. 94).
            if svc is not None and (phase is not None or new > value):
                svc.log_event(campaign_id, actor_id, ek.DEVELOPMENT_SKILL, inv.id, key, value, new)
            if sources[key] is not None:
                conn.execute("INSERT OR IGNORE INTO developed_rolls (roll_id) VALUES (?)", (sources[key],))
            gains.append(Gain(key, d, value, new, die, san))
        conn.executemany("DELETE FROM investigator_ticks WHERE investigator_id=? AND skill_key=?",
                         ((inv.id, key) for key in marks))
        if campaign_id is None:
            # Solo development has no campaign event. Retire alternative sources
            # for the restricted marks just rolled, including failed improvements.
            for gain in gains:
                if sources[gain.skill] and holding_refusal(conn, inv, gain.skill):
                    spent = list(_earned_sources(conn, inv, gain.skill))
                    conn.executemany("INSERT OR IGNORE INTO developed_rolls (roll_id) VALUES (?)",
                                     [(number,) for number in spent])
        from cocbot.specializations import drop_unused
        drop_unused(conn)
        total = sum(g.sanity for g in gains)
        before = after = inv.san
        maximum = inv.derived().san_max
        held = False
        if total and before is not None:
            from cocbot.campaigns.sanity_day import gain_refusal    # no gain while Permanently insane
            # outside a campaign (campaign_id None) the carried marks are the ones in force
            held = gain_refusal(conn, campaign_id, inv.id, inv.name) is not None
        if total and before is not None and not held:
            after = min(maximum, before + total) if maximum is not None else before + total
            if after != before:
                if svc is not None:
                    ev = svc.log_event(campaign_id, actor_id, ek.RESOURCE, inv.id, "san", before, after)
                    svc._set_value(campaign_id, inv.id, "san", after, actor_id, source=ev)
                else:
                    repo.update(conn, inv.id, {"san_current": after})
    return Development(inv, tuple(gains), before, after, campaign_id, tuple(skipped), maximum, held, deferred)


__all__ = ["Development", "Gain", "TICK_WINDOW_SECONDS", "before_phase", "deferred_ticks", "develop", "earns", "holding_refusal", "is_ticked", "offer",
           "opposed_earns", "qualifies", "set_tick", "tick_keys", "unheld", "shows_ticked", "tick_from_roll", "ticked", "ticks",
           "withdraw_unearned"]
