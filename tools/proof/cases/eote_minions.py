"""One group profile, one pool, cumulative losses and a critical without a die."""
from cases.eote_campaign import GM, cast, confirm
from cases.eote_fights import SHOT, card, equip
from cases.eote_table import edit, messages, scalar


async def group(g):
    await cast(g)
    n = await card(g, "minion")
    return await g.cmd("sheet", sheet=n, who=GM)


async def critical(g, decline=False):
    await group(g)
    a = scalar(g, "SELECT min(character_id) FROM characters")
    n = scalar(g, "SELECT character_id FROM eote_cards")
    weapon = await equip(g, a)
    post = await confirm(g, "attack", "hero", weapon=weapon, target=n, feed=(4, 4, 1, 3))
    bought = await g.fill(await g.press(post, "~Buy critical"), "1")
    assert bought.get("Apply critical to group")[2].disabled
    return await g.press(bought, "Decline hit" if decline else "Apply hit", who=GM)


async def battle(g):
    page = await group(g)
    a = scalar(g, "SELECT min(character_id) FROM characters")
    n = scalar(g, "SELECT character_id FROM eote_cards")
    page = await edit(g, page, "Group and wounds", "5", "4", "0", who=GM)
    rows = await g.press(page, "Skills", who=GM)
    picker = await g.press(rows, "Choose skill", who=GM)
    await g.press(await g.option(picker, g.r.MENU, who=GM), "Take", who=GM)
    weapon = await equip(g, n, who=GM)
    await confirm(g, "attack", weapon=weapon, sheet=n, target=a, feed=[3]*12)
    assert "rank 4" in messages(g), messages(g)
    from cases.eote_encounters import lookup
    await lookup(g, GM)
    await confirm(g, "test", sheet=n, subject="kit", difficulty="still", feed=[3]*10)
    await g.autocomplete("attack", "target", who=GM, sheet=a)
    assert "Minion group" in g.suggestions[g.n][0].name
    gun = await equip(g, a, SHOT)
    post = await confirm(g, "attack", "hero", weapon=gun, target=n, distance="bank", feed=(1, 3))
    await g.press(post, "Apply hit", who=GM)
    assert "Still standing · 4" in messages(g), messages(g)
    weapon = await equip(g, a, ("Stream", "kit", "14 - nes", "", ""))
    against, = await g.autocomplete("test", "against", "gust kite", who=GM, subject="kit")
    hit = await confirm(g, "attack", "hero", weapon=weapon, target=n, feed=(1, 1, 1, 3))
    await g.press(hit, "Apply hit", who=GM)
    assert "Group defeated" in messages(g), messages(g)
    assert not scalar(g, "SELECT count(*) FROM eote_injuries")
    for who in ("hero", GM):
        await g.autocomplete("attack", "target", sheet=a, who=who)
        assert n not in [x.value for x in g.suggestions[g.n]]
        await g.autocomplete("gm test", "sheet", who=who)
        assert n not in [x.value for x in g.suggestions[g.n]]
    await g.cmd("attack", weapon=weapon, target=n)
    assert "already defeated" in messages(g), messages(g)
    rival = await card(g)
    await g.cmd("test", sheet=rival, subject="kit", against=against, who=GM)
    assert "Group defeated" in messages(g), messages(g)
    copy = await g.cmd("sheet", sheet=n, name="Clouds", who=GM)
    await g.press(await g.press(copy, "Delete", who=GM), "Confirm", who=GM)
    assert scalar(g, "SELECT count(*) FROM eote_cards") == 2


async def lone(g):
    post = await critical(g)
    assert post.has("Apply critical to group"), messages(g)
    n = scalar(g, "SELECT character_id FROM eote_cards")
    page = await g.cmd("sheet", sheet=n, who=GM)
    await edit(g, page, "Group and wounds", "1", "4", "1", who=GM)
    post = await g.cmd("rolls", roll=scalar(g, "SELECT test_id FROM tests"), who=GM)
    await g.press(post, "Apply critical to group", who=GM)
    assert "Group defeated" in messages(g), messages(g)
    from cases.eote_encounters import lookup
    await lookup(g)


async def boundary(g):
    post = await critical(g, decline=True)
    await g.press(post, "Apply critical to group", who=GM)
    assert scalar(g, "SELECT max(wounds) FROM eote_sheets") == 4, messages(g)
    assert "Still standing · 4" in messages(g), messages(g)


def register(add):
    add("boundary", boundary)
    add("battle", battle)
    add("lone", lone)
