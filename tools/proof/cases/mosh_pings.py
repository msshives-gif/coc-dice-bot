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


def register(add):
    add("release", release)
