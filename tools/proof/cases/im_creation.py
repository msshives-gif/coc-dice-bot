"""Guided and ordinary entry alongside one another."""


async def build(g):
    """All the way from a public throw to a still-unfinished sheet (core pp. 50, 55, 74, 90)."""
    first = await g.cmd("sheet", name="Ripple", guided=True)
    n = g.number("Ripple")
    await g.cmd("sheet", guided=True)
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
    review = await g.press(chosen, "Apply grants")
    assert g.shows("114 XP")
    # A correction to the first award leaves the later three intact (core pp. 50, 52, 55, 74).
    await g.cmd("test", sheet=n, subject="Spark", feed=(3, 2))
    assert g.shows("Continue to editor")
    scores = await g.press(await g.press(review, "Edit Characteristics"), "Redo")
    review = await g.fill(await g.press(scores, "Arrange · 14 XP"), "29 29 29 29 29 29 29 29 29")
    assert g.shows("97 XP") and g.shows("Review")
    stage = await g.press(await g.press(review, "Edit Faction or duty"), "Reset picks")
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
    page = await g.fill(await g.press(page, "Point buy · 0 XP"), "7 7 7 7 7 7 7 7 7")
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
    assert g.shows("no starting Influence")
    page = await g.press(page, "Roll random talent", feed=(61,))
    await g.press(page, "Continue to editor")
    assert g.has("im_talents", character_id=n, entry="deep_pockets", source="random")


def register(add):
    add("guide", guide)
    add("whole", build)
    add("refusals", refused)
