"""An owner's sheet list. Exercise each control live and across the two kinds of lost view."""


async def listing(g):
    return await g.cmd("character list")


async def card(g):
    return await g.option(await listing(g), 0)


async def stored(g):
    await g.cmd("character copy", "Ada", "Hazel")
    await g.cmd("character archive", "Hazel")
    return await g.option(await g.option(await listing(g), 1, 2), 0, -1)


async def question(g):
    return await g.press(await stored(g), 2)


async def five(g, reach, key, option=None):
    """Use the original post again after the answer. Each Confirm gets a fresh archived sheet to remove."""
    def choice(posts):
        return posts.get(key)[2].options[option].value if option is not None else None

    posts = await reach(g)
    original, value = posts.get(key), choice(posts)
    await g.press(posts, key, "peer", value)
    here, g.ch = g.ch, g.r.rs.LOUNGE
    try:
        await g.press(posts, key, "hero", value)
    finally:
        g.ch = here
    await g.press(posts, key, "hero", value)
    await g.click(original, key, "hero", value)
    lost_view = await reach(g)
    await g.dead(lost_view, key, "hero", False, value=choice(lost_view))
    fresh = await reach(g)
    await g.restart()
    await g.dead(fresh, key, "hero", True, value=choice(fresh))


async def deadline(g):
    posts = await question(g)
    await g.click(posts.get(0), 0, "hero", elapsed=1801)
    await g.restart()
    await g.dead(posts, 0, "hero", True)
    await g.cmd("character view", "Hazel")


async def paging(g, back):
    for n in range(10):
        await g.cmd("character copy", "Ada", f"Reserve {n}")

    async def page(g):
        first = await listing(g)
        return await g.press(first, "~Next") if back else first

    await five(g, page, "~Previous" if back else "~Next")


async def archived(g):
    """The owner and a stranger at the same archive-filtered menu after a restart."""
    menu = await g.option(await listing(g), 1, 2)
    value = menu.get(0)[2].options[0].value
    await g.restart()
    await g.dead(menu, 0, "peer", True, value=value)
    detail = await g.dead(menu, 0, "hero", True, value=value)
    await g.press(detail, 3)


async def legacy(g, shape, key):
    """A private pre-update list or deletion question. Neither old button authorizes a deletion."""
    posts = await (question(g) if shape == "delete" else g.cmd("character list", shape == "all"))
    await g.restart()
    await g.dead(posts, key, "hero", True, legacy="collection." + shape,
                 value=posts.get(key)[2].options[0].value if shape != "delete" else None)


def register(add):
    add("five.category", five, listing, 1, 2)
    add("five.entry", five, listing, 0, 0)
    for name, reach, key in (("view", card, 0), ("edit", card, 1), ("back", card, 3),
                             ("delete", stored, 2), ("confirm", question, 0), ("cancel", question, 1)):
        add("five." + name, five, reach, key)
    add("deadline", deadline)
    add("five.previous", paging, True)
    add("five.next", paging, False)
    add("archived", archived)
    add("archived.zh", archived, zh=True)
    for shape in ("live", "all", "delete"):
        add("legacy." + shape, legacy, shape, 0)
    add("legacy.cancel", legacy, "delete", 1)
