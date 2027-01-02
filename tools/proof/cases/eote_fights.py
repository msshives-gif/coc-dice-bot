"""Weapon checks against invented records. Prove costs from the original sheet, even after edits."""
from cases.eote_campaign import GM, cast, confirm, notified
from cases.eote_checks import pair
from cases.eote_table import edit, messages, private, scalar

GEAR = ("Paddle", "kit", "+4 2 nes", "nee 1, fla", "Painted")
SHOT = ("Whistle", "win", "6 2 rid", "cra 1, sle", "Hush")


async def equip(g, n, fields=GEAR, who="hero"):
    page = await g.cmd("sheet", sheet=n, who=who)
    rows = await g.press(page, "Weapons", who=who)
    form = await g.press(rows, "Add weapon", who=who)
    await g.fill(form, *fields, who=who)
    assert "Add weapon" in messages(g), messages(g)
    return scalar(g, "SELECT max(weapon_id) FROM eote_weapons")


async def card(g, kind="rival"):
    page = await g.cmd("cast card", name="Gust", kind=kind, who=GM)
    assert page.has("Edit"), messages(g)
    page = await edit(g, page, "Characteristics", "Root: 3\nDrift: 2\nGlimmer: 1\nEcho: 4\nMist: 5\nBloom: 6", who=GM)
    if kind == "minion":
        page = await edit(g, page, "Group and wounds", "4", "4", "0", who=GM)
    elif kind == "rival":
        page = await edit(g, page, "Wounds", "5", "0", who=GM)
    else:
        page = await edit(g, page, "Wounds and strain", "5", "0", "4", "0", who=GM)
    await g.press(await g.press(page, "Finish", who=GM), "Confirm", who=GM)
    return scalar(g, "SELECT max(character_id) FROM eote_cards")


async def opening(g):
    a, b = await pair(g)
    weapon = await equip(g, a)
    post = await confirm(g, "attack", who="hero", weapon=weapon, target=b, feed=(4, 4, 1, 3))
    assert post.has("Apply hit"), messages(g)
    return post


async def close(g):
    post = await opening(g)
    await g.press(post, "Apply hit", who="hero")
    private(g)
    await g.press(post, "Apply hit", who="peer")
    assert scalar(g, "SELECT max(wounds) FROM eote_sheets") == 5, messages(g)
    await g.press(post, "Apply hit", who="peer")
    assert scalar(g, "SELECT max(wounds) FROM eote_sheets") == 5


async def from_card(g):
    n = await cast(g)
    npc = await card(g)
    weapon = await equip(g, npc, who=GM)
    await g.autocomplete("test", "subject", "kit", who=GM, sheet=npc)
    await g.autocomplete("attack", "weapon", "pad", who=GM)
    await confirm(g, "test", subject="kit", sheet=npc, difficulty="still", feed=(1, 1, 1))
    await confirm(g, "gm test", subject="kit", sheet=npc, difficulty="still", feed=(1, 1, 1))
    post = await confirm(g, "attack", sheet=npc, target=n, weapon=weapon, feed=(4, 4, 4, 3))
    assert post.has("Apply hit"), messages(g)
    await g.press(post, "Apply hit")
    assert scalar(g, "SELECT max(wounds) FROM eote_sheets") == 5, messages(g)


async def critical(g):
    from cases._roll_lookup import reply

    post = await opening(g)
    form = await g.press(post, "Buy critical (1–1)")
    await g.fill(form, "1", feed=(13,))
    assert "Bruise" in messages(g), messages(g)
    test = scalar(g, "SELECT test_id FROM tests")
    await g.cmd("rolls", who="hero", roll=test)
    assert reply(g)
    await g.cmd("report", "Check my hit", **g.shown(test))
    await g.press(post, "Apply hit", who="peer")
    assert not scalar(g, "SELECT max(wounds) FROM eote_sheets")
    copy = await g.cmd("rolls", who="peer", roll=test)
    assert copy.has("Apply 13 · Bruise"), messages(g)
    await g.press(copy, "Apply 13 · Bruise", who="peer")
    assert scalar(g, "SELECT total FROM eote_injuries") == 13
    n = scalar(g, "SELECT max(character_id) FROM characters")
    a = scalar(g, "SELECT min(character_id) FROM characters")
    weapon = await equip(g, a, ("Arrow", "kit", "12 1 nest", "thorn 2", "High"))
    hit = await confirm(g, "attack", who="hero", weapon=weapon, target=n, feed=(1,1,1,3))
    result = await g.press(hit, "Apply hit", who="peer", feed=(75,))
    assert scalar(g, "SELECT max(wounds) FROM eote_sheets") == 10
    assert "85" in messages(g) and "105" in messages(g), messages(g)
    await g.press(result, "Apply 105 · Ash", who="peer")
    assert scalar(g, "SELECT max(total) FROM eote_injuries") == 105
    page = await g.cmd("sheet", sheet=n, who="peer")
    rows = await g.press(page, "Injuries", who="peer")
    selected = await g.option(rows, g.r.MENU, who="peer")
    await g.press(selected, "Remove healed injury", who="peer")
    assert scalar(g, "SELECT count(*) FROM eote_injuries") == 1


async def range_bands(g):
    a, b = await pair(g)
    weapon = await equip(g, a, SHOT)
    await g.autocomplete("attack", "weapon", "whi", sheet=a)
    await g.autocomplete("attack", "sheet", "pip")
    assert await g.autocomplete("attack", "target", "bud")
    await g.autocomplete("attack", "distance", "br")
    await confirm(g, "destiny set", light=2, dark=2, reason="Cycle")
    for band, count in (("nes",3), ("bank",1), ("brook",3), ("fie",4), ("ridge",5)):
        hit = await confirm(g, "attack", who="hero", sheet=a, weapon=weapon, target=b, distance=band,
                            adjustments="1 boo", destiny=band == "nes", reason="Song", feed=[1,3,3]+[3]*count)
        notified(g, "peer")
        assert "Strain +7" in messages(g), messages(g)
        await g.press(hit, "Decline hit", who="peer")
        assert not scalar(g, "SELECT max(strain) FROM eote_sheets")
    hit = await confirm(g, "attack", who="hero", weapon=weapon, distance="bank", feed=(1,3))
    assert not hit.has("Apply hit")
    weak = await equip(g, a, ("Wisp", "win", "0 2 bank", "", ""))
    await g.cmd("attack", weapon=weak, distance="ridge")
    private(g)
    assert "reach" in messages(g)
    await g.cmd("attack", weapon=weak)
    private(g)
    blocked = await confirm(g, "attack", "hero", weapon=weak, distance="bank", target=b, feed=(1,3,3))
    assert not blocked.has("Apply hit") and "Wounds +0" in messages(g)
    await g.cmd("attack", weapon=weapon, who="peer", distance="bank")
    private(g)


async def rival(g):
    a = await cast(g)
    npc = await card(g)
    weapon = await equip(g, a, SHOT)
    await g.cmd("sheet", sheet=npc)
    private(g)
    assert "Gust" not in messages(g)
    await g.cmd("cast card", name="Wrong", kind="nemesis")
    private(g)
    assert scalar(g, "SELECT count(*) FROM eote_cards") == 1
    hit = await confirm(g, "attack", "hero", weapon=weapon, target=npc, distance="bank", feed=(1,3))
    assert "Wounds +7" in messages(g) and "Soak ·" not in messages(g)
    result = await g.press(hit, "Apply hit", who=GM, feed=(13,))
    assert scalar(g, "SELECT max(wounds) FROM eote_sheets") == 7, messages(g)
    assert all("0 → 7" not in str(m) for m in g.line["messages"] if not m["private"])
    await g.press(result, "Decline injury · 13", who=GM)
    assert not scalar(g, "SELECT count(*) FROM eote_injuries")
    other = await card(g, "nemesis")
    copy = await g.cmd("sheet", sheet=other, name="Second", who=GM)
    await g.press(await g.press(copy, "Delete", who=GM), "Confirm", who=GM)
    assert scalar(g, "SELECT count(*) FROM eote_cards") == 2
    hit = await confirm(g, "attack", "hero", weapon=weapon, target=other, distance="bank", feed=(1,3))
    await g.press(hit, "Apply hit", who=GM)
    assert scalar(g, "SELECT max(strain) FROM eote_sheets") == 7
    against, = await g.autocomplete("test", "against", "gust kite", who=GM, sheet=other)
    await confirm(g, "test", sheet=other, subject="win", against=against, feed=(3,3,3,3))


async def targets(g):
    """A lone player sees a finished target, without getting a GM card view."""
    from cases.eote_campaign import person

    def quiet():
        assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])

    player = await cast(g)
    npc = await card(g)
    weapon = await equip(g, player)
    await g.cmd("cast card", name="Draft", kind="nemesis", who=GM)
    assert not await g.autocomplete("attack", "target", who="peer")
    assert len(await g.autocomplete("attack", "target")) == 1
    choice, = g.suggestions[g.n]
    assert choice.value == npc and "Gust" in choice.name and str(npc) in choice.name
    assert "Rival" not in choice.name
    picked, = await g.autocomplete("attack", "target", "gus", weapon=weapon)
    prompt = await g.cmd("attack", weapon=weapon, target=picked)
    quiet()
    post = await g.press(prompt, "Confirm", feed=(1, 1, 1, 3))
    notified(g, GM)
    await g.press(prompt, "Confirm")
    quiet()
    await g.cmd("rolls", roll=scalar(g, "SELECT test_id FROM tests"))
    quiet()
    await confirm(g, "attack", "hero", weapon=weapon, target=npc, feed=(1, 1, 1, 3))
    notified(g, GM)
    page = await g.cmd("sheet", who=GM, sheet=npc)
    deletion = await g.press(page, "Delete", who=GM)
    assert messages(g).count("hit and injury choices") >= 2
    await g.press(deletion, "Cancel", who=GM)
    await g.press(post, "Decline hit", who=GM)
    quiet()
    await confirm(g, "attack", "hero", weapon=weapon, target=npc, feed=(3, 3, 3, 1))
    quiet()
    weak = await equip(g, player, ("String", "kit", "0 - nes", "", ""))
    await confirm(g, "attack", "hero", weapon=weak, target=npc, feed=(1, 3, 3, 3))
    quiet()
    other = await card(g, "nemesis")
    gun = await equip(g, other, who=GM)
    await g.cmd("gm assistant", person(g, "peer"), True, who=GM)
    hit = await confirm(g, "attack", "peer", weapon=gun, target=npc, feed=(1, 1, 1, 3))
    assert hit.has("Apply hit")
    quiet()


async def changed_card(g):
    player = await cast(g)
    npc = await card(g)
    weapon = await equip(g, player, SHOT)
    posts = [await confirm(g, "attack", "hero", weapon=weapon, target=npc, distance="bank", feed=(1, 3))
             for _ in range(3)]
    await g.press(posts[0], "Apply hit", who=GM, feed=(13,))
    for post, action in zip(posts[1:], ("Decline hit", "Apply hit")):
        updated = await g.press(post, action, who=GM)
        assert any(m["private"] and "press again" in (m.get("content") or "") for m in g.line["messages"])
        assert scalar(g, "SELECT max(wounds) FROM eote_sheets") == 7
        await g.press(updated, action, who=GM)
        if action == "Decline hit":
            assert "hit declined" in messages(g)
    assert "twice the wound threshold" in messages(g)
    assert all("twice the wound threshold" not in str(m) for m in g.line["messages"] if not m["private"])
    assert scalar(g, "SELECT max(wounds) FROM eote_sheets") == 10


async def stale(g):
    hit = await opening(g)
    b = scalar(g, "SELECT max(character_id) FROM characters")
    await confirm(g, "cast adjust", sheet=b, field="wounds", amount=1, reason="Earlier")
    await g.press(hit, "Apply hit", who="peer")
    assert scalar(g, "SELECT max(wounds) FROM eote_sheets") == 1
    test = scalar(g, "SELECT test_id FROM tests")
    fresh = await g.cmd("rolls", who="peer", roll=test)
    await g.restart(fresh, "Apply hit", who="peer")
    assert scalar(g, "SELECT max(wounds) FROM eote_sheets") == 6


async def pending(g):
    from cases._housekeeping import card as listed
    from engine.table import recovery, transfer

    n = await cast(g)
    npc = await card(g)
    weapon = await equip(g, npc, who=GM)
    hit = await confirm(g, "attack", weapon=weapon, target=n, feed=(1, 1, 1, 3))
    assert hit.has("Apply hit")
    await confirm(g, "campaign leave", "hero")
    await g.press(await listed(g, n), "Archive")
    assert "hit and injury choices" in messages(g), messages(g)
    problems, _ = transfer.host_move(g.bot.db_path, g.db, n, str(g.uid("peer")))
    assert any(isinstance(p, recovery.Item) and p.kind == "fight" and p.until is recovery.NEVER for p in problems)
    assert not scalar(g, "SELECT count(*) FROM archived_characters")
    await g.press(hit, "Decline hit")
    assert "declined" in messages(g)


async def preview(g):
    a, b = await pair(g)
    weapon = await equip(g, a)
    review = await g.cmd("attack", weapon=weapon, target=b)
    await confirm(g, "cast adjust", sheet=b, field="wounds", amount=1, reason="Rain")
    await g.restart(review, "Confirm")
    private(g)
    assert not scalar(g, "SELECT count(*) FROM tests")
    review = await g.cmd("attack", weapon=weapon, target=b)
    page = await g.cmd("sheet", sheet=a)
    rows = await g.press(page, "Weapons")
    row = await g.option(rows, g.r.MENU)
    await g.press(await g.press(row, "Remove weapon"), "Confirm")
    await g.press(review, "Confirm")
    private(g)
    assert not scalar(g, "SELECT count(*) FROM tests")


async def refusals(g):
    from cases.eote_table import enter

    await enter(g)
    n = scalar(g, "SELECT character_id FROM characters")
    weapon = await equip(g, n)
    for options in (dict(target=n), dict(target=999), dict(distance="nes")):
        await g.cmd("attack", weapon=weapon, **options)
        private(g)
        assert not scalar(g, "SELECT count(*) FROM tests")
    miss = await confirm(g, "attack", "hero", weapon=weapon, feed=(3, 3, 3, 1))
    assert not miss.has("Apply hit") and "Miss" in messages(g)
    await g.cmd("cast card", who=GM, name="Cloud", kind="rival")
    private(g)
    assert not scalar(g, "SELECT count(*) FROM eote_cards")
    copy = await g.cmd("sheet", sheet=n, name="New")
    assert copy.has("Weapons")
    assert scalar(g, "SELECT count(*) FROM eote_weapons") == 2
    await g.press(await g.press(copy, "Delete"), "Confirm")
    assert scalar(g, "SELECT count(*) FROM eote_weapons") == 1


async def shared(g):
    a, b = await pair(g)
    weapon = await equip(g, a)
    post = await confirm(g, "attack", "hero", weapon=weapon, target=b, feed=(1, 1, 1, 3))
    await g.press(post, "Apply hit", who=GM)
    assert scalar(g, "SELECT max(wounds) FROM eote_sheets") == 5, messages(g)


async def spelling(g):
    from cases.eote_table import ready, reopen
    await ready(g)
    n = scalar(g, "SELECT character_id FROM characters")
    for name in ("Wind-Riding", "Wind (Riding)"):
        await equip(g, n, ("Horn", name, *SHOT[2:]))
    form = await g.press(await g.press(await reopen(g), "Weapons"), "Add weapon")
    await g.fill(form, "Horn", "win", "6 2 beyond", "", "")
    assert "Damage, critical, range ·" in messages(g)
    assert scalar(g, "SELECT count(*) FROM eote_weapons WHERE skill='wind_riding'") == 2


async def returned(g):
    from cases.eote_table import ready
    form = await g.press(await g.press(await ready(g), "Weapons"), "Add weapon")
    typed = ("Horn", "not here", "6 2 rid", "cra 1", "Hush")
    reply = await g.fill(form, *typed)
    private(g)
    assert reply.has("Edit again") and "> Combat skill · not here" in messages(g)
    retry = await g.press(reply, "Edit again")
    assert tuple(label.component.default for label in retry.form()[0].children) == typed
    await g.fill(retry, *SHOT)
    assert scalar(g, "SELECT count(*) FROM eote_weapons") == 1


def register(add):
    add("spelling", spelling)
    add("returned", returned)
    add("refusals", refusals)
    add("shared", shared)
    add("pending", pending)
    add("preview", preview)
    add("close", close)
    add("card", from_card)
    add("critical", critical)
    add("ranged", range_bands)
    add("rival", rival)
    add("stale", stale)
    add("changed_card", changed_card)
    add("targets", targets)
