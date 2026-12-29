"""A Keeper changes an investigator. Own changes and delayed delivery stay silent."""
from cases._made import notified


async def changes(g):
    await g.cmd("adjust", mp="-1", reason="Overnight")
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])
    await g.keep("adjust", g.name["hero"], mp="-1", reason="Fog")
    notified(g, "hero")


async def delayed(g):
    await g.perform("hero", dict(command="adjust", options={"mp": "-1"}, interrupt=True))
    await g.restart()
    assert any(m.get("kind") == "channel" and not m["mentions"].get("users") for m in g.line["messages"])
    await g.cmd("campaign info")
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])


async def publish(g):
    keeper = g.r.K
    roll = await g.cmd("keeper check", g.name["hero"], "SAN", who=keeper, feed=g.r.dice(95))
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])
    await g.perform(keeper, dict(press=g.address(*roll.get("post_button")), refuse_once="followup"))
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])
    await g.press(roll, "post_button", keeper)
    notified(g, "hero")


def register(add):
    add("publish", publish)
    add("changes", changes)
    add("chinese", changes, zh=True)
    add("delayed", delayed)
