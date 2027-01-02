"""Open invitations, both rollers, judges and controls on posts from before the restart."""
OUTSIDE = 987654321123456789


async def answer(g, old):
    r = g.r
    post = await g.check("Spot Hidden", 41, opposed=True)
    await g.press(post, "against_button")
    await g.press(post, "luck_button", OUTSIDE)
    await g.press(post, "luck_button", r.K)
    await g.press(post, "against_button", OUTSIDE)
    form = await g.press(post, "against_button", r.E)
    await g.submit(form, r.E, subject="Dodge", dice="9")
    if old:
        await g.restart()
        again = await g.dead(post, "against_button", r.E, True, components=True, legacy="contest")
        form = await g.press(again, "against_button", r.E)
        await g.restart()
        post = await g.dead(form, "form", r.E, True, legacy="contest", fields=dict(subject="DEX", dice="0"))
    form = await g.press(post, "against_button", r.E)
    await g.submit(form, r.E, r.dice(21), subject="DEX", dice="0")
    await g.detail(r.E, 2)


async def race(g, other):
    import screens
    post = await g.check("Spot Hidden", 41, opposed=True)
    first = await g.press(post, "against_button", "peer")
    if other == "peer":
        second = await g.press(post, "against_button", "peer")
        view, msg = second.form()
        overlap = dict(actor=other, submit=g.address(view, msg, view),
                       fields=screens.form_inputs(view, dict(subject="DEX", dice="0")))
    else:
        overlap = dict(actor=other, press=g.address(*post.get("luck_button")))
    form, msg = first.form()
    action = dict(submit=g.address(form, msg, form), overlap=overlap,
                  fields=screens.form_inputs(form, dict(subject="Spot Hidden", dice="0")))
    await g.perform("peer", g.reader.ids.text(action), g.r.dice(21))
    await g.detail("hero", 1)
    await g.detail("peer", 2)


async def deletes(g):
    post = await g.check("Spot Hidden", 41, opposed=True)
    await g.perform("hero", dict(delete_post=g.address(*post.get("against_button")), bulk=False))
    post = await g.detail("peer", 1)
    form = await g.press(post, "against_button", "peer")
    compared = await g.submit(form, "peer", g.r.dice(21), subject="DEX", dice="0")
    await g.perform("peer", dict(delete_post=g.address(*compared.get("side_luck_buttons.0")), bulk=True))
    await g.detail("hero", 1)
    await g.detail("peer", 2)


async def judges(g, key):
    r = g.r
    post = await r.opposed(g, "Brawl", 34, "45", 4, r.K, weapon="Club")
    for button in ("~Dodged", "~Fought back", "~The other side attacked"):
        await g.press(post, button, OUTSIDE)
        await g.press(post, button, "hero")
    await g.press(post, key, r.A if key == "~Dodged" else r.K)
    await g.again(r.K)


async def tied(g):
    post = await g.r.opposed(g, "Brawl", 4, "Brawl", 5, weapon="Kitchen knife")
    for who in (OUTSIDE, g.r.K, "hero", "peer"):
        await g.press(post, "luck_button", who)
    await g.again("peer")
    await g.detail("peer", 2)


async def sides(g):
    r = g.r
    post = await r.opposed(g, "Spot Hidden", 41, "DEX", 39)
    for i, actor in enumerate(("hero", "peer")):
        key = "side_luck_buttons." + str(i)
        for who in (OUTSIDE, r.K, "peer" if not i else "hero"):
            await g.press(post, key, who)
        menu = await g.press(post, key, actor)
        await g.press(menu, "option_buttons.0", OUTSIDE)
        await g.press(menu, "option_buttons.0", r.K)
        await g.press(menu, "cancel_button", OUTSIDE)
        await g.press(menu, "cancel_button", r.K)
        await g.press(menu, "cancel_button", actor)
    for i, actor in enumerate(("hero", "peer")):
        menu = await g.press(post, "side_luck_buttons.0", actor)
        post = await g.press(menu, "option_buttons.0", actor)
        await g.detail(actor, i + 1)


async def legacy(g):
    r = g.r
    start = await g.check("Brawl", 34, opposed=True, weapon="Club")
    form = await g.press(start, "against_button", r.E)
    pick = await g.submit(form, r.E, subject="Brawl", dice="0")
    for actor in (OUTSIDE, r.K):
        await g.option(pick, "select", 0, actor)
    await g.restart()
    await g.dead(pick, "select", r.E, True, legacy="contest", components=True)
    restored = await g.dead(start, "against_button", r.E, True, legacy="contest", components=True)
    form = await g.press(restored, "against_button", r.E)
    post = await g.submit(form, r.E, r.dice(55), subject="Dodge", dice="0")
    await g.restart()
    for who in (OUTSIDE, r.K, r.P):
        await g.dead(post, "damage_buttons.0", who, True, components=True, legacy="contest")
        resumed = await g.dead(post, "side_luck_buttons.0", who, True, components=True, legacy="contest")
    menu = await g.press(resumed, "luck_button")
    await g.restart()
    prices = await g.dead(menu, "option_buttons.0", r.P, True, components=True, legacy="check.luck")
    await g.press(prices, "option_buttons.0")


async def appearance(g, reply):
    r = g.r
    g.talent("insane_appearance")
    if reply:
        start = await g.check("DEX", 41, r.E, opposed=True)
        form = await g.press(start, "against_button")
        request = await g.submit(form, subject="Disguise", dice="0", declare="insane_appearance")
    else:
        request = await g.check("Disguise", 41, opposed=True, declare="insane_appearance")
    await g.press(request, "pick_buttons.bonus_die", OUTSIDE)
    chosen = await g.press(request, "pick_buttons.bonus_die", r.K)
    for name in ("roll_with_button", "roll_without_button", "cancel_button"):
        for who in (OUTSIDE, r.K):
            await g.press(chosen, name, who)
    await g.press(chosen, "roll_with_button", feed=(7, 9, 8))
    await g.detail("hero", 2 if reply else 1)


async def old_side(g, damage):
    post = await g.r.opposed(g, "Brawl", 34, "Dodge", 55, weapon="Club")
    if not damage:
        await g.check("Spot Hidden", 41)
    await g.restart()
    copy = await g.dead(post, "damage_buttons.0" if damage else "side_luck_buttons.0", g.r.P, True, components=True)
    reply, = g.line["messages"]
    assert reply["private"] and not g.line["dice"], reply
    if damage:
        assert "Continue here for roll #1. Ignore the old button still on the post." in reply["content"], reply
        assert any(b["label"] == "Roll damage: Club" for b in reply["controls"])
        address = g.address(*copy.get("~Roll damage"))
        await g.perform(g.r.P, dict(press=address, fail_public=True), (4, 1))
        receipt, = [m for m in g.line["messages"] if m.get("post") == reply["post"]]
        assert receipt["private"] and not receipt["controls"] and g.line["dice"]
        assert receipt["content"].startswith("Damage rolled: 5. The channel post failed."), receipt
    else:
        assert "Luck can only be spent on the latest roll." in reply["content"], reply


async def marks(g):
    r = g.r
    post = await r.opposed(g, "Brawl", 34, "Dodge", 55, weapon="Club")
    for who in (OUTSIDE, r.K, r.P):
        await g.press(post, "~Tick", who)
    for who in (OUTSIDE, r.E, r.K):
        await g.press(post, "damage_buttons.0", who, feed=(4, 1))
    await g.restart()
    await g.dead(post, "damage_buttons.0", r.P, True, components=True)
    receipt, = g.line["messages"]
    assert receipt["private"] and not g.line["dice"]
    assert "already rolled" in receipt["content"] and "Club" in receipt["content"]
    assert "1D6 [4] + DB 1D4 [1] = **5**" in receipt["content"]
    await g.detail("hero", 1)


async def held(g):
    start = await g.check("Spot Hidden", 41, opposed=True)
    menu = await g.press(start, "luck_button")
    form = await g.press(start, "against_button", "peer")
    await g.submit(form, "peer", g.r.dice(21), subject="DEX", dice="0")
    await g.press(menu, "option_buttons.0")
    await g.again("hero", same=True)
    await g.detail("hero", 1)


async def failed(g):
    post = await g.check("Spot Hidden", 41, opposed=True)
    form = await g.press(post, "against_button", "peer")
    await g.submit(form, "peer", g.r.dice(21), fail_public=True, subject="DEX", dice="0")
    await g.restart()
    await g.dead(post, "against_button", "peer", True, components=True)
    await g.dead(form, "form", "peer", True, fields=dict(subject="DEX", dice="0"))
    await g.detail("peer", 2)


async def held_swap(g):
    post = await g.r.opposed(g, "Brawl", 34, "Brawl", 39, weapon="Club")
    hero = await g.press(post, "side_luck_buttons.0")
    peer = await g.press(post, "side_luck_buttons.1", "peer")
    changed = await g.press(hero, "option_buttons.0")
    await g.press(changed, "~The other side attacked", g.r.A)
    await g.press(peer, "option_buttons.0", "peer")
    await g.detail("peer", 2)


async def old_swap(g, tick):
    if tick:
        skill = await g.check("Brawl", 34, weapon="unarmed")
        await g.press(skill, "~Tick")
    post = await g.r.opposed(g, "Brawl", 4, "Brawl", 5, weapon="Kitchen knife")
    old = post.get("swap_button")
    await g.press(post, "luck_button", "peer")
    await g.click(old, "swap_button", g.r.K)
    await g.restart()
    await g.dead(post, "swap_button", g.r.K, True, components=True)


async def missing_damage(g, bulk):
    post = await g.r.opposed(g, "Brawl", 34, "Brawl", 39, weapon="Club")
    await g.perform("hero", dict(delete_post=g.address(*post.get("damage_buttons.0")), bulk=bulk))
    new = await g.press(post, "swap_button", g.r.K)
    await g.press(new, "damage_buttons.0", "peer", feed=(2, 2))


async def membership(g):
    post = await g.check("Spot Hidden", 41, opposed=True)
    form = await g.press(post, "against_button", g.r.A)
    await g.submit(form, g.r.A, g.r.dice(21), subject="45", dice="0")
    invitation = await g.check("Spot Hidden", 41, opposed=True)
    await g.click(invitation.get("against_button"), "against_button", "peer", elapsed=1801)


async def late(g):
    post = await g.check("Spot Hidden", 41, opposed=True)
    first = await g.press(post, "against_button", "peer")
    other = await g.press(post, "against_button", g.r.A)
    await g.submit(first, "peer", g.r.dice(21), subject="DEX", dice="0")
    await g.restart()
    await g.dead(other, "form", g.r.A, True, fields=dict(subject="45", dice="0"))
    await g.detail("peer", 2)


async def direct(g):
    r = g.r
    g.partial_messages = True
    post = await g.check("Spot Hidden", 41, opposed=True)
    await g.restart()
    form = await g.dead(post, "against_button", r.E, True, components=True)
    await g.restart()
    post = await g.dead(form, "form", r.E, True, fields=dict(subject="DEX", dice="0"), feed=r.dice(39))
    await g.restart()
    menu = await g.dead(post, "side_luck_buttons.1", r.E, True, components=True)
    await g.restart()
    await g.dead(menu, "option_buttons.0", r.E, True, components=True)
    await g.detail(r.E, 2)


async def direct_judge(g, kind):
    r = g.r
    g.partial_messages = True
    if kind == "tie":
        post = await r.opposed(g, "Brawl", 4, "Brawl", 5, weapon="Kitchen knife")
        button, who = "luck_button", r.E
    else:
        post = await r.opposed(g, "Brawl", 34, "45", 4, r.K, weapon="Club")
        button, who = ("~Fought back" if kind == "defence" else "~The other side attacked"), r.K
    await g.restart()
    await g.dead(post, button, OUTSIDE, True, components=True)
    await g.dead(post, button, who, True, components=True)
    await g.detail("hero", 1)


async def augment(g):
    g.talent("insane_skill_augmentation")
    g.skill("Cthulhu Mythos", 40)
    await g.check("Spot Hidden", 33, declare=g.r.AUG, opposed=True)


async def run(g, judgement):
    from cases.zz_keeper_pings import edited

    g.talent("insanely_hard_to_hit")
    await g.check("Dodge", 11, extra=(1,), declare="insanely_hard_to_hit")
    g.talent("insane_skill_augmentation")
    g.skill("Cthulhu Mythos", 40)
    post = await g.check("Dodge", 33, extra=(3,), declare=g.r.AUG, opposed=True)
    starter = g.line["messages"][0]
    assert starter["content"] == f"<@{g.r.K}> · Press Roll against for the opponent · hit or miss?"
    form = await g.press(post, "against_button", "peer")
    compared = await g.submit(form, "peer", g.r.dice(21), subject="DEX", dice="0")
    assert edited(g, starter["post"]) == "hit or miss?"
    for key in ("~Dodge succeeds", "~Dodge fails", "~End of fight"):
        await g.press(compared, key, OUTSIDE)
    ruled = await g.press(compared, judgement, g.r.K)
    if judgement == "~Dodge succeeds":
        await g.press(ruled, "~End of fight", g.r.K)
    await g.detail("hero", 2)


async def fumble(g):
    post = await g.r.opposed(g, "Brawl", 100, "Dodge", 21, weapon="unarmed")
    for who in (OUTSIDE, g.r.K, g.r.P):
        confirm = await g.press(post, "~Ignore the fumble", who)
    for who in (OUTSIDE, g.r.K):
        await g.press(confirm, "confirm_button", who)
    await g.press(confirm, "confirm_button")
    await g.detail("hero", 1)


async def archive_ended(g, restart=False):
    from cases.departing_investigator import visible

    await g.check("STR", 23, opposed=True)
    await g.press(await g.keep("end", campaign=str(g.cid)), "confirm_button", g.r.K)
    prompt = await g.cmd("character archive", g.name["hero"])
    assert "invitation on roll #1" in visible(g, True), visible(g)
    if restart:
        await g.restart()
        await g.dead(prompt, "~Confirm", g.r.P, True, components=True)
    else:
        await g.press(prompt, "~Confirm")
    assert "archived" in visible(g, True), visible(g)


def register(add):
    add("archive_ended", archive_ended)
    add("archive_ended.restart", archive_ended, True)
    add("membership", membership)
    add("late", late)
    add("held_swap", held_swap)
    add("old_swap", old_swap, False)
    add("no_tick", old_swap, True)
    add("missing", missing_damage, False)
    add("bulk", missing_damage, True)
    add("augment", augment)
    add("run", run, "~Dodge succeeds")
    add("miss", run, "~Dodge fails")
    add("fumble", fumble)
    add("direct", direct)
    for kind in ("defence", "swap", "tie"):
        add("direct_" + kind, direct_judge, kind)
    add("live", answer, False)
    add("restart", answer, True, zh=True)
    add("race", race, "peer")
    add("starter", race, "hero")
    add("deletes", deletes)
    add("judges", judges, "~Fought back")
    add("dodge", judges, "~Dodged")
    add("swap", judges, "~The other side attacked")
    add("tie", tied)
    add("sides", sides)
    add("legacy", legacy)
    add("failed", failed)
    add("appearance", appearance, False)
    add("response", appearance, True)
    add("held", held)
    add("marks", marks)
    add("old_side.damage", old_side, True)
    add("old_side.luck", old_side, False)
