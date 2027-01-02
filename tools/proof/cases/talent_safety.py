"""An answer belongs to one draft and one visible proposal."""
from cases import review_fixes as fixes
from cases.talent_steps import hero, held, start, text, tick


async def opened(g):
    return await g.press(await start(g), "step_menu", value="talents")


async def firearm(g, page, label):
    key, index = fixes.labelled(page, label)
    return await g.option(page, key, index)


def refused(g, before):
    assert hero(g).rev == before
    messages = g.line["messages"]
    assert len(messages) == 1 and messages[0].get("private") and "Talent choices" in text(g), messages


async def late(g, retake):
    page = await tick(g, await opened(g), "physical", "Keen Vision")
    page = await tick(g, page, "combat", "Fast Load")
    page = await firearm(g, await g.press(page, "take_button"), "Bow")
    menu = await g.press(page, "=Talent choices…")
    old = await g.press(menu, "pick", value="fast_load")
    if retake:
        # Another copy: the first card's edition alone cannot detect this change.
        copy = await g.press(await g.edit(g.r.HERO), "talents_button")
        copy = await g.press(await tick(g, copy, "combat"), "take_button")
        assert set(held(g)) == {"keen_vision"}
        copy = await tick(g, copy, "combat", "Fast Load")
        await firearm(g, await g.press(copy, "take_button"), "Rifle/Shotgun")
        before, saved = hero(g).rev, held(g)
        await firearm(g, old, "Bow")
        refused(g, before)
        assert held(g) == saved and saved["fast_load"] != "bow"
    else:
        before = hero(g).rev
        swap = await tick(g, page, "physical", "Quick Healer")
        await firearm(g, old, "Handgun")
        refused(g, before)
        await g.press(swap, "take_button")
        assert held(g) == {"quick_healer": None, "fast_load": "bow"}


async def late_form(g):
    page = await g.press(await opened(g), "later_button")
    page = await tick(g, page, "miscellaneous", "Gadget")
    page = await g.form(await g.press(page, "take_button"), "=Type it…", value_input="Radar")
    menu = await g.press(page, "=Talent choices…")
    form = await g.press(menu, "pick", value="gadget")
    before = hero(g).rev
    page = await tick(g, page, "miscellaneous")
    await g.submit(form, value_input="Radio")
    refused(g, before)
    await g.press(page, "take_button")
    assert not held(g)


async def review(g):
    page = await fixes.draft(g, numbers=False, occupation=None)
    await g.r.accountant(g, await fixes.pulp_numbers(g, page, "fast_load"))
    parent = await fixes.review(g)
    old = await fixes.press_fix(g, parent, "choice")
    before = hero(g).rev
    await g.live_press(parent, "step_menu", [o.value for o in parent.get("step_menu")[2].options].index("talents"))
    await firearm(g, old, "Handgun")
    refused(g, before)


async def lower(g, skip):
    page = await tick(g, await opened(g), "physical", "Keen Vision")
    page = await tick(g, page, "mental", "Lore")
    question = await g.press(page, "take_button")
    await g.r.campaign_options(g, pulp_talents=0)
    page = await g.press(question, "=Skip Lore") if skip else await g.option(question, 0)
    expected = 1 if skip else 2
    assert not held(g) and text(g).count(f"Untick {expected}") == 1, text(g)
    for table, wanted in (("mental", [] if skip else ["Lore"]), ("physical", ["Keen Vision"])):
        key = "table_selects." + table
        menu = page.get(key)[2]
        assert (menu.disabled if not wanted else [o.label for o in menu.options] == wanted)
        if wanted:
            page = await tick(g, page, table)
    assert "takes none" in text(g) and page.get("take_button")[2].disabled
    assert all(m.disabled for m in page.get("step_menu")[0].table_selects.values())


async def roll(g, retry):
    page = await opened(g)
    await g.r.campaign_options(g, pulp_talents=1)
    page = await tick(g, page, "combat", "Fast Load")
    page = await firearm(g, await g.press(page, "take_button"), "Handgun")
    page = await tick(g, page, "combat")
    assert "remove Fast Load" in text(g) and "Tick 1 more. Take or Roll randomly saves these changes." in text(g)
    page = await g.press(page, "random_button", feed=(4, 2) if retry else (1, 1))
    if retry:
        assert "remove Fast Load" in text(g) and "last answer" in text(g)
        page = await g.form(page, "=Type it…", value_input="   ")
        assert "backticks" in text(g) and "Rolled" in text(g) and set(held(g)) == {"fast_load"}
        await g.form(page, "=Type it…", value_input="Radio")
        assert "backticks" not in text(g) and held(g) == {"gadget": "Radio"}
    else:
        assert set(held(g)) == {"keen_vision"}
    assert "Removed Fast Load" in text(g) and "Rolled" in text(g) and "Talents saved" in text(g)


async def expire(g, form):
    page = await tick(g, await opened(g), "combat", "Fast Load")
    page = await tick(g, await g.press(page, "later_button"), "miscellaneous", "Gadget")
    page = await firearm(g, await g.press(page, "take_button"), "Handgun")
    assert "Fast Load" in text(g) and "Gadget" in text(g) and not held(g)
    if form:
        page = await g.press(page, "=Type it…")
    await g.restart()
    await g.dead(page, "form" if form else "=Skip Gadget", "hero", True,
                 fields={"value_input": "Radio"} if form else None)
    assert "Nothing was saved by this press" in text(g) and "Start again on Talents" in text(g) and not held(g), text(g)


def register(add):
    add("swap", late, False)
    add("retake", late, True)
    add("form", late_form)
    add("review", review)
    add("skip", lower, True)
    add("lower", lower, False)
    add("roll", roll, False)
    add("retry", roll, True)
    add("expired_form", expire, True)
    add("expired_button", expire, False)
