"""Ordering and transaction boundaries shared by old and newly posted questions."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from cocbot import bug_reports
from cocbot.db import question_records
from cocbot.campaigns import questions, waiting
from engine.errors import InvalidState
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from tests.helpers import prepared_db
from tests.test_keeper_adjust import ALICE, ERIN, KEEPER, TABLE, _campaigns


def test_two_copies_share_one_answer_and_one_successor():
    gate = Barrier(2)
    with prepared_db(_campaigns) as (path, (ada, _, cid, erin, _)), get_conn(path) as db:
        with one_tx(db) as tx:
            key = questions.ask(tx, "party", {"data": {"group": None, "readout": {"label": "A"}}},
                                "either", campaign=cid, investigator=ada, user=ALICE, channel=TABLE)
            question_records.posted(tx, key, 61, TABLE, delivery=("public", None))
            for kind, audience, hero, user, message in (
                ("recovery", "keeper", erin, ERIN, 62), ("party", "either", erin, ERIN, 63),
                ("belief.first", "either", ada, ALICE, 64), ("console", "opener_keeper", ada, KEEPER, 65),
            ):
                copy = questions.ask(tx, kind, {"data": {"group": key, "readout": {"label": "B"}}}, audience,
                                     campaign=cid, investigator=hero, user=user, channel=TABLE)
                question_records.posted(tx, copy, message, TABLE, delivery=("public", None))
        items = waiting.keeper_waiting(db, cid, keeper=KEEPER)
        assert [w.message_id for w in items if w.player_roll] == ["61", "63"]
        assert [w.message_id for w in items if not w.player_roll] == ["62", "64"]

        def visible(actor):
            return [item["kind"] for _, item in bug_reports._questions(db, str(TABLE), actor)]

        assert visible(ALICE) == ["belief.first", "party"]
        assert visible(KEEPER) == ["console", "belief.first", "party", "recovery", "party"]
        group = questions.party_group(db, questions.get(db, key))
        assert [r["message_id"] for r in group if questions.allowed(db, r, ERIN, TABLE)] == ["63"]

        def press(actor):
            with get_conn(path) as conn:
                gate.wait(timeout=10)
                try:
                    with questions.answering(conn, key, actor, TABLE, "roll") as tx:
                        child = questions.ask(tx, "loss", {"data": {}}, "keeper", campaign=cid)
                        tx.receipt = f"next:{child}"
                except InvalidState as exc:
                    assert "used already" in str(exc)
                    return None
                return str(actor)

        with ThreadPoolExecutor(2) as pool:
            winners = list(pool.map(press, [KEEPER, ALICE]))
        assert winners.count(None) == 1
        child, = db.execute("SELECT question_id FROM questions WHERE kind='loss'").fetchall()
        assert questions.receipt(db, key, next(filter(bool, winners))) == f"next:{child[0]}"


def test_only_a_failed_premise_closes_the_offer():
    with prepared_db(_campaigns) as (path, (ada, _, cid, *_)), get_conn(path) as db:
        with one_tx(db) as tx:
            key = questions.ask(tx, "wake", {"data": {}}, "keeper", channel=TABLE, campaign=cid,
                                investigator=ada, condition=99999)
        before = db.serialize()
        with pytest.raises(InvalidState), questions.answering(db, key, ALICE, TABLE, "wake"):
            pytest.fail("player admitted")
        assert db.serialize() == before
        writes = db.total_changes
        with pytest.raises(InvalidState), questions.answering(db, key, KEEPER, TABLE, "wake"):
            pytest.fail("missing condition accepted")
        assert db.total_changes == writes + 1
        assert questions.get(db, key)["status"] == "stale"
