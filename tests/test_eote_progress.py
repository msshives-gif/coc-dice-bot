"""Boundaries on the invented price, load and roll tables."""
from contextlib import closing
from pathlib import Path
import sqlite3


def test_advancement_and_carrying_tables():
    from eotebot.advancement import training
    from eotebot.content import read_file
    from eotebot.gear import totals

    book = read_file(Path(__file__).with_name("eote_fixture.json"))
    assert training(book.advancement, 0, True) == 3
    assert training(book.advancement, 2, True) == 9
    assert training(book.advancement, 2, False) == 16

    pack = [dict(encumbrance=1, quantity=1, increase=0, worn=1),
            dict(encumbrance=3, quantity=3, increase=1, worn=0)]
    assert totals(book.gear, 3, pack, 1) == (10, 10, 0)
    assert totals(book.gear, 3, pack, 4) == (13, 10, 3)
    pack[0]["worn"] = 0
    assert totals(book.gear, 3, pack, 1) == (11, 10, 1)


def test_spends_and_critical_share_only_the_good_side():
    from eotebot.spending import balance, critical

    net = dict(effects=7, triumph=2, despair=1)
    log = [dict(side="good", ordinary=2, special=0), dict(side="bad", ordinary=0, special=1)]
    left = balance(net, log, "good")
    assert critical(left, 2, 3) == (4, 4, 1)
    assert critical(left, 0, 1) == (2, 0, 1)
    payment = dict(ordinary=4, special=1)
    assert balance(net, log, "good", payment) == (1, 1)
    assert balance(net, log, "bad", payment) == (0, 0)


def test_upgrade_keeps_carried_rows_and_group_damage():
    schema = Path(__file__).parents[1] / "eotebot" / "schema"
    with closing(sqlite3.connect(":memory:")) as db:
        for step in ("001", "101", "102"):
            db.executescript(next(schema.glob(step + "_*.sql")).read_text("utf8"))
        db.execute("INSERT INTO eote_sheets(character_id,wounds,members,wound_threshold) VALUES(7,9,4,12)")
        db.execute("INSERT INTO eote_weapons VALUES(NULL,7,'Cord','kite_mending',3,0,1,'nest','{}','')")
        db.executescript((schema / "103_eote_advancement_gear.sql").read_text("utf8"))
        assert db.execute("SELECT members,wounds,earned,experience,credits FROM eote_sheets").fetchone() == (4, 9, 0, 0, 0)
        assert db.execute("SELECT character_id,name,encumbrance FROM eote_weapons").fetchone() == (7, "Cord", 0)
        db.execute("INSERT INTO eote_talents VALUES(NULL,7,'Moss','Spindle',1,0)")
        db.executescript((schema / "104_eote_talent_boxes.sql").read_text("utf8"))
        assert db.execute("SELECT name,paid,code,spec,box FROM eote_talents").fetchone() == ("Moss", 0, None, None, None)
        db.executescript((schema / "105_eote_creation.sql").read_text("utf8"))
        db.execute("UPDATE eote_sheets SET soak_extra=7,ranged=2,melee=3")
        db.execute("INSERT INTO eote_gear VALUES(NULL,7,'veil','Dew veil',1,1,1,0,0)")
        before = db.total_changes
        db.executescript((schema / "106_eote_equipment.sql").read_text("utf8"))
        assert db.total_changes == before
        assert db.execute("SELECT soak_extra,ranged,melee,armour_add FROM eote_sheets").fetchone() == (7, 2, 3, 0)
        assert db.execute("SELECT name,notices FROM eote_weapons").fetchone() == ("Cord", "[]")
        assert db.execute("SELECT worn FROM eote_gear").fetchone() == (1,)
