"""Talents through the sheet. Controls and restarts are in im_controls."""


async def take(g, name, option="", subject="", count="", source="", feed=()):
    rows = await g.section(g.number("Amber"), "Talents")
    return await g.fill(await g.press(rows, "Add by name"), name, option, subject, count, source, feed=feed)


async def legacy(g):
    """Convert one old name, retaining the neighbour. A conversion cannot use an old number twice."""
    sheet = await g.cmd("sheet", sheet=g.number("Amber"))
    edit = await g.press(sheet, "Edit")
    await g.fill(await g.press(edit, "Character details"), "Amber", "left", "Canvas, Bright Threads", "")
    await take(g, "#2", source="creation")
    await take(g, "#2")
    await take(g, "#1", "Blue Weft")
    await g.page(g.number("Amber"), "Talents")


async def refusals(g):
    """Source, spelling, positive number, required choice, requirement, repeat and incompatible pair."""
    await take(g, "Unknown")
    await take(g, "Pollen", count="0")
    await take(g, "Bright Threads")
    await take(g, "Lantern Keeper")
    await take(g, "Harbour", count="2")
    await take(g, "Harbour")
    await take(g, "Canvas")
    await take(g, "Canvas", "Blue Weft")
    await take(g, "Canvas", "Blue Weft")
    await take(g, "Sun Sail", source="creation")
    await take(g, "Deep Pockets")
    await take(g, "Deep Pockets")
    await take(g, "Deep Pockets", source="gm")
    await take(g, "Lantern Keeper", source="xp gm")
    await take(g, "Woven Path", subject="Lane", source="role")
    await take(g, "Woven Path", subject="Alley", source="xp")
    for route in ("North", "South", "East", "West", "Hill"):
        await take(g, "Woven Path", subject=route, source="xp gm")


async def overflow(g):
    """A grant must fit the stored balance."""
    g.fixture("fate", "Amber", 2**63-1, 1, 0)
    await take(g, "Bright Threads", source="creation")


async def gains(g):
    """Two kinds of draw, removal of a linked grant, and a copy with its own linked grant."""
    await take(g, "Pebble", feed=(10, 75))
    await take(g, "Tide Chart", feed=(50,))
    await g.cmd("sheet", sheet=g.number("Amber"), name="Cherry")
    for name in ("Amber", "Cherry"):
        n = g.number(name)
        key = g.last("im_talents", "talent_id", entry="tide_chart", character_id=n)
        row = await g.section(n, "Talents", key)
        await g.press(await g.press(row, "Remove"), "Confirm")


async def draws(g, die):
    """A duplicate, an option, or a creation-only draw needs a decision."""
    await take(g, "Deep Pockets")
    await take(g, "Tide Chart", feed=(die,))


async def guards(g, state):
    """The writer checks the named row itself even without a revision change."""
    row = await take(g, "Pollen")
    g.fixture("talent_state", "Amber", state)
    await g.press(row, "Remove" if state == "later" else "Mark used")


async def full(g):
    """The final slot cannot accept two takings."""
    g.fixture("talent_rows", "Amber", 249)
    await take(g, "Pollen", count="2")
    await take(g, "Pollen")


async def stale(g):
    """After removal even a new taking of the same talent cannot accept an old press."""
    old = await take(g, "Knotter")
    await g.cmd("test", subject="Kiting", feed=(3, 2))
    roll = await g.cmd("test", subject="Whistling", feed=(3, 2))
    await g.press(await g.press(old, "Remove"), "Confirm")
    await take(g, "Knotter")
    await g.press(old, "Mark used")
    await g.press(roll, "+4 SL · Knot Reader")


def register(add):
    for state in ("used", "gone", "later"):
        add("guard." + state, guards, state)
    for die in (50, 6, 97):
        add("draw." + str(die), draws, die)
    for case in (legacy, refusals, overflow, gains, full, stale):
        add(case.__name__, case)
