"""Test adapters only. The real game supplies the sheet and rules readers."""
from dataclasses import replace
import sqlite3

import pytest

from cocbot.campaigns import hits, lifecycle, questions
from cocbot.campaigns.service import CampaignService
from cocbot.db import repo_investigators as repo
from cocbot.rolls import improvement, opposed
from cocbot.rolls.service import RollService
from engine.launch import current
from engine.rolling import dice
from engine.errors import InvalidState
from engine.storage.one_tx import one_tx
from engine.storage.connection import get_conn
from engine.table import contracts
from engine.table.actions import run
from engine.table.contracts import EventPermit, EventScope
from engine.table.journal import Line, Pays
from engine.table.records import Action, Outcome, Request
from tests.helpers import prepared_db
from tests.test_keeper_adjust import ALICE, ERIN, KEEPER, TABLE, _campaigns
from tests.test_transaction_writers import ask, tie


def test_missing_ids_do_not_remove_resource_guards(table):
    _, conn, (ada, _, cid, *_) = table
    svc = CampaignService(conn)
    before = conn.serialize()
    with one_tx(conn):
        with pytest.raises(InvalidState, match="Luck changed"):
            svc.spend_luck_in_tx(None, cid, ada, 2, 50, 1)
        with pytest.raises(InvalidState, match="not participating"):
            hits._write(svc, None, ada, 11)
        with pytest.raises(TypeError):
            svc._set_value(None, ada, "mp", 7)
        assert not repo.write_resources(conn, ada, {"luck": 48}, owner=None, expected_luck=50)
    assert conn.serialize() == before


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
    game = replace(current(), event_scope=__name__ + ":scope")
    monkeypatch.setattr(contracts, "current", lambda: game)
    rng = dice.current_rng()
    try:
        with prepared_db(_campaigns) as (path, ids), get_conn(path) as conn:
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
