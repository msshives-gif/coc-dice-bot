"""History ranges, admission, publication and settlement on either side of a restart."""


async def campaign(g, who):
    roster = await g.cmd("keeper panel", who=who)
    return await g.press(roster, "~Campaign history", who)


async def pages(g):
    k = g.r.K
    for _ in range(6):
        await g.cmd("adjust", luck="-1")
    await g.cmd("adjust", mp="-1", reason="Lantern")
    for _ in range(19):
        await g.cmd("adjust", luck="-1")
    first = await g.panel(True)
    middle = await g.press(first, "older_button", k)
    for who in ("hero", g.r.A):
        await g.press(middle, "newer_button", who)
    here = g.ch
    g.at(g.r.rs.LOUNGE)
    await g.press(middle, "newer_button", k)
    g.at(here)
    end = await g.restart(middle, "older_button", k)
    middle = await g.dead(end, "newer_button", k, True)
    first = await g.press(middle, "newer_button", k)
    for who in ("hero", g.r.A):
        await g.press(first, "older_button", who)
    middle = await g.press(first, "older_button", k)
    middle = await g.dead(middle, "~Refresh", k, False)
    menu = middle.get("revert_select")[2]
    option = next(o for o in menu.options if "Lantern" in o.label)
    await g.restart()
    ask = await g.dead(middle, "revert_select", k, True, value=option.value)
    await g.dead(ask, "confirm_button", "peer", True)
    returned = await g.restart(ask, "confirm_button", k)
    await g.press(returned, "~Refresh", k)
    await g.dead(returned, "~Back", k, True)


async def race(g):
    k, a = g.r.K, g.r.A
    await g.cmd("adjust", hp="-3")
    page = await g.panel(True)
    first = await g.option(page, "revert_select", who=k)
    second = await g.option(await campaign(g, a), "revert_select", who=a)
    await g.press(second, "confirm_button", a)
    await g.restart(first, "confirm_button", k)
    await g.dead(first, "confirm_button", k, True)
    await g.option(page, "revert_select", who=k)
    await g.cmd("character view", g.name["hero"])


async def cancel(g):
    k, here = g.r.K, g.ch
    await g.cmd("adjust", mp="-1")
    page = await campaign(g, k)
    await g.option(page, "revert_select", who="hero")
    g.at(g.r.rs.LOUNGE)
    await g.option(page, "revert_select", who=k)
    for key in ("~Refresh", "~Back", "older_button"):
        await g.press(page, key, k)
    g.at(here)
    ask = await g.option(page, "revert_select", who=k)
    for key in ("cancel_button", "confirm_button"):
        await g.press(ask, key, g.r.A)
        g.at(g.r.rs.LOUNGE)
        await g.press(ask, key, k)
        g.at(here)
    restored = await g.restart(ask, "cancel_button", k)
    await g.dead(ask, "confirm_button", k, True)
    await g.dead(ask, "cancel_button", k, True)
    await g.press(restored, "~Back", k)


async def expiry(g):
    k = g.r.K
    await g.cmd("adjust", hp="-2")
    ask = await g.option(await g.panel(True), "revert_select", who=k)
    g.age_questions()
    await g.press(ask, "confirm_button", k)
    await g.restart(ask, "confirm_button", k)
    await g.dead(ask, "cancel_button", k, True)
    await g.panel(True)


async def access(g):
    k, a = g.r.K, g.r.A
    check = await g.keep("check", g.name["hero"], "SAN", feed=g.r.dice(95))
    await g.cmd("keeper check", g.name["hero"], "Psychology", who=a, feed=g.r.dice(10))
    await g.cmd("keeper panel", who="hero")
    for who in (k, a):
        page = await campaign(g, who)
        await g.press(page, "~Refresh", "hero")
        await g.press(page, "~Back", "hero")
        detail = await g.press(await g.cmd("keeper panel", who=who), "pick", who, g.iid["hero"])
        await g.press(detail, "~History", who)
    await g.press(check, "post_button", k)
    await g.restart(page, "~Refresh", a)
    await g.keep("assistant", {"user": a}, False)
    await g.dead(page, "~Refresh", a, True)


async def reopen(g):
    k = g.r.K
    await g.r.initial(g, "dying")
    await g.r.heal(g)
    page = await g.panel(True)
    menu = page.get("revert_select")[2]
    removal = next(o for o in menu.options if "removed condition Dying" in o.label)
    linked = await g.press(page, "revert_select", k, removal.value)
    await g.restart(linked, "cancel_button", k)
    heal = next(o for o in menu.options if "HP 0" in o.label)
    ask = await g.press(page, "revert_select", k, heal.value)
    post = await g.restart(ask, "confirm_button", k)
    await g.press(post, "con_button", feed=g.r.dice(21))


async def changed(g):
    k = g.r.K
    await g.cmd("adjust", hp="-3")
    ask = await g.option(await g.panel(True), "revert_select", who=k)
    await g.cmd("adjust", hp="-2")
    await g.restart(ask, "confirm_button", k)
    await g.panel(True)
    await g.leave()
    page = await campaign(g, k)
    old = await g.option(page, "revert_select", who=k)
    await g.press(old, "confirm_button", k)


async def legacy(g):
    k = g.r.K
    await g.cmd("adjust", hp="-3")
    for _ in range(5):
        await g.cmd("adjust", luck="-1")
    for page in (await g.panel(True), await campaign(g, k)):
        older = await g.press(page, "older_button", k)
        await g.dead(older, "newer_button", k, True, legacy="history")
        await g.restart()
        value = page.get("revert_select")[2].options[0].value
        await g.dead(page, "revert_select", k, True, value=value, legacy="history")
        for key in ("~Back", "older_button", "~Refresh"):
            await g.dead(page, key, k, True, legacy="history")
        await g.dead(page, "~Refresh", "hero", True, legacy="history")
    for button in ("cancel_button", 0, "confirm_button"):
        post = await g.perform(k, dict(legacy_prompt=dict(kind="history", resume=button == 0)))
        await g.restart()
        await g.dead(post, button, "peer", True, components=True)
        shown = await g.dead(post, button, k, True, components=True)
        if button == 0:
            await g.press(shown, "cancel_button", k)
        else:
            await g.dead(post, "confirm_button", k, True, components=True)


async def shifted(g):
    k = g.r.K
    for _ in range(16):
        await g.cmd("adjust", luck="-1")
    page = await g.panel(True)
    last = page.get("revert_select")[2].options[-1].value
    await g.cmd("adjust", mp="-1")
    await g.restart()
    ask = await g.dead(page, "revert_select", k, True, value=last)
    await g.press(ask, "cancel_button", k)


async def warned(g, changed):
    await g.r.initial(g, "dying")
    await g.r.heal(g)
    k = g.r.K
    ask = await g.perform(k, dict(legacy_prompt=dict(kind="history", resume=False, warned=True)))
    if changed:
        await g.cmd("adjust", hp="-1")
        panel = await g.panel()
        dying = next(o for o in panel.get("remove_select")[2].options if "Dying" in o.label)
        confirm = await g.press(panel, "remove_select", k, dying.value)
        await g.press(confirm, "confirm_button", k)
    await g.restart()
    await g.dead(ask, "confirm_button", k, True, components=True)
    await g.panel(True)


async def relink(g):
    here, k = g.ch, g.r.K
    await g.cmd("adjust", hp="-3")
    g.at(g.r.rs.LOUNGE, "public_thread", here)
    ask = await g.option(await g.panel(True), "revert_select", who=k)
    g.relink(here)
    await g.restart(ask, "confirm_button", k)


async def readers(g):
    k, a, other = g.r.K, g.r.A, 300000000000000088
    await g.keep("assistant", {"user": other}, True)
    roll = await g.cmd("keeper check", g.name["hero"], "SAN", who=a, feed=g.r.dice(95))
    for posted in (False, True):
        if posted:
            await g.press(roll, "post_button", a)
        for who in (k, a, other, "hero"):
            panel = await g.cmd("keeper panel", who=who)
            if who != "hero":
                await g.press(panel, "~Campaign history", who)
                detail = await g.press(panel, "pick", who, g.iid["hero"])
                await g.press(detail, "~History", who)
            await g.cmd("rolls", who=who)
            await g.perform(who, dict(command="report", options={"text": "Check visibility"}, elapsed=120))
        await g.keep("assistant", {"user": other}, False)
        await g.cmd("keeper panel", who=other)
        await g.perform(other, dict(command="report", options={"text": "Former assistant"}, elapsed=120))
        if not posted:
            await g.keep("assistant", {"user": other}, True)


async def refund(g):
    await g.r.soak(g, 7)
    await g.revert()


async def belief(g, mode):
    k = g.r.K
    loss = await g.r.loss(g)
    prompt = await g.press(loss, "sanity_buttons.belief_button", k)
    await g.press(prompt, 0, k)
    if mode == "corrected":
        await g.keep("change", g.name["hero"], "Believer", "no")
    page = await g.panel(True)
    ask = await g.option(page, "revert_select", index=0 if mode == "restore" else 1, who=k)
    post = await g.press(ask, "confirm_button", k)
    if mode == "restore":
        await g.press(post, 0, "hero")
        await g.restart(post, 0, k)
    await g.panel(True)


def register(add):
    add("refund", refund)
    for mode in ("restore", "linked", "corrected"):
        add("belief." + mode, belief, mode)
    add("shifted", shifted)
    add("readers", readers)
    for flag in (False, True):
        add("warned." + ("changed" if flag else "same"), warned, flag, std=True)
    add("relink.before", relink)
    for case in (pages, race, cancel, expiry, access, reopen, changed, legacy):
        add(case.__name__, case)
