"""Follow the branches off roll posts, party prompts and damage menus."""
from types import SimpleNamespace


async def weapons(g, route):
    r = g.r
    if route in ("yes", "no"):
        offer = await g.check("Throw", 14, weapon="list:grenade")
        await g.press(offer, route+"_button")
    elif route in ("same", "two"):
        g.skill("Rifle/Shotgun", 60)
        ask = await g.check("Rifle/Shotgun", 22, shots=2, weapon="list:g12_semi")
        await g.press(ask, route+"_button", feed=(3, 2, 1, 1, 1, 1, 5, 1, 2, 2, 2, 2, 2))
    elif route == "list":
        menu = await g.check("Handgun", 45)
        page = await g.option(menu, "select", -2)
        found = await g.form(page, "~Search", words="a")
        page = await g.press(found, "~Next")
        page = await g.press(page, "~Previous")
        page = await g.press(page, "~Back")
        page = await g.option(page, "select", -2)
        await g.option(page, "list_select", 1)
    elif route == "none":
        menu = await g.check("Handgun", 31)
        page = await g.option(menu, "select", -1)
        await g.press(page, "none_button", feed=r.dice(31))
    elif route == "ammo":
        for _ in range(3):
            await g.check("Handgun", 32, weapon=r.GUN, shots=3)
        await g.check("Handgun", 32, weapon=r.GUN, shots=2)
        await g.check("Handgun", 32, weapon=r.GUN, shots=2)
        await g.check("Handgun", 32, weapon=r.GUN)
        empty = await g.check("Handgun", 32, weapon=r.GUN)
        choices = await g.submit(await g.press(empty, "reload_button"), size="12")
        if choices.has(0):
            await g.press(choices, 0)
        await g.check("Handgun", 31, weapon=r.GUN, range=r.play.choice("long"))
    elif route == "sheet":
        page = await g.press(await g.press(await g.press(await g.edit(), "story_button"), 2), "edit_select", value="weapons")
        listing = await g.press(page, 2)
        listing = await g.option(listing, 1, 2)               # the shared picker's categories: Handguns
        page = await g.press(listing, "~Back to the weapons page")
        gun = await g.option(page, 0, 2)
        choice = await g.submit(await g.press(gun, 6), size="12")
        page = await g.press(choice, "~Back")
        await g.press(page, "~Back")
    elif route == "fumble":
        shots = await g.check("Handgun", 100, extra=(0,), weapon=r.GUN, shots=2)
        await g.press(await g.press(shots, "~Ignore"), "confirm_button")
    elif route == "stray":
        g.talent("insane_accuracy")
        await g.check("Handgun", 11, extra=(1,), weapon=r.GUN, declare="insane_accuracy")
        shots = await g.check("Handgun", 89, extra=(9, 9, 9, 9, 9, 9), weapon=r.GUN, shots=2)
        await g.press(shots, "~Stray", feed=(5,))


async def followups(g, route):
    r, k = g.r, g.r.K
    if route == "opposed":
        roll = await g.check("Spot Hidden", 64, opposed=True)
        await r.buy(g, roll)
        form = await g.press(roll, "against_button", "peer")
        await g.submit(form, "peer", r.dice(35), subject="Spot Hidden", dice="0")
    elif route == "casting":
        failed = await g.check("POW", 75, difficulty=r.play.choice("hard"))
        pushed = await r.push(g, failed, 85)
        await g.press(pushed, "~Failed casting", k, feed=(12, 1, 2))
    elif route == "heal":
        await g.cmd("adjust", hp="-6")
        await r.heal(g)
        await g.press(await r.heal(g), "cancel", "peer")
    elif route == "party":
        panel = await g.keep("party", "Spot Hidden")
        await g.option(panel, "pick", 1, k)
        await g.option(panel, "diff_select", 1, k)
        await g.option(panel, "bp_select", 3, k)
        await g.press(panel, "picked_button", k)
        assert not any("Discord refused" in str(m) for m in g.line["messages"])
        assert any(m["kind"] == "channel" and m.get("controls") for m in g.line["messages"])
    elif route == "resilient":
        g.talent("resilient")
        loss = await r.loss(g)
        form = await g.press(loss, "reduce_button")
        ask = await g.submit(form, points="1", halve="yes")
        await g.press(ask, "confirm_button")
    elif route in ("pick", "name"):
        table = await g.cmd("pulp table", r.play.choice("bout_real_time"), "Ada", who=k, feed=(9, 6))
        if route == "pick":
            choices = await g.press(table, "pick_button", k, feed=(13,))
            # The edit of the original table has a different Add with the same caption.
            choices.views = choices.views[:1]
            await g.press(choices, "~Add as condition", k)
        else:
            await g.submit(await g.press(table, "condition_button", k), k, line="Station clocks")
    elif route == "history":
        await g.cmd("adjust", hp="-2")
        await g.cmd("adjust", mp="-3")
        history = await g.press(await g.panel(True), "~Refresh", k)
        await g.press(await g.option(history, "revert_select", 1, k), "confirm_button", k)
    elif route == "waiting":
        for _ in range(8):
            await g.press(await g.check("SAN", 45), "sanity_button", k)
        await g.press(await g.keep("panel"), "~Show items", k)


async def crowded(g):
    """A second page of targets needs more than one select's worth of players."""
    r, k = g.r, g.r.K
    for number in range(24):
        uid = 919191910000000000 + number
        name = f"Guest {number}"
        await g.keep("invite", SimpleNamespace(id=uid, bot=False))
        form = await g.cmd("character create", who=uid)
        page = await g.submit(form, who=uid, **dict(r.BIO, name_input=name))
        page = await g.press(await r.characteristics(g, page, uid), "roll_button", uid, feed=r.ROLLS)
        page = await g.cmd("character edit", name, who=uid)
        ask = await g.press(page, "finish_button", uid)
        await g.press(ask, 0, uid)
        await g.cmd("campaign join", name, who=uid)
    post = await r.attack(g, "single")
    menu = await g.press(post, "apply_button", k)
    menu = await g.press(menu, "~More targets", k)
    await g.option(menu, "select", 1, k)

    # Each victim has a separate ring decision. Together they exceed one post.
    blast = await r.attack(g, "blast")
    for position in range(1, 11):
        await g.option(await g.press(blast, "apply_button", k), "select", position, k)
    await g.restart()
    detail = await g.detail(k)
    page = await g.press(detail, 2, k)
    await g.press(page, "~Resume", k)


async def second(g, route):
    r, k = g.r, g.r.K
    if route == "fatal":
        # Leave two patients and a healthy First Aid roller.
        for who in ("hero", "third"):
            for loss in ("-6", "-6", "-12"):
                await g.cmd("adjust", hp=loss, who=who)
        failed = await g.check("First Aid", 100, "peer")
        menu = await g.press(failed, "fatal_button", k)
        await g.option(menu, "select", 1, k)
        await g.keep("panel")
    elif route == "roster":
        await g.option(await g.keep("panel"), "pick", 1, k)
    elif route == "requests":
        for who in ("hero", "peer"):
            await g.press(await g.cmd("campaign leave", who=who), "confirm_button", who)
            await g.cmd("campaign join", g.name[who], who=who)
        request = await g.option(await g.keep("panel"), "requests", 1, k)
        await g.press(request, 0, k)
        await g.keep("panel")
    elif route == "party":
        table = await g.keep("party", "Spot Hidden")
        prompt = await g.press(table, "all_button", k)
        menu = await g.press(prompt, "roll_button", k)
        await g.option(menu, "select", 1, k, r.dice(32))
    elif route == "shots":
        shots = await r.attack(g, "shots")
        menu = await g.press(shots, "set_luck_button", "peer")
        price = await g.option(menu, "select", 1, "peer")
        await g.press(price, "option_buttons.0", "peer")
    elif route == "condition":
        for label in ("Rain", "Fog"):
            form = await g.press(await g.panel(), 1, k)
            await g.submit(form, k, label_input=label, reason="Weather")
        remove = await g.option(await g.panel(), "remove_select", 1, k)
        await g.press(remove, "confirm_button", k)
    elif route == "weapon":
        page = await g.press(await g.press(await g.press(await g.edit(), "story_button"), 2), "edit_select", value="weapons")
        matches = await g.form(await g.press(page, 2), "~Search", words="knife")
        card = await g.option(matches, 0, 1)                  # the shared picker's entries
        await g.press(card, "~Add to sheet")


def register(add):
    for route in ("fatal", "roster", "requests", "party", "shots", "condition", "weapon"):
        add("second." + route, second, route)
    for route in "yes no same two list none ammo sheet fumble stray".split():
        add(route, weapons, route)
    for route in "opposed casting heal party resilient pick name history waiting".split():
        add(route, followups, route)
    add("crowded", crowded, std=True)

