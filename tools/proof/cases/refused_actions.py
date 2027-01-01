"""Conflicting decisions and invalid inputs, through the Discord callbacks."""
from types import SimpleNamespace


async def pick(g, route):
    r = g.r
    post = await r.question(g, "effect", {})
    await g.press(post, "pick_buttons.bonus_die", r.A if route == "withdrawn" else r.K)
    old = post.get("roll_with_button")
    if route == "withdrawn":
        await g.keep("assistant", SimpleNamespace(id=r.A, bot=False), False)
    elif route == "changed":
        await g.press(post, "pick_buttons.easier", r.K)
    else:
        await g.keep("channel", False)
    await g.click(old, "roll_with_button", r.P, feed=(5, 4, 2))


async def play(g, route):
    r, k = g.r, g.r.K
    if route == "delete":
        await g.cmd("character delete", "Ada")
    elif route == "unknown":
        await g.check("Signal tracing", 35)
    elif route == "range":
        page = await r.campaign_options(g)
        form = await g.press(page, "=Numbers…", k)
        await g.submit(form, who=k, raw="skill_cap: 20")
        notice, = g.line["messages"]
        assert notice["private"] and "0, 30–200" in notice["content"] and not notice["controls"]
        assert page.get("=Save")[2].disabled
    elif route == "recovery":
        first = await g.keep("luck_recovery")
        await g.press(await g.keep("luck_recovery"), "confirm_button", k, feed=(3, 3, 3, 3, 3, 3))
        await g.press(first, "confirm_button", k)
    elif route == "loss":
        await r.table(g, "bout")
        await g.press(await g.cmd("pulp sanity", 6), "confirm_button")
    elif route == "patient":
        await g.cmd("pulp table", r.play.choice("bout_real_time"), g.name[r.E], who=k, feed=(3, 5))
        await r.patient(g, await g.check("Psychoanalysis", 100), "psy_fumble_button", k)


async def draft(g, route):
    r = g.r
    page = await g.submit(await r.new_sheet(g, "cap"), **r.BIO)
    page = await r.numbers(g, page, "quick_fire" if route == "quick" else "manual")
    if route == "formula":
        card = await g.cmd("character occupation", "Accountant", r.HERO)
        await g.form(await g.press(card, "back_button"), "custom_button", name_input="Signal reader",
                     credit_input="10-60", formula_input="EDU*7")
        return
    points = await r.accountant(g, page)
    if route == "quick":
        if points.has("switch_button"):
            points = await g.press(points, "switch_button")
        preview = await g.form(points, "box_buttons.quick", box="Accounting: 80")
        await g.r.campaign_options(g, skill_cap=60)
        await g.press(preview, "save_button")
    elif route == "batch":
        form = await g.option(points, "edit_select", 8)
        await g.submit(form, occ_input="98", int_input="0")
    elif route == "interest":
        picker = await g.press(points, r.emoji(points, "\U0001f3af"))
        found = await g.form(picker, r.emoji(picker, "\U0001f50e"), query_input="Navigate")
        await g.submit(await g.option(found, "skill_select"), box="Navigate: 99")
    elif route in ("package", "arch"):
        if route == "arch":
            await g.form(points, "box_buttons.archetype", box="Climb: 99")
        else:
            package = await g.press(points, r.emoji(points, "🎖️"))
            pane = await g.option(package, "pick", 1)
            form = await g.press(pane, "box_button")
            await g.submit(form, box=r.first_skill(form, 99))


def register(add):
    for script, paths in ((pick, "withdrawn changed gone"),
                          (play, "delete unknown range recovery loss patient"),
                          (draft, "formula batch interest package arch quick")):
        for route in paths.split():
            add(f"{script.__name__}.{route}", script, route)
