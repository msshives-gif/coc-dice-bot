"""Exercise the private mapper and live writers with the invented installation."""
import json
from pathlib import Path
import sys
from unittest.mock import Mock

FIXTURE = Path(__file__).with_name("mosh_fixture.json")


def test_bindings_are_optional_and_diagnostics_do_not_echo_input(tmp_path):
    import pytest
    from moshbot.content import read_file

    path = tmp_path / "input.json"
    data = json.loads(FIXTURE.read_text("utf8"))
    tables = data.pop("sheet_forms")
    path.write_text(json.dumps(data), "utf8")
    assert read_file(path).sheet_forms is None
    data["sheet_forms"] = tables
    row = tables["character"][0]
    for bad in ({"keys": ["score:PrivateLabel"]}, {"PrivateLabel": True},
                {"kind": "PrivateLabel"}, {"field": tables["character"][1]["field"]}):
        tables["character"][0] = row | bad
        path.write_text(json.dumps(data), "utf8")
        with pytest.raises(SystemExit) as exc:
            read_file(path)
        assert "PrivateLabel" not in str(exc.value) and "root.sheet_forms.character[" in str(exc.value)
        log = Mock()
        book = read_file(path, log=log)
        assert book.invalid_forms == ("character",) and "ship" in book.sheet_forms and book.skills
        assert "PrivateLabel" not in str(log.mock_calls)


def test_draft_and_private_projection():
    import pytest
    from tests import early
    pytest.importorskip("pypdf")
    result = early.run([sys.executable, "-I", "-B", __file__], cwd=FIXTURE.parents[1], env=early.environ(),
                       encoding="utf8", errors="replace", timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr


async def exercise():
    from test_mosh import offline_world
    game, world = offline_world()
    from cases.mosh_table import WARDEN, cast
    from engine.table.contracts import Viewing
    from moshbot import accounts, character_pdf, gear, sheet, sheet_forms
    from mosh_sheet_form import blank, vessel
    from cases.mosh_sheet_forms import file, install, private
    from moshbot.content import catalogue, content, read_file

    async def check(g):
        n = await cast(g)
        own = Viewing(str(g.uid("hero")), n)
        gm = Viewing(str(g.uid(WARDEN)), n, campaign=1)
        assert character_pdf.values(g.db, n, own)[1]["Journal"] == "Night watch"
        assert not character_pdf.values(g.db, n, gm)[1]["Journal"]
        raw = {name: False if k == "check" else "" for name, k in
               sheet_forms.mapping("character").kinds.items() if k in ("text", "check")}
        raw.update(Alias="Fennel", Health="8", Max_Health="6", Conditions="Bell", Wounds="-1",
                   Stress="1", Minimum="3", Kit="Armour = Felt\nAp = 7\nDr = 2", Credits="9",
                   Debtors="5", Share="1")
        install(g, "character")
        await g.cmd("pdf import", file=file(g, blank("character", raw)))
        assert tuple(g.db.execute("SELECT finished,health,max_health,wounds,stress,minimum FROM mosh_sheets "
                                  "ORDER BY character_id DESC").fetchone()) == (0, None, 6, None, 3, 3)
        new = g.db.execute("SELECT max(character_id) FROM mosh_sheets").fetchone()[0]
        assert g.db.execute("SELECT method FROM mosh_origins WHERE character_id=?", (new,)).fetchone()[0] == "typed"
        assert tuple(g.db.execute("SELECT armour,ap,dr FROM mosh_defence WHERE character_id=?",
                                  (new,)).fetchone()) == ("Felt", 7, 2)
        assert character_pdf.values(g.db, new, own)[1]["Conditions"] == "Bell"
        assert not character_pdf.values(g.db, new, gm)[1]["Conditions"]

        assert "Opening balance from PDF · 9 credits" in accounts.ledger(g.db, new).rows[0].line
        fields = character_pdf.values(g.db, new, own)[1]
        assert (fields["Debtors"], fields["Share"]) == ("5", "1")
        copy, _ = sheet_forms.fill("character", blank("character"), fields)
        await g.cmd("pdf import", file=file(g, copy))
        other = g.db.execute("SELECT max(character_id) FROM mosh_sheets").fetchone()[0]
        assert other != new and accounts.account(g.db, other)["debtors"] == 5
        assert accounts.contribution(g.db, other) == 1

    async def rejected(g):
        install(g, "character")
        raw = dict(Alias="Mint", Kit="Ap = 7\nDr = 1", Minimum="4", Stress="-5",
                   Weather="Clear\n# Heading\n1. Pack tea\n  12) Find a cup", Debtors="3")
        await g.cmd("pdf import", file=file(g, blank("character", raw)))
        text = "\n".join(m["content"] for m in g.line["messages"] if m["kind"] != "defer")
        assert "Protection needs" in text and "debtor count" in text and text.count("-5") == 1
        shown = "Clear\n\\# Heading\n1\\. Pack tea\n  12\\) Find a cup"
        assert shown in text
        n = g.db.execute("SELECT character_id FROM mosh_sheets").fetchone()[0]
        owner = Viewing(str(g.uid("hero")), n)
        page = sheet.sheet_view(g.db, n, "", owner, "private")
        assert any(value == "Weather\n" + shown for _, value in page.fields)
        assert character_pdf.values(g.db, n, owner)[1]["Journal"] == "Weather\n" + raw["Weather"]
        link = "[Sample](https://example.org)"
        assert gear.describe(dict(name=link, ap=1, dr=1, special=link)).count(r"\[Sample]") == 2
        await g.cmd("pdf import", file=file(g, blank("character", dict(Alias="Moss", Kit="Ap = 0\nDr = 0"))))
        assert not g.db.execute("SELECT 1 FROM mosh_defence").fetchone()
        raw.update(Alias="Pine", Weather="x"*2048, Journal="b"*2048)
        page = await g.cmd("pdf import", file=file(g, blank("character", raw)))
        assert page.has("Details") and "Review.txt" in private(g)
        assert len([m for m in g.line["messages"] if m["kind"] != "defer"]) == 1
        raw["Weather"] += "x"
        await g.cmd("pdf import", file=file(g, blank("character", raw)))
        assert "Weather" in private(g) and "2048" in private(g) and "xxxx" not in private(g)

    async def limits(g):
        install(g, "ship")
        await cast(g)
        bad = vessel(Hull="7", Fuel="10", Hardpoints="0", Battle_Base="34")
        await g.cmd("ship import", who=WARDEN, file=file(g, bad))
        for value in ("Hull 7", "Max hull 5", "Fuel 10", "Max fuel 9", "Hardpoints 0", "Battle base 34"):
            assert value in private(g), private(g)
        data = vessel(Battle_Base="30", Gear='Weapons = [["Spoon",42]]')
        await g.cmd("ship import", who=WARDEN, file=file(g, data))
        assert "Checks will use Battle 31" in private(g)
        ask = await g.cmd("ship import", who=WARDEN, file=file(g, vessel(Clouds="z"*2048)))
        assert "Review.txt" in private(g) and ask.has("Confirm")
        assert len([m for m in g.line["messages"] if m["kind"] != "defer"]) == 1
        await g.restart(ask, "Confirm", who=WARDEN)
        assert g.db.execute("SELECT hull FROM mosh_ships").fetchone()[0] == 4
        from moshbot.pdf_values import parse
        raw = sheet_forms.read("ship", vessel(Design="Make = \nModel = Paper", Gear="Weapons = []"))
        parsed = parse("ship", raw).values
        assert "make" not in parsed and parsed["weapons"] == "[]"

    async def installation(g):
        original = content()
        data = json.loads(FIXTURE.read_text("utf8"))
        tables = data.pop("sheet_forms")
        path = g.r.folder / "custom.json"
        install(g, "character", "ship")
        path.write_text(json.dumps(data), "utf8")
        try:
            catalogue.install(read_file(path, log=Mock()))
            await g.cmd("pdf import", file=file(g, blank("character")))
            assert "custom.json" in private(g) and "character.pdf" not in private(g)
            assert g.r.folder.name in private(g) and str(g.r.folder.parent) not in private(g)
            data["sheet_forms"] = tables
            path.write_text(json.dumps(data), "utf8")
            assert sheet_forms.check(g.r.folder, path.name) == 0
            tables["character"][1]["keys"] = ["skill:PrivateLabel"]
            path.write_text(json.dumps(data), "utf8")
            catalogue.install(read_file(path, log=Mock()))
            await g.cmd("pdf import", file=file(g, blank("character")))
            assert "correct sheet_forms.character" in private(g) and "PrivateLabel" not in private(g)
            assert "custom.json" in private(g) and sheet_forms.mapping("ship")
        finally:
            catalogue.install(original)

    async def reprint(g):
        from dataclasses import replace
        from cases.mosh_sheet_forms import preview, private
        _, ask = await preview(g)
        original = content()
        try:
            catalogue.install(replace(original, sheet_forms=None))
            await g.press(ask, "Confirm", who=WARDEN)
            assert "changed" in private(g) and not g.db.execute("SELECT cargo FROM mosh_ships").fetchone()[0]
        finally:
            catalogue.install(original)

    for case in (check, rejected, limits, installation, reprint):
        await world.scenario(game.spec("mosh_sheet_forms." + case.__name__, False, False), lambda row: None, case)


if __name__ == "__main__":
    import asyncio
    sys.path.insert(0, str(FIXTURE.parent))
    asyncio.run(exercise())
