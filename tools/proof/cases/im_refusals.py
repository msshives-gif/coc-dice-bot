"""Refusals a player reaches with one command, one form or one late press (the Opus review's list, gaps/RESULTS.md
section 1). The game answers most with a text, not an exception, so the inventory lists their keys as refusals."""

FACES = (8, 6)


async def commands(g):
    """One command typed wrong each."""
    amber = g.number("Amber")
    await g.cmd("test", subject="Nonsense")                                         # roll_subject
    await g.cmd("test", subject="Tide")                                             # roll_blank
    await g.cmd("test", subject="Spark", sheet=amber, value=50)                     # roll_sheet_number
    await g.cmd("test", subject="S" * 81, value=50)                                 # roll_typed
    await g.cmd("test", subject="Spark", kind="attack")                             # roll_kind
    await g.cmd("test", subject="Spark", buy=1, no_spend=True)                      # option_conflict
    await g.cmd("test", subject="Spark", choose=5, buy=1)                           # option_conflict
    await g.cmd("test", subject="Bell", value=50, buy=1)                            # fate_sheet
    await g.cmd("fate other", use="Anthem", source="extra")                         # burn_extra
    await g.cmd("rolls", number=999)                                                # jr_missing
    await g.cmd("sheet", who="third")                                               # sheets_empty
    await g.cmd("wound damage", amount=0)                                           # wound_none
    await g.cmd("wound heal", amount=1)                                             # wound_none
    await g.cmd("condition remove", name="Inky")                                    # condition_missing
    await g.cmd("condition add", name="Puzzled")
    await g.cmd("condition add", name="Puzzled", step="Humming")                    # condition_same
    await g.cmd("condition add", name="Damp", source="s" * 201)                     # condition_text


async def pools(g):
    """With ordinary Fate spent and extra left: a buy, a burn and a use from the empty pool."""
    g.fixture("fate", "Amber", 3, 0, 1)
    await g.cmd("test", subject="Spark", buy=1)                                     # fate_extra_only
    await g.cmd("test", subject="Spark", choose=12)                                 # burn_extra
    await g.cmd("fate other", use="Chorus", source="now")                           # other_extra


async def unfinished(g):
    g.fixture("finished", "Amber", 0)
    await g.cmd("test", subject="Spark", sheet=g.number("Amber"))                   # roll_draft


async def ambiguous(g):
    """A specialisation named like a characteristic, twice, then the name rolled (sheet_unlisted, _duplicate, roll_ambiguous)."""
    n = g.number("Amber")
    page = await g.section(n, "Specialisations")
    added = await g.fill(await g.press(page, "Add a specialisation"), "Kiting", "Spark", "", "1")
    await g.fill(await g.press(added, "Add a specialisation"), "Kiting", "Spark", "", "1")
    await g.cmd("test", subject="Spark")


async def treatment(g):
    """A wound treated twice by number, and one that needs no treatment (critical_already_treated, _needs_none)."""
    n = g.sheet()
    await g.cmd("wound critical", sheet=n, location="Banner", add=5, feed=(4,))
    w = g.last("im_critical_wounds", "critical_id", character_id=n)
    await g.cmd("wound treat", sheet=n, critical=w)
    await g.cmd("wound treat", sheet=n, critical=w)
    await g.cmd("wound critical", sheet=n, location="Banner", add=8, feed=(4,))
    await g.cmd("wound treat", sheet=n, critical=g.last("im_critical_wounds", "critical_id", character_id=n))


async def forms(g):
    """One form typed wrong each, from Amber's editor and sections."""
    n = g.number("Amber")
    menu = await g.press(await g.cmd("sheet", sheet=n), "Edit")
    for label, values in (("Characteristics 1 · Spark", ("150", "", "", "", "")),
                          ("Characteristics 1 · Spark", ("abc", "", "", "", "")),
                          ("Advances 1 · Whistling", ("9", "", "", "", "")),
                          ("Fate", ("abc", "9", "6")),
                          ("Fate", ("9", "12", "6")),
                          ("Character details", ("Amber", "xx", "", "")),
                          ("Wounds", ("1000001",))):        # wounds_range_blank: Amber’s maximum is unknown, the cap 10**6
        await g.fill(await g.press(menu, label), *values)
    page = await g.section(n, "Specialisations")
    for values in (("Whistling", "Lilt", "", "9"), ("Kiting", "A:B", "", "1"), ("Piping", "Tune", "", "1")):
        await g.fill(await g.press(page, "Add a specialisation"), *values)
    for label, value in (("Set added SL", "abc"), ("Set added SL", "99"), ("Set added SL", "101"), ("Burn 1 Fate · choose 1–100", "0"),
                         ("Burn 1 Fate · choose 1–100", "150")):
        post = await g.cmd("test", subject="Spark", feed=FACES)                      # a fresh roll for each
        await g.fill(await g.press(post, label), value)


async def wound_forms(g):
    n = g.sheet()
    await g.cmd("condition add", sheet=n, name="Damp")
    await g.cmd("condition add", sheet=n, name="Inky")
    wounds = await g.section(n, "Critical Wounds")
    for values in (("Drum", "", "", ""), ("Drum", "abc", "", ""), ("Drum", "0", "", ""), ("Drum", "1", "maybe", "")):
        await g.fill(await g.press(wounds, "Add a Critical Wound"), *values)
    conditions = await g.section(n, "Conditions", g.condition(n, "Inky"))
    await g.fill(await g.press(conditions, "Edit"), "Damp", "", "", "")            # condition_duplicate
    await g.fill(await g.press(conditions, "Add a condition"), "Inkyy", "", "", "")  # condition_unknown
    await g.fill(await g.press(conditions, "Add a condition"), "Giddy", "", "s" * 201, "")


async def late(g):
    """Presses at the wrong time: a Confirm after its deadline, Cancel after Confirm, Finish after finishing."""
    prompt = await g.cmd("fate session", sheet=g.number("Amber"))
    g.later(1801)
    await g.press(prompt, "Confirm")                                                # action_expired
    page = await g.cmd("sheet", name="Hazel")
    finish = await g.press(page, "Finish")
    await g.press(finish, "Confirm")
    await g.press(finish, "Cancel")                                                 # action_already
    await g.press(page, "Finish")                                                   # sheet_ready
    answer = await g.cmd("test", subject="Spark", sheet=g.number("Amber"), opposed=True, feed=FACES)
    await g.fill(await g.press(answer, "Answer an opposed roll", who="third"), "Gong", "", who="third")  # jr_invalid
    await g.fill(await g.press(answer, "Answer an opposed roll", who="third"), "Gong", "abc", who="third")  # jr_integer


async def full(g):
    """A 101st sheet (sheets_full)."""
    for i in range(100):
        await g.cmd("sheet", name=f"B{i}", who="third")
    await g.cmd("sheet", name="B100", who="third")


async def gear_forms(g):
    """The gear forms typed wrong: a weapon's name, type, range, traits, qualities, fittings and rounds; armour's
    areas, damage and force field; a reload of a weapon with no magazine."""
    n = g.sheet()

    async def typed(view, label, *values):
        return await g.fill(await g.press(view, label), *values)
    weapons = await g.section(n, "Weapons")
    for values in (("", "", "kiting (tails)", "2", ""), ("U" * 71, "", "kiting (tails)", "2", ""),
                   ("Umbrella", "Banana", "kiting (tails)", "2", ""), ("Umbrella", "", "kiting (tails)", "2", "Moon")):
        await typed(weapons, "Type a weapon", *values)
    umbrella = await typed(weapons, "Type a weapon", "Umbrella", "", "kiting (tails)", "2", "")
    for values in (("sticky, sticky", "", "", "0", ""), ("", "Zzz", "", "0", ""), ("", "", "Zzz", "0", "")):
        await typed(umbrella, "Traits and fittings", *values)
    await g.cmd("reload", sheet=n, weapon=g.last("im_weapons", "weapon_id", character_id=n))     # no magazine
    await typed(umbrella, "Ammunition", "3", "5", "0", "", "1")                             # more rounds than it holds
    armour = await g.section(n, "Armour")
    await typed(armour, "Type armour", "Glow", "Moon", "", "0", "")                         # gear_areas
    glow = await typed(armour, "Type armour", "Glow", "", "", "0", "")
    for values in (("", "Banner x", "", ""), ("", "", "lots", "")):
        await typed(glow, "Fittings and damage", *values)


def register(add):
    for name, fn in (("commands", commands), ("pools", pools), ("unfinished", unfinished), ("ambiguous", ambiguous),
                     ("treatment", treatment), ("forms", forms), ("wound-forms", wound_forms), ("late", late),
                     ("full", full), ("gear-forms", gear_forms)):
        add(name, fn)
