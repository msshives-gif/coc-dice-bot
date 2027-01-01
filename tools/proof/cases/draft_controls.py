"""Branches off the editor, point previews and occupation menus."""


async def new(g, method="manual"):
    r = g.r
    page = await g.submit(await r.new_sheet(g, "free"), **r.BIO)
    return await r.numbers(g, page, method) if method else page


async def collection(g):
    for n in range(11):
        await g.cmd("character copy", "Ada", f"Reserve {n}")
    page = await g.press(await g.cmd("character list"), "~Next")
    page = await g.press(page, "~Previous")
    await g.press(await g.option(page, 0, 3), "~Edit")
    await g.cmd("character archive", "Reserve 3")
    for key in (1, 0):
        await g.press(await g.cmd("character delete", "Reserve 3"), key)


async def editor(g, route):
    r = g.r
    if route == "arrange":
        rolled = await g.press(await r.characteristics(g, await new(g, None)), "roll_button", feed=r.ROLLS)
        arrange = await g.press(rolled, "arrange_button")
        swap = await g.option(arrange, "pick", (3, 4))
        await g.press(await g.press(swap, "reset_button"), "back_button")
        arrange = await g.press(await r.characteristics(g, await g.edit(r.HERO)), "arrange_button")
        pending = await g.option(arrange, "pick", (3, 4))
        leave = await g.press(pending, "back_button")
        await g.press(leave, "discard_button")
        await g.cmd("character skill", "Language (Own) (English)", 70, r.HERO)
        arrange = await g.press(await r.characteristics(g, await g.edit(r.HERO)), "arrange_button")
        await g.press(await g.option(arrange, "pick", (2, 7)), "save_button")
    elif route == "options":
        await new(g, None)
        for key in ("~Campaign", "switch_button", "~Sheet"):
            options = await g.press(await g.edit(r.HERO), "pulp_options_button")
            page = await g.press(options, key)
            if key == "~Campaign":
                await g.press(page, "back_button")
            elif key == "switch_button":
                await g.press(page, "~Cancel")
    elif route == "talents":
        page = await new(g)
        arch = await g.option(await g.press(page, "archetype_button"), "arch_select", 5)
        change = await g.press(arch, "core_buttons.0")
        await g.press(change, "~Keep")
        for key in ("archetype", "sheet", "occupation"):
            view = await g.press(await g.edit(r.HERO), "talents_button")
            if key == "occupation":
                await g.press(view, "next_button")
            else:
                await g.press(view, "step_menu", value=key)
    elif route == "next":
        page = await g.press(await new(g), "archetype_button")
        await g.press(page, "next_button")
    elif route == "browse":
        page = await g.press(await new(g), "creation_button")
        page = await g.option(page, "browse_select", 1)
        await g.press(page, "suggested_button")
        found = await g.form(page, "search_button", query_input="a")
        await g.press(found, "~\u25b6")
    elif route == "age":
        page = await r.occupation(g, await new(g))
        age = await g.press(page, "step_menu", value="age")
        await g.press(age, "step_menu", value="sheet")


async def points(g, route):
    r = g.r
    page = await new(g)
    points = await r.accountant(g, page)
    if route == "preview":
        points = await g.press(points, "all_button")
        preview = await g.form(points, "box_buttons.occupation", box="Credit Rating: 35")
        form = await g.press(preview, "edit_button")
        preview = await g.submit(form, box="Credit Rating: 40")
        points = await g.press(preview, "cancel_button")
        await g.press(points, "~Review")
    elif route == "keep":
        held = await g.press(points, "step_menu", value="occupation")
        await g.press(held, "keep_button")
    elif route == "arch":
        arch = await g.press(points, r.emoji(points, "🔎"))
        arch = await g.form(arch, r.emoji(arch, "🔎"), query_input="Climb")
        await g.press(arch, "~Back")
    elif route == "switch":
        await r.allocate(g, points, "occupation", {"Credit Rating": 35})
        preview = await g.form(await r.characteristics(g, await g.edit(r.HERO)), "quick_fire_button", box=r.QUICK[g.standard])
        await g.press(preview, "save_button")
        points = await g.press(await g.edit(r.HERO), "creation_button")
        points = await g.press(points, "step_menu", value="allocation")
        quick = await g.press(points, "switch_button")
        saved = await r.allocate(g, quick, "quick", {"Accounting": 80, "Law": 70})
        await g.form(saved, "box_buttons.quick", box="Listen: 80")
    elif route in ("interest", "second"):
        picker = await g.press(points, r.emoji(points, "\U0001f3af"))
        found = await g.form(picker, r.emoji(picker, "\U0001f50e"), query_input="a")
        found = await g.press(found, "~Page \u25b6")
        picker = await g.press(found, "~All categories")
        points = await g.press(picker, "~Back")
        for skill in ("Navigate", "Track"):
            picker = await g.press(points, r.emoji(points, "🎯"))
            found = await g.form(picker, r.emoji(picker, "🔎"), query_input=skill)
            preview = await g.submit(await g.live_press(found, "skill_select", 0), box=f"{skill}: 25")
            points = await g.press(preview, "save_button")
        await r.allocate(g, points, "interest", {"Track": 20} if route == "second" else {"Navigate": 15})
    elif route == "package":
        package = await g.press(points, r.emoji(points, "\U0001f396\ufe0f"))
        chosen = await g.option(package, "pick", 0)
        await g.press(chosen, "box_button")
        await g.press(chosen, "~Back")
    elif route == "discard":
        package = await g.press(points, r.emoji(points, "\U0001f396\ufe0f"))
        chosen = await g.option(package, "pick", 1)
        form = await g.press(chosen, "box_button")
        preview = await g.submit(form, box=r.first_skill(form, 15))
        saved = await g.press(preview, "save_button")
        changed = await g.press(saved, r.emoji(saved, "🎖️"))
        await g.press(await g.option(changed, "pick", 2), "~Keep the package")


async def groups(g, route):
    r = g.r
    page = await new(g)
    if route == "soldier":
        group = await r.occupation(g, page, "Soldiers")
        form = await g.press(group, "form_buttons.0")
        answers = {}
        for i, part in enumerate(r.screen(form).parts):
            if part.kind == "name":
                answers[str(i)] = "Spanish"
            elif part.kind == "radio":
                answers[str(i)] = g.form_choice(form, i, 1)
            else:
                answers[str(i)] = tuple(g.form_choice(form, i, n) for n in range(-part.count, 0))
        await g.submit(form, **answers)
    elif route in ("confirm", "cancel"):
        group = await r.occupation(g, page, "Antiquarian")
        form = await g.press(group, "form_buttons.0")
        await g.submit(form, **{"0": g.form_choice(form, 0, 1), "1": "French", "2": g.form_choice(form, 2, 1)})
        preview = await g.cmd("character allocate", "Fast Talk", 20, investigator=r.HERO)
        await g.press(preview, "save_button")
        choices = await g.press(await g.edit(r.HERO), "creation_button")
        form = await g.press(choices, "form_buttons.0")
        refund = await g.submit(form, **{"2": g.form_choice(form, 2, 3)})
        await g.press(refund, route+"_button")
    elif route == "refund":
        group = await r.occupation(g, page, "Antiquarian")
        form = await g.press(group, "form_buttons.0")
        await g.submit(form, **{"1": "French", "2": g.form_choice(form, 2, 1)})
        preview = await g.cmd("character allocate", "Language (French)", 20, investigator=r.HERO)
        await g.press(preview, "save_button")
        choices = await g.press(await g.edit(r.HERO), "creation_button")
        panel = await g.press(choices, "panels_button")
        spec = await g.press(panel, "~Group \u25b6")
        draft = await g.form(spec, "type_button", name_input="Dutch")
        await g.press(draft, "save_button")
    elif route == "stat":
        group = await r.occupation(g, page, "Athlete")
        points = await g.press(group, "step_menu", value="allocation")
        await g.option(points, "stat_select", 1)
    elif route == "clear":
        group = await r.occupation(g, page)
        picker = await g.press(group, "picker_buttons.0")
        social = await g.option(picker, "category_select", 0)
        draft = await g.option(social, "skill_select", 1)
        await g.press(await g.press(draft, "clear_button"), "all_button")
    elif route in ("spec", "all", "next"):
        group = await r.occupation(g, page, "Antiquarian")
        picker = await g.press(group, "panels_button")
        if route == "next":
            await g.press(picker, "~Group \u25b6")
            return
        spec = await g.option(picker, "skill_select", 8)
        await g.press(spec, "all_button" if route == "all" else "~Group \u25b6")
    elif route == "name":
        for language in ("French", "Dutch"):
            await g.cmd("character skill", f"Language (Foreign) ({language})", 22, r.HERO)
        group = await r.occupation(g, await g.edit(r.HERO))
        picker = await g.press(group, "picker_buttons.0")
        found = await g.form(picker, r.emoji(picker, "\U0001f50e"), query_input="Language")
        spec = await g.option(found, "skill_select", 1)
        await g.press(spec, "back_button")
        spec = await g.option(found, "skill_select", 1)
        await g.option(spec, "spec_select", 1)


async def second(g, route):
    r = g.r
    page = await new(g)
    if route == "category":
        group = await r.occupation(g, page)
        await g.option(await g.press(group, "picker_buttons.0"), "category_select", 1)
    elif route == "occupation":
        search = await g.press(page, "creation_button")
        found = await g.form(search, "search_button", query_input="a")
        await g.option(found, "sel", 1)
    elif route == "talent":
        talents = await g.press(page, "talents_button")
        cleared = await g.option(talents, 0, ())
        lore = await g.press(await g.option(cleared, 1, 7), "take_button")
        await g.form(lore, r.emoji(lore, "✏️"), value_input="Sea lights")
        talents = await g.press(await g.edit(r.HERO), "talents_button")
        await g.option(await g.press(await g.option(talents, 2, 2), "take_button"), 0)
        talents = await g.press(await g.edit(r.HERO), "talents_button")
        await g.option(await g.press(talents, "~Talent choices"), 0, 1)


def register(add):
    for route in ("category", "occupation", "talent"):
        add("second." + route, second, route)
    add("second.interest", points, "second")
    add("collection", collection)
    for script, paths in ((editor, "arrange options talents next browse age"),
                          (points, "preview keep arch switch interest package discard"),
                          (groups, "soldier confirm cancel refund stat clear spec all next name")):
        for route in paths.split():
            add(f"{script.__name__}.{route}", script, route, std=route in ("arrange", "age"))

