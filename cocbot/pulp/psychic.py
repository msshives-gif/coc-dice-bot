"""Lane Np: a psychic power's magic-point cost, paid from the check's "Pay the cost" button (docs/PULP.md 4.4).

The costs are data beside the Psychic Power talent (data/pulp/talents.json, effects.psychic_costs): dice (1D6+1), or
"varies" where the amount depends on the task (the player enters it). A psychic-skill check by a hero holding the
talent, success or failure, offers the button to its roller for 30 minutes (with the talent's power chosen, only
that power's checks: the same decision as the roll's talent line, rules.check_parts) (the roll's other buttons' window). The
bot rolls the cost and lowers magic points: in a campaign through /adjust's writer (cocbot.campaigns.quick_adjust,
the player as actor, posted and logged in the history), otherwise on the sheet. A cost larger than the magic points
left takes nothing yet (lane Ps, p. 83): the hero rolls CON (cocbot.pulp.psychic.settle). On a success magic points go
to 0 and the rest comes off hit points, through the same writer in one transaction (so it sets the wound states any hit
sets); on a failure the hero is marked Unconscious (in a Pulp campaign), the power fails and magic points go to 0. A
failed skill roll still costs (p. 83). Payments stored before lane Ps may record a part still owed.

A pushed roll's button charges the extra cost the reference gives for pushing that power (Clairvoyance); a power with
no such extra gets no button on its pushed roll (the use was paid from the first roll). Our reading.

Once: the payment is stored on the roll (``rolls.psychic_cost_json``, migration 111) in the transaction that lowers the
magic points; that transaction refuses a roll whose chain (the rolls a talent replaced, for the same attempt) already
carries a payment.
"""
from __future__ import annotations

import dataclasses
import json
import re
import sqlite3
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from cocbot.campaigns.quick_adjust import quick_adjust
from cocbot.campaigns.service import CampaignService, resource_max, resource_value
from cocbot.characters.service import InvalidState, NotFound, ValidationError, refuse_if_playing, touch
from cocbot.db import repo_investigators as repo
from cocbot.i18n import Msg
from cocbot.mechanics import dice
from cocbot.pulp import data
from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
from cocbot.rulesets import PULP

TALENT = "psychic_power"
PENDING, PASSED, FAILED = "pending", "passed", "failed"           # lane Ps: Payment.con
VARIES = "varies"
AMOUNT_MAX = 99                     # an entered amount: more than any hero's magic points
_DICE = re.compile(r"^([1-9])D([1-9][0-9]*)(?:\+([1-9][0-9]?))?$")


@dataclass(frozen=True)
class PowerCost:
    skill: str
    cost: str                       # "1D6+1", "5" or "varies"
    push: Optional[int] = None      # the extra cost of a pushed roll, when the reference gives one


def costs() -> Dict[str, PowerCost]:
    t = data.talent(TALENT)
    raw = (t.effects.get("psychic_costs") if t else None) or {}
    return {k: PowerCost(k, str(v["cost"]), v.get("push")) for k, v in raw.items()}


def roll_cost(expr: str) -> Tuple[Tuple[int, ...], int, int]:
    """(the dice rolled, the fixed part, the cost) for "1D6+1" or a number."""
    if expr.isdigit():
        return (), int(expr), int(expr)
    m = _DICE.match(expr)
    if m is None:
        raise ValueError(f"bad cost {expr!r}")
    rolled = tuple(dice.roll_dice(int(m.group(1)), int(m.group(2))))
    mod = int(m.group(3) or 0)
    return rolled, mod, sum(rolled) + mod


@dataclass(frozen=True)
class Payment:
    """A cost paid for one roll, as stored on it."""
    roll_id: int
    user_id: str
    investigator_id: int
    investigator_name: str
    campaign_id: Optional[int]
    skill: str                      # the roll's subject label
    expr: str                       # what was charged: "1D6+1", "5" (a push), or "varies" (entered)
    dice: Tuple[int, ...]
    mod: int
    cost: int
    old: int
    new: int
    at: str
    replayed: bool = False
    # lane Ps: a cost above the magic points left goes to a CON roll ("pending" until it is rolled, then "passed" or
    # "failed"); hp_part is the cost less the magic points left when the cost was known
    con: str = ""
    hp_part: int = 0
    con_roll: Optional[int] = None
    hp_old: Optional[int] = None
    hp_new: Optional[int] = None
    power_failed: bool = False      # the skill roll failed: the power did not work, the cost is still paid

    @property
    def spent(self) -> int:
        return self.old - self.new

    @property
    def owed(self) -> int:
        """What a payment stored before lane Ps left unpaid (a CON-roll payment owes nothing)."""
        return 0 if self.con else max(0, self.cost - self.spent)

    @property
    def pending(self) -> bool:
        return self.con == PENDING


class AlreadyPaid(Exception):
    def __init__(self, payment: Payment):
        super().__init__("already paid")
        self.payment = payment


def stored(conn: sqlite3.Connection, roll_id: int) -> Optional[Payment]:
    r = conn.execute("SELECT psychic_cost_json FROM rolls WHERE roll_id=?", (int(roll_id),)).fetchone()
    if r is None or not r[0]:
        return None
    d = json.loads(r[0])
    d["dice"] = tuple(d.get("dice") or ())
    return Payment(**d)


def paid(conn: sqlite3.Connection, roll) -> Optional[Payment]:
    """The payment on this roll or on a roll of its chain made for the same attempt (a talent replacement)."""
    from cocbot.pulp.roll_talents import chain
    for rid in chain(conn, roll.id):
        r = conn.execute("SELECT attempt FROM rolls WHERE roll_id=?", (rid,)).fetchone()
        if r is not None and r[0] == roll.attempt:
            found = stored(conn, rid)
            if found is not None:
                return found
    return None


def _covers(conn: sqlite3.Connection, roll) -> bool:
    """The hero holds the talent and its cost part is on this roll's skill: the same decision as the roll's talent line
    (rules.check_parts), so with a power chosen only that power's checks, with none chosen yet every psychic skill."""
    from cocbot.pulp.rules import check_parts
    held = [k for k in repo._talent_keys(conn, int(roll.investigator_id)) if k == TALENT]
    auto, manual = check_parts(held, "skill", roll.subject_key)
    return any(h.talent == TALENT for h in (*auto, *manual))


def other_power(conn: sqlite3.Connection, investigator_id: Optional[int], subject_key: Optional[str]) -> Optional[str]:
    """Sweep S, S11: the power the hero's Psychic Power talent names (its skill key) when that is not this psychic skill:
    the talent gives the one power chosen (Pulp Cthulhu p. 25), so another psychic skill is rolled as by a hero without
    the talent. None: not a psychic skill, the talent not held, no power chosen yet, or this is the power."""
    if investigator_id is None or subject_key not in costs():
        return None
    chosen = [getattr(t, "note", None) for t in repo._talent_keys(conn, int(investigator_id)) if t == TALENT]
    chosen = [c for c in chosen if c]
    if not chosen or subject_key in chosen:
        return None
    return chosen[0]


def suspended_use(conn: sqlite3.Connection, investigator_id: Optional[int], subject_key: Optional[str],
                  ruleset: str) -> Optional[Msg]:
    """B10 fix, T6: the refusal of a psychic power's check or cost while the hero holding Psychic Power has its talents
    suspended by Amnesia (amnesia.refusal's words); None: allowed (a hero without the talent is never refused here)."""
    if investigator_id is None or ruleset != PULP or subject_key not in costs():
        return None
    if TALENT not in repo._talent_keys(conn, int(investigator_id)):
        return None
    from cocbot.pulp.amnesia import refusal
    return refusal(conn, int(investigator_id), TALENT)


def charge(roll) -> Optional[str]:
    """What this roll's button charges ("1D6+1", "5", "varies"), or None: not a psychic skill with a cost, or a pushed
    roll of a power with no extra cost for pushing."""
    if roll.subject_kind != "skill" or roll.subject_key not in costs():
        return None
    power = costs()[roll.subject_key]
    if roll.attempt == "pushed":
        return str(power.push) if power.push else None
    return power.cost


def _eligible(conn: sqlite3.Connection, roll) -> bool:
    return (roll is not None and roll.rules.ruleset == PULP and roll.investigator_id is not None
            and roll.luck_scope != "none" and roll.opposed_of is None and charge(roll) is not None
            and _covers(conn, roll))


def _expired(conn: sqlite3.Connection, roll) -> bool:
    from cocbot.rolls.service import RollService, _parse_ts
    return (RollService(conn).clock() - _parse_ts(roll.created_at)).total_seconds() > LUCK_WINDOW_SECONDS


CON = "con"                         # lane Ps: what offer() gives while the cost waits for its CON roll


def offer(conn: sqlite3.Connection, roll) -> Optional[str]:
    """The charge the roll's message offers to pay now, or None; CON while the cost waits for its CON roll."""
    from cocbot.characters.service import playing_campaign
    if not _eligible(conn, roll) or roll.replaced_by is not None:
        return None
    if paid(conn, roll) is None and suspended_use(conn, roll.investigator_id, roll.subject_key, PULP) is not None:
        return None                 # B10 fix, T6: talents suspended: no Pay the cost offered
    done = paid(conn, roll)
    if done is not None:
        return CON if done.pending and not _expired(conn, roll) else None
    if roll.luck_scope == "personal" and playing_campaign(conn, roll.investigator_id):
        return None                 # a participant's MP change only in the campaign's channels
    return None if _expired(conn, roll) else charge(roll)


def _gate(conn: sqlite3.Connection, user_id: object, roll) -> str:
    """Every refusal of a press, in order; AlreadyPaid when the cost is stored. The charge otherwise."""
    if not _eligible(conn, roll):
        raise NotFound(Msg("roll_not_found"))
    from cocbot.campaigns.standing import require_pulp
    require_pulp(conn, roll.campaign_id)
    if str(user_id) != str(roll.user_id):
        raise InvalidState(Msg("nb_not_yours"))
    done = paid(conn, roll)
    if done is not None:
        raise AlreadyPaid(dataclasses.replace(done, replayed=True))
    if roll.replaced_by is not None:
        raise InvalidState(Msg("np_replaced", id=roll.replaced_by))
    if _expired(conn, roll):
        raise InvalidState(Msg("np_expired"))
    why = suspended_use(conn, roll.investigator_id, roll.subject_key, roll.rules.ruleset)
    if why is not None:                 # B10 fix, T6: talents suspended by Amnesia
        raise InvalidState(why)
    return charge(roll)  # type: ignore[return-value]


def _roll(conn: sqlite3.Connection, roll_id: int):
    from cocbot.rolls.service import RollService
    return RollService(conn)._get(int(roll_id))


def _power_failed(conn, roll_id: int, previous: bool = False) -> bool:
    """Read the power under the payment lock, including any Luck spent since the cost was offered."""
    from cocbot.pulp.augment import succeeded
    skill = _roll(conn, roll_id)
    return not succeeded(conn, skill) if skill is not None else previous


def needs_amount(conn: sqlite3.Connection, user_id: object, roll_id: int) -> bool:
    """The press, before anything is rolled: True when the player enters the amount (a cost that varies). Raises the
    refusals (AlreadyPaid included)."""
    return _gate(conn, user_id, _roll(conn, roll_id)) == VARIES


def _store(conn: sqlite3.Connection, p: Payment) -> None:
    d = dict(p.__dict__)
    d.pop("replayed")
    d["dice"] = list(p.dice)
    cur = conn.execute("UPDATE rolls SET psychic_cost_json=? WHERE roll_id=? AND psychic_cost_json IS NULL",
                       (json.dumps(d, ensure_ascii=False, sort_keys=True), p.roll_id))
    if cur.rowcount != 1:                              # cannot happen under the lock; never write half
        raise InvalidState(Msg("np_already"))


def pay(conn: sqlite3.Connection, user_id: object, guild_id: object, channel_id: object, roll_id: int,
        amount: object = None, reason: str = "") -> Payment:
    """Roll the cost (or take the amount entered for a cost that varies) and lower the hero's magic points once.
    The hero is the one the roller acts with here, as the Pulp actions resolve it; it must be the roll's."""
    from cocbot.pulp.service import PulpService
    from cocbot.rolls.service import RollService
    roll = _roll(conn, roll_id)
    expr = _gate(conn, user_id, roll)
    if expr == VARIES:
        text = str(amount or "").strip()
        if not text.isdigit() or not 1 <= int(text) <= AMOUNT_MAX:
            raise ValidationError(Msg("np_amount_invalid", max=AMOUNT_MAX))
        rolled, mod, cost = (), int(text), int(text)
    else:
        rolled, mod, cost = roll_cost(expr)
    stamp = RollService(conn).clock().strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    out: List[Payment] = []

    def record(inv, campaign_id, old: int, new: int) -> None:
        short = cost > old                  # lane Ps: nothing taken; the CON roll decides
        p = Payment(roll.id, str(user_id), int(inv.id), inv.name, campaign_id, roll.subject_label, expr, rolled, mod,
                    cost, old, old if short else new, stamp, con=PENDING if short else "",
                    hp_part=cost - old if short else 0, power_failed=_power_failed(conn, roll_id))
        _store(conn, p)
        out.append(p)

    hero = PulpService(conn).acting_hero(user_id, guild_id, channel_id)
    if hero.inv.id != roll.investigator_id:
        raise InvalidState(Msg("nb_other_hero"))
    if hero.ctx is not None:
        def context(svc: CampaignService):
            ctx = svc.context(user_id, channel_id)
            if ctx is None or ctx.investigator.id != roll.investigator_id:
                raise InvalidState(Msg("nb_other_hero"))
            _gate(svc.conn, user_id, _roll(svc.conn, roll_id))      # again, under the write lock
            mp = resource_value(ctx.investigator, "mp")
            return ctx, int(mp) if mp is not None else 0

        def resolve(svc: CampaignService):
            ctx, mp = context(svc)
            if cost > mp:
                raise _Short()
            return ctx.campaign, ctx.investigator

        def after(svc: CampaignService, camp, inv, changes) -> None:
            old = resource_value(inv, "mp")
            old = int(old) if old is not None else 0
            record(inv, camp.id, old, changes[0].new if changes else old)

        for _ in range(3):                  # the magic points read under the lock decide; a change between retries
            try:
                quick_adjust(conn, user_id, resolve, {"mp": f"-{cost}"}, reason=reason or None, after=after)
                return out[0]
            except _Short:
                pass
            if _hold_pending(conn, lambda: context(CampaignService(conn)), cost, record):
                return out[0]
        raise InvalidState(Msg("ps_busy"))
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        _gate(conn, user_id, _roll(conn, roll_id))
        inv = PulpService(conn).acting_hero(user_id, guild_id, channel_id).inv
        if inv.id != roll.investigator_id:
            raise InvalidState(Msg("nb_other_hero"))
        refuse_if_playing(conn, inv)
        old, top = resource_value(inv, "mp"), resource_max(inv, "mp")
        if old is None or top is None:
            raise InvalidState(Msg("resource_unknown_max", field="MP"))
        old = int(old)                                  # batch 16 N-2: points above the maximum are spent too
        new = old if cost > old else old - cost         # lane Ps: a cost above the points left takes nothing yet
        if new != old:
            touch(conn, inv.id)
            repo.update(conn, inv.id, {"mp_current": new})
        record(inv, None, old, new)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return out[0]


class _Short(Exception):
    """The magic points read under the lock are fewer than the cost: nothing is written by /adjust's writer."""


def _hold_pending(conn: sqlite3.Connection, context, cost: int, record) -> bool:
    """Lane Ps: in its own transaction, store the cost as waiting for its CON roll when the magic points read under
    the lock are fewer than it. False (nothing written): they are enough now."""
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        ctx, mp = context()
        if cost <= mp:
            conn.rollback()
            return False
        record(ctx.investigator, ctx.campaign.id, mp, mp)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return True


def _replace(conn: sqlite3.Connection, p: Payment, was: str = PENDING) -> None:
    """Lane Ps: the settled payment in place of the one waiting for its CON roll (only that one). B14 L-3: was FAILED,
    a failure Luck has made a success."""
    d = dict(p.__dict__)
    d.pop("replayed")
    d["dice"] = list(p.dice)
    cur = conn.execute("UPDATE rolls SET psychic_cost_json=? WHERE roll_id=? AND json_extract(psychic_cost_json, "
                       "'$.con')=?", (json.dumps(d, ensure_ascii=False, sort_keys=True), p.roll_id, was))
    if cur.rowcount != 1:
        raise InvalidState(Msg("ps_settled"))


@dataclass(frozen=True)
class Settled:
    """Lane Ps: the CON roll's outcome as written: the payment, the campaign writer's result (None on a personal
    sheet) and the states the failure set (Unconscious)."""
    payment: Payment
    result: object = None
    states: Tuple = ()


def pending_gate(conn: sqlite3.Connection, user_id: object, roll_id: int) -> Payment:
    """Lane Ps: the payment waiting for this player's CON roll on this roll; AlreadyPaid once it is settled."""
    p = stored(conn, roll_id)
    if p is None:
        raise NotFound(Msg("roll_not_found"))
    if str(user_id) != p.user_id:
        raise InvalidState(Msg("nb_not_yours"))
    if not p.pending:
        raise AlreadyPaid(dataclasses.replace(p, replayed=True))
    skill = _roll(conn, roll_id)        # fix run Y, Y6: a power used while suspended pays nothing, as its use is refused;
    from cocbot.campaigns.standing import require_pulp
    require_pulp(conn, p.campaign_id)
    from cocbot.pulp.amnesia import held_at     # one used before the Amnesia still pays its cost
    if skill is not None and held_at(conn, p.investigator_id, skill.created_at) is not None:
        why = suspended_use(conn, p.investigator_id, skill.subject_key, skill.rules.ruleset)
        if why is not None:
            raise InvalidState(why)
    return p


def is_con_roll(con_roll, p: Payment) -> bool:
    return (con_roll is not None and con_roll.subject_kind == "characteristic"
            and str(con_roll.subject_key or "").lower() == "con" and con_roll.investigator_id == p.investigator_id
            and str(con_roll.user_id) == p.user_id)


def settle(conn: sqlite3.Connection, user_id: object, guild_id: object, channel_id: object, roll_id: int,
           con_roll, reason: str = "") -> Settled:
    """Lane Ps (p. 83): the CON roll for a cost above the magic points left, read once. A success: magic points to 0
    and the rest of the cost off hit points (one hit), in a campaign through /adjust's writer in one transaction
    (logged, revertible, the wound states set). A failure: magic points to 0, Unconscious (in a Pulp campaign; the
    Keeper removes it), no hit points lost. Stored on the roll in the same transaction; a second settle refuses. Whether
    the power works is read from the skill roll as it stands at settling (Luck spent on it after the cost was asked
    counts). A hero already at 0 hit points: nothing more comes off them; the hit-point part is judged as a hit at 0
    (ours), through the same writer."""
    from cocbot.pulp.service import PulpService
    from cocbot.pulp.states import con_failed
    p = pending_gate(conn, user_id, roll_id)
    if not is_con_roll(con_roll, p):
        raise InvalidState(Msg("ps_not_con"))
    passed = bool(con_roll.met)
    out: List[Settled] = []

    def settled(old_mp: int, new_mp: int, hp_old, hp_new) -> Payment:
        return dataclasses.replace(p, old=old_mp, new=new_mp, con=PASSED if passed else FAILED,
                                   con_roll=int(con_roll.id), hp_old=hp_old, hp_new=hp_new,
                                   power_failed=_power_failed(conn, p.roll_id, p.power_failed))

    if p.campaign_id is not None:
        def resolve(svc: CampaignService):
            pending_gate(svc.conn, user_id, roll_id)                    # again, under the write lock
            ctx = svc.context(user_id, channel_id)
            if ctx is None or ctx.campaign.id != p.campaign_id or ctx.investigator.id != p.investigator_id:
                raise InvalidState(Msg("nb_other_hero"))
            return ctx.campaign, ctx.investigator

        def after(svc: CampaignService, camp, inv, changes) -> None:
            mp = resource_value(inv, "mp")
            mp = int(mp) if mp is not None else 0
            hp = next((c for c in changes if c.field == "hp"), None)
            new_mp = next((c.new for c in changes if c.field == "mp"), mp)
            q = settled(mp, new_mp, hp.old if hp else None, hp.new if hp else None)
            from cocbot.pulp import judged as J      # B14 L-3: judged, so Luck can take the failure back
            start = J._top(svc.conn)
            states = () if passed else con_failed(svc, camp.id, inv.id, user_id, None)
            J.record(svc, con_roll, J.PSYCHIC, camp.id, inv.id, start)
            _replace(svc.conn, q)
            out.append(Settled(q, None, states))

        raw = {"mp": "0", "hp": f"-{p.hp_part}"} if passed else {"mp": "0"}
        res = quick_adjust(conn, user_id, resolve, raw, reason=reason or None, after=after)
        return dataclasses.replace(out[0], result=res)
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        pending_gate(conn, user_id, roll_id)
        inv = PulpService(conn).acting_hero(user_id, guild_id, channel_id).inv
        if inv.id != p.investigator_id:
            raise InvalidState(Msg("nb_other_hero"))
        refuse_if_playing(conn, inv)
        mp, top = resource_value(inv, "mp"), resource_max(inv, "mp")
        if mp is None or top is None:
            raise InvalidState(Msg("resource_unknown_max", field="MP"))
        mp = int(mp)                                    # batch 16 N-2: as stored, above the maximum too
        values = {"mp_current": 0}
        hp_old = hp_new = None
        if passed:
            hp_old, _top = PulpService.hit_points(inv)
            hp_new = max(0, hp_old - p.hp_part)
            values["hp_current"] = hp_new
        touch(conn, inv.id)
        repo.update(conn, inv.id, values)
        q = settled(mp, 0, hp_old, hp_new)
        _replace(conn, q)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return Settled(q)


def _paid_by_con(conn: sqlite3.Connection, con_roll_id: int) -> Optional[Payment]:
    r = conn.execute("SELECT roll_id FROM rolls WHERE json_extract(psychic_cost_json, '$.con_roll')=?",
                     (int(con_roll_id),)).fetchone()
    return None if r is None else stored(conn, int(r[0]))


def luck_refusal(conn: sqlite3.Connection, roll) -> Optional[str]:
    """Fix run FX14L, FL-5: why Luck can no longer change a failed cost CON roll (a message code; None: nothing here
    stops it): the magic points its failure took (to p.new) are not what the sheet holds now (the line reverted, or
    changed since), so a settlement from it would start from a state that is gone. Hit points and marks are the
    judged rolls' rule (cocbot.pulp.judged.later_change). Asked before anything is spent."""
    if roll is None or roll.subject_kind != "characteristic" or str(roll.subject_key or "").upper() != "CON":
        return None
    p = _paid_by_con(conn, roll.id)
    if p is None or p.con != FAILED or p.new is None:
        return None
    if p.campaign_id is not None:
        part = CampaignService(conn)._participant(int(p.campaign_id), int(p.investigator_id))
        mp = None if part is None else part.mp
    else:
        r = conn.execute("SELECT mp_current FROM investigators WHERE investigator_id=?", (int(p.investigator_id),)).fetchone()
        mp = None if r is None else r[0]
    return None if mp is not None and int(mp) == int(p.new) else "fx14l_ps_luck_changed"


def luck_resettle(conn: sqlite3.Connection, user_id: object, guild_id: object, channel_id: object, con_roll,
                  reason: str = "") -> Optional[Settled]:
    """B14 L-3 (Pulp Cthulhu p. 83): Luck made a failed cost CON roll a success: the cost is settled from the final
    result. In a campaign the failure's Unconscious has been taken back first (cocbot.pulp.judged.undo; refused while
    anything later stands on the hero's hit points or marks); the rest of the cost then comes off hit points through
    /adjust's writer (one hit, its wound states), and the stored payment says passed. On a personal sheet the hit points
    are lowered on the sheet. None: not such a roll, not a success now, already settled again, or (in a campaign) the
    failure was not taken back. Batch 15 J-1: a successful push of the CON roll settles it the same way, once (con_roll:
    the pushed roll; the payment names its first roll)."""
    from cocbot.pulp import judged as J
    from cocbot.pulp.service import PulpService
    if con_roll is None or not con_roll.met:
        return None
    first = J.first_of(con_roll)
    p = _paid_by_con(conn, first)
    if p is None or p.con != FAILED or not is_con_roll(con_roll, p) or str(user_id) != p.user_id:
        return None
    if p.campaign_id is not None:
        j = J.judged(conn, first)
        if j is None or j.undone_how is None:
            return None
    out: List[Settled] = []

    def settled(hp_old, hp_new) -> Payment:
        return dataclasses.replace(p, con=PASSED, con_roll=int(con_roll.id), hp_old=hp_old, hp_new=hp_new,
                                   power_failed=_power_failed(conn, p.roll_id, p.power_failed))

    if p.campaign_id is not None:
        def resolve(svc: CampaignService):
            q = stored(svc.conn, p.roll_id)                             # again, under the write lock
            if q is None or q.con != FAILED:
                raise InvalidState(Msg("ps_settled"))
            ctx = svc.context(user_id, channel_id)
            if ctx is None or ctx.campaign.id != p.campaign_id or ctx.investigator.id != p.investigator_id:
                raise InvalidState(Msg("nb_other_hero"))
            return ctx.campaign, ctx.investigator

        def after(svc: CampaignService, camp, inv, changes) -> None:
            hp = next((c for c in changes if c.field == "hp"), None)
            q = settled(hp.old if hp else None, hp.new if hp else None)
            _replace(svc.conn, q, FAILED)
            out.append(Settled(q, None, ()))

        res = quick_adjust(conn, user_id, resolve, {"hp": f"-{p.hp_part}"}, reason=reason or None, after=after)
        return dataclasses.replace(out[0], result=res)
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        q0 = stored(conn, p.roll_id)
        if q0 is None or q0.con != FAILED:
            conn.rollback()
            return None
        inv = PulpService(conn).acting_hero(user_id, guild_id, channel_id).inv
        if inv.id != p.investigator_id:
            raise InvalidState(Msg("nb_other_hero"))
        refuse_if_playing(conn, inv)
        hp_old, _top = PulpService.hit_points(inv)
        hp_new = max(0, hp_old - p.hp_part)
        touch(conn, inv.id)
        repo.update(conn, inv.id, {"hp_current": hp_new})
        q = settled(hp_old, hp_new)
        _replace(conn, q, FAILED)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return Settled(q)


__all__ = ["AlreadyPaid", "CON", "FAILED", "PASSED", "PENDING", "Payment", "PowerCost", "Settled", "VARIES", "charge",
           "costs", "is_con_roll", "luck_resettle", "needs_amount", "offer", "paid", "pay", "pending_gate", "roll_cost",
           "settle", "stored"]
