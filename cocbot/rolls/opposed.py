"""Opposed rolls (docs/ROLLS.md, "Opposed rolls"): two sides roll, each with its own skill, characteristic or value.

The side that starts is a /check with ``opposed:True``: a ``rolls`` row whose ``opposed_of`` is its own id (migration
110). The answer is another ``rolls`` row, rolled by someone else, whose ``opposed_of`` is the starter's id. Neither
side takes after-roll talents or a push; each side gets /check's automatic talent die. Batch 15, lane L: each side's
player may spend Luck on their own roll as on any roll (after_side_luck). "Once" is decided inside the ``BEGIN IMMEDIATE`` transaction that writes the
answer, from the stored rows (and the unique index on the answer refuses a second one).
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Callable, Optional, Tuple

from cocbot.campaigns.checks import CheckPlan
from cocbot.campaigns.service import KEEPER_ROLES
from cocbot.characters.service import InvalidState, NotFound
from cocbot.i18n import Msg
from cocbot.mechanics.checks import SuccessLevel
from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
from cocbot.rolls.service import Roll, RollService, _parse_ts

OPPOSED_WINDOW_SECONDS = LUCK_WINDOW_SECONDS        # the window of a roll's other buttons
# critical over extreme over hard over regular over a failure or a fumble (Keeper Rulebook pp. 90-91)
_RANK = {SuccessLevel.FUMBLE: 0, SuccessLevel.FAIL: 0, SuccessLevel.SUCCESS: 1, SuccessLevel.HARD: 2,
         SuccessLevel.EXTREME: 3, SuccessLevel.CRITICAL: 4}


@dataclass(frozen=True)
class Opposed:
    first: Roll                 # the side that started it
    second: Roll                # the side that answered
    winner: Optional[Roll]      # None: an impasse
    by: str                     # "level", "value" or "impasse"; sweep C, a combat roll: "hit", "dodged", "fought",
                                # "no_hit" (two failures) or "ask" (the Keeper says whether the defender dodged)
    already: bool = False       # the answer was stored before this press
    combat: Optional[str] = None        # sweep C: "dodge", "fight_back" or "ask" for an attack (cocbot.combat)
    attacker_id: Optional[int] = None   # sweep C: the attacking side's roll
    assumed: Optional[str] = None       # fx12b: "started" (the attacker taken as the side that started) or "swapped"
    ticks_back: Tuple[str, ...] = ()    # fx13c: skills whose tick the tie's Luck took back (from spend_tie_luck)
    hh_back: Tuple[dict, ...] = ()      # fx13y: Heavy Hitter payments given back (cocbot.combat.give_back_heavy_hitter)
    jammed: Tuple[int, ...] = ()        # fix run FX16 A, FA-1: sides whose roll was its weapon's malfunction (a miss)

    @property
    def possible_escape(self) -> bool:
        """A Pulp Dodge opened the contest and lost to Fighting or an NPC value (Pulp pp. 63-64)."""
        return (self.first.rules.ruleset == "pulp" and self.combat == "dodge" and self.by == "hit"
                and self.first.subject_key == "dodge" and self.second.subject_key != "throw")


def rank(roll: Roll, jammed: Tuple[int, ...] = ()) -> int:
    """A side's rank: its level's, or a failure's when the roll was its weapon's malfunction (fix run FX16 A, FA-1: the
    one reading cocbot.combat.misses gives, Keeper Rulebook p. 118)."""
    return 0 if roll.id in jammed else _RANK[roll.effective_level]


def compare(first: Roll, second: Roll, jammed: Tuple[int, ...] = ()) -> Tuple[Optional[Roll], str]:
    """The better level wins; the same level, the higher value; the same value too, an impasse."""
    a, b = rank(first, jammed), rank(second, jammed)
    if a != b:
        return (first if a > b else second), "level"
    if first.target != second.target:
        return (first if first.target > second.target else second), "value"
    return None, "impasse"


def judge_attack(case: str, attacker: Roll, defender: Roll, jammed: Tuple[int, ...] = ()) -> Tuple[Optional[Roll], str]:
    """Sweep C (Keeper Rulebook p. 103, manoeuvres p. 106): an attack against a Dodge or against fighting back. Two
    failures: no one is hit. Against a Dodge the attacker hits only with the better level; a tie dodges. Against
    fighting back the attacker hits with the same level or better; the defender's better level hits the attacker."""
    a, d = rank(attacker, jammed), rank(defender, jammed)
    if a == 0 and d == 0:
        return None, "no_hit"
    if a == d == _RANK[SuccessLevel.EXTREME]:            # sweep D (Pulp Cthulhu p. 62): Luck down to 01 breaks the tie
        if _lowered_to_01(attacker) and not _lowered_to_01(defender):
            return attacker, "hit"
        if _lowered_to_01(defender) and not _lowered_to_01(attacker):
            return defender, ("dodged" if case == "dodge" else "fought")
    if case == "dodge":
        return (attacker, "hit") if a > d else (defender, "dodged")
    return (attacker, "hit") if a >= d else (defender, "fought")


def _lowered_to_01(roll: Roll) -> bool:
    return bool(roll.luck_spent) and int(roll.effective) == 1


# --- sweep D: Luck on a tied Extreme (Pulp Cthulhu p. 62) ------------------------------------------------------------

@dataclass(frozen=True)
class TieLuck:
    roll: Roll                  # the side the spend would help (the one the tie goes against)
    cost: int                   # Luck to lower its roll to 01
    luck: int                   # its Luck now


def tie_luck(svc: RollService, out: Opposed) -> Optional[TieLuck]:
    """Sweep D (Pulp Cthulhu p. 62): in an attack where both sides hold an Extreme success, a Pulp hero on the side the
    tie goes against (the attacker against a dodge, the defender against fighting back) may spend Luck to lower the
    roll to 01: still an Extreme success, but it beats the other's. None when it is not offered: not that tie, that
    side already spent Luck (fix run FX15L, L-6: the other side's spend does not count) or the winner is already at
    01, a later roll by that hero (L-4), damage was rolled from the result, the side is no Pulp hero with the Luck, the campaign's
    Luck rules forbid it, or the roll's Luck window has passed."""
    if out.combat not in ("dodge", "fight_back") or out.attacker_id is None or out.winner is None:
        return None
    first, second = out.first, out.second
    if not (first.effective_level == second.effective_level == SuccessLevel.EXTREME) or out.jammed:
        return None
    loser = second if out.winner.id == first.id else first
    from cocbot.pulp.insane_failures import luck_refusal
    if luck_refusal(svc.conn, loser):
        return None
    # fix run FX15L, L-6: each side keeps its own once-per-roll spend: the other side's Luck does not take this one away
    if loser.luck_spent or _lowered_to_01(out.winner):
        return None
    if not svc._is_latest(loser):           # fix run FX15L, L-4: the limits ordinary Luck has
        return None
    if loser.investigator_id is None or loser.subject_kind != "skill" or loser.rules.ruleset != "pulp" \
            or loser.luck_scope == "none":
        return None
    from cocbot.combat import damage_rolled
    if damage_rolled(svc.conn, first.id) or damage_rolled(svc.conn, second.id):
        return None
    cost = int(loser.effective) - 1
    luck = svc._current_luck(loser)
    if cost < 1 or luck is None or luck < cost or not svc._spending_allowed_now(loser):
        return None
    if loser.rules.luck_cap and cost > int(loser.rules.luck_cap):
        return None
    if (svc.clock() - _parse_ts(loser.created_at)).total_seconds() > LUCK_WINDOW_SECONDS:
        return None
    from cocbot.characters.service import playing_campaign
    if loser.luck_scope == "personal" and playing_campaign(svc.conn, loser.investigator_id):
        return None
    return TieLuck(loser, cost, int(luck))


def spend_tie_luck(svc: RollService, first_id: int, user_id: object, *, request_id: Optional[object] = None) -> Opposed:
    """Sweep D: the spend tie_luck offers, by the helped side's roller, once (a replay of the request returns the result
    as it stands); the result judged again."""
    from cocbot.characters.service import touch
    conn = svc.conn
    _begin(conn)
    try:
        if request_id is not None and conn.execute("SELECT 1 FROM roll_events WHERE request_id=?",
                                                   (str(request_id),)).fetchone():
            conn.rollback()
            return answered(svc, first_id)  # type: ignore[return-value]
        out = answered(svc, first_id)
        if out is None:
            raise NotFound(Msg("po_not_found"))
        offer = tie_luck(svc, out)
        if offer is None:
            raise InvalidState(Msg("sw_d_tie_gone"))
        roll = offer.roll
        if str(user_id) != str(roll.user_id):
            raise InvalidState(Msg("sw_d_tie_not_yours"))
        if roll.luck_scope != "campaign":
            touch(conn, roll.investigator_id, None)
        cur = conn.execute(
            "UPDATE rolls SET luck_spent=?, effective=1, effective_level=?, state_version=state_version+1, "
            "updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE roll_id=? AND state_version=? AND luck_spent=0",
            (offer.cost, SuccessLevel.EXTREME.name, roll.id, roll.state_version))
        if cur.rowcount != 1:
            raise InvalidState(Msg("roll_changed"))
        before = offer.luck
        if roll.luck_scope == "campaign":
            after = svc.campaigns.spend_luck_in_tx(user_id, roll.campaign_id, roll.investigator_id, offer.cost,
                                                   before, roll.id)
        else:
            cur = conn.execute(
                "UPDATE investigators SET luck=luck-?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                "WHERE investigator_id=? AND owner_user_id=? AND luck=? AND luck>=? AND status <> 'archived'",
                (offer.cost, roll.investigator_id, str(user_id), before, offer.cost))
            if cur.rowcount != 1:
                raise InvalidState(Msg("luck_changed"))
            after = before - offer.cost
        conn.execute(
            "INSERT INTO roll_events (roll_id, actor_user_id, kind, old_effective, new_effective, old_level, "
            "new_level, luck_before, luck_after, request_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (roll.id, str(user_id), "luck_spent", roll.effective, 1, roll.effective_level.name,
             SuccessLevel.EXTREME.name, before, after, None if request_id is None else str(request_id)))
        from cocbot.rolls.improvement import withdraw_unearned      # Luck spent: no tick from this roll
        withdraw_unearned(conn, roll.id)
        back, hh = _other_side(conn, out, roll, user_id, "tie")
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    now = answered(svc, first_id)
    if now is None:
        return now  # type: ignore[return-value]
    return replace(now, ticks_back=(back,) if back else (), hh_back=tuple(hh))


def _other_side(conn, out: Opposed, roll: Roll, user_id: object, why: str):
    """What a side's Luck takes from the other side, in the caller's transaction: the tick it had set and no longer
    earns (fx13c, as the attacker swap takes it) and its Heavy Hitter payment whose hit no longer stands (fx13y).
    Returns (the skill key whose tick went or None, the give-backs)."""
    from cocbot.combat import give_back_heavy_hitter
    from cocbot.rolls.improvement import withdraw_unearned
    other = out.second if roll.id == out.first.id else out.first
    back = withdraw_unearned(conn, other.id)
    return back, give_back_heavy_hitter(conn, [other.id], user_id, why)


def after_side_luck(conn, roll: Roll, user_id: object) -> Optional[dict]:
    """Batch 15, lane L: Luck spent on one side of an opposed roll (RollService.spend_luck, in its transaction): the
    comparison is judged again from the stored results, and what the other side loses by it is taken back, as the
    tie's Luck does. None while the roll is unanswered (the answer reads the new result). Returns {"first",
    "ticks_back", "hh_back"}."""
    first = int(roll.opposed_of)
    out = answered(RollService(conn), first)
    if out is None:
        return None
    back, hh = _other_side(conn, out, roll, user_id, "luck")
    return {"first": first, "ticks_back": (back,) if back else (), "hh_back": tuple(hh)}


def _result(svc: RollService, first_id: int, second_id: int, already: bool = False) -> Opposed:
    first, second = svc._get(first_id), svc._get(second_id)
    from cocbot.combat import attack_case, misses
    jammed = tuple(r.id for r in (first, second) if misses(svc.conn, r))     # fix run FX16 A, FA-1
    case, attacker = attack_case(svc.conn, first, second)  # type: ignore[arg-type]
    from cocbot.pulp import runs
    for side in (first, second):
        if side.subject_key != "dodge":
            continue
        verdict = runs.augmented(svc.conn, side)
        if verdict == runs.WAIT:
            return Opposed(first, second, None, "waiting", already, case, getattr(attacker, "id", None), jammed=jammed)
        if verdict:
            judged = replace(side, effective_level=runs.combat_level(side, verdict))
            if side.id == first.id:
                first = judged
            else:
                second = judged
    if case is None:
        winner, by = compare(first, second, jammed)  # type: ignore[arg-type]
        return Opposed(first, second, winner, by, already, jammed=jammed)  # type: ignore[arg-type]
    if case == "firearm":           # fx12b: no winner, no damage from here: the shooter's own /check decides (K p. 113)
        return Opposed(first, second, None, "firearm", already, "firearm", attacker.id, jammed=jammed)  # type: ignore[arg-type,union-attr]
    from cocbot.combat import assumed_attacker
    assumed = assumed_attacker(svc.conn, first, second)   # fx12b
    if case == "ask":
        return Opposed(first, second, None, "ask", already, "ask", attacker.id, assumed, jammed=jammed)  # type: ignore[arg-type,union-attr]
    defender = second if attacker.id == first.id else first  # type: ignore[union-attr]
    winner, by = judge_attack(case, attacker, defender, jammed)  # type: ignore[arg-type]
    return Opposed(first, second, winner, by, already, case, attacker.id, assumed, jammed=jammed)  # type: ignore[arg-type,union-attr]


def _begin(conn) -> None:
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")


def _refuse_kind(plan: CheckPlan, bp: int) -> None:
    """Not a Sanity or Luck check: neither is opposed (and a Sanity check keeps the Keeper's loss button)."""
    from cocbot.rolls.service import check_typed_dice
    check_typed_dice(plan.target, bp)
    if plan.target.kind == "characteristic" and plan.target.key in ("SAN", "LUCK"):
        raise InvalidState(Msg("po_not_kind"))


def refuse_shot(conn, plan: CheckPlan) -> None:
    """Fix run FX15W, W-1 (Keeper Rulebook p. 113: a firearm roll is not opposed): a firearm or bow roll is never a side
    of an opposed roll, starting or answering. Refused in words pointing to /check, before the weapon question and
    before anything is rolled, so no round is taken."""
    t = plan.target
    if t.kind != "skill":
        return
    from cocbot import combat as C
    if C.family(conn, t.key) in (C.FIREARM, C.BOW):
        raise InvalidState(Msg("fx15w_opposed_shot", skill=t.label))


def _roll(svc: RollService, plan: CheckPlan, user_id, guild_id, channel_id, bonus_penalty: int,
          talents: bool = True, pick=None, open_run: Optional[str] = None) -> Roll:
    """One side, rolled as /check rolls it for that investigator: the automatic talent die included unless the
    starter's /check said talents:False (sweep C). Batch 16, lane T: a run talent's die (cocbot.pulp.runs), and
    ``open_run``, the one declared on this side (declared_run)."""
    from cocbot.pulp.roll_talents import RollTalentService
    if open_run and open_run != "insane_appearance" and plan.target.kind == "characteristic":
        # Both sides already own a transaction. Nest the usual declaration,
        # including the die limit and the one failure draw, inside it.
        from cocbot.pulp.one_tx import Shared
        return RollTalentService(Shared(svc.conn), clock=svc.clock).check(
            plan, user_id, guild_id=guild_id, channel_id=channel_id, bonus_penalty=bonus_penalty,
            talents_on=talents, declare=open_run).roll
    if pick is not None:
        from cocbot.combat_ammo import refuse_empty
        inv = plan.target.investigator
        refuse_empty(svc.conn, inv.id if inv else None, pick, plan.target.key)
    return RollTalentService(svc.conn, clock=svc.clock).roll_auto(plan, user_id, guild_id=guild_id,
                                                                  channel_id=channel_id, bonus_penalty=bonus_penalty,
                                                                  talents_on=talents, pick=pick, open_run=open_run)


def declared_run(conn, plan: CheckPlan, declare: Optional[str], keeper_picked=False) -> Optional[str]:
    """An opposed Dodge can open a run or augment a roll in a standing run."""
    if not (declare and str(declare).strip()):
        return None
    from cocbot.pulp.roll_talents import RollTalentService
    from cocbot.pulp.runs import run_key
    held, effect = RollTalentService(conn).resolve_declare(plan, declare, keeper_picked=keeper_picked)
    if (plan.target.kind == "characteristic" and held.talent.startswith("insane_")
            and effect == "bonus_die" and not held.part.luck):
        return held.talent
    if held.talent == "insane_constitution":
        raise InvalidState(Msg("fx18p_opposed_con"))
    if not run_key(held.talent) and held.talent not in ("insane_skill_augmentation", "insane_appearance"):
        from cocbot.ui.pulp_text import talent_display
        raise InvalidState(Msg("fx18p_opposed", talent=talent_display(held.talent)))
    return held.talent


def start(svc: RollService, plan: CheckPlan, user_id: object, *, guild_id: Optional[object] = None,
          channel_id: Optional[object] = None, bonus_penalty: int = 0, talents: bool = True, pick=None,
          declare: Optional[str] = None, keeper_picked=False) -> Roll:
    """Roll and store the first side (regular difficulty, never private), marked as starting an opposed roll. Batch 15,
    lane W: ``pick``, the weapon picked before it (cocbot.combat_pick). Batch 16, lane T: ``declare`` (declared_run)."""
    if plan.private:
        raise InvalidState(Msg("b16t_po_options"))      # batch 16, lane T: a run talent may be declared now
    _refuse_kind(plan, bonus_penalty)
    refuse_shot(svc.conn, plan)                     # fix run FX15W, W-1
    conn = svc.conn
    _begin(conn)
    try:
        open_run = declared_run(conn, plan, declare, keeper_picked)
        roll = _roll(svc, plan, user_id, guild_id, channel_id, bonus_penalty, talents, pick, open_run)
        conn.execute("UPDATE rolls SET opposed_of=roll_id WHERE roll_id=?", (roll.id,))
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return svc._get(roll.id)  # type: ignore[return-value]


def answered(svc: RollService, first_id: int) -> Optional[Opposed]:
    """The stored result of the opposed roll started by ``first_id``, or None while it is unanswered."""
    r = svc.conn.execute("SELECT roll_id FROM rolls WHERE opposed_of=? AND roll_id<>?",
                         (int(first_id), int(first_id))).fetchone()
    return None if r is None else _result(svc, int(first_id), int(r[0]), already=True)


def answer(svc: RollService, first_id: int, user_id: object, plan_for: Callable[[object], CheckPlan], *,
           guild_id: Optional[object] = None, channel_id: Optional[object] = None,
           bonus_penalty: int = 0, pick=None, declare: Optional[str] = None, keeper_picked=False) -> Opposed:
    """Roll the other side for ``user_id`` with the plan ``plan_for(conn)`` makes (the presser's own investigator, or
    a typed number). Decided in one transaction from what is stored: an opposed roll already answered returns that
    result (``already``); the starter cannot answer; after the window nobody can. A number in a campaign's channel
    is a non-player character's value: only a Keeper or assistant there may type one. Batch 15, lane W: ``pick``, the
    weapon the answering side picked before it (fighting back)."""
    conn = svc.conn
    _begin(conn)
    try:
        first = svc._get(first_id)
        if first is None or first.opposed_of != first.id:
            raise NotFound(Msg("po_not_found"))
        done = answered(svc, first.id)
        if done is not None:
            conn.rollback()
            return done
        if str(user_id) == first.user_id:
            raise InvalidState(Msg("po_own"))
        if (svc.clock() - _parse_ts(first.created_at)).total_seconds() > OPPOSED_WINDOW_SECONDS:
            raise InvalidState(Msg("po_expired"))
        from cocbot.campaigns.standing import require_roll  # closing sweep C, C-2: opened in a campaign since ended
        require_roll(conn, first)
        plan = plan_for(conn)
        _refuse_kind(plan, bonus_penalty)
        refuse_shot(conn, plan)                     # fix run FX15W, W-1
        if plan.target.kind != "numeric" and plan.target.investigator is None:
            raise InvalidState(Msg("po_needs_investigator"))      # a name is the presser's own investigator's value
        if plan.target.kind == "numeric" and plan.campaign is not None and \
                svc.campaigns.role_of(plan.campaign.id, user_id) not in KEEPER_ROLES:
            raise InvalidState(Msg("po_number_keeper"))
        open_run = declared_run(conn, plan, declare, keeper_picked)      # batch 16, lane T: Insanely hard to hit on the Dodge
        second = _roll(svc, plan, user_id, guild_id, channel_id, bonus_penalty, pick=pick, open_run=open_run)
        conn.execute("UPDATE rolls SET opposed_of=? WHERE roll_id=?", (first.id, second.id))
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return _result(svc, first.id, second.id)


def choose_defence(svc: RollService, first_id: int, defence: str, user_id: object) -> Opposed:
    """The Keeper's answer to a typed defence against Fighting or Throw, stored once, and the judged result."""
    from cocbot.combat import set_defence
    if defence not in ("dodge", "fight_back"):
        raise InvalidState(Msg("sw_c_ask_bad"))
    out = answered(svc, first_id)
    if out is None:
        raise NotFound(Msg("po_not_found"))
    if out.by != "ask":
        return out
    set_defence(svc.conn, first_id, defence, user_id)
    return answered(svc, first_id)  # type: ignore[return-value]


def swap_attacker(svc: RollService, first_id: int, user_id: object) -> Tuple[Opposed, bool]:
    """fx12b: a Keeper's "the other side attacked" for an attack whose attacker was taken as the side that started
    (Opposed.assumed "started"): stored once, refused once damage was rolled from it; the re-judged result, and
    whether it was stored now. A tick the old judgement had let a side set and the new one does not is taken back."""
    from cocbot import combat as C
    from cocbot.rolls.improvement import withdraw_unearned
    conn = svc.conn
    out = answered(svc, first_id)
    if out is None:
        raise NotFound(Msg("po_not_found"))
    if out.assumed == "swapped":
        return out, False
    if out.assumed != "started":
        raise InvalidState(Msg("fx12b_swap_not_here"))
    if C.damage_rolled(conn, out.first.id) or C.damage_rolled(conn, out.second.id):
        raise InvalidState(Msg("fx12b_swap_damage_done"))
    _begin(conn)
    try:
        new = C.swap_attacker(conn, first_id, user_id)
        for rid in (out.first.id, out.second.id):
            withdraw_unearned(conn, rid)
        hh = C.give_back_heavy_hitter(conn, (out.first.id, out.second.id), user_id, "swap") if new else []   # fx13y
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    now = answered(svc, first_id)
    return (replace(now, hh_back=tuple(hh)) if now is not None and hh else now), new  # type: ignore[return-value]


__all__ = ["after_side_luck", "answer", "answered", "choose_defence", "compare", "judge_attack", "Opposed", "OPPOSED_WINDOW_SECONDS", "rank",
           "spend_tie_luck", "start", "swap_attacker", "tie_luck", "TieLuck"]
