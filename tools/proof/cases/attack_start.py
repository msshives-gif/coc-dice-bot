"""The question before a test, and the two places a defender can answer."""
OUTSIDE = 987654321123456789


async def menu(g):
    pick = await g.check("Handgun", 41)
    for who in (OUTSIDE, g.r.K, g.r.A, "peer"):
        await g.option(pick, "select", 0, who)
    value = pick.get("select")[2].options[0].value
    await g.restart()
    for who in (OUTSIDE, g.r.K, "hero", "hero"):
        await g.dead(pick, "select", who, True, value=value, components=True, feed=g.r.dice(41))
    await g.detail("hero", 1)


async def none(g):
    pick = await g.check("Handgun", 41)
    warning = await g.option(pick, "select", -1)
    for who in (OUTSIDE, g.r.K):
        await g.press(warning, "none_button", who)
        await g.press(warning, "back_button", who)
    pick = await g.press(warning, "back_button")
    warning = await g.option(pick, "select", -1)
    await g.restart()
    await g.dead(warning, "none_button", "hero", True, components=True, feed=g.r.dice(41))
    await g.detail("hero", 1)


async def reload(g, size):
    g.empty_gun(size)
    offer = await g.cmd("check", "Handgun", weapon="Empty")
    for who in (OUTSIDE, g.r.K):
        await g.press(offer, "reload_button", who)
    await g.restart()
    prompt = await g.dead(offer, "reload_button", "hero", True, components=True)
    if not size:
        await g.restart()
        for who in (OUTSIDE, g.r.K, "hero"):
            choices = await g.dead(prompt, "form", who, True, fields={"#0": "6"})
    else:
        choices = prompt
    for who in (OUTSIDE, g.r.K):
        await g.press(choices, "~Full", who)
    await g.restart()
    for _ in range(2):
        await g.dead(choices, "~Full", "hero", True, components=True)
    await g.check("Handgun", 41, weapon="Empty")


async def fight(g, answer):
    start = await g.check("Brawl", 34, opposed=True, weapon="Club")
    await g.restart()
    form = await g.dead(start, "against_button", "peer", True, components=True)
    await g.restart()
    pick = await g.dead(form, "form", "peer", True, fields=dict(subject=answer, dice="0"), feed=g.r.dice(21))
    if answer == "Brawl":
        await g.restart()
        for who in (OUTSIDE, "hero", g.r.K, "peer", "peer"):
            await g.dead(pick, "select", who, True, value="unarmed", components=True, feed=g.r.dice(21))
    await g.detail("peer", 2)


async def overlap(g, actor):
    import screens
    post = await g.check("Brawl", 41, opposed=True, weapon="Club")
    form = await g.press(post, "against_button", "peer")
    pick = await g.submit(form, "peer", subject="Brawl", dice="0")
    button = pick.get("select")
    action = dict(press=g.address(*button), choose=screens.choices(button[2], "unarmed"))
    other = action.copy() if actor == "peer" else dict(press=g.address(*post.get("luck_button")))
    action.update(overlap=dict(actor=actor, **other), overlap_followup=True)
    await g.perform("peer", g.reader.ids.text(action), g.r.dice(21))
    await g.detail("peer", 2)


async def personal(g):
    g.at(g.r.rs.LOUNGE)
    post = await g.r.opposed(g, "Brawl", 34, "45", 4, weapon="Club")
    for who in (OUTSIDE, g.r.K, "peer"):
        await g.press(post, "~Fought back", who)


async def npc(g):
    start = await g.check("45", 34, g.r.K, opposed=True)
    form = await g.press(start, "against_button")
    await g.submit(form, "hero", g.r.dice(21), subject="Dodge", dice="0")
    await g.detail("hero", 2)


async def legacy(g):
    pick = await g.check("Handgun", 41)
    await g.restart()
    await g.dead(pick, "select", "hero", True, legacy="attack.menu", components=True)
    listing = await g.option(await g.check("Handgun", 41), "select", -2)
    search = await g.press(listing, "~Search")
    await g.restart()
    await g.dead(search, "form", "hero", True, fields={"#0": "club"}, legacy="attack.search")
    await g.dead(listing, "list_select", "hero", True, components=True, legacy="attack.menu")


async def search(g):
    listing = await g.option(await g.check("Handgun", 41), "select", -2)
    form = await g.press(listing, "~Search")
    await g.restart()
    for actor in (OUTSIDE, g.r.K, "hero"):
        found = await g.dead(form, "form", actor, True, fields={"#0": "a"})
    await g.restart()
    for key in ("~Next", "~Clear search", "~Back"):
        for actor in (OUTSIDE, g.r.K):
            await g.dead(found, key, actor, True, components=True)
    page = await g.dead(found, "~Next", "hero", True, components=True)
    await g.restart()
    first = await g.dead(page, "~Previous", "hero", True, components=True)
    cleared = await g.press(first, "~Clear search")
    await g.restart()
    value = cleared.get("list_select")[2].options[1].value
    await g.dead(cleared, "list_select", "hero", True, value=value, components=True, feed=g.r.dice(41))


async def live(g):
    pick = await g.check("Handgun", 41)
    await g.option(pick, "select", 0, feed=g.r.dice(41))
    await g.again("hero", same=True)
    await g.detail("hero", 1)


async def removed(g):
    pick = await g.check("Handgun", 41)
    menu = await g.press(await g.press(await g.cmd("character view", g.name["hero"], False), 2), "~Weapons")
    which = next(i for i, item in enumerate(menu.get(0)[2].options) if item.label == ".38 revolver")
    confirm = await g.press(await g.option(menu, 0, which), "~Remove")
    await g.press(confirm, "~Confirm")
    await g.restart()
    value = pick.get("select")[2].options[0].value
    await g.dead(pick, "select", "hero", True, value=value, components=True)


async def loose(g, amount):
    g.empty_gun(6)
    pick = await g.cmd("check", "Handgun")
    which = next(i for i, item in enumerate(pick.get("select")[2].options) if item.label == "Empty")
    empty = await g.option(pick, "select", which)
    load = await g.press(empty, "reload_button")
    for who in (OUTSIDE, g.r.K):
        await g.press(load, amount, who)
    await g.press(load, amount)
    await g.again("hero", same=True)
    await g.check("Handgun", 41, weapon="Empty")


async def old_reload(g):
    g.empty_gun(None)
    offer = await g.cmd("check", "Handgun", weapon="Empty")
    form = await g.press(offer, "reload_button")
    await g.restart()
    await g.dead(offer, "reload_button", "hero", True, legacy="attack.menu", components=True)
    await g.dead(form, "form", "hero", True, legacy="attack.menu", fields={"#0": "6"})
    reply, = g.line["messages"]
    assert reply["private"] and reply["to"] == "hero" and "> Rounds a full magazine holds · 6" in reply["content"]
    assert "`/character edit` → Weapons → Reload" in reply["content"]


async def departed(g, who):
    start = await g.check("Brawl", 34, opposed=True, weapon="Club")
    form = await g.press(start, "against_button", "peer")
    pick = await g.submit(form, "peer", subject="Brawl", dice="0")
    await g.press(await g.cmd("campaign leave", who=who), "confirm_button", who)
    await g.restart()
    await g.dead(pick, "select", "peer", True, value="unarmed", components=True)


async def old_fight_search(g):
    start = await g.check("Brawl", 34, opposed=True, weapon="Club")
    form = await g.press(start, "against_button", "peer")
    menu = await g.submit(form, "peer", subject="Brawl", dice="0")
    listing = await g.option(menu, "select", -2, "peer")
    search = await g.press(listing, "~Search", "peer")
    await g.restart()
    await g.dead(search, "form", "peer", True, legacy="contest", fields={"#0": "club"})


async def assistant(g):
    post = await g.r.opposed(g, "Brawl", 34, "45", 4, g.r.K, weapon="Club")
    await g.restart()
    for who in (OUTSIDE, "hero", g.r.A, g.r.K):
        await g.dead(post, "~Dodged", who, True, components=True)
    await g.detail("hero", 1)


async def mistyped(g):
    start = await g.check("Brawl", 34, opposed=True, weapon="Club")
    form = await g.press(start, "against_button", "peer")
    for who in (OUTSIDE, g.r.K, "peer"):
        await g.submit(form, who, subject="45", dice="0")
    await g.submit(form, "peer", subject="Handgun", dice="0")
    await g.submit(form, "peer", subject="Dodge", dice="9")
    await g.submit(form, "peer", g.r.dice(22), subject="Dodge", dice="0")


async def no_longer_here(g):
    post = await g.check("Brawl", 41, opposed=True, weapon="Club")
    form = await g.press(post, "against_button", "peer")
    menu = await g.submit(form, "peer", subject="Brawl", dice="0")
    g.relink(g.ch)
    await g.press(menu, "select", "peer", "unarmed")
    await g.restart()
    await g.dead(menu, "select", "peer", True, value="unarmed", components=True)


async def changed(g):
    pick = await g.check("Handgun", 41)
    value = pick.get("select")[2].options[0].value
    await g.click(pick.get("select"), "select", "hero", value, elapsed=601)
    pick = await g.check("Handgun", 41)
    g.relink(g.ch)
    await g.option(pick, "select", 0)
    await g.restart()
    await g.dead(pick, "select", "hero", True, value=value, components=True)


def register(add):
    add("menu", menu)
    add("none", none)
    add("reload", reload, 6)
    add("size", reload, None)
    add("fight", fight, "Brawl")
    add("dodge", fight, "Dodge", zh=True)
    add("devices", overlap, "peer")
    add("starter", overlap, "hero")
    add("personal", personal)
    add("npc", npc)
    add("legacy", legacy)
    add("changed", changed)
    add("search", search)
    add("live", live)
    add("removed", removed)
    add("one", loose, "~+1")
    add("two", loose, "~+2")
    add("old_reload", old_reload)
    add("moved", no_longer_here)
    add("departed", departed, "hero")
    add("left", departed, "peer")
    add("old_fight_search", old_fight_search)
    add("assistant", assistant)
    add("mistyped", mistyped)
