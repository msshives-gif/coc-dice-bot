"""Editor addresses, delayed writes and both ways to change a sheet's place in the list."""


async def draft(g):
    r = g.r
    return await r.numbers(g, await g.submit(await r.new_sheet(g, "free"), **r.BIO), "manual")


async def reach(g, page):
    editor = await g.edit(g.r.HERO)
    if page == "edit":
        return editor
    if page == "chars":
        return await g.r.characteristics(g, editor)
    story = await g.press(editor, "story_button")
    if page == "backstory":
        return story
    return await g.press(story, 2)


async def legacy(g, kind, modal=False):
    value = {"backstory": "backstory:people", "story": "look"}.get(kind)
    if kind == "create":
        post = await g.r.new_sheet(g, "free")
        key = "form"
    elif kind.startswith("sheet."):
        post = await g.perform("hero", dict(legacy_prompt=dict(kind=kind, resume=False)))
        key = 0 if kind in ("sheet.finish", "sheet.roll") else "form"
    else:
        await draft(g)
        post = await reach(g, kind)
        key = "bio_button" if kind == "edit" else "edit_select"
    if modal:
        post, key, value = await g.press(post, key, value=value), "form", None
    await g.restart()
    await g.dead(post, key, "hero", True, value=value, legacy="editor" if kind in ("edit", "backstory", "story") else None)
    if kind in ("sheet.finish", "sheet.roll"):
        # Both obsolete exits should point the owner to today's editor without authorizing a write.
        from cases._coc_ways import send
        view, msg, item = post.get(1)
        assert item.label == "Cancel"
        row = await send(g, dict(press=g.address(view, msg, item)), "hero", (), old=True)
        assert not row["facts"] and not row["dice"]
        reply, = row["messages"]
        assert reply["private"] and reply["to"] == "hero" and "Nothing was saved by this press." in reply["content"]
        assert any(c.get("label") == "Bio" for c in reply["controls"])
        assert ("Characteristics" in reply["content"]) == (kind == "sheet.roll")


FORMS = {
    "bio": ("edit", "bio_button", dict(residence_input="Dover")),
    "body": ("chars", "chars1", dict(STR="65")),
    "mind": ("chars", "chars2", dict(POW="60", LUCK="60")),
    "resources": ("edit", "resources_button", dict(hp_input="6", luck_input="47")),
    "skill": ("edit", "skill_button", dict(skill_input="Listen", value_input="60")),
    "personal": ("backstory", "backstory:people", dict(people="Aunt June")),
    "places": ("backstory", "backstory:locations", dict(locations="Dock")),
    "scars": ("backstory", "backstory:injuries", dict(injuries="Scar")),
    "books": ("backstory", "backstory:tomes", dict(tomes="Atlas")),
    "story": ("backstory", "story", dict(text_input="A sailor.")),
    "look": ("story", "look", dict(pronouns_input="they")),
    "money": ("story", "money", dict(cash_input="$30")),
}


async def intervening(g):
    await g.form(await g.edit(g.r.HERO), "bio_button", birthplace_input="York")


async def form(g, name, stale):
    await draft(g)
    page, key, fields = FORMS[name]
    source = await reach(g, page)
    key, value = (key, None) if page == "edit" else ("edit_select", key)
    if not stale:
        # These probes expire the original menu without a restart. Keep it out
        # of the live view store. gateway_menus tests the tracked redraw.
        await g.click(source.get(key), key, "peer", value)
        g.ch = g.r.rs.TABLE
        await g.click(source.get(key), key, "hero", value)
        g.ch = g.r.rs.LOUNGE
    opened = await g.click(source.get(key), key, "hero", value)
    if stale:
        if name == "skill":
            await g.cmd("character skill", "Listen", 72, g.r.HERO)
        else:
            await intervening(g)
        await g.submit(opened, **fields)
        return await g.edit(g.r.HERO)
    await g.submit(opened, "peer", **fields)
    g.ch = g.r.rs.TABLE
    await g.submit(opened, **fields)
    g.ch = g.r.rs.LOUNGE
    await g.submit(opened, **fields)
    await g.submit(opened, **fields)
    await g.dead(opened, "form", "hero", False, fields=fields)
    await g.dead(source, key, "hero", False, value=value)
    await g.restart()
    await g.dead(opened, "form", "hero", True, fields=fields)
    await g.dead(source, key, "hero", True, value=value)


async def card(g, archived):
    menu = await g.cmd("character list", True)
    group = await g.option(menu, 1, 2 if archived else 1)
    choices = group.get(0)[2].options
    return await g.option(group, 0, next(i for i, opt in enumerate(choices) if g.r.HERO in opt.label))


async def action(g, name, stale, cancel=False):
    page = await draft(g)
    value = None
    if name == "select":
        assert page.get("select_button")[2].disabled
        await g.press(await g.press(page, "finish_button"), 0)
        page = await g.edit(g.r.HERO)
    if name == "roll":
        page = await g.r.characteristics(g, page)
    if name == "connection":
        page = await g.r.fill_box(g, await g.press(page, "story_button"), "backstory:people", people="Ada")
        key, value = "key_select", "people"
    elif name in ("card", "restore"):
        if name == "restore":
            await g.cmd("character archive", g.r.HERO)
        page, key = await card(g, name == "restore"), 4
    else:
        key = name + "_button"
    if name in ("roll", "archive", "finish", "card"):
        page, key = await g.press(page, key), int(cancel)
    if stale:
        if name == "restore":
            await g.cmd("character restore", g.r.HERO)
            await g.cmd("character archive", g.r.HERO)
        else:
            await intervening(g)
        return await g.press(page, key, value=value)
    original = page.get(key)
    await g.press(page, key, "peer", value)
    g.ch = g.r.rs.TABLE
    await g.press(page, key, "hero", value)
    g.ch = g.r.rs.LOUNGE
    feed = g.r.ROLLS if name == "roll" and not cancel else ()
    await g.press(page, key, "hero", value, feed=feed)
    await g.click(original, key, "hero", value)
    await g.dead(page, key, "hero", False, value=value, components=True)
    await g.restart()
    await g.dead(page, key, "hero", True, value=value, components=True)


async def first(g, name, stale=False):
    key = name + "_button"
    if name == "initial":
        page = await g.submit(await g.r.new_sheet(g, "free"), **g.r.BIO)
        key = "roll_button"
    else:
        page = await draft(g)
    if name in ("initial", "roll"):
        page = await g.r.characteristics(g, page)
    if name in ("card", "edit"):
        page, key = await card(g, False), 4 if name == "card" else 1
    if name in ("main", "more"):
        page, key = await g.press(page, "story_button"), 0 if name == "main" else 2
    if name == "backstory":
        page, key = await reach(g, "story"), 1
    if stale:
        await intervening(g)
        return await g.press(page, key)
    original = page.get(key)
    await g.press(page, key, "peer")
    g.ch = g.r.rs.TABLE
    await g.press(page, key)
    g.ch = g.r.rs.LOUNGE
    await g.press(page, key, feed=g.r.ROLLS if name == "initial" else ())
    await g.click(original, key, "hero")
    await g.dead(page, key, "hero", False, components=True)
    await g.restart()
    await g.dead(page, key, "hero", True, components=True)


async def swept(g, cancel):
    page = await draft(g)
    old = await g.press(page, "archive_button")
    other = await g.edit(g.r.HERO)
    await g.click(other.get("archive_button"), "archive_button", "hero", elapsed=1802)
    await g.restart()
    await g.dead(old, int(cancel), "hero", True, components=True)
    await g.dead(old, int(not cancel), "hero", True, components=True)


async def extra_control(g, key):
    editor = await draft(g)
    page = await g.press(editor, "story_button")
    if key == "possessions":
        key = "backstory:possessions"
    else:
        page = await g.press(page, 2)
    button = "edit_select"
    original = page.get(button)
    await g.click(original, button, "peer", key)
    g.ch = g.r.rs.TABLE
    await g.click(original, button, "hero", key)
    g.ch = g.r.rs.LOUNGE
    await g.click(original, button, "hero", key)
    await g.click(original, button, "hero", key)
    await g.dead(page, button, "hero", False, value=key, components=True)
    await g.restart()
    await g.dead(page, button, "hero", True, value=key, components=True)


async def changed_totals(g):
    r = g.r
    start = await g.submit(await r.new_sheet(g, "cap"), **r.BIO)
    page = await r.numbers(g, start, "manual")
    question = await g.press(page, "finish_button")
    await g.r.campaign_options(g, pulp_low_hp=True)
    await g.restart()
    updated = await g.dead(question, 0, "hero", True, components=True)
    await g.press(updated, 0)


async def checked(g):
    choices = await g.r.accountant(g, await draft(g))
    await g.r.allocate(g, choices, "occupation", {"Credit Rating": 40})
    return await g.edit(g.r.HERO)


async def checked_restart(g):
    r = g.r
    start = await g.submit(await r.new_sheet(g, "cap"), **r.BIO)
    page = await r.numbers(g, start, "manual")
    choices = await r.accountant(g, page)
    await r.allocate(g, choices, "occupation", {"Credit Rating": 40})
    review = await g.press(await g.edit(r.HERO), "finish_button")
    question = await g.press(review, "finish_btn")
    await g.r.campaign_options(g, pulp_low_hp=True)
    await g.restart()
    current = await g.dead(question, "finish_btn", "hero", True, components=True)
    await g.press(current, "finish_btn")


async def review_back(g):
    review = await g.press(await checked(g), "finish_button")
    fixes = review.get("finish_btn")[0].fixes
    index = next(i for i, fix in enumerate(fixes) if fix.go == ("weapons",))
    rows = await g.press(review, f"fix_buttons.{index}")
    await g.restart()
    back = await g.dead(rows, "~Back", "hero", True, components=True)
    review = await g.press(back, "~Back")
    done = await g.press(review, "finish_btn")
    if done.has("finish_btn"):
        await g.press(done, "finish_btn")


async def decision(g, key, end, validated):
    page = await checked(g) if validated else await draft(g)
    if key == "arch":
        page = await g.submit(await g.r.edit_form(g, page, "chars2"), LUCK="")
        page = await g.press(page, "step_menu", value="archetype")
    if key == "roll":
        page = await g.r.characteristics(g, page)
    if key == "card":
        question = await g.press(await card(g, False), 4)
    else:
        question = await g.press(page, ("roll" if key == "arch" else key) + "_button")
    cancel = end in ("cancel", "expired", "swept")
    if end.startswith("swept"):
        other = await g.edit(g.r.HERO)
        await g.click(other.get("archive_button"), "archive_button", "hero", elapsed=1802)
    await g.restart()
    feed = g.r.ROLLS if key in ("roll", "arch") and end == "confirm" else ()
    current = await g.dead(question, int(cancel), "hero", True, components=True,
                           elapsed=1802 if end.startswith("expired") else 0)
    if end == "confirm" and key in ("roll", "arch", "finish"):
        await g.press(current, 0, feed=feed)
    await g.dead(question, int(not cancel), "hero", True, components=True)


def register(add):
    for name in ("possessions", "talents"):
        add("five." + name, extra_control, name, std=name != "talents")
    add("finish.changed", changed_totals, std=False)
    add("review.back", review_back, std=True)
    add("review.restart", checked_restart, std=False)
    for route in ("quick", "checked"):
        for name in ("archive", "card", "roll", "arch", "finish"):
            if route == "checked" and name == "finish":  # Review has its own unspent-points question
                continue
            for end in ("confirm", "cancel", "expired", "expired_yes", "swept", "swept_yes"):
                add(f"{route}.{name}.{end}", decision, name, end, route == "checked", std=name != "arch")

    for kind in ("edit", "backstory", "story", "create", "sheet.characteristics", "sheet.resources",
                 "sheet.skill", "sheet.roll", "sheet.finish"):
        add("old." + kind, legacy, kind, std=True)
    for kind in ("edit", "backstory", "story"):
        add("old.form." + kind, legacy, kind, True, std=True)
    for case, names in ((form, FORMS), (action, ("select", "connection", "roll", "finish", "archive", "card", "restore"))):
        for name in names:
            add("stale." + name, case, name, True, std=True)
            add("five." + name, case, name, False, std=True)
    for name in ("roll", "finish", "archive", "card"):
        add("first." + name, first, name, std=True)
        add("cancel." + name, action, name, False, True, std=True)
    for name in ("initial", "edit", "story", "main", "more", "backstory"):
        add("five." + name + "_button", first, name, std=True)
    add("stale.initial", first, "initial", True, std=True)
    for cancel in (True, False):
        add("sweep." + ("cancel" if cancel else "confirm"), swept, cancel, std=True)
