"""Guided and ordinary entry alongside one another."""


def score_lines(first, rest):
    return f"Spark: {first}\n" + "\n".join(f"{k}: {rest}" for k in ("Ti", "Ec", "Bl", "Fl", "Mi", "Pe", "Da", "Du"))


async def build(g):
    """All the way from a public throw to a still-unfinished sheet (core pp. 50, 55, 74, 90)."""
    first = await g.cmd("sheet", name="Ripple", guided=True)
    n = g.number("Ripple")
    prompt = await g.cmd("sheet", guided=True)
    assert prompt.form()[0].title == "Guided creation"
    await g.cmd("sheet", sheet=n, name="Sprout", guided=True)
    for command, options in (("xp award", dict(amount=9)), ("xp spend", {}), ("fumble", {}),
                             ("attack", dict(weapon=1, target=g.number("Amber")))):
        await g.cmd(command, sheet=n, **options)
        assert g.shows("Continue to editor") and not any(m.get("to") == "everyone" for m in g.line["messages"])
        await g.cmd(command, sheet=n, who="peer", **options)
        assert not g.shows("Continue to editor")
    assert not g.has("events", kind="fumble", character_id=n)
    await g.press(first, "Roll", who="peer")
    rolled = await g.press(first, "Roll", feed=(2, 4, 6)*9)
    assert g.shows("29") and sum(m.get("to") == "everyone" and m.get("post") is not None for m in g.line["messages"]) == 1
    await g.again("hero", same=True)
    await g.press(first, "Roll")
    origin = await g.press(rolled, "Keep · 31 XP")
    fixed = await g.press(origin, "Roll · Core · 13 XP")
    faction = await g.press(await g.pick(fixed, "Ti"), "Apply grants")
    rolled = await g.press(faction, "Roll · Core · 43 XP")
    restored = await g.restart(rolled, "Review")
    duty = await g.pick(restored, "reed-cutter")
    role = await g.press(duty, "Apply grants")
    chosen = await g.pick(await g.press(role, "Patron decides · 27 XP"), "rover")
    review = await g.press(await g.press(chosen, "Apply grants"), "Review")
    assert g.shows("114 XP")
    # A correction to the first award leaves the later three intact (core pp. 50, 52, 55, 74).
    await g.cmd("test", sheet=n, subject="Spark", feed=(3, 2))
    assert g.shows("Continue to editor")
    scores = await g.press(await g.press(review, "~Edit Characteristics"), "Redo")
    review = await g.fill(await g.press(scores, "Arrange · 14 XP"), score_lines(29, 29))
    assert g.shows("97 XP") and g.shows("Review")
    stage = await g.press(await g.press(review, "~Edit Faction or duty"), "Reset picks")
    review = await g.press(await g.pick(stage, "reed-cutter"), "Apply grants")
    assert g.shows("97 XP") and g.has("im_steps", character_id=n, step="role", complete=1)
    page = await g.press(review, "Continue to editor")
    await g.again("hero", same=True)
    assert page.has("Edit") and page.has("Finish")
    assert g.has("im_sheets", character_id=n, xp_earned=97, solars=93, finished=0)
    await g.cmd("sheet", sheet=n, name="Rook")
    await g.press(page, "Finish")


async def refused(g):
    first = await g.cmd("sheet", name="Delta", guided=True)
    for values in (" ", "one", "1", "1 1 1 1 1 1 1 1 1"):
        await g.fill(await g.press(first, "Point buy · 0 XP"), values)
    rolled = await g.press(first, "Roll")
    await g.fill(await g.press(rolled, "Arrange · 14 XP"), "1 1 1 1 1 1 1 1 1")
    origin = await g.press(rolled, "Keep · 31 XP")
    school = await g.press(await g.pick(origin, "hilltop"), "Apply grants")
    box = await g.pick(await g.pick(school, "pipers"), "box")
    for value in ("Kiting", "Kiting", "Kiting", "Kiting", "canvas"):
        box = await g.pick(box, value)
    await g.fill(await g.press(box, "Add details"), "Missing")
    box = await g.fill(await g.press(box, "Add details"), "Blue Weft")
    second = await g.pick(box, "Tin cup")
    await g.pick(second, "Tin cup")
    notes = await g.pick(second, "Silk cord")
    done = await g.fill(await g.press(notes, "Add details"), "Lane, Hill")
    await g.press(done, "Apply grants")
    assert g.shows("creation limit")
    reset = await g.press(done, "Reset picks")
    duty = await g.pick(reset, "reed-cutter")
    role = await g.press(duty, "Apply grants")
    await g.pick(role, "weaver")
    caller = await g.pick(role, "caller")
    for value in ("Whistling", "Whistling", "deep_pockets", "Piping:Tune"):
        caller = await g.pick(caller, value)
    await g.fill(await g.press(caller, "Add details"), "-")
    again = await g.press(caller, "Reset picks")
    for value in ("Whistling", "Whistling", "deep_pockets", "Kiting:Tails", "Kiting:Tails"):
        again = await g.pick(again, value)
    await g.press(again, "Apply grants")
    assert g.shows("creation limit")


async def guide(g):
    page = await g.cmd("sheet", name="Gust", guided=True)
    n = g.number("Gust")
    page = await g.fill(await g.press(page, "Point buy · 0 XP"), score_lines(7, 7))
    page = await g.press(page, "Roll · Guide · 13 XP")
    page = await g.press(page, "Redo")
    assert g.shows("variable increases")
    page = await g.press(page, "Use saved roll")
    for pick in ("Bl", "Carving"):
        page = await g.pick(page, pick)
    page = await g.press(page, "Apply grants")
    page = await g.press(page, "Roll · Guide · 43 XP")
    for pick in ("box", "Carving", "Chiming", "Pipers"):
        page = await g.pick(page, pick)
    page = await g.press(page, "Apply grants")
    assert g.has("im_steps", character_id=n, influence="Pipers", level=0)
    page = await g.press(await g.pick(page, "rover"), "Apply grants")
    page = await g.press(page, "Review")
    assert g.shows("no starting Influence") and g.shows("secret positive")
    page = await g.press(page, "Roll random talent", feed=(61,))
    await g.press(page, "Continue to editor")
    assert g.has("im_talents", character_id=n, entry="deep_pockets", source="random")


async def complete(g, leave=False):
    """Core pp. 81, 84, 88–90, 132. The starting load and advance use the invented catalogue."""
    first = await g.cmd("sheet", name="Dune", guided=True)
    n = g.number("Dune")
    page = await g.press(await g.press(first, "Roll", feed=(4, 4, 4)*9), "Keep · 31 XP")
    page = await g.press(page, "Roll · Core · 13 XP")
    page = await g.press(await g.pick(page, "Ti"), "Apply grants")
    page = await g.press(page, "Roll · Core · 43 XP")
    page = await g.press(await g.pick(page, "reed-cutter"), "Apply grants")
    kit = await g.press(await g.pick(page, "rover"), "Apply grants")
    assert g.has("im_weapons", character_id=n, entry="pinwheel", loaded=3, spares=1)
    assert not g.shows("see its card") and g.shows("Selecting buys")
    kit = await g.pick(kit, "e:gear:kettle:9:Dear")
    await g.pick(kit, "e:weapons:pinwheel:41:Dear")
    assert g.shows("already bought")
    await g.press(await g.press(await g.press(kit, "Review"), "~Edit Faction or duty"), "Redo")
    assert g.shows("starting money")
    kit = await g.cmd("sheet", sheet=n)
    for _ in range(2):
        kit = await g.pick(kit, "e:weapons:catapult:30:Plentiful")
    await g.pick(kit, "e:weapons:catapult:30:Plentiful")
    assert g.shows("Choose a cheaper item or redo Equipment.")
    assert g.shows("24") and g.has("im_sheets", character_id=n, solars=24)
    story = await g.press(kit, "Equipment ready")
    story = await g.pick(story, "2", feed=(95, 85, 3, 7))
    assert g.shows("Beryl / Beryl") and g.shows("1 entry")
    story = await g.pick(story, "9", feed=(1, 4, 3))
    assert g.shows("29")
    story = await g.fill(await g.press(story, "Name, goals and connections"), "Dusk", "Call", "Sing", "x"*180)
    await g.pick(story, "7")
    assert g.shows("make room")
    answers = await g.press(await g.cmd("sheet", sheet=n), "Accept step")
    # Opening each form redraws the menu. Pick again on the new edition.
    key = "Answer questions"
    older = await g.click(answers.get(key), key, "hero", ("q1", "q3"), gateway=True)
    chosen = await g.click(older.get(key), key, "hero", ("q0", "q2"), gateway=True)
    answers = await g.fill(chosen, "Rain", "Linnet")
    assert g.shows("2 entries")
    await g.fill(older, "Summer", "Pond")
    assert g.shows("Nothing was saved") and g.shows("Summer") and g.shows("Pond")
    end = await g.press(answers, "Accept step")
    end = await g.pick(end, "left")
    end = await g.press(end, "Roll Divination", feed=(50,))
    end = await g.restart(end, "Review")
    assert g.shows("Ochre")
    await g.dead(older, "form", "hero", True, fields={"#0": "Summer", "#1": "Pond"})
    assert g.shows("Nothing was saved") and g.shows("Summer") and g.shows("Pond")
    await g.dead(chosen, "form", "hero", True, fields={"#0": "Rain", "#1": "Linnet"})
    assert g.shows("already saved") and not g.shows("Nothing was saved")
    xp = await g.press(end, "Accept step")
    for invalid in ("Cups", "Drumming"):
        await g.fill(await g.press(xp, "Price advance"), invalid, "", "", "", "")
    await g.fill(await g.press(xp, "Price talent"), "Knot Reader", "", "")
    assert g.shows("requirements")
    await g.fill(await g.press(xp, "Price talent"), "Bright Threads", "", "")
    assert g.shows("GM decides") and g.shows("/xp manual")
    terms = await g.fill(await g.press(xp, "Price advance"), "Bl", "", "", "", "")
    assert g.shows("7 XP") and g.has("im_sheets", character_id=n, xp_spent=0)
    g.fixture("score", "Dusk", "Bl", 30)
    await g.press(terms, "Save")
    assert g.shows("price or purchase changed") and g.has("im_sheets", character_id=n, xp_spent=0)
    g.fixture("score", "Dusk", "Bl", 29)
    terms = await g.restart(terms, "Save")
    paid = await g.press(terms, "Save")
    assert not any(m.get("to") == "everyone" and m.get("post") for m in g.line["messages"]), str(g.line["messages"])[:400]
    await g.again("hero", same=True)
    assert g.has("im_sheets", character_id=n, xp_spent=7, xp_earned=87)
    await g.press(await g.press(await g.press(paid, "Review"), "~Edit Role"), "Redo")
    assert g.shows("Reverse Creation XP")
    paid = await g.cmd("sheet", sheet=n)
    paid = await g.press(await g.fill(await g.press(paid, "Price talent"), "Deep Pockets", "", ""), "Save")
    assert g.has("im_talents", character_id=n, entry="deep_pockets", source="xp")
    assert g.has("im_sheets", character_id=n, xp_spent=50)
    xp = await g.press(paid, "Redo")
    assert not any(m.get("to") == "everyone" and m.get("post") for m in g.line["messages"]), str(g.line["messages"])[:400]
    assert not g.has("im_talents", character_id=n, source="xp")
    assert g.has("im_characteristics", character_id=n, short_name="Bl", score=29)
    # Guide p. 66. A saved pair requiring manual settlement blocks direct Finish in either order.
    terms = await g.fill(await g.press(xp, "Price advance"), "Bl", "", "", "", "")
    paid = await g.press(terms, "Save")
    terms = await g.fill(await g.press(paid, "Price talent"), "Pebble", "", "")
    paid = await g.press(terms, "Save", feed=(12, 84))
    assert g.shows("Provisional totals") and paid.get("Price advance")[2].disabled
    pending = await g.press(paid, "XP ready")
    assert pending.get("Finish")[2].disabled and pending.get("Continue to editor")[2].disabled
    xp = await g.press(await g.press(pending, "~Edit Creation XP"), "Redo")
    terms = await g.fill(await g.press(xp, "Price talent"), "Pebble", "", "")
    paid = await g.press(terms, "Save")
    assert not any(m.get("to") == "everyone" and m.get("post") for m in g.line["messages"])
    pending = await g.press(paid, "XP ready")
    assert pending.get("Finish")[2].disabled and not pending.get("Continue to editor")[2].disabled
    if leave:
        page = await g.press(pending, "Continue to editor")
        assert page.has("Edit") and g.has("im_creation", character_id=n, handed=1)
        assert g.has("im_sheets", character_id=n, finished=0)
        return
    xp = await g.press(await g.press(pending, "~Edit Creation XP"), "Redo")
    for field, spec in (("Bl", ""), ("Whistling", "Lilt")):
        terms = await g.fill(await g.press(xp, "Price advance"), field, spec, "", "", "")
        xp = await g.press(terms, "Save")
    ready = await g.press(xp, "XP ready")
    assert g.shows("**Questions** · 2 entries")
    assert g.shows("Maximum Wounds 11") and g.shows("Initiative 4") and g.shows("Critical allowance 3")
    await g.press(ready, "Finish", who="peer")
    assert g.has("im_sheets", character_id=n, finished=0)
    page = await g.press(ready, "Finish")
    await g.again("hero", same=True)
    assert page.has("Edit") and not page.has("Finish")
    assert g.has("im_sheets", character_id=n, xp_earned=87, xp_spent=16, fate_total=6,
                 dominant_hand="left", finished=1)
    assert g.has("im_details", character_id=n, field="q0", value="Rain")
    await g.cmd("test", sheet=n, subject="Spark", feed=(2, 8))


async def after_origin(g):
    page = await g.cmd("sheet", name="Bay", guided=True)
    page = await g.press(await g.press(page, "Roll", feed=(4, 4, 4)*9), "Keep · 31 XP")
    page = await g.press(page, "Roll · Core · 13 XP")
    return await g.press(await g.pick(page, "Ti"), "Apply grants")


async def role(g):
    page = await g.press(await after_origin(g), "Roll · Core · 43 XP")
    return await g.press(await g.pick(page, "reed-cutter"), "Apply grants")


async def equipment(g):
    return await g.press(await g.pick(await role(g), "rover"), "Apply grants")


async def return_gear(g):
    page = await g.pick(await equipment(g), "e:gear:kettle:9:Dear")
    return await g.press(await g.press(await g.press(page, "Review"), "~Edit Faction or duty"), "Redo")


async def gear(g):
    prompt = await return_gear(g)
    assert g.shows("9") and g.shows("starting money")
    await g.restart(prompt, "Confirm")
    n = g.number("Bay")
    assert g.has("im_sheets", character_id=n, solars=0) and not g.has("im_purchases", character_id=n)
    assert not g.has("im_gear", character_id=n, entry="kettle")


async def cascade_prompt(g):
    g.fixture("creation_options", "held")
    page = await equipment(g)
    panel = await g.press(await g.press(page, "Review"), "~Edit Faction or duty")
    assert panel.get("Reset picks")[2].style.name == "secondary"
    prompt = await g.press(panel, "Reset picks")
    assert prompt.get("Confirm")[2].style.name == "danger"
    return prompt


async def cascade(g):
    prompt = await cascade_prompt(g)
    assert g.shows("Role") and g.shows("Bright Threads") and g.shows("Gloves")
    await g.restart(prompt, "Confirm")
    n = g.number("Bay")
    assert g.has("im_steps", character_id=n, step="role", complete=0)
    assert not g.has("im_picks", character_id=n, step="role")
    g.fixture("creation_options", "restore")
    await g.cmd("sheet", sheet=n)


async def price(g):
    page = await g.press(await equipment(g), "Equipment ready")
    for _ in range(2):
        page = await g.press(page, "Accept step")
    page = await g.press(await g.pick(page, "left"), "Accept step")
    return await g.fill(await g.press(page, "Price talent"), "Deep Pockets", "", "")


async def pending_price(g):
    page = await price(g)
    page = await g.press(await g.press(page, "Review"), "~Edit Origin")
    prompt = await g.press(page, "Redo")
    assert g.shows("Deep Pockets")
    await g.press(prompt, "Confirm")
    assert not g.has("im_details", character_id=g.number("Bay"), section="preview")


async def return_xp(g):
    page = await g.press(await price(g), "Save")
    panel = await g.press(await g.press(page, "Review"), "~Edit Origin")
    assert panel.get("Redo")[2].style.name == "secondary"
    return await g.press(panel, "Redo")


async def paid(g):
    prompt = await return_xp(g)
    assert g.shows("Deep Pockets") and g.shows("43 XP") and prompt.get("Confirm")[2].style.name == "danger"
    await g.restart(prompt, "Confirm")
    n = g.number("Bay")
    assert not g.has("im_talents", character_id=n, source="xp")
    assert g.has("im_sheets", character_id=n, xp_earned=0, xp_spent=0)
    assert g.db.execute("SELECT sum(amount) FROM im_xp_log WHERE character_id=?", (n,)).fetchone()[0] == 0
    assert g.has("im_creation_rolls", character_id=n, step="origin")


async def pool(g):
    first = await g.cmd("sheet", name="Ray", guided=True)
    return await g.fill(await g.press(first, "Point buy · 0 XP"), "1 1 1 1 1 1 1 1 1")


async def training_prompt(g):
    page = await g.press(await pool(g), "Confirm")
    assert g.has("im_characteristics", character_id=g.number("Ray"), score=18)
    page = await g.press(await g.pick(page, "hilltop"), "Apply grants")
    page = await g.pick(await g.pick(page, "pipers"), "box")
    for value in ("Kiting", "Kiting", "Kiting", "Kiting", "canvas"):
        page = await g.pick(page, value)
    page = await g.fill(await g.press(page, "Add details"), "Blue Weft")
    page = await g.pick(await g.pick(page, "Tin cup"), "Silk cord")
    page = await g.fill(await g.press(page, "Add details"), "Lane, Hill")
    return await g.press(page, "Apply grants")


async def limits(g):
    from engine.table.exceptions_log import latest
    page = await g.restart(await training_prompt(g), "Confirm")
    n = g.number("Ray")
    assert g.has("im_skills", character_id=n, name="Kiting", advances=4)
    assert "Kiting" in latest(g.db, n)[1]
    panel = await g.press(await g.press(page, "Review"), "~Edit Faction or duty")
    again = await g.press(panel, "Reset picks")
    await g.press(await g.pick(again, "reed-cutter"), "Apply grants")
    assert g.has("im_steps", character_id=n, step="faction", complete=1)
    assert "Point buy" in latest(g.db, n)[1] and "Kiting" not in latest(g.db, n)[1]


async def exclusions(g):
    await g.pick(await role(g), "weaver")
    assert g.shows("rules out") and not g.has("im_steps", character_id=g.number("Bay"), step="role")


async def access_prompt(g):
    g.fixture("creation_options", "access")
    page = await g.pick(await role(g), "caller")
    for value in ("Whistling", "Whistling", "deep_pockets", "Piping:Tune"):
        page = await g.pick(page, value)
    page = await g.fill(await g.press(page, "Add details"), "Sky")
    assert not page.has("Confirm")
    page = await g.pick(page, "Kiting:Tails")
    return await g.press(page, "Apply grants")


async def access(g):
    prompt = await access_prompt(g)
    assert g.shows("Sky") and not g.shows("Tails")
    from engine.table.exceptions_log import latest
    page = await g.restart(prompt, "Confirm")
    assert g.db.execute("SELECT count(*) FROM events WHERE kind='outside'").fetchone()[0] == 1
    assert g.has("im_specialisations", character_id=g.number("Bay"), subject="Sky")
    assert g.has("im_details", character_id=g.number("Bay"), section="access.role", field="piping:tune:sky")
    assert "Sky" in latest(g.db, g.number("Bay"))[1]
    panel = await g.press(await g.press(page, "Review"), "~Edit Role")
    again = await g.press(panel, "Redo")
    await g.press(await g.pick(again, "rover"), "Apply grants")
    assert g.has("im_steps", character_id=g.number("Bay"), step="role", complete=1)
    assert not latest(g.db, g.number("Bay"))
    g.fixture("creation_options", "restore")
    await g.cmd("sheet", sheet=g.number("Bay"))


async def limited_prompt(g):
    page = await g.pick(await equipment(g), "e:gear:kettle:9:Dear")
    return await g.pick(page, "e:weapons:pinwheel:41:Dear")


async def limited(g):
    await g.restart(await limited_prompt(g), "Confirm")
    assert g.has("im_sheets", character_id=g.number("Bay"), solars=43)


async def score(g, value="65"):
    page = await g.press(await g.cmd("sheet", sheet=g.number("Amber")), "Edit")
    return await g.fill(await g.press(page, "Characteristics"), f"Spark: {value}")


async def high_pdf(g):
    from imbot.content import content
    from im_sheet_form import blank
    g.fixture("character_form", "restart")
    data = blank(content().sheet_forms["character"], {"name": "Elm", "start:Sp": "65"})
    return await g.cmd("pdf import", file=g.r.Attachment("parcel", data))


async def gm(g):
    from cases.im_campaign import seated
    await seated(g)
    await g.press(await score(g), "Confirm")
    return await g.cmd("gm sheet", who="third", sheet=g.number("Amber"))


async def copy_flag(g):
    from cases._warnings import copied
    await g.press(await score(g), "Confirm")
    await copied(g, g.number("Amber"))


async def replace_pool(g):
    """A pre-upgrade Redo reopens the panel. Only the fresh button may replace the grant."""
    from cases._warnings import copied
    from engine.table.exceptions_log import latest

    page = await g.press(await pool(g), "Confirm")
    n = g.number("Ray")
    assert "Point buy" in latest(g.db, n)[1]
    old = await g.press(await g.press(page, "Review"), "~Edit Characteristics")
    panel = await g.restart(old, "Redo", legacy="old_redo")
    assert g.shows("Screen reopened") and g.shows("wasn’t applied") and panel.has("Redo")
    assert g.has("im_steps", character_id=n, step="scores", method="buy")
    clone = await copied(g, n)
    first = await g.press(panel, "Redo")
    assert not latest(g.db, n) and latest(g.db, clone)
    rolled = await g.press(first, "Roll", feed=(2, 4, 6)*9)
    await g.press(rolled, "Keep · 31 XP")
    assert g.has("im_steps", character_id=n, step="scores", method="keep", complete=1)
    assert not latest(g.db, n) and latest(g.db, clone)
    await g.cmd("sheet", sheet=n, name="Clean Copy")
    assert not latest(g.db, g.number("Clean Copy"))
    await g.restart(old, "Redo", legacy="old_redo")
    assert g.shows("This draft changed") and g.has("im_steps", character_id=n, method="keep")


async def raised(g):
    page = await g.cmd("sheet", name="Light", guided=True)
    prompt = await g.fill(await g.press(page, "Point buy · 0 XP"), score_lines(43, 7))
    page = await g.press(prompt, "Confirm")
    origin = await g.pick(page, "reed-bank")
    prompt = await g.press(await g.pick(origin, "Ti"), "Apply grants")
    assert g.shows("64") and g.shows("60")
    await g.press(prompt, "Confirm")
    assert g.has("im_characteristics", character_id=g.number("Light"), score=64)


async def boxes(g):
    page = await g.cmd("sheet", name="Wave", guided=True)
    a, b = [await g.press(page, "Point buy · 0 XP") for _ in range(2)]
    high = score_lines(8, 7).replace("Ti: 7", "Tide: 95")
    blocked = await g.fill(a, high)
    assert blocked.has("Edit again") and g.shows("Line 2") and g.shows("Tide: 95")
    retry = await g.press(blocked, "Edit again")
    assert retry.form()[0].parts[0][1].default == high
    warning = await g.fill(retry, score_lines(8, 7).replace("Spark: 8\nTi: 7", "Ti: 7\nSpark: 8"))
    assert g.shows("Tide 7, Spark 8") and warning.get("Confirm")[2].style.value == 3, g.line["messages"]
    rolled = await g.press(page, "Roll", feed=(2, 4, 6)*9)
    await g.press(blocked, "Edit again")
    assert g.shows("Nothing was saved") and g.shows("Tide: 95")
    await g.fill(b, score_lines(7, 7))
    assert g.shows("Nothing was saved") and g.shows("Spark: 7")
    arrange, unused = [await g.press(rolled, "Arrange · 14 XP") for _ in range(2)]
    blocked = await g.fill(arrange, score_lines(28, 29))
    assert g.shows("Line 1") and g.shows("Spark: 28")
    good = await g.press(blocked, "Edit again")
    await g.fill(good, score_lines(29, 29))
    await g.fill(good, "?")
    assert g.shows("already saved")
    await g.restart(good, "form", fields={"#0": score_lines(29, 29)})
    assert g.shows("already saved") and not g.shows("Nothing was saved"), g.line["messages"]
    await g.restart(unused, "form", fields={"#0": "Spark: 28"})
    assert g.shows("Nothing was saved") and g.shows("Spark: 28")


def register(add):
    add("boxes", boxes)
    from cases._warnings import attempts
    add("manual_editor", complete, True)
    for case in (replace_pool, raised, copy_flag, pending_price, gear, paid, cascade, exclusions, limits, limited, access):
        add(case.__name__, case)
    attempts(add, "reviewed", gm, "Mark exception reviewed", owner="third")
    for reach in (pool, score, high_pdf, return_xp, return_gear, limited_prompt, access_prompt, cascade_prompt, training_prompt):
        attempts(add, reach.__name__, reach, "Confirm", "Cancel")
    add("finish", complete)
    add("guide", guide)
    add("whole", build)
    add("refusals", refused)
