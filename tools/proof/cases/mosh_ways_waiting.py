"""Paging through the Warden’s outstanding work."""
from cases._mosh_ways import screens
from cases import mosh_battle as battle
from cases.mosh_table import WARDEN, cast, final_wound

PICK = "Dismiss an item…"


async def by_hand(g):
    from cases.mosh_receipts import unlinked_save
    await unlinked_save(g)
    hidden = await g.option(g.posts, PICK, who=WARDEN)
    assert "original post is unchanged" in str(g.line["messages"])
    assert hidden.has("Undo") and hidden.has("Show dismissed (1)")
    assert g.db.execute("SELECT count(*) FROM waiting_hidden").fetchone()[0] == 1
    await g.press(hidden, "Show dismissed (1)", who=WARDEN)


async def movement(g):
    ship, card = await battle.start(g, band="firing")
    await battle.adjust(g, ship, "max_fuel", 60)
    await battle.adjust(g, ship, "fuel", 60)
    page = await g.cmd("warden waiting", who=WARDEN)
    await g.option(page, PICK, who=WARDEN)
    assert "movement.." not in str(g.line["messages"])
    await battle.move(g, card, "pursue", 5, WARDEN)
    reveal = await battle.move(g, ship, "evade", 6)
    await g.restart(reveal, "Crew Thrusters", feed=[31])
    page = await g.cmd("warden waiting", who=WARDEN)
    assert page.has(f"Resume movement · ship #{ship}") and "Enemy Thrusters" in str(g.line["messages"])
    await g.option(page, PICK, who=WARDEN)
    await g.restart(reveal, "Enemy Thrusters", who=WARDEN, feed=[73, 25])
    await battle.move(g, card, "pursue", 1, WARDEN)
    second = await battle.move(g, ship, "evade", 6)
    await g.press(second, "Crew Thrusters", feed=[31])
    page = await g.cmd("warden waiting", who=WARDEN)
    assert page.has(f"Resume movement · ship #{ship}")


async def followup(g):
    n = await cast(g)
    seal = await g.press(await final_wound(g, n), "Death Save", feed=[10])
    post = await g.press(seal, "Check vitals · one turn")
    page = await g.cmd("warden waiting", who=WARDEN)
    await g.option(page, PICK, who=WARDEN)
    await g.press(post, "Roll duration", feed=[1, 2])
    page = await g.cmd("warden waiting", who=WARDEN)
    assert page.has(PICK) and "still needs maximum Health loss" in str(g.line["messages"])


async def passengers(g):
    from cases.mosh_ships import install_death, board, make, TAKE
    install_death(g)
    await cast(g, mate=True)
    ship = await make(g)
    await board(g, ship)
    await board(g, ship, "peer")
    post = await g.cmd("ship check", ship=ship, subject="systems", feed=[93])
    page = await g.cmd("warden waiting", who=WARDEN)
    await g.option(page, PICK, who=WARDEN)
    await g.restart(post, TAKE)
    page = await g.cmd("warden waiting", who=WARDEN)
    assert "Ash · Pending" in str(g.line["messages"]) and "Elm · Pending" not in str(g.line["messages"])
    assert page.has(PICK)


def register(add):
    for case in (movement, followup, passengers):
        add(case.__name__, case)
    show = screens(add)
    show(by_hand, PICK, at=2, who=WARDEN)
    show(by_hand, "Restore an item…", who=WARDEN)
    show(by_hand, "Show dismissed (1)", who=WARDEN)
    show(by_hand, "Undo", who=WARDEN)
    show(battle.corrections, "Show item 7", who="third")
    show(battle.corrections, "Show items 7–8", who="third")
    show(battle.corrections, "Show items 1–6", who="third")
