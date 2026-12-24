"""A small game with a shared workshop."""
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import replace
from pathlib import Path
import sqlite3
import tempfile
from threading import Barrier

import pytest

from engine.launch import current
from engine.rolling import dice
from engine.storage import campaigns, history, migrate, questions
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table import contracts
from engine.table.actions import preview_input, run
from engine.table.confirmation import Button
from engine.table.contracts import EventPermit, EventScope, Value, Values
from engine.table.journal import JournalError, Line, Pays, UnauthorizedRecord, UnsettledDebit, WrongPrice
from engine.table.records import Action, Need, Outcome, Request, Rules, Throw
from tests.helpers import SeqRandom


def rules(tx, campaign, character):
    return Rules({}, 1)


def values(tx, character, keys, viewer, place, purpose):
    revision, balance = tx.execute("SELECT revision, tokens FROM characters JOIN wallets USING(character_id) "
                                   "WHERE character_id=?", (character,)).fetchone()
    return Values(revision, (Value("tokens", balance, balance, revision),))


def scope(tx, request):
    if request.action.kind == "visit":
        return EventScope("guest", ())
    if request.action.kind != "shop":
        return None
    costs = tx.execute("SELECT character_id, fee FROM wallets WHERE shop=? ORDER BY character_id",
                       (request.campaign,)).fetchall()
    return EventScope("anyone", tuple(EventPermit("fee", i, {"tokens": -fee}) for i, fee in costs),
                      optional=(EventPermit("note", 1), EventPermit("delivery", 3, {"tokens": -1}),
                                EventPermit("credit", 1, adjusts=("tokens",))), question=7)


def journal_tables(conn):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='receipts'").fetchone():
        conn.executescript((Path(__file__).resolve().parents[1] / "engine/schema/010_journal.sql").read_text("utf8"))
        conn.commit()


@pytest.fixture(scope="module")
def workshop_image():
    with get_conn(":memory:") as conn:
        journal_tables(conn)
        conn.executescript("""
            CREATE TABLE wallets (character_id INTEGER PRIMARY KEY, shop INTEGER, tokens INTEGER, fee INTEGER);
            INSERT INTO characters(owner,name,variant) VALUES ('A','Red','x'), ('B','Blue','x'), ('C','Green','x');
            INSERT INTO wallets VALUES (1,4,10,2), (2,4,8,3), (3,5,7,1);
        """)
        schema = Path(__file__).resolve().parents[1] / "engine/schema"
        with conn:
            migrate._atomic_batch(conn, (schema / "013_campaigns.sql").read_text("utf8") +
                                  (schema / "014_history.sql").read_text("utf8") +
                                  (schema / "015_questions.sql").read_text("utf8") +
                                  (schema / "016_tests.sql").read_text("utf8") +
                                  (schema / "017_posts.sql").read_text("utf8"))
        conn.execute("PRAGMA foreign_keys=ON")
        with conn:
            conn.execute("INSERT INTO question_records(question_id,kind,audience,snapshot) "
                         "VALUES (7,'rent','manager','{}'), (8,'rent','manager','{}')")
            conn.execute("INSERT INTO campaign_records(campaign_id,name,created_by) VALUES(4,'Workshop','M')")
            for actor in ("M", "17"):
                campaigns.set_person(conn, 4, actor, "manager", "active")
        return conn.serialize()


@pytest.fixture
def workshop(monkeypatch, workshop_image):
    game = replace(current(), key="workshop", title="Workshop", campaign_gm_role="manager", event_scope=__name__ + ":scope",
                   read_result=__name__ + ":finish_result", may_change=__name__ + ":repair",
                   rules_in_force=__name__ + ":rules", read_values=__name__ + ":values")
    monkeypatch.setattr(contracts, "current", lambda: game)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "workshop.db"
        path.write_bytes(workshop_image)
        with get_conn(path) as conn:
            yield path, conn, Request("collect", "M", "c", Action("shop"), campaign=4)


def finish_result(tx, item, now, sides):
    from engine.table.records import Comparison, Result
    if hasattr(item, "history"):
        return Result(item.id, item.version, True, "done", False, (), None)
    return Comparison(item.id, item.state, item.version, None, sides, (), "first", "finish", 1)


def repair(test, how):
    return None if how == "repair" else "closed"


def test_workshop_set(workshop):
    import json
    from types import SimpleNamespace
    from engine.table.test_sets import run_set

    _, db, _ = workshop
    with run_set(db) as batch:
        for size in (6, 8):
            batch.begin()
            dice.roll_dice(1, size)
            n = batch.new_test("A", 1, None, "finish", "finish", "c", 1, {})
            batch.join(1, n, until=batch.now + 60)
            dice.roll_dice(1, 4)
    assert [json.loads(r[0])[0]["sides"] for r in db.execute(
        "SELECT throws FROM test_versions ORDER BY test_id")] == [6, 8]
    assert [t["sides"] for t in json.loads(db.execute("SELECT outcome FROM receipts").fetchone()[0])["throws"]] == [4, 4]
    with run_set(db) as batch:
        item = SimpleNamespace(id=1)
        assert batch.allow(item, "repeat") == "closed"
        assert batch.allow(item, "repair") is None
        db.execute("UPDATE wallets SET tokens=8 WHERE character_id=1")
        batch.adjust(1, 2, {}, "A", "fee", {}, None, {"tokens": (10, 8)})
        batch.begin()
        dice.roll_dice(1, 12)
        batch.new_test("A", 1, None, "finish", "finish", "c", 1, {})
    saved = db.execute("SELECT outcome FROM receipts WHERE request=?", (batch.request,)).fetchone()
    assert json.loads(saved[0])["tests"] == [1, 3]
    assert db.execute("SELECT count(*) FROM payments WHERE version=2").fetchone()[0] == 1


def test_return_batch(workshop):
    _, db, _ = workshop
    with one_tx(db) as tx:
        first, second = (history.append(tx, 4, i, "M", "manager", "lend", "tool", None, "saw",
                                        quiet=True, ref=-1) for i in (1, 2))
        history.note(tx, first, "mp_before", 0)
    with one_tx(db) as tx:
        back = history.append(tx, 4, None, "M", "manager", "return", "tool", "saw", None, reverts=first)
        with pytest.raises(sqlite3.OperationalError, match="rowid"):
            tx.execute("""INSERT OR REPLACE INTO event_notes(rowid,event_id,key,value)
                          SELECT rowid,?,'belief_source',0 FROM event_notes
                          WHERE event_id=? AND key='mp_before'""", (back, first))
        history.reverse(tx, back, first, second)
        history.note(tx, second, "rack", 2)
        with pytest.raises(sqlite3.IntegrityError):
            history.note(tx, first, "mp_before", 1)
    with one_tx(db) as tx, pytest.raises(sqlite3.IntegrityError):
        history.note(tx, first, "shelf", 3)
    with pytest.raises(sqlite3.IntegrityError, match="import"), db:
        db.execute("INSERT INTO events(origin,kind,actor,lines,created_at) VALUES ('import','lend','M','[]',1)")
    assert [tuple(r) for r in db.execute("SELECT event_id, reversed_by FROM event_reversals ORDER BY event_id")] == [
        (first, back), (second, back)]
    assert tuple(db.execute("SELECT quiet, ref, origin FROM events WHERE event_id=?", (first,)).fetchone()) == (
        1, -1, "action")


def test_workshop_records(workshop):
    path, conn, req = workshop
    with conn:
        n = campaigns.create(conn, "West", "A")
        campaigns.rename(conn, n, "East")
        campaigns.link(conn, n, "9", None, "A")
        campaigns.link(conn, n, "2", None, "A")
        assert campaigns.channels(conn, n) == ["9", "2"]
        assert campaigns.unlink(conn, n, "2") == 1
        campaigns.save_settings(conn, n, 1, "clay", "A")
        assert tuple(campaigns.latest_settings(conn, n)) == (1, "clay")
        campaigns.activate(conn, n, 1, "A")
        campaigns.release(conn, n, 1)
        campaigns.archive(conn, n)
        assert tuple(campaigns.record(conn, n))[1:3] == ("East", "archived")
        campaigns.link(conn, 4, "9", None, "M")
        assert campaigns.linked(conn, "9")[0] == 4
        campaigns.set_person(conn, 4, "X", "guest", "invited")

    def visit(call):
        assert call.authority == "anyone"
        return Outcome("done")

    assert run(path, replace(req, actor="X", action=Action("visit")), visit).status == "done"
    assert tuple(conn.execute("SELECT json_type(outcome,'$.role'), json_extract(outcome,'$.rules_version') "
                              "FROM receipts").fetchone()) == ("null", 1)


def collect(call, fault=None):
    assert call.authority == "manager"
    for i, old, fee in ((1, 10, 2), (2, 8, 3)):
        with one_tx(call.tx) as tx:
            tx.execute("UPDATE wallets SET tokens=tokens-? WHERE character_id=?", (fee, i))
            if fault == "missing" and i == 2:
                continue
            if fault == "balance" and i == 2:
                tx.execute("UPDATE wallets SET tokens=0 WHERE character_id=2")
            if fault == "price" and i == 2:
                fee = 1
            payer = 1 if fault == "payer" else i
            call.journal.event("fee", i, lines=(Line("tokens", old, old - fee),),
                               pays=Pays("entry", payer, i, "wallet", False))
    if fault == "other":
        call.journal.event("note", 2)
    if fault in ("note", "credit"):
        call.tx.execute("UPDATE wallets SET tokens=9 WHERE character_id=1")
        call.journal.event(fault, 1, lines=(Line("tokens", 8, 9),))
    if fault == "silent":
        call.tx.execute("UPDATE wallets SET tokens=6 WHERE character_id=3")
    if fault == "extra":
        call.journal.event("note", 1)
        call.journal.event("note", 1)
    return Outcome("done")


def test_only_the_authorized_events(workshop):
    path, conn, req = workshop
    before = conn.serialize()
    for fault, error in (("other", UnauthorizedRecord), ("missing", UnauthorizedRecord),
                         ("payer", UnsettledDebit), ("price", WrongPrice), ("balance", UnsettledDebit),
                         ("extra", UnauthorizedRecord), ("note", UnsettledDebit), ("silent", UnsettledDebit)):
        with pytest.raises(error):
            run(path, req, lambda call: collect(call, fault))
        assert conn.serialize() == before

    def confirm(call):
        assert call.authority == "manager"
        if not call.confirmed:
            return Outcome("needs", need=Need(("fee",), "Collect?", {}, ({"tokens": -2}, {"tokens": -3})))
        return collect(call, "credit")

    req = replace(req, actor="17", channel="22")
    button = Button.shown(run(path, req, confirm).confirmation)
    result = run(path, req, confirm, confirm=button, preview=lambda ctx: preview_input(ctx, confirm, req.expect))
    assert result.status == "done"
    assert conn.execute("SELECT tokens FROM wallets WHERE character_id=1").fetchone()[0] == 9
    assert run(path, req, None).status == "replayed"


def test_two_connections(workshop):
    path, conn, req = workshop
    start = Barrier(2)

    def press():
        start.wait(timeout=10)
        return run(path, req, collect)

    with ThreadPoolExecutor(2) as pool:
        results = [pool.submit(press) for _ in range(2)]
    a, b = (future.result() for future in results)
    assert {a.status, b.status} == {"done", "replayed"}
    assert a.events == b.events and len(a.events) == 2
    assert [r[0] for r in conn.execute("SELECT tokens FROM wallets ORDER BY character_id")] == [8, 5, 7]
    assert [tuple(r) for r in conn.execute("SELECT character_id,authority FROM events ORDER BY event_id")] == [
        (1, "manager"), (2, "manager")]
    assert conn.execute("SELECT count(*) FROM receipts").fetchone()[0] == 1


def test_workshop_delivery_and_answer(workshop):
    _, db, _ = workshop
    with one_tx(db) as tx:
        key = questions.ask(tx, "fire", "{}", "manager", campaign=4, character=1, subject=19)
        questions.posted(tx, key, "31", "c")
        questions.present(tx, key, "Glaze?", None, None)
        questions.move(tx, key, "32")

    def read(tx, number):
        return tx.execute("SELECT * FROM question_records WHERE question_id=?", (number,)).fetchone()

    def press():
        return questions.answering(db, key, "M", "yes", read=read, closed=lambda *_: ValueError("decided"))

    before = db.serialize()
    with pytest.raises(RuntimeError, match="only one stale question"), press() as (tx, row):
        questions.ask(tx, "fire", "{}", "manager")
        raise questions.StaleAnswer(ValueError("cooled"))
    assert db.serialize() == before
    with press() as (tx, row):
        assert (row["message_id"], row["channel_id"], row["snapshot"]) == ("32", "c", '{"prompt":"Glaze?"}')
        other = questions.ask(tx, "fire", "{}", "manager", subject=19)
        assert questions.revise(tx, other, '{"batch":1}')
        questions.close_matching(tx, "withdrawn", "SELECT question_id FROM question_records "
                                 "WHERE object_id=:item AND question_id<>:key", dict(item=19, key=key))
    assert read(db, other)["status"] == "withdrawn"
    assert read(db, key)["answer"] == "yes"
    with pytest.raises(ValueError, match="decided"), press():
        pytest.fail("second answer")


def test_refusal(workshop):
    path, conn, req = workshop
    before = conn.serialize()
    stale = Outcome("refused", why="changed", close_question=7)

    def edited(call):
        call.tx.execute("DELETE FROM wallets")
        return stale

    def recorded(call):
        with one_tx(call.tx) as tx:
            history.append(tx, 4, 1, "M", "manager", "lend", "tool", None, "saw")
        return stale

    def caught(call):
        with one_tx(call.tx) as inner:
            with pytest.raises(UnauthorizedRecord):
                replace(call.journal, tx=inner).event("note", 3)
        return stale

    for writer in (edited, recorded, caught, lambda call: replace(stale, close_question=8)):
        with pytest.raises(JournalError):
            run(path, req, writer)
        assert conn.serialize() == before
    assert run(path, req, lambda call: stale) == stale
    assert run(path, req, collect) == stale
    assert [tuple(r) for r in conn.execute("SELECT status,answered_by FROM question_records ORDER BY question_id")] == [
        ("stale", "M"), ("open", None)]
    assert conn.execute("SELECT count(*) FROM receipts").fetchone()[0] == 1


def test_legacy_dice_and_nested_calls(workshop):
    path, conn, req = workshop
    rng = dice.current_rng()

    saved = []

    def write(call):
        saved.extend((copy_context(), dice.current_rng(), call.journal))
        with pytest.raises(RuntimeError, match="Nested"):
            run(path, req, collect)
        dice.roll_d100_raw()
        call.dice(2, 6)
        dice.current_rng().randint(1, 8)
        dice.parse_and_roll("1d4")
        assert call.journal.throws == (Throw(10, (0,)), Throw(10, (9,)), Throw(6, (2, 4)),
                                       Throw(8, (6,)), Throw(4, (3,)))
        call.journal.event("note", 1)
        return collect(call)

    try:
        dice.set_rng(SeqRandom([0, 9, 2, 4, 6, 3, 1, 2]))
        assert run(path, req, write).status == "done"
        context, observer, journal = saved
        record = journal.throws
        context.run(dice.roll_d10)
        assert context.run(run, path, req, None).status == "replayed"

        def later(call):
            observer.randint(1, 6)
            assert not call.journal.throws
            return Outcome("refused")

        context.run(run, path, replace(req, request="later"), later)
        assert journal.throws == record
    finally:
        dice.set_rng(rng)
