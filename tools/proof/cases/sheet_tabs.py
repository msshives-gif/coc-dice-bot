"""The first game's sheet on the shared sheet: the owner's pages, a sheet posted in the channel and the Keeper's
read-only view. Each tab is tried every way: by someone it was not shown to, by its person, by its person again on
the same copy, from another channel, after its time ran out, after a restart on that copy, and after a restart on a
fresh copy nobody had pressed. Who may see the sheet is asked again at every press: a Keeper whose player left, or
whose campaign ended, is told so; a post whose sheet is gone stays as it was and its presser is told privately."""


SHEET, BACKSTORY, STORY = 0, 1, 2   # the tabs by position, so the same script reads either language


async def every_way(g, open_page, who, other):
    table = g.ch

    async def enabled(tab):
        page = await open_page()
        return await g.press(page, BACKSTORY, who) if tab == SHEET else page

    for tab in (BACKSTORY, STORY, SHEET):
        page = await enabled(tab)
        await g.press(page, tab, other)
        await g.press(page, tab, who)
        await g.press(page, tab, who)
        g.at(g.r.rs.LOUNGE)
        await g.press(page, tab, who)
        g.at(table)
        await g.dead(page, tab, who, False)
        await g.restart(page, tab, who=who)
        fresh = await enabled(tab)
        await g.restart(fresh, tab, who=who)


async def own_private(g):
    """The owner's private sheet."""
    await every_way(g, lambda: g.cmd("character view"), "hero", "peer")


async def own_public(g):
    """The owner's sheet posted in the channel: only the owner turns it."""
    await every_way(g, lambda: g.cmd("character view", g.name["hero"], True), "hero", "peer")


async def keeper(g):
    """A Keeper's read-only view of a player's sheet."""
    await every_way(g, lambda: g.keep("sheet", g.name["hero"]), g.r.K, "hero")


async def console(g):
    """The Keeper Console's Sheet button opens the same read-only view."""
    detail = await g.panel()
    page = await g.press(detail, "~Sheet", g.r.K)
    story = await g.press(page, STORY, g.r.K)
    await g.press(story, SHEET, g.r.K)


async def keeper_after_leaving(g):
    """The player leaves the campaign: the Keeper's open view says so, live and after a restart."""
    page = await g.keep("sheet", g.name["hero"])
    await g.leave()
    await g.press(page, BACKSTORY, g.r.K)
    await g.restart(page, STORY, who=g.r.K)


async def keeper_after_end(g):
    """The campaign ends: the Keeper's open view says it has ended, live and after a restart."""
    page = await g.keep("sheet", g.name["hero"])
    await g.press(await g.keep("end"), "confirm_button", g.r.K)
    await g.press(page, BACKSTORY, g.r.K)
    await g.restart(page, STORY, who=g.r.K)


async def public_gone(g):
    """A sheet posted in the channel and then deleted: its tabs leave the post as it was and answer privately, for
    its owner and for anyone else, live and after a restart."""
    await g.cmd("character copy", g.name["hero"], "Hazel")
    post = await g.cmd("character view", "Hazel", True)
    await g.restart(post, BACKSTORY, who="peer")
    await g.cmd("character archive", "Hazel")
    await g.press(await g.cmd("character delete", "Hazel"), "confirm")
    await g.press(post, BACKSTORY, "hero")
    await g.press(post, STORY, "peer")
    await g.restart(post, STORY, who="hero")


def register(add):
    add("own.private", own_private)
    add("own.private.zh", own_private, zh=True)
    add("own.public", own_public)
    add("own.public.std", own_public, std=True)
    add("own.public.gone", public_gone)
    add("keeper", keeper)
    add("keeper.std.zh", keeper, std=True, zh=True)
    add("keeper.console", console)
    add("keeper.after-leaving", keeper_after_leaving)
    add("keeper.after-end", keeper_after_end)
