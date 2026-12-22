"""Facts that only show up once a roll, a report or a talent has a particular detail."""


async def exercise(g, route):
    r = g.r
    if route == "development":
        roll = await g.check("Spot Hidden", 35)
        await g.press(roll, "tick_button")
        await g.press(await g.keep("development"), "~Ada", feed=(86, 3))
    elif route == "language":
        await g.cmd("character skill", "Language (Own) (English)", 65, "Ada")
    elif route == "report":
        roll = await g.check("Spot Hidden", 35)
        await g.cmd("report", "Please check the result of my roll.", r.screen(roll).roll_id)
    elif route == "talent":
        await g.keep("change", "Ada", "talent Psychic Power", "add Divination")


def register(add):
    for route in ("development", "language", "report", "talent"):
        add(route, exercise, route)
