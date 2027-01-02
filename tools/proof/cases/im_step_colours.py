"""Progress on the first step and its restored edition."""
from cases._step_colours import buttons, focus, revisit


async def walk(g, restart):
    page = await g.cmd("sheet", name="Leaf", guided=True)
    focus(page, "Roll")
    rolled = await g.press(page, "Roll", feed=(2, 4, 6)*9)
    focus(rolled)
    origin = await g.press(rolled, "Keep · 31 XP")
    focus(origin)
    page = await g.press(origin, "Back")
    focus(page, "Next")
    if restart:
        page = await g.restart(page, "~Next")
        focus(page, "Next")
    focus(await g.press(page, "~Next"))


def register(add):
    add("live", walk, False)
    add("restored", walk, True)
    add("all", whole)


async def whole(g):
    page = buttons(await g.cmd("sheet", name="Dune", guided=True), "Roll", key="scores")
    page = buttons(await g.press(page, "Roll", feed=(4, 4, 4)*9))
    page = buttons(await g.press(page, "Keep · 31 XP"), key="origin")
    for roll, pick in (("Roll · Core · 13 XP", "Ti"), ("Roll · Core · 43 XP", "reed-cutter"), ("", "rover")):
        if roll:
            page = buttons(await g.press(page, roll))
        page = buttons(await g.pick(page, pick))
        page = buttons(await g.press(page, "Apply grants"))
    page = buttons(await g.press(page, "Equipment ready"))
    page = buttons(await g.fill(await g.press(page, "Name, goals and connections"), "Dusk", "Call", "Sing", "Tea"))
    page = buttons(await g.press(page, "Accept step"))
    page = buttons(await g.press(page, "Accept step"))
    page = buttons(await g.pick(page, "left"))
    page = buttons(await g.press(page, "Roll Divination", feed=(50,)))
    page = buttons(await g.press(page, "Accept step"))
    page = buttons(await g.press(page, "XP ready"), terminal=True)
    await revisit(g, page, ("scores", "origin", "faction", "role", "kit", "story", "answers", "final", "xp"))
