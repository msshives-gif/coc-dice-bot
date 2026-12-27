"""Reopen the decisions, sheet rows and paid questions of the Corruption track."""
from cases.im_controls import button, form, press_then
from cases.im_corruption import APPLY, gain


ROWS = "Mutations & Malignancies"
PRIVATE = "Private details"
BURN = "Burn Fate instead"


def fresh(g):
    return g.sheet("Second" if g.has("characters", name="First") else "First", Sp=44, Bl=22, Fl=25)


async def exposure(g):
    return await g.cmd("wound corruption", sheet=fresh(g), amount=6)


async def due(g):
    return await gain(g, fresh(g), 8)


async def reopen(g):
    n = fresh(g)
    await g.cmd("wound corruption", sheet=n, amount=6)
    return await g.wounds_page(n)


async def rolled(g):
    return await g.press(await exposure(g), "Resist · Kiting", feed=(7, 2))


async def resume(g):
    n = fresh(g)
    offer = await g.cmd("wound corruption", sheet=n, amount=6)
    await g.press(offer, "Resist · Kiting", feed=(7, 2))
    return await g.cmd("wound corruption", sheet=n)


async def page(g):
    return await g.wounds_page(fresh(g))


async def row(g):
    section = await g.section(fresh(g), ROWS)
    return await g.fill(await g.press(section, "Add by hand"), "Mutation", "Green", "Footprints")


async def with_talent(g, talent, feed=()):
    n = fresh(g)
    page = await g.section(n, "Talents")
    await g.fill(await g.press(page, "Add by name"), talent, "", "", "", "gm", feed=feed)
    return n


async def held(g):
    n = await with_talent(g, "Pollen")
    # A saved check from before the installation recognised the protection.
    g.fixture("charts", False)
    await gain(g, n, 7)
    g.fixture("charts", True)
    await g.wounds_page(n)
    assert g.shows("Pollen · Skip the threshold test.") and g.shows("Cancel threshold check")
    assert g.has("im_corruption", character_id=n, total=7, due=1)
    draw = await g.press(await g.cmd("wound corruption", sheet=n), "Failed by hand")
    return await g.press(draw, "Resolved by hand")


async def alternative(g):
    n = await with_talent(g, "Pebble", (12, 24))
    draw = await g.press(await gain(g, n, 9), "Failed by hand")
    return await g.press(draw, PRIVATE)


async def reminder(g):
    n = await with_talent(g, "Lantern Keeper")
    post = await g.cmd("wound corruption", sheet=n, amount=6)
    await g.press(post, "Resist · Kiting", feed=(8, 1))
    return await g.cmd("rolls", number=g.last("tests", "test_id"))


def register(add):
    section = press_then(page, ROWS)
    private = press_then(exposure, PRIVATE)
    draw = press_then(due, "Failed by hand")
    keep = press_then(draw, "Roll for a result", feed=(6, 74))
    burn = press_then(keep, PRIVATE)
    for i, skill in enumerate(("Kiting", "Whistling", "Whistling (Lilt)")):
        resist = "Resist · " + skill
        add(f"resist{i}", button(exposure, resist, feed=(7, 2)))
        add(f"options{i}", button(private, "Test options · " + resist))
        add(f"form{i}", form(private, "Test options · " + resist, ("", "", "", "", ""), feed=(7, 2)))
        if i < 2:
            add(f"test{i}", button(due, "Test · " + skill, feed=(7, 2)))
    add("manual", form(section, "Add by hand", ("Mutation", "Green", "Footprints")))
    add("roll", button(draw, "Roll for a result", feed=(6, 74)))
    add("pair", button(alternative, "Roll alternative", feed=(96, 83)))
    for group, reach, labels in (
        ("page", page, (ROWS,)), ("section", section, ("Add by hand", "View sheet")),
        ("row", row, ("Edit", "Remove")), ("remove", press_then(row, "Remove"), ("Confirm", "Cancel")),
        ("offer", exposure, ("Cancel exposure", "Take full", PRIVATE)),
        ("post", reopen, ("Post Corruption choices",)),
        ("due", due, ("Passed by hand", "Failed by hand", "Cancel threshold check")),
        ("throw", rolled, (APPLY, "Cancel this test")), ("resume", resume, (APPLY, "Cancel this test")),
        ("draw", draw, ("Resolved by hand",)), ("keep", keep, ("Keep result",)),
        ("held", held, ("Loss stands", "No loss")), ("burn", burn, (BURN,)),
        ("pay", press_then(burn, BURN), ("Confirm", "Cancel")),
        ("reminder", reminder, ("+6 SL · Lantern Keeper",)),
    ):
        for i, label in enumerate(labels):
            add(f"{group}.{i}", button(reach, label))
