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

    from tests.mosh_sheet_form import printed
    data = printed()
    radio = data["sheet_forms"]["character"][1]
    for bad in (dict(preset="/PrivateLabel"), dict(choices=radio["choices"] * 2)):
        data["sheet_forms"]["character"][1] = radio | bad
        path.write_text(json.dumps(data), "utf8")
        with pytest.raises(SystemExit) as exc:
            read_file(path)
        assert "PrivateLabel" not in str(exc.value)
        assert read_file(path, log=Mock()).invalid_forms == ("character",)


async def exercise():
    from test_mosh import offline_world
    game, world = offline_world()
    from cases.mosh_table import WARDEN, cast
    from engine.table.contracts import Viewing
    from moshbot import accounts, character_pdf, gear, sheet, sheet_forms
    from mosh_sheet_form import blank, vessel
    from cases.mosh_sheet_forms import file, install, private
    from moshbot.content import catalogue, content, read_file

    from apps.mosh_bot import main
    from form_fixture import check_optional_start

    async def check(g):
        check_optional_start(main, g.r.folder)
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

    async def score_entry(g):
        n = await cast(g)
        page = await g.cmd("sheet", sheet=n)
        ask = await g.fill(await g.press(await g.press(page, "Edit"), "Stats and Saves"), "Lilt: 41\nGlint: 600")
        assert all(s in private(g) for s in ("Glint", "600", "0–99", "Warden"))
        assert sheet.scores(g.db, n)["lilt"] == 42
        await g.press(ask, "Cancel")
        page = await g.cmd("sheet", sheet=n)
        await g.fill(await g.press(await g.press(page, "Edit"), "Stats and Saves"), "Lilt: 41\nGlint: 100000000")
        assert "99999999" in private(g)
        assert sheet.scores(g.db, n)["lilt"] == 42
        ask = await g.cmd("warden adjust", sheet=n, who=WARDEN, field="hush", amount=-30)
        assert "29 → -1" in private(g) and sheet.scores(g.db, n)["hush"] == 29
        await g.restart(ask, "Confirm", who=WARDEN)
        assert sheet.scores(g.db, n)["hush"] == -1
        offer = await g.cmd("treat", treatment="dew", target="glint", maximum=500)
        await g.press(offer, "Apply care")
        assert "Warden" in private(g) and sheet.scores(g.db, n)["glint"] == 38
        await g.restart(offer, "Apply care", who=WARDEN)
        assert sheet.scores(g.db, n)["glint"] == 500
        install(g, "character")
        raw = dict(Alias="Mint", Lilt="0", Glint="500", Glee="99", Hush="100")
        prompt = await g.cmd("pdf import", file=file(g, blank("character", raw)))
        assert all(s in private(g) for s in ("Glint", "500", "Hush", "100", "0–99"))
        await g.restart(prompt, "Confirm")
        draft = g.db.execute("SELECT max(character_id) FROM mosh_sheets").fetchone()[0]
        assert sheet.scores(g.db, draft) == {"lilt": 0, "glee": 99, "glint": 500, "hush": 100}

    async def in_battle(g):
        from cases.mosh_battle import start
        ship, enemy = await start(g)
        install(g, "ship")
        await g.cmd("ship check", ship=enemy, subject="battle", who=WARDEN, feed=[26, 2])
        gear = 'Weapons = [["Spoon",6],["Ribbon",0]]\nUpgrades = [["Pond, Dock",0]]'
        ask = await g.cmd("ship import", ship=ship, who=WARDEN, file=file(g, blank("ship", {"Gear": gear})))
        preview = private(g)
        assert "Cedar" in preview and "Hit #" in preview
        await g.restart(ask, "Confirm", who=WARDEN)
        receipt = "\n".join(m["content"] for m in g.line["messages"] if not m["private"])
        for text in (preview, receipt):
            assert "Wind chime +6 → Spoon +6, Ribbon +0" in text and 'Tea room → "Pond, Dock"' in text
            assert "Transponder · On → Off" in text
        assert "Elm" in receipt and "Cedar" not in receipt and "<@" + str(g.uid("hero")) not in receipt

    async def rejected(g):
        install(g, "character")
        await g.cmd("pdf import", file=file(g, b"plain text"))
        assert "not a PDF" in private(g) and "readable" not in private(g)
        await g.cmd("pdf import", file=file(g, blank("character", {"Alias": " "})))
        assert "⚠" in private(g) and "Name" in private(g)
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
        await g.cmd("ship import", who=WARDEN, file=file(g, b"plain text"))
        assert "not a PDF" in private(g)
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

    async def printed_boxes(g):
        from mosh_sheet_form import printed, form
        from cases.mosh_ships import make, board
        from cases.mosh_downtime import confirmed
        from moshbot import ships, manifest
        from moshbot.content import validate

        n = await cast(g)
        await confirmed(g, "credits change", amount=50, reason="Field work")
        await confirmed(g, "downtime train", skill="cloud_pleating", full_time=True)
        ship = await make(g)
        await board(g, ship)
        original = content()
        try:
            catalogue.install(validate(printed()))
            owner = Viewing(str(g.uid("hero")), n)
            gm = Viewing(str(g.uid(WARDEN)), n, campaign=1)
            _, boxes, notes = character_pdf.values(g.db, n, owner)
            assert boxes["Trade"] == boxes["Cue"] == boxes["Set"] == "/Pick3"
            assert boxes["Topic"] == "Cloud Pleating" and "Total years" in boxes["Term"]
            assert not character_pdf.values(g.db, n, gm)[1]["Topic"]
            assert not any(note.reason == "pdf_excluded" for note in notes)
            table = sheet_forms.mapping("character")
            base = form(table.kinds, table.presets, radios=dict.fromkeys(table.choices, 4))
            (g.r.folder / "character.pdf").write_bytes(base)
            data, _ = sheet_forms.fill("character", base, boxes | {"Cue": "/Pick1"})
            await g.cmd("pdf import", file=file(g, data))
            assert "main class" in private(g) and "Training stays" in private(g), private(g)
            assert g.db.execute("SELECT career FROM mosh_sheets ORDER BY character_id DESC").fetchone()[0] == "Pond Singer"
            assert g.db.execute("SELECT count(*) FROM mosh_projects").fetchone()[0] == 1

            row = dict(ships.card(g.db, ship), mdmg=12, transponder=0)
            _, boxes, notes = manifest.values(g.db, row, owner.user)
            assert boxes["Flag9"] and sum(boxes[f"Flag{i}"] for i in range(1, 10)) == 1
            assert boxes["Seats"] == "1" and "Elm" in boxes["Company"]
            assert boxes["Beacon"] == "/Pick1" and boxes["Drive"] == str(row["thrusters"])
            assert boxes["Aim"] == boxes["Battle"] and "Thrusters" not in boxes["Design"]
            table = sheet_forms.mapping("ship")
            base = form(table.kinds, table.presets)
            data, _ = sheet_forms.fill("ship", base, boxes)
            raw = sheet_forms.read("ship", data)
            _, changes, notes = manifest._proposal(raw, {})
            assert changes["mdmg"] == 12 and changes["transponder"] == 0
            assert "others" not in changes and "Roster ignored" in notes
            raw.update(Flag2=True, Mdmg="")
            _, changes, notes = manifest._proposal(raw, {})
            assert "mdmg" not in changes and "Flag2" in notes and "Flag9" in notes
            raw.update(Flag9=False, Beacon="/Pick0")
            _, changes, _ = manifest._proposal(raw, {})
            assert changes["mdmg"] == 2 and changes["transponder"] == 1
            _, changes, notes = manifest._proposal(raw | {"Mdmg": "4"}, {})
            assert "mdmg" not in changes and "Flag2" in notes
        finally:
            catalogue.install(original)

        await confirmed(g, "warden end", WARDEN)
        assert not g.db.execute("SELECT 1 FROM campaign_links").fetchone()
        await g.cmd("campaign info")
        assert "was unlinked" in private(g), private(g)

    async def choices(g):
        from cases.mosh_downtime import confirmed
        from mosh_sheet_form import printed, form
        from moshbot import manifest, pdf_values, ships
        from moshbot.content import validate

        await cast(g)
        original = content()
        data = printed()
        rows = data["sheet_forms"]["ship"]
        gear_box = next(r for r in rows if r["field"] == "Gear")
        rows.remove(next(r for r in rows if r["keys"] == ["mdmg"]))
        gear_box["keys"].append("mdmg")
        try:
            catalogue.install(validate(data))
            char = sheet_forms.mapping("character")
            sizes = dict.fromkeys(char.choices, 4)
            (g.r.folder / "character.pdf").write_bytes(form(char.kinds, char.presets, radios=sizes))
            empty = form(char.kinds, dict(Alias="Rain"), radios=sizes)
            await g.cmd("pdf import", file=file(g, empty))
            text = private(g)
            assert all(f"{box} · No option selected" in text for box in ("Trade", "Cue", "Set")), text
            latest = "SELECT career,finished FROM mosh_sheets ORDER BY character_id DESC"
            assert tuple(g.db.execute(latest).fetchone()) == (None, 0)

            filled = form(char.kinds, dict(Alias="Snow", Trade="/Pick0"), radios=sizes)
            await g.cmd("pdf import", file=file(g, filled.replace(b"/Pick0", b"/Other")))
            text = private(g)
            assert "Trade" in text and "Choose exactly one option" in text and "Other" not in text, text
            await g.cmd("pdf import", file=file(g, filled))
            assert "Trade · Matches the sheet" in private(g)
            assert tuple(g.db.execute(latest).fetchone()) == ("Rain Caller", 0)

            table = sheet_forms.mapping("ship")
            (g.r.folder / "ship.pdf").write_bytes(form(table.kinds, table.presets))
            vessel = dict(Vessel="Feather", Drive="77", Battle="24", Systems="35")
            ask = await g.cmd("ship import", who=WARDEN, file=file(g, form(table.kinds, vessel)))
            assert "Beacon" in private(g) and "choose on or off" in private(g)
            assert not ask.has("Confirm") and not g.db.execute("SELECT 1 FROM mosh_ships").fetchone()

            vessel.update(Beacon="/Pick1", Flag9=True, Gear="Mdmg = 11")
            ask = await g.cmd("ship import", who=WARDEN, file=file(g, form(table.kinds, vessel)))
            text = private(g)
            assert all(f"{box} · Matches the sheet" in text for box in ("Drive", "Beacon", "Flag9")), text
            await g.press(ask, "Confirm", who=WARDEN)
            ship, speed, switch, hits = g.db.execute(
                "SELECT character_id,thrusters,transponder,mdmg FROM mosh_ships").fetchone()
            assert (speed, switch, hits) == (77, 0, 11)

            update = dict(Cargo="Jam", Gear="Mdmg = 7\nMdmg = 8", Flag2=True)
            ask = await g.cmd("ship import", who=WARDEN, ship=ship, file=file(g, form(table.kinds, update)))
            text = private(g)
            assert "Beacon · No option selected" in text and "Flag2" in text, text
            assert "Mdmg" in text and "7" in text and "Mdmg = 8" in text
            await g.press(ask, "Confirm", who=WARDEN)
            assert tuple(g.db.execute("SELECT cargo,transponder,mdmg FROM mosh_ships").fetchone()) == ("Jam", 0, 11)

            row = ships.card(g.db, ship)
            assert not any(n.reason == "pdf_supply" for n in manifest.values(g.db, row, g.uid(WARDEN))[2])
            await confirmed(g, "warden oxygen", WARDEN, move="set", amount=9876, people=3)
            await confirmed(g, "ship retire", WARDEN, ship=ship, reason="abandoned")
            await g.cmd("ship pdf", who=WARDEN, ship=ship)
            text = private(g)
            assert "abandoned" in text and "9876" in text and "/ship list" in text, text
            row = ships.card(g.db, ship)
            _, boxes, _ = manifest.values(g.db, row, g.uid(WARDEN))
            assert "abandoned" not in str(boxes) and "9876" not in str(boxes)

            # Legacy editions pack several values together, including real zeros.
            character = data["sheet_forms"]["character"]
            kit = next(r for r in character if r["field"] == "Kit")
            for key in ("debtors", "contribution"):
                character.remove(next(r for r in character if r["keys"] == [key]))
                kit["keys"].append(key)
            rows.remove(next(r for r in rows if r["field"] == "Beacon"))
            gear_box["keys"].append("transponder")
            catalogue.install(validate(data))
            _, boxes, notes = manifest.values(g.db, row, g.uid(WARDEN))
            assert "Transponder = 0" in boxes["Gear"]
            assert any(n.reason == "pdf_detail" and n.value == "Off" for n in notes)
            empty = dict(armour="", dr=0, debtors=0, contribution=0)
            assert not pdf_values.export("character", empty)[1]
            _, notes = pdf_values.export("character", dict(empty, armour="Felt", debtors=2))
            assert {n.field for n in notes if n.value == "0"} == {"Damage reduction", "Contribution to minimum Stress"}
        finally:
            catalogue.install(original)

    from cases.mosh_creation import custom, restart_guided

    for case in (check, score_entry, custom, restart_guided, in_battle, rejected, limits, installation, reprint, printed_boxes, choices):
        await world.scenario(game.spec("mosh_sheet_forms." + case.__name__, False, False), lambda row: None, case)


if __name__ == "__main__":
    import asyncio
    sys.path.insert(0, str(FIXTURE.parent))
    asyncio.run(exercise())
else:
    from tests.form_fixture import isolated_check
    test_draft_and_private_projection = isolated_check(__file__, timeout=60)
