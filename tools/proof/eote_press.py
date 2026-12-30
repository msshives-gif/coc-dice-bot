"""A real attack to carry to another reader. Uses only invented fixture words."""
from contextlib import closing
import sqlite3
import time

from engine.discord import controls, roll_posts
from engine.table import actions, results
from engine.table.confirmation import Button, OfferButton
from engine.table.records import About, Action, Request, Viewer
from eotebot.campaigns import check_table
from eotebot.content import content


def fight(path, channel, cid):
    with closing(sqlite3.connect(path)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("INSERT INTO campaign_people(campaign_id,user_id,role,status) VALUES (?,'8','player','active')",
                   (cid,))
        db.execute("INSERT INTO campaign_cast(campaign_id,character_id,user_id) VALUES (?,12,'8')", (cid,))
        db.execute("INSERT INTO characters(character_id,owner,name,variant) VALUES (13,'7','Mist','rival')")
        db.execute("INSERT INTO eote_sheets(character_id,finished,wound_threshold) VALUES (13,1,15)")
        db.executemany("INSERT INTO eote_scores VALUES (13, ?, 3)", [(code,) for code in content().characteristics])
        db.execute("INSERT INTO eote_cards VALUES (13,?)", (cid,))
        db.execute("UPDATE eote_sheets SET wound_threshold=15,strain_threshold=15 WHERE character_id=12")
        weapon = db.execute("INSERT INTO eote_weapons(character_id,name,skill,damage,adds,rating,"
                            "band,qualities,note) VALUES(13,'Loop','kite_mending',5,0,2,'nest','{}','')"
                            ).lastrowid
        options = dict(check_table(db, channel, "7"), weapon=weapon, target=12)

    def start(request, button=None):
        req = Request(request, "7", channel, Action("start_test", 13), in_place=True)
        return actions.start_test(path, req, "kite_mending", options, confirm=button,
                                  dice=lambda n, sides: [4] * n)

    preview = start("803")
    number, = start("804", Button.shown(preview.confirmation)).tests
    about = About("test", number)
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        offers = results.offers_for(db, about, Viewer("7"), "channel", int(time.time()), channel)
        return {o.key: controls.stamped(roll_posts.code(OfferButton.shown(about, o), "channel")) for o in offers}


def recovery(path, channel, cid):
    from apps.eote_bot.encounters import Card
    from eotebot import encounters

    with closing(sqlite3.connect(path)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("INSERT INTO characters(character_id,owner,name,variant) VALUES (14,'7','Cloud','minion')")
        db.execute("INSERT INTO eote_sheets(character_id,finished,wound_threshold) VALUES (14,1,5)")
        db.executemany("INSERT INTO eote_scores VALUES (14, ?, 3)", [(code,) for code in content().characteristics])
        db.execute("INSERT INTO eote_cards VALUES (14,?)", (cid,))
        db.execute("UPDATE eote_sheets SET strain=3 WHERE character_id=12")
        options = dict(check_table(db, channel, "7"), care=True, target=12)

    def start(request, button=None):
        req = Request(request, "7", channel, Action("start_test", 13), in_place=True)
        return actions.start_test(path, req, "root_binding", options, confirm=button,
                                  dice=lambda n, sides: [4] * n if sides == 8 else [3] * n)

    preview = start("805")
    number, = start("806", Button.shown(preview.confirmation)).tests
    about = About("test", number)
    opened = encounters.submit(path, "807", "7", channel, "81", cid, "open")
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        offers = results.offers_for(db, about, Viewer("8"), "channel", int(time.time()), channel)
        buttons = {o.key: controls.stamped(roll_posts.code(OfferButton.shown(about, o), "channel")) for o in offers}
        view = Card(encounters.get(db, opened.detail), empty=True)
        controls.prepare(view)
        buttons.update({b.label: b.custom_id for b in view.children if not b.disabled})
    return buttons


def spend(path):
    from apps.eote_bot import spending
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        number, = db.execute("SELECT min(test_id) FROM tests WHERE character_id=13").fetchone()
        state = results.position(db, About("test", number), int(time.time()))
        buttons = []
        spending.controls(db, state, Viewer("7"), "channel", buttons)
        return {b.label: controls.stamped(b.custom_id) for b in buttons}


async def tree_controls(bot, path, view, message, reply):
    """Carry actual menu addresses as well as the sheet buttons that led to them."""
    from engine.discord import sheets

    def owner():
        return message(bot, user=8, channel=85)

    def button(page, label):
        item, = [b for b in page.children if getattr(b, "label", None) == label]
        assert not item.disabled
        return item

    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE eote_sheets SET career='Weaver',specialisations='Spindle',experience=20 WHERE character_id=12")
        row = db.execute("INSERT INTO eote_talents(character_id,name,tree,tier,paid) "
                         "VALUES(12,'Thorn','Spindle',2,6)").lastrowid
    _, panel = sheets.draw(owner(), 12, "rows", place=sheets.Place("", "advancement"))
    _, talents = sheets.draw(owner(), 12, "rows", place=sheets.Place("", "talents", row=row))
    _, trees = sheets.draw(owner(), 12, "rows", place=sheets.Place("", "trees", row=1))
    found = {label: button(page, label).custom_id for page, label in (
        (view, "Talent trees"), (panel, "Mark career skills"), (talents, "Place on tree"), (trees, "Buy talent here"))}
    for page, label in ((trees, "Buy talent here"), (panel, "Buy specialisation"), (talents, "Place on tree")):
        it = owner()
        await button(page, label).callback(it)
        select, = reply(it)["view"].children
        assert select.options
        found["select " + label] = controls.stamped(select.custom_id)
    return found


async def progress(bot, path, view, message, reply, cid):
    from apps.eote_bot.campaigns import change

    buttons = spend(path)
    buttons.update({b.label: b.custom_id for b in view.children
                    if getattr(b, "label", None) in ("Advancement", "Talents", "Gear")})
    it = message(bot, user=7, channel=85)
    await change(it, "award", amount=6, reason="Festival")
    prompt = reply(it)["view"]
    buttons["Award"] = next(b.custom_id for b in prompt.children if b.label == "Confirm")
    assert {"Spend advantage", "Advancement", "Gear", "Talents", "Award"} <= set(buttons), buttons.keys()
    return buttons
