"""A seated player challenges the owner's private draft. Drive actual saved and recovered editions."""
from cases._step_colours import focus


def hero(g):
    return g.r.InvestigatorService(g.db).find(g.uid("hero"), g.r.HERO)


async def start(g):
    r = g.r
    page = await g.submit(await g.cmd("character create", r.play.choice("coc7e" if g.standard else "pulp")), **r.BIO)
    assert hero(g).creation_campaign_id == g.cid
    assert r.CampaignService(g.db).context(g.uid("peer"), g.ch)
    if not g.standard:
        page = await g.press(await g.press(page, "arch_select", value="beefcake"), "core_buttons.0")
        page = await g.press(page, "step_menu", value="characteristics")
    elif not page.has("roll_button"):
        page = await r.characteristics(g, page)
    return page


async def colours(g, restart):
    page = await start(g)
    focus(page, "roll_button", "next_button")
    page = await g.press(page, "roll_button", feed=g.r.ROLLS)
    focus(page, "next_button", "next_button")
    if restart:
        page = await g.restart(page, "next_button")
        focus(page, "next_button", "next_button")
    if not g.standard:
        page = await g.press(page, "next_button")
        focus(page, None, "next_button")
        page = await tick(g, page, "physical", "Keen Vision", "Quick Healer")
        focus(page, None, "next_button")
        assert page.get("take_button")[2].style.name == "success"
        page = await g.press(page, "take_button")
        focus(page, "next_button", "next_button")
        if restart:
            focus(await g.restart(page, "next_button"), "next_button", "next_button")


TABLES = {"physical": "Keen Vision", "mental": "Resilient", "combat": "Fast Load", "miscellaneous": "Gadget"}


async def tick(g, page, table, *names):
    key = "table_selects." + table
    return await g.press(page, key, value=g.r.ticked(page, key, *names))


def text(g):
    return str(g.line["messages"])


def held(g):
    return {str(t): t.note for t in hero(g).talents}


async def route(g, page, action):
    if action.startswith("abandon_"):
        table, name = {"abandon_skill": ("combat", "Fast Load"), "abandon_lore": ("mental", "Lore"),
                       "abandon_text": ("miscellaneous", "Gadget")}[action]
        if table == "miscellaneous":
            page = await g.press(page, "later_button")
        page = await g.press(await tick(g, page, table, name), "take_button")
        return page, "=取消" if g.lang == "zh" else "=Cancel", None
    if action in ("earlier_button", "miscellaneous", "type", "form", "skip_gadget"):
        page = await g.press(page, "later_button")
    if action in TABLES:
        key = "table_selects." + action
        return page, key, g.r.ticked(page, key, TABLES[action])
    if action in ("skill", "cancel", "lore", "type", "form", "skip_lore", "skip_gadget", "lore_form"):
        if "lore" in action:
            table, name = "mental", "Lore"
        elif action in ("type", "form", "skip_gadget"):
            table, name = "miscellaneous", "Gadget"
        else:
            table, name = "combat", "Fast Load"
        page = await g.press(await tick(g, page, table, name), "take_button")
        if action == "cancel" or action.startswith("skip_"):
            return page, ("=跳过" if g.lang == "zh" else "=Skip ") + name, None
        if action in ("skill", "lore"):
            return page, 0, page.get(0)[2].options[0].value
        button = "=输入…" if g.lang == "zh" else "=Type it…"
        if action in ("form", "lore_form"):
            return await g.press(page, button), "form", None
        return page, button, None
    if action in ("next_button", "step_menu", "take_button", "random_one"):
        page = await tick(g, page, "physical", "Keen Vision")
    if action in ("choices", "picker"):
        if not held(g):
            if action == "picker":
                # A text pick opens a form without replacing the menu edition being tested.
                page = await tick(g, await g.press(page, "later_button"), "miscellaneous", "Gadget")
                question = await g.press(page, "take_button")
                page = await g.form(question, "=输入…" if g.lang == "zh" else "=Type it…", value_input="Radio")
            else:
                page = await g.press(await tick(g, page, "combat", "Fast Load"), "take_button")
                page = await g.option(page, 0)
        button = "=天赋选项…" if g.lang == "zh" else "=Talent choices…"
        if action == "picker":
            return await g.press(page, button), "pick", "gadget"
        return page, button, None
    if action == "review":
        page = await tick(g, page, "physical", "Quick Healer")
        return page, "review_button", None
    key = "random_button" if action == "random_one" else action
    return page, key, "sheet" if key == "step_menu" else None


def effect(g, action, page):
    if action.startswith("abandon_"):
        assert not held(g) and not page.get("take_button")[2].disabled
        view = page.get("step_menu")[0]
        assert [o.label for menu in view.table_selects.values() for o in menu.options if o.default] == [
            {"abandon_skill": "Fast Load", "abandon_lore": "Lore", "abandon_text": "Gadget"}[action]]
        assert ("已取消。未保存任何更改。" if g.lang == "zh" else
                "Cancelled. Nothing was saved.") in text(g)
    elif action in TABLES:
        assert not held(g) and not page.get("take_button")[2].disabled
        menu = page.get("table_selects." + action)[2]
        assert [o.label for o in menu.options if o.default] == [TABLES[action]]
    elif action in ("later_button", "earlier_button"):
        assert page.has("table_selects." + ("miscellaneous" if action == "later_button" else "physical"))
    elif action in ("next_button", "step_menu"):
        assert not held(g) and "Keen Vision" in text(g)
        assert page.has("bio_button" if action == "step_menu" else "search_button")
    elif action == "take_button":
        assert held(g) == {"keen_vision": None} and page.get("take_button")[2].disabled
    elif action.startswith("random"):
        assert set(held(g)) == {"keen_vision", "resilient"} and g.line["dice"]
    elif action == "skill":
        assert held(g).get("fast_load")
    elif action == "lore":
        assert held(g).get("lore")
    elif action == "cancel" or action.startswith("skip_"):
        name = {"skip_lore": "Lore", "skip_gadget": "Gadget"}.get(action, "Fast Load")
        assert not held(g) and name in text(g) and page.has("take_button")
    elif action == "lore_form":
        assert held(g) == {"lore": "Radio"}
    elif action == "review":
        assert not held(g) and "Quick Healer" in text(g) and page.has("finish_btn")
    elif action == "picker":
        assert page.form()[0].title == "Gadget" and held(g) == {"gadget": "Radio"}
    elif action == "type":
        assert not held(g) and page.form()[0].title == "Gadget"
    elif action == "form":
        assert held(g) == {"gadget": "Radio"}
    elif action == "choices":
        assert page.has("pick") and page.get("pick")[2].options[0].label == "Fast Load"


async def attempt(g, action, fresh):
    g.require_player("peer")
    if action == "review":
        from cases.review_fixes import press_fix, review
        page = await g.press(await start(g), "roll_button", feed=g.r.ROLLS)
        await g.r.accountant(g, await g.edit(g.r.HERO))
        page = await press_fix(g, await review(g), "talents:count")
    else:
        page = await g.press(await start(g), "step_menu", value="talents")
    old, key, value = await route(g, page, action)
    before = hero(g).rev
    fields = {"value_input": "Radio"} if key == "form" else None
    feed = {"random_button": (1, 1, 2, 2), "random_one": (2, 2)}.get(action, ())

    async def press(page, who):
        if fields:
            return await g.submit(page, who, **fields)
        return await g.press(page, key, who, value, feed=feed)

    if not fresh:
        original = old.get(key) if not fields else None
        await press(old, "peer")
        assert hero(g).rev == before and not g.line["dice"] and any(
            m.get("private") and m.get("content") for m in g.line["messages"]), text(g)
        effect(g, action, await press(old, "hero"))
        before = hero(g).rev
        if fields:
            await press(old, "hero")
        else:
            await g.click(original, key, "hero", value, feed=feed)
        assert hero(g).rev == before and not g.line["dice"] and g.line["messages"]
    await g.restart()
    restored = await g.dead(old, key, "hero", True, value=value, fields=fields)
    assert hero(g).rev == before and not g.line["dice"] and g.line["messages"]
    if fresh:
        assert restored.has("take_button"), text(g)
        if action == "choices":
            assert restored.has(key)
        elif action in ("earlier_button", "miscellaneous"):
            assert restored.has(key)
        else:
            if restored.has("earlier_button"):
                restored = await g.press(restored, "earlier_button")
            restored, key, value = await route(g, restored, action)
        effect(g, action, await press(restored, "hero"))


def no_partial_hint(g):
    assert "more, or press Take" not in text(g) and "Take or Roll randomly" not in text(g), text(g)


async def replace(g):
    page = await g.press(await start(g), "step_menu", value="talents")
    page = await tick(g, page, "physical", "Keen Vision", "Quick Healer")
    assert "until you press Take" in text(g)
    no_partial_hint(g)
    page = await tick(g, page, "combat", "Fast Load")
    assert page.get("take_button")[2].disabled and page.get("random_button")[2].disabled
    assert text(g).count("Untick 1") == 1 and "press Take" not in text(g)
    no_partial_hint(g)
    assert not held(g)
    page = await tick(g, page, "physical", "Keen Vision")
    page = await g.press(await g.press(page, "take_button"), "=Skip Fast Load")
    assert "Fast Load" in text(g) and held(g) == {"keen_vision": None}
    focus(page, None, "next_button")
    page = await g.press(page, "step_menu", value="talents")
    assert [o.label for o in page.get(0)[2].options if o.default] == ["Keen Vision"]
    page = await tick(g, page, "physical")
    page = await tick(g, page, "combat", "Fast Load")
    page = await tick(g, await g.press(page, "later_button"), "miscellaneous", "Gadget")
    prompt = await g.press(page, "take_button")
    assert held(g) == {"keen_vision": None} and "Fast Load" in text(g)
    second = await g.option(prompt, 0)
    assert held(g) == {"keen_vision": None} and "Gadget" in text(g)
    await g.form(second, "=Type it…", value_input="Radio")
    assert set(held(g)) == {"fast_load", "gadget"} and held(g)["gadget"] == "Radio"


def register(add):
    add("replace", replace)
    for fresh in (False, True):
        mode = "fresh" if fresh else "used"
        for standard in (False, True):
            add(f"colours.{mode}.{int(standard)}", colours, fresh, std=standard)
        for action in (*TABLES, "later_button", "earlier_button", "take_button", "random_button", "random_one",
                       "next_button", "step_menu", "skill", "cancel", "lore", "type", "form", "choices"):
            for zh in (False, True):
                add(f"{action}.{mode}.{int(zh)}", attempt, action, fresh, zh=zh)
    for action in ("skip_lore", "skip_gadget", "lore_form", "picker", "review",
                   "abandon_skill", "abandon_lore", "abandon_text"):
        for fresh in (False, True):
            for zh in (False, True):
                add(f"more.{action}.{int(fresh)}.{int(zh)}", attempt, action, fresh, zh=zh)
