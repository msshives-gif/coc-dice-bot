async def switch(g):
    await g.cmd("language", g.r.play.choice("zh"))
    await g.restart()
    await g.cmd("language")
    await g.autocomplete("character view", "investigator", "Ad")


def register(add):
    add("restart", switch)
