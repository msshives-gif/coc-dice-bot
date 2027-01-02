"""Exercise the private bindings with a made-up catalogue, widgets and offline Discord calls."""
import json
from pathlib import Path
import sys
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]


def test_optional_map_fails_independently(tmp_path, caplog):
    import pytest
    from eotebot.content import read_file
    from tests.eote_sheet_form import bindings
    from tools.packages import validate_content

    path = tmp_path / "input.json"
    data = json.loads((ROOT / "tests/eote_fixture.json").read_text("utf8"))
    data["sheet_forms"] = bindings()
    rows = data["sheet_forms"]["character"]
    for bad in (dict(key="score:NotInTable"), dict(kind="check"), dict(field=rows[1]["field"]),
                {"NotInTable": True}):
        rows[0] = dict(field="Alias", kind="text", key="name") | bad
        path.write_text(json.dumps(data), "utf8")
        with pytest.raises(SystemExit) as exc:
            read_file(path)
        assert "root.sheet_forms.character[" in str(exc.value) and "NotInTable" not in str(exc.value)
        validate_content("eote", [path])
        actual = read_file(path, log=Mock())
        assert actual.invalid_forms == ("character",) and actual.skills and not actual.sheet_forms
    assert "NotInTable" not in caplog.text
    data["characteristics"].pop()
    path.write_text(json.dumps(data), "utf8")
    with pytest.raises(SystemExit):
        validate_content("eote", [path])


async def exercise():
    sys.path.insert(0, str(ROOT / "tools/proof"))
    import driver
    import games
    import offline_game

    game = games.load("eote")
    world = driver.World(offline_game.open_tree(ROOT, game), game, sites={})
    from cases.eote_forms import blank, file, private
    from cases.eote_table import setup, scalar
    from engine.table.contracts import Viewing
    from eotebot import character_pdf, sheet
    from io import BytesIO
    from pypdf import PdfReader
    from eotebot.sheet_forms import FORMS

    from apps.eote_bot import main
    from form_fixture import check_optional_start

    async def roundtrip(g):
        check_optional_start(main, g.r.folder)
        setup(g, "form")
        values = {"Alias": "Brook", "Family": "Bee", "Job": "Weaver", "Paths": "Mist", "Root": "3",
                  "Drift": "1", "Glimmer": "6", "Echo": "2", "Mist": "4", "Bloom": "5",
                  "Cuts": "10", "Capacity": "5", "Padding": "8", "Near": "4", "Far": "2",
                  "Ceiling": "6", "Effort": "7", "Journal": "# My own\n> list\n1. Stay\n- Here", "Trade 1": "N 1",
                  "Trade 0": "Y 2", **{f"Knot 0-{i}": True for i in range(1, 6)},
                  "Trade 2": "N 3", "Knot 1-1": True, "Knot 1-2": True}
        ask = await g.cmd("pdf import", file=file(g, blank(values)))
        assert "Glimmer 6" in private(g) and "1–5" in private(g)
        assert scalar(g, "SELECT count(*) FROM characters") == 0
        await g.press(ask, "Confirm")
        n = scalar(g, "SELECT character_id FROM characters")
        owner = Viewing(str(g.uid("hero")), n)
        gm = Viewing(str(g.uid("third")), n, campaign=1)
        assert not character_pdf.values(g.db, n, gm)[1]["Journal"]
        name, fields, notes = character_pdf.values(g.db, n, owner)
        note = "Journal\n" + values.pop("Journal")
        assert sheet.sheet(g.db, n)["notes"] == note and not fields["Journal"]
        assert name == "Brook" and all(fields[k] == v for k, v in values.items())
        assert not any(x.reason == "pdf_excluded" for x in notes)
        await g.cmd("pdf export", sheet=n)
        assert "Personal notes are excluded" in private(g) and "My own" not in private(g)
        await g.cmd("sheet", sheet=n)
        assert "My own" in private(g)
        for marker in (r"\# My own", r"\> list", r"1\. Stay", r"\- Here"):
            assert any(marker in m.get("content", "") for m in g.line["messages"]), private(g)
        assert sheet.sheet(g.db, n)["soak_extra"] == 5
        data, _ = FORMS.fill("character", FORMS.installed("character"), fields)
        # Read the exported ink by position, without consulting field names or the map.
        widgets = [ref.get_object() for ref in PdfReader(BytesIO(data)).pages[0]["/Annots"]]
        for y, flag, rank in ((85, "N 1", 2), (45, "Y 2", 5)):
            line = sorted((w for w in widgets if w["/Rect"][1] == y), key=lambda w: w["/Rect"][0])
            assert len(line) == 6 and line[0]["/V"] == flag
            assert [w["/AS"] != "/Off" for w in line[1:]] == [j < rank for j in range(5)]
        editor = await g.press(await g.cmd("pdf import", file=file(g, data)), "Confirm")
        assert editor.has("Details") and "check the format" not in private(g)
        assert scalar(g, "SELECT count(*) FROM characters") == 2
        other = scalar(g, "SELECT max(character_id) FROM characters")
        assert n != other and not sheet.sheet(g.db, other)["finished"]
        assert character_pdf.values(g.db, other, owner) == (name, fields, notes)
        assert sheet.scores(g.db, other) == sheet.scores(g.db, n)
        assert [(s["code"], s["rank"], s["career_skill"]) for s in sheet.skills(g.db, other).values()] == [
            ("star_sewing", 2, 0), ("kite_mending", 5, 1), ("wind_riding", 0, 0)]
        assert all(sheet.sheet(g.db, n)[k] == sheet.sheet(g.db, other)[k] for k in sheet.COLUMNS if k != "notes")
        assert not sheet.sheet(g.db, other)["notes"]

        # Both exports and the GM's sheet should follow listed protection, preserving higher typed defence.
        from cases.eote_equipment import apply_row
        from cases.eote_gear import pick
        for index, item in enumerate((3, 5)):
            await g.press(await pick(g, item), "Confirm")
            await apply_row(g, "Wear", index)
        for viewer in (owner, gm):
            values = character_pdf.values(g.db, n, viewer)[1]
            assert (values["Padding"], values["Far"], values["Near"]) == ("11", "3", "4")
        page = sheet.sheet_view(g.db, n, "", gm, "private")
        assert ("Ranged defence", "3") in page.fields
        assert sheet.sheet(g.db, n)["soak_extra"] == 5

    async def invalid(g):
        setup(g, "form")
        await g.cmd("pdf import", file=file(g, b"plain text"))
        assert "not a PDF" in private(g) and "readable" not in private(g)
        await g.cmd("pdf import", file=file(g, blank({"Alias": " " * 8})))
        assert "⚠" in private(g)
        assert "Name" in private(g) and "Alias" not in private(g) and not scalar(g, "SELECT count(*) FROM characters")
        raw = {"Alias": "Reed", "Cuts": "11", "Capacity": "5", "Root": "3", "Padding": "2",
               "Drift": "7", "Trade 0": "Y", "Knot 0-2": True, "Trade 1": "wrong", "Knot 1-1": True,
               "Cloth 1": "Woven", "Loose": True, "Choice": True, "Tied": "Secret", "Near": "5", "Effort": "-1", "Far": "2"}
        await g.cmd("pdf import", file=file(g, blank(raw)))
        text = next(m['content'] for m in g.line['messages'] if m.get('content'))
        assert all(s not in text for s in ("True", "Secret", "Knot", "Trade", "Near", "Effort")), text
        for field in ("Wounds", "Soak", "Drift", "Kite Mending Rank 2", "Star Sewing Career skill",
                      "Star Sewing Rank 1", "Melee defence", "Strain", "Cloth 1", "Loose", "Choice", "Tied"):
            assert field in text, text
        n = scalar(g, "SELECT character_id FROM characters")
        row = sheet.sheet(g.db, n)
        assert (row["wounds"], row["strain"], row["soak_extra"], row["melee"], row["ranged"]) == (0, 0, 0, 0, 2)
        assert row["notes"] == "Cloth 1\nWoven" and not sheet.skills(g.db, n)
        raw.update({"Alias": "Pine", "Root": "", "Padding": "+12", "Cloth 1": "a"*2048})
        page = await g.cmd("pdf import", file=file(g, blank(raw)))
        assert page.has("Details") and "Review.txt" in private(g)
        assert len([m for m in g.line["messages"] if m["kind"] != "defer"]) == 1
        draft = scalar(g, "SELECT max(character_id) FROM characters")
        assert sheet.sheet(g.db, draft)["soak_extra"] == 12
        raw["Family"] = "a" * 2049
        await g.cmd("pdf import", file=file(g, blank(raw)))
        assert "Species" in private(g) and "Family" not in private(g)
        del raw["Family"]
        raw["Cloth 1"] += "a"
        await g.cmd("pdf import", file=file(g, blank(raw)))
        assert "Cloth 1" in private(g) and "aaaaa" not in private(g)

    async def privacy(g):
        from cases.eote_fear import consequence
        from unittest.mock import patch
        await consequence(g)
        setup(g, "form")
        n = scalar(g, "SELECT character_id FROM characters")
        viewer = Viewing(str(g.uid("hero")), n)
        assert character_pdf.values(g.db, n, viewer)[1]["Effort"] == "8"
        with patch.object(sheet, "results", Mock(readable=Mock(return_value=False))):
            _, fields, notes = character_pdf.values(g.db, n, viewer)
            assert not fields["Effort"] and any(note.reason == "pdf_hidden" and not note.value for note in notes)

    from cases.eote_creation import gm_page, restart_guided

    async def exceptions(g):
        page = await gm_page(g)
        await g.press(page, "Mark exception reviewed", who="hero")
        assert scalar(g, "SELECT count(*) FROM events WHERE kind='outside_seen'") == 0
        await g.press(page, "Mark exception reviewed", who="third")
        assert scalar(g, "SELECT count(*) FROM events WHERE kind='outside_seen'") == 1
        await g.restart()
        await g.cmd("rolls", pending=True, who="third")
        assert "Outside the book" not in private(g)

    for case in (roundtrip, invalid, privacy, exceptions, restart_guided):
        await world.scenario(game.spec("eote_forms." + case.__name__, False, False), lambda row: None, case)


if __name__ == "__main__":
    import asyncio
    asyncio.run(exercise())
else:
    from tests.form_fixture import isolated_check
    test_two_page_import_and_export = isolated_check(__file__, timeout=90)
