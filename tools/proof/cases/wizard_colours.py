"""Every step of each investigator's creation menu, through a finished allocation."""


def check(page, step, blue=None, *, green=()):
    view, _, menu = page.get("step_menu")
    assert view.drawn[0] == step, (step, view.drawn)
    if step == "talents":
        turn = page.get("later_button")[2]
        assert not turn.disabled and turn.style.value == 2
    if blue == "onward":
        onward = [b for b in view.children if view.kinds.get(b) == "next"]
        assert len(onward) == 1 and not onward[0].disabled, (step, view.kinds, view.children)
        target = onward[0]
    else:
        target = page.get(blue)[2] if blue else None
    commits = [page.get(name)[2] for name in green]
    for button in view.children:
        if button.disabled or not hasattr(button, "style"):
            continue
        wanted = 1 if button is target else 3 if button in commits else 4 if view.kinds.get(button) == "discard" else 2
        assert button.style.value == wanted, (step, button.label, wanted, button.style, view.kinds)
    if target:
        assert not target.disabled
    return page


async def walk(g):
    r = g.r
    page = await g.submit(await r.new_sheet(g, "free"), **r.BIO)
    if g.standard:
        page = await r.characteristics(g, page)
        order = ("characteristics", "age")
    else:
        order = ("archetype", "characteristics", "talents")
        check(page, "archetype")
        page = await g.press(page, "arch_select", value="beefcake")
        check(page, "archetype", green=("core_buttons.0",))
        page = await g.press(page, "core_buttons.0")
        check(page, "archetype", "roll_button")
        page = await g.press(page, "step_menu", value="characteristics")
    order += ("occupation", "choices", "allocation", "review")
    check(page, "characteristics", "roll_button")
    page = await r.fill_box(g, page, "chars1", STR="60" if g.standard else "85", CON="55",
                            SIZ="65", DEX="70", APP="50")
    page = await r.fill_box(g, page, "chars2", INT="80", POW="45", EDU="75", LUCK="50")
    check(page, "characteristics", "onward")
    page = await g.press(page, "next_button")
    if g.standard:
        check(page, "age", green=("age_buttons.ag_btn_apply",))
        page = await g.press(page, "age_buttons.ag_btn_apply", feed=(10,))
        check(page, "age", "onward")
        page = await g.press(page, "age_buttons.ag_btn_next")
    else:
        check(page, "talents")
        page = await g.press(page, 0, value=r.ticked(page, 0, "Keen Vision", "Quick Healer"))
        if page.has("take_button"):
            check(page, "talents", green=("take_button",))
            page = await g.press(page, "take_button")
        check(page, "talents", "onward")
        page = await g.press(page, "next_button")
    check(page, "occupation")
    results = await g.form(page, "search_button", query_input="Accountant")
    card = results if results.has("take_button") else await g.option(results, "sel")
    page = await g.press(card, "take_button")
    check(page, "choices", "picker_buttons.0")
    page = await g.press(page, "picker_buttons.0")
    page = await g.press(page, "category_select", value="social")
    page = await g.press(page, "skill_select", value=("charm", "fast_talk"))
    check(page, "allocation", "box_buttons.occupation" if g.standard else "box_buttons.archetype")
    page = await g.press(page, "step_menu", value="review")
    check(page, "review")
    page = await g.press(page, "step_menu", value="allocation")
    page = await r.allocate(g, page, "occupation", {
        "Credit Rating": 40, "Law": 40, "Accounting": 40,
        "Charm": 30, "Listen": 30, "Fast Talk": 30,
        "Library Use": 30, "Spot Hidden": 30, "Persuade": 30,
    })
    page = await r.allocate(g, page, "interest", dict.fromkeys(("Navigate", "Occult", "Stealth", "Track"), 40))
    if not g.standard:
        page = await r.allocate(g, page, "archetype", {"Climb": 40, "Swim": 30, "Throw": 30})
    check(page, "allocation", "onward")
    keys = tuple(o.value for o in page.get("step_menu")[2].options)
    assert set(keys) == {*order, "sheet"}, keys
    for step in order:
        page = await g.press(page, "step_menu", value=step)
        for recovered in (False, True):
            if recovered:
                page = await g.restart(page, "step_menu")
            if step == "review":
                check(page, step, green=("finish_btn",))
                assert not page.get("finish_btn")[2].disabled
            else:
                check(page, step, "onward")
        if step == "choices":
            page = await g.press(page, "=Next")
            check(page, "allocation", "onward")


async def editor(g):
    """The draft's green exit never hides the next creation task."""
    from cases.phone_steps import focus

    async def hub(expected):
        draft = await g.edit(g.r.HERO)
        focus(draft, expected)
        finish = draft.get("finish_button")[2]
        assert not finish.disabled and finish.style.value == 3
        return draft

    r = g.r
    page = await g.submit(await r.new_sheet(g, "free"), **dict(r.BIO, age_input="" if g.standard else "30"))
    if g.standard:
        page = await r.characteristics(g, page)
    else:
        page = await g.press(await g.press(page, "arch_select", value="beefcake"), "core_buttons.0")
        page = await g.press(page, "step_menu", value="characteristics")
    await g.press(page, "roll_button", feed=r.ROLLS)
    if g.standard:
        page = await g.press(await hub("creation_button"), "creation_button")
        if not page.has("age_buttons.ag_btn_age"):
            page = await g.press(page, "step_menu", value="age")
        for age in ("95", "30"):
            change = "age_buttons.ag_btn_age"
            check(page, "age", change)
            page = await g.restart(page, change)
            check(page, "age", change)
            page = await g.form(page, change, age_input=age)
        check(page, "age", green=("age_buttons.ag_btn_apply",))
        page = await g.press(page, "age_buttons.ag_btn_apply", feed=(10,))
        check(page, "age", "onward")
    else:
        page = await g.press(await hub("talents_button"), "talents_button")
        page = await g.press(page, 0, value=r.ticked(page, 0, "Keen Vision", "Quick Healer"))
        if page.has("take_button"):
            await g.press(page, "take_button")
    await r.occupation(g, await hub("creation_button"))
    await hub("creation_button")


async def import_fix(g):
    from cases.review_fixes import back_to_review, fix_keys, imported, press_fix, take_accountant

    shown = await imported(g, investigator_occupation="Photographer")
    page = await press_fix(g, shown, "import:occupation")
    check(page, "occupation")
    page = await g.restart(page, "review_button")
    check(page, "occupation")
    after = await back_to_review(g, await take_accountant(g, page))
    assert not any(k.startswith("import:occupation") for k in fix_keys(after)), fix_keys(after)


def register(add):
    add("standard", walk, std=True)
    add("pulp", walk)
    add("editor.standard", editor, std=True)
    add("editor.pulp", editor)
    add("import", import_fix, std=True)
