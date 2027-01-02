"""Exercise fresh and used addresses for a target, an attacker and a sheet owner."""
from cases.eote_campaign import GM, confirm
from cases.eote_controls import attempt, draft, then
from cases.eote_fights import GEAR, equip, opening
from cases.eote_table import messages, reopen, scalar, train


async def rival(g):
    await g.cmd("campaign create", name="Bay", who=GM)
    return await g.cmd("cast card", who=GM, kind="rival", name="Cloud")


async def armed(g):
    await draft(g)
    await equip(g, scalar(g, "SELECT character_id FROM characters"))
    return await g.press(await reopen(g), "Weapons")


async def multiple(g):
    from cases.eote_checks import pair
    a, b = await pair(g)
    await train(g, 0, 1)
    weapon = await equip(g, a)
    post = await confirm(g, "attack", "hero", weapon=weapon, target=b, feed=(1, 4, 4, 3))
    assert post.has("Buy critical (1–2)"), messages(g)
    return post


async def combined(g):
    post = await multiple(g)
    await g.fill(await g.press(post, "Buy critical (1–2)"), "2", feed=(3,))
    assert "Bruise" in messages(g) and "13" in messages(g)


async def bought(g):
    post = await opening(g)
    return await g.fill(await g.press(post, "Buy critical (1–1)"), "1", feed=(13,))


async def saved(g):
    post = await bought(g)
    await g.press(post, "Apply 13 · Bruise", who="peer")
    n = scalar(g, "SELECT character_id FROM eote_injuries")
    return await g.cmd("sheet", sheet=n, who="peer")


async def owed(g):
    await saved(g)
    a = scalar(g, "SELECT min(character_id) FROM characters")
    n = scalar(g, "SELECT character_id FROM eote_injuries")
    weapon = await equip(g, a, ("Arrow", "kit", "12 1 nest", "thorn 2", "High"))
    hit = await confirm(g, "attack", "hero", weapon=weapon, target=n, feed=(1, 1, 1, 3))
    return await g.press(hit, "Apply hit", who="peer", feed=(75,))


def copy(reach):
    async def draw(g):
        await reach(g)
        return await g.cmd("rolls", who="peer", roll=scalar(g, "SELECT max(test_id) FROM tests"))
    return draw


def register(add):
    def control(name, reach, key, owner="hero", values=None, feed=()):
        for fresh in (False, True):
            add(name + (".fresh" if fresh else ".used"), attempt(reach, key, owner, fresh, values, feed))

    add("combined", combined)
    control("weapons", draft, "Weapons")
    rows = then(draft, "Weapons")
    control("back", rows, "View sheet")
    control("add", rows, "Add weapon")
    control("add.form", rows, "Add weapon", values=GEAR)
    control("select", armed, None)
    weapon = then(armed, None)
    control("edit", weapon, "Edit")
    control("edit.form", weapon, "Edit", values=("Wing", "kit", "7 2 nes", "", ""))
    control("remove", weapon, "Remove weapon")
    for label in ("Confirm", "Cancel"):
        control("remove." + label, then(weapon, "Remove weapon"), label)
    control("tracks", then(rival, "Edit", GM), "Wounds", GM)
    control("tracks.form", then(rival, "Edit", GM), "Wounds", GM, ("5", "0"))
    control("injuries", draft, "Injuries")
    control("view", then(draft, "Injuries"), "View sheet")
    injuries = then(saved, "Injuries", "peer")
    control("pick", injuries, None, "peer")
    control("heal", then(injuries, None, "peer"), "Remove healed injury", "peer")
    control("pass", opening, "Pass critical")
    for count, reach, feed in ((1, opening, 13), (2, multiple, 3)):
        title = f"Buy critical (1–{count})"
        control(f"buy{count}", reach, title)
        control(f"buy{count}.form", reach, title, "hero", (str(count),), (feed,))
    for place, draw in (("public", lambda f: f), ("private", copy)):
        for key in ("Apply hit", "Decline hit"):
            control(place + "." + key.split()[0], draw(opening), key, "peer")
        for name, reach, titles in (
                ("bought", bought, ("Apply 13 · Bruise", "Decline injury · 13")),
                ("owed", owed, ("Apply 85 · Wilt", "Apply 105 · Ash", "Decline injury · 85"))):
            for index, title in enumerate(titles):
                control(f"{place}.{name}{index}", draw(reach), title, "peer")

