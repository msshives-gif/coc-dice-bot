"""Numeric cases for percentiles and point accounting."""
from dataclasses import replace
from itertools import product
from pathlib import Path

import pytest

from imbot import advancement as xp
from imbot.content import read_file
from imbot import rules as r


SCORES = (
    (37, 2, 0, 47),  # S1 p. 91
    (37, 4, 1, 62),  # S2 p. 92
    (35, 0, 2, 45),  # S3
    (31, 0, 0, 31),  # S4
)

# Value, dice, keep, selection, difficulty, modifier, sources, adjustment,
# purchases, expected target, reading and signed SL.
CASES = (
    (72, 26, False, None, 0, 0, 0, 0, 0, 0, 72, 26, "+5"),  # P1 p. 187
    (54, 94, False, None, 0, 0, 0, 0, 0, 0, 54, 94, "-4"),  # P2 p. 187
    (35, 42, False, None, 20, 0, 0, 0, 0, 0, 55, 42, "+1"),  # P3 p. 188
    (29, 3, False, None, -30, 0, 0, 0, 0, 0, -1, 3, "+0"),  # P4 p. 188
    (43, 61, False, None, 0, 0, 1, 0, 0, 0, 43, 16, "+3"),  # P5 p. 189
    (56, 72, False, None, 0, 0, 1, 0, 0, 0, 56, 27, "+3"),  # P6 p. 189
    (41, 57, False, None, 0, 0, 0, 0, 0, 0, 41, 57, "-1"),  # P7 p. 190
    (45, 23, False, None, 0, 0, 0, 0, 0, 0, 45, 23, "+2"),  # P8 p. 190
    (54, 35, False, None, 0, 0, 0, 0, 0, 0, 54, 35, "+2"),  # P9 p. 190
    (60, 29, False, None, 0, 0, 0, 0, 0, 0, 60, 29, "+4"),  # P10 p. 190
    (42, 17, False, None, 0, 0, 0, 0, 0, 0, 42, 17, "+3"),  # P11 p. 211
    (60, 78, False, None, 0, 0, 0, 0, 0, 0, 60, 78, "-1"),  # P12 p. 211
    (40, 23, False, None, 0, 0, 0, 0, 0, 0, 40, 23, "+2"),  # P13 p. 212
    (55, 34, False, None, -10, 0, 0, 0, 0, 0, 45, 34, "+1"),  # P14 p. 161
    (54, 41, False, None, -10, 0, 0, 0, 0, 0, 44, 41, "+0"),  # W1
    (54, 46, False, None, -10, 0, 0, 0, 0, 0, 44, 46, "-0"),  # W2
    (54, 46, False, None, -10, 0, 0, 0, 1, 0, 44, 46, "+1"),  # W3
    (54, 53, False, None, -10, 0, 0, 0, 1, 0, 44, 53, "+0"),  # W4
    (54, 41, False, None, -10, 0, 0, 0, -1, 0, 44, 41, "-1"),  # W5
    (50, 57, False, None, 0, 10, 0, 0, 0, 0, 60, 57, "+1"),  # W6
    (90, 97, False, None, 20, 0, 0, 0, 0, 0, 110, 97, "-0"),  # W7
    (97, 100, False, None, 0, 0, 0, 0, 0, 0, 97, 100, "-0"),  # W8
    (76, 100, False, None, 20, 0, 0, 0, 0, 0, 96, 100, "-0"),  # W9
    (75, 96, False, None, 20, 0, 0, 0, 0, 0, 95, 96, "-0"),  # W10
    (75, 100, False, None, 20, 0, 0, 0, 0, 0, 95, 100, "-1"),  # W11
    (45, 100, False, None, 0, 0, 0, 0, 0, 0, 45, 100, "-6"),  # W12
    (45, 96, False, None, 0, 0, 0, 0, 0, 0, 45, 96, "-5"),  # W13
    (45, 96, False, None, 0, 0, 0, 0, 2, 0, 45, 96, "-3"),  # W14
    (45, 96, False, None, 0, 0, 0, 0, 6, 0, 45, 96, "-0"),  # W15
    (97, 97, False, None, 0, 0, 0, 0, 1, 0, 97, 97, "-0"),  # W16
    (60, 4, False, None, 0, 0, 0, 0, 0, 0, 60, 4, "+6"),  # W17
    (60, 4, False, None, 0, 0, 0, 0, -2, 0, 60, 4, "+4"),  # W18
    (60, 4, False, None, 0, 0, 0, 0, -7, 0, 60, 4, "+0"),  # W19
    (23, 4, False, None, -20, 0, 0, 0, 0, 0, 3, 4, "+0"),  # W20
    (23, 4, False, None, -20, 0, 0, 0, -1, 0, 3, 4, "+0"),  # W21
    (23, 4, False, None, -20, 0, 0, 0, 1, 0, 3, 4, "+1"),  # W22
    (23, 5, False, None, -30, 0, 0, 0, 0, 0, -7, 5, "+0"),  # W23
    (23, 6, False, None, -30, 0, 0, 0, 0, 0, -7, 6, "-0"),  # W24
    (23, 50, False, None, -30, 0, 0, 0, 0, 0, -7, 50, "-5"),  # W25
    (22, 14, False, None, -30, 0, 0, 2, 0, 0, -18, 41, "-5"),  # W26
    (22, 3, False, None, -30, 0, 0, 2, 0, 0, -18, 30, "-4"),  # W27
    (40, 35, False, None, 0, 0, 2, 0, 0, 0, 50, 35, "+2"),  # W28
    (40, 62, False, None, 0, 0, 3, 1, 0, 0, 50, 26, "+3"),  # W29
    (40, 62, False, None, 0, 0, 1, 1, 0, 0, 40, 62, "-2"),  # W30
    (40, 26, False, None, 0, 0, 1, 3, 0, 0, 30, 62, "-3"),  # W31
    (23, 50, False, None, -20, 0, 1, 0, 0, 0, 3, 5, "+0"),  # W32
    (90, 69, False, None, 20, 0, 0, 1, 0, 0, 110, 96, "-0"),  # W33
    (45, 100, False, None, 0, 0, 1, 0, 0, 0, 45, 100, "-6"),  # W34
    (45, 10, False, None, 0, 0, 1, 0, 0, 0, 45, 1, "+4"),  # W35
    (45, 1, False, None, 0, 0, 0, 1, 0, 0, 45, 10, "+3"),  # W36
    (45, 33, False, None, 0, 0, 0, 1, 0, 0, 45, 33, "+1"),  # W37
    (54, 41, True, None, 0, 0, 1, 0, 0, 0, 54, 41, "+1"),  # W38
    (38, 94, False, None, 0, 0, 1, 0, 0, 0, 38, 49, "-1"),  # W39
    (38, 94, False, 5, 0, 0, 1, 0, 0, 0, 38, 5, "+3"),  # W40
    (38, None, False, 5, 0, 0, 0, 1, 0, 0, 38, 5, "+3"),  # W41
    (40, None, False, 5, 0, 0, 0, 2, 0, 0, 30, 5, "+3"),  # W42
    (23, 50, False, 1, -30, 0, 0, 0, 0, 0, -7, 1, "+0"),  # W43
    (48, 71, False, 11, 0, 0, 0, 0, 1, 0, 48, 11, "+4"),  # W44
    (54, 46, False, None, -10, 0, 0, 0, -1, 0, 44, 46, "-1"),  # W45
    (54, 46, False, None, -10, 0, 0, 0, -1, 1, 44, 46, "+0"),  # W46
    (23, 4, False, None, -20, 0, 0, 0, -1, 1, 3, 4, "+1"),  # W47
    (60, 41, False, None, -10, 0, 1, 0, 0, 0, 50, 14, "+4"),  # W48
    (60, 41, True, None, -10, 0, 1, 0, 0, 0, 50, 41, "+1"),  # W49
)

DUELS = (
    (42, "+3", 60, "-1", "first", 4),  # C1 p. 211
    (41, "-1", 45, "+2", "second", 3),  # C2 p. 190
    (54, "+2", 60, "+4", "second", 2),  # C3 p. 190
    (40, "-1", 50, "-3", "first", 2),  # C4 p. 190
    (35, "-3", 35, "-6", "first", 3),  # C5 p. 213
    (44, "+0", 44, "-0", "first", 0),  # C6
    (50, "-0", 20, "+0", "second", 0),  # C7
    (42, "+3", 60, "+3", "second", 0),  # C8
    (44, "-0", 52, "-0", "second", 0),  # C9
    (45, "+3", 45, "+3", "gm", None),  # C10
    (75, "+6", 35, "+3*", "second", 1),  # C11
    (50, "+1", 58, "+5*", "second", 4),  # C12
    (65, "+6*", 35, "+3*", "first", 3),  # C13
    (35, "+3*", 35, "+3*", "gm", None),  # C14
)

LEDGER = (
    ("spend", (3, 3, 0), (3, 2, 0)),  # F1
    ("burn", (3, 2, 0), (2, 1, 0)),  # F2
    ("session", (2, 1, 0), (2, 2, 0)),  # F3
    ("spend", (3, 0, 0), None),  # F4
    ("burn", (3, 0, 0), None),  # F5
    ("now", (3, 1, 1), (3, 0, 1)),  # F6
    ("spend", (3, 0, 1), (3, 0, 0)),  # F7
    ("burn", (3, 0, 1), None),  # F8
    ("session", (3, 0, 1), (3, 3, 1)),  # F9
    ("burn", (1, 1, 0), (0, 0, 0)),  # F10
    ("session", (0, 0, 0), (0, 0, 0)),  # F11
    ("extra", (3, 1, 1), (3, 1, 0)),  # F12
    ("burn", (3, 1, 0), (2, 0, 0)),  # F13
    ("total +1", (3, 3, 0), (4, 3, 0)),  # F14
    ("session", (4, 3, 0), (4, 4, 0)),  # F15
    ("burn", (4, 4, 0), (3, 3, 0)),  # F16
    ("total -1", (3, 3, 0), (2, 2, 0)),  # F17
    ("clear", (3, 2, 1), (0, 0, 0)),  # F18
)


def test_values():
    for score, skill, focus, expected in SCORES:
        assert r.advanced(r.advanced(score, skill), focus) == expected
    assert r.advanced(None, 3) is None


def test_examples():
    for value, dice, keep, pick, difficulty, mod, a, b, typed, buys, target, number, expected in CASES:
        reading = r.evaluate(r.Inputs(value, difficulty, mod, a, b), dice, chosen=pick,
                             kept=keep, typed=typed, bought=buys)
        assert (reading.target, reading.number, str(reading.final)) == (target, number, expected)
    assert str(r.adjust(r.Level(-3, False), 3, 70)) == "+0"  # p. 187
    assert str(r.adjustments(r.Level(0, False), 46, 0, 0)) == "-0"
    assert str(r.adjustments(r.Level(0, False), 46, -1, 1)) == "+0"


def test_sources():
    for a, d, net, extra, delta, face in (
        (1, 0, 1, 0, 0, 16), (3, 1, 2, 1, 10, 16), (2, 2, 0, 0, 0, 61),
        (0, 1, -1, 0, 0, 61), (1, 4, -3, -2, -20, 61),
    ):
        item = r.evaluate(r.Inputs(33, advantage=a, disadvantage=d), 61 if net >= 0 else 16)
        assert (a-d, item.spare, item.target-33, item.number) == (net, extra, delta, face)
    assert r.reverse(58) == 85  # p. 191
    assert r.percentile(10, 10) == 100
    assert r.percentile(10, 4) == 4
    assert r.percentile(7, 10) == 70


def test_doubles():
    for n in (99, 100):
        hit = r.evaluate(r.Inputs(90, kind="attack"), n)
        assert hit.double and hit.fumble and hit.combat_word == "fumble"
    plain = r.evaluate(r.Inputs(30), 44)
    assert plain.double and not plain.fumble and plain.combat_word is None
    assert r.evaluate(r.Inputs(40, kind="attack"), 44).combat_word == "fumble"
    assert r.evaluate(r.Inputs(44, kind="attack"), 44).combat_word == "critical"
    assert r.evaluate(r.Inputs(44, kind="attack"), 44, typed=-1).combat_word == "fumble"
    assert r.evaluate(r.Inputs(40, kind="manifesting"), None, chosen=33).combat_word == "critical"
    assert not r.evaluate(r.Inputs(40, kind="attack"), 96).double


def test_opposed():
    def side(level, target):
        return replace(r.evaluate(r.Inputs(38, modifier=target-38), 42),
                       final=r.Level(int(level.rstrip("*")), level.startswith("+")))

    for x, a, y, b, winner, margin in DUELS:
        promises = tuple(k for k, s in (("first", a), ("second", b)) if s.endswith("*"))
        result = r.compare(side(a, x), side(b, y), promises)
        assert (result[0], result[2]) == (winner, margin)
    assert r.compare(side("+6", 75), side("+3", 35), ("second",)) == ("second", "promise", 1)


def test_restrictions_and_fate():
    """Check the signed levels before and after one purchase, including the melee reread."""
    from imbot import attack_apply, attacks
    from imbot.attack_records import Attack

    record = {"weapon": {"group": "melee"}, "situation": {"unaware": False}}
    other = r.evaluate(r.Inputs(40), 62)  # -2 SL
    restrictions = ({}, {"cap": 2}, {"limit": 8}, {"fail": True}, {"cap": 2, "limit": 8}, {"cap": 0})
    contexts = ("plain", "opposed", attacks.DODGE, attacks.NONE, attacks.UNANSWERED)
    # Each cell gives both signed readings: without and with a purchase. A forced
    # failure also forbids the purchase even when the numerical SL would improve.
    expected = {
        20: ("+2 +3", "+2 +2", "-0 -0", "-0 -0", "-0 -0", "+0 +0"),
        2:  ("+4 +5", "+2 +2", "+4 +5", "-0 -0", "+2 +2", "+0 +0"),
        85: ("-4 -3", "-4 -3", "-4 -3", "-4 -3", "-4 -3", "-4 -3"),
        58: ("-1 +0", "-1 +0", "-1 -0", "-1 -0", "-1 -0", "-1 +0"),
        42: ("-0 +1", "-0 +1", "-0 -0", "-0 -0", "-0 -0", "-0 +0"),
        24: ("+2 +3", "+2 +2", "-0 -0", "-0 -0", "-0 -0", "+0 +0"),
        33: ("+1 +2", "+1 +2", "-0 -0", "-0 -0", "-0 -0", "+0 +0"),
        99: ("-5 -4", "-5 -4", "-5 -4", "-5 -4", "-5 -4", "-5 -4"),
        40: ("+0 +1", "+0 +1", "-0 -0", "-0 -0", "-0 -0", "+0 +0"),
        4:  ("+4 +5", "+2 +2", "+4 +5", "-0 -0", "+2 +2", "+0 +0"),
    }
    throws = ((20, 2), (85, 58), (42, 24), (33, 33), (99, 99), (40, 4))
    for (column, limits), (dice, reversed_dice), kind in product(enumerate(restrictions), throws, contexts):
        defended = kind == attacks.DODGE
        melee = kind not in ("plain", "opposed")
        inputs = r.Inputs(40, kind="attack" if melee else "ordinary")
        number = reversed_dice if melee and not defended else dice
        levels = expected[number][column].split()
        context = limits, dice, kind
        for bought, level in enumerate(levels):
            reading = r.evaluate(inputs, dice, limits=limits, bought=bought)
            if melee:
                attack = Attack(1, record, 3, 4, 5, "answered", 2, kind)
                reading, result = attack_apply.verdict(attack, reading, other if defended else None)
                if defended:
                    assert result.hit == (int(level) > -2), context
            elif kind == "opposed":
                winner, _, _ = r.compare(reading, other, ())
                assert (winner == "first") == (int(level) > -2), context
            assert reading.number == number, context
            assert reading.final == (int(level), level.startswith("+")), context
            if not bought:
                assert r.can_buy(reading) == (column != 3 and levels[0] != levels[1]), context

    from types import SimpleNamespace
    from imbot.history import State

    typed = ("+1", "+1", "-0", "-0", "-0", "+0")
    with_talent = ("+3", "+2", "-0", "-0", "-0", "+0")
    for limits, first, wanted in zip(restrictions, typed, with_talent, strict=True):
        state = State(r.Inputs(40), 2, r.PROFILE, thrown=58, notes=({"sl": 2},),
                      effects=tuple(dict(op=k, value=v) for k, v in limits.items()))
        assert state.reading().final == (int(first), first.startswith("+"))
        state.apply(SimpleNamespace(kind="adjust", record={"talent": 0}))
        assert state.reading().final == (int(wanted), wanted.startswith("+"))


def test_fate():
    for op, start, expected in LEDGER:
        fate = r.Fate(*start)
        try:
            if op == "session":
                result = fate.session()
            elif op.startswith("total"):
                result = fate.correct(fate.total + int(op[6:]), fate.now, fate.extra)
            elif op == "clear":
                result = fate.correct(0, 0, 0)
            else:
                if op == "spend":
                    op = "now" if fate.now else "extra"
                result = fate.pay(op)
        except ValueError:
            result = None
        assert result == expected, (start, op)
    assert set(r.Fate(2, 1, 1).sources()) == {"now", "extra"}


def test_order_and_adjustments():
    for target in range(-60, 161):
        previous = None
        for number in range(1, 101):
            base = r.base_level(target, number)
            if target < 5 and number <= 5:
                assert base == (0, True)  # p. 188
            if target >= 96 and number >= 96:
                assert base == (0, False)
            if previous is not None:
                assert previous >= base
            previous = base
            for shift in (-200, -2, -1, 0, 1, 2, 200):
                changed = r.adjust(base, shift, number)
                if number <= 5 or number >= 96:
                    assert changed.passed == (number <= 5)
                raised = r.adjust(changed, 1, number)
                if number >= 96 and changed.n == 0:
                    assert raised == changed
                else:
                    assert raised.score == changed.score + 1
            d = r.evaluate(r.Inputs(target), number)
            assert r.can_buy(d) == (number < 96 or base.n != 0)


def test_patron_on_current_reading(monkeypatch):
    """904ad7f2 adds patron SL after typed SL and purchases, preserving signed zero."""
    from types import SimpleNamespace
    from imbot import influence

    monkeypatch.setattr(influence, "rate", lambda: 2)
    monkeypatch.setattr(influence, "result_line", lambda d, level: "")
    rows = [SimpleNamespace(id=i, cells=("Hill", i), contact=False) for i in (-1, 0, 1)]
    for number, target, typed, bought in product(range(1, 101), (3, 44, 98), (-2, 0, 2), (0, 1)):
        for limits in (None, {"cap": 3}, {"fail": True}):
            d = r.evaluate(r.Inputs(target), number, typed=typed, bought=bought, limits=limits)
            for row in rows:
                answer = influence.adjusted(d, row)
                if limits:
                    if "cap" in limits:
                        assert answer["sl"] <= 3
                    else:
                        assert not answer["passed"]
                    continue
                # Independent live arithmetic from the displayed score. Automatic
                # results can move only on their own side of zero.
                delta = 2 * row.cells[1]
                total = d.final.score + delta
                expected = {
                    "low": (max(0, total), True),
                    "high": (min(0, total), False),
                    None: (total, total >= 0),
                }[d.band] if delta else d.final
                assert (answer["sl"], answer["passed"]) == expected, (number, target, typed, bought, delta)


def test_wounds():
    from imbot import wounds as w
    # p. 88: StrB 5 + 2 × TghB 4 + WilB 6; p. 50: a bonus is the tens digit.
    assert (w.maximum(52, 43, 61), w.allowance(43), w.initiative(27, 31), w.maximum(None, 43, 61)) == (19, 4, 5, None)
    # p. 215: 14 of 19 and 8 Damage reach the maximum with 3 excess, which the Severity Roll adds.
    assert w.suffer(14, 19, 8) == w.Hit(19, 3, True, True) and w.severity(4, 3) == 7
    # p. 215: at the maximum all the Damage is excess, and brings one more Critical Wound.
    assert w.suffer(19, 19, 3) == w.Hit(19, 3, True, True)
    # p. 215 margin: Wounds already above a lowered maximum are not this hit's excess.
    assert w.suffer(30, 19, 1) == w.Hit(19, 1, True, True) and w.suffer(30, 19, 0, critical_hit=True).excess == 0
    # p. 214: reaching the maximum exactly brings no Critical Wound; p. 215: a Critical Hit brings one below it.
    assert w.suffer(11, 19, 8) == w.Hit(19, 0, True, False) and w.suffer(2, 19, 0, critical_hit=True).critical
    # p. 215 margin, p. 356: a row that lists no treatment never counts; W29: Dying past the allowance.
    assert w.untreated([(True, 0), (True, 1), (False, 0), (True, 0)]) == 2
    assert not w.dying(4, 4) and w.dying(5, 4) and not w.dying(9, None)
    assert w.heal(3, 7) == 0  # p. 219
    # p. 356: the first gain is the first step, the next is one up; W25: the last step stays.
    assert [w.gain(None, 2), w.gain(1, 2), w.gain(2, 2), w.gain(2, 3), w.gain(None, 1)] == [1, 2, 2, 3, 1]


@pytest.fixture(scope="module")
def installation():
    return read_file(Path(__file__).with_name("im_fixture.json"))


def test_advancement(installation):
    data = installation
    # p. 90. Price the new score at a band edge, even on the first paid step.
    assert xp.characteristic_price(data, 43) == 11
    assert xp.characteristic_price(data, 44) == 17
    assert xp.characteristic_price(data, 59) == 29
    for old in (60, 64):
        with pytest.raises(xp.Limit, match="xp_maximum"):
            xp.characteristic_price(data, old)
    # pp. 90–92. Granted advances count for the next ordinal. A full parent is independent.
    assert xp.training_price(data, 2) == 23
    assert xp.training_price(data, 3) == 37
    with pytest.raises(xp.Limit, match="xp_full"):
        xp.training_price(data, 4)
    # Facilities and a first-step price overlap. The mutation changes only the named skill.
    assert xp.alternatives(data, "Kiting", "Tails", 0) == {"School": 3, "Sky atlas": 4}
    assert xp.alternatives(data, "Kiting", "Tails", 1) == {"School": 3}
    assert xp.alternatives(data, "Chiming", "", 2) == {"Heavy boots": 69}
    assert not xp.alternatives(data, "Chiming", "Lilt", 0)
    # pp. 90, 102. A second allowed taking costs the full price again.
    assert xp.talent_price(data, xp.Talent(True, 1, 2)) == 43
    with pytest.raises(xp.Limit, match="xp_requirement"):
        xp.talent_price(data, xp.Talent(False))
    with pytest.raises(xp.Limit, match="xp_repeat"):
        xp.talent_price(data, xp.Talent(True, 1))


def test_gear(installation):
    """Weapon profiles, armour by location and encumbrance, on the invented fixture's items."""
    from imbot import gear as g
    data = installation.armoury

    def weapon(key, **changes):
        e = data["weapons"][key]
        row = dict(entry=key, type=e["type"], damage=e["damage"], bonus=e["bonus"], range=e["range"],
                   magazine=e["magazine"], traits=e["traits"], encumbrance=e["encumbrance"], qualities=[],
                   modifications=[], ammunition="", powered=1)
        return g.profile({**row, **changes}, {"Ti": 52}, data)

    base = weapon("pinwheel")
    assert (base.damage, base.range, base.magazine, base.traits) == (7, "Garden", 3, ("Fizz (5)", "Smudge (Inky)"))
    assert weapon("pinwheel", powered=0).traits == ("Smudge (Inky)",)  # p. 126, W32: switched off
    # pp. 121–122: a quality's SL and Encumbrance (never below 0), and the trait it brings.
    feathered = weapon("pinwheel", qualities=["Gilded", "Feathered"])
    assert (feathered.sl, feathered.encumbrance, feathered.traits[-1]) == (2, 0, "Sticky")
    # pp. 133–134: ammunition's Damage, range and half magazine (rounded up); W36 the higher Fizz stays;
    # W37 the weapon keeps its traits, except the one the ammunition takes from this weapon only.
    loaded = weapon("pinwheel", ammunition="glitter-pellets")
    assert (loaded.damage, loaded.range, loaded.magazine, loaded.traits) == (10, "Horizon", 2, ("Fizz (5)",))
    other = weapon("pinwheel", entry="", ammunition="glitter-pellets")
    assert other.traits == ("Fizz (5)", "Smudge (Inky)")
    # pp. 137–138: a sight's range steps stop at the last band (W10) and remove a trait; a support attachment
    # multiplies the magazine and weighs; a combat attachment raises a rating, or gives it at that rating.
    fitted = weapon("pinwheel", modifications=["brass-funnel", "spare-spring", "hat-pin"])
    assert (fitted.sl, fitted.range, fitted.magazine, fitted.encumbrance) == (1, "Horizon", 9, 4)
    assert fitted.traits == ("Fizz (8)", "Smudge (Inky)")
    assert weapon("rolled-newspaper", modifications=["hat-pin", "brass-funnel"]).traits == ("Fizz (3)",)
    # p. 123: melee Damage adds the wielder's bonus (Tide 52 gives 5); a blank score leaves it unknown.
    paper = weapon("rolled-newspaper")
    assert (paper.damage, paper.written) == (6, "1+TiB")
    assert g.profile({**dict(entry="", type="", damage=1, bonus=["Sp"], range="", magazine=None, traits=[],
                             encumbrance=1, qualities=[], modifications=[], ammunition="", powered=1)},
                     {}, data)[0::7] == (None, "Sp")

    def piece(n, key, **changes):
        e = data["armour"][key]
        row = dict(armour_id=n, type=e["type"], areas=e["areas"], armour=e["armour"], traits=e["traits"],
                   qualities=[], rend="", worn=1, outer=0, powered=1, worn_encumbrance=e["worn"],
                   carried_encumbrance=e["carried"] or e["worn"])
        return {**row, **changes}

    places = ("Banner", "Drum", "Lantern", "Spool")
    hat, suit, cosy = piece(1, "woolly-hat"), piece(2, "boiler-suit"), piece(3, "tea-cosy")
    cover = g.by_location([hat, suit, cosy], places, data)
    # W15 (owner, 23 Dec): every piece worn at a location adds up, the plain ones listed first.
    assert {p: c.total for p, c in cover.items()} == {"Banner": 7, "Drum": 8, "Lantern": 7, "Spool": 8}
    assert cover["Banner"].pieces == (2, 1)
    # pp. 121–122: a flaw lowers armour to no less than 1 and can take away the adding trait; W16: wear
    # losses count only where they were taken.
    creaky = g.by_location([piece(1, "woolly-hat", qualities=["Creaky"], rend="Lantern 1")], places, data)
    assert (creaky["Banner"].total, creaky["Lantern"].total) == (1, 0) and not g.stacks(
        piece(1, "woolly-hat", qualities=["Creaky"]), data)
    assert g.by_location([piece(2, "boiler-suit", qualities=["Gilded"])], places, data)["Drum"].total == 6
    # pp. 139–141: worn or carried weight; a powered suit switched on weighs 0 (p. 140).
    assert [g.weight(p, data) for p in (suit, {**suit, "powered": 0}, {**suit, "worn": 0}, cosy)] == [0, 6, 9, 2]
    # p. 122: a worn item counts one less; each one carried counts.
    assert g.item_weight(dict(encumbrance=2, worn=1, quantity=1)) == 1
    assert g.item_weight(dict(encumbrance=4, worn=0, quantity=3)) == 12
    # p. 122: StrB + TghB; p. 143, W44: one worn bag's addition counts.
    assert (g.limit(52, 43, []), g.limit(52, 43, [5, 5]), g.limit(None, 43, [])) == (9, 14, None)
    # p. 122, W43: at the limit nothing; above it the first condition; above twice it both.
    assert [g.state(t, 9) for t in (9, 10, 18, 19)] == [0, 1, 1, 2] and g.state(50, None) == 0
    # W31: a reload needs a magazine, a spare, and room; p. 137: a multiplied magazine takes that many spares.
    assert [g.reload(None, 0, 1), g.reload(3, 0, 0), g.reload(3, 3, 1), g.reload(3, 1, 1), g.reload(9, 0, 2, needs=3),
            g.reload(3, 0, 1, quantity=0)] == ["no_magazine", "no_spare", "full", None, "no_spare", "none_carried"]
    assert g.spares_needed(dict(modifications=["spare-spring"]), data) == 3
    # W16 (owner, 23 Dec): the piece marked as worn over the others; with no single mark, the player picks.
    assert g.outer_choices((2, 1), [hat, suit]) == (2, 1)
    assert g.outer_choices((2, 1), [{**hat, "outer": 1}, suit]) == (1,)
    assert g.outer_choices((2, 1), [{**hat, "outer": 1}, {**suit, "outer": 1}]) == (2, 1)
    # p. 137: what a modification fits, by group, type and traits.
    paper = dict(type="Paper", magazine=None, range="")
    assert g.fitting_problem(paper, [], data["modifications"]["brass-funnel"], data) == "kind"
    assert g.fitting_problem(dict(type="Clockwork", magazine=3, range="Garden"), ["Smudge (Inky)"],
                             data["modifications"]["brass-funnel"], data) == "traits"
    assert g.fitting_problem(paper, [], data["modifications"]["hat-pin"], data) == ""
    assert g.damage_text(4, ["Ti", "Sp"]) == "4+TiB/SpB" and g.damage_text(None, ["Ti"]) == "–"  # PG 79
    # p. 136: an explosive listed for two specialisations is fired by a launcher of either.
    catapult, soda = data["weapons"]["catapult"], data["weapons"]["soda-bottle"]
    assert g.launches(catapult, soda, data) and not g.launches(catapult, data["weapons"]["pinwheel"], data)
    assert g.launches(catapult, {**soda, "specialisation": "", "also": ["Tails"]}, data)
    # p. 138: the GM's discretion reaches the group and traits; a listed type always holds.
    assert g.fitting_problem(paper, [], data["modifications"]["spare-spring"], data) == "type"
    # p. 130: a launcher fires what it is loaded with; the thrown range of the load does not come with it.
    fired = weapon("catapult", ammunition="soda-bottle")
    assert (fired.damage, fired.range, fired.traits) == (None, "Horizon", ("Smudge (Damp)",))


def test_attacks():
    """The attack read on the book's worked examples, with invented hit locations (imbot/attacks.py)."""
    from imbot import attacks as a
    locate = {7: "Drum", 3: "Banner", 5: "Spool"}.get

    def read(value, dice, advantage=0):
        return r.evaluate(r.Inputs(value, kind="attack", advantage=advantage), dice)

    # p. 211: Melee 42 rolls 17 (+3) against 60 rolling 78 (−1): the attack wins by 4, Damage 3 + StrB 3 + 4 = 10,
    # the units digit 7 names the location, and Armour 2 there leaves 8 Wounds.
    out = a.outcome("melee", read(42, 17), read(60, 78), "m1")
    assert (out.hit, out.sl, out.winner, out.critical_hit, out.retaliation) == (True, 4, "first", False, False)
    assert a.damage(3 + 3, out.sl) == 10 and a.location_for(17, "", False, None, locate) == ("Drum", "Drum", False)
    assert 10 - a.effective_armour(2, 0, 0) == 8
    # p. 212: Ranged 40 rolls 23 (+2), not opposed: 5 + 2 = 7 Damage at the units digit's location.
    out = a.outcome("ranged", read(40, 23), None, a.NONE)
    assert (out.hit, out.sl) == (True, 2) and a.damage(5, out.sl) == 7
    # p. 212: a dodge that succeeds takes its SL off the attack's; an attack left at no positive SL has missed.
    assert a.outcome("ranged", read(40, 23), read(40, 14), a.DODGE).why == "dodged"
    assert a.outcome("ranged", read(40, 23), read(40, 34), a.DODGE)[:2] == (True, 1)
    assert a.outcome("ranged", read(40, 23), read(30, 54), a.DODGE)[:2] == (True, 2)  # a failed dodge does nothing
    # W7 (owner, 23 Dec): reduced to +0 misses; +0 against +0 reduced nothing, so the higher skill wins (a hit at
    # +0) and equal skill is the GM's; a burned Fate point's number wins by at least 1 SL (p. 220).
    assert a.dodge(2, 2, 40, 40) == ("miss", None) and a.dodge(0, 0, 50, 40) == ("hit", 0)
    assert a.dodge(0, 0, 40, 50) == ("miss", None) and a.dodge(0, 0, 40, 40) == ("gm", None)
    assert a.outcome("ranged", read(40, 40), read(40, 40), a.DODGE).why == "dodge_tie"
    assert a.outcome("ranged", read(40, 23), read(40, 14), a.DODGE, promised=("first",))[:2] == (True, 1)
    assert a.outcome("ranged", read(40, 23), read(40, 34), a.DODGE, promised=("second",)).why == "dodged"
    assert not a.outcome("ranged", read(40, 33), read(40, 24), a.DODGE).critical_hit  # W5: dodged away entirely
    # p. 213: a defender's Melee Critical (33, +1) against a winning attack (+2) deals a Critical Hit back, no
    # Damage (W3); the attacker's own Critical on a lost contest is a Critical Wound alone (W4).
    out = a.outcome("melee", read(45, 23), read(42, 33), "m1")
    assert (out.winner, out.retaliation, out.defender_won, out.margin) == ("first", True, False, 1)
    lost = a.outcome("melee", read(42, 33), read(45, 23), "m1")
    assert (lost.hit, lost.critical_hit, lost.defender_won) == (False, True, True)
    assert not a.outcome("melee", read(45, 23), read(42, 33), a.DODGE).retaliation  # only a Melee defence strikes back
    # p. 213: 66 is a Fumble at −3 that still wins against −6.
    attack = read(35, 66)
    assert a.fumble(attack) and a.outcome("melee", attack, read(35, 91), "m1").winner == "first"
    # p. 215: a Critical Hit's location is a fresh roll unless the attack chose one (W2).
    assert a.location_for(17, "", True, lambda: 5, locate) == ("Spool", "Drum", True)
    assert a.location_for(17, "Banner", True, lambda: 5, locate) == ("Banner", "Drum", False)
    assert a.location_for(33, "", True, lambda: 5, locate) == ("Spool", "Banner", True)  # p. 220
    # p. 213: a tie at equal skill keeps both independent Criticals for the GM's verdict.
    tie = a.outcome("melee", read(40, 33), read(40, 33), "m1")
    assert (tie.winner, tie.critical_hit, tie.retaliation, tie.hit) == ("gm", True, True, False)
    # The answers, shields bound to the choice (p. 142, W17); Dodge and No defence first; no brace within the Zone.
    kinds = [k for k, *_ in a.kinds("melee", True, melee_weapons=((7, "x"),), shields=((9, "Lid"),))]
    assert kinds == ["dodge", "none", "m7", "m7s9"] and a.parse("m7s9") == ("melee", 7, 9)
    assert [k for k, *_ in a.kinds("ranged", True, shields=((9, "Lid"),))] == ["dodge", "db9", "b9", "none"]
    assert [k for k, *_ in a.kinds("ranged", True, shields=((9, "Lid"),), brace=False)] == ["dodge", "none"]
    # p. 211, W6: no defence in melee reads like a ranged attack; W8: a tie on SL won on the skill is a hit for +0.
    assert a.outcome("melee", read(42, 17), None, a.NONE)[:2] == (True, 3)
    assert a.outcome("melee", read(49, 40), read(45, 40), "m1")[:3] == (True, 0, "won")
    # W14 (owner, 23 Dec): piercing off the worn Armour and a braced shield (never below 0), then doubled, then
    # Cover added untouched. Astra's case (4 worn, 2 shield, 3 piercing, doubled, 3 cover) is 9.
    assert a.effective_armour(4, 3, 2, pierces=3, blunted=True) == 9 and a.effective_armour(1, 2, 0, pierces=5) == 2
    # W18, W19: the rolled Protection still comes off at the Overload, and the field collapses; every source.
    assert a.field_stops(4, 12, 10) == (8, True) and a.field_applies("attack") and a.field_applies("hazard")
    # p. 125 (W16): wear only where the attack Wounded; p. 142 (W17): a used shield breaks, the blow goes on only
    # past its rating.
    assert a.wears(1, 1) and not a.wears(1, 0) and a.shield_breaks(True, 3, 2) == (True, True)
    assert a.shield_breaks(True, 1, 2) == (True, False) and a.shield_breaks(False, 3, 2) == (False, True)
    # pp. 123–125: rounds used; a Volley weapon fires a single shot for nothing; an overcharge doubles.
    assert [a.rounds(6), a.rounds(6, volley_kind=True), a.rounds(6, rapid=2), a.rounds(6, burst=True, overcharge=True)] \
        == [1, 0, 2, 2] and a.rounds(None) is None
    # W9, W10: beyond the band is Disadvantage; Aim steps it up; the last band reaches any distance.
    bands = ("Elbow", "Garden", "Hill", "Horizon")
    assert a.beyond(bands, "Garden", "Hill", False) and not a.beyond(bands, "Garden", "Hill", True)
    assert not a.beyond(bands, "Horizon", "Horizon", False) and a.half(7) == 4  # W21: half, rounded up
