"""Copy-only probes for delivery and the game writes that the separate launchers inherit."""
from contextlib import closing
from functools import partial
import hashlib
import json
from pathlib import Path
import sqlite3
import time
from types import SimpleNamespace

from engine import launch
from scripts.switch_files import FIRST, KEYS, SECOND, read, require, save

PROBE = "switch-delivery-probe"


def pending(db):
    return [row[0] for row in db.execute("SELECT id FROM sheet_outbox WHERE delivery='pending' ORDER BY id")]


class Delivery:
    def __init__(self, database, mode, channel):
        self.database = database
        self.mode = mode
        self.sent = []
        if mode == "universal":
            with closing(sqlite3.connect(database(FIRST))) as db, db:
                require(not db.execute("SELECT 1 FROM sheet_outbox WHERE interaction_id=?", (PROBE,)).fetchone())
                db.execute("""INSERT INTO sheet_outbox(interaction_id,channel_id,actor_id,investigator_id,
                              name,field,old_value,new_value,delivery,created_at)
                              VALUES(?,?,'7',1,'SwitchDeliveryProbe','name','Before','After','pending',strftime('%s','now'))""",
                           (PROBE, channel or "82"))
            with closing(sqlite3.connect(database(SECOND))) as db:
                save(Path("pending.json"), pending(db))

    async def fetch(self, number):
        async def send(content, **kwargs):
            if "SwitchDeliveryProbe" in content:
                self.sent.append(number)
            return SimpleNamespace(id=81)
        return SimpleNamespace(id=number, send=send)

    def check(self):
        require(len(self.sent) == int(self.mode == "universal"))
        if self.mode != SECOND:
            with closing(sqlite3.connect(self.database(FIRST))) as db:
                row = db.execute("""SELECT channel_id,delivery,late FROM sheet_outbox
                                    WHERE interaction_id=?""", (PROBE,)).fetchone()
                require(row and row[1:] == ("public", 1))
                if self.sent:
                    require(str(self.sent[0]) == row[0])
                require(not db.execute("""SELECT 1 FROM sheet_outbox WHERE delivery='pending'
                                          AND channel_id IS NOT NULL""").fetchone())
        if self.mode != FIRST:
            with closing(sqlite3.connect(self.database(SECOND))) as db:
                require(pending(db) == read(Path("pending.json")))


def prepare_cast(path, row):
    """An invented finished sheet on the copy. Take a score name from the installed catalogue."""
    from engine.storage.connection import get_conn
    from engine.table import actions, contracts, records
    from engine.table.roster import roster
    from imbot.content import content

    def run(action, writer):
        request = records.Request("switch-" + action.kind, "8", row["channel"], action)
        result = actions.run(path, request, writer)
        require(result.status == "done")
        return result

    made = run(records.Action("start"), lambda call: contracts.start_sheet(call, "Probe", SECOND, limit=5))
    sheet = made.made.character
    scores = content().characteristics
    edits = tuple(contracts.Edit("stat:" + key, "set", "50") for key in scores)
    change = contracts.Change("edit", sheet, edits, "", {})
    run(change.action(), partial(contracts.make_change, change=change))
    run(records.Action("finish", sheet), contracts.finish_sheet)
    with get_conn(path) as db:
        table = roster(db)
        table.invite("7", row["campaign"], "8")
        table.join("8", row["campaign"], sheet)
    return sheet, next(iter(scores.values()))


def write_count(path, campaign):
    from engine.storage.connection import get_conn
    from engine.storage.one_tx import one_tx
    from engine.table import counts

    with get_conn(path) as db, one_tx(db) as tx:
        before = counts.current(tx, campaign)
        require(before == counts.Counts())
        after = before.spend((), {"probe": 3}).hold(counts.Hold("probe", "7", None))
        counts.append(tx, campaign, "7", int(time.time()), "credit", "probe", before, after,
                      request="switch-count")


def verify_count(db, campaign):
    from engine.table import counts

    entry, = counts.recent(db, campaign)
    require((entry.actor, entry.operation, entry.reason, entry.previous) == ("7", "credit", "probe", {}))
    state = counts.current(db, campaign)
    require(state == entry.state == counts.Counts(1, {"probe": 3}, (counts.Hold("probe", "7", None),)))
    require(state.available("probe") == 2)


def private_card(calls, code):
    """Keep a fingerprint of the visible result, without storing a copy of the rendered card."""
    (_, (text, embed), controls, _), = [call for call in calls if call[3]]
    require(code in (text + str(embed)).lower() and controls and embed)
    for _, body, _, hidden in calls:
        require(hidden or code not in str(body).lower())
    visible = [embed.get(field) for field in ("title", "description", "fields")]
    require(any(visible))
    return hashlib.sha256(json.dumps(visible, sort_keys=True).encode()).hexdigest()


async def concealed(client, path, guild, row, packet):
    with launch.using(client.started[SECOND]):
        sheet, subject = prepare_cast(path, row)
    options = [dict(name="test", type=1, options=[
        dict(name="sheet", type=4, value=sheet), dict(name="subject", type=3, value=subject)])]
    calls = await packet(client, guild, row["channel"], name="gm", options=options, capture=True)
    require(all(call[0] == client.started[SECOND] for call in calls))
    with closing(sqlite3.connect(path)) as db:
        result, = db.execute("""SELECT test_id,request,shown_id FROM tests
                                WHERE campaign_id=? AND channel=? AND visibility='concealed'
                                AND character_id=?""", (row["campaign"], row["channel"], sheet)).fetchall()
    code = result[2]
    require(len(code) == 6 and not code.isdecimal())
    row["secret"] = result
    row["card"] = private_card(calls, code)


async def returned(client, guild, packet, phase):
    from engine.text.i18n import render

    phase("concealed code")
    row = read(Path("writes.json"))[SECOND]
    code = row["secret"][2]
    options = [dict(name="code", type=3, value=code)]
    calls = await packet(client, guild, row["channel"], name="rolls", options=options, capture=True)
    require(len(calls) == 1 and private_card(calls, code) == row["card"])
    denied = await packet(client, guild, row["channel"], name="rolls", options=options, actor="8")
    require(denied[3] and denied[1] == render("jr_missing", "en") and not denied[2])
    save(Path("code-return.json"), 1)


async def write(client, database, guild, packet, phase):
    from engine.discord import controls
    from engine.table import prompts
    from engine.table.confirmation import Button

    saved = {}
    for key, channel in zip(KEYS, ("801", "802")):
        path = database(key)
        with closing(sqlite3.connect(path)) as db:
            require(channel not in client.channel_games and not db.execute(
                "SELECT 1 FROM campaign_links WHERE channel_id=?", (channel,)).fetchone())
            before = db.execute("SELECT coalesce(max(test_id),0) FROM tests").fetchone()[0]
        client.channel_games[channel] = key
        phase("roll write")
        if key == FIRST:
            name, options = "check", [dict(name="target_or_skill", type=3, value="50")]
        else:
            name, options = "test", [dict(name="subject", type=3, value="Probe"), dict(name="value", type=4, value=50)]
        reply = await packet(client, guild, channel, name=name, options=options)
        require(reply[0] == client.started[key])
        with closing(sqlite3.connect(path)) as db:
            roll, = db.execute("SELECT test_id, request FROM tests WHERE channel=? AND test_id>?",
                               (channel, before)).fetchall()
            if key == SECOND:
                message, = db.execute("""SELECT message_id FROM posts WHERE about_kind='test'
                                         AND about_id=? AND part=0 AND private=0""", (roll[0],)).fetchone()
                save(Path("sent.json"), [roll[0], channel, message])
        phase("campaign write")
        options = [dict(type=1, name="create", options=[
            dict(name="name", type=3, value="Rehearsal"), dict(name="game", type=3, value=key)])]
        reply = await packet(client, guild, channel, name="campaign", options=options)
        require(reply[0] == client.started[key])
        with closing(sqlite3.connect(path)) as db:
            campaign, = db.execute("""SELECT campaign_id FROM campaign_records JOIN campaign_links USING(campaign_id)
                                      WHERE channel_id=? AND name='Rehearsal' AND created_by='7'""", (channel,)).fetchone()
        saved[key] = dict(roll=roll, campaign=campaign, channel=channel)

    phase("campaign count")
    with launch.using(client.started[SECOND]):
        write_count(database(SECOND), saved[SECOND]["campaign"])
    phase("concealed code")
    await concealed(client, database(SECOND), guild, saved[SECOND], packet)
    phase("question answer")
    with launch.using(client.started[FIRST]):
        button = Button("start_test", None, "", None, "7", "803", int(time.time()) + 3600, bytes(12), 1)
        prompts.remember(database(FIRST), button, prompts.Asked("roll", {}, False))
        code = controls.active.stamp + "x" + button.encode()[1:]
    await packet(client, guild, "803", custom=code)
    saved[FIRST]["button"] = button.encode()
    save(Path("writes.json"), saved)
    verify(database, KEYS, phase)


def verify(database, keys, phase, *, returning=False):
    from engine.table import shown_ids

    saved = read(Path("writes.json"))
    for key in keys:
        row = saved[key]
        with closing(sqlite3.connect(database(key))) as db:
            require(db.execute("SELECT 1 FROM tests WHERE test_id=? AND request=? AND channel=?",
                               (*row["roll"], row["channel"])).fetchone())
            require(db.execute("""SELECT 1 FROM campaign_records JOIN campaign_links USING(campaign_id)
                                  WHERE campaign_id=? AND name='Rehearsal' AND channel_id=?""",
                               (row["campaign"], row["channel"])).fetchone())
            if key == FIRST:
                require(db.execute("""SELECT 1 FROM question_records WHERE kind='confirm' AND status='withdrawn'
                                      AND answer='cancel' AND json_extract(snapshot,'$.button')=?""",
                                   (row["button"],)).fetchone())
            if key == SECOND:
                phase("campaign count")
                verify_count(db, row["campaign"])
                if returning:
                    save(Path("count-return.json"), 1)
                phase("concealed code")
                number, request, code = row["secret"]
                require(shown_ids.lookup(db, None, code) == (number, None))
                require(db.execute("""SELECT 1 FROM tests WHERE test_id=? AND request=? AND campaign_id=?
                                      AND visibility='concealed'""", (number, request, row["campaign"])).fetchone())
