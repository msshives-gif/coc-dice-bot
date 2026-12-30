"""Release the seal without revealing the result."""
from cases._housekeeping import card
from cases.mosh_table import cast, final_wound, WARDEN


async def sealed(g):
    n = await cast(g, mate=True)
    await g.press(await final_wound(g, n), "Death Save", who=WARDEN, feed=[10])
    await g.press(await g.cmd("campaign leave"), "Confirm")
    prompt = await g.press(await card(g, n), "Delete")
    assert "sealed Death Save" in str(g.line["messages"]), g.line["messages"]
    await g.press(prompt, "Confirm")
    posts = [m for m in g.line["messages"] if not m.get("private") and "stays sealed" in str(m)]
    assert len(posts) == 1 and posts[0]["mentions"] == {"parse": []}, g.line["messages"]
    assert not g.db.execute("SELECT 1 FROM characters WHERE character_id=?", (n,)).fetchone()
    assert g.db.execute("SELECT 1 FROM events WHERE kind='sheet.retired' AND character_id=?", (n,)).fetchone()
    assert g.db.execute("SELECT 1 FROM tests WHERE visibility='sealed'").fetchone()


async def sequence(g, revealed):
    n = await cast(g, mate=True)
    wound = await final_wound(g, n, damage=7)
    if revealed:
        held = await g.press(wound, "Death Save", who=WARDEN, feed=[10])
        await g.press(held, "Check vitals · one turn", who="peer")
    await g.press(await g.cmd("campaign leave"), "Confirm")
    prompt = await g.press(await card(g, n), "Delete")
    expected = "remaining Death Save steps" if revealed else "unrolled Death Save"
    assert expected in str(g.line["messages"]), g.line["messages"]
    await g.restart(prompt, "Confirm")
    assert not g.db.execute("SELECT 1 FROM characters WHERE character_id=?", (n,)).fetchone()
    assert any(not m["private"] and expected in str(m) and m["mentions"] == {"parse": []}
               for m in g.line["messages"]), g.line["messages"]


def register(add):
    add("owed", sequence, False)
    add("revealed", sequence, True)
    add("sealed", sealed)
