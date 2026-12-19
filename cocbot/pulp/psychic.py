"""Lane Np: a psychic power's magic-point cost, paid from the check's "Pay the cost" button (docs/PULP.md 4.4).

The costs are data beside the Psychic Power talent (data/pulp/talents.json, effects.psychic_costs): dice (1D6+1), or
"varies" where the amount depends on the task (the player enters it). A psychic-skill check by a hero holding the
talent, success or failure, offers the button to its roller for 30 minutes (with the talent's power chosen, only
that power's checks: the same decision as the roll's talent line, rules.check_parts) (the roll's other buttons' window). The
bot rolls the cost and lowers magic points: in a campaign through /adjust's writer (cocbot.campaigns.quick_adjust,
the player as actor, posted and logged in the history), otherwise on the sheet. A cost larger than the magic points
left spends what there is and records the rest as still owed; what an unpaid cost does is the Keeper's.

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

    @property
    def spent(self) -> int:
        return self.old - self.new

    @property
    def owed(self) -> int:
        return max(0, self.cost - self.spent)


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


def offer(conn: sqlite3.Connection, roll) -> Optional[str]:
    """The charge the roll's message offers to pay now, or None."""
    from cocbot.characters.service import playing_campaign
    if not _eligible(conn, roll) or roll.replaced_by is not None or paid(conn, roll) is not None:
        return None
    if roll.luck_scope == "personal" and playing_campaign(conn, roll.investigator_id):
        return None                 # a participant's MP change only in the campaign's channels
    return None if _expired(conn, roll) else charge(roll)


def _gate(conn: sqlite3.Connection, user_id: object, roll) -> str:
    """Every refusal of a press, in order; AlreadyPaid when the cost is stored. The charge otherwise."""
    if not _eligible(conn, roll):
        raise NotFound(Msg("roll_not_found"))
    if str(user_id) != str(roll.user_id):
        raise InvalidState(Msg("nb_not_yours"))
    done = paid(conn, roll)
    if done is not None:
        raise AlreadyPaid(dataclasses.replace(done, replayed=True))
    if roll.replaced_by is not None:
        raise InvalidState(Msg("np_replaced", id=roll.replaced_by))
    if _expired(conn, roll):
        raise InvalidState(Msg("np_expired"))
    return charge(roll)  # type: ignore[return-value]


def _roll(conn: sqlite3.Connection, roll_id: int):
    from cocbot.rolls.service import RollService
    return RollService(conn)._get(int(roll_id))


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
        p = Payment(roll.id, str(user_id), int(inv.id), inv.name, campaign_id, roll.subject_label, expr, rolled, mod,
                    cost, old, new, stamp)
        _store(conn, p)
        out.append(p)

    hero = PulpService(conn).acting_hero(user_id, guild_id, channel_id)
    if hero.inv.id != roll.investigator_id:
        raise InvalidState(Msg("nb_other_hero"))
    if hero.ctx is not None:
        def resolve(svc: CampaignService):
            ctx = svc.context(user_id, channel_id)
            if ctx is None or ctx.investigator.id != roll.investigator_id:
                raise InvalidState(Msg("nb_other_hero"))
            _gate(svc.conn, user_id, _roll(svc.conn, roll_id))      # again, under the write lock
            return ctx.campaign, ctx.investigator

        def after(svc: CampaignService, camp, inv, changes) -> None:
            old = resource_value(inv, "mp")
            old = int(old) if old is not None else 0
            record(inv, camp.id, old, changes[0].new if changes else old)

        quick_adjust(conn, user_id, resolve, {"mp": f"-{cost}"}, reason=reason or None, after=after)
        return out[0]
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
        old = min(int(old), int(top))
        new = max(0, old - cost)
        if new != old:
            touch(conn, inv.id)
            repo.update(conn, inv.id, {"mp_current": new})
        record(inv, None, old, new)
    except Exception:
        conn.rollback()
        raise
    conn.commit()
    return out[0]


__all__ = ["AlreadyPaid", "Payment", "PowerCost", "VARIES", "charge", "costs", "needs_amount", "offer", "paid", "pay",
           "roll_cost", "stored"]
