"""What a /pulp table result sets in motion (docs/PULP.md "Table results carried through").

Pure: the entry's own data (data/pulp/tables.json: `dice`, `changes`, `condition`) and the dice rolled for it. The dice an
entry names are rolled when it comes up, after the table's own die, in the order the data lists them. The Discord layer checks
who may act in apps/discord_bot/play/sanity/table_targets.py and applies changes in
apps/discord_bot/play/sanity/table_changes.py.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from cocbot import event_kinds as ek
from cocbot.event_kinds import PULP_BOUT as BOUT_EVENT
from cocbot.pulp import data

CONDITION_ROOM = 40             # cocbot.campaigns.roster.CONDITION_MAX_LEN


@dataclass(frozen=True)
class RolledDice:
    id: str
    roll: str                   # "1D10"
    unit: str
    dice: Tuple[int, ...]
    modifier: int = 0

    @property
    def total(self) -> int:
        return sum(self.dice) + self.modifier


def roll_dice(expr: str, rng) -> Tuple[int, ...]:
    m = re.fullmatch(r"([1-9])D([1-9][0-9]*)", expr)
    if m is None:
        raise ValueError(f"bad dice {expr!r}")
    return tuple(int(rng.randint(1, int(m.group(2)))) for _ in range(int(m.group(1))))


def roll_extras(tr, rng) -> Tuple[RolledDice, ...]:
    """Roll the entry first, then any table-wide dice. A bout's elapsed time is separate from its lasting effects."""
    rolls = [RolledDice(d.id, d.roll, d.unit, roll_dice(d.roll, rng)) for d in tr.entry.dice]
    if tr.table_key in ("bout_summary", "bout_summary_7e") and not any(d.unit == "hours" for d in rolls):
        rolls.append(RolledDice("usual_duration", "1D10", "hours", roll_dice("1D10", rng)))
    elif tr.table_key == "failed_casting":
        # P p. 83 leaves who is affected to the Keeper, without listing exceptions by table number.
        rolls.append(RolledDice("radius", "1D10+5", "yards", roll_dice("1D10", rng), 5))
    return tuple(rolls)


def by_id(rolled: Sequence[RolledDice]) -> Dict[str, RolledDice]:
    return {r.id: r for r in rolled}


@dataclass(frozen=True)
class Change:
    """One change to apply: `delta` to `field`, or `halve` (current HP halved, rounded down: ours)."""
    field: str
    delta: int = 0
    halve: bool = False


def changes(entry: "data.TableEntry", rolled: Sequence[RolledDice]) -> Tuple[Change, ...]:
    got = by_id(rolled)
    out: List[Change] = []
    for c in entry.changes:
        if c.halve:
            out.append(Change(c.field, halve=True))
        elif c.dice in got:
            out.append(Change(c.field, delta=c.sign * got[c.dice].total))
    return tuple(out)


def halved(value: int) -> int:
    return value // 2


def battered_to(halve_from: Optional[int], now: int) -> int:
    """(Pulp Cthulhu p. 76, Keeper Rulebook p. 159): the hit points Battered brings the investigator down
    to: half (rounded down) at onset or, without history, at the bout roll, never below 1
    (ours: the books are silent on a halving that would reach 0, and it is not a hit)."""
    return max(1, halved(int(now if halve_from is None else halve_from)))


def duration(entry: "data.TableEntry", rolled: Sequence[RolledDice]) -> Optional[RolledDice]:
    cond = entry.condition
    if cond is None or not cond.dice:
        return None
    return by_id(rolled).get(cond.dice)


def condition_label(base: str, picked: Optional[str], length: Optional[str]) -> str:
    """The condition's text: the entry's label, the phobia or mania the Keeper typed, the rolled duration
    (already worded), cut to fit the Keeper panel's limit (the label shortened, never the duration)."""
    head = f"{base}: {picked.strip()}" if picked and picked.strip() else base
    tail = f", {length}" if length else ""
    room = CONDITION_ROOM - len(tail)
    if len(head) > room:
        head = head[:max(1, room - 1)] + "…"
    return head + tail


def pick_room(base: str, length: Optional[str]) -> int:
    """How many characters the Keeper may type for the phobia or mania."""
    return max(1, CONDITION_ROOM - len(base) - 2 - (len(length) + 2 if length else 0))


def bout_condition(conn, campaign_id, investigator_id, onset=None, before=None):
    """Pin Battered to the named onset, the insanity behind a repeat bout (sanity_day._bout_again),
    or the latest active mark for a free table roll."""
    args = (campaign_id, investigator_id)
    query = ("SELECT c.condition_id FROM campaign_conditions c LEFT JOIN campaign_events e ON "
             f"e.campaign_id=c.campaign_id AND e.investigator_id=c.investigator_id AND e.kind='{ek.SANITY_INSANITY}' "
             "AND e.old_value=CAST(c.condition_id AS TEXT) WHERE c.campaign_id=? AND c.investigator_id=? "
             "AND c.bot_key IN ('indefinite','temporary','permanent') AND c.removed_at IS NULL ")
    if onset is not None:
        row = conn.execute(query + "AND e.event_id=?", (*args, onset)).fetchone()
    elif before is not None:
        row = conn.execute(query + "AND e.event_id<? ORDER BY CASE c.bot_key WHEN 'permanent' THEN 0 "
                           "WHEN 'indefinite' THEN 1 ELSE 2 END, c.condition_id LIMIT 1", (*args, before)).fetchone()
    else:
        row = conn.execute(query + "ORDER BY c.condition_id DESC LIMIT 1", args).fetchone()
    return row[0] if row else None


def insanity_hp(conn, campaign_id, investigator_id, condition_id, current=None):
    """Read HP at onset. A revert is a change at its own position in History,
    including the reversal that precedes a Tough Guy replacement hit."""
    if condition_id is None:
        return None
    row = conn.execute("SELECT event_id FROM campaign_events WHERE campaign_id=? AND investigator_id=? "
                       f"AND kind='{ek.SANITY_INSANITY}' AND old_value=?",
                       (campaign_id, investigator_id, str(condition_id))).fetchone()
    if not row:
        return None
    args = (campaign_id, investigator_id, row[0])
    changes = (" FROM campaign_events WHERE campaign_id=? AND investigator_id=? AND field='hp' "
               f"AND kind IN ('{ek.RESOURCE}','{ek.PULP_HP}','{ek.REVERT}') AND event_id")
    hp = conn.execute("SELECT old_value" + changes + ">? ORDER BY event_id LIMIT 1", args).fetchone()
    if not hp:
        hp = conn.execute("SELECT new_value" + changes + "<? ORDER BY event_id DESC LIMIT 1", args).fetchone()
    if not hp:
        return current
    return int(hp[0]) if str(hp[0]).isdigit() else None


# --- a declared insane talent that failed and calls for a bout ------------------------------------------------

def bout_due(conn, roll) -> Optional[Tuple[str, "data.Part"]]:
    """(talent key, part): the declared part on this roll's chain whose failure calls for a bout of madness and is due on the roll as
    it stands (the consequence the roll's message shows), for a participant's roll in a campaign; else None."""
    from cocbot.pulp import roll_talents as RT
    if (roll is None or roll.campaign_id is None or roll.investigator_id is None
            or getattr(roll, "luck_scope", None) != "campaign" or roll.replaced_by or roll.pushed_by):
        return None
    if RT.replaced_by(conn, roll.id) is not None:
        return None
    for t in RT.chain_rows(conn, roll.id):
        part = t.part
        if t.how == "declared" and part is not None and part.fail_bout:
            due, _, _ = RT.consequence(part, roll)
            if due:
                return t.talent_key, part
    return None


def bout_key(conn, roll_id: int) -> int:
    """The roll a bout is recorded against: the first roll of the chain (a pushed roll or a replacement shares it), so
    one chain gets one bout."""
    from cocbot.pulp import roll_talents as RT
    return RT.chain(conn, roll_id)[0]


def bout_done(conn, roll_id: int) -> bool:
    return conn.execute("SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=?",
                        (BOUT_EVENT, bout_key(conn, roll_id))).fetchone() is not None


__all__ = ["BOUT_EVENT", "Change", "RolledDice", "bout_condition", "insanity_hp",
           "bout_done", "bout_due", "bout_key", "by_id", "changes", "condition_label",
           "duration", "halved", "pick_room", "roll_dice", "roll_extras"]
