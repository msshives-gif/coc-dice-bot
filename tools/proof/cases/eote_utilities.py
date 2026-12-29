from cases._utilities import reports, utilities


async def visibility(g):
    from cases.eote_campaign import cast, confirm
    await cast(g)
    await confirm(g, "test", "hero", subject="First", pool="1 Min", feed=[1])
    await confirm(g, "gm test", subject="Cloud", pool="1 REE", feed=[1])
    await reports(g)


def register(add):
    add("expressions", utilities)
    add("visibility", visibility)
