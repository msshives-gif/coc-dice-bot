"""Every finite choice of the second game's commands, each chosen once (the Astra review's coverage audit)."""

DIFFICULTIES = ("Sunlit", "Cloudy", "Stormy", "Weather 0", "Weather 1", "Weather 2", "Weather 3")


async def difficulties(g):
    for difficulty in DIFFICULTIES:
        await g.cmd("test", subject="Spark", difficulty=difficulty, feed=(8, 6))
    for kind in ("ordinary", "attack", "manifesting"):
        await g.cmd("test", subject="Gong", value=40, kind=kind, feed=(5, 2))
    await g.cmd("test", subject="Spark", opposed=True, feed=(8, 6))
    contest = g.last("contests", "contest_id")
    await g.cmd("answer", contest=contest, subject="Gong", value=40, kind="ordinary", difficulty="Cloudy",
                who="peer", feed=(5, 2))
    await g.cmd("test", subject="Spark", opposed=True, feed=(8, 6))
    await g.cmd("answer", contest=g.last("contests", "contest_id"), subject="Gong", value=40, kind="attack",
                difficulty="Weather 3", who="peer", feed=(5, 2))


async def uses(g):
    for i in range(1, 15):
        await g.cmd("fate other", use=f"Melody {i}", source="extra" if i % 2 else "now")


async def places(g):
    """Each hit location typed, the critical rolled where none is given, and each condition and step."""
    n = g.sheet()
    for location in ("Banner", "Drum", "Lantern", "Spool"):
        await g.cmd("wound damage", sheet=n, amount=1, location=location)
        await g.cmd("wound critical", sheet=n, location=location, feed=(4,))
    await g.cmd("wound critical", sheet=n, feed=(3, 4))                              # its own location roll
    for name in ("Damp", "Inky", "Giddy", "Homesick", "Puzzled"):
        await g.cmd("condition add", sheet=n, name=name)
    for step in ("Dewy", "Speckled", "Blotted", "Off-key", "Silent", "Humming", "Soaked"):
        await g.cmd("condition add", sheet=n, name="Puzzled", step=step)
    for name in ("Damp", "Inky", "Giddy", "Homesick", "Puzzled"):
        await g.cmd("condition remove", sheet=n, name=name)


def register(add):
    for name, fn in (("difficulties", difficulties), ("uses", uses), ("places", places)):
        add(name, fn)
