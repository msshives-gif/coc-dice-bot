"""Waiting list range controls and sources the viewer cannot open."""


async def seven(g):
    k = g.r.K
    for _ in range(7):
        await g.press(await g.check("SAN", 45), "sanity_button", k)
    roster, detail = await g.keep("panel"), await g.panel()
    next_page = "~Show items"
    await g.press(roster, next_page, g.r.A)
    here = g.ch
    g.at(g.r.rs.LOUNGE)
    await g.press(roster, next_page, k)
    g.at(here)
    last = await g.press(roster, next_page, k)
    await g.again(k, same=True)
    await g.press(last, next_page, k)
    await g.dead(detail, next_page, k, False)
    assistant = await g.cmd("keeper panel", who=g.r.A)
    await g.keep("assistant", {"user": g.r.A}, False)
    await g.restart()
    await g.dead(assistant, next_page, g.r.A, True)
    await g.keep("assistant", {"user": g.r.A}, True)
    await g.dead(roster, next_page, g.r.A, True)
    for panel in (roster, detail):
        await g.dead(panel, next_page, k, True)
        await g.dead(panel, next_page, k, True, legacy="console")
    await g.dead(detail, next_page, g.r.P, True, legacy="console")


async def invisible(g):
    g.talent("insane_constitution")
    await g.cmd("pulp wound", 7, False)
    await g.keep("check", g.name[g.r.P], "SAN", feed=g.r.dice(95))
    await g.keep("panel")
    await g.cmd("keeper panel", who=g.r.A)


async def reveal(g):
    """Only the roller sees the reminder until the check is posted."""
    check = await g.keep("check", g.name[g.r.P], "SAN", feed=g.r.dice(95))
    for posted in (False, True):
        if posted:
            await g.press(check, "post_button", g.r.K)
            await g.restart()
        for viewer in (g.r.K, g.r.A):
            roster = await g.cmd("keeper panel", who=viewer)
            await g.press(roster, "pick", viewer, g.iid[g.r.P])
        await g.cmd("rolls", who=g.r.K)


async def reissued(g):
    """Reissue a treatment decision in another linked channel and settle it after a restart."""
    from cases import pending_answers
    r = g.r
    await pending_answers.wounds(g, "fatal.rule")
    await g.leave()
    g.at(r.rs.LOUNGE)
    await g.keep("channel", True, str(g.cid))
    await g.keep("invite", pending_answers.member(g))
    joined = await g.cmd("campaign join", g.name["hero"])
    ruling = await g.press(joined, "~Ask about treatment", r.K)
    for restart in (False, True):
        if restart:
            await g.restart()
        for viewer in (r.K, r.A):
            panel = await g.cmd("keeper panel", who=viewer)
            await g.press(panel, "pick", viewer, g.iid["hero"])
    recovered = await g.dead(ruling, "other", r.A, True)
    if recovered.has("~Resume"):
        recovered = await g.press(recovered, "~Resume", r.A)
    await g.press(recovered, "other", r.A)
    await g.keep("panel")


def register(add):
    add("seven", seven)
    add("invisible", invisible)
    add("reveal", reveal)
    add("reveal.zh", reveal, zh=True)
    add("reissued", reissued, std=True)
