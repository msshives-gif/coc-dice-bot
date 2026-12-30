"""Corruption on a sheet, using only the invented installation."""
from cases._made import notified
from cases.im_campaign import GM, player, seated
from cases.im_experience import award, buy, quote
from cases.im_talents import take
from cases.im_tests import ADD, REROLL

APPLY = "Apply Corruption"


async def gain(g, sheet, amount, who="hero", test="Take full", feed=()):
    offer = await g.cmd("wound corruption" if who == "hero" else "cast corruption",
                        sheet=sheet, amount=amount, who=who)
    result = await g.press(offer, test, who=who, feed=feed)
    return await g.press(result, APPLY, who=who) if test != "Take full" else result


async def player_track(g):
    n = g.sheet(Sp=44, Bl=24, Fl=26)
    offer = await g.cmd("wound corruption", sheet=n, amount=7)
    await g.press(offer, "Take full", who="peer")
    assert g.shows("Only the sheet owner")
    post = await g.press(offer, "Resist · Whistling", feed=(1, 2))
    assert g.has("im_corruption", character_id=n, total=0)
    await g.press(post, APPLY, who="peer")
    assert g.shows("Only the sheet owner")
    await g.press(post, APPLY)
    assert g.shows("+3 SL") and g.has("im_corruption", character_id=n, total=4, due=0)
    await g.press(offer, "Take full")
    assert g.shows("choice has changed")
    await gain(g, n, 1)
    assert g.has("im_corruption", character_id=n, total=5, due=1)
    await g.restart()
    due = await g.press(await g.wounds_page(n), "Post Corruption choices")
    await g.press(await g.press(due, "Test · Whistling", feed=(1, 1)), APPLY)
    assert g.has("im_corruption", character_id=n, total=5, due=0)
    due = await gain(g, n, 3)
    draw = await g.press(await g.press(due, "Test · Kiting", feed=(8, 1)), APPLY)
    assert g.shows("-4 SL") and g.has("im_corruption", character_id=n, total=6, due=0)
    rolled = await g.press(draw, "Roll for a result", feed=(4, 25))
    await g.press(rolled, "Keep result")
    assert g.has("im_afflictions", character_id=n, name="Grass")
    await g.cmd("test", subject="Spark", sheet=n, feed=(2, 3))
    assert not g.shows("Grass")
    await g.cmd("rolls", number=g.last("tests", "test_id"))
    assert g.shows("Apply by hand · Grass")
    await g.cmd("wound corruption", sheet=n, amount=-8)
    assert g.has("im_corruption", character_id=n, total=0)


async def gm_track(g):
    n = g.sheet(Sp=44, Bl=19, Fl=18)
    await g.cmd("campaign create", name="Lantern", who=GM)
    await g.cmd("gm invite", player=player(g), who=GM)
    await g.cmd("campaign join", sheet=str(n))
    await gain(g, n, 3, GM, "Resist · Whistling", (1, 2))
    assert g.has("im_corruption", character_id=n, total=0)
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])
    due = await gain(g, n, 7, GM)
    notified(g, "hero")
    post = await g.press(due, "Test · Whistling", who=GM, feed=(7, 6))
    notified(g, "hero")
    draw = await g.press(post, APPLY, who=GM)
    rolled = await g.press(draw, "Roll for a result", who=GM, feed=(5, 8))
    assert not g.has("im_afflictions", character_id=n)
    await g.press(rolled, "Keep result", who=GM)
    assert g.has("im_afflictions", character_id=n, name="Fog")
    await g.cmd("sheet", sheet=n)
    assert g.shows("Fog")
    due = await gain(g, n, 1, GM)
    draw = await g.press(due, "Failed by hand", who=GM)
    rolled = await g.press(draw, "Roll for a result", who=GM, feed=(3, 11, 54))
    assert g.shows("already held")
    await g.press(rolled, "Keep result", who=GM)
    assert g.shows("GM takes the helm")
    g.at(939)
    await g.cmd("cast corruption", sheet=n, amount=-2, who=GM)
    assert g.line["messages"][-1]["private"]
    await g.cmd("sheet", sheet=n)
    assert g.shows("Lost 2 Corruption")


async def edit(g):
    n = g.sheet(Bl=13)
    page = await g.section(n, "Mutations & Malignancies")
    form = await g.press(page, "Add by hand")
    row = await g.fill(form, "Mutation", "Green", "Leave footprints.")
    assert g.shows("At the Mutation limit")
    row = await g.fill(await g.press(row, "Edit"), "Malignancy", "Orange", "Collect seashells.")
    assert g.shows("Orange")
    await g.press(await g.press(row, "Remove"), "Confirm")
    assert not g.has("im_afflictions", character_id=n)


async def absent(g):
    n = g.sheet(Sp=44)
    g.fixture("charts", False)
    await gain(g, n, 12)
    assert g.shows("tables not installed") and g.has("im_corruption", character_id=n, total=12)
    await g.wounds_page(n)
    g.fixture("charts", True)
    await g.wounds_page(n)
    assert not g.has("im_afflictions", character_id=n)


async def talents(g):
    n = g.number("Amber")
    g.fixture("score", "Amber", "Fl", 25)
    g.fixture("score", "Amber", "Bl", 22)
    await take(g, "Blue String", "Harbour")
    assert g.has("im_corruption", character_id=n, total=5, due=1)
    await g.cmd("wound corruption", sheet=n, amount=-5)
    await take(g, "Pebble", feed=(22, 37))
    assert g.has("im_corruption", character_id=n, total=0, due=1)
    assert g.has("im_afflictions", character_id=n, name="Grass")
    assert g.has("im_afflictions", character_id=n, name="Fog")
    due = await gain(g, n, 7)
    draw = await g.press(due, "Failed by hand")
    rolled = await g.press(await g.press(draw, "Private details"), "Roll alternative", feed=(8, 96, 83))
    assert g.shows("already held") and not g.has("im_afflictions", character_id=n, name="Wave")
    await g.press(rolled, "Keep result")
    assert g.has("im_afflictions", character_id=n, name="Wave")
    assert g.has("im_afflictions", character_id=n, name="Dust")
    await g.cmd("sheet", sheet=n, name="Amber copy")
    other = g.number("Amber copy")
    assert g.has("im_afflictions", character_id=other, name="Wave")
    assert g.has("im_corruption", character_id=other, total=5, due=0)


async def burn(g):
    n = g.sheet(Sp=44)
    due = await gain(g, n, 12)
    draw = await g.press(due, "Failed by hand")
    rolled = await g.press(draw, "Roll for a result", feed=(6, 74))
    assert not rolled.has("Burn Fate instead")
    prompt = await g.press(await g.press(rolled, "Private details"), "Burn Fate instead")
    await g.press(prompt, "Confirm")
    assert g.has("im_corruption", character_id=n, total=12, due=0)
    assert g.has("im_sheets", character_id=n, fate_total=2)
    assert not g.has("im_afflictions", character_id=n)


async def grants(g):
    n = g.number("Amber")
    g.fixture("score", "Amber", "Fl", 25)
    g.fixture("score", "Amber", "Bl", 22)
    page = await g.section(n, "Mutations & Malignancies")
    await g.fill(await g.press(page, "Add by hand"), "Malignancy", "Rain", "")
    row = await take(g, "Blue String", "Harbour")
    assert g.has("im_corruption", character_id=n, total=8)
    await g.press(await g.press(row, "Remove"), "Confirm")
    assert g.has("im_corruption", character_id=n, total=0)
    await take(g, "Blue String", "Harbour")
    await g.cmd("wound corruption", sheet=n, amount=-8)
    row = await g.section(n, "Talents", g.last("im_talents", "talent_id"))
    await g.press(await g.press(row, "Remove"), "Confirm")
    await take(g, "Blue String", "Harbour")
    assert g.has("im_corruption", character_id=n, total=0, due=1)


async def legacy(g):
    n = g.number("Amber")
    sheet = await g.cmd("sheet", sheet=n)
    await g.fill(await g.press(await g.press(sheet, "Edit"), "Character details"), "Amber", "left", "Blue String", "")
    await take(g, "#1", "Harbour")
    assert g.has("im_corruption", character_id=n, total=0, due=0)
    await gain(g, n, 1)
    assert g.has("im_corruption", character_id=n, total=1)


async def recovery(g):
    n = g.sheet(Sp=44, Bl=22, Fl=9)
    await g.cmd("campaign create", name="Lantern", who=GM)
    await g.cmd("gm invite", player=player(g), who=GM)
    await g.cmd("campaign join", sheet=str(n))
    await g.cmd("cast corruption", sheet=n, kind="Malignancy", name="hAZe", who=GM)
    assert g.has("im_afflictions", character_id=n, name="Fog")
    row = g.last("im_afflictions", "affliction_id")
    await g.cmd("cast corruption", sheet=n, row=row, summary="Custom", who=GM)
    assert g.has("im_afflictions", character_id=n, summary="Custom")
    await g.cmd("cast corruption", sheet=n, row=row, remove=True, who=GM)
    assert not g.has("im_afflictions", character_id=n)
    await g.cmd("cast corruption", sheet=n, kind="Malignancy", name="Rain", who=GM)
    await g.cmd("cast corruption", sheet=n, correction=True, amount=8, who=GM)
    assert g.has("im_corruption", character_id=n, total=8, due=0) and g.shows("Corruption correction")
    await g.cmd("cast corruption", sheet=n, correction=True, amount=-3, who=GM)
    assert g.has("im_corruption", character_id=n, total=5, due=0)
    await gain(g, n, 2)
    page = await g.wounds_page(n)
    await g.cmd("condition add", sheet=n, name="Breezy")
    due = await g.press(page, "Post Corruption choices")
    draw = await g.press(due, "Failed by hand")
    assert g.shows("Lost 0 Corruption")
    await g.press(draw, "Roll for a result", feed=(3, 9))
    page = await g.section(n, "Mutations & Malignancies")
    await g.fill(await g.press(page, "Add by hand"), "Malignancy", "Haze", "My summary")
    assert g.shows("Finish the Corruption rolled result") and not g.has("im_afflictions", name="Fog")
    await g.restart()
    before = g.last("events", "event_id")
    rolled = await g.cmd("cast corruption", sheet=n, who=GM)
    assert before == g.last("events", "event_id")
    await g.press(rolled, "Keep result", who=GM)
    assert g.has("im_afflictions", name="Fog", summary="Remember the mist.")
    await g.cmd("cast corruption", sheet=n, amount=-1, who=GM)
    assert g.has("im_corruption", character_id=n, total=9)
    await g.cmd("cast corruption", sheet=n, modifier=2, who=GM)
    assert g.shows("modifier only")


async def protected(g):
    n = g.number("Amber")
    g.fixture("score", "Amber", "Fl", 25)
    g.fixture("score", "Amber", "Bl", 22)
    await take(g, "Pollen")
    result = await gain(g, n, 7)
    assert not result.has("Failed by hand") and not result.has("Test · Kiting")
    assert g.has("im_corruption", character_id=n, total=7, due=0, pending="{}")
    await g.restart()
    await g.wounds_page(n)
    assert g.shows("Pollen · Skip the threshold test") and not g.shows("Test again on the next gain")
    await gain(g, n, 7, test="Resist · Whistling", feed=(1, 2))
    assert g.has("im_corruption", character_id=n, total=11, due=0, pending="{}")
    assert not g.has("im_afflictions", character_id=n)


async def settle(g):
    n = g.sheet(Sp=44, Bl=22, Fl=25)
    offer = await g.cmd("wound corruption", sheet=n, amount=8)
    post = await g.press(offer, "Resist · Kiting", feed=(9, 9))
    assert g.shows("Automatic Fumble")
    rerolled = await g.press(post, REROLL, feed=(1, 2))
    await g.press(post, APPLY)
    assert g.has("im_corruption", character_id=n, total=0)
    bought = await g.press(rerolled, ADD)
    due = await g.press(bought, APPLY)
    assert g.has("im_corruption", character_id=n, total=4, due=0)
    await g.press(bought, ADD)
    assert g.has("im_sheets", character_id=n, fate_now=1)
    await g.press(bought, APPLY)
    assert g.has("im_corruption", character_id=n, total=4)
    due = await gain(g, n, 4)
    post = await g.press(due, "Test · Kiting", feed=(5, 4))
    await g.press(post, ADD)
    await g.restart()
    await g.press(await g.cmd("wound corruption", sheet=n), APPLY)
    assert g.has("im_corruption", character_id=n, total=8, due=0, pending="{}")


async def effects(g):
    n = g.sheet(Sp=44, Bl=22, Fl=25)
    await g.cmd("condition add", sheet=n, name="Breezy")
    offer = await g.cmd("wound corruption", sheet=n, amount=6)
    post = await g.press(offer, "Resist · Whistling", feed=(8, 1))
    await g.press(post, APPLY)
    assert g.has("im_corruption", character_id=n, total=3)
    offer = await g.cmd("wound corruption", sheet=n, amount=8)
    panel = await g.press(offer, "Private details")
    form = await g.press(panel, "Test options · Resist · Kiting")
    post = await g.fill(form, "1", "", "", "", "", feed=(7, 1))
    await g.press(post, "Cancel this test")
    await g.press(await g.cmd("wound corruption", sheet=n), "Cancel exposure")
    assert g.has("im_corruption", character_id=n, total=3, pending="{}")


async def exhausted(g):
    n = g.number("Amber")
    g.fixture("score", "Amber", "Fl", 25)
    g.fixture("score", "Amber", "Bl", 22)
    await take(g, "Pebble", feed=(22, 37))
    page = await g.section(n, "Mutations & Malignancies")
    await g.fill(await g.press(page, "Add by hand"), "Mutation", "Wave", "")
    draw = await g.press(await gain(g, n, 7), "Failed by hand")
    again = await g.press(await g.press(draw, "Private details"), "Roll alternative")
    rolled = await g.press(again, "Roll for a result", feed=(4, 25, 99))
    assert g.shows("already held")
    await g.press(rolled, "Keep result")
    assert g.has("im_afflictions", character_id=n, name="Glass")


async def earlier(g):
    n = g.number("Amber")
    g.fixture("score", "Amber", "Fl", 25)
    g.fixture("score", "Amber", "Bl", 22)
    g.fixture("charts", False)
    await take(g, "Pebble", feed=(10, 15))
    assert not g.has("im_afflictions", character_id=n)
    g.fixture("charts", True)
    await g.wounds_page(n)
    assert g.shows("Mutation count 1 / 2") and g.shows("Malignancy count 1 / 2")
    page = await g.section(n, "Mutations & Malignancies")
    await g.fill(await g.press(page, "Add by hand"), "Malignancy", "Haze", "")
    assert g.shows("Already on this sheet")
    draw = await g.press(await gain(g, n, 9), "Failed by hand")
    result = await g.press(draw, "Roll for a result", feed=(3, 9, 55))
    assert g.shows("already held")
    await g.press(result, "Keep result")
    assert g.has("im_afflictions", character_id=n, name="Dust")


async def modifiers(g):
    n = g.number("Amber")
    await take(g, "Blue String", "Harbour")
    await take(g, "Pebble", feed=(12, 24))
    await take(g, "Lantern Keeper", source="gm")
    offer = await g.cmd("wound corruption", sheet=n, amount=8)
    post = await g.press(offer, "Resist · Kiting", feed=(8, 1))
    assert not g.shows("Grass") and not g.shows("Lantern Keeper")
    roll = g.last("tests", "test_id")
    await g.cmd("rolls", number=roll, who="peer")
    assert not g.shows("Grass") and not g.shows("Lantern Keeper")
    private = await g.cmd("rolls", number=roll)
    assert g.shows("Grass") and g.shows("Lantern Keeper") and g.shows("Blue String")
    assert private.has("+6 SL · Lantern Keeper") and not private.has("+3 SL · Blue String · Harbour")
    await g.press(post, APPLY)
    assert g.has("im_corruption", character_id=n, total=7)


async def guarded(g):
    n = g.number("Amber")
    g.fixture("score", "Amber", "Bl", 22)
    g.fixture("score", "Amber", "Fl", 25)
    await award(g, 100)
    await buy(g, "blue_string", "Blue String", "Harbour")
    await g.press(await g.cmd("wound corruption", sheet=n), "Test · Kiting", feed=(9, 9))
    await g.press(await g.section(n, "XP log", 2), "Take back")
    assert g.shows("threshold test") and g.has("im_corruption", total=5, due=1)
    await quote(g, "Bl")
    assert g.shows("threshold test")
    await g.restart()
    draw = await g.press(await g.cmd("wound corruption", sheet=n), APPLY)
    await take(g, "Pollen")
    assert g.shows("Finish the Corruption table roll")
    result = await g.press(draw, "Roll for a result", feed=(4, 25))
    prompt = await g.press(await g.press(result, "Private details"), "Burn Fate instead")
    await g.press(await g.section(n, "XP log", 2), "Take back")
    assert g.shows("Finish the Corruption rolled result")
    await g.press(prompt, "Confirm")
    await g.press(await g.press(await g.section(n, "XP log", 2), "Take back"), "Confirm")
    assert g.has("im_corruption", total=0, due=0) and g.has("im_sheets", character_id=n, xp_spent=0)


async def cleared(g):
    n = g.sheet(Sp=44, Bl=22, Fl=25)
    test = await g.press(await gain(g, n, 5), "Test · Kiting", feed=(9, 9))
    # Simulate a change made outside the current writer, leaving an obsolete test link.
    g.fixture("score", "Hazel", "Bl", 32)
    await g.press(test, APPLY)
    assert g.shows("choice has changed") and g.has("im_corruption", total=5, pending="{}")
    resumed = await g.cmd("wound corruption", sheet=n)
    assert not resumed.has(APPLY)
    await g.press(resumed, "Cancel this test")
    assert g.has("im_corruption", total=5, due=1)


async def later_approval(g):
    n = g.number("Amber")
    await award(g, 129)
    await seated(g)
    await buy(g, "blue_string", "Blue String", "Harbour")
    await buy(g, "blue_string", "Blue String", "Garden", "Ferry")
    offer = await g.cmd("wound corruption", sheet=n, amount=2)
    await g.press(await g.cmd("gm talents", who=GM), "Approve", who=GM)
    assert g.shows("Finish the Corruption exposure") and g.has("im_sheets", character_id=n, xp_spent=43)
    await g.press(offer, "Cancel exposure")
    await g.press(await g.cmd("gm talents", who=GM), "Approve", who=GM)
    assert g.has("im_talents", option="Garden", subject="Ferry")


async def gm_cancel(g):
    n = g.sheet(Sp=44, Bl=22, Fl=25)
    await g.cmd("campaign create", name="Lantern", who=GM)
    await g.cmd("gm invite", player=player(g), who=GM)
    await g.cmd("campaign join", sheet=str(n))
    offer = await g.cmd("wound corruption", sheet=n, amount=8)
    await g.cmd("wound corruption", sheet=n, correction=True, amount=3)
    assert g.shows("Finish the Corruption exposure")
    await g.press(offer, "Resist · Kiting", feed=(5, 5))
    prompt = await g.cmd("cast corruption", sheet=n, correction=True, amount=3, who=GM)
    assert g.shows("Cancel the Corruption exposure test") and g.has("im_corruption", total=0)
    await g.press(prompt, "Cancel", who=GM)
    await g.restart()
    prompt = await g.cmd("cast corruption", sheet=n, correction=True, amount=3, who=GM)
    await g.press(prompt, "Confirm", who=GM)
    assert g.has("im_corruption", total=3, due=0, pending="{}")
    assert not (await g.cmd("rolls", number=g.last("tests", "test_id"))).has(APPLY)


async def taking_pair(g):
    n = g.number("Amber")
    g.fixture("score", "Amber", "Bl", 22)
    g.fixture("score", "Amber", "Fl", 25)
    await award(g, 100)
    await buy(g, "pebble", feed=(22, 37))
    await g.cmd("sheet", sheet=n, name="Twin")
    twin = g.number("Twin")
    await g.press(await g.press(await g.section(twin, "XP log", 2), "Take back"), "Confirm")
    assert not g.has("im_afflictions", character_id=twin)
    row = await g.section(n, "Mutations & Malignancies", g.last("im_afflictions", "affliction_id", character_id=n))
    await g.fill(await g.press(row, "Edit"), "Malignancy", "Fog", "Thick mist.")
    await g.press(await g.press(await g.section(n, "XP log", 2), "Take back"), "Confirm")
    assert g.shows("Kept edited row Fog") and g.shows("Removed Grass.")
    await take(g, "Pebble")
    assert g.has("im_afflictions", character_id=n, summary="Thick mist.")
    assert g.shows("Mutation count 1 / 2") and g.shows("Malignancy count 1 / 2")


async def changes(g):
    n = g.number("Amber")
    g.fixture("score", "Amber", "Bl", 29)
    g.fixture("score", "Amber", "Fl", 25)
    await award(g, 100)
    g.fixture("charts", False)
    page = await g.section(n, "Mutations & Malignancies")
    await g.fill(await g.press(page, "Add by hand"), "Malignancy", "Rain", "Wet.")
    g.fixture("charts", True)
    await gain(g, n, 2)
    assert g.has("im_corruption", total=5, due=1)
    await g.press(await quote(g, "Bl"), "Confirm")
    assert g.has("im_corruption", total=5, due=1)
    offer = await g.cmd("wound corruption", sheet=n, amount=1)
    await g.press(await g.section(n, "XP log", 2), "Take back")
    assert g.shows("Finish the Corruption exposure")
    await g.press(offer, "Cancel exposure")
    await g.press(await g.press(await g.section(n, "XP log", 2), "Take back"), "Confirm")
    assert g.has("im_corruption", total=5, due=1)


async def owed(g, route):
    n = g.number("Amber")
    g.fixture("score", "Amber", "Bl", 29)
    g.fixture("score", "Amber", "Fl", 25)
    await award(g, 100)
    if route == "score":
        await gain(g, n, 5)
        await g.press(await quote(g, "Bl"), "Confirm")
        await g.press(await g.press(await g.section(n, "XP log", 2), "Take back"), "Confirm")
    elif route == "refund":
        await buy(g, "blue_string", "Blue String", "Harbour")
        await g.press(await g.press(await g.section(n, "XP log", 2), "Take back"), "Confirm")
        await buy(g, "blue_string", "Blue String", "Harbour")
    else:
        row = await take(g, "Blue String", "Harbour")
        await g.press(await g.press(row, "Remove"), "Confirm")
        await take(g, "Blue String", "Harbour")
    post = await g.cmd("wound corruption", sheet=n)
    assert g.has("im_corruption", total=5, due=1) and post.has("Test · Kiting")


async def protection_removed(g):
    n = g.number("Amber")
    g.fixture("score", "Amber", "Bl", 22)
    g.fixture("score", "Amber", "Fl", 25)
    await gain(g, n, 6)
    await take(g, "Pollen")
    assert g.shows("Threshold check paused.") and g.has("im_corruption", total=6, due=0)
    await g.restart()
    row = await g.section(n, "Talents", g.last("im_talents", "talent_id", entry="pollen"))
    await g.press(await g.press(row, "Remove"), "Confirm")
    post = await g.cmd("wound corruption", sheet=n)
    assert post.has("Test · Kiting") and post.has("Cancel threshold check")
    await g.press(post, "Cancel threshold check")
    assert g.shows("Threshold check cancelled.")
    row = await take(g, "Pollen")
    await g.press(await g.press(row, "Remove"), "Confirm")
    assert g.has("im_corruption", total=6, due=0)


async def protected_gain(g):
    n = g.number("Amber")
    g.fixture("score", "Amber", "Bl", 22)
    g.fixture("score", "Amber", "Fl", 25)
    await seated(g)
    await gain(g, n, 6)
    await take(g, "Pollen")
    await g.cmd("wound corruption", sheet=n, amount=-5)
    await gain(g, n, 1)
    assert g.has("im_corruption", total=2)
    row = await g.section(n, "Talents", g.last("im_talents", "talent_id", entry="pollen"))
    await g.press(await g.press(row, "Remove"), "Confirm")
    await g.cmd("cast corruption", sheet=n, correction=True, amount=3, who=GM)
    post = await g.cmd("wound corruption", sheet=n)
    assert g.has("im_corruption", total=5, due=0) and not post.has("Test · Kiting"), g.line["messages"]


async def correction(g):
    n = g.number("Amber")
    g.fixture("score", "Amber", "Bl", 22)
    g.fixture("score", "Amber", "Fl", 25)
    await seated(g)
    await g.press(await gain(g, n, 5), "Test · Kiting", feed=(9, 9))
    prompt = await g.cmd("cast corruption", sheet=n, correction=True, amount=1, who=GM)
    assert g.shows("Cancel the Corruption threshold test")
    await g.press(prompt, "Confirm", who=GM)
    assert g.has("im_corruption", total=6, due=1)


async def busy_copy(g):
    n = g.sheet(Sp=44)
    draw = await g.press(await gain(g, n, 12), "Failed by hand")
    await g.press(draw, "Roll for a result", feed=(6, 74))
    await g.cmd("sheet", sheet=n, name="Twin")
    assert not g.has("characters", name="Twin") and g.shows("Finish the Corruption rolled result")


def register(add):
    for route in ("take", "refund", "score"):
        add("fix." + route, owed, route)
    add("fix.correction", correction)
    add("fix.protection", protection_removed)
    add("fix.protected_gain", protected_gain)
    add("fix.copy", busy_copy)
    for fn in (player_track, gm_track, edit, absent, burn, talents, grants, legacy, recovery, protected,
               settle, effects, exhausted, earlier, modifiers, guarded, gm_cancel, taking_pair, changes,
               cleared, later_approval):
        add(fn.__name__, fn)
