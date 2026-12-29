"""Guard table boundaries and private diagnostics, including startup after a content change."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3

import pytest

from eotebot import combat_data
from eotebot.content import read_file


FIXTURE = Path(__file__).with_name("eote_fixture.json")


def test_combat_keys_and_intervals(tmp_path):
    path = tmp_path / "tables.json"
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    combat = data.pop("combat")
    path.write_text(json.dumps(data), encoding="utf-8")
    assert read_file(path).combat is None
    for key in ("skills", "qualities", "injuries", "bands"):
        combat[key].reverse()
    data["combat"] = combat
    path.write_text(json.dumps(data), encoding="utf-8")
    book = read_file(path).combat
    assert next(iter(book.bands)) == "nest" and book.injuries[0]["high"] == 23
    for group, short in (("bands", "xyz"), ("qualities", "zyx")):
        combat[group][0]["short"] = short
        path.write_text(json.dumps(data), encoding="utf-8")
        from eotebot.weapons import word
        assert word(getattr(read_file(path).combat, group), short) == combat[group][0]["key"]
        del combat[group][0]["short"]
    for group, index, field, value in (
        ("injuries", -1, "high", 22),
        ("injuries", -1, "high", 24),
        ("injuries", 1, "severity", "undisclosed"),
        ("skills", 0, "key", "undisclosed"),
        ("bands", 0, "label", "Nestling"),
        ("qualities", 0, "label", "Needless"),
        ("qualities", 0, "role", "undisclosed"),
    ):
        row = combat[group][index]
        old, row[field] = row[field], value
        path.write_text(json.dumps(data), encoding="utf-8")
        with pytest.raises(SystemExit) as failure:
            read_file(path)
        message = str(failure.value)
        assert "combat." + group in message and str(value) not in message.replace(str(path), "")
        row[field] = old


def test_missing_saved_name_is_private():
    data = read_file(FIXTURE)
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE eote_weapons(skill,band,qualities)")
        db.execute("INSERT INTO eote_weapons VALUES('kite_mending','nest','{}')")
        combat_data.saved(db, FIXTURE, data)
        for skill, tags in (("unknown_word", "{}"), ("kite_mending", '{"unknown_word":1}')):
            db.execute("UPDATE eote_weapons SET skill=?,qualities=?", (skill, tags))
            with pytest.raises(SystemExit, match="saved code") as stopped:
                combat_data.saved(db, FIXTURE, data)
            assert "unknown_word" not in str(stopped.value)

