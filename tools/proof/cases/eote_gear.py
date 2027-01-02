"""Encumbrance boundaries and paid and unpaid inventory."""
from cases.eote_advancement import funds, section
from cases.eote_campaign import GM, cast, confirm
from cases.eote_fights import card, equip, SHOT
from cases.eote_table import messages, private, ready, reopen, scalar, setup


async def add(g, weight):
    return await g.fill(await g.press(await section(g, "Gear"), "Add item"), "Ballast", str(weight), "1", "0", "0")


async def pick(g, index, pay=False):
    menu = await g.press(await section(g, "Gear"), "Pick from list")
    item = await g.option(menu, g.r.MENU, index)
    if index == 0:
        assert "**Cloud pearl**" in messages(g)
    assert item.get("Add and pay")[2].style.name == "success"
    prompt = await g.press(item, "Add and pay" if pay else "Add free")
    if pay and prompt.has("Confirm"):
        assert prompt.get("Confirm")[2].style.name == "success"
    return prompt


async def outfit(g):
    await ready(g)
    await pick(g, 0, True)
    private(g)
    await funds(g)
    await g.press(await pick(g, 0, True), "Confirm")
    await g.press(await pick(g, 1), "Confirm")
    await g.press(await pick(g, 2), "Confirm")
    assert scalar(g, "SELECT credits FROM eote_sheets") == 83
    rows = await section(g, "Gear")
    row = await g.option(rows, g.r.MENU, 1)
    await g.fill(await g.press(row, "Edit"), "Dew veil", "1", "1", "1", "0")
    await g.cmd("sheet", name="Cloud", sheet=scalar(g, "SELECT character_id FROM characters"))
    assert scalar(g, "SELECT sum(worn) FROM eote_gear") == 2
    row = await g.option(await section(g, "Gear"), g.r.MENU, 0)
    prompt = await g.press(row, "Remove item")
    await g.press(prompt, "Cancel")
    assert scalar(g, "SELECT count(*) FROM eote_gear") == 6
    await g.press(await g.press(row, "Remove item"), "Confirm")
    assert scalar(g, "SELECT sum(credits) FROM eote_sheets") == 166
    assert scalar(g, "SELECT count(*) FROM eote_gear") == 5


async def load(g):
    n = await cast(g)
    target = await card(g)
    weapon = await equip(g, n, ("Flute", "kit", "+4 2 nes 3", "", ""))
    await equip(g, n, SHOT)
    form = await g.press(await section(g, "Weapons"), "Add weapon")
    await g.fill(form, "Bad", "kit", "6 2 rid bad", "", "")
    private(g)
    for weight in (4, 1, 2):
        await add(g, weight)
        await confirm(g, "test", "hero", subject="kite_mending", difficulty="still", feed=[3]*10)
    await confirm(g, "test", "hero", subject="kite_mending", difficulty="still", adjustments="2 res", feed=[3]*10)
    await confirm(g, "test", "hero", subject="wind_riding", difficulty="still", feed=[3]*10)
    await confirm(g, "attack", "hero", weapon=weapon, target=target, feed=[3]*10)
    await g.cmd("sheet", name="Cloud", sheet=n)
    assert scalar(g, "SELECT sum(encumbrance) FROM eote_weapons") == 6


async def typed(g):
    await ready(g)
    setup(g, "without_items")
    await add(g, 1)
    assert not (await section(g, "Gear")).has("Pick from list")
    assert not (await section(g, "Weapons")).has("Pick from list")
    assert "No weapon list installed" in messages(g)
    setup(g, "without_prices")
    await g.press(await section(g), "Buy talent")
    private(g)
    setup(g, "restore")
    await reopen(g)


async def heavy(g):
    from cases.eote_checks import pair
    from cases.eote_competition import number
    from cases.eote_encounters import check

    a, b = await pair(g)
    await add(g, 9)
    rows = await g.press(await g.cmd("sheet", sheet=b, who="peer"), "Gear", who="peer")
    form = await g.press(rows, "Add item", who="peer")
    await g.fill(form, "Sand", "8", "1", "0", "0", who="peer")
    post = await g.cmd("cast encounter", who=GM)
    await check(g, post, die=3)
    await confirm(g, "gm test", subject="kite_mending", sheet=a, difficulty="still", feed=[3]*8)
    await confirm(g, "test", "hero", subject="kite_mending", against="com", difficulty="still", feed=[3]*8)
    await confirm(g, "answer", "peer", contest=number(g), subject="kite_mending", feed=[3]*8)
    await g.option(await g.cmd("help"), g.r.MENU, 10)


async def missing(g):
    n = await cast(g)
    await add(g, 12)
    setup(g, "no_menus")
    weapon = await equip(g, n, ("Oak", "kit", "+4 2 nes 9", "", ""))
    await reopen(g)
    assert "recorded only" in messages(g)
    preview = await g.cmd("attack", weapon=weapon)
    assert "recorded only" in messages(g)
    post = await g.press(preview, "Confirm", feed=[4, 6, 3, 3])
    assert "No spending table" in messages(g) and not post.has("Spend advantage")
    setup(g, "restore")
    await reopen(g)


async def weapon_list(g):
    from cases.eote_guidance import shopping, BACK
    page = await g.press(await shopping(g), "Weapons")
    adjusted = await g.fill(await g.press(page, "Adjust credits"), "430")
    assert scalar(g, "SELECT credits FROM eote_sheets") == 430
    menu = await g.press(adjusted, "Pick from list")
    card = await g.option(menu, g.r.MENU)
    prompt = await g.press(card, "Add and pay")
    page = await g.restart(prompt, "Confirm")
    await g.press(prompt, "Confirm")
    assert scalar(g, "SELECT credits FROM eote_sheets") == 401
    assert scalar(g, "SELECT count(*) FROM eote_weapons") == 1
    review = await g.press(await g.press(page, BACK), "Review")
    undo = await g.press(await g.press(review, "7. Edit Apply"), "Undo foundation")
    assert "Sky bell" in messages(g) and "29 credits" in messages(g)
    await g.press(undo, "Confirm")
    assert not scalar(g, "SELECT count(*) FROM eote_weapons")


def register(add):
    add("weapon_list", weapon_list)
    add("missing", missing)
    add("heavy", heavy)
    for case in (outfit, load, typed):
        add(case.__name__, case)
