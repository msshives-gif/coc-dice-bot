"""Test adapters only. The game continues to write every row in its own tables."""
from dataclasses import replace
import sqlite3

import pytest

from cocbot.campaigns import lifecycle, questions
from cocbot.rolls import improvement, opposed
from cocbot.rolls.service import RollService
from engine.launch import current
from engine.rolling import dice
from engine.storage.connection import get_conn
from engine.table import contracts
from engine.table.actions import run
from engine.table.contracts import EventPermit, EventScope, Value, Values
from engine.table.journal import Line, Pays
from engine.table.records import Action, Outcome, Request
from tests.helpers import prepared_db
from tests.test_event_scope import journal_tables, rules
from tests.test_keeper_adjust import ALICE, ERIN, KEEPER, TABLE, _campaigns
from tests.test_transaction_writers import ask, tie


def values(tx, character, keys, viewer, place, purpose):
    rev, balance = tx.execute("SELECT revision, luck FROM characters JOIN investigators ON "
                              "character_id=investigator_id WHERE character_id=?", (character,)).fetchone()
    return Values(rev, (Value("luck", balance, balance, rev),))


def scope(tx, request):
    if request.action.kind == "end":
        rows = tx.execute("SELECT investigator_id FROM campaign_investigators "
                          "WHERE campaign_id=? AND status='active'", (request.campaign,))
        return EventScope("keeper", tuple(EventPermit("release", i) for i, in rows))
    svc = RollService(tx)
    pair = opposed.answered(svc, request.action.data["first"])
    offer = opposed.tie_luck(svc, pair)
    return EventScope("owner", (EventPermit("pay", offer.roll.investigator_id, {"luck": -offer.cost}),),
                      characters=(pair.first.investigator_id,))


@pytest.fixture
def table(monkeypatch):
    game = replace(current(), event_scope=__name__ + ":scope", rules_in_force=__name__ + ":rules",
                   read_values=__name__ + ":values")
    monkeypatch.setattr(contracts, "current", lambda: game)
    rng = dice.current_rng()
    try:
        with prepared_db(_campaigns) as (path, ids), get_conn(path) as conn:
            journal_tables(conn)
            with conn:
                conn.execute("INSERT INTO characters(character_id,owner,name,variant) "
                             "SELECT investigator_id,owner_user_id,name,ruleset FROM investigators")
            yield path, conn, ids
    finally:
        dice.set_rng(rng)


def check_receipt(path, conn, req, write):
    with conn:
        conn.execute("""CREATE TRIGGER interrupt AFTER INSERT ON receipts
                        BEGIN SELECT RAISE(ABORT,'before commit'); END""")
    before = conn.serialize()
    with pytest.raises(sqlite3.IntegrityError, match="before commit"):
        run(path, req, write)
    assert conn.serialize() == before
    conn.execute("DROP TRIGGER interrupt")
    result = run(path, req, write)
    assert result.status == "done"
    after = conn.serialize()
    replay = run(path, req, None)
    assert replay.status == "replayed" and replay.events == result.events
    assert conn.serialize() == after
    return result.events


def test_end_with_no_acting_character(table):
    path, conn, (ada, _, cid, erin, other) = table
    key = ask(conn, KEEPER, cid, "campaign.end")
    pending = ask(conn, ALICE, cid)
    req = Request("archive", str(KEEPER), str(TABLE), Action("end"), campaign=cid)

    def write(call):
        with questions.answering(call.tx, key, call.actor, call.channel, "yes") as tx:
            lifecycle.end(tx, call.actor, call.campaign)
            for i in (ada, erin):
                call.journal.event("release", i)
        return Outcome("done")

    events = check_receipt(path, conn, req, write)
    assert len(events) == 2
    assert questions.get(conn, pending)["status"] == "stale"
    assert questions.get(conn, key)["status"] == "answered"
    assert not lifecycle.released(conn, cid)
    assert lifecycle.released(conn, other) == ["Bob"]


def test_tie_with_an_opponent_refund(table):
    path, conn, (ada, _, cid, erin, _) = table
    first = tie(conn, ada, erin)
    key = ask(conn, ERIN, cid)
    req = Request("pay", str(ERIN), str(TABLE), Action("tie", erin, data={"first": first}), campaign=cid)

    def write(call):
        with questions.answering(call.tx, key, call.actor, call.channel, "yes") as tx:
            opposed.spend_tie_luck(RollService(tx), first, call.actor, request_id=call.request)
            old, new = tx.execute("SELECT luck_before,luck_after FROM roll_events WHERE request_id=?",
                                  (call.request,)).fetchone()
            call.journal.event("pay", erin, lines=(Line("luck", old, new),),
                               pays=Pays("tie", erin, erin, "luck", False))
            questions.ask(tx, "swap", {"data": {}}, "owner", user=ERIN, roll=first)
        return Outcome("done")

    assert len(check_receipt(path, conn, req, write)) == 1
    assert not improvement.is_ticked(conn, ada, "brawl")
    assert [conn.execute("SELECT luck FROM investigators WHERE investigator_id=?", (i,)).fetchone()[0]
            for i in (ada, erin)] == [50, 46]
    assert conn.execute("SELECT count(*) FROM questions WHERE kind='swap'").fetchone()[0] == 1
