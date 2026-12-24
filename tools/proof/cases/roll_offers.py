"""Check presses on either side of a restart. Keep the original component even after an edit."""


async def race(g, which):
    r = g.r
    if which in ("both", "reverse"):
        g.setup.append(["failure_ticks"])
        g.game.prepare(g, g.setup[-1:])
    first = await g.check("Spot Hidden", 32 if which == "tick" else 83)
    if which == "tick":
        await g.press(first, "tick_button")
        await g.again("hero")
        await g.again("hero", same=True)
    else:
        form = await g.press(first, "push_button")
        if which == "both":
            await g.press(first, "tick_button")
        child = await g.submit(form, feed=r.dice(21), line="Look   under\nthe rug")
        if which == "reverse":
            await g.press(first, "tick_button")
        elif which == "push":
            await g.again("hero", same=True)
            await g.again("hero")
            await g.restart()
            await g.dead(child, "tick_button", "hero", True, components=True)
            await g.dead(child, "tick_button", "hero", True, components=True)
    await g.detail("hero", 1)
    await g.keep("panel")


async def refuse(g, key):
    post = await g.check("Spot Hidden", 89 if key == "push_button" else 29)
    original = post.get(key)
    await g.press(post, key, "peer")
    here = g.ch
    g.ch = g.r.rs.LAMP_CH
    await g.press(post, key)
    g.ch = here
    await g.restart()
    await g.dead(post, key, "peer", True, components=True)
    await g.click(original, key, "hero", elapsed=1801)
    await g.dead(post, key, "hero", True, components=True)


async def legacy(g, kind):
    post = await g.check("Spot Hidden", 35 if kind == "tick" else 85)
    key = "tick_button" if kind == "tick" else "push_button"
    if kind in ("numbered", "detail"):
        post = await g.detail("hero", 1)
    if kind == "detail":
        kind = "plain"
    if kind in ("push", "form"):
        post, key = await g.press(post, key), "form"
    await g.restart()
    if kind in ("push", "tick", "reopen"):
        g.setup.append(["old_roll_question", "push" if kind == "reopen" else kind])
        g.game.prepare(g, g.setup[-1:])
    old = None if kind == "form" else "check." + ("push" if kind == "reopen" else kind)
    if key == "form":
        await g.dead(post, key, "hero", True, legacy=old, fields={"line": "Behind the curtain"}, feed=g.r.dice(13))
    else:
        answer = await g.dead(post, key, "hero", True, legacy=old, components=True)
        if kind != "tick":
            await g.submit(answer, feed=g.r.dice(86), line="Behind the curtain")
    await g.detail("hero", 1)
    await g.keep("panel")


async def failed(g):
    first = await g.check("POW", 75, difficulty=g.r.play.choice("hard"))
    await g.restart()
    form = await g.dead(first, "push_button", "hero", True, components=True)
    child = await g.submit(form, feed=g.r.dice(85), line="Speak louder")
    await g.keep("panel")
    await g.press(child, "~Failed casting", g.r.K, feed=(12, 1, 2))


async def resistance(g, detail=False):
    r = g.r
    g.talent("insane_constitution")
    await r.divination(g)
    await g.press(g.posts, "confirm_button")
    roll = await g.check("Divination", 30)
    bill = await g.press(roll, "psychic_button", feed=(6,))
    initial = await g.press(bill, "con_button")
    failed = await g.press(initial, "take", feed=r.dice(60))
    form = await g.press(await g.detail("hero", 2) if detail else failed, "push_button")
    pending = await g.submit(form, line="Hold my breath")
    if detail:
        request = pending
    else:
        again = await g.restart(pending, "resist")
        request = await g.press(again, "~Resume")
    await g.press(request, "resist", feed=(*r.dice(20), *r.dice(15)))
    for number in (1, 2, 3, 4):
        await g.detail("hero", number)
    await g.keep("panel")


async def consequences(g, kind):
    if kind == "aid":
        await g.cmd("adjust", hp="-4", who="third")
        roll = await g.check("First Aid", 79, "peer")
        form = await g.press(roll, "push_button", "peer")
        success = await g.submit(form, "peer", g.r.dice(15), line="Dress the wound")
        await g.press(success, "heal_button", "peer")
    elif kind == "talent":
        g.talent("insane_recall")
        roll = await g.check("EDU", 90, extra=(8,), declare="insane_recall")
        await g.r.push(g, roll, 18)
    elif kind == "removed":
        from types import SimpleNamespace
        roll = await g.check("Spot Hidden", 88)
        form = await g.press(roll, "push_button")
        ask = await g.keep("remove", SimpleNamespace(id=g.uid("hero"), bot=False), reason="Break")
        if ask.has("confirm_button"):
            await g.press(ask, "confirm_button", g.r.K)
        await g.submit(form, feed=g.r.dice(10), line="Search again")
        await g.dead(roll, "push_button", "hero", True, components=True)
    elif kind == "later":
        first = await g.check("Spot Hidden", 89)
        form = await g.press(first, "push_button")
        await g.check("Spot Hidden", 91)
        await g.submit(form, feed=g.r.dice(10), line="Search again")
        await g.dead(first, "push_button", "hero", True, components=True)
    await g.keep("panel")


async def specialization(g):
    first = await g.check("Survival (Reefs)", 1, also="Spot Hidden", need=g.r.play.choice("both"))
    await g.restart()
    g.setup.append(["drop_unused"])
    g.game.prepare(g, g.setup[-1:])
    await g.dead(first, "tick_button", "hero", True, components=True)
    await g.detail("hero", 1)


async def exclusions(g):
    for skill, number in (("SAN", 82), ("Luck", 88), ("STR", 100), ("Dodge", 82)):
        await g.check(skill, number)
    await g.check("Spot Hidden", 78, also="Dodge", need=g.r.play.choice("both"))
    await g.check("Brawl", 80, weapon="unarmed")
    await g.check("Handgun", 90, weapon=g.r.GUN)
    await g.check("Throw", 90, "peer", weapon="list:grenade")
    await g.keep("check", g.name["hero"], "Spot Hidden", feed=g.r.dice(88))
    await g.keep("panel")


async def blank(g):
    first = await g.check("Spot Hidden", 72)
    form = await g.press(first, "push_button")
    await g.submit(form, line="   ")
    await g.r.buy(g, first)
    await g.submit(form, feed=g.r.dice(30), line="Try again")
    await g.detail("hero", 1)


async def delivery(g):
    first = await g.check("STR", 81)
    form = await g.press(first, "push_button")
    await g.submit(form, feed=g.r.dice(90), line="Lift with both hands", fail_public=True)
    await g.restart()
    await g.detail("hero", 1)
    await g.detail("hero", 2)
    await g.keep("panel")


async def payment_tick(g, paid):
    g.db.execute("INSERT INTO investigator_talents(investigator_id,talent_key,kind,source,note) "
                 "VALUES (?, 'psychic_power','pulp','award','divination')", (g.iid[g.r.P],))
    g.db.commit()
    g.skill("Divination", 50)
    first = await g.check("Divination", 30)
    copy = await g.detail("hero", 1)
    if paid:
        await g.press(copy, "~Pay", feed=(1,))
        await g.restart()
        await g.dead(first, "tick_button", "hero", True, components=True)
    else:
        await g.press(copy, "tick_button")
    await g.detail("hero", 1)


async def combined(g):
    g.setup.append(["modern_game", True])
    g.game.prepare(g, g.setup[-1:])
    first = await g.check("Spot Hidden", 1, also="Electronics", need=g.r.play.choice("both"))
    g.setup.append(["modern_game", False])
    g.game.prepare(g, g.setup[-1:])
    await g.detail("hero", 1)
    await g.press(first, "tick_button")
    await g.detail("hero", 1)


async def hidden(g):
    g.ch = g.r.rs.LOUNGE
    first = await g.check("Spot Hidden", 21, hidden=True)
    await g.press(first, "tick_button")
    await g.detail("hero", 1)


def register(add):
    add("delivery", delivery)
    add("power.paid", payment_tick, True)
    add("power.waiting", payment_tick, False)
    add("combined", combined)
    add("hidden", hidden)
    add("private_resist", resistance, True)
    add("specialization", specialization)
    add("blank", blank)
    add("exclusions", exclusions)
    add("resistance", resistance)
    for kind in ("aid", "talent", "removed", "later"):
        add(kind, consequences, kind)
    for which in ("tick", "push", "both", "reverse"):
        add("race." + which, race, which)
    for key in ("push_button", "tick_button"):
        add("refuse." + key, refuse, key)
    for kind in ("plain", "detail", "numbered", "tick", "push", "reopen", "form"):
        add("restart." + kind, legacy, kind, zh=kind == "plain")
    add("failed", failed)
