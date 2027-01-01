"""Phone-sized draft routes. Probe old copies independently of the currently displayed message."""


def focus(page, expected):
    view = page.views[-1][0]
    blue = [b for b in view.children if getattr(getattr(b, "style", None), "value", None) == 1]
    assert not any(b.disabled for b in blue)
    assert blue == ([page.get(expected)[2]] if expected else []), (expected, blue)


def menu(page):
    control = page.get("step_menu")[2]
    assert control.placeholder == "Go to another step…" and not any(o.default for o in control.options)
    return {o.value: o.description for o in control.options}


async def begin(g):
    r = g.r
    page = await g.submit(await r.new_sheet(g, "free"), **r.BIO)
    if not g.standard:
        focus(await g.edit(r.HERO), "archetype_button")
        card = await g.press(page, "arch_select", value="beefcake")
        await g.press(card, "core_buttons.0")
    focus(await g.edit(r.HERO), "characteristics_button")


async def source(g, key, value):
    page = await g.edit(g.r.HERO)
    if key == "characteristics_button":
        return page
    if key in ("earlier_button", "later_button"):
        page = await g.press(page, "talents_button")
        focus(page, "later_button")
        assert "Miscellaneous" in page.get("later_button")[2].label
        if key == "earlier_button":
            page = await g.press(page, "later_button")
            focus(page, "earlier_button")
            assert "Physical" in page.get("earlier_button")[2].label
        return page
    if key == "edit_select" and not value.startswith("chars"):
        page = await g.press(page, "story_button")
        if not value.startswith("backstory:") and value != "story":
            page = await g.press(page, 2)
        return page
    page = await g.r.characteristics(g, page)
    options = menu(page)
    assert {"characteristics", "occupation", "choices", "allocation", "review", "sheet"} <= options.keys()
    if g.standard:
        assert options["age"]
    else:
        assert "archetype" in options and "talents" in options and "age" not in options
    return page


async def attempt(g, key, value):
    r = g.r
    await begin(g)
    if key in ("arrange_button", "next_button", "later_button", "earlier_button"):
        page = await r.characteristics(g, await g.edit(r.HERO))
        assert page.get("arrange_button")[2].disabled
        await g.press(page, "roll_button", feed=r.ROLLS)
        draft = await g.edit(r.HERO)
        finish = draft.get("finish_button")[2]
        assert not finish.disabled and finish.style.value == 3
        focus(draft, "creation_button" if g.standard else "talents_button")
    old, copy = await source(g, key, value), await source(g, key, value)
    saved = old.get(key)
    await g.press(old, key, "peer", value)
    assert any(m.get("private") and m.get("content") for m in g.line["messages"])
    feed = r.ROLLS if key == "roll_button" else ()
    page = await g.press(old, key, "hero", value, feed=feed)
    if feed:
        assert not page.get("arrange_button")[2].disabled
    await g.click(saved, key, "hero", value, feed=feed)
    await g.restart()
    await g.dead(old, key, "hero", True, value=value)
    await g.dead(copy, key, "hero", True, value=value)
    fresh = await source(g, key, value)
    page = await g.press(fresh, key, "hero", value)
    if feed:
        assert page.has("~Confirm") and page.get("~Confirm")[2].style.value == 4
        rolled = await g.press(page, 0, feed=feed)
        assert not rolled.get("arrange_button")[2].disabled and menu(rolled)


async def change(g):
    r = g.r
    page = await r.numbers(g, await g.submit(await r.new_sheet(g, "free"), **r.BIO), "manual")
    points = await r.allocate(g, await r.accountant(g, page), "occupation", {"Credit Rating": 40})
    assert "occupation" in menu(points)
    page = await g.press(points, "step_menu", value="occupation")
    found = await g.form(page, "search_button", query_input="Antiquarian")
    card = found if found.has("take_button") else await g.option(found, "sel")
    warning = str(g.line["messages"])
    for fragment in ("Taking it returns", "40 occupation points", "Credit Rating", "Charm", "Fast Talk"):
        assert fragment in warning, (fragment, warning[:1200])
    assert "return 40 points" in card.get("take_button")[2].label
    assert (await g.press(card, "take_button")).has("step_menu")


async def fallback(g, several):
    r = g.r
    await g.cmd("character unselect")
    await g.cmd("character unselect", True)
    await begin(g)
    def active():
        return r.InvestigatorService(g.db).active(g.uid("hero"), r.play.GUILD)
    assert active() is None
    editor = await g.cmd("character select", r.HERO)
    assert editor.get("select_button")[2].disabled and active() is None
    assert (await g.cmd("character edit")).get("bio_button")[0].viewer.character == editor.get("bio_button")[0].viewer.character
    if not several:
        page = await r.numbers(g, await g.edit(r.HERO), "manual")
        confirm = await g.press(page, "finish_button")
        assert confirm.get(0)[2].style.value == 3
        await g.press(confirm, 0)
        assert active().name == r.HERO
        return
    await g.submit(await r.new_sheet(g, "free"), **dict(r.BIO, name_input="Robin"))
    old, copy = await g.cmd("character edit"), await g.cmd("character edit")
    saved = old.get("pick")
    assert len(saved[2].options) == 2
    value = next(o.value for o in saved[2].options if "Robin" in o.label)
    await g.press(old, "pick", "peer", value)
    assert any(m.get("private") and m.get("content") for m in g.line["messages"])
    page = await g.press(old, "pick", value=value)
    assert page.get("bio_button")[0].viewer.character == int(value)
    await g.click(saved, "pick", "hero", value)
    await g.restart()
    await g.dead(old, "pick", "hero", True, value=value)
    restored = await g.dead(copy, "pick", "hero", True, value=value)
    page = await g.press(restored, "pick", value=value)
    assert page.get("bio_button")[0].viewer.character == int(value) and active() is None


async def play(g):
    from cocbot.rolls.service import RollService
    await g.cmd("character unselect")
    await g.cmd("character unselect", True)
    await begin(g)
    await g.cmd("character skill", "Climb", 65)
    await g.cmd("check", "Climb", feed=g.r.dice(41))
    def last():
        number = g.db.execute("SELECT max(roll_id) FROM rolls").fetchone()[0]
        return RollService(g.db)._get(number)
    roll = last()
    assert (roll.investigator_name, roll.target, roll.natural, roll.met) == (g.r.HERO, 65, 41, True), roll
    await g.submit(await g.r.new_sheet(g, "free"), **dict(g.r.BIO, name_input="Robin"))
    await g.cmd("check", "20", feed=g.r.dice(41))
    assert last().target == 20 and not last().met
    pick = await g.cmd("check", "Climb")
    assert not g.line["dice"]
    await g.press(pick, "pick", value=str(roll.investigator_id), feed=g.r.dice(41))
    assert (last().investigator_id, last().target, last().natural) == (roll.investigator_id, 65, 41)


async def resources(g):
    await g.cmd("character unselect")
    await g.cmd("character unselect", True)
    r = g.r
    await r.numbers(g, await g.submit(await r.new_sheet(g, "free"), **r.BIO), "manual")
    for subject, value in (("STR", 85), ("Luck", 50), ("SAN", 45)):
        await g.cmd("check", subject, feed=r.dice(41))
        assert g.line["dice"] and str(value) in str(g.line["messages"])
    await g.cmd("roll", "db", feed=(3,))
    assert g.line["dice"]
    await g.submit(await r.new_sheet(g, "free"), **dict(r.BIO, name_input="Robin"))
    for apply, audience in ((False, "Only you"), (True, "Everyone here sees the result if HP changes")):
        question = await g.cmd("pulp wound", 1, apply)
        assert audience in str(g.line["messages"]) and not g.line["dice"]
        value = next(o.value for o in question.get("pick")[2].options if r.HERO in o.label)
        await g.press(question, "pick", value=value)
        assert any(m["private"] != apply for m in g.line["messages"]), g.line["messages"]
    for cmd, args, feed in (("roll", ("db",), (3,)), ("pulp recover", (), (92, 4, 3)),
                            ("pulp table", (r.play.choice("random_talents"),), (1, 2, 2, 3, 3, 5, 4, 1))):
        page = await g.cmd(cmd, *args)
        assert page.has("pick") and not g.line["dice"], g.line["messages"]
        value = next(o.value for o in page.get("pick")[2].options if r.HERO in o.label)
        if cmd == "roll":
            await g.restart()
            page = await g.dead(page, "pick", "hero", True, value=value)
        await g.press(page, "pick", value=value, feed=feed)
        assert g.line["dice"], g.line["messages"]
        if cmd == "pulp table":
            awards = [c for m in g.line["messages"] for c in m.get("controls", ())]
            assert {c["label"] for c in awards} == {"Add Beady Eye to Morgan", "Add Strong Willed to Morgan"}
            assert all(c["disabled"] for c in awards) and "Finish creating" in str(g.line["messages"])
    assert r.InvestigatorService(g.db).active(g.uid("hero"), r.play.GUILD) is None


async def audiences(g, chinese=False):
    await g.cmd("character unselect")
    await g.cmd("character unselect", True)
    await begin(g)
    await g.submit(await g.r.new_sheet(g, "free"), **dict(g.r.BIO, name_input="Robin"))
    opened = []
    terms = "将Climb设为 65" if chinese else "Set Climb to 65"
    phrases = ("只有你能看到结果", "这里的所有人都能看到结果") if chinese else ("Only you", "Everyone here")
    for public, phrase in zip((False, True), phrases):
        page = await g.cmd("character view", public=public)
        assert phrase in str(g.line["messages"])
        opened.append((page, public, phrase))
    write = await g.cmd("character skill", "Climb", 65)
    assert terms in str(g.line["messages"])
    value = next(o.value for o in write.get("pick")[2].options if "Robin" in o.label)
    await g.restart()
    for page, public, phrase in opened:
        restored = await g.dead(page, "pick", "hero", True, value=value)
        assert phrase in str(g.line["messages"])
        await g.press(restored, "pick", value=value)
        messages = [m for m in g.line["messages"] if m.get("embeds")]
        assert messages and "Robin" in str(messages) and all(m["private"] != public for m in messages), messages
    restored = await g.dead(write, "pick", "hero", True, value=value)
    assert terms in str(g.line["messages"])
    await g.press(restored, "pick", value=value)
    assert g.r.InvestigatorService(g.db).get(g.uid("hero"), int(value)).skills["climb"] == 65


async def core(g):
    await begin(g)
    page = await g.r.characteristics(g, await g.edit(g.r.HERO))
    page = await g.press(page, "roll_button", feed=g.r.ROLLS)
    assert not page.get("arrange_button")[2].disabled
    for archetype, choice in (("hunter", "keep_button"), ("beefcake", "reroll_button")):
        page = await g.press(page, "step_menu", value="archetype")
        card = await g.press(page, "arch_select", value=archetype)
        if choice == "keep_button":
            assert "Changing the core disables" in str(g.line["messages"])
        offer = await g.press(card, "core_buttons.0")
        page = await g.press(offer, choice, feed=g.r.ROLLS if choice == "reroll_button" else ())
        assert page.get("arrange_button")[2].disabled and "new full **Roll**" in str(g.line["messages"])


async def switched(g):
    await begin(g)
    old = await g.r.characteristics(g, await g.edit(g.r.HERO))
    other = await g.r.characteristics(g, await g.edit(g.r.HERO))
    switch = await g.press(await g.edit(g.r.HERO), "rules_button")
    await g.press(switch, "confirm_button")
    for key, value, post in (("next_button", None, old), ("step_menu", "age", other)):
        page = await g.press(post, key, value=value)
        assert "now uses Pulp" in str(g.line["messages"]) and page.has("arch_select"), g.line["messages"]


def register(add):
    add("regression.resources", resources)
    add("regression.play7e", play, std=True)
    add("regression.playpulp", play)
    add("regression.audiences", audiences, std=True)
    add("regression.audiences.zh", audiences, True, std=True, zh=True)
    add("regression.core", core)
    add("regression.switched", switched, std=True)
    for standard, key in ((True, "7e"), (False, "pulp")):
        add(key + ".change", change, std=standard)
        for button in ("characteristics_button", "roll_button", "arrange_button", "next_button", "quick_fire_button"):
            add(key + "." + button, attempt, button, None, std=standard)
        for field in ("chars1", "chars2"):
            add(key + "." + field, attempt, "edit_select", field, std=standard)
        add(key + ".step", attempt, "step_menu", "sheet", std=standard)
    add("7e.buy", attempt, "point_buy_button", None, std=True)
    for key in ("earlier_button", "later_button"):
        add("pulp." + key, attempt, key, None)
    for key in ("description", "ideology", "people", "locations", "possessions", "traits", "injuries", "phobias",
                "tomes", "encounters"):
        add("story." + key, attempt, "edit_select", "backstory:" + key)
    for key in ("story", "look", "money", "weapons", "gear", "talents"):
        add("story." + key, attempt, "edit_select", key)
    add("active.one", fallback, False, std=True)
    add("active.several", fallback, True, std=True)
