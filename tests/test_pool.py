"""Invented dice, including two with the same number of faces."""
from dataclasses import replace
import json

import pytest

from engine.rolling import pool
from engine.table.records import Throw


KINDS = {
    "fir": pool.Kind("fir", 2, ((), (("seed", 2), ("bud", 1)))),
    "ash": pool.Kind("ash", 2, ((("wind", 1),), (("frost", 1), ("leaf", 1)))),
}
RULES = (("also", "bud", "leaf", 1), ("cancel", "leaf", "wind", "growth"),
         ("cancel", "seed", "frost", "crop"))


def test_reading():
    build = pool.Build()
    build.add("fir", 1, "sapling")
    build.add("ash", 1, "tree")
    draws = (Throw(2, (2,)), Throw(2, (1,)))
    feed = iter(draws)

    def draw(count, sides):
        assert (count, sides) == (1, 2)
        return list(next(feed).faces)

    dice = pool.throw(build, KINDS, draw)
    fixed = (("frost", 1), ("frost", 1))
    raw, net = pool.combine(dice, fixed, pool.Rules(KINDS, RULES))
    assert raw == {"bud": 1, "seed": 2, "wind": 1, "frost": 2}
    assert net == {"growth": 0, "crop": 0, "bud": 1} and net["absent"] == 0
    reading = pool.Reading("a" * 64, 1, KINDS, tuple(build.trace), dice, fixed, RULES,
                           raw, net, {"passed": False}, {"fir": "Fir"})
    saved = pool.from_record(json.loads(json.dumps(pool.to_record(reading))))
    assert saved == reading
    pool.check_draws(saved, draws)
    with pytest.raises(ValueError):
        pool.check_draws(saved, draws + (Throw(2, (2,)),))
    swapped = replace(dice[0], kind="ash", symbols=(("frost", 1),))
    for wrong in (swapped, replace(dice[0], symbols=())):
        with pytest.raises(ValueError):
            pool.check_draws(replace(saved, dice=(wrong, dice[1])), draws)
    for key in ("growth", "seed", "frost"):
        with pytest.raises(ValueError):
            pool.Rules(KINDS, (*RULES, ("cancel", "bud", "wind", key)))
    for rule in (("also", "bud", "mist", 1), ("cancel", "rain", "wind", "weather")):
        with pytest.raises(ValueError, match="undeclared"):
            pool.Rules(KINDS, (rule,))


@pytest.mark.parametrize("second_face, child_kind, extra_draws, parents", [
    (1, None, (Throw(3, (2,)),), [1]),
    (3, None, (Throw(3, (2,)), Throw(3, (1,))), [1, 2]),
    (3, "oil", (Throw(2, (1,)), Throw(2, (1,))), [1, 2]),
])
def test_lantern_explode_reroll_and_keep(second_face, child_kind, extra_draws, parents):
    kinds = {
        "wick": pool.Kind("wick", 3, ((), (("glow", 1),), (("glow", 3), ("spark", 1)))),
        "oil": pool.Kind("oil", 2, ((("glow", 1),), (("glow", 2),))),
    }
    rules = pool.Rules(kinds, ())
    build = pool.Build()
    build.add("wick", 2, "light")
    build.add("oil", 2, "fuel")
    draws = (Throw(3, (3,)), Throw(3, (second_face,)), Throw(2, (1,)), Throw(2, (1,)),
             *extra_draws, Throw(2, (2,)))
    feed = iter(draws)

    def draw(count, sides):
        expected = next(feed)
        assert (count, sides) == (1, expected.sides)
        return expected.faces

    first = pool.throw(build, kinds, draw)
    sparks = [d.id for d in first if pool.tally(d.symbols)["spark"]]
    if sparks:
        build.extra(sparks, "spark", "flare", kind=child_kind)
    expanded = pool.throw(build, kinds, draw)
    assert expanded[:4] == first
    assert [d.parent for d in expanded[4:]] == parents
    assert all(d.kind == (child_kind or "wick") for d in expanded[4:])
    build.set_aside([2], "spent")
    build.reroll([3], "refill")
    rolled = pool.throw(build, kinds, draw)
    assert rolled[-1].parent == 3 and rolled[2].retired
    best = sorted((d for d in rolled if not d.retired), key=lambda d: -pool.tally(d.symbols)["glow"])
    build.keep([d.id for d in best[:2]], "brightest two")
    dice = pool.throw(build, kinds, draw)
    assert [d.id for d in dice if not d.retired] == [1, len(draws)]
    raw, net = pool.combine(dice, (), rules)
    assert net == {"glow": 5, "spark": 1}
    reading = pool.Reading("b" * 64, 1, kinds, tuple(build.trace), dice, (), rules.steps, raw, net, {}, {})
    record = json.loads(json.dumps(pool.to_record(reading)))
    saved = pool.from_record(record)
    assert saved == reading
    pool.check_draws(saved, draws)
    for index, key, value in ((4, "parent", 2), (-1, "parent", 4), (1, "retired", False)):
        altered = json.loads(json.dumps(record))
        altered["dice"][index][key] = value
        with pytest.raises(ValueError):
            pool.check_draws(pool.from_record(altered), draws)
    if child_kind:
        del record["trace"][2]["kind"]
        with pytest.raises(ValueError, match="wrong draw"):
            pool.check_draws(pool.from_record(record), draws)
        record["trace"][2]["kind"] = child_kind
    record["trace"][2]["ids"][-1] = 3
    with pytest.raises(ValueError, match="source symbol"):
        pool.check_draws(pool.from_record(record), draws)


def test_replacements_and_removals():
    build = pool.Build()
    build.add("fir", 1, "first")
    build.replace("fir", "ash", 4, "shift", excess="add")
    assert [s.kind for s in build.slots] == ["ash", "ash", "fir"]
    assert build.trace[-1].added == 2
    build.replace("ash", "fir", 3, "return", excess="ignore")
    assert build.trace[-1].ignored == 1
    build.remove("fir", 5, "winter")
    assert not build.slots and build.trace[-1].ignored == 2


def test_pool_total():
    labels = {"one": "Pine Tree", "two": "Yew"}
    assert pool.parse("2 Pine Tree 1 two", labels, 3) == (("one", 2), ("two", 1))
    for bad in ("2 one 2 two", "0 one", "1 unknown", "3", "9" * 5000 + " two"):
        with pytest.raises(pool.PoolError):
            pool.parse(bad, labels, 3)
