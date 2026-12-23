async def players(g):
    await g.cmd("help")
    await g.cmd("help", who="peer")
    g.at(g.r.rs.LOUNGE)
    await g.cmd("help", who="third")


async def keepers(g):
    await g.cmd("help", who=g.r.K)
    await g.cmd("help", who=g.r.A)
    g.at(g.r.rs.LOUNGE)
    await g.cmd("help", who=g.r.K)


async def both(g):
    await g.cmd("language", g.r.play.choice("both"), who=g.r.K)
    await g.cmd("help", who=g.r.K)
    await g.cmd("language", g.r.play.choice("both"))
    await g.cmd("help")
    await g.cmd("language", g.r.play.choice("both"), who=g.r.A)
    await g.cmd("help", who=g.r.A)


def register(add):
    for zh in (False, True):
        lang = "zh" if zh else "en"
        add(f"players.{lang}", players, zh=zh)
        add(f"keepers.{lang}", keepers, zh=zh)
    add("both", both)
