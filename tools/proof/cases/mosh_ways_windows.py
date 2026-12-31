"""Reach enabled navigation arrows by giving the histories a second page."""
from cases._mosh_ways import screens
from cases import mosh_contractors as contractors, mosh_ships as ships
from cases.mosh_downtime import confirmed
from cases.mosh_table import WARDEN, cast


async def help_pages(g):
    topic = await g.press(await g.cmd("help"), g.r.MENU, value="fight")
    await g.press(topic, "Next")


async def payroll(g):
    await contractors.table(g)
    card, _ = await contractors.hire(g, occupation="Kite mender")
    for i in range(26):
        await confirmed(g, "contractor rename", WARDEN, card=card, name=f"Cedar {i}")
    post = await g.cmd("contractor list", card=card, who=WARDEN)
    first = await g.press(post, "Contractor history", who=WARDEN)
    await g.press(first, "Next", who=WARDEN)


async def logbook(g, drafts):
    # Each ship position in the existing stories has a distinct history action.
    await cast(g)
    for i in range(drafts):
        await g.cmd("sheet", name=f"Spare {i}")
    ship = await ships.make(g)
    await ships.board(g, ship)
    for i in range(26):
        await g.cmd("ship set", ship=ship, cargo=f"Crates {i}", transponder=False)
    page = await g.cmd("ship list", ship=ship)
    first = await g.press(page, "Ship history")
    await g.press(first, "Next")


def register(add):
    show = screens(add)
    show(help_pages, "Previous", other="peer", screen=True)
    show(payroll, "Next", "Previous", who=WARDEN, other="hero", screen=True)
    for drafts in range(4):
        show((logbook, drafts), "Previous", "Ship manifest", other="peer", screen=True)
        show((logbook, drafts), "Switch transponder on", other="peer")
        if drafts != 1:
            show((logbook, drafts), "Next", other="peer", screen=True)
