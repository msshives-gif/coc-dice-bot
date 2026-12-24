"""A public hit, two Keeper devices, and the controls the previous release delivered."""


async def exercise(g, mode):
    r = g.r
    if mode == "hidden":
        await g.check("Handgun", 41, r.E, weapon=r.GUN, hidden=True)
        await g.leave()
        g.at(r.rs.LOUNGE)
        roll = await g.check("Handgun", 41, weapon=r.GUN, hidden=True)
        await g.press(roll, "damage_buttons.0", r.P, feed=(8,))
        await g.restart()
        await g.dead(roll, "damage_buttons.0", r.P, True, components=True)
        await g.detail(r.P, 1)
        return
    if mode in ("resist", "recover_resist"):
        g.talent("insane_constitution")
    post = await r.attack(g, "shots" if mode == "waiting" else "single")
    if mode in ("undo", "undo_restart", "waiting"):
        hit = await r.pick(g, post)
        if mode == "waiting":
            await g.press(hit, "select", r.K, (1,))
            menu = await g.press(post, "apply_button", r.A)
        if mode == "undo_restart":
            await g.restart()
        if not await g.revert():
            raise AssertionError("History did not offer the hit")
        if mode == "waiting":
            await g.press(menu, "select", r.A, g.iid[r.E])
        elif mode == "undo_restart":
            await g.dead(post, "apply_button", r.K, True, components=True)
        else:
            await g.press(post, "apply_button", r.K)
    elif mode == "lost_card":
        menu = await g.press(post, "apply_button", r.K)
        await g.click(menu.get("select"), "select", r.K, g.iid[r.P], fail_card=True)
    elif mode == "recover_resist":
        pending = await r.pick(g, post)
        copy = await g.dead(pending, "resist", r.P, True, components=True)
        await g.press(copy, "resist", r.P, feed=r.dice(21))
    elif mode == "roles":
        for actor in (r.E, r.P, r.FIN):
            await g.press(post, "apply_button", actor)
            await g.press(post, "armour_button", actor)
        await g.restart()
        await g.dead(post, "apply_button", r.FIN, True)
        menu = await g.dead(post, "apply_button", r.A, True)
        await g.press(menu, "select", r.A, g.iid[r.P])
    elif mode == "expiry":
        here = g.ch
        g.at(r.rs.LOUNGE)
        await g.press(post, "apply_button", r.K)
        g.at(here)
        menu = await g.press(post, "apply_button", r.K)
        g.age_questions()
        await g.press(menu, "select", r.K, g.iid[r.P])
        await g.restart()
        await g.dead(post, "apply_button", r.K, True)
    elif mode == "devices":
        first = await g.press(post, "apply_button", r.K)
        second = await g.click(post.get("apply_button"), "apply_button", r.A)
        await g.press(first, "select", r.K, g.iid[r.P])
        await g.press(second, "select", r.A, g.iid[r.P])
        await g.click(post.get("apply_button"), "apply_button", r.A)
    elif mode == "resist":
        pending = await r.pick(g, post)
        await g.press(pending, "resist", r.P, feed=r.dice(21))
        await g.click(post.get("apply_button"), "apply_button", r.K)
    elif mode == "twice":
        await r.pick(g, post)
        await g.click(post.get("apply_button"), "apply_button", r.K)
        await g.restart()
        await g.dead(post, "apply_button", r.K, True)
    else:
        old = "damage" if mode == "legacy" else None
        if old:
            await g.restart()
            await g.dead(post, "apply_button", r.K, True, legacy=old)
            form = await g.dead(post, "armour_button", r.K, True, legacy=old, components=True)
            await g.restart()
            reopen = await g.dead(form, "form", r.K, True, legacy=old)
            await g.restart()
            form = await g.dead(reopen, 0, r.K, True, legacy=old, components=True)
            await g.restart()
            await g.dead(form, "form", r.K, True, legacy=old, fields=dict(points="2"))
        elif mode == "armour":
            first = await g.press(post, "armour_button", r.K)
            await g.submit(first, r.K, points="-1")
            await r.armour(g, post, 1)
            await r.armour(g, post, "")
            await r.armour(g, post, 2)
            await g.submit(first, r.K, points="4")
        elif mode == "form":
            form = await g.press(post, "armour_button", r.K)
            await g.restart()
            await g.dead(form, "form", r.K, True, fields=dict(points="2"))
        await g.restart()
        menu = await g.dead(post, "apply_button", r.K, True, legacy=old, components=True)
        await g.press(menu, "select", r.K, g.iid[r.P])
    await g.detail(r.E, 1)


def register(add):
    for mode in ("hidden", "roles", "expiry", "devices", "twice", "resist", "armour", "form", "legacy", "restart"):
        add(mode, exercise, mode)
    for mode in ("undo", "undo_restart", "waiting", "lost_card", "recover_resist"):
        add(mode, exercise, mode)
    add("restart.zh", exercise, "restart", zh=True)
