"""Independent opening balances, including a unit already promised to another action."""
import asyncio
from contextlib import closing

import pytest

from engine.table import counts
from tests.fakes import HAVE_DISCORD
from tests.helpers import fresh_db


def test_reserved_units_and_credits_cannot_pay_an_opening_debit():
    with closing(fresh_db()) as tx:
        cid = tx.execute("INSERT INTO campaign_records(name,created_by) VALUES('Orchard','7')").lastrowid
        before = counts.Counts(values={"red": 1, "green": 1})
        held = before.hold(counts.Hold("green", "8", None))
        counts.append(tx, cid, "8", 10, "reserve", "", counts.Counts(), held)
        opening = counts.current(tx, cid)
        with pytest.raises(ValueError):
            opening.spend(["green", "red"], ["red", "green"])
        free = opening.release(counts.Hold("green", "8", None))
        counts.append(tx, cid, "7", 11, "exchange", "", opening, free.spend(["red", "green"], ["green", "red"]))
        with pytest.raises(ValueError):
            counts.append(tx, cid, "9", 11, "late", "", opening, free)
        assert counts.current(tx, cid) == counts.Counts(2, {"red": 1, "green": 1})
        assert [row.actor for row in counts.recent(tx, cid)] == ["7", "8"]
        tx.execute("DELETE FROM campaign_records WHERE campaign_id=?", (cid,))
        assert counts.current(tx, cid) == counts.Counts()


def test_only_positive_whole_units_move_in_each_direction():
    start = counts.Counts(values={"red": 3})
    assert start.spend({"red": 2}, ["blue", "blue"]).values == {"red": 1, "blue": 2}
    for bad in ({"red": -1}, {"red": 0}, {"red": True}, {"red": 1.5}, [1], [" "], "red"):
        with pytest.raises(ValueError):
            start.spend(bad)
        with pytest.raises(ValueError):
            start.spend([], bad)


@pytest.mark.skipif(not HAVE_DISCORD, reason="needs discord.py")
def test_blank_part_does_not_displace_the_next_recipient():
    from engine.discord import replies

    sent = []

    async def send(text, **options):
        sent.append((text, options["allowed_mentions"].to_dict().get("users") if options else None))

    asyncio.run(replies.send_parts(send, send, None, None, parts=["<@7>", " ", "<@8>"],
                                   notify_parts=[(7,), (), (8,)]))
    assert sent == [("<@7>", [7]), ("<@8>", [8])]
    with pytest.raises(ValueError):
        asyncio.run(replies.send_parts(send, send, None, None, parts=["a", "b"], notify_parts=[()]))
    for kwargs, expected in [({}, ["body"]), (dict(parts=None), ["body"]), (dict(parts=[]), ["body"]),
                             (dict(parts=()), ["body"]), (dict(parts=[" "]), []), (dict(parts=["a", "b"]), ["a", "b"]),
                             (dict(parts=[], notify_parts=[]), [])]:
        sent.clear()
        asyncio.run(replies.send_parts(send, send, "body", None, **kwargs))
        assert [text for text, _ in sent] == expected
