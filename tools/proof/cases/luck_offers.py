"""The roller's prices, interrupted dialogs, and controls that share a message."""


async def race(g, first):
    r = g.r
    roll = await g.check("Spot Hidden", 75)
    menu = await g.press(roll, "luck_button")
    if first == "price":
        await g.press(menu, "option_buttons.0")
        await g.again("hero")
        await g.again("hero", same=True)
    elif first == "together":
        form = await g.press(roll, "push_button")
        await g.press(menu, "option_buttons.0")
        await g.submit(form, feed=r.dice(21), line="Check the floor")
    elif first == "push":
        await r.push(g, roll, 21)
        await g.restart()
        await g.dead(roll, "luck_button", "hero", True, components=True)
        await g.dead(menu, "option_buttons.0", "hero", True, components=True)
    else:
        await g.press(menu, "option_buttons.0")
        await g.restart()
        await g.dead(roll, "push_button", "hero", True, components=True)
    await g.detail("hero", 1)
    await g.keep("panel")


async def restart(g, kind):
    roll = await g.check("Spot Hidden", 75)
    if kind == "detail":
        roll = await g.detail("hero", 1)
    await g.restart()
    legacy = None if kind in ("current", "cancel") else "check." + ("plain" if kind == "detail" else kind)
    menu = await g.dead(roll, "luck_button", "hero", True, legacy=legacy, components=True)
    await g.restart()
    key = "cancel_button" if kind == "cancel" else "option_buttons.0"
    await g.dead(menu, key, "hero", True, components=True, legacy=None if kind == "current" else "check.luck")
    await g.detail("hero", 1)


async def judged(g):
    wound = await g.r.initial(g, "dying")
    roll = await g.press(wound, "con_button", feed=g.r.dice(60))
    await g.r.buy(g, roll)
    await g.detail("hero", 1)
    await g.keep("panel")


async def intelligence(g):
    loss = await g.cmd("adjust", san="-5")
    roll = await g.press(loss, "~Roll INT", feed=g.r.dice(90))
    menu = await g.press(roll, "luck_button")
    await g.press(menu, "option_buttons.0", feed=(4,))
    await g.detail("hero", 1)
    await g.keep("panel")


async def resistance(g, detail=False):
    r = g.r
    g.talent("insane_constitution")
    await r.divination(g)
    await g.press(g.posts, "confirm_button")
    bill = await g.press(await g.check("Divination", 30), "psychic_button", feed=(6,))
    hit = await g.press(bill, "con_button")
    failed = await g.press(hit, "take", feed=r.dice(60))
    if detail:
        failed = await g.detail("hero", 2)
    choice = await r.buy(g, failed)
    if detail:
        pending = choice
    else:
        again = await g.restart(choice, "resist")
        pending = await g.press(again, "~Resume")
    await g.press(pending, "resist", feed=r.dice(15))
    await g.detail("hero", 2)
    await g.keep("panel")


async def failed_edit(g):
    roll = await g.check("Spot Hidden", 75)
    menu = await g.press(roll, "luck_button")
    await g.click(menu.get("option_buttons.0"), "option_buttons.0", "hero", fail_edit=True)
    await g.again("hero")
    await g.detail("hero", 1)


async def expiry(g):
    g.talent("insanely_hard_to_hit")
    post = await g.check("Dodge", 33, extra=(3,), declare="insanely_hard_to_hit")
    await g.click(post.get("luck_button"), "luck_button", "hero", elapsed=1801, expire_group=True)
    await g.press(post, "~End of fight")


async def many(g):
    # A fixture of real two-button views. Turn the page and use the last roll.
    posts = [await g.check("Spot Hidden", 75) for _ in range(13)]
    addresses = [g.address(*p.get("luck_button")) for p in posts]
    first = await g.perform("hero", {"join_posts": addresses})
    second = await g.press(first, -1)
    await g.press(second, -3)


async def changed(g, reason):
    here = g.ch
    first = await g.check("Spot Hidden", 75)
    await g.press(first, "luck_button", "peer")
    menu = await g.press(first, "luck_button")
    if reason == "rule":
        await g.r.campaign_options(g, luck_spending=False)
    elif reason == "balance":
        await g.cmd("adjust", luck="-45")
    elif reason == "left":
        await g.leave()
    elif reason == "channel":
        g.ch = g.r.rs.LAMP_CH
    await g.press(menu, "option_buttons.0")
    g.ch = here
    await g.detail("hero", 1)


async def private(g):
    await g.leave()
    g.ch = g.r.rs.LOUNGE
    post = await g.check("Spot Hidden", 75, hidden=True)
    menu = await g.press(post, "luck_button")
    await g.press(menu, "cancel_button")
    await g.r.buy(g, await g.detail("hero", 1))
    await g.detail("hero", 1)


async def publish(g):
    await g.keep("check", g.name["hero"], "Spot Hidden", feed=g.r.dice(75))
    detail = await g.detail(g.r.K, 1)
    await g.press(detail, "post_button", g.r.K)
    await g.detail(g.r.K, 1)
    await g.detail("hero", 1)


async def redraw(g, action):
    await g.check("Spot Hidden", 20 if action == "tick" else 75)
    detail = await g.detail("hero", 1)
    if action == "tick":
        updated = await g.press(detail, "tick_button")
    else:
        updated = await g.press(await g.press(detail, "luck_button"), "cancel_button")
    await g.r.buy(g, updated)
    await g.detail("hero", 1)


async def price(g, mode):
    if mode == "both":
        await g.cmd("language", g.r.play.choice("both"))
    menu = await g.press(await g.check("Spot Hidden", 75), "luck_button")
    if mode == "both":
        await g.cmd("language", g.r.play.choice("en"))
    else:
        await g.cmd("adjust", luck="-30")
    if mode == "live":
        await g.press(menu, "option_buttons.1")
        await g.press(menu, "option_buttons.0")
    else:
        await g.restart()
        if mode != "both":
            await g.dead(menu, "option_buttons.1", "hero", True, components=True)
        await g.dead(menu, "option_buttons.0", "hero", True, components=True)
    await g.detail("hero", 1)


def register(add):
    for mode in ("both", "live", "restart"):
        add("price." + mode, price, mode)
    for action in ("tick", "cancel"):
        add("redraw." + action, redraw, action)
    add("resistance.detail", resistance, True)
    for why in ("rule", "balance", "left", "channel"):
        add("changed." + why, changed, why)
    add("private", private)
    add("post", publish)
    for first in ("price", "luck", "push", "together"):
        add("race." + first, race, first)
    for kind in ("plain", "numbered", "detail", "current", "cancel"):
        add("restart." + kind, restart, kind, zh=kind == "plain")
    add("judged", judged)
    add("int", intelligence)
    add("resistance", resistance)
    add("failed_edit", failed_edit)
    add("expiry", expiry)
    add("many", many)
