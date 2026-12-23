"""Real campaign presses and a test adapter for mixed roll writers."""
from dataclasses import replace
import json
import sqlite3

import pytest

from cocbot.campaigns import hits, journal as roster, lifecycle, questions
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
    if request.action.kind.startswith("campaign."):
        return roster.event_scope(tx, request)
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


def check_receipt(conn, press):
    with conn:
        conn.execute("""CREATE TRIGGER interrupt AFTER INSERT ON receipts
                        BEGIN SELECT RAISE(ABORT,'before commit'); END""")
    before = conn.serialize()
    with pytest.raises(sqlite3.IntegrityError, match="before commit"):
        press()
    assert conn.serialize() == before
    conn.execute("DROP TRIGGER interrupt")
    result = press()
    after = conn.serialize()
    press()
    assert conn.serialize() == after
    return result


def test_end_with_no_acting_character(table):
    path, conn, (ada, _, cid, erin, other) = table
    key = ask(conn, KEEPER, cid, "campaign.end")
    pending = ask(conn, ALICE, cid)
    # Nobody should be stranded if an existing profile becomes unreadable.
    with conn:
        conn.execute("INSERT INTO campaign_settings(campaign_id, version, settings, created_by) "
                     "VALUES (?, 99, '{', ?)", (cid, KEEPER))

    def press():
        try:
            return roster.perform(path, "archive", KEEPER, TABLE, cid, "end",
                                  lambda tx: lifecycle.end(tx, KEEPER, cid), question=key, answer="end")
        except InvalidState:
            assert questions.get(conn, key)["status"] == "answered"
            return None

    done, freed, channels = check_receipt(conn, press)
    assert done.id == cid and len(freed) == 2 and str(TABLE) in channels
    saved = json.loads(conn.execute("SELECT outcome FROM receipts WHERE request='archive'").fetchone()[0])
    assert saved["rules_version"] == 99
    assert saved["role"] == "keeper" and set(saved["characters"]) == {ada, erin} and saved["question"] == key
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

    result = check_receipt(conn, lambda: run(path, req, write))
    assert result.status == "done" and len(result.events) == 1
    assert run(path, req, None).events == result.events
    assert not improvement.is_ticked(conn, ada, "brawl")
    assert [conn.execute("SELECT luck FROM investigators WHERE investigator_id=?", (i,)).fetchone()[0]
            for i in (ada, erin)] == [50, 46]
    assert conn.execute("SELECT count(*) FROM questions WHERE kind='swap'").fetchone()[0] == 1
