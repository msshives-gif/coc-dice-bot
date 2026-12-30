"""Boundaries where a tie, a damaged group or a fresh install can change the result."""
import json
from pathlib import Path

import pytest

from eotebot.content import read_file


FIXTURE = Path(__file__).with_name("eote_fixture.json")


def test_optional_recovery(tmp_path):
    path = tmp_path / "tables.json"
    data = json.loads(FIXTURE.read_text("utf8"))
    row = data.pop("recovery")
    path.write_text(json.dumps(data), encoding="utf8")
    assert read_file(path).recovery is None
    data["skills"].reverse()
    data["recovery"] = dict(reversed(list(row.items())))
    path.write_text(json.dumps(data), encoding="utf8")
    assert read_file(path).recovery["care"] == "root_binding"
    for broken in (dict(ready="undisclosed"), dict(uses=10), dict(undisclosed=2),
                   dict(heavy=row["light"]), dict(fall=0)):
        data["recovery"] = row | broken
        path.write_text(json.dumps(data), encoding="utf8")
        with pytest.raises(SystemExit) as error:
            read_file(path)
        assert "recovery" in str(error.value) and "undisclosed" not in str(error.value)


def test_group_crossings():
    from eotebot.minions import loss, standing

    group = dict(members=3, wound_threshold=12)
    for count, expected in ((0, 3), (4, 3), (5, 2), (8, 2), (9, 1), (12, 1), (13, 0), (22, 0)):
        row = dict(group, wounds=count)
        assert standing(row) == expected
        assert loss(row) == 4
        if expected:
            assert standing(dict(row, wounds=count + loss(row))) == expected - int(count > 0)


def test_slot_order():
    from eotebot.encounters import ranking

    rows = [dict(successes=s, advantage=a, npc=side, name=name) for s, a, side, name in
            ((1, 2, True, "Bee"), (1, 2, False, "Sky"), (0, 4, False, "Cloud"),
             (1, 2, False, "Tree"), (1, 3, True, "Sea"))]
    assert [(rank, tie, row["name"]) for rank, tie, row in ranking(rows)] == [
        (1, False, "Sea"), (2, True, "Sky"), (2, True, "Tree"), (4, False, "Bee"), (5, False, "Cloud")]


def test_last_dose_and_reset():
    from eotebot.rest import dose, healed

    book = read_file(FIXTURE).recovery
    row = dict(stims=2, patches=1, wounds=1, strain=4)
    assert dose(row, book, "stim") == 2
    assert dose(row, book, "patch") == 4
    row.update(stims=3, patches=2)
    assert dose(row, book, "stim") == dose(row, book, "patch") == 0
    assert healed(row, reset=True) == dict(wounds=1, strain=4, stims=0, patches=0)
    assert healed(row, 2, sleep=True) == dict(wounds=0, strain=0, stims=0, patches=0)
