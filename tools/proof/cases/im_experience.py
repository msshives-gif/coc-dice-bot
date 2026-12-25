"""Experience on a private sheet. A price is a question, even on a draft."""


async def award(g, amount, **args):
    return await g.press(await g.cmd("xp award", amount=amount, **args), "Confirm")


async def quote(g, *values):
    return await g.fill(await g.cmd("xp spend"), *values)


async def use(g):
    """Spend the exact balance, replay the saved answer, take the purchase back after a restart."""
    await award(g, 17, reason="Relay", sheet=g.number("Amber"))
    prompt = await g.fill(await g.cmd("xp spend", sheet=g.number("Amber")), "Sp")
    assert g.shows("**17 XP**") and g.shows("44 → 45")
    assert g.has("im_sheets", xp_spent=0, xp_earned=17)
    bought = await g.press(prompt, "Confirm")
    await g.again("hero", same=True)
    await g.press(prompt, "Confirm")
    assert g.has("im_sheets", xp_spent=17, xp_earned=17)
    assert g.has("im_characteristics", score=45)
    refund = await g.press(bought, "Take back")
    await g.restart(refund, "Confirm")
    assert g.has("im_sheets", xp_earned=17, xp_spent=0)
    assert not g.has("im_characteristics", score=45)
    await g.section(g.number("Amber"), "XP log")


async def refusals(g):
    """An owner, another player, a card, missing or malformed inputs, no funds and unreachable prices."""
    paths = (("xp award", {"amount": 31}), ("xp spend", {}), ("xp manual", {"amount": 4, "reason": "Kit"}))
    for path, args in paths:
        await g.cmd(path, sheet=g.number("Birch"), **args)
        await g.cmd(path, who="third", **args)
    await g.cmd("combatant new", name="Moth", wounds=9, role="Pawn")
    for path, args in paths:
        await g.autocomplete(path, "sheet", "")
        await g.cmd(path, sheet=g.number("Moth"), **args)
        assert g.shows("Combatant cards have no XP")
    await g.cmd("xp manual", amount=3, reason=" ")
    await g.cmd("xp manual", amount=3, reason="Kit")
    await g.cmd("xp award", amount=0)
    await g.cmd("xp award", amount=31, reason="Too\nmany lines")
    await quote(g, "Sp")
    await quote(g, "Tide")
    await quote(g, "Missing")
    await quote(g, "Kiting", "Tails", "Wind")
    await quote(g, "Piping", "Tune")
    await quote(g, "Kiting", "Tails", "", "6")
    await quote(g, "Kiting", "", "", "6", "School")
    await quote(g, "Kiting", "Tails", "", "9", "School")
    g.fixture("score", "Amber", "Sp", 4)
    await quote(g, "Sp")
    g.fixture("score", "Amber", "Sp", 60)
    await quote(g, "Spark")


async def training(g):
    """Cap a skill on a draft, buy independent training, then refund the actual discounted price."""
    n = g.number("Amber")
    g.fixture("finished", "Amber", 0)
    await award(g, 97)
    for i in range(4):
        page = await g.press(await quote(g, "Kiting"), "Confirm")
    await quote(g, "Kiting")
    old = await g.press(page, g.r.MENU, value=2)
    assert old.get("Take back")[2].disabled
    await g.press(await quote(g, "Kiting", "Tails", "", "6", "School"), "Confirm")
    assert g.has("im_sheets", character_id=n, xp_spent=81)
    trained = await g.section(n, "Specialisations", g.last("im_specialisations", "specialisation_id"))
    assert trained.get("Edit")[2].disabled and trained.get("Remove")[2].disabled
    taken = await g.section(n, "XP log", 6)
    await g.press(await g.press(taken, "Take back"), "Confirm")
    assert g.has("im_sheets", character_id=n, xp_spent=78)
    assert not g.has("im_specialisations", character_id=n)
    prompt = await quote(g, "Piping", "Tune", "Wind")
    assert g.shows("Ask the guild")
    await g.press(prompt, "Confirm")
    await award(g, 29)
    await g.press(await quote(g, "Piping", "Tune", "wind"), "Cancel")
    await g.press(await quote(g, "Whistling", "Custom"), "Cancel")


async def stale(g):
    """An old price cannot buy another step and a consumed refund cannot touch a replacement."""
    n = g.number("Amber")
    await award(g, 76)
    old = await quote(g, "Spark")
    bought = await g.press(await quote(g, "Spark"), "Confirm")
    await g.press(old, "Confirm")
    assert g.has("im_sheets", character_id=n, xp_spent=17)
    menu = await g.press(await g.cmd("sheet", sheet=n), "Edit")
    await g.fill(await g.press(menu, "Characteristics 1 · Spark"), "36")
    assert g.has("im_characteristics", character_id=n, score=45)
    pending = await g.press(bought, "Take back")
    other = await g.press(await g.section(n, "XP log", 2), "Take back")
    await g.press(pending, "Confirm")
    await g.press(await quote(g, "Spark"), "Confirm")
    await g.press(other, "Confirm")
    assert g.has("im_sheets", character_id=n, xp_spent=17)
    await g.cmd("sheet", sheet=n, name="Copy")
    await g.cmd("xp spend")
    await g.cmd("xp award", amount=6)
    await g.section(g.number("Copy"), "XP log")


async def changed(g):
    """Even if the stored value changed without a revision, the selected purchase cannot be reversed."""
    await award(g, 53)
    page = await g.press(await quote(g, "Spark"), "Confirm")
    g.fixture("score", "Amber", "Sp", 48)
    await g.press(page, "Take back")
    assert g.shows("latest unrefunded") and g.has("im_characteristics", score=48)


async def awards(g):
    n = g.number("Amber")
    prompt = await g.cmd("xp award", amount=14, reason="Relay")
    assert g.shows("Earned 14 XP") and g.shows("available 14 XP") and g.shows("Relay")
    assert g.has("im_sheets", character_id=n, xp_earned=0)
    await g.press(prompt, "Confirm")
    await g.again("hero", same=True)
    await award(g, 12)
    assert (await g.section(n, "XP log", 1)).get("Take back")[2].disabled
    bought = await g.press(await quote(g, "Spark"), "Confirm")
    await g.press(await g.section(n, "XP log", 2), "Take back")
    assert g.shows("9 XP available") and g.shows("Spark")
    await g.press(await g.press(bought, "Take back"), "Confirm")
    for number in (2, 1):
        page = await g.section(n, "XP log", number)
        await g.press(await g.press(page, "Take back"), "Confirm")
    assert g.has("im_sheets", character_id=n, xp_earned=0, xp_spent=0)


async def blocked(g):
    """A granted specialisation blocks the newest purchase, but an older expense can still be returned."""
    n = g.number("Amber")
    await award(g, 9)
    await award(g, 9)
    await g.press(await g.cmd("xp manual", amount=9, reason="Lesson"), "Confirm")
    await g.press(await quote(g, "Kiting"), "Confirm")
    g.fixture("specialisation", "Amber", "Piping", "Tune", "Wind", 1)
    await g.press(await g.section(n, "XP log", 2), "Take back")
    assert g.shows("Lesson") and g.shows("0 XP available")
    for entry in (3, 2):
        page = await g.section(n, "XP log", entry)
        await g.press(await g.press(page, "Take back"), "Confirm")
    await g.press(await g.section(n, "XP log", 1), "Take back")
    assert g.shows("Wind") and g.shows("requires Kiting")
    assert g.has("im_sheets", character_id=n, xp_earned=9, xp_spent=9)


async def manual(g):
    n = g.number("Amber")
    await award(g, 61)
    await quote(g, "Mystery talent")
    assert g.shows("/xp manual")
    prompt = await g.cmd("xp manual", amount=23, reason="Mystery talent")
    assert g.shows("Only XP changes") and g.shows("available 38 XP")
    assert g.has("im_sheets", character_id=n, xp_spent=0)
    await g.press(prompt, "Confirm")
    assert g.shows("Mystery talent") and g.shows("only XP changed")
    assert g.has("im_sheets", character_id=n, xp_spent=23, talents="", sundries=0)
    await g.press(await g.cmd("xp manual", amount=7, reason="Practice"), "Confirm")
    page = await g.section(n, "XP log", 2)
    await g.press(await g.press(page, "Take back"), "Confirm")
    assert g.has("im_sheets", character_id=n, xp_spent=7, talents="", sundries=0)


async def exceptions(g):
    n = g.number("Amber")
    await quote(g, "Kiting", "Tails")
    assert g.shows("Sky atlas") and g.shows("School")
    await award(g, 61)
    await quote(g, "Kiting", "Tails", "", "4", "Sky atlas")
    assert g.shows("do not match")
    await quote(g, "Kiting", "Other", "", "5", "Sky atlas")
    assert g.shows("do not match")
    first = await quote(g, "Kiting", "Tails", "", "5", "Sky atlas")
    assert g.shows("**4 XP**") and g.shows("GM agreed")
    await g.press(first, "Confirm")
    await quote(g, "Kiting", "Tails")
    assert g.shows("take back any paid advances") and g.shows("total steps by hand")
    assert g.shows("each cost with /xp manual") and g.has("im_sheets", character_id=n, xp_spent=4)
    await quote(g, "Kiting", "Tails", "", "5", "Sky atlas")
    assert g.shows("do not match")
    await quote(g, "Chiming")
    assert g.shows("Heavy boots") and g.shows("pay 27 XP")
    extra = await quote(g, "Chiming", "", "", "18", "Heavy boots")
    page = await g.press(extra, "Confirm")
    assert g.has("im_sheets", character_id=n, xp_spent=31)
    await g.press(await g.press(page, "Take back"), "Confirm")
    assert g.has("im_sheets", character_id=n, xp_spent=4)


async def dependency(g):
    n = g.number("Amber")
    await award(g, 51)
    await g.press(await quote(g, "Kiting"), "Confirm")
    trained = await g.press(await quote(g, "Piping", "Tune", "Wind"), "Confirm")
    log = await g.section(n, "XP log", 2)  # greyed with the reason before any press
    assert log.get("Take back")[2].disabled and g.shows("requires Kiting") and g.shows("Wind")
    await g.press(await g.press(trained, "Take back"), "Confirm")
    await g.press(await g.press(await g.section(n, "XP log", 2), "Take back"), "Confirm")
    assert g.has("im_sheets", character_id=n, xp_spent=0)


async def answers(g):
    await award(g, 19)
    await quote(g, "Kiting", "", "", "0")
    assert g.shows("do not match")
    small = await quote(g, "Kiting")
    page = await g.press(await quote(g, "Spark"), "Confirm")
    await g.press(small, "Confirm")
    assert g.shows("costs 9 XP") and g.shows("2 XP available")
    await g.press(await g.press(page, "Take back"), "Confirm")
    await award(g, 89)
    for i in range(3):
        await g.press(await quote(g, "Kiting"), "Confirm")
    last = await quote(g, "Kiting")
    await g.press(await quote(g, "Kiting"), "Confirm")
    await g.press(last, "Confirm")
    assert g.shows("already has four advances")


async def delivery(g):
    g.fixture("score", "Amber", "Ti", 39)
    g.fixture("score", "Amber", "Bl", 30)
    g.fixture("overloaded", "Amber")
    await award(g, 31)
    assert g.line["messages"][0]["kind"] == "defer"
    prompt = await quote(g, "Ti")
    assert g.line["messages"][0]["kind"] == "defer"
    bought = await g.press(prompt, "Confirm")
    assert g.line["messages"][0]["kind"] == "defer"
    assert sum(m.get("to") == "everyone" and m.get("post") is not None for m in g.line["messages"]) == 1
    undo = await g.press(bought, "Take back")
    assert g.line["messages"][0]["kind"] == "defer"
    await g.press(undo, "Confirm")
    assert sum(m.get("to") == "everyone" and m.get("post") is not None for m in g.line["messages"]) == 1


async def talent_list(g, command=False):
    """The XP log's Talent list, or the same list from /xp spend talent:True."""
    if command:
        return await g.cmd("xp spend", talent=True)
    return await g.press(await g.section(g.number("Amber"), "XP log"), "Talent")


async def talent_card(g, key, command=False):
    return await g.pick(await talent_list(g, command), "e:" + key)


async def talent_bought(g):
    """Core pp. 90, 102. Buy a talent with a table roll, then take it back after a restart: XP and grant return once."""
    n = g.number("Amber")
    await award(g, 86)
    prompt = await g.press(await talent_card(g, "tide_chart", command=True), "Take")
    assert g.shows("**43 XP**") and g.shows("86 → 43") and g.has("im_sheets", character_id=n, xp_spent=0)
    bought = await g.press(prompt, "Confirm", feed=(50,))
    assert g.has("im_talents", entry="tide_chart", source="xp") and g.has("im_talents", entry="deep_pockets")
    assert g.has("im_sheets", character_id=n, xp_spent=43)
    paid = await g.section(n, "Talents", g.last("im_talents", "talent_id", entry="tide_chart"))
    assert paid.get("Remove")[2].disabled and g.shows("take back in XP log")
    refund = await g.press(bought, "Take back")
    assert g.shows("Take back for **43 XP**")
    await g.restart(refund, "Confirm")
    assert g.has("im_sheets", character_id=n, xp_spent=0) and not g.has("im_talents", character_id=n)
    await g.press(refund, "Confirm")
    assert g.has("im_sheets", character_id=n, xp_spent=0)
    await g.section(n, "XP log")


async def talent_copies(g):
    """Two confirmations of one purchase: the second buys nothing on the first's terms."""
    n = g.number("Amber")
    await award(g, 43)
    first = await g.press(await talent_card(g, "pollen"), "Take")
    second = await g.press(await talent_card(g, "pollen"), "Take")
    await g.press(first, "Confirm")
    await g.press(second, "Confirm")
    assert g.has("im_sheets", character_id=n, xp_spent=43)
    assert g.last("im_talents", "taking", entry="pollen") == 1


async def talent_option(g):
    """The option is asked before the price, on the Talents form's own fields. The same option twice is refused."""
    n = g.number("Amber")
    await award(g, 86)
    form = await g.press(await talent_card(g, "canvas"), "Take")
    await g.fill(form, "Canvas", "")
    prompt = await g.fill(await g.press(await talent_card(g, "canvas"), "Take"), "Canvas", "blue weft")
    assert g.shows("Canvas · Blue Weft")
    await g.press(prompt, "Confirm")
    assert g.has("im_talents", character_id=n, entry="canvas", option="Blue Weft", source="xp")
    await g.fill(await g.press(await talent_card(g, "canvas"), "Take"), "Canvas", "Blue Weft")
    assert g.shows("different option")
    card = await talent_card(g, "harbour")
    assert g.shows("Requires Canvas · met")
    await g.press(await g.press(card, "Take"), "Cancel")


async def talent_refusals(g):
    """Not enough XP, requirements, creation only, an unknown name, and the GM's permission confirmed by the player."""
    n = g.number("Amber")
    await award(g, 42)
    listed = await talent_list(g)
    assert g.shows("Costs 43 XP · 42 XP available")
    await g.fill(await g.press(listed, "Search"), "Bright")
    assert g.shows("Only at character creation")
    card = await talent_card(g, "knot_reader")
    assert g.shows("not met") and card.get("Take")[2].disabled
    await award(g, 44)
    stale = await talent_card(g, "pollen")
    await g.press(await g.cmd("xp manual", amount=60, reason="Lesson"), "Confirm")
    await g.press(stale, "Take")
    assert not g.has("im_talents", character_id=n, entry="pollen")
    await talent_list(g, command=True)
    assert g.shows("Costs 43 XP · 26 XP available")
    await g.press(await g.press(await g.section(n, "XP log", 3), "Take back"), "Confirm")
    form = await g.press(await talent_card(g, "canvas"), "Take")
    await g.fill(form, "Bright Threads")
    assert g.shows("Only at character creation")
    await g.fill(await g.press(await talent_card(g, "canvas"), "Take"), "Unheard of")
    await g.fill(await g.press(await talent_card(g, "canvas"), "Take"), "Knot Reader")
    assert g.shows("needs its requirements met")
    prompt = await g.press(await talent_card(g, "lantern_keeper"), "Take")
    assert g.shows("GM allows it") and g.shows("permission")
    page = await g.press(prompt, "Confirm")
    assert g.shows("allowed by the GM") and g.has("im_talents", character_id=n, entry="lantern_keeper", source="xp")
    await g.press(await g.press(page, "Take back"), "Confirm")
    assert not g.has("im_talents", character_id=n, entry="lantern_keeper")


async def buy(g, key, *values, feed=()):
    """Buy a talent from the XP log's list, answering its form when it has one."""
    prompt = await g.press(await talent_card(g, key), "Take")
    if values:
        prompt = await g.fill(prompt, *values)
    return await g.press(prompt, "Confirm", feed=feed)


async def by_hand(g, name, subject="", source=""):
    """Record a talent on the Talents page (no XP)."""
    rows = await g.section(g.number("Amber"), "Talents")
    return await g.fill(await g.press(rows, "Add by name"), name, "", subject, "", source)


async def talent_needed(g):
    """Core pp. 90, 102, T4. A Take back is greyed with its reason while a talent bought with XP needs it, or while a
    later taking of a talent it granted is on the sheet. The question names what a Take back removes."""
    n = g.number("Amber")
    await award(g, 900)
    await buy(g, "canvas", "Canvas", "Blue Weft")
    await buy(g, "harbour")
    log = await g.section(n, "XP log", 2)
    assert log.get("Take back")[2].disabled and g.shows("Harbour requires Canvas")
    for _ in range(3):
        await g.press(await quote(g, "Whistling"), "Confirm")
    await g.press(await quote(g, "Carving"), "Confirm")
    await buy(g, "knot_reader")
    log = await g.section(n, "XP log", 7)
    assert log.get("Take back")[2].disabled and g.shows("Knot Reader requires")
    await buy(g, "tide_chart", feed=(50,))
    await by_hand(g, "Deep Pockets", source="play gm")
    log = await g.section(n, "XP log", 9)
    assert log.get("Take back")[2].disabled and g.shows("Talents page")
    row = await g.section(n, "Talents", g.last("im_talents", "talent_id"))
    await g.press(await g.press(row, "Remove"), "Confirm")
    ask = await g.press(await g.section(n, "XP log", 9), "Take back")
    assert g.shows("Removes") and g.shows("Deep Pockets")
    await g.press(ask, "Confirm")
    assert not g.has("im_talents", character_id=n, entry="tide_chart")


async def talent_replaced(g):
    """A Take back acts on the taking its own purchase added: after that taking went (as the earlier build's Remove
    left it) and another was recorded free, the purchase is greyed, and the replacement stays removable."""
    n = g.number("Amber")
    await award(g, 43)
    await buy(g, "woven_path", "Woven Path", "", "First")
    g.fixture("talent_state", "Amber", "gone")
    await by_hand(g, "Woven Path", subject="Other", source="xp")
    log = await g.section(n, "XP log", 2)
    assert log.get("Take back")[2].disabled and g.shows("no longer on the sheet")
    row = await g.section(n, "Talents", g.last("im_talents", "talent_id"))
    assert not row.get("Remove")[2].disabled
    assert g.has("im_sheets", character_id=n, xp_spent=43)


async def talent_ceilings(g):
    """Limits that do not depend on the choice grey the entry before any option is asked; a ceiling counts every
    taking; another taking that adds nothing is never offered for XP (T5, T6, core pp. 102, 114)."""
    await award(g, 900)
    await by_hand(g, "Woven Path", subject="A", source="play")
    for subject in ("B", "C", "D"):
        await buy(g, "woven_path", "Woven Path", "", subject)
    for option in ("Blue Weft", "Ochre Weft"):
        await buy(g, "canvas", "Canvas", option)
    await buy(g, "deep_pockets")
    await g.fill(await g.press(await talent_list(g), "Search"), "woven")
    assert g.shows("from any source")
    await g.fill(await g.press(await talent_list(g), "Search"), "canvas")
    assert g.shows("Every option")
    card = await talent_card(g, "deep_pockets")
    assert card.get("Take")[2].disabled and g.shows("would add nothing")


def register(add):
    add("talent.needed", talent_needed)
    add("talent.replaced", talent_replaced)
    add("talent.ceilings", talent_ceilings)
    add("talent.bought", talent_bought)
    add("talent.copies", talent_copies)
    add("talent.option", talent_option)
    add("talent.refusals", talent_refusals)
    add("awards", awards)
    add("blocked", blocked)
    add("manual", manual)
    add("exceptions", exceptions)
    add("dependency", dependency)
    add("answers", answers)
    add("delivery", delivery)
    add("spend-and-return", use)
    add("refusals", refusals)
    add("training", training)
    add("stale", stale)
    add("changed", changed)
