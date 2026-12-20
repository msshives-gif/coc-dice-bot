"""Lane B3: improvement ticks and the development phase (docs/ROLLS.md "Improvement").

* A roll that earns an improvement check (``Roll.improvement_eligible``, which follows the campaign's tick rule) offers
  its roller a "Tick" button for the Luck window; pressing it writes a row of ``investigator_ticks`` (migration 114)
  naming the roll, never a skill value. On an opposed roll the book's rule ticks the winning side only; the failure
  house rule judges each side's own roll. The tick is taken back if that roll stops earning it (withdraw_unearned).
* The development phase rolls 1D100 for each ticked skill (its value, or its base when it has none): over it, or over
  95, adds 1D10 and stores the new value; then every tick is cleared. A skill that reaches 90 this way gives 2D6 Sanity, up to the maximum (KRB p. 94). In a campaign the
  gains and the Sanity go to its history (the Sanity as a ``resource`` change, as the campaign's writers log it).
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, Optional, Tuple

from cocbot.characters.models import STATUS_READY, Investigator
from cocbot.characters.service import InvalidState, NotFound, ValidationError, playing_campaign, touch
from cocbot.db import repo_investigators as repo
from cocbot.i18n import Msg
from cocbot.rolls.rules import LUCK_WINDOW_SECONDS, NO_IMPROVEMENT_SKILLS
from cocbot.rolls.service import Roll, RollService, _parse_ts, _utcnow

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
    from cocbot.occupations.service import skill_bases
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


def holding_refusal(conn: sqlite3.Connection, inv: Investigator, key: str, *, earned: bool = False) -> Optional[Msg]:
    """Why this investigator cannot tick or develop the skill. Only a tick backed by a roll may improve
    an existing value that the player could no longer assign by hand."""
    from cocbot.db.repo_skill_defs import skill_display_names
    from cocbot.occupations.service import gate_refusal, skill_offered
    from cocbot.specializations import is_family
    if key in NO_IMPROVEMENT_SKILLS:
        return Msg("b3_tick_never", skill=key)
    if not skill_offered(conn, inv.ruleset, key):
        return Msg("skill_not_in_ruleset", skill_display_names(conn, [key]), skill=key)
    if is_family(key):
        from cocbot.occupations.rules import name_first
        return name_first(key, skill_display_names(conn, [key]))
    from cocbot.specializations import own_language_twins, own_twin_msg
    if own_language_twins(conn, inv, [key]):      # fx13p: Language (English) for an English speaker: one language,
        return own_twin_msg(conn, inv, key)       # one score (Language (Own) is ticked and developed instead)
    if inv.status == STATUS_READY:                # imports copy the paper ticks onto a draft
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


def qualifies(conn: sqlite3.Connection, roll: Roll) -> bool:
    """The roll earns a tick for its roller's own finished investigator, on a skill it can hold."""
    if not roll.improvement_eligible or roll.investigator_id is None or not roll.subject_key:
        return False
    return _holds(conn, roll, roll.subject_key)


def tick_keys(conn: sqlite3.Connection, roll: Roll) -> list:
    """Batch 16 R: every skill this roll earns a tick for: its own (qualifies) and, on a combined roll, the second
    skill when it itself succeeded (cocbot.rolls.combined.second_earns)."""
    keys = [roll.subject_key] if qualifies(conn, roll) else []
    c = getattr(roll, "combined", None)
    if c is not None and roll.investigator_id is not None:
        from cocbot.rolls.combined import second_earns
        if second_earns(roll) and _holds(conn, roll, c.key):
            keys.append(c.key)
    return keys


def _holds(conn: sqlite3.Connection, roll: Roll, key: str) -> bool:
    inv = repo.get(conn, int(roll.investigator_id))
    if inv is None or str(inv.owner_user_id) != str(roll.user_id) or inv.status != STATUS_READY:
        return False
    if holding_refusal(conn, inv, key, earned=True) is not None:
        return False
    from cocbot.combat import roll_malfunction
    if roll_malfunction(conn, roll) is not None:      # sweep C: the gun did not fire: no tick
        return False
    return _side_ok(conn, roll)


def _age(roll: Roll, now: Optional[datetime]) -> float:
    return ((now or _utcnow()) - _parse_ts(roll.created_at)).total_seconds()


def before_phase(conn: sqlite3.Connection, roll: Roll) -> bool:
    """Batch 16 P1-3: the roll was made before its campaign's latest development phase (the "development_phase" event
    /keeper development logs, cocbot.campaigns.sanity_used), so it earns nothing in a later one (Keeper Rulebook
    p. 94: the checks of an adventure are rolled in its development phase). A roll outside a campaign: never."""
    if roll.campaign_id is None:
        return False
    from cocbot.campaigns.sanity_used import DEVELOPMENT_PHASE
    row = conn.execute(
        "SELECT 1 FROM campaign_events e JOIN rolls r ON r.roll_id = ? "
        "LEFT JOIN development_roll_order d ON d.event_id=e.event_id WHERE e.campaign_id = ? AND e.kind = ? "
        "AND e.reverted_by_event_id IS NULL AND (julianday(e.created_at) > julianday(r.created_at) OR "
        "(julianday(e.created_at) = julianday(r.created_at) AND (d.event_id IS NULL OR r.roll_id <= d.last_roll_id))) LIMIT 1",
        (int(roll.id), int(roll.campaign_id), DEVELOPMENT_PHASE)).fetchone()
    return row is not None


def offer(conn: sqlite3.Connection, roll: Roll, now: Optional[datetime] = None) -> bool:
    """Whether the roll's message carries the Tick button now."""
    return (_age(roll, now) <= TICK_WINDOW_SECONDS and not before_phase(conn, roll)      # batch 16 P1-3
            # batch 16 R: any skill of a combined roll not yet ticked
            and any(not is_ticked(conn, roll.investigator_id, k) for k in tick_keys(conn, roll)))  # type: ignore[arg-type]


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
        from cocbot.specializations import drop_unused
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
    from cocbot.combat import roll_malfunction
    keep = set()
    if roll is not None and roll_malfunction(conn, roll) is None:      # fx12b: nor a malfunction
        keep = ({roll.subject_key} if earns(conn, roll) else set())
        if getattr(roll, "combined", None) is not None:                 # batch 16 R: each skill by its own result
            keep |= set(tick_keys(conn, roll))
    gone = [r for r in found if str(r[1]) not in keep]
    if not gone:
        return None
    for r in gone:
        conn.execute("DELETE FROM investigator_ticks WHERE roll_id=? AND skill_key=?", (int(roll_id), str(r[1])))
    touch(conn, int(gone[0][0]))              # the sheet's tick list changed
    from cocbot.specializations import drop_unused
    drop_unused(conn)
    return "+".join(str(r[1]) for r in gone)     # batch 16 R: a combined roll's skills, "+"-joined


def _begin(conn: sqlite3.Connection) -> None:
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")


def _named_again(conn: sqlite3.Connection, roll: Roll) -> None:
    """sweep O: a specialization rolled untrained ("/check Survival (Sea)": cocbot.characters.check_target) has a
    definition only while something uses it, so another writer may have tidied it away since the roll; its tick, the
    first use, names it again from the roll's own label. Fix FX16 B-3: the label without its detail ("(base)"), and
    on a combined roll both subjects alike. No commit (the caller's transaction)."""
    from cocbot import specializations as specs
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
            try:
                specs.ensure(conn, *parsed)
            except ValidationError:
                pass


def unheld(conn: sqlite3.Connection, roll: Roll) -> list:
    """Fix FX16 B-3: [(skill key, why: a Msg)] for each subject whose own result earns a tick on this roll but that the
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
        why = None if key in kept else holding_refusal(conn, inv, key, earned=True)
        if why is not None:
            out.append((key, why))
    return out


def tick_from_roll(conn: sqlite3.Connection, user_id: object, roll_id: int,
                   now: Optional[datetime] = None) -> Tuple[Roll, bool]:
    """The roller's Tick press: (the roll, whether it set the tick now; False: it was already ticked). Others get
    NotFound (RollService.get)."""
    _begin(conn)
    try:
        roll = RollService(conn).get(user_id, roll_id)
        from cocbot.campaigns.standing import require_roll  # fix run FX13X, X-1: an ended campaign, a hero gone
        require_roll(conn, roll)
        _named_again(conn, roll)
        if roll.luck_spent:                             # batch 16 P1-7 (KRB p. 99; Pulp Cthulhu p. 61)
            raise InvalidState(Msg("b16p1_tick_luck"))
        keys = tick_keys(conn, roll)                # batch 16 R: a combined roll ticks each skill that earned it
        if not keys:
            raise InvalidState(Msg("b3_tick_not_earned"))
        if _age(roll, now) > TICK_WINDOW_SECONDS:
            raise InvalidState(Msg("b3_tick_expired"))
        if before_phase(conn, roll):                    # batch 16 P1-3
            raise InvalidState(Msg("b16p1_tick_before_phase"))
        inv = repo.get(conn, int(roll.investigator_id))            # type: ignore[arg-type]
        new = False
        for key in keys:
            new = _mark(conn, inv, key, True, roll.id) or new      # type: ignore[arg-type]
        if new:
            touch(conn, inv.id)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return roll, new


def set_tick(conn: sqlite3.Connection, actor_id: object, investigator_id: int, skill: str, on: bool
             ) -> Tuple[Investigator, str, bool]:
    """The player's own tick set or cleared by hand: (investigator, skill key, whether it changed). Setting one is
    refused for a skill the investigator cannot hold (holding_refusal); clearing one never is."""
    from cocbot.characters.service import InvestigatorService
    from cocbot.db.repo_skill_defs import resolve_skill
    svc = InvestigatorService(conn)
    with svc.writing(actor_id, investigator_id) as inv:
        from cocbot.characters.check_target import names_own_language
        from cocbot.specializations import OWN_LANGUAGE, is_own_language_name
        if is_own_language_name(inv, skill) or names_own_language(conn, inv, str(skill)):   # fx13p: one language
            skill = OWN_LANGUAGE
        sd = resolve_skill(skill, conn=conn)
        if sd is None:
            raise ValidationError(Msg("b3_tick_unknown", skill=str(skill)))
        if inv.status != STATUS_READY:
            raise InvalidState(Msg("b3_not_finished", name=inv.name))
        why = holding_refusal(conn, inv, sd.key) if on else None
        if why is not None:
            raise ValidationError(why)
        changed = _mark(conn, inv, sd.key, on)
        conn.commit()
    return svc.get(actor_id, inv.id), sd.key, changed


# --- the development phase ---------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Gain:
    skill: str
    roll: int           # the 1D100
    old: int
    new: int            # old when it did not improve
    die: int = 0        # the 1D10 added
    sanity: int = 0     # 2D6 Sanity for reaching 90


@dataclass(frozen=True)
class Development:
    investigator: Investigator          # as read before the phase
    gains: Tuple[Gain, ...]             # empty: nothing was ticked
    san_before: Optional[int] = None
    san_after: Optional[int] = None
    campaign_id: Optional[int] = None
    skipped: Tuple[Tuple[str, Msg], ...] = ()       # skill and reason at the press, cleared without rolling
    san_max: Optional[int] = None
    san_held: bool = False              # batch 14 S-1: the 2D6 was not written (Permanently insane holds)

    @property
    def san_rolled(self) -> int:
        return sum(g.sanity for g in self.gains)


def develop(conn: sqlite3.Connection, actor_id: object, investigator_id: int, rng, *,
            campaign_id: Optional[int] = None, channel_id: object = None) -> Development:
    """Roll every ticked skill of one investigator, write the gains, clear its ticks and give the Sanity; one
    transaction. Outside a campaign only the owner, and not while it plays in one (its campaign's phase does it); in a
    campaign only in a channel linked to it (``channel_id``: where the press was made), by its player or one of the
    campaign's Keepers, while it is an active participant there."""
    from cocbot.campaigns.sheet_log import DEVELOP, log_sheet_change
    _begin(conn)
    try:
        inv = repo.get(conn, int(investigator_id))
        if inv is None or inv.is_archived:
            raise NotFound(Msg("b3_dev_not_found"))
        svc = None
        if campaign_id is None:
            if inv.owner_user_id != str(actor_id):
                raise NotFound(Msg("b3_dev_not_found"))
            where = playing_campaign(conn, inv.id)
            if where is not None:
                raise InvalidState(Msg("b3_dev_in_campaign", name=inv.name, campaign=where))
        else:
            from cocbot.campaigns.service import KEEPER_ROLES, CampaignService
            svc = CampaignService(conn)
            here = svc.campaign_for_channel(channel_id)
            if here is None or here.id != int(campaign_id):     # the channel was unlinked since the post
                raise InvalidState(Msg("b3_dev_unlinked"))
            camp = svc._campaign(campaign_id)
            p = svc._participant(campaign_id, inv.id)
            if camp is None or camp.status != "active" or p is None or p.status != "active":
                raise InvalidState(Msg("not_in_campaign"))
            if inv.owner_user_id != str(actor_id) and svc.role_of(campaign_id, actor_id) not in KEEPER_ROLES:
                raise InvalidState(Msg("b3_dev_not_yours", name=inv.name))
        if inv.status != STATUS_READY:
            raise InvalidState(Msg("b3_not_finished", name=inv.name))
        marks = ticked(conn, inv.id)
        sources = ticks(conn, inv.id)
        if not marks:
            conn.commit()
            return Development(inv, (), campaign_id=campaign_id)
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
            new = value + die
            san = 0
            if die and value < SANITY_SKILL_LEVEL <= new:
                san = int(rng.randint(1, 6)) + int(rng.randint(1, 6))
            if die:                             # a skill at its base gets its first value here: base + the gain
                repo.set_skill(conn, inv.id, key, new)
                log_sheet_change(conn, inv.id, inv.status, actor_id, DEVELOP, key, value, new,
                                 campaign_id=campaign_id)
            if sources[key] is not None:
                conn.execute("INSERT OR IGNORE INTO developed_rolls (roll_id) VALUES (?)", (sources[key],))
            gains.append(Gain(key, d, value, new, die, san))
        conn.execute("DELETE FROM investigator_ticks WHERE investigator_id=?", (inv.id,))
        from cocbot.specializations import drop_unused
        drop_unused(conn)
        total = sum(g.sanity for g in gains)
        before = after = inv.san
        maximum = inv.derived().san_max
        held = False
        if total and before is not None:
            from cocbot.campaigns.sanity_day import gain_refusal    # batch 14 S-1: no gain while Permanently insane
            # fix run FX14M: outside a campaign (campaign_id None) the carried marks are the ones in force
            held = gain_refusal(conn, campaign_id, inv.id, inv.name) is not None
        if total and before is not None and not held:
            after = min(maximum, before + total) if maximum is not None else before + total
            if after != before:
                if svc is not None:
                    ev = svc._log(campaign_id, actor_id, "resource", inv.id, "san", before, after)
                    svc._set_value(campaign_id, inv.id, "san", after, actor_id, source=ev)
                else:
                    repo.update(conn, inv.id, {"san_current": after})
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return Development(inv, tuple(gains), before, after, campaign_id, tuple(skipped), maximum, held)


__all__ = ["Development", "Gain", "TICK_WINDOW_SECONDS", "before_phase", "develop", "earns", "holding_refusal", "is_ticked", "offer",
           "opposed_earns", "qualifies", "set_tick", "tick_keys", "unheld", "shows_ticked", "tick_from_roll", "ticked", "ticks",
           "withdraw_unearned"]
