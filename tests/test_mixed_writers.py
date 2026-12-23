"""Real campaign and contest presses with interrupted receipts."""
import json
import sqlite3
from datetime import timedelta

import pytest

from cocbot.campaigns import hits, journal as roster, lifecycle, questions
from cocbot.campaigns.service import CampaignService
from cocbot.db import repo_investigators as repo
from cocbot.rolls import improvement, opposed
from cocbot.rolls.service import RollService
from engine.rolling import dice
from engine.errors import InvalidState
from engine.storage.one_tx import one_tx
from engine.storage.connection import get_conn
from engine.text.i18n import stored_time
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


@pytest.fixture
def table():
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
    _, conn, (ada, _, cid, erin, _) = table
    first = tie(conn, ada, erin)
    key = ask(conn, ERIN, cid)
    loser = opposed.answered(RollService(conn), first).second
    deadline = stored_time(loser.created_at) + timedelta(seconds=opposed.LUCK_WINDOW_SECONDS)

    def press():
        with one_tx(conn) as tx:
            if questions.get(tx, key)["status"] == "answered":
                return opposed.spend_tie_luck(RollService(tx), first, ERIN, request_id="pay")
            with questions.answering(tx, key, ERIN, TABLE, "yes") as answer:
                ticks = iter((deadline, deadline + timedelta(microseconds=1)))
                svc = RollService(answer, clock=lambda: next(ticks))
                result = opposed.spend_tie_luck(svc, first, ERIN, request_id="pay")
                questions.ask(answer, "swap", {"data": {}}, "owner", user=ERIN, roll=first)
                return result

    check_receipt(conn, press)
    saved, payer = conn.execute(
        "SELECT r.outcome,p.event_id FROM payments p JOIN test_versions v USING(test_id,version) "
        "JOIN receipts r USING(request) WHERE p.external_key='pay'").fetchone()
    assert json.loads(saved)["events"] == [payer]
    assert not improvement.is_ticked(conn, ada, "brawl")
    assert [conn.execute("SELECT luck FROM investigators WHERE investigator_id=?", (i,)).fetchone()[0]
            for i in (ada, erin)] == [50, 46]
    assert conn.execute("SELECT count(*) FROM questions WHERE kind='swap'").fetchone()[0] == 1


def test_second_answer_cannot_change_the_winner(table):
    from cocbot.campaigns.checks import plan_check
    from tests.test_keeper_adjust import GUILD
    from tests.test_rolls import d100
    _, conn, (ada, _, _, erin, _) = table
    first = tie(conn, ada, erin)
    d100(1)
    third = RollService(conn).roll_check(plan_check(conn, ALICE, GUILD, TABLE, "STR"), ALICE, channel_id=TABLE)
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"), conn:
        conn.execute("UPDATE tests SET contest_id=? WHERE test_id=?", (first, third.id))
