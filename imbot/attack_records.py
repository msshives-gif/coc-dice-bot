"""An attack as the journal holds it, read only: its tests, its contest, and the events that ended it.

An attack is its attack test (the first reading saved the weapon, the target and the situation), the contest that
names the target's player when the target is aware, the answering test, and up to two closing events: the result
applied to the target's record or declined (kind ``attack`` or ``attack_declined`` on the target), and a Critical
Hit struck back applied to the attacker's or declined (``attack_back``, or ``attack_declined`` on the attacker).
Each closing event's first line is ``attack`` with the attack test's number. A side's Fumble roll is an
``attack_fumble`` event whose first line names the test it is for. None of these events causes a test: a later
Apply must never be shut out by an earlier one (imbot/rolls.py stops Fate on a closed attack itself).
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from engine.table import recovery
from engine.table.records import Comparison

from imbot import attacks, combatants

CLOSING = ("attack", "attack_back", "attack_declined", "attack_manual")
FUMBLE = "attack_fumble"


@dataclass(frozen=True)
class Answered:
    """An answering side that made no test: no defence, a braced shield alone, or no answer in time."""
    kind: str
    chosen: None = None


@dataclass(frozen=True)
class Attack:
    first: int               # the attack test
    record: dict             # what its first reading saved
    attacker: int | None     # the attacking sheet
    target: int
    contest: int | None
    state: str | None        # the contest's state; None for an attack on an unaware target (no contest)
    second: int | None       # the answering test
    kind: str | None         # how it was answered: "unaware" when there is no contest
    attacker_name: str = ""  # the attacking sheet's name as the attack saved it

    @property
    def decided(self):
        """Both sides are known: answered, or an unaware target that makes no answer."""
        return self.contest is None or self.second is not None


def _record(tx, test):
    row = tx.execute("SELECT record FROM test_versions WHERE test_id=? AND version=1", (test,)).fetchone()
    try:
        return json.loads(row[0]) if row else {}
    except ValueError:
        return {}


def of_test(tx, test) -> Attack | None:
    """The attack a test belongs to (its attack test or its answer), or None."""
    row = tx.execute("SELECT contest_id FROM tests WHERE test_id=?", (test,)).fetchone()
    if row is None:
        return None
    if row[0]:
        return of_contest(tx, row[0])
    record = _record(tx, test)
    attack = record.get("attack") if isinstance(record, dict) else None
    if not isinstance(attack, dict):
        return None
    attacker, = tx.execute("SELECT character_id FROM tests WHERE test_id=?", (test,)).fetchone()
    return Attack(test, attack, attacker, attack["target"], None, None, None, "unaware", record.get("character", ""))


def of_contest(tx, contest) -> Attack | None:
    row = tx.execute("SELECT c.first_test_id, c.second_test_id, c.state, t.character_id FROM contests c JOIN tests t "
                     "ON t.test_id=c.first_test_id WHERE c.contest_id=?", (contest,)).fetchone()
    if row is None:
        return None
    first, second, state, attacker = row
    saved = _record(tx, first)
    attack = saved.get("attack") if isinstance(saved, dict) else None
    if not isinstance(attack, dict):
        return None
    kind = _record(tx, second).get("answer", {}).get("kind") if second else None
    return Attack(first, attack, attacker, attack["target"], contest, state, second, kind, saved.get("character", ""))


def attack_of(tx, contest_id):
    """The attack test's number and its saved attack, or (None, None) for any other contest."""
    found = of_contest(tx, contest_id)
    return (found.first, found.record) if found else (None, None)


def _events(tx, kinds, characters):
    marks = ",".join("?" * len(kinds))
    people = [c for c in characters if c is not None]
    if not people:
        return []
    rows = tx.execute(f"SELECT event_id, kind, character_id, lines FROM events WHERE kind IN ({marks}) AND "
                      f"character_id IN ({','.join('?' * len(people))}) ORDER BY event_id", (*kinds, *people))
    return [(event, kind, owner, json.loads(lines)) for event, kind, owner, lines in rows]


def closings(tx, attack: Attack) -> dict:
    """The events that closed the attack's two parts: {"target": (event, kind, lines) or None, "back": ...}."""
    out = {"target": None, "back": None}
    for event, kind, owner, lines in _events(tx, CLOSING, (attack.target, attack.attacker)):
        if not lines or lines[0].get("key") != "attack" or lines[0].get("new") != attack.first:
            continue
        part = "back" if kind == "attack_back" or lines[0].get("asked") == "back" \
            else "target"
        out[part] = out[part] or (event, kind, lines)
    for part, sheet in (("target", attack.target), ("back", attack.attacker)):
        if sheet and not out[part]:
            kind = "attack_" + part
            event = recovery.abandoned(tx, sheet, kind, attack.first)
            manual = recovery.abandoned(tx, sheet, kind + "_manual", attack.first)
            own = event or manual
            other = attack.attacker if part == "target" else attack.target
            # Only a host transfer used to settle both sides together.
            event = own or (other and recovery.abandoned(tx, other, kind, attack.first))
            if event:
                retired = recovery.retirement_reason(tx, event)
                if not retired:
                    out[part] = (event[0], "attack_abandoned", [])
                elif own:
                    prefix = "attack_manual_" if manual else "attack_"
                    out[part] = (event[0], prefix + retired, [])
    return out


def closed(tx, attack: Attack) -> bool:
    """Once either part is applied or declined, both tests are as they were applied: no more Fate."""
    return any(closings(tx, attack).values()) or defeated(tx, attack.target)


def fumbles(tx, test, character) -> list:
    """The Fumble rolls made on this test, as (event, lines)."""
    return [(event, lines) for event, _, _, lines in _events(tx, (FUMBLE,), (character,))
            if lines and lines[0].get("key") == "fumble_of" and lines[0].get("new") == test]


def answer_shield(tx, attack):
    return _record(tx, attack.second).get("answer", {}).get("shield")


def defeated(tx, target):
    found = combatants.card(tx, target)
    if not found or not combatants.defeat_by_count(found):
        return False
    count, = tx.execute("SELECT count(*) FROM im_critical_wounds WHERE character_id=?", (target,)).fetchone()
    return attacks.defeated(count, combatants.allowance(found))


def answer_weapon(tx, second, target):
    """The weapon the answering side opposed with: its saved snapshot, or a card's typed weapon."""
    if second is None:
        return None
    answer = _record(tx, second).get("answer", {})
    if answer.get("weapon"):
        # Older typed parries have no marker. Their answer kind is unique to a card.
        if answer.get("kind") == attacks.CARD_MELEE:
            return dict(answer["weapon"], card=True)
        return answer["weapon"]
    found = combatants.card(tx, target)
    if found and answer.get("kind", "").startswith("m0"):
        return dict(name=found["weapon"] or "", damage=found["damage"], traits=[], card=True)
    return None


def readings(position):
    """(the attack's reading, the answer's reading or None) from a position of either test, as the engine read
    them: the sides of the comparison, or the lone attack test."""
    match = position.comparison
    if isinstance(match, Comparison):
        sides = match.sides
        return (sides[0].detail if sides[0] else None), (sides[1].detail if len(sides) > 1 and sides[1] else None)
    return position.result.detail, None
