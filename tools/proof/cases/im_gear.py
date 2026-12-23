"""Weapons, armour and gear, from tests/im_gear.py, each of its scenarios through the screens a person uses: the
sheet's pages, the section's buttons, the picker's menus. Hazel has tests/im_wounds.py's scores (limit 9, p. 122).
Its specialisations scenario is im_sheets.specialisations."""


async def section(g, n, title):
    return await g.section(n, title)


async def take(g, n, title, entry):
    card = await g.pick(await g.press(await section(g, n, title), "From the list"), "e:" + entry)
    return card, await g.press(card, "Take")


async def form(g, view, label, *values):
    return await g.fill(await g.press(view, label), *values)


async def chosen(g, view, row):
    return await g.press(view, g.r.MENU, value=row)


async def weapons(g):
    """From the list, ammunition, reload, a table roll, typed by hand, fittings (pp. 126, 132-138; W31, W32, W36)."""
    n = g.sheet()
    listing = await g.press(await section(g, n, "Weapons"), "From the list")
    await g.pick(listing, "c:Paper")
    card = await g.pick(listing, "e:pinwheel")
    await g.cmd("condition add", sheet=n, name="Puzzled")      # a write between the card and Take
    await g.press(card, "Take")                                 # the card showed an older sheet: nothing added
    _, taken = await take(g, n, "Weapons", "pinwheel")
    w = g.last("im_weapons", "weapon_id", character_id=n)
    loaded = await form(g, taken, "Ammunition", "3", "3", "1", "Glitter Pellets", "1")
    await g.cmd("reload", sheet=n, weapon=w)                    # already full
    g.fixture("weapon", "Hazel", "pinwheel", loaded=0)
    await g.cmd("reload", sheet=n, weapon=w)
    g.fixture("weapon", "Hazel", "pinwheel", loaded=0, spares=2, modifications="spare-spring")
    await g.cmd("reload", sheet=n, weapon=w)                    # two spares, filling it takes three
    g.fixture("weapon", "Hazel", "pinwheel", spares=3)
    await g.cmd("reload", sheet=n, weapon=w)
    g.fixture("weapon", "Hazel", "pinwheel", modifications="", loaded=2)
    await g.autocomplete("reload", "weapon", "pin", sheet=n)
    off = await g.press(await chosen(g, loaded, w), "Switch off")
    rolled = await g.press(off, "Roll Confetti", feed=(6,))
    await g.press(off, "Roll Confetti", feed=(6,))             # the copy before the roll: rolled once only
    cleared = await g.press(rolled, "Clear the roll")
    for typed in (("Umbrella", "", "Kiting(", "2", ""), ("Umbrella", "", "Kiting", "3+", "")):
        await form(g, cleared, "Type a weapon", *typed)
    added = await form(g, cleared, "Type a weapon", "Umbrella", "", "kiting (tails)", "2+Ti", "")
    await form(g, added, "Traits and fittings", "Wobbly", "", "", "0", "")
    await form(g, added, "Traits and fittings", "", "", "Brass Funnel", "0", "")
    await form(g, added, "Traits and fittings", "", "Feathered, feathered", "", "0", "")
    fitted = await form(g, added, "Traits and fittings", "fizz (2), sticky", "gilded, Gilded", "Hat Pin", "0", "")
    await form(g, fitted, "Ammunition", "", "5", "0", "", "1")
    await form(g, fitted, "Ammunition", "0", "", "0", "", "1")
    ranged = await form(g, fitted, "Edit", "Umbrella", "", "kiting (tails)", "2+Ti", "Garden")
    half = await form(g, ranged, "Ammunition", "4", "", "0", "Glitter Pellets", "1")
    await form(g, half, "Ammunition", "", "2", "0", "Glitter Pellets", "1")
    _, kazoo = await take(g, n, "Weapons", "kazoo")
    await g.press(kazoo, "Roll Fizzles", feed=(3,))
    if not kazoo.get("Mark recharged")[2].disabled:                  # a full weapon has nothing to recharge: greyed
        raise ValueError("Mark recharged pressable on a full kazoo")
    g.fixture("weapon", "Hazel", "kazoo", loaded=0)                   # spent: Mark recharged fills it
    await g.press(await chosen(g, await section(g, n, "Weapons"), g.last("im_weapons", "weapon_id", character_id=n,
                                                                        entry="kazoo")), "Mark recharged")
    _, sling = await take(g, n, "Weapons", "catapult")
    await form(g, sling, "Ammunition", "2", "2", "0", "Sodda Bottle", "1")
    await form(g, sling, "Ammunition", "2", "2", "0", "Soda Bottle", "1")
    await restarted(g, n, w, loaded)


async def restarted(g, n, w, loaded):
    """The Weapons section and the picker after a restart: navigation comes back, writes do not."""
    g.fixture("weapon", "Hazel", "pinwheel", loaded=1)                 # a shot: Reload is pressable on this copy
    selected = await chosen(g, loaded, w)
    listing = await g.press(selected, "From the list")
    card = await g.pick(listing, "e:rolled-newspaper")
    await g.restart()
    await g.dead(selected, "Reload", "hero", True)
    await g.dead(card, "Take", "hero", True)
    await g.dead(listing, "Weapons", "hero", True, value="e:soda-bottle")


async def load(g):
    """The load's conditions (p. 122, W43): held by the load, never inferred from a source; the table sees them."""
    n = g.sheet()
    _, kettles = await take(g, n, "Gear", "kettle")
    k = g.last("im_gear", "gear_id", character_id=n)

    async def kettle(view, count):
        return await form(g, await chosen(g, view, k), "Edit", "Kettle", count, "4", "")

    over = await kettle(kettles, "3")
    await kettle(over, "5")
    await g.cmd("condition add", sheet=n, name="Damp")
    await g.press(await g.section(n, "Conditions", g.condition(n, "Inky")), "Remove")   # held by the load
    await g.page(n, "Gear")
    _, bags = await take(g, n, "Gear", "satchel")
    _, bags = await take(g, n, "Gear", "satchel")              # only one worn bag counts (W44)
    await kettle(bags, "2")
    await g.cmd("condition add", sheet=n, name="Inky")
    menu = await g.press(await g.cmd("sheet", sheet=n), "Edit")
    for values in (("", "2", "", "43", "61"), ("", "", "", "43", "61"), ("", "52", "", "43", "61")):
        await form(g, menu, "Characteristics 1 · Spark", *values)
    await form(g, bags, "Solars and sundries", "40", "0")


async def armour(g):
    """Armour by location (p. 125, W15); a powered suit's Strength (p. 140); one force field (p. 142)."""
    n = g.sheet()
    for entry in ("tea-cosy", "woolly-hat", "boiler-suit", "tray", "soap-bubble"):
        _, view = await take(g, n, "Armour", entry)
    await g.page(n, "Armour")
    await g.page(n, "Gear")
    suit = g.last("im_armour", "armour_id", character_id=n, entry="boiler-suit")
    off = await g.press(await chosen(g, view, suit), "Switch off")
    cosy = g.last("im_armour", "armour_id", character_id=n, entry="tea-cosy")
    await form(g, await chosen(g, off, cosy), "Fittings and damage", "", "", "1d4 / 3", "")
    glow = await form(g, off, "Type armour", "Glow", "", "", "0", "")
    lit = await form(g, await chosen(g, glow, g.last("im_armour", "armour_id", character_id=n)),
                     "Fittings and damage", "", "", "1d4 / 3", "")
    hat = g.last("im_armour", "armour_id", character_id=n, entry="woolly-hat")
    await form(g, await chosen(g, lit, hat), "Fittings and damage", "Creaky", "Banner 1", "", "")
    await g.page(n, "Armour")
    await g.cmd("sheet", sheet=n, name="Hazel’s twin")
    await g.page(g.number("Hazel’s twin"), "Armour")
    prompt = await g.press(await g.cmd("sheet", sheet=g.number("Hazel’s twin")), "Delete")
    await g.press(prompt, "Confirm")


def register(add):
    for name, fn in (("weapons", weapons), ("load", load), ("armour", armour)):
        add(name, fn)
