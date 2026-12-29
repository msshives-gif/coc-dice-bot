"""Invented installations only. Exercise real command callbacks on an isolated table."""
import json
from pathlib import Path
import sys
from unittest.mock import Mock, patch

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_map_failure_stops_only_one_form(tmp_path):
    from imbot.content import read_file
    from tests.im_sheet_form import bindings
    from tools.packages import validate_content

    path = tmp_path / "entries.json"
    fixture = ROOT / "tests/im_fixture.json"
    data = json.loads(fixture.read_text("utf8"))
    data["sheet_forms"] = bindings(read_file(fixture))
    rows = data["sheet_forms"]["character"]
    base = next(i for i, row in enumerate(rows) if row["key"].startswith("base:"))
    for i, fault in ((0, dict(key="stat:Secret")), (0, dict(kind="check")), (0, dict(field=rows[1]["field"])),
                     (0, dict(Secret=[])), (base, dict(score="Secret"))):
        saved = rows[i]
        rows[i] = saved | fault
        path.write_text(json.dumps(data), "utf8")
        with pytest.raises(SystemExit) as error:
            read_file(path)
        assert "Secret" not in str(error.value)
        validate_content("im", [path])
        log = Mock()
        book = read_file(path, log=log)
        assert book.invalid_forms == ("character",) and set(book.sheet_forms) == {"party"}
        assert "Secret" not in str(log.mock_calls)
        rows[i] = saved


async def exercise():
    sys.path[:0] = [str(ROOT / "tools/proof"), str(ROOT)]
    import driver
    import games
    import offline_game

    game = games.load("im")
    world = driver.World(offline_game.open_tree(ROOT, game), game, sites={})
    from io import BytesIO
    from pypdf import PdfReader
    from cases._made import private
    from cases.im_campaign import player, GM
    from engine.discord import announcer, delivery
    from engine.table import audience
    from engine.table.contracts import Viewing
    from imbot import character_pdf, sheet, standing
    from imbot.content import content, read_file, catalogue
    from imbot.sheet_forms import FORMS
    from im_sheet_form import bindings, blank

    from apps.im_bot import main
    from form_fixture import check_optional_start

    async def transfer(g):
        check_optional_start(main, g.r.folder)
        data = json.loads(g.r.CONTENT.read_text("utf8"))
        data["sheet_forms"] = bindings(content())
        g.r.CONTENT.write_text(json.dumps(data), "utf8")
        catalogue.install(read_file(g.r.CONTENT))
        table = FORMS.mapping("character")
        for kind, mapping in content().sheet_forms.items():
            (g.r.folder / (kind + ".pdf")).write_bytes(blank(mapping))

        async def command(route, **params):
            resolve = announcer.channel_scope

            async def reserved(it):
                assert it.response.is_done() and delivery.record(it).reserved, route
                return await resolve(it)

            with patch.object(announcer, "channel_scope", reserved):
                await g.cmd(route, **params)

        async def download(route, **params):
            await command(route, **params)
            assert ".pdf" in private(g)
            post, = (m["post"] for m in g.line["messages"] if m.get("files"))
            options = next(d.options for d in g.deliveries.values() if d.handle == post)
            file = options["file"] if "file" in options else options["files"][0]
            return file.fp.getvalue()

        async def upload(pdf):
            await command("pdf import", file=g.r.Attachment("sample", pdf))
            assert "Created draft" in private(g), private(g)[:800]
            return g.last("characters", "character_id")

        await command("pdf import", file=g.r.Attachment("large", b"x" * (8 * 1024 * 1024 + 1)))
        assert "8 MiB" in private(g)
        values = {"name": "Harbour", "dominant_hand": "left", "notes": "Hidden", "fate_now": "2",
                  "fate_total": "7", "steps:Kiting": "2", "special:1:skill": "Kiting",
                  "special:1:name": "Tails", "special:1:advances": "1", "wounds": "2",
                  "standing:1:faction": "Gulls", "standing:1:rating": "-2",
                  "standing:1:contacts": "Bob,Jo (+1)", "weapon:1:name": "Pinwheel",
                  "armour:1:name": "Woolly Hat", "item:1:name": "Plum", "item:2:name": "Orange",
                  "talent:1:name": "Knot Reader", "talent:2:name": "Blue String · Harbour",
                  "item:3:name": "Teapot ×1 [0]", "item:4:name": "Satchel ×0 [2]",
                   "afflictions": "Grass", "critical:1:location": "Drum",
                  "critical:1:effect": "Dull Knock · 2 · no"}
        values.update({"start:" + code: "40" for code in content().characteristics})
        n = await upload(blank(table, values))
        # No calculated fields were filled. A viewer may leave all sample zeroes in place.
        assert "Differs from" not in private(g)
        assert private(g).count("Recorded only.") == 1
        await command("pdf export")
        assert "Select one" in private(g)
        with g.db.db:
            for name, subject in (("A · B", ""), ("C\\D", "E · F")):
                g.db.execute("INSERT INTO im_specialisations(character_id,skill,name,subject,advances) "
                             "VALUES (?,?,?,?,1)", (n, "Kiting", name, subject))
        owner = Viewing(str(g.uid("hero")), n, access=audience.EDIT)
        assert sheet.scores(g.db, n)["Sp"] == 40
        name, fields, notes = character_pdf.values(g.db, n, owner)
        actual = {k: fields[v] for k, v in table.names.items()}
        assert name == "Harbour" and actual["special:1:total"] == "55" and actual["weapon:1:test"] == "55"
        assert actual["special:1:name"] == "Kiting (Tails)"
        assert actual["standing:2:faction"] == "Harbour" and actual["standing:2:rating"] == "0"
        assert "Harbour · base 0, talent +4, in play +4" in character_pdf.report(notes)
        assert not any(note.reason == "sheetpdf_gear" for note in notes)
        del values["special:1:name"]
        values.update({"item:1:name": "Plum ×1 [0]", "item:2:name": "Orange ×1 [0]"})
        for key, expected in values.items():
            assert actual[key] == expected, (key, actual[key], private(g)[:600])
        assert actual["armour:1:protection"] == "2"
        assert actual["base:Whistling"] == "40" and actual["stat:Sp"] == "40"
        pdf = await download("pdf export", sheet=n)
        assert PdfReader(BytesIO(pdf)).get_fields()["Margin"]["/V"] == "Hidden"
        positions = {w.get_object()["/Rect"][1]: w.get_object().get("/V")
                     for page in PdfReader(BytesIO(pdf)).pages for w in page["/Annots"]}
        assert positions[65] == "Plum ×1 [0]" and positions[35] == "Orange ×1 [0]"
        second = await upload(pdf)
        assert n != second and not g.has("im_sheets", character_id=second, finished=1)
        assert character_pdf.values(g.db, second, owner)[1] == fields
        assert "Differs from" not in private(g), private(g)[:850]
        for name, subject in (("A · B", ""), ("C\\D", "E · F")):
            assert g.has("im_specialisations", character_id=second, name=name, subject=subject)
        assert g.has("im_gear", character_id=second, name="Teapot", encumbrance=0, quantity=1)
        assert g.has("im_gear", character_id=second, name="Satchel", quantity=0, encumbrance=2)
        assert standing.Book(g.db, second).total("harbour") == 4
        with g.db.db:
            g.db.execute("UPDATE im_standing SET rating=1 WHERE character_id=? AND faction='Harbour'", (second,))
            g.db.execute("UPDATE im_gear SET worn=0,quantity=1 WHERE character_id=? AND name='Satchel'", (second,))
            g.db.execute("UPDATE im_weapons SET modifications='spare-spring' WHERE character_id=?", (second,))
        _, changed, notes = character_pdf.values(g.db, second, owner)
        text = character_pdf.report(notes)
        assert "Harbour · base 1, talent +4, in play +5" in text and changed[table.names["standing:2:rating"]] == "1"
        assert sum(note.reason == "sheetpdf_gear" for note in notes) == 2
        assert "Satchel · carried" in text and "Spare Spring" in text and "Magazine 9" in text
        assert changed[table.names["weapon:1:magazine"]] == "3"
        invalid = {"name": "Gap", "notes": "q" * 400, "power:1:cost": "copper", "power:10:target": "tall",
                   "origin": "flower", "weapon:1:name": "Pinwheel", "weapon:1:damage": "oops", "start:Sp": "98",
                   "standing:1:faction": "Cirrus", "standing:1:contacts": '"Oops', "stat:Sp": "99",
                   "paid:Sp": "3", "fate_total": "1", "fate_now": "7", "afflictions": "Unknown"}
        bad = await upload(blank(table, invalid))
        assert "Cirrus" in private(g) and "Oops" in private(g) and "Differs from" in private(g)
        assert not g.has("im_weapons", character_id=bad)
        assert "Sp" not in sheet.scores(g.db, bad)
        assert all(v in private(g) for v in ("copper", "tall", "flower", "oops", "Unknown")), private(g)[:700]
        assert g.has("im_sheets", character_id=bad, fate_total=3, fate_now=3)
        await g.cmd("campaign create", name="Cloud", who=GM)
        await g.cmd("gm invite", player=player(g), who=GM)
        hero = g.number("Amber")
        await g.cmd("campaign join", sheet=str(hero))
        with g.db.db:
            g.db.execute("UPDATE im_sheets SET notes='secret',talents='clue' WHERE character_id=?", (hero,))
        pdf = await download("pdf cast", sheet=hero, who=GM)
        assert not PdfReader(BytesIO(pdf)).get_fields()["Margin"]["/V"]
        assert "clue" not in private(g) and "secret" not in private(g)
        pdf = await download("pdf party")
        doc = PdfReader(BytesIO(pdf)).get_fields()
        assert doc["Hill.red"]["/V"] == "Amber" and doc["Hill.blue"]["/V"] == ""
        await command("pdf party", who="peer")
        assert "as a member" in private(g)
        cid = str(g.last("campaign_records", "campaign_id"))
        await command("pdf party", campaign=cid)
        assert "as a member" in private(g)
        await g.cmd("combatant new", name="Grub", wounds=9, role="Pawn", who=GM)
        await command("pdf cast", sheet=g.number("Grub"), who=GM)
        assert "Combatant cards" in private(g)
        await g.press(await g.cmd("gm end", who=GM), "Confirm", who=GM)
        await command("pdf party", campaign=cid, who=GM)
        assert ".pdf" in private(g)

    await world.scenario(game.spec("im_forms.transfer", False, False), lambda row: None, transfer)


if __name__ == "__main__":
    import asyncio
    asyncio.run(exercise())
else:
    from tests.form_fixture import isolated_check
    test_character_and_party = isolated_check(__file__, timeout=100)
