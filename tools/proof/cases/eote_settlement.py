"""Settlement survives changes of holder, place, campaign and decision order."""
from cases.eote_campaign import GM, cast, confirm, notified, person
from cases.eote_checks import pair
from cases.eote_fights import card, equip, opening
from cases.eote_table import messages, private, scalar


async def long_list(g):
    a, b = await pair(g)
    weapon = await equip(g, a)
    for _ in range(7):
        await confirm(g, "attack", who="hero", weapon=weapon, target=b, feed=(4, 4, 1, 3))
    page = await g.cmd("rolls", pending=True, who="peer")
    assert messages(g).count("https://discord.com/channels/") == 6 and ":R>" in messages(g), messages(g)
    return page


async def pages(g):
    page = await long_list(g)
    more = await g.restart(page, "Show item 7", who="peer")
    assert messages(g).count("https://discord.com/channels/") == 1 and "Bud" in messages(g), messages(g)
    await g.press(more, "Show items 1–6", who="peer")
    assert messages(g).count("https://discord.com/channels/") == 6
    await g.cmd("rolls", pending=True, who=GM)
    assert "Show item 7" in messages(g)


async def expiry(g):
    post = await opening(g)
    await g.click(post.get("Pass critical"), "Pass critical", "hero", elapsed=902)
    await g.cmd("rolls", roll=scalar(g, "SELECT test_id FROM tests"))
    assert "Buy critical" not in messages(g) and "Apply hit" in messages(g), messages(g)
    await g.cmd("rolls", pending=True)
    assert "Pass critical" not in messages(g) and "Bud" in messages(g)


async def guide(g):
    page = await g.option(await g.cmd("help"), g.r.MENU, 8)
    page = await g.press(page, "Next")
    await g.press(page, "Next")


async def pending(g):
    await g.cmd("attack", weapon=999)
    private(g)
    assert not scalar(g, "SELECT count(*) FROM tests")
    post = await opening(g)
    await g.cmd("rolls", pending=True, who="peer")
    private(g)
    assert "Bud" in messages(g) and "Pass critical" in messages(g), messages(g)
    await g.press(post, "Decline hit", who="peer")
    await confirm(g, "campaign leave", "hero")
    await g.cmd("rolls", pending=True, who=GM)
    assert "No open attack or healing decisions" in messages(g), messages(g)
    page = await g.cmd("sheet", sheet=scalar(g, "SELECT min(character_id) FROM characters"))
    deletion = await g.press(page, "Delete")
    assert "optional critical" in messages(g), messages(g)
    await g.press(deletion, "Cancel")
    fresh = await g.cmd("rolls", roll=scalar(g, "SELECT test_id FROM tests"))
    await g.press(fresh, "Pass critical")
    page = await g.cmd("sheet", sheet=scalar(g, "SELECT min(character_id) FROM characters"))
    await g.press(await g.press(page, "Delete"), "Confirm")
    assert scalar(g, "SELECT count(*) FROM characters") == 1
    await g.cmd("rolls", who="peer", roll=scalar(g, "SELECT test_id FROM tests"))
    private(g)


async def away(g, purchase):
    post = await opening(g)
    if purchase:
        await g.fill(await g.press(post, "Buy critical (1–1)"), "1", feed=(13,))
    else:
        await g.press(post, "Decline hit", who="peer")
    number = scalar(g, "SELECT coalesce(shown_id,test_id) FROM tests")
    prompt = await g.cmd("campaign leave", who="peer")

    def check(private):
        text = " ".join(str(m.get("content")) for m in g.line["messages"] if m["private"] == private)
        assert "optional critical purchase" not in text, text
        if purchase:
            assert "unapplied hit" in text and "unapplied injury" in text and f"/rolls number:{number}" in text, text

    check(True)
    await g.press(prompt, "Confirm", who="peer")
    check(True)
    check(False)
    for viewer in ("hero", GM):
        await g.cmd("rolls", pending=True, who=viewer)
        assert ("Pass critical" in messages(g)) != purchase, messages(g)
        assert "Apply hit" not in messages(g) and "pending injury" not in messages(g)
    if not purchase:
        page = await g.cmd("rolls", roll=scalar(g, "SELECT test_id FROM tests"))
        await g.press(page, "Pass critical")
        assert scalar(g, "SELECT json_extract(record,'$.key') FROM test_versions ORDER BY version DESC") == "crit_pass"


async def card_hit(g):
    n = await cast(g)
    npc = await card(g)
    weapon = await equip(g, n)
    return await confirm(g, "attack", "hero", weapon=weapon, target=npc, feed=(1, 1, 1, 3))


async def unlink_prompt(g):
    await card_hit(g)
    return await g.cmd("gm channel", who=GM, link=False)


async def offer(g):
    await opening(g)
    return await g.cmd("rolls", roll=scalar(g, "SELECT test_id FROM tests"))


async def unlink(g):
    post = await card_hit(g)
    npc = scalar(g, "SELECT character_id FROM eote_cards")
    page = await g.cmd("sheet", who=GM, sheet=npc)
    deletion = await g.press(page, "Delete", who=GM)
    assert "hit and injury choices" in messages(g), messages(g)
    await g.press(deletion, "Cancel", who=GM)
    check = await g.cmd("gm channel", who=GM, link=False)
    assert "unsettled" in messages(g), messages(g)
    await g.restart(check, "Confirm", who=GM)
    assert not scalar(g, "SELECT count(*) FROM campaign_links"), messages(g)
    assert scalar(g, "SELECT count(*) FROM event_notes WHERE key LIKE 'unsettled%'") == 1
    await g.cmd("gm channel", who=GM)
    await g.press(post, "Apply hit", who=GM)
    assert not scalar(g, "SELECT max(wounds) FROM eote_sheets")
    await g.cmd("rolls", who=GM, pending=True)
    assert "No open" in messages(g)


async def end(g):
    await card_hit(g)
    n = scalar(g, "SELECT min(character_id) FROM characters")
    weapon = await equip(g, scalar(g, "SELECT character_id FROM eote_cards"), who=GM)
    post = await confirm(g, "attack", weapon=weapon, target=n, feed=(1, 1, 1, 3))
    check = await g.cmd("gm end", who=GM)
    assert "unsettled" in messages(g), messages(g)
    await g.press(check, "Confirm", who=GM)
    assert scalar(g, "SELECT count(*) FROM event_notes WHERE key LIKE 'unsettled%'") == 1, messages(g)
    await g.press(post, "Apply hit")
    assert scalar(g, "SELECT max(wounds) FROM eote_sheets") == 5, messages(g)


async def delete_race(g):
    n = await cast(g)
    npc = await card(g)
    weapon = await equip(g, n)
    page = await g.cmd("sheet", who=GM, sheet=npc)
    deleting = await g.press(page, "Delete", who=GM)
    await confirm(g, "attack", "hero", weapon=weapon, target=npc, feed=(1, 1, 1, 3))
    updated = await g.press(deleting, "Confirm", who=GM)
    assert scalar(g, "SELECT count(*) FROM eote_cards") == 1, messages(g)
    assert "hit and injury choices" in messages(g), messages(g)
    await g.press(updated, "Confirm", who=GM)
    assert scalar(g, "SELECT count(*) FROM eote_cards") == 0


async def gm_purchase(g):
    n = await cast(g)
    npc = await card(g)
    weapon = await equip(g, npc, who=GM)
    post = await confirm(g, "attack", weapon=weapon, target=n, feed=(4, 4, 1, 3))
    form = await g.press(post, "Buy critical (1–1)", who=GM)
    await g.fill(form, "1", who=GM, feed=(13,))
    notified(g, "hero")
    await g.fill(form, "1", who=GM)
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])


async def other_gm(g):
    post = await card_hit(g)
    await g.cmd("gm assistant", person(g, "peer"), True, who=GM)
    await g.press(post, "Apply hit", who="peer", feed=(13,))
    assert scalar(g, "SELECT max(wounds) FROM eote_sheets") > 0, messages(g)


async def two(g):
    a, b = await pair(g)
    weapon = await equip(g, a, ("Pipe", "kit", "14 2 nes", "", ""))
    post = await confirm(g, "attack", "hero", weapon=weapon, target=b, feed=(4, 4, 1, 3))
    await g.fill(await g.press(post, "Buy critical (1–1)"), "1", feed=(13,))
    test = scalar(g, "SELECT test_id FROM tests")
    fresh = await g.cmd("rolls", who=GM, roll=test)
    await g.press(fresh, "Apply hit", who=GM, feed=(85,))
    notified(g, "peer")
    fresh = await g.cmd("rolls", who=GM, roll=test)
    await g.press(fresh, "Apply 13 · Bruise", who=GM)
    notified(g, "peer")
    assert scalar(g, "SELECT total FROM eote_injuries") == 13
    return g.posts


async def lookup(g):
    await two(g)
    return await g.cmd("rolls", who="peer", roll=scalar(g, "SELECT test_id FROM tests"))


async def recount(g):
    fresh = await lookup(g)
    await g.press(fresh, "Apply 95 · Winter", who="peer")
    assert scalar(g, "SELECT sum(total) FROM eote_injuries") == 108, messages(g)
    weapon = scalar(g, "SELECT weapon_id FROM eote_weapons")
    b = scalar(g, "SELECT max(character_id) FROM characters")
    post = await confirm(g, "attack", "hero", weapon=weapon, target=b, feed=(1, 1, 1, 3))
    await g.press(post, "Apply hit", who="peer")
    assert "by hand" in messages(g) and scalar(g, "SELECT count(*) FROM eote_injuries") == 2


async def adjustments(g):
    a, b = await pair(g)
    weapon = await equip(g, a, ("Bolt", "win", "6 - bank", "", ""))
    post = await confirm(g, "attack", "hero", weapon=weapon, target=b, distance="bank",
                         adjustments="2 dif 1 upd 2 boo", feed=(4, 1, 3, 3, 3, 6, 6))
    assert "victim" in messages(g) and "Buy critical" not in messages(g), messages(g)
    post = await confirm(g, "attack", "hero", weapon=weapon, target=b, distance="bank",
                         adjustments="1 upa", feed=(1, 3, 3))
    assert post.has("Buy critical (1–1)"), messages(g)


async def injury_race(g):
    n = await cast(g)
    npc = await card(g)
    weapon = await equip(g, n)
    post = await confirm(g, "attack", "hero", weapon=weapon, target=npc, feed=(4, 4, 1, 3))
    page = await g.cmd("sheet", who=GM, sheet=npc)
    first = await g.press(page, "Delete", who=GM)
    assert "unapplied hit" in messages(g) and "unapplied injury" not in messages(g)
    await g.fill(await g.press(post, "Buy critical (1–1)"), "1", feed=(13,))
    again = await g.restart(first, "Confirm", who=GM)
    assert scalar(g, "SELECT count(*) FROM eote_cards") == 1 and "unapplied injury" in messages(g), messages(g)
    await g.press(again, "Confirm", who=GM)
    assert scalar(g, "SELECT count(*) FROM eote_cards") == 0


async def shooter(g):
    n = await cast(g)
    npc = await card(g)
    weapon = await equip(g, npc, who=GM)
    await confirm(g, "attack", weapon=weapon, target=n, feed=(4, 4, 1, 3))
    page = await g.cmd("sheet", who=GM, sheet=npc)
    deleting = await g.press(page, "Delete", who=GM)
    assert "stays with the target" in messages(g)
    await g.press(deleting, "Confirm", who=GM)
    await g.cmd("rolls", pending=True, who=GM)
    assert "Apply hit" in messages(g) and "Pass critical" not in messages(g), messages(g)
    fresh = await g.cmd("rolls", roll=scalar(g, "SELECT test_id FROM tests"))
    await g.press(fresh, "Apply hit", feed=(13,))
    assert scalar(g, "SELECT max(wounds) FROM eote_sheets") > 0, messages(g)


def register(add):
    from cases.eote_controls import attempt, then

    add("injury-race", injury_race)
    add("shooter", shooter)

    for fresh in (True, False):
        for caption in ("Confirm", "Cancel"):
            add(f"unlink.{caption}.{fresh}", attempt(unlink_prompt, caption, GM, fresh, None))
        add(f"waiting.{fresh}", attempt(long_list, "Show item 7", "peer", fresh, None))
        back = then(long_list, "Show item 7", "peer")
        add(f"back.{fresh}", attempt(back, "Show items 1–6", "peer", fresh, None))
        add(f"pass.{fresh}", attempt(offer, "Pass critical", "hero", fresh, None))
        buy = "Buy critical (1–1)"
        add(f"buy.{fresh}", attempt(offer, buy, "hero", fresh, None))
        add(f"form.{fresh}", attempt(offer, buy, "hero", fresh, ("1",), (13,)))
    for prefix, reach in (("public", two), ("private", lookup)):
        for name, key in (("save", "Apply 95 · Winter"), ("decline", "Decline injury · 95")):
            for fresh in (True, False):
                add(f"{prefix}.{name}.{fresh}", attempt(reach, key, "peer", fresh, None))
    add("pages", pages)
    add("guide", guide)
    add("expiry", expiry)
    add("pending", pending)
    add("buyer", away, False)
    add("target", away, True)
    add("unlink", unlink)
    add("end", end)
    add("assistant", other_gm)
    add("delete_race", delete_race)
    add("purchase", gm_purchase)
    add("recount", recount)
    add("adjustments", adjustments)
