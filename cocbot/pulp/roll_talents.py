"""Talents on a roll (lane T2; docs/PULP.md "Talents in play"): declared before it, applied after it, and the
record of both.

A roll row never changes after its one Luck update, so what a talent did to a roll is kept in its own
append-only table, ``roll_talents`` (migration 105), one row per talent part:

* ``auto``: an automatic talent die, written with the roll (effect bonus_die), or an automatic part the bot did
  not add (effect NULL: talent dice off, or the roll already at the bonus-dice limit);
* ``declared``: a part asked for before the roll with ``/check declare:``, its Luck cost (if any) paid by the writer
  ``/pulp talent_luck`` uses (PulpService), all in the roll's transaction;
* ``applied``: a free manual part applied after the roll with a button. The old roll is not changed: a NEW roll
  row is written, copied from the old one with the changed dice or difficulty, and the row on the new roll
  names the roll it replaces. A chain of rolls is a roll and the rolls it replaces, back to the first.

Every refusal is raised before anything is written; declaring and applying are idempotent by the
interaction id (``request_id``, unique). The message, its re-render after Luck, and ``/rolls`` read these rows.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field, replace
from typing import Dict, FrozenSet, List, Optional, Sequence, Tuple

from cocbot.campaigns.checks import CheckPlan
from cocbot.characters.service import InvalidState
from cocbot.i18n import Msg
from cocbot.mechanics import dice as D
from cocbot.pulp import data
from cocbot.pulp import rules as R
from cocbot.rulesets import PULP

MAX_COMPONENTS = 25            # a Discord message: 5 rows of 5 buttons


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
    """The roll and the rolls it replaces, oldest first. Lane Pp: a pushed roll continues the first roll's chain (it is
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
    withhold = next((t.talent_key for t in chain_rows(conn, roll_id)
                     if t.effect and t.part is not None and t.part.no_improvement), None)
    return {"no_improvement_talent": withhold, "replaces": replaces(conn, roll_id),
            "replaced_by": replaced_by(conn, roll_id)}


def luck_versus(conn: sqlite3.Connection, roll_id: int) -> Optional[int]:
    """B14 L-6 (Pulp Cthulhu p. 77): the number a part declared on this roll stands at (Insane language: the language
    at 75), which Luck on the roll is priced against; None: no such part."""
    return next((int(t.part.versus) for t in rows(conn, roll_id)
                 if t.how == "declared" and t.part is not None and t.part.versus), None)


def consequence(part: data.Part, roll) -> Tuple[bool, Optional[int], int]:
    """Lane T4, W2: (due, versus, number) for a part's failure consequence on this roll as it stands (after Luck; the
    roll that replaced another is judged itself). A part with ``versus`` (Insane language: 75) is judged by the roll's
    number against that value at the roll's required difficulty, not the skill's own target; any other part follows
    the roll's result. Only the consequence follows ``versus``: the roll's result, its record and its improvement
    check follow the skill. Lane T5, Y1/Y2: the one decision for the player's message (declared or not) and the
    Keeper's record."""
    from cocbot.rolls.rules import meets, roll_level
    if getattr(roll, "combined", None) and roll.combined.declared:
        from cocbot.rolls.combined import levels, numbers
        i = roll.combined.declared - 1
        return bool(part.on_fail) and not meets(levels(roll)[i], roll.difficulty), None, numbers(roll)[i]
    number = int(roll.effective)
    if part.versus:
        met = meets(roll_level(number, int(part.versus), roll.difficulty, roll.rules.to_check_rules()), roll.difficulty)
    else:
        met = roll.met
    return bool(part.on_fail) and not met, part.versus, number


def keeper_record(conn: sqlite3.Connection, roll_id: int) -> Optional[str]:
    """Lane T4, W10; lane T5, Y1: what the Keeper's record of a private roll adds, as JSON for
    pulp_text.roll_event_detail, worked out when the history is drawn: each part declared or applied on it and, for a
    replacement, the roll it replaces. A roll that was replaced names the roll that replaced it and carries no
    consequence; otherwise every part declared on the roll's chain is judged by ``consequence`` on the roll as it
    stands now (after Luck, after the applied effect), as the player's message for that roll judges it. None when no
    talent was declared or applied and the roll was not replaced."""
    import json
    later = replaced_by(conn, roll_id)
    own = [t for t in rows(conn, roll_id) if t.how in ("declared", "applied")]
    earlier = [] if later is not None else [t for t in chain_rows(conn, roll_id)
                                            if t.roll_id != int(roll_id) and t.how == "declared"]
    if not own and not earlier and later is None:
        return None
    from cocbot.rolls.service import RollService
    roll = RollService(conn)._get(roll_id)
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
    keeper: bool = False          # lane Tk: the Keeper picks this part's effect (no effect in the value)

    @property
    def value(self) -> str:
        """The ``/check declare:`` value (and what a typed value is read as)."""
        if self.keeper:
            return f"{self.talent_key}:{self.part_id}"
        return f"{self.talent_key}:{self.part_id}:{self.effect}"

    @property
    def part(self) -> Optional[data.Part]:
        return next((p for p in R.talent_parts(self.talent_key) if p.id == self.part_id), None)


ECHO_MAX = 60                  # lane T4, W6: a typed value echoed in a refusal is cut to this many characters


def echo(text: object) -> str:
    """A value the player typed, as a refusal repeats it: at most ECHO_MAX characters."""
    s = str(text or "")
    return s if len(s) <= ECHO_MAX else s[:ECHO_MAX - 1] + "…"


def parse_choice(text: str) -> Tuple[str, str, str]:
    """``talent``, ``talent:part`` or ``talent:part:effect`` -> (talent, part, effect), missing pieces empty."""
    bits = [b.strip().lower() for b in str(text or "").split(":")]
    bits += [""] * (3 - len(bits))
    return bits[0], bits[1], bits[2]


def _choices(held: Sequence[R.HeldPart]) -> List[Choice]:
    """One choice per effect of each manual part; a declare part with no effect (lane T3, V4: the bot records it and
    changes nothing on the dice) is one choice with an empty effect."""
    return [Choice(h.talent, h.part.id, e) for h in held if h.part.mode == "manual"
            for e in (h.part.apply or (("",) if h.part.declare else ()))]


def after_roll_choices(held: Sequence[R.HeldPart], roll) -> List[Choice]:
    """Lane T4, W1: at most one choice per part after the roll, the effect "rules.after_roll_effect" fixes from the
    roll's net dice and required difficulty; lane Tk, K1: none for a part with two effects (rules.keeper_choice)."""
    out = []
    for h in held:
        effect = R.after_roll_effect(h.part.apply, roll.bonus_penalty, roll.difficulty)
        if effect is not None:
            out.append(Choice(h.talent, h.part.id, effect))
    return out


# --- lane Tk, K3: who settles the effect of a part with two effects -------------------------------------------

SETTLE_IMPOSSIBLE, SETTLE_ONE, SETTLE_KEEPER, SETTLE_PLAYER = "impossible", "one", "keeper", "player"


@dataclass(frozen=True)
class Settling:
    who: str                      # SETTLE_IMPOSSIBLE, SETTLE_ONE, SETTLE_KEEPER or SETTLE_PLAYER
    effects: Tuple[str, ...]      # the part's effects possible on this roll, in the data's order


def settle(plan: CheckPlan, part: data.Part, net: int, difficulty: str) -> Settling:
    """Lane Tk, K3: the one decision, for a /check about to be made with a part of two effects (rules.keeper_choice)
    declared, of how its effect is settled. ``net`` and ``difficulty``: the roll as asked, before any talent acts on
    it. No effect possible: refused. One possible: that one, nobody is asked. Two: the Keeper, when the roller plays
    in this channel's campaign (the plan has a campaign context) and that campaign's rule says so (talent_pick
    "keeper"); otherwise the player names it. Lane Kv: a participant cannot hide a roll, so hidden plays no part."""
    effects = tuple(e for e in part.apply if R.effect_possible(e, net, difficulty))
    if not effects:
        return Settling(SETTLE_IMPOSSIBLE, ())
    if len(effects) == 1:
        return Settling(SETTLE_ONE, effects)
    keeper = plan.context is not None and plan.rules.talent_pick == "keeper"
    return Settling(SETTLE_KEEPER if keeper else SETTLE_PLAYER, effects)


@dataclass(frozen=True)
class KeeperAsk:
    """Lane Tk, K5: a /check that waits for a Keeper to pick the effect of a declared part (nothing was rolled)."""
    talent_key: str
    part_id: str
    effects: Tuple[str, ...]
    typed: str = ""               # an effect the player named anyway (not used)
    subject: str = ""             # a combined roll can declare a die for the second subject


class RollStored(Exception):
    """Lane Kv, V8: something failed after a roll's transaction was committed, so the roll is stored. Never a
    refusal: a caller reads a CharacterError or a CheckTargetError as a refusal with nothing written (a Keeper's
    request stays open on one), which is false once the commit is made. Callers answer it with the /rolls warning."""


def _after_commit(roll_id: int, read):
    """The read after a commit: every Exception raised there leaves as RollStored, whatever its class (lane Kv, V8;
    lane Kv2, Z1: no list of classes). A cancellation (a BaseException that is not an Exception) passes as it is."""
    try:
        return read()
    except Exception as e:
        raise RollStored(f"roll #{roll_id} is stored; reading it back failed") from e


class KeeperPicks(Exception):
    """Raised by resolve_declare when a Keeper picks the effect; RollTalentService.check turns it into its outcome."""

    def __init__(self, ask: KeeperAsk, plan=None) -> None:
        self.plan = plan
        super().__init__(ask.talent_key)
        self.ask = ask


def settle_choices(choices: Sequence[Choice], plan: CheckPlan, net: int, difficulty: str) -> List[Choice]:
    """Lane Tk, K4: the ``/check declare:`` entries after settle: for a part with two effects, one entry saying the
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
    and free ones), one choice per effect, and every declare part with no effect (lane T3, V4); with no subject,
    every such part the hero holds that has a check moment. Lane T4, W5: ``can_pay`` False (the hero has no Luck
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


# --- what the message shows -----------------------------------------------------------------------------------

@dataclass(frozen=True)
class TalentDisplay:
    rows: Tuple[RollTalent, ...] = ()                 # the chain's rows, oldest roll first
    roll_dice: Dict[int, int] = field(default_factory=dict)   # net dice count of each roll in the chain
    manual: Tuple[R.HeldPart, ...] = ()               # held manual parts on the subject not used in the chain
    buttons: Tuple[Choice, ...] = ()                  # one button each on the message
    overflow: FrozenSet[Tuple[str, str]] = frozenset()   # parts with a possible effect but no room for a button
    pulp: bool = False


@dataclass(frozen=True)
class CheckOutcome:
    roll: object                  # cocbot.rolls.service.Roll (None when a Keeper is asked first: ``ask``)
    replayed: bool = False
    ask: Optional[KeeperAsk] = None   # lane Tk, K5: nothing rolled; a Keeper picks the declared part's effect
    wound: Optional[tuple] = None     # standard CON follow-up, settled with the roll


@dataclass(frozen=True)
class ApplyOutcome:
    roll: object                  # the new roll
    replaced: int                 # the roll it replaces
    replayed: bool = False
    tick_withdrawn: Optional[str] = None    # lane B3: the skill whose tick the replaced roll had set, taken back


def _auto_die(plan: CheckPlan, net: int, talents_on: bool, conn=None) -> Tuple[int, Tuple[R.HeldPart, ...], bool]:
    """(net dice, the automatic parts on the subject, whether their one bonus die was added): /check's automatic
    talent die, for a Pulp hero within the dice limit. Lane Am: a hero whose talents are suspended gets none (the
    roll's message says why: apps/discord_bot/pulp_next.result_lines)."""
    inv = plan.target.investigator
    auto: Tuple[R.HeldPart, ...] = ()
    if inv is not None and plan.rules.ruleset == PULP:
        talents = inv.talents
        if conn is not None:
            from cocbot.pulp.amnesia import in_force
            talents = in_force(conn, inv.id, talents)
        auto = R.check_parts(talents, plan.target.kind, plan.target.key, plan.target.alias)[0]
    added = bool(auto) and talents_on and net < R.MAX_DICE
    return (net + 1 if added else net), auto, added


def _within(net: int) -> int:
    """Fix FX16T, ZT-2: the net dice held to the roll's limit, once every bonus and penalty die has been counted (a
    bonus die cancels a penalty die before any is dropped)."""
    from cocbot.mechanics.dice import MAX_BONUS_PENALTY_DICE as M
    return max(-M, min(M, int(net)))


class RollTalentService:
    def __init__(self, conn: sqlite3.Connection, clock=None) -> None:
        from cocbot.rolls.service import RollService, _utcnow
        self.conn = conn
        self.clock = clock or _utcnow
        self.rolls = RollService(conn, self.clock)

    # --- shared ---------------------------------------------------------------------------------------------
    def _insert(self, roll_id: int, talent_key: str, part_id: str, how: str, effect: Optional[str], luck: int,
                replaces_id: Optional[int], actor: object, request_id: Optional[object]) -> None:
        self.conn.execute(
            "INSERT INTO roll_talents (roll_id, talent_key, part_id, how, effect, luck_cost, replaces_roll_id, "
            "actor_user_id, request_id) VALUES (?,?,?,?,?,?,?,?,?)",
            (int(roll_id), talent_key, part_id, how, effect, int(luck), replaces_id, str(actor),
             None if request_id is None else str(request_id)))
        from cocbot.pulp import augment
        if how == "declared" and talent_key == augment.TALENT and part_id == augment.PART:
            augment.snapshot(self.conn, roll_id)

    def _prior(self, request_id: Optional[object], user_id: object, how: str) -> Optional[RollTalent]:
        if request_id is None:
            return None
        r = self.conn.execute(f"SELECT {_COLS} FROM roll_talents WHERE request_id=?", (str(request_id),)).fetchone()
        if r is None:
            return None
        row = _row(r)
        if row.actor_user_id != str(user_id) or row.how != how:
            raise InvalidState(Msg("pulp_request_reused"))
        return row

    def _talents(self, investigator_id: Optional[int]) -> Tuple[str, ...]:
        if investigator_id is None:
            return ()
        from cocbot.db import repo_investigators as repo
        inv = repo.get(self.conn, int(investigator_id))
        return tuple(inv.talents) if inv is not None else ()

    def _begin(self) -> None:
        if self.conn.in_transaction:
            self.conn.commit()
        self.conn.execute("BEGIN IMMEDIATE")

    # --- U3: declared before the roll -----------------------------------------------------------------------
    def resolve_declare(self, plan: CheckPlan, text: str, talents: Optional[Sequence[str]] = None, *,
                        net: Optional[int] = None, difficulty: str = "regular", keeper_picked: bool = False
                        ) -> Tuple[R.HeldPart, str]:
        """The held part and effect ``/check declare:`` names for this roll, or the refusal. ``talents``: the hero's
        talents as read now (lane T4, W12: the check runs again inside the roll's transaction); default the plan's.
        The talent may be typed by its key or its name (W7); a typed value echoed in a refusal is cut short (W6).
        Lane Tk: with the roll as asked (``net``, ``difficulty``), a part with two effects is settled by ``settle``;
        where a Keeper settles it, KeeperPicks is raised, unless ``keeper_picked`` (the value carries the Keeper's
        pick, from the request's "Roll with it")."""
        from cocbot.ui.pulp_text import talent_display
        key, part_id, effect = parse_choice(text)
        if plan.rules.ruleset != PULP:
            raise InvalidState(Msg("rt_not_pulp"))
        target = plan.target
        inv = target.investigator
        held_keys = tuple(talents) if talents is not None else (tuple(inv.talents) if inv is not None else ())
        key = R.talent_key_for(key, held_keys) or key
        name = echo(talent_display(key) if key else str(text))
        if inv is None:
            raise InvalidState(Msg("rt_part_not_here", talent=name, subject=target.label))
        if key not in held_keys:
            raise InvalidState(Msg("talent_not_held", key=name))
        from cocbot.pulp.amnesia import refusal as suspended         # lane Am: talents suspended by Amnesia
        why = suspended(self.conn, inv.id, key)
        if why is not None:
            raise InvalidState(why)
        held = [h for h in _declarations(held_keys, target.kind, target.key, target.alias)
                if h.talent == key and _declarable(h.part) and (not part_id or h.part.id == part_id)]
        if not held:
            raise InvalidState(Msg("rt_part_not_here", talent=name, subject=target.label))
        if net is not None and len(held) == 1 and R.keeper_choice(held[0].part.apply):
            return held[0], self._settled(plan, held[0], name, effect, int(net), difficulty, keeper_picked)
        options = _choices(held)
        if effect:
            options = [c for c in options if c.effect == effect]
        if len(options) != 1:
            raise InvalidState(Msg("rt_choose", talent=name,
                                   options=", ".join(f"``{c.value}``" for c in (options or _choices(held)))))
        c = options[0]
        if (key == "insane_appearance" and target.key not in c.part.subjects
                and plan.context is not None and not keeper_picked):
            raise KeeperPicks(KeeperAsk(key, c.part_id, ("bonus_die",)), plan)
        return next(h for h in held if h.part.id == c.part_id), c.effect

    @staticmethod
    def _settled(plan: CheckPlan, held: R.HeldPart, name: str, effect: str, net: int, difficulty: str,
                 keeper_picked: bool) -> str:
        """Lane Tk, K3/K4: the effect of a declared part with two effects, as settle decides, or the refusal."""
        part = held.part
        s = settle(plan, part, net, difficulty)

        def impossible(e: str) -> InvalidState:
            return InvalidState(Msg("rt_impossible", talent=name, effect=Msg(f"pp_apply_{e}")))

        def choose(effects: Sequence[str]) -> InvalidState:
            return InvalidState(Msg("rt_choose", talent=name, options=", ".join(
                f"``{Choice(held.talent, part.id, e).value}``" for e in effects)))
        if s.who == SETTLE_IMPOSSIBLE:
            raise impossible(effect if effect in part.apply else "bonus_die")
        if s.who == SETTLE_KEEPER:
            if keeper_picked and effect in s.effects:
                return effect
            if keeper_picked:
                raise impossible(effect) if effect in part.apply else choose(s.effects)
            raise KeeperPicks(KeeperAsk(held.talent, part.id, s.effects, effect))
        if effect in s.effects:
            return effect
        if effect in part.apply:
            raise impossible(effect)
        if s.who == SETTLE_ONE and not effect:
            return s.effects[0]
        raise choose(s.effects)

    def check(self, plan: CheckPlan, user_id: object, *, guild_id: Optional[object] = None,
              channel_id: Optional[object] = None, bonus_penalty: int = 0, difficulty: str = "regular",
              talents_on: bool = True, declare: Optional[str] = None,
              request_id: Optional[object] = None, expect_rev: Optional[int] = None,
              keeper_picked: bool = False, pick=None, also=None) -> CheckOutcome:
        """/check: the declared part (if any) acts on the roll being made, then the automatic talent die as
        before (at most one, within the limit), then the roll is made; Luck paid, roll and talent rows are written
        in one transaction. A replayed interaction returns the roll it made. A part paid from the personal sheet's
        Luck moves the investigator's revision (docs/PULP.md "Out-of-date screens"); ``expect_rev`` is compared
        then, as for the other Luck actions (play passes none). Lane Tk: a declared part whose effect a Keeper picks
        rolls nothing and returns the question (``ask``); ``keeper_picked`` is set only by the request's "Roll with it",
        whose value carries the Keeper's pick. Batch 15, lane W: ``pick``, the weapon picked before the roll, is stored
        with it (cocbot.combat_pick)."""
        from cocbot.ui.pulp_text import talent_display
        declared: Optional[Tuple[R.HeldPart, str]] = None
        net = int(bonus_penalty)
        asked = (net, difficulty)                  # the roll as asked: what settle reads (lane Tk, K3)
        declare_plan = plan
        if also is not None:
            other_plan = replace(plan, target=replace(plan.target, kind=also.kind, key=also.key, label=also.label,
                                                      value=also.target, alias=also.alias))
        if declare and str(declare).strip():
            prior = self._prior(request_id, user_id, "declared")
            if prior is not None:
                return CheckOutcome(self.rolls.get(user_id, prior.roll_id), replayed=True)
            if also is not None:
                talents = plan.target.investigator.talents
                key, part, effect = parse_choice(declare)
                key = R.talent_key_for(key, talents)
                sides = {side for choice, side in combined_choices(talents, plan.target, also).items()
                         if choice.talent_key == key and (not part or choice.part_id == part)}
                if len(sides) != 1 or effect not in ("", "bonus_die"):
                    raise InvalidState(Msg("fx17d_declare"))
                also = replace(also, declared=sides.pop())
                if also.declared == 2:
                    declare_plan = other_plan
            try:
                declared = self.resolve_declare(declare_plan, declare, net=asked[0], difficulty=asked[1],
                                                keeper_picked=keeper_picked)
            except KeeperPicks as k:
                if also is not None:
                    return CheckOutcome(None, ask=replace(k.ask, effects=("bonus_die",),
                                                          subject=declare_plan.target.label))
                return CheckOutcome(None, ask=k.ask)
            held, effect = declared
            if also is not None and effect != "bonus_die":
                raise InvalidState(Msg("fx17d_declare"))
            if effect:                  # a declare part with no effect changes nothing on the dice (V4)
                if effect == "bonus_die" and not held.part.luck and not R.keeper_choice(held.part.apply):
                    # A free die counts with the automatic modifiers. Never charge Luck for a die that cannot fit.
                    net += 1
                elif R.effect_possible(effect, net, difficulty):
                    net, difficulty = R.with_effect(effect, net, difficulty)
                else:
                    raise InvalidState(Msg("rt_impossible", talent=talent_display(held.talent),
                                           effect=Msg(f"pp_apply_{effect}")))
        if declared is not None and declared[0].part.versus:
            # batch 16 S-6 (Pulp Cthulhu p. 77): a declared part with its own effective skill (Insane language: 75) is
            # the number the whole check is made against: its result, Push, the tick and the Luck price
            import dataclasses
            plan = dataclasses.replace(plan, target=dataclasses.replace(plan.target, value=int(declared[0].part.versus)))
        inv = plan.target.investigator
        self._refuse_suspended_power(plan)
        second_auto = ()
        if also is not None:
            other_net, second_auto, other_added = _auto_die(
                other_plan, net if also.declared == 2 else asked[0], talents_on, self.conn)
            if also.declared == 2:
                net = asked[0]
        net, auto, added = _auto_die(plan, net, talents_on, self.conn)
        if also is not None:
            also = replace(also, bp=_within(other_net), auto=(added, other_added),
                           auto_keys=(tuple(h.talent for h in auto), tuple(h.talent for h in second_auto)))
        from cocbot.pulp import runs as RUNS            # batch 16, lane T: a talent whose die lasts across rolls
        run_open = declared[0].talent if declared is not None and RUNS.run_key(declared[0].talent) else None
        self._begin()
        try:
            if declared is not None:
                # lane T4, W12: held and usable, decided again on the talents as they stand inside the transaction
                try:
                    again = self.resolve_declare(declare_plan, declare, self._talents(inv.id if inv is not None else None),
                                                 net=asked[0], difficulty=asked[1], keeper_picked=keeper_picked)
                except KeeperPicks:
                    raise InvalidState(Msg("pulp_changed")) from None
                if (again[0].talent, again[0].part.id, again[1]) != (declared[0].talent, declared[0].part.id,
                                                                     declared[1]):
                    raise InvalidState(Msg("pulp_changed"))
            luck = 0
            if declared is not None and declared[0].part.luck:
                luck = self._pay(user_id, guild_id, channel_id, inv, declared[0].talent, request_id, expect_rev)
            net, carried = RUNS.carry(self.conn, plan, net, talents_on, user_id, opening=run_open,
                                      die=run_open is None, combined=also is not None)     # fix FX16T, ZT-4
            if carried and declared and declared[0].talent == "insane_skill_augmentation" and not plan.context:
                raise InvalidState(Msg("fx17b2_needs_keeper"))
            capped = (net != _within(net) or (also is not None and other_net != _within(other_net))
                      or bool(carried and not carried.added and not carried.member))
            roll = self.rolls.roll_check(plan, user_id, guild_id=guild_id, channel_id=channel_id,
                                         bonus_penalty=_within(net), raw_bp=net, other_bp=other_net if also else None,
                                         difficulty=difficulty, commit=False, pick=pick, also=also, capped=capped)
            RUNS.record(self.conn, carried, roll.id, user_id, talent_row=run_open is None)
            for h in auto:
                self._insert(roll.id, h.talent, h.part.id, "auto", "bonus_die" if added else None, 0, None, user_id,
                             None)
            for h in second_auto:
                if h not in auto:
                    self._insert(roll.id, h.talent, h.part.id, "auto", "bonus_die" if other_added else None,
                                 0, None, user_id, None)
            if declared is not None:
                self._insert(roll.id, declared[0].talent, declared[0].part.id, "declared", declared[1] or None, luck,
                             None, user_id, request_id)
                if carried and declared[0].talent == "insane_skill_augmentation":
                    self._settle_run(roll, user_id)
                from cocbot.pulp.insane_failures import record
                record(self.conn, roll, declared[0].talent, declared[0].part)
            self._psychic_line(roll, user_id)
        except Exception:
            self.conn.rollback()
            raise
        self.conn.commit()
        return _after_commit(roll.id, lambda: CheckOutcome(self.rolls._get(roll.id)))       # lane Kv, V8

    def roll_auto(self, plan: CheckPlan, user_id: object, *, guild_id: Optional[object] = None,
                  channel_id: Optional[object] = None, bonus_penalty: int = 0, difficulty: str = "regular",
                  talents_on: bool = True, pick=None, rounds: bool = True, open_run: Optional[str] = None,
                  set_run: Optional[int] = None):
        """The roll /check makes with the automatic talent die and nothing else (no declared part, no Luck), inside
        the caller's transaction: a concealed check and both sides of an opposed roll. talents_on=False (sweep C: an
        opposed check's talents:False): no automatic die. Batch 15, lane W: ``pick``, the weapon picked before it. Batch
        16, lane T: the die of a run standing (cocbot.pulp.runs); ``open_run``, the run talent declared on this roll; fix
        FX16T, ZT-1: ``set_run``, the run a set's earlier rolls are part of (this roll joins its record). The bonus and
        penalty dice are counted together first, then held to the limit (ZT-2)."""
        self._refuse_suspended_power(plan)
        looks = open_run == "insane_appearance"
        net, auto, added = _auto_die(plan, int(bonus_penalty) + int(looks), talents_on, self.conn)
        from cocbot.pulp import runs as RUNS
        from cocbot.pulp import augment
        aug = open_run == augment.TALENT
        net, carried = RUNS.carry(self.conn, plan, net, talents_on, user_id,
                                  opening=None if aug or looks else open_run, set_run=set_run)
        if aug and (not carried or not plan.context):
            raise InvalidState(Msg("fx17b2_needs_keeper"))
        roll = self.rolls.roll_check(plan, user_id, guild_id=guild_id, channel_id=channel_id, bonus_penalty=_within(net),
                                     difficulty=difficulty, commit=False, pick=pick, rounds=rounds, raw_bp=net,
                                     capped=net != _within(net) or bool(carried and not carried.added and not carried.member)
                                     or bool(auto and not added and talents_on))
        RUNS.record(self.conn, carried, roll.id, user_id)
        if looks:
            self._insert(roll.id, "insane_appearance", "die", "declared", "bonus_die", 0, None, user_id, None)
        if aug:
            self._insert(roll.id, augment.TALENT, augment.PART, "declared", None, 0, None, user_id, None)
            self._settle_run(roll, user_id)
        for h in auto:
            self._insert(roll.id, h.talent, h.part.id, "auto", "bonus_die" if added else None, 0, None, user_id, None)
        self._psychic_line(roll, user_id)           # B10 fix, T8: concealed and opposed checks too
        return roll

    def _settle_run(self, roll, user_id):
        """Settle augmentation inside the caller's roll, set or contest transaction."""
        from cocbot.pulp import augment
        from cocbot.pulp.one_tx import Shared
        from cocbot.campaigns import sanity_day
        from cocbot.preferences import get_language
        tx = Shared(self.conn)
        augment.settle(tx, roll, user_id)
        event = augment.san_line(tx, roll)
        if event is not None:
            sanity_day.assess(tx, user_id, roll.campaign_id, roll.investigator_id, event, get_language(tx, user_id))

    def extra_dice(self, plan: CheckPlan, talents_on: bool = True, open_run: Optional[str] = None,
                   set_run: Optional[int] = None) -> int:
        """Fix FX16T, ZT-2: the bonus dice roll_auto will add to the roll about to be made (the automatic talent die and
        a run's die), nothing written: automatic fire counts them before a volley's penalty dice raise the difficulty."""
        from cocbot.pulp import runs as RUNS
        auto = 1 if _auto_die(plan, 0, talents_on, self.conn)[2] else 0
        return auto + int(open_run == "insane_appearance") + int(RUNS.ahead(self.conn, plan, talents_on,
                                     opening=open_run if RUNS.run_key(open_run) else None, set_run=set_run))

    def _refuse_suspended_power(self, plan: CheckPlan) -> None:
        """B10 fix, T6: a psychic power's check by a hero holding Psychic Power whose talents Amnesia suspended is
        refused (nothing rolled), in the words of the other talents' refusals."""
        from cocbot.pulp.psychic import suspended_use
        inv = plan.target.investigator
        if inv is None or plan.target.kind != "skill":
            return
        why = suspended_use(self.conn, inv.id, plan.target.key, plan.rules.ruleset)
        if why is not None:
            raise InvalidState(why)

    def _psychic_line(self, roll, user_id: object) -> None:
        """Lane Wn, W4: a campaign roll of a psychic skill without the talent writes a line the Keeper sees (inside
        the roll's transaction); nothing is refused."""
        if roll.campaign_id is None:
            return
        from cocbot.pulp.spend_warnings import PSYCHIC_EVENT, psychic_untalented
        if psychic_untalented(self.conn, roll):
            self.rolls.campaigns._log(roll.campaign_id, user_id, PSYCHIC_EVENT, roll.investigator_id, "skill",
                                      None, roll.subject_label, ref_id=roll.id)

    def _pay(self, user_id, guild_id, channel_id, inv, key: str, request_id, expect_rev: Optional[int] = None) -> int:
        """The declared part's Luck, through the writer /pulp talent_luck uses (pulp_events; personal or campaign
        Luck as it decides), inside the roll's transaction. Outside a campaign: the revision is compared first and moved
        by that writer (touch, once), and a hero playing in a campaign is refused; in its campaign no revision moves."""
        from cocbot.characters.service import check_current
        from cocbot.pulp.service import PulpService
        ps = PulpService(self.conn)
        hero = ps._resolve(user_id, guild_id, channel_id)
        if inv is None or hero.inv.id != inv.id:
            raise InvalidState(Msg("pulp_changed"))
        if hero.ctx is None:              # the personal sheet: an out-of-date screen is told so first (as _run)
            check_current(self.conn, hero.inv.id, expect_rev)
            from cocbot.characters.service import refuse_if_playing
            refuse_if_playing(self.conn, hero.inv)       # a participant's Luck changes in its campaign only
        if hero.rules.ruleset != PULP:
            raise InvalidState(Msg("rt_not_pulp"))
        if hero.inv.luck is None:
            raise InvalidState(Msg("pulp_luck_unknown"))
        terms = ps._talent_spend_terms(hero, int(hero.inv.luck), key)
        ps._apply(user_id, hero, "talent_spend", request_id, ps._outcome(terms, "talent_key"), expect_rev=expect_rev)
        return int(terms["cost"])  # type: ignore[call-overload]

    # --- U4: applied after the roll -------------------------------------------------------------------------
    def refusal(self, roll, talent_key: str, part_id: str, effect: str,
                talents: Optional[Sequence[str]] = None) -> Optional[Msg]:
        """Why this part cannot be applied to this roll now (None: it can). The one decision point for the
        buttons shown and for a press."""
        from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
        from cocbot.rolls.service import _parse_ts
        from cocbot.ui.pulp_text import talent_display
        name = talent_display(talent_key)
        if roll.rules.ruleset != PULP or roll.investigator_id is None:
            return Msg("rt_not_pulp") if roll.rules.ruleset != PULP else \
                Msg("rt_part_not_here", talent=name, subject=roll.subject_label)
        if getattr(roll, "combined", None) is not None:      # batch 16 R: no talent changes a combined roll after it
            return Msg("b16r_no_talent_after")
        from cocbot.campaigns.standing import pulp_changed
        if pulp_changed(self.conn, roll.campaign_id):
            return Msg("fx17c_talent_rules")
        if roll.pushed_by:
            return Msg("push_already", id=roll.pushed_by)
        if roll.replaced_by is not None:
            return Msg("rt_apply_replaced", id=roll.replaced_by)
        from cocbot.rolls.improvement import developed
        if developed(self.conn, roll.id):
            return Msg("fx17c_developed")
        if not self.rolls._is_latest(roll):
            return Msg("rt_apply_not_latest")
        if (self.clock() - _parse_ts(roll.created_at)).total_seconds() > LUCK_WINDOW_SECONDS:
            return Msg("rt_apply_expired")
        if roll.luck_spent:
            return Msg("rt_apply_luck_spent")
        from cocbot.pulp.insane_failures import applied
        if applied(self.conn, roll):
            return Msg("fx17d2_gone")
        if self.conn.execute("SELECT 1 FROM talent_run_choices WHERE roll_id=?",
                             (chain(self.conn, roll.id)[0],)).fetchone():
            return Msg("fx17b2_decided")
        from cocbot.pulp.judged import later_change     # fix run FX12A, A-1: a judged roll, something later stands
        later = later_change(self.conn, roll)
        if later is not None:
            return Msg(later)
        from cocbot.combat import damage_rolled              # fix Z: one attack, one damage roll
        if damage_rolled(self.conn, roll.id):
            return Msg("fx_z_talent_after_damage", talent=name)
        held = tuple(talents) if talents is not None else self._talents(roll.investigator_id)
        if talent_key not in held:
            return Msg("talent_not_held", key=name)
        from cocbot.pulp.amnesia import refusal as suspended         # lane Am: talents suspended by Amnesia
        why = suspended(self.conn, roll.investigator_id, talent_key)
        if why is not None:
            return why
        manual = R.check_parts(held, roll.subject_kind, roll.subject_key)[1]
        part = next((h.part for h in manual if h.talent == talent_key and h.part.id == part_id), None)
        if part is None or not part.apply or part.declare or effect not in part.apply:
            return Msg("rt_part_not_here", talent=name, subject=roll.subject_label)
        if R.keeper_choice(part.apply):
            # lane Tk, K1: a part with two effects is named before the roll (/check declare:), never after it
            return Msg("tk_apply_before_roll", talent=name)
        if any(t.talent_key == talent_key and t.part_id == part_id for t in chain_rows(self.conn, roll.id)):
            return Msg("rt_apply_used", talent=name)
        if not R.effect_possible(effect, roll.bonus_penalty, roll.difficulty):
            return Msg("rt_impossible", talent=name, effect=Msg(f"pp_apply_{effect}"))
        return None

    def apply(self, user_id: object, roll_id: int, talent_key: str, part_id: str, effect: str,
              request_id: Optional[object] = None) -> ApplyOutcome:
        """Apply a free manual part to the caller's roll: a NEW roll row with the changed dice or difficulty and a
        talent row naming the roll it replaces, in one transaction. Raises NotFound for anyone but the roller."""
        self._begin()
        try:
            prior = self._prior(request_id, user_id, "applied")
            if prior is not None:
                self.conn.rollback()
                if prior.replaces_roll_id != int(roll_id):
                    raise InvalidState(Msg("roll_changed"))
                return ApplyOutcome(self.rolls._get(prior.roll_id), int(roll_id), replayed=True)
            old = self.rolls.get(user_id, roll_id)
            from cocbot.campaigns.standing import require_roll      # fix run FX13X, X-1: ended, or the hero gone
            require_roll(self.conn, old)
            why = self.refusal(old, talent_key, part_id, effect)
            if why is not None:
                raise InvalidState(why)
            raw = old.dice.get("raw_bp", old.bonus_penalty)
            raw, difficulty = R.with_effect(effect, raw, old.difficulty)
            net = _within(raw)
            tens = old.dice["tens"]
            if net != old.bonus_penalty:
                extra = D.roll_d10() if old.bonus_penalty >= 0 else None
                tens, net = R.applied_tens(tens, old.bonus_penalty, effect, extra)
            dice = D.bp_candidates_from(int(old.dice["ones"]), tens, net)
            new_id = self.rolls.insert_replacement(old, dice, net, difficulty, raw_bp=raw)
            self._insert(new_id, talent_key, part_id, "applied", effect, 0, old.id, user_id, request_id)
            from cocbot.rolls.improvement import withdraw_unearned      # lane B3: the replaced roll's tick
            withdrawn = withdraw_unearned(self.conn, old.id)
        except Exception:
            if self.conn.in_transaction:
                self.conn.rollback()
            raise
        self.conn.commit()
        return _after_commit(new_id, lambda: ApplyOutcome(self.rolls._get(new_id), old.id,
                                                          tick_withdrawn=withdrawn))  # lane Kv, V8

    # --- U2 / U5: what the message shows --------------------------------------------------------------------
    def display(self, roll, *, luck_eligible: bool = False, room: int = MAX_COMPONENTS) -> TalentDisplay:
        """The talent rows of the roll's chain, the held manual parts on its subject not used in the chain, and
        which of them get a button (the parts ``refusal`` allows, in order, as many as fit beside the Luck button)."""
        ch = chain(self.conn, roll.id)
        rows_ = tuple(t for rid in ch for t in rows(self.conn, rid))
        dice_ = {rid: (roll.bonus_penalty if rid == roll.id else self.rolls._get(rid).bonus_penalty) for rid in ch}
        if roll.rules.ruleset != PULP or roll.investigator_id is None or getattr(roll, "opposed_of", None) \
                or getattr(roll, "combined", None) is not None:
            return TalentDisplay(rows_, dice_)          # lane Po: no after-roll talents on an opposed roll (b16 R: combined)
        from cocbot.pulp.amnesia import in_force            # lane Am: a suspended hero's pulp talents offer nothing
        held = in_force(self.conn, roll.investigator_id, self._talents(roll.investigator_id))
        used = {(t.talent_key, t.part_id) for t in rows_}
        # A shot recorded during a pending ruling received no talent die.
        # Its run line explains why. Do not invite a second declaration.
        from cocbot.pulp.runs import PART
        used.update((key, PART) for key, in self.conn.execute(
            "SELECT talent_key FROM talent_runs JOIN talent_run_rolls USING(run_id) WHERE roll_id=?", (ch[0],)))
        from cocbot.pulp.runs import left_out       # fix FX16T, ZT-3: a run it was left out of says so in its own line
        left = {r.talent_key for r, _ in left_out(self.conn, roll)}
        manual = tuple(h for h in R.check_parts(held, roll.subject_kind, roll.subject_key)[1]
                       if (h.talent, h.part.id) not in used and h.talent not in left)
        possible = [c for c in after_roll_choices([h for h in manual if h.part.apply and not h.part.declare], roll)
                    if self.refusal(roll, c.talent_key, c.part_id, c.effect, held) is None]
        slots = max(0, room - (1 if luck_eligible else 0))
        buttons = tuple(possible[:slots])
        shown = {(c.talent_key, c.part_id) for c in buttons}
        overflow = frozenset((c.talent_key, c.part_id) for c in possible[slots:]) - shown
        return TalentDisplay(rows_, dice_, manual, buttons, overflow, True)


__all__ = ["ApplyOutcome", "CheckOutcome", "Choice", "KeeperAsk", "KeeperPicks", "RollStored", "Settling", "settle",
           "settle_choices", "MAX_COMPONENTS", "RollTalent", "RollTalentService",
           "ECHO_MAX", "after_roll_choices", "consequence", "echo", "keeper_record",
           "TalentDisplay", "chain", "chain_rows", "combined_choices", "declare_choices", "parse_choice", "replaced_by", "replaces",
           "rows", "talent_facts"]
