"""Sealing and publishing are different events."""
from cases._made import notified
from cases.mosh_table import WARDEN, cast, final_wound


async def release(g):
    n = await cast(g, mate=True)
    wound = await final_wound(g, n)
    hidden = await g.press(wound, "Death Save", who=WARDEN, feed=[10])
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])
    await g.restart(hidden, "Check vitals · one turn", who="peer")
    notified(g, "hero")


async def private_copy(g):
    from cases.mosh_downtime import confirmed
    from cases.mosh_table import scalar
    from engine.table import shown_ids

    n = await cast(g)
    await confirmed(g, "warden panic", WARDEN, sheet=n)
    required = await g.cmd("campaign required")
    press = g.address(*required.get("Panic Check required"))
    await g.perform("hero", dict(press=press, channel_failure="lost_reply"), feed=[6])
    text = str([m for m in g.line["messages"] if m["private"]])
    number = shown_ids.shown(g.db, scalar(g, "SELECT max(test_id) FROM tests"))
    assert "Check the channel" in text and f"private copy of roll #{number}" in text, g.line["messages"]
    assert "ship hits" not in text


def register(add):
    add("private_copy", private_copy)
    add("release", release)
