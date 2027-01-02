"""The same posted table result across membership changes and bot restarts."""
from cases import pending_answers


async def draw(g, key, *feed):
    return await g.cmd("pulp table", g.r.play.choice(key), g.name["hero"], who=g.r.K, feed=feed)


async def exercise(g, what, mode, std):
    r, k = g.r, g.r.K
    suffix = "_7e" if std else ""
    real, summary = "bout_real_time" + suffix, "bout_summary" + suffix
    actor, feed = k, ()
    if what == "mark":
        post, button = await draw(g, real, 3, 5), "condition_button"
    elif what == "plain":
        await draw(g, summary, 4, 5)
        await g.cmd("pulp table", r.play.choice("failed_casting"), who=k, feed=(12, 2, 5))
        return
    elif what == "lists":
        await draw(g, "phobias", 1)
        await draw(g, "manias", 26)
        return
    elif what in ("phobia", "mania", "named", "pick", "form"):
        post = await draw(g, real if what != "mania" else summary, 10 if what == "mania" else 9, 4)
        if what == "pick":
            button, feed = "pick_button", (1,)
        elif what == "named":
            button = "condition_button"
        elif what == "form":
            post = await g.press(post, "condition_button", k)
            button = "form"
        else:
            post = await g.press(post, "pick_button", k, feed=(1,))
            post.views = post.views[:1]
            button, feed = "picked_button", (26,)
    elif what in ("return", "crisis", "retry", "robbed"):
        post = await draw(g, real if what == "return" else summary, 2 if what == "robbed" else 1, 4)
        actor = "hero"
        button = ("condition" if std and what == "return" else "crisis" if what == "retry" else what) + "_button"
        if std and what == "return":
            actor = k
        if what != "return":
            feed = (*r.dice(89), 4) if what == "retry" else r.dice(20)
    elif what in ("talent", "insane"):
        post = await draw(g, "insane_talents", 4) if what == "insane" else await draw(
            g, "random_talents", 1, 2, 2, 3, 3, 5, 4, 1)
        button, actor = "talent_buttons.0", "hero"
    elif what in ("ignore", "kill", "resist", "take"):
        if std:
            await r.initial(g, "zero")
        else:
            g.talent("insane_constitution")
            actor = "hero"
        post = await g.press(await r.table(g, "casting"), "apply_button", k)
        button = what
        if what == "resist":
            feed = r.dice(20)
    elif what == "blind":
        post, button = await draw(g, "failed_casting", 2, 4, 3), "condition_button"
    else:
        post, button = await r.table(g, what), "apply_button"

    if mode == "rejoin":
        await pending_answers.rejoin(g, "table")
    typed = dict(line="Station clocks") if button == "form" else None
    if mode in ("restart", "old", "expired"):
        if mode == "expired":
            g.age_questions()
        await g.restart()
        result = await g.dead(post, button, actor, True, components=True, feed=feed, fields=typed,
                              legacy="table" if mode == "old" else None)
    else:
        async def press(who):
            if typed:
                return await g.submit(post, who, **typed)
            return await g.press(post, button, who, feed=feed)

        if mode == "live":
            await press("third")
            here = g.ch
            g.at(r.rs.LOUNGE)
            await press(actor)
            g.at(here)
        result = await press(actor)
        if mode == "live":
            await g.again(actor, feed=feed)
    if what == "talent" and mode == "old":
        reply, = g.line["messages"]
        assert reply["kind"] == "send_message"
        assert reply["private"] and reply["to"] == "hero" and reply["content"]
    if what == "form" and mode == "old":
        reply, = g.line["messages"]
        assert reply["private"] and reply["to"] == "keeper" and "> Which phobia? · Station clocks" in reply["content"]
        assert "/keeper panel" in reply["content"] and "Add condition (Keeper)" in reply["content"]
    if what == "named" and mode != "expired" and any(isinstance(v, r.discord.ui.Modal) for v, _ in result.views):
        await g.submit(result, actor, line="Station clocks")
    if what == "retry" and mode != "expired":
        # The later edit of the original offers View result. Press the new prompt.
        result.views = [(v, m) for v, m in result.views if hasattr(v, "crisis_button")][:1]
        await g.press(result, "crisis_button", actor, feed=r.dice(20))
    await g.keep("panel")


async def compete(g):
    k = g.r.K
    original = await draw(g, "bout_real_time", 9, 4)
    form = await g.press(original, "condition_button", k)
    drawn = await g.press(original, "pick_button", k, feed=(1,))
    await g.again(k, feed=(26,))
    drawn.views = drawn.views[:1]
    await g.press(drawn, "picked_button", k)
    await g.submit(form, k, line="Station clocks")
    await g.keep("panel")


async def typed_first(g):
    k = g.r.K
    post = await draw(g, "bout_real_time", 9, 4)
    form = await g.press(post, "condition_button", k)
    drawn = await g.press(post, "pick_button", k, feed=(1,))
    drawn.views = drawn.views[:1]
    await g.restart()
    await g.dead(form, "form", k, True, fields=dict(line="Station clocks"))
    await g.dead(drawn, "picked_button", k, True, components=True)
    await g.keep("panel")


async def away(g):
    g.at(g.r.rs.LOUNGE)
    await g.cmd("pulp table", g.r.play.choice("failed_casting"), feed=(12, 2, 4))
    await g.cmd("pulp table", g.r.play.choice("insane_talents"), feed=(4,))


async def personal(g, mode):
    if g.standard:
        await g.r.initial(g, "dying")
    await g.leave()
    here = g.ch
    g.at(g.r.rs.LOUNGE)
    post = await g.cmd("pulp table", g.r.play.choice("failed_casting"), feed=(12, 2, 3))
    if mode == "joined":
        g.at(here)
        await g.keep("invite", pending_answers.member(g))
        await g.cmd("campaign join", g.name["hero"])
        g.at(g.r.rs.LOUNGE)
    if mode == "restart":
        await g.restart()
        hit = await g.dead(post, "apply_button", "hero", True, components=True)
    else:
        await g.press(post, "apply_button", "peer")
        hit = await g.press(post, "apply_button")
    if g.standard and mode != "joined":
        await g.restart()
        ruling = await g.dead(hit, "kill", "hero", True, components=True)
        await g.press(ruling, "undo")


async def stale(g):
    k = g.r.K
    first = await draw(g, "bout_real_time", 1, 5)
    await draw(g, "bout_summary", 1, 2)
    await g.restart()
    await g.dead(first, "return_button", k, True, components=True)
    await g.keep("panel")


async def rival(g):
    k = g.r.K
    g.talent("insane_constitution")
    original = await g.r.table(g, "casting")
    pending = await g.press(original, "apply_button", k)
    await g.again(k)
    late = pending.get("resist")
    await g.press(pending, "take")
    await g.click(late, "resist", k, feed=g.r.dice(20))
    await g.keep("panel")


async def undelivered(g):
    form = await g.press(await draw(g, "bout_real_time", 9, 3), "condition_button", g.r.K)
    await g.submit(form, g.r.K, fail_public=True, line="Station clocks")
    await g.again(g.r.K)
    await g.keep("panel")


async def recover_result(g, what):
    k = g.r.K
    actor = "hero"
    if what in ("hit", "surge"):
        if what == "hit":
            g.talent("insane_constitution")
        else:
            await draw(g, "bout_real_time", 3, 4)
        original = await g.r.table(g, "casting" if what == "hit" else "surge")
        button, actor, feed = "apply_button", k, ()
    elif what == "list":
        original = await draw(g, "bout_real_time", 9, 3)
        button, actor, feed = "pick_button", k, (1,)
    else:
        original = await draw(g, "bout_summary", 1 if what == "crisis" else 2, 3)
        button, feed = what + "_button", (*g.r.dice(89), 4)
    action = dict(press=g.address(*original.get(button)), refuse_once="first" if actor == k else "followup")
    await g.perform(actor, action, feed)
    await g.restart()
    copy = await g.dead(original, button, actor, True, components=True, feed=(2, 3))
    if what == "hit":
        await g.press(copy, "take", k)
    elif what == "surge":
        await g.press(copy, "still_button", k)
    elif what == "list":
        await g.press(copy, "picked_button", k, feed=(26,))
    elif what == "crisis":
        await g.press(copy, "crisis_button", feed=g.r.dice(20))
    await g.keep("panel")


async def replaced(g):
    first = await draw(g, "bout_summary", 1, 4)
    await draw(g, "bout_real_time", 1, 3)
    await g.restart()
    await g.dead(first, "crisis_button", "hero", True, components=True, legacy="table")
    await g.keep("panel")


async def awards(g):
    g.talent("keen_vision")
    post = await draw(g, "random_talents", 1, 1, 2, 8, 3, 1, 4, 1, 2, 4)
    await g.press(post, "talent_buttons.0")
    await g.restart()
    await g.dead(post, "talent_buttons.1", "hero", True, components=True)


async def personal_roll(g, what):
    if what == "resist":
        g.talent("insane_constitution")
    await g.leave()
    g.at(g.r.rs.LOUNGE)
    if what == "robbed":
        post = await g.cmd("pulp table", g.r.play.choice("bout_summary"), feed=(2, 3))
        await g.press(post, "robbed_button", feed=g.r.dice(89))
    else:
        post = await g.cmd("pulp table", g.r.play.choice("failed_casting"), feed=(12, 2, 3))
        pending = await g.press(post, "apply_button")
        await g.restart()
        await g.dead(pending, "resist", "hero", True, components=True, feed=g.r.dice(21))


async def reoffered(g):
    await g.cmd("adjust", hp="-8")
    original = await g.r.table(g, "battered")
    await g.cmd("adjust", hp="-4")
    await g.press(original, "apply_button", g.r.K)
    assert await g.revert()
    await g.restart()
    await g.dead(g.last_revert, "apply_button", g.r.K, True, components=True)


async def bleed(g):
    post = await draw(g, "failed_casting", 9, 4, 3)
    await g.press(post, "condition_button", g.r.K)


def register(add):
    for what in ("hit", "surge", "list", "crisis", "robbed"):
        add("lost." + what, recover_result, what)
    add("replaced", replaced)
    add("awards", awards)
    add("personal.resist", personal_roll, "resist")
    add("personal.robbed", personal_roll, "robbed")
    add("reoffered", reoffered)
    add("bleed", bleed)
    for std, kinds in (
        (False, "mark phobia mania named form pick robbed battered casting surge blind resist take return crisis retry talent insane"),
        (True, "mark phobia mania robbed battered return ignore kill"),
    ):
        for what in kinds.split():
            for mode in ("live", "restart", "rejoin", "expired", "old"):
                if mode == "old" and std and what not in ("ignore", "kill"):
                    continue
                name = what + (".std" if std else "")
                add(f"{mode}.{name}", exercise, what, mode, std, std=std)
    for what in ("plain", "lists"):
        add(what, exercise, what, "live", False)
    add("compete", compete)
    add("typed_first", typed_first)
    add("away", away)
    add("restart.mania.zh", exercise, "mania", "restart", False, zh=True)
    for mode in ("live", "restart", "joined"):
        add("personal." + mode, personal, mode)
        add("personal.std." + mode, personal, mode, std=True)
    add("stale", stale)
    add("rival", rival)
    add("undelivered", undelivered)
