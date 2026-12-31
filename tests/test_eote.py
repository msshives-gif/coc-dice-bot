"""Broken installation inputs fail at the row before the catalogue can be installed."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from eotebot.content import read_file, validate


def test_bad_table():
    fixture = Path(__file__).with_name("eote_fixture.json").read_text(encoding="utf-8")
    with TemporaryDirectory() as folder:
        path = Path(folder) / "input.json"
        for member, i, field, value in (
            ("skills", 2, "characteristic", "nowhere"),
            ("social", 0, "opposing", ["nowhere"]),
            ("social", 1, "skill", "cloud_painting"),
            ("social", 1, "opposing", ["ice_weaving", "ice_weaving"]),
            ("dice", 1, "role", "boost"),
            ("dice", 1, "label", "MINTed"),
            ("dice", 1, "key", "min"),
            ("dice", 1, "label", "Yo"),
            ("dice", 3, "faces", [{}]),
            ("dice", 0, "faces", [{"typo": 1}] * 6),
            ("dice", 6, "faces", [{}] * 12),
            ("difficulties", 4, "count", True),
            ("difficulties", 4, "count", 2),
            ("difficulties", 5, "impossible", True),
            ("characteristics", 3, "typo", 2),
        ):
            data = json.loads(fixture)
            data[member][i][field] = value
            with pytest.raises(ValueError) as stopped:
                validate(data)
            problem = str(stopped.value)
            assert f"{member}[{i}]" in problem
            assert "typo" not in problem and "MINTed" not in problem and "nowhere" not in problem
        path.write_text(fixture.replace('"key":', '"key": "extra", "key":', 1), encoding="utf-8")
        with pytest.raises(SystemExit, match=r"dice\[0\].key .*duplicate"):
            read_file(path)
        path.write_bytes(b'{"dice": "\xff"}')
        with pytest.raises(SystemExit, match="UTF-8") as stopped:
            read_file(path)
        assert "0xff" not in str(stopped.value).lower()


def test_bad_trees_and_creation():
    fixture = Path(__file__).with_name("eote_fixture.json").read_text(encoding="utf8")
    for problem, change in (
        ("incomplete", lambda b, d: d["obligation"]["types"][0].update(high=21)),
        ("overlap", lambda b, d: d["motivation"]["categories"][0]["table"][0].update(high=37)),
        ("missing characteristic", lambda b, d: d["species"][0]["scores"].pop("root")),
        ("unknown talent", lambda b, d: d["species"][2].update(talents=["unknown_name"])),
        ("needs", lambda b, d: b.pop("trees")),
        ("needs", lambda b, d: b.pop("advancement")),
        ("repeated outside", lambda b, d: d["species"][1]["skills"].append({"from": [], "count": 1})),
        ("species[1].skills[0].count", lambda b, d: d["species"][1]["skills"][0].update(count=33)),
    ):
        book = json.loads(fixture)
        change(book, book["creation"])
        with pytest.raises(ValueError) as stopped:
            validate(book)
        error = str(stopped.value)
        assert "root.creation" in error and problem in error
        assert not any(word in error for word in ("21", "37", "33", "unknown_name", "Burr", "Reed"))

    for field, index, value, problem in (
        ("right", 1, [1, 0], "right[1]"),
        ("down", 0, [True, 1, 1, 1], "down[0][0]"),
        ("rows", 0, ["private_value"] * 4, "rows[0][0]"),
        ("down", 3, [0, 1, 1, 1], "rows[4][0]"),
        ("label", None, "Private, value", ".label"),
        ("advancement", None, None, "tree prices"),
    ):
        data = json.loads(fixture)
        spec = data["trees"]["specialisations"][0]
        if field == "advancement":
            del data["creation"], data[field]
        elif index is None:
            spec[field] = value
        else:
            spec[field][index] = value
        with pytest.raises(ValueError) as stopped:
            validate(data)
        error = str(stopped.value)
        assert "root.trees" in error and problem in error
        assert str(value) not in error and "private" not in error.lower() and "Spindle" not in error


def test_fear_references_and_private_errors(tmp_path, monkeypatch):
    data = json.loads(Path(__file__).with_name("eote_fixture.json").read_text(encoding="utf8"))
    path = tmp_path / "input.json"
    fear = data["fear"]
    for rows in (data["social"], data["skills"], data["difficulties"], fear["levels"], fear["upgrades"]):
        rows.reverse()
    path.write_text(json.dumps(data), encoding="utf8")
    installed = read_file(path)
    from eotebot import foundation
    monkeypatch.setattr(foundation, "content", lambda: installed)
    draft = dict(species="reed", career="weaver", spec="spindle")
    _, outside, count = list(foundation.groups(draft))[-1]
    assert count == 2 and len(outside) == 22 and "spark_tending" in outside
    assert not {"kite_mending", "ice_weaving"}.intersection(outside)
    assert installed.social["kite_mending"] == ("ice_weaving", "river_tuning")
    level = installed.difficulties["fear:hum:chime"]
    assert (level["count"], level["upgrades"]) == (1, 2)
    for row, key, invalid in (
        (fear, "prepared", fear["skill"]),
        (fear["levels"][0], "difficulty", "eclipse"),
        (fear["levels"][1], "difficulty", "private_value"),
        (fear["upgrades"][0], "count", True),
        (fear["effects"]["threat"], "strain_per_failure", -1),
        (fear["effects"]["advantage"], "private_value", 1),
    ):
        original = dict(row)
        row[key] = invalid
        path.write_text(json.dumps(data), encoding="utf8")
        with pytest.raises(SystemExit, match="root.fear") as stopped:
            read_file(path)
        assert "private_value" not in str(stopped.value)
        row.clear()
        row.update(original)


def test_adjustments_accept_both_orders_and_preserve_each_count():
    from eotebot.dice import adjustments

    expected = dict(add_difficulty=2, boost=1, setback=2, upgrade_ability=3, upgrade_difficulty=4,
                    downgrade_ability=5, downgrade_difficulty=6, remove_setback=7, remove_boost=8)
    assert adjustments("2 dif boo 1, SET 2 3 upa upd 4 doa 5 dod 6 7 res 8 reb") == expected
    assert adjustments("add difficulty 2 remove boost 8 remove_setback 7 downgrade difficulty 6 downgrade_ability 5 "
                       "upgrade_difficulty 4 upgrade ability 3 setback 1 1 setback boost 1") == expected
    assert not any(adjustments("  ").values())
    for invalid in ("2 boost 19 boo", "2 upgrade", "downgrade 1", "-1 boost", "2 boo 3", "1.5 set"):
        with pytest.raises(ValueError):
            adjustments(invalid)
