"""Pushing a failed roll (docs/ROLLS.md, "Pushed rolls"): a second and final attempt at the same check.

A push is its own ``rolls`` row (``attempt='pushed'``, ``parent_roll_id`` the first roll), rolled with the first
roll's subject, target, required difficulty and bonus or penalty dice (the dice as the first roll stood, after any
talent). Whether a roll can be pushed is decided by ``refusal``, the one decision for the button and for the press;
"once" is decided again inside the transaction that writes the pushed roll, from the stored rows.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Optional

from cocbot import event_kinds as ek
from engine.table.test_sets import run_set
from cocbot.campaigns.sanity_int import int_later
from cocbot.rolls.outcome import outcome
from engine.errors import InvalidState
from engine.text.i18n import Msg, age_seconds
from cocbot.mechanics.check_dice import roll_d100_bonus_penalty_candidates
from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
from cocbot.rolls.service import Change, Roll, RollService

PUSH_LINE_MAX = 200             # the player's line: what the investigator does to push it
NO_PUSH_SUBJECTS = ("LUCK", "SAN")


@dataclass(frozen=True)
class PushOutcome:
    roll: Roll                  # the pushed roll
    first: Roll                 # the roll it pushes, read after the push


def _luck_paid(conn, roll: Roll) -> bool:
    """Luck spent on the roll after it, or paid for a talent part declared with it (or a roll it replaces)."""
    if roll.luck_spent:
        return True
    from cocbot.pulp.roll_talents import chain_rows
    return any(t.luck_cost for t in chain_rows(conn, roll.id))


def _combat(conn, roll: Roll) -> bool:
    """A Fighting or Firearms skill (any specialization: their categories), Dodge or Artillery
    (Keeper Rulebook p. 59): never pushed."""
    if roll.subject_kind != "skill" or not roll.subject_key:
        return False
    if roll.subject_key in ("dodge", "artillery"):
        return True
    r = conn.execute("SELECT category_key FROM skill_defs WHERE key=?", (roll.subject_key,)).fetchone()
    return r is not None and r[0] in ("combat", "shooting")


def _attack(conn, roll: Roll) -> bool:
    """A check made as an attack though its skill is not a combat one: asked at a range (/check range:), or
    a Throw made with a weapon (the weapon picked before the roll, cocbot.combat_pick; "No weapon"
    is an ordinary Throw: ours)."""
    from cocbot.combat import range_of
    if roll.subject_kind != "skill" or roll.investigator_id is None:
        return False
    if range_of(conn, roll.id) is not None:
        return True
    if roll.subject_key in ("throw", "demolitions"):
        from cocbot.combat_pick import of_roll
        pick = of_roll(conn, roll.id)
        return pick is not None and pick.armed
    return False


def refusal(svc: RollService, roll: Roll) -> Optional[Msg]:
    """Why ``roll`` cannot be pushed now (None: it can). Skill and characteristic checks only, not Luck or Sanity;
    not a combat skill (Fighting, Firearms, Dodge), a success, a fumble, a pushed roll, a roll that took Luck, a roll
    replaced by another, or any roll but the roller's latest with that investigator; once; within the 30 minutes the
    roll's other buttons work; a roll the bot judges or settles only while Luck could still change it."""
    from engine.table import recovery
    if recovery.forfeited(svc.conn, roll.id):
        return Msg("archive_ended")
    if roll.subject_kind not in ("skill", "characteristic") or roll.investigator_id is None or (
            roll.subject_kind == "characteristic" and roll.subject_key in NO_PUSH_SUBJECTS):
        return Msg("push_not_kind")
    from cocbot.campaigns.concealed import concealed_campaign
    if roll.private and concealed_campaign(svc.conn, roll.id) is not None:
        return Msg("push_not_kind")
    if roll.opposed_of is not None:             # an opposed roll cannot be pushed
        return Msg("po_no_push")
    if _combat(svc.conn, roll):
        return Msg("cs_c_push_not_combat")
    if _attack(svc.conn, roll):                 # a Throw made as an attack (Keeper Rulebook p. 85)
        return Msg("sw_c_push_attack")
    from cocbot.rolls.combined import push_refusal as combined_refusal     # a combined roll's second subject
    why = combined_refusal(svc.conn, roll)
    if why is not None:
        return why
    from cocbot.pulp.psychic import suspended_use       # refused as the first roll would be now
    why = suspended_use(svc.conn, roll.investigator_id, roll.subject_key, roll.rules.ruleset)
    if why is not None:
        return why
    if roll.attempt != "original":
        return Msg("push_not_pushed")
    if roll.pushed_by is not None:
        return Msg("push_already", id=roll.related[roll.pushed_by])
    if roll.replaced_by is not None:
        return Msg("push_replaced", id=roll.related[roll.replaced_by])
    from cocbot.pulp.insane_failures import applied
    if applied(svc.conn, roll):
        return Msg("fx17d2_gone")
    if not svc._is_latest(roll):                # the rule Luck and the after-roll talents follow
        return Msg("push_not_latest")
    result = outcome(roll)
    if result.passed:
        return Msg("push_not_failed")
    if result.fumble:
        return Msg("push_not_fumble")
    if _luck_paid(svc.conn, roll):
        return Msg("push_not_luck")
    if age_seconds(roll.created_at, svc.clock()) > LUCK_WINDOW_SECONDS:
        return Msg("push_expired")
    from cocbot.pulp.judged import push_refusal     # a judged roll is pushed while Luck could change it
    judged_why = push_refusal(svc.conn, roll)
    if judged_why is not None:
        return Msg(judged_why, name=roll.investigator_name or "?")
    if roll.campaign_id is not None:                # the loss's INT roll, something later stands
        why = int_later(svc.conn, roll)
        if why is not None:
            return Msg(why, name=roll.investigator_name or "?")
    return None


def _suspended_die(conn, first: Roll) -> int:
    """1 when the first roll had a talent's automatic bonus die and the hero's talents are suspended by
    Amnesia now but were not then (the push is rolled as a first roll would be now: no talent die); else 0."""
    from cocbot.pulp.amnesia import held, held_at
    if first.investigator_id is None or held(conn, first.investigator_id) is None:
        return 0
    if held_at(conn, first.investigator_id, first.created_at) is not None:
        return 0
    r = conn.execute("SELECT 1 FROM roll_talents WHERE roll_id=? AND how='auto' AND effect='bonus_die'",
                     (int(first.id),)).fetchone()
    return 1 if r is not None else 0


def _psychic_line(svc: RollService, user_id: object, roll_id: int) -> None:
    """A pushed campaign roll of a psychic skill by a hero without the talent writes the Keeper's line,
    as the first roll does (cocbot.pulp.roll_talent_service.RollTalentService._psychic_line)."""
    from cocbot.pulp.spend_warnings import psychic_untalented
    roll = svc._get(roll_id)
    if roll is not None and roll.campaign_id is not None and psychic_untalented(svc.conn, roll):
        svc.campaigns.log_event(roll.campaign_id, user_id, ek.PULP_PSYCHIC_UNTALENTED, roll.investigator_id, "skill", None,
                           roll.subject_label, ref_id=roll.id)


def can_push(svc: RollService, roll: Roll) -> bool:
    return refusal(svc, roll) is None


def push(svc: RollService, user_id: object, roll_id: int, line: str) -> PushOutcome:
    """Push the caller's roll: the pushed roll is written in one transaction, after the refusal is decided again
    from what is stored (a second press, or a press racing it, is told the roll was already pushed). Raises NotFound
    for anyone but the roller."""
    if not str(line or "").strip():
        raise InvalidState(Msg("push_line_needed"))
    conn = svc.conn
    with run_set(conn) as batch:
        first = svc.get(user_id, roll_id)
        from cocbot.campaigns.standing import require_player_roll
        require_player_roll(conn, first)
        why = batch.allow(first, Change(svc, "push"))
        if why is not None:
            raise InvalidState(why)
        batch.begin()
        suspended = _suspended_die(conn, first)
        from cocbot.pulp.roll_talent_service import _within
        raw = first.dice.get("raw_bp", first.bonus_penalty)
        other = None
        also = first.combined
        if also is not None:
            from cocbot.rolls.combined import draw
            other = first.dice.get("other_bp", also.bp)
            if suspended:
                a, b = also.auto if "combined" in first.dice else (True, True)
                raw -= a
                other -= b
                also = replace(also, auto=(False, False))
            bp, also = _within(raw), replace(also, bp=_within(other))
            dice, readings = draw(bp, also)
        else:
            raw -= suspended
            bp = _within(raw)
            dice, readings = roll_d100_bonus_penalty_candidates(bp=bp), None
        new_id = svc.insert_replacement(batch, first, dice, bp, first.difficulty, pushed_from=first.id, readings=readings,
                                        raw_bp=raw, other_bp=other)
        _psychic_line(svc, user_id, new_id)
        from cocbot.pulp.insane_failures import record_push
        record_push(conn, svc._get(new_id))
    return PushOutcome(svc._get(new_id), svc._get(first.id))  # type: ignore[arg-type]


__all__ = ["NO_PUSH_SUBJECTS", "PUSH_LINE_MAX", "PushOutcome", "can_push", "push", "refusal"]
