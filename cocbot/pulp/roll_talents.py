"""Read talent records and replacement chains, then build the choices before and after a roll."""
from __future__ import annotations

import sqlite3
import json
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from cocbot.rolls.outcome import outcome
from cocbot.campaigns.checks import CheckPlan
from cocbot.pulp import data
from cocbot.pulp import rules as R
from engine.text.limits import fit


@dataclass(frozen=True)
class RollTalent:
    id: int
    roll_id: int
    talent_key: str
    part_id: str
    how: str
    effect: Optional[str]
    luck_cost: int
    replaces_roll_id: Optional[int]
    actor_user_id: str
    request_id: Optional[str]
    created_at: str

    @property
    def part(self) -> Optional[data.Part]:
        return next((p for p in R.talent_parts(self.talent_key) if p.id == self.part_id), None)


_COLS = ("row_id, roll_id, talent_key, part_id, how, effect, luck_cost, replaces_roll_id, actor_user_id, request_id, "
         "created_at")


def _row(r) -> RollTalent:
    return RollTalent(int(r[0]), int(r[1]), r[2], r[3], r[4], r[5], int(r[6]), r[7], r[8], r[9], r[10])


def rows(conn: sqlite3.Connection, roll_id: int) -> List[RollTalent]:
    """The talent rows written on one roll, in order."""
    return [_row(r) for r in conn.execute(f"SELECT {_COLS} FROM roll_talents WHERE roll_id=? ORDER BY row_id",
                                          (int(roll_id),))]


def replaces(conn: sqlite3.Connection, roll_id: int) -> Optional[int]:
    r = conn.execute("SELECT replaces_roll_id FROM roll_talents WHERE roll_id=? AND how='applied'",
                     (int(roll_id),)).fetchone()
    return None if r is None else int(r[0])


def replaced_by(conn: sqlite3.Connection, roll_id: int) -> Optional[int]:
    r = conn.execute("SELECT roll_id FROM roll_talents WHERE replaces_roll_id=?", (int(roll_id),)).fetchone()
    return None if r is None else int(r[0])


def chain(conn: sqlite3.Connection, roll_id: int) -> List[int]:
    """The roll and the rolls it replaces, oldest first. A pushed roll continues the first roll's chain (it is
    rolled with that roll's dice, talents included, so the talents shown and used there are this roll's too)."""
    ids = [int(roll_id)]
    while True:
        prev = replaces(conn, ids[-1])
        if prev is None:
            r = conn.execute("SELECT parent_roll_id FROM rolls WHERE roll_id=? AND attempt='pushed'",
                             (ids[-1],)).fetchone()
            prev = None if r is None else int(r[0])
        if prev is None or prev in ids:
            break
        ids.append(prev)
    return list(reversed(ids))


def chain_rows(conn: sqlite3.Connection, roll_id: int) -> List[RollTalent]:
    """Every talent row of the roll's chain, oldest roll first."""
    return [t for rid in chain(conn, roll_id) for t in rows(conn, rid)]


def talent_facts(conn: sqlite3.Connection, roll_id: int) -> Dict[str, object]:
    """What the talent rows say about a roll, for ``Roll`` (the improvement check reads them): the talent whose
    part, used on this roll or a roll it replaces, earns no improvement check; the roll it replaces; the
    roll that replaced it."""
    chain_parts = chain_rows(conn, roll_id)
    withhold = next((t.talent_key for t in chain_parts
                     if t.effect and t.part is not None and t.part.no_improvement), None)
    references = tuple(n for t in chain_parts if t.how == "applied" for n in (t.roll_id, t.replaces_roll_id))
    return {"talent_ids": references, "no_improvement_talent": withhold, "replaces": replaces(conn, roll_id),
            "replaced_by": replaced_by(conn, roll_id)}


def luck_versus(conn: sqlite3.Connection, roll_id: int) -> Optional[int]:
    """(Pulp Cthulhu p. 77): the number a part declared on this roll stands at (Insane language: the language
    at 75), which Luck on the roll is priced against; None: no such part."""
    return next((int(t.part.versus) for t in rows(conn, roll_id)
                 if t.how == "declared" and t.part is not None and t.part.versus), None)


def consequence(part: data.Part, roll) -> Tuple[bool, Optional[int], int]:
    """Failure cost, comparison target and number for both the post and the Keeper record."""
    if not part.on_fail:
        return False, part.versus, roll.effective
    result = outcome(roll, versus=part.versus)
    return not result.talent_passed, result.talent_target, result.talent_number


def keeper_record(conn: sqlite3.Connection, roll_id: int) -> Optional[str]:
    """What the Keeper's record of a private roll adds, as JSON for
    pulp_text.roll_event_detail, worked out when the history is drawn: each part declared or applied on it and, for a
    replacement, the roll it replaces. A roll that was replaced names the roll that replaced it and carries no
    consequence; otherwise every part declared on the roll's chain is judged by ``consequence`` on the roll as it
    stands now (after Luck, after the applied effect), as the player's message for that roll judges it. None when no
    talent was declared or applied and the roll was not replaced."""
    later = replaced_by(conn, roll_id)
    own = [t for t in rows(conn, roll_id) if t.how in ("declared", "applied")]
    earlier = [] if later is not None else [t for t in chain_rows(conn, roll_id)
                                            if t.roll_id != int(roll_id) and t.how == "declared"]
    if not own and not earlier and later is None:
        return None
    from cocbot.rolls.service import RollService
    roll = RollService(conn)._get(roll_id, links=False)
    out = []
    for t in earlier + own:
        part = t.part
        due, versus = False, (part.versus if part is not None else None)
        if later is None and part is not None and roll is not None and not roll.pushed_by:
            due, versus, _ = consequence(part, roll)
        out.append({"talent": t.talent_key, "part": t.part_id, "how": t.how, "effect": t.effect, "roll": t.roll_id,
                    "replaces": t.replaces_roll_id, "due": due, "versus": versus})
    return json.dumps({"roll": int(roll_id), "replaced_by": later, "rows": out}, sort_keys=True)


# --- choices: a part and one of its effects ------------------------------------------------------------------

@dataclass(frozen=True)
class Choice:
    talent_key: str
    part_id: str
    effect: str
    keeper: bool = False          # the Keeper picks this part's effect (no effect in the value)

    @property
    def value(self) -> str:
        """The ``/check declare:`` value (and what a typed value is read as)."""
        if self.keeper:
            return f"{self.talent_key}:{self.part_id}"
        return f"{self.talent_key}:{self.part_id}:{self.effect}"

    @property
    def part(self) -> Optional[data.Part]:
        return next((p for p in R.talent_parts(self.talent_key) if p.id == self.part_id), None)


ECHO_MAX = 60                  # a typed value echoed in a refusal is cut to this many characters


def echo(text: object) -> str:
    """A value the player typed, as a refusal repeats it: at most ECHO_MAX characters."""
    s = str(text or "")
    return fit(s, ECHO_MAX, separators=())


def parse_choice(text: str) -> Tuple[str, str, str]:
    """``talent``, ``talent:part`` or ``talent:part:effect`` -> (talent, part, effect), missing pieces empty."""
    bits = [b.strip().lower() for b in str(text or "").split(":")]
    bits += [""] * (3 - len(bits))
    return bits[0], bits[1], bits[2]


def _choices(held: Sequence[R.HeldPart]) -> List[Choice]:
    """One choice per effect of each manual part; a declare part with no effect (the bot records it and
    changes nothing on the dice) is one choice with an empty effect."""
    return [Choice(h.talent, h.part.id, e) for h in held if h.part.mode == "manual"
            for e in (h.part.apply or (("",) if h.part.declare else ()))]


def after_roll_choices(held: Sequence[R.HeldPart], roll) -> List[Choice]:
    """At most one choice per part after the roll, the effect "rules.after_roll_effect" fixes from the
    roll's net dice and required difficulty; none for a part with two effects (rules.keeper_choice)."""
    out = []
    for h in held:
        effect = R.after_roll_effect(h.part.apply, roll.bonus_penalty, roll.difficulty)
        if effect is not None:
            out.append(Choice(h.talent, h.part.id, effect))
    return out


# --- who settles the effect of a part with two effects -------------------------------------------

SETTLE_IMPOSSIBLE, SETTLE_ONE, SETTLE_KEEPER, SETTLE_PLAYER = "impossible", "one", "keeper", "player"


@dataclass(frozen=True)
class Settling:
    who: str                      # SETTLE_IMPOSSIBLE, SETTLE_ONE, SETTLE_KEEPER or SETTLE_PLAYER
    effects: Tuple[str, ...]      # the part's effects possible on this roll, in the data's order


def settle(plan: CheckPlan, part: data.Part, net: int, difficulty: str) -> Settling:
    """The one decision, for a /check about to be made with a part of two effects (rules.keeper_choice)
    declared, of how its effect is settled. ``net`` and ``difficulty``: the roll as asked, before any talent acts on
    it. No effect possible: refused. One possible: that one, nobody is asked. Two: the Keeper, when the roller plays
    in this channel's campaign (the plan has a campaign context) and that campaign's rule says so (talent_pick
    "keeper"); otherwise the player names it. A participant cannot hide a roll, so hidden plays no part."""
    effects = tuple(e for e in part.apply if R.effect_possible(e, net, difficulty))
    if not effects:
        return Settling(SETTLE_IMPOSSIBLE, ())
    if len(effects) == 1:
        return Settling(SETTLE_ONE, effects)
    keeper = plan.context is not None and plan.rules.talent_pick == "keeper"
    return Settling(SETTLE_KEEPER if keeper else SETTLE_PLAYER, effects)


@dataclass(frozen=True)
class KeeperAsk:
    """A /check that waits for a Keeper to pick the effect of a declared part (nothing was rolled)."""
    talent_key: str
    part_id: str
    effects: Tuple[str, ...]
    typed: str = ""               # an effect the player named anyway (not used)
    subject: str = ""             # a combined roll can declare a die for the second subject


class KeeperPicks(Exception):
    """Raised by resolve_declare when a Keeper picks the effect; RollTalentService.check turns it into its outcome."""

    def __init__(self, ask: KeeperAsk, plan=None) -> None:
        self.plan = plan
        super().__init__(ask.talent_key)
        self.ask = ask


def settle_choices(choices: Sequence[Choice], plan: CheckPlan, net: int, difficulty: str) -> List[Choice]:
    """The ``/check declare:`` entries after settle: for a part with two effects, one entry saying the
    Keeper picks (value without an effect) where the Keeper settles it, its two entries where the player does, the one
    possible effect where only one is, none where none is. Other parts pass unchanged."""
    out: List[Choice] = []
    seen = set()
    for c in choices:
        part = c.part
        if part is None or not R.keeper_choice(part.apply):
            out.append(c)
            continue
        if (c.talent_key, c.part_id) in seen:
            continue
        seen.add((c.talent_key, c.part_id))
        s = settle(plan, part, net, difficulty)
        if s.who == SETTLE_KEEPER:
            out.append(Choice(c.talent_key, c.part_id, "", keeper=True))
        else:
            out.extend(Choice(c.talent_key, c.part_id, e) for e in s.effects)
    return out


def _declarable(part: data.Part) -> bool:
    return part.mode == "manual" and bool(part.apply or part.declare)


def _declarations(keys, kind, key, alias):
    held = list(R.check_parts(keys, kind, key, alias)[1])
    # P 77 gives examples. Keep the extra offer out of the automatic reminders and after-roll buttons.
    if ("insane_appearance" in keys and kind in ("skill", "characteristic")
            and key not in ("SAN", "LUCK") and not any(h.talent == "insane_appearance" for h in held)):
        held.extend(R.HeldPart("insane_appearance", p) for p in R.talent_parts("insane_appearance"))
    return held


def declare_choices(talent_keys: Sequence[str], subject_kind: Optional[str] = None, subject_key: Optional[str] = None,
                    alias: str = "", *, can_pay: bool = True) -> List[Choice]:
    """What ``/check declare:`` offers: every held manual part with ``apply`` on this subject (declare-only parts
    and free ones), one choice per effect, and every declare part with no effect; with no subject,
    every such part the hero holds that has a check moment. ``can_pay`` False (the hero has no Luck
    scope in this channel) leaves out the parts that cost Luck, which /check would refuse there. The caller offers
    nothing at all where the rules in force are not Pulp."""
    if subject_kind is None:
        held = [R.HeldPart(k, p) for k in dict.fromkeys(talent_keys) for p in R.talent_parts(k)
                if _declarable(p) and (p.subjects or data.ANY_SKILL_CHECK in p.on)]
    else:
        held = [h for h in _declarations(talent_keys, subject_kind, subject_key, alias) if _declarable(h.part)]
    return _choices([h for h in held if can_pay or not h.part.luck])


def combined_choices(talents, first, second, can_pay=True):
    """A declaration must name one side unambiguously. Combat runs never join a combined roll."""
    from cocbot.pulp.runs import run_key
    choices = {}
    for i, t in enumerate((first, second), 1):
        for choice in declare_choices(talents, t.kind, t.key, t.alias, can_pay=can_pay):
            if choice.effect == "bonus_die" and not run_key(choice.talent_key):
                if choice.talent_key == "insane_appearance" and choice in choices:
                    # Prefer the printed example if just one side names it. Otherwise use the first
                    # subject for an open-ended request. Two printed examples remain ambiguous.
                    if first.key in choice.part.subjects:
                        if second.key in choice.part.subjects:
                            choices[choice] = None
                    elif second.key in choice.part.subjects:
                        choices[choice] = 2
                    continue
                choices[choice] = i if choice not in choices else None
    return {choice: side for choice, side in choices.items() if side}


__all__ = [
    "Choice", "KeeperAsk", "KeeperPicks", "Settling", "settle", "settle_choices", "RollTalent", "ECHO_MAX",
    "after_roll_choices", "consequence", "echo", "keeper_record", "chain", "chain_rows", "combined_choices",
    "declare_choices", "parse_choice", "replaced_by", "replaces", "rows", "talent_facts",
]
