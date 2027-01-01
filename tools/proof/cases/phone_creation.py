"""Phone creation. Keep both the posted copy and a second untouched copy for restart attempts."""


async def start(g, method="manual"):
    r = g.r
    page = await g.submit(await r.new_sheet(g, "free"), **r.BIO)
    return await r.numbers(g, page, method) if method else page


async def points(g):
    return await g.r.accountant(g, await start(g))


async def rolls(g):
    r = g.r
    page = await start(g, None)
    if not g.standard:
        card = await g.press(page, "arch_select", value="beefcake")
        chosen = await g.press(card, "core_buttons.0")
        page = await g.press(chosen, "step_menu", value="sheet")
    page = await g.press(await r.characteristics(g, page), "roll_button", feed=r.ROLLS)
    assert not page.get("arrange_button")[2].disabled
    message = "\n" + "\n".join(e.get("description", "") for m in g.line["messages"] for e in m.get("embeds", []))
    for key in ("STR", "CON", "SIZ", "DEX", "APP", "INT", "POW", "EDU"):
        assert f"\n**{key}** " in message, (key, message)


def focus(page, name):
    view = page.get("box_buttons.interest")[0]
    blue = [b for b in view.children if getattr(getattr(b, "style", None), "value", None) == 1]
    assert blue == ([page.get(name)[2]] if name else []), (name, blue)


async def walk(g):
    r = g.r
    page = await points(g)
    focus(page, "box_buttons.archetype")
    page = await r.allocate(g, page, "archetype", {"Climb": 40, "Swim": 30, "Throw": 30})
    focus(page, "box_buttons.occupation")
    names = ("Law", "Accounting", "Spot Hidden", "Charm", "Library Use", "Fast Talk", "Listen", "Persuade")
    page = await r.allocate(g, page, "occupation", dict(zip(names, (40, 40, 30, 30, 30, 30, 30, 30)), **{"Credit Rating": 40}))
    focus(page, "box_buttons.interest")
    page = await r.allocate(g, page, "interest", dict.fromkeys(("Navigate", "Occult", "Stealth", "Track"), 40))
    focus(page, "~Review")
    await g.press(page, "~Review")
    await r.weapon(g, await r.story(g, await g.edit(r.HERO)))
    await exercise(g, "review", "build_open_button", None)


async def find(g, pool):
    r = g.r
    page = await r.accountant(g, await r.numbers(g, await start(g, None), "manual", "adventurer"))
    symbol = "🎯" if pool == "interest" else "🔎"
    picker = await g.press(page, r.emoji(page, symbol))
    found = await g.form(picker, r.emoji(picker, "🔎"), query_input="Climb")
    box = await g.live_press(found, "skill_select", 0)
    assert "Climb: 0" in box.form()[0].box.default
    saved = await g.press(await g.submit(box, box="Climb: 15"), "save_button")
    picker = await g.press(saved, r.emoji(saved, symbol))
    found = await g.form(picker, r.emoji(picker, "🔎"), query_input="Fighting")
    name = await g.press(found, "skill_select", value="fighting")
    ready = await g.form(name, "type_button", name_input="Oar", base_input="10")
    box = await g.press(ready, "box_button")
    text = box.form()[0].box.default
    line = "Fighting (Oar) base 10: 0"
    assert line in text and "Climb: 15" in text, text
    preview = await g.submit(box, box=text.replace(line, line[:-1] + "20"))
    page = await g.press(preview, "save_button")
    saved = await g.press(page, "box_buttons." + pool)
    assert "Fighting (Oar): 20" in saved.form()[0].box.default


async def moved(g, route):
    r = g.r
    old = await start(g, None)
    if route == "finished":
        page = await r.accountant(g, await r.numbers(g, old, "manual"))
        await r.allocate(g, page, "occupation", {"Credit Rating": 40})
        old = await g.press(await g.edit(r.HERO), "finish_button")
        review = await g.press(await g.edit(r.HERO), "finish_button")
        confirm = await g.press(review, "finish_btn")
        await g.press(confirm, "finish_btn")
        back = await g.press(old, r.fix_key(old, "gear"))
        assert back.has("bio_button") and "already finished" in str(g.line["messages"])
        return
    if route == "restart":
        await g.restart()
        await g.dead(old, "arch_select", "hero", True, value="beefcake")
        text = str(g.line["messages"])
        assert "/character edit investigator:" in text and "**Archetype**" in text and "Occupation & skills" not in text
        return
    if route == "redraw":
        old = await g.press(old, "arch_select", value="beefcake")
    options = await g.press(await g.edit(r.HERO), "pulp_options_button")
    await g.press(await g.press(options, "switch_button"), "confirm_button")
    if route == "redraw":
        back = await g.press(old, "core_buttons.0")
    else:
        back = await g.press(old, "step_menu", value="talents")
    if route == "redraw":
        assert "out of date" in str(g.line["messages"]) and not g.line["dice"]
    assert "now uses standard 7e" in str(g.line["messages"])
    assert back.has("roll_button") and back.has("edit_select") and "Characteristics" in str(g.line["messages"])


async def reach(g, screen, *, repeated=False):
    r = g.r
    editor = await g.edit(r.HERO)
    if screen == "review":
        return await g.press(editor, "finish_button")
    if screen in ("arrange", "cancel", "refuse", "leave"):
        card = await g.press(await r.characteristics(g, editor), "arrange_button")
        if screen == "cancel":
            return await g.press(card, "pick", value="DEX")
        if screen == "refuse":
            return await g.press(card, "pick", value=("SIZ", "APP"))
        pair = await g.press(card, "pick", value=("DEX", "APP"))
        return await g.press(pair, "back_button") if screen == "leave" else pair
    page = await g.press(editor, "creation_button")
    if not page.has("edit_select"):
        page = await g.press(page, "step_menu", value="allocation")
    if screen == "package":
        return await g.press(page, "~Experience package")
    if screen in ("overview", "funded"):
        return page
    if screen == "preview":
        return await g.form(page, "box_buttons.interest", box="Climb: 16" if repeated else "Climb: 15")
    picker = await g.press(page, r.emoji(page, "🎯" if screen != "arch" else "🔎"))
    if screen in ("finder", "arch"):
        return picker
    if screen in ("page", "second"):
        result = await g.form(picker, r.emoji(picker, "🔎"), query_input="a")
        return result if screen == "page" else await g.press(result, "~Page ▶")
    query = "Climb" if screen == "found" else "Survival"
    result = await g.form(picker, r.emoji(picker, "🔎"), query_input=query)
    if screen == "found":
        return result
    return await g.press(result, "skill_select", value="survival")


async def attempts(g, screen, key, value):
    """Also check the owner can use a newly opened control after the restart."""
    if g.standard:
        await g.press(await g.r.characteristics(g, await start(g, None)), "roll_button", feed=g.r.ROLLS)
    else:
        await points(g)
    if key == "~Experience package":
        await g.press(await reach(g, "package"), "pick", value="crime")
        for place, item in (("package", "box_button"), ("package", "~Back"), ("funded", "box_buttons.package")):
            await exercise(g, place, item, None)
    await exercise(g, screen, key, value)
    if key == "box_buttons.interest":
        package = await reach(g, "package")
        await g.submit(await g.press(package, "pick", value="mythos"), value="12", believer="yes")
        await exercise(g, "package", "~Edit Mythos answer", None)


async def exercise(g, screen, key, value):
    old, fresh = await reach(g, screen), await reach(g, screen)
    saved = old.get(key)
    if value == "first":
        value = saved[2].options[0].value
    await g.press(old, key, "peer", value)
    assert any(m.get("private") and m.get("content") for m in g.line["messages"])
    await g.press(old, key, "hero", value)
    repeated = await g.click(saved, key, "hero", value)
    if key == "all_button":
        # Reset this in-memory preference before the simulated client restarts.
        await g.press(repeated, "all_button")
    await g.restart()
    await g.dead(old, key, "hero", True, value=value)
    await g.dead(fresh, key, "hero", True, value=value)
    again = await reach(g, screen, repeated=True)
    await g.press(again, key, "hero", value)


def register(add):
    for std in (True, False):
        add("roll.7e" if std else "roll.pulp", rolls, std=std)
    add("walk", walk)
    for pool in ("interest", "archetype"):
        add("save." + pool, find, pool)
    for route in ("finished", "restart", "redraw", "navigation"):
        add("stale." + route, moved, route, std=route == "finished")
    for screen, controls in (
            ("overview", ("box_buttons.archetype", "box_buttons.occupation", "box_buttons.interest",
                          "~Interest skills", "~Archetype skills", "~Experience package", "~Review",
                          "all_button", ("edit_select", "accounting"), ("step_menu", "occupation"))),
            ("finder", ("box_button", "back_button", "~Search", ("category_select", "first"))),
            ("page", ("~Page ▶",)), ("second", ("~◀ Page",)),
            ("arch", ("box_button", "back_button", "~Search")),
            ("found", (("skill_select", "climb"), "~All categories")),
            ("name", ("type_button", "back_button", ("spec_select", "first"))),
            ("preview", ("save_button", "cancel_button", "edit_button")),
            ("cancel", ("cancel_button",)), ("refuse", ("approval_button",)),
            ("leave", ("discard_button", "keep_button")),
            ("arrange", ("save_button", "reset_button", "back_button", ("pick", ("DEX", "APP"))))):
        for index, control in enumerate(controls):
            key, value = control if isinstance(control, tuple) else (control, None)
            add(f"press.{screen}.{index}", attempts, screen, key, value, std=screen in ("arrange", "cancel", "refuse", "leave"))
