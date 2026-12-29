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
        weapon = db.execute("INSERT INTO eote_weapons VALUES(NULL,13,'Loop','kite_mending',5,0,2,'nest','{}','')"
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

