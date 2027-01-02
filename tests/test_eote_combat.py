"""Guard table boundaries and private diagnostics, including startup after a content change."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3

import pytest

from eotebot import combat_data
from eotebot.content import read_file, validate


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
        ("weapons", 1, "notices", ["undisclosed"]),
        ("weapons", 1, "unarmed", {"undisclosed": 9}),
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
        if group == "weapons":
            assert "undisclosed" not in str(failure.value)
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


@pytest.mark.parametrize("group,index,key", [
    ("bands", 1, "ridge_1"), ("bands", 2, "rid_2"), ("qualities", 2, "cra_1"),
    ("bands", 4, None),
])
def test_profile_aliases_cannot_hide_another_value(group, index, key):
    data = json.loads(FIXTURE.read_text(encoding="utf8"))
    row = data["combat"][group][index]
    if key:
        row["key"] = key
    else:
        row.update(label="---", short="rid")
    with pytest.raises(ValueError, match="combat." + group):
        validate(data)


def test_note_edit_keeps_the_recorded_profile(monkeypatch):
    from types import SimpleNamespace
    from eotebot import weapons
    from engine.table.contracts import Edit

    book = read_file(FIXTURE)
    # Reproduce the previously ambiguous data without needing to install an invalid table.
    book.combat.bands["ridge_1"] = dict(label="Valley", short="val", order=1)
    original = weapons.listed(book.combat.weapons["sky_bell"])
    monkeypatch.setattr(weapons, "content", lambda: book)
    monkeypatch.setattr(weapons, "rows", lambda *_: {7: original})
    monkeypatch.setattr(weapons, "save", lambda call, row, old: row)
    saved = weapons.edit(SimpleNamespace(tx=None, character=1), [Edit("weapon_note", "set", "New", 7)])
    assert (saved["band"], saved["encumbrance"], saved["note"]) == ("ridge", 1, "New")


def test_full_size_listed_profile_fits_the_weapon_form(tmp_path):
    from eotebot import weapons

    data = json.loads(FIXTURE.read_text(encoding="utf8"))
    band = "a" * 30
    first = data["combat"]["bands"][0]
    for weapon in data["combat"]["weapons"]:
        if weapon["band"] == first["key"]:
            weapon["band"] = band
    first["key"] = band
    data["combat"]["weapons"][1].update(damage=9999, rating=99, encumbrance=999999999)
    path = tmp_path / "large.json"
    path.write_text(json.dumps(data), encoding="utf8")
    book = read_file(path).combat
    fields = weapons.inputs(weapons.listed(book.weapons["kite_stick"]))
    saved = weapons.parse(fields, book)
    assert (saved["band"], saved["encumbrance"]) == (band, 999999999)
