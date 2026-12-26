"""Campaigns, with the same invented players and sheets as the rest of the game."""
from types import SimpleNamespace

from cases.im_controls import five
from cases.im_attacks import armed, attack, settled
from cases.im_contests import ANSWER
from cases.im_tests import ADD, BURN, REROLL


GM = "third"


def player(g, who="hero"):
    return SimpleNamespace(id=g.uid(who), bot=False)


def public_roll(g):
    """The same public post except for its new roll number."""
    post, = g.line["messages"]
    assert not post["private"]
    embed, = post["embeds"]
    return post["content"], embed["title"], embed["description"].split(" · ", 1)[1], post["controls"]


async def table(g):
    """One character at two tables, a forum with an exception, and a decision across a restart."""
    amber, birch = g.number("Amber"), g.number("Birch")
    await g.cmd("campaign create", name="Lantern", who=GM)
    cid = g.last("campaign_records", "campaign_id")
    assert cid and g.has("campaign_settings", campaign_id=cid, version=1)
    await g.cmd("gm channel", target=g.channel(930, "forum"), who=GM)
    await g.cmd("gm invite", player=player(g), who=GM)
    g.at(931, "public_thread", 930)
    await g.cmd("campaign join", sheet=str(amber))
    assert g.has("campaign_cast", character_id=amber, campaign_id=cid, status="active")
    await g.cmd("campaign info")
    await g.cmd("help")
    assert g.shows("/campaign join") and not g.shows("/gm remove")
    await g.cmd("help", who=GM)
    assert g.shows("/gm remove")
    await g.cmd("test", subject="Spark", sheet=amber, feed=(8, 6))
    assert g.has("tests", character_id=amber, campaign_id=cid)
    await g.cmd("test", subject="Spark", sheet=birch, who="peer", feed=(8, 6))
    assert g.db.execute("SELECT campaign_id FROM tests WHERE character_id=?", (birch,)).fetchone()[0] is None
    outsider = public_roll(g)
    g.at(934)
    await g.cmd("test", subject="Spark", sheet=birch, who="peer", feed=(8, 6))
    assert public_roll(g) == outsider
    g.at(931, "public_thread", 930)
    await g.cmd("condition add", sheet=amber, name="Puzzled")
    assert g.has("events", character_id=amber, campaign_id=cid, kind="condition")
    page = await g.cmd("sheet", sheet=amber)
    assert page.get("Delete")[2].disabled and g.shows("/campaign leave campaign:")
    g.at(932, "public_thread", 930)
    await g.cmd("campaign create", name="Mirror", who=GM)
    await g.cmd("campaign join", sheet=str(amber))
    assert g.shows("Lantern") and g.shows("/sheet")
    await g.cmd("sheet", sheet=amber, name="Jasper")
    await g.cmd("campaign join", sheet=str(g.number("Jasper")))
    assert g.has("campaign_people", pending_character_id=g.number("Jasper"))
    await g.cmd("test", subject="Spark", sheet=amber, feed=(8, 6))
    assert g.db.execute("SELECT campaign_id FROM tests ORDER BY test_id DESC").fetchone()[0] is None
    await g.cmd("gm channel", link=False, who=GM)
    await g.cmd("campaign info")
    assert not g.shows("has ended")
    await g.cmd("gm channel", campaign=str(g.last("campaign_records", "campaign_id")), who=GM)
    await g.press(await g.cmd("gm end", who=GM), "Confirm", who=GM)
    await g.cmd("campaign info")
    assert g.shows("linked here has ended") and g.shows("Amber") and not g.shows("No campaign")
    await g.autocomplete("campaign leave", "campaign", "")
    prompt = await g.cmd("campaign leave", campaign=str(cid))
    await g.restart(prompt, "Confirm")
    assert not g.has("campaign_cast", character_id=amber, status="active")


async def mixed(g):
    """A public invitation and a named combatant still work when just the starter is in the cast."""
    n, gun = armed(g, "Hazel", "hero", "peashooter")
    await g.cmd("campaign create", name="Bridge", who=GM)
    for command in ("gm invite", "gm remove", "gm assistant", "gm channel", "gm panel", "gm rename", "gm end"):
        await g.autocomplete(command, "campaign", "", who=GM)
    await g.cmd("gm invite", player=player(g), who=GM)
    await g.cmd("campaign join", sheet=str(n))
    await g.cmd("test", subject="Spark", sheet=n, opposed=True, feed=(8, 6))
    await g.cmd("answer", contest=g.last("contests", "contest_id"), subject="Spark", who="peer", feed=(7, 6))
    assert g.has("tests", character_id=g.number("Birch"))
    await g.cmd("combatant new", name="Grub", wounds=6, role="Pawn", armour="2", dodge=25)
    grub = g.number("Grub")
    post = await attack(g, n, gun, grub, 1, 1, 1, 1, 2, 1, volley="advantage")
    result = await g.press(post, "No defence")
    await g.press(result.private(), "Grub · Apply")
    settled(g, "attack", grub, critical=True)


async def roster(g):
    """An old review cannot admit a replacement. A GM can deny, approve and remove."""
    await g.cmd("campaign create", name="Bridge", who=GM)
    await g.cmd("combatant new", name="Grub", wounds=9, role="Pawn")
    await g.cmd("sheet", name="Draft")
    await g.autocomplete("campaign join", "sheet", "")
    for name in ("Grub", "Draft"):
        await g.cmd("campaign join", sheet=str(g.number(name)))
        assert g.shows("combatant")
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
    await g.cmd("gm rename", name="Tower", who="peer")
    await g.cmd("campaign join", sheet=str(g.number("Amber")))
    old = await g.cmd("gm panel", player=player(g), who="peer")
    await g.cmd("campaign join", sheet=str(g.number("Amber")))
    await g.press(old, "Approve", who="peer")
    assert not g.has("campaign_cast", status="active")
    review = await g.cmd("gm panel", player=player(g), who="peer")
    denial = await g.press(review, "Deny", who="peer")
    resume = await g.restart(denial, "Confirm", who="peer")
    again = await g.press(resume, "Resume", who="peer")
    await g.press(again, "Confirm", who="peer")
    assert not g.has("campaign_people", status="requested")
    await g.cmd("campaign join", sheet=str(g.number("Amber")))
    panel = await g.cmd("gm panel", who=GM)
    review = await g.press(panel, "Review a request", who=GM, value=str(g.uid("hero")))
    await g.press(review, "Approve", who=GM)
    assert g.has("campaign_cast", status="active")
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=False, who=GM)
    await g.cmd("gm rename", name="Tower", who=GM)
    prompt = await g.cmd("gm remove", player=player(g), reason="Away", who=GM)
    await g.press(prompt, "Confirm", who=GM)
    assert not g.has("campaign_cast", status="active")
    await g.cmd("campaign join", sheet=str(g.number("Amber")))
    await g.cmd("gm invite", player=player(g), who=GM)
    assert g.has("campaign_cast", status="active")
    await g.press(await g.cmd("gm end", who=GM), "Confirm", who=GM)
    assert not g.has("campaign_cast", status="active") and not g.has("campaign_links")


async def missing(g):
    """A player can delete a pending sheet. A GM can still dismiss the request."""
    await panel(g)
    prompt = await g.press(await g.cmd("sheet", sheet=g.number("Amber")), "Delete")
    await g.press(prompt, "Confirm")
    opened = await g.cmd("gm panel", player=player(g), who=GM)
    assert g.shows("missing")
    denied = await g.press(opened, "Deny", who=GM)
    await g.press(denied, "Confirm", who=GM)
    assert not g.has("campaign_people", status="requested")


async def panel(g):
    if g.has("campaign_links"):
        await g.press(await g.cmd("gm end", who=GM), "Confirm", who=GM)
    await g.cmd("campaign create", name="Gate", who=GM)
    await g.cmd("campaign join", sheet=str(g.number("Amber")))
    return await g.cmd("gm panel", who=GM)


async def review(g):
    return await g.press(await panel(g), "Review a request", who=GM, value=str(g.uid("hero")))


async def denial(g):
    return await g.press(await review(g), "Deny", who=GM)


async def resume(g):
    return await g.restart(await denial(g), "Confirm", who=GM)


async def end(g):
    await panel(g)
    return await g.cmd("gm end", who=GM)


async def leave(g):
    await panel(g)
    await g.cmd("gm invite", player=player(g), who=GM)
    return await g.cmd("campaign leave")


async def remove(g):
    await panel(g)
    return await g.cmd("gm remove", player=player(g), who=GM)


async def control(g, reach, key):
    """An outsider, the GM twice, then a used and an untouched screen after restart."""
    value = str(g.uid("hero")) if reach == panel else None
    await five(g, reach, key, value=value, owner="hero" if reach == leave else GM)


async def seated(g):
    await g.cmd("campaign create", name="Bridge", who=GM)
    await g.cmd("gm invite", player=player(g), who=GM)
    await g.cmd("campaign join", sheet=str(g.number("Amber")))
    return g.last("campaign_records", "campaign_id")


async def pay(g, post, who, sheet, campaign):
    before = g.last("im_sheets", "fate_now", character_id=sheet)
    await g.press(post, ADD, who=who)
    assert g.last("im_sheets", "fate_now", character_id=sheet) == before - 1
    row = g.db.execute("SELECT campaign_id FROM events WHERE character_id=? AND pays IS NOT NULL "
                       "ORDER BY event_id DESC LIMIT 1",
                       (sheet,)).fetchone()
    assert row and row[0] == campaign


async def spend(g, change):
    """Spend from the original post after the table changes."""
    sheet = g.number("Amber")
    if change == "join":
        await g.cmd("campaign create", name="Bridge", who=GM)
        await g.cmd("gm invite", player=player(g), who=GM)
        campaign = None
    else:
        campaign = await seated(g)
        if change == "link":
            await g.cmd("gm channel", link=False, who=GM)
            campaign = None
    post = await g.cmd("test", subject="Spark", feed=(8, 6))
    number = g.last("tests", "test_id")
    if change == "join":
        await g.cmd("campaign join", sheet=str(sheet))
    elif change == "leave":
        await g.press(await g.cmd("campaign leave"), "Confirm")
    elif change == "remove":
        await g.press(await g.cmd("gm remove", player=player(g), who=GM), "Confirm", who=GM)
    else:
        await g.cmd("gm channel", link=change == "link", who=GM)
    await pay(g, post, "hero", sheet, campaign)
    assert g.db.execute("SELECT campaign_id FROM tests WHERE test_id=?", (number,)).fetchone()[0] == campaign
    if change == "leave":
        fresh = await g.cmd("rolls", number=number)
        fixed = await g.fill(await g.press(fresh, "Set added SL"), "1")
        rerolled = await g.press(fixed, REROLL, feed=(7, 6))
        prompt = await g.fill(await g.press(rerolled, BURN), "7")
        await g.restart(prompt, "Confirm")
        assert g.last("im_sheets", "fate_total", character_id=sheet) == 8


async def orders(g, first, second):
    cid = await seated(g)
    await g.cmd("test", subject="Spark", opposed=True, feed=(8, 6), who=first)
    await g.cmd("answer", contest=g.last("contests", "contest_id"), subject="Spark", who=second, feed=(7, 6))
    await g.press(await g.cmd("gm end", who=GM), "Confirm", who=GM)
    for who, name, campaign in (("peer", "Birch", None), ("hero", "Amber", cid)):
        sheet = g.number(name)
        number = g.last("tests", "test_id", character_id=sheet)
        fresh = await g.cmd("rolls", number=number, who=who)
        assert all(fresh.has(key) for key in ("Set added SL", REROLL, ADD, BURN))
        await pay(g, fresh, who, sheet, campaign)


async def burn(g):
    """An old form opener survives Join. The same payment quote survives Leave and restart."""
    await g.cmd("campaign create", name="Bridge", who=GM)
    await g.cmd("gm invite", player=player(g), who=GM)
    old = await g.cmd("test", subject="Spark", feed=(8, 6))
    sheet = g.number("Amber")
    await g.cmd("campaign join", sheet=str(sheet))
    prompt = await g.fill(await g.press(old, BURN), "7")
    await g.press(await g.cmd("campaign leave"), "Confirm")
    await g.restart(prompt, "Confirm")
    assert g.has("im_sheets", character_id=sheet, fate_total=8)
    assert g.db.execute("SELECT campaign_id FROM events WHERE paid_test_id IS NOT NULL").fetchone()[0] is None


async def unlink(g):
    await seated(g)
    old = await g.cmd("test", subject="Spark", opposed=True, feed=(8, 6))
    number = g.last("tests", "test_id")
    contest = g.last("contests", "contest_id")
    assert await g.autocomplete("answer", "contest", "", who="peer")
    await g.cmd("gm channel", link=False, who=GM)
    assert not await g.autocomplete("answer", "contest", "", who="peer")
    fresh = await g.cmd("rolls", number=number, who="peer")
    assert fresh.get(ANSWER)[2].disabled and g.shows("no longer linked")
    await g.press(old, ANSWER, who="peer")
    assert g.shows("no longer linked")
    await g.cmd("answer", contest=contest, subject="Spark", who="peer")
    assert g.shows("no longer linked") and g.has("contests", state="open")
    await g.cmd("gm channel", link=True, who=GM)
    await g.press(await g.cmd("campaign leave"), "Confirm")
    await g.cmd("answer", contest=contest, subject="Spark", who="peer", feed=(7, 6))
    assert g.has("contests", state="answered")


async def standalone(g):
    """Linking a formerly standalone invitation never turns it into a campaign invitation."""
    old = await g.cmd("test", subject="Spark", opposed=True, feed=(8, 6), who="peer")
    cid = await seated(g)
    assert await g.autocomplete("answer", "contest", "")
    form = await g.press(old, ANSWER)
    await g.fill(form, "Spark", "", feed=(7, 6))
    assert g.has("contests", state="answered")
    assert g.has("tests", character_id=g.number("Amber"), campaign_id=cid)


async def armed_cast(g, weapon):
    hazel, item = armed(g, "Hazel", "hero", weapon)
    await g.cmd("campaign create", name="Bridge", who=GM)
    await g.cmd("gm invite", player=player(g), who=GM)
    await g.cmd("campaign join", sheet=str(hazel))
    assert g.has("campaign_cast", character_id=hazel, status="active")
    return hazel, item


def no_placeholders(g, posts):
    assert not posts.has("~Closed.") and not g.shows("no longer linked")


async def answered(g):
    """After End both players can still take their own part of an answered attack."""
    hazel, weapon = await armed_cast(g, "brolly")
    willow, _ = armed(g, "Willow", "peer", "brolly")
    await g.cmd("gm invite", player=player(g, "peer"), who=GM)
    await g.cmd("campaign join", sheet=str(willow), who="peer")
    await g.cmd("test", subject="Spark", sheet=willow, who="peer", feed=(5, 5))
    post = await attack(g, hazel, weapon, willow, 3, 3, 5, 7, 3, 4)
    result = await g.press(post, "Oppose: Brolly", who="peer", feed=(2, 2))
    cid = g.last("campaign_records", "campaign_id")
    number = g.last("tests", "test_id")
    assert g.has("tests", test_id=number, character_id=willow, campaign_id=cid)
    await g.press(await g.cmd("gm end", who=GM), "Confirm", who=GM)
    await g.cmd("campaign info")
    assert g.shows("linked here has ended") and not g.shows("No campaign")
    fresh = await g.press(result, ADD, who="peer")
    no_placeholders(g, fresh)
    remaining = await g.press(fresh, "Apply", who="peer")
    settled(g, "attack", willow)
    assert not remaining.get("Apply the blow back")[2].disabled
    await g.press(remaining, "Apply the blow back")
    settled(g, "attack_back", hazel)
    no_placeholders(g, await g.cmd("rolls", number=number))


async def unaware(g, change):
    """A named target outside the campaign can apply once, including from the old post."""
    hazel, gun = await armed_cast(g, "peashooter")
    willow = g.sheet("Willow", who="peer", Sp=40)
    await g.cmd("test", subject="Spark", sheet=willow, who="peer", feed=(5, 5))
    post = await attack(g, hazel, gun, willow, 2, 2, 4, 1, 5, 1, unaware=True, location="Banner")
    number = g.last("tests", "test_id")
    if change == "end":
        await g.press(await g.cmd("gm end", who=GM), "Confirm", who=GM)
        pending = await g.cmd("rolls", number=number, who="peer")
        no_placeholders(g, pending)
        assert all(not pending.get(k)[2].disabled for k in ("Apply", "Decline"))
    await g.press(post, "Apply", who="peer")
    settled(g, "attack", willow)
    if change == "unlink":
        await g.cmd("gm channel", link=False, who=GM)
        await g.cmd("campaign info")
        assert g.shows("No campaign is linked here")
    no_placeholders(g, await g.cmd("rolls", number=number, who="peer"))
    no_placeholders(g, await g.press(post, "Apply", who="peer"))
    assert g.shows("already applied")


async def card(g):
    """Losing the link greys real answers without exposing the missing weapon damage option."""
    hazel, weapon = await armed_cast(g, "brolly")
    await g.cmd("combatant new", name="Grub", wounds=9, role="Pawn", melee=50, who="peer")
    post = await attack(g, hazel, weapon, g.number("Grub"), 3, 3, 5, 7, 3, 4)
    assert post.has("No defence") and not post.has("Oppose: its weapon")
    await g.cmd("gm channel", link=False, who=GM)
    fresh = await g.cmd("rolls", number=g.last("tests", "test_id"), who="peer")
    assert fresh.get("No defence")[2].disabled and not fresh.has("Oppose: its weapon")
    await g.press(post, "No defence", who="peer")
    assert g.shows("no longer linked") and g.has("contests", state="open")
    await g.cmd("gm channel", link=True, who=GM)

    async def private_answer(g):
        if not g.has("contests", state="open"):
            await attack(g, hazel, weapon, g.number("Grub"), 3, 3, 5, 7, 3, 4)
        return await g.cmd("rolls", number=g.last("tests", "test_id"), who="peer")

    await five(g, private_answer, "No defence", other="hero", owner="peer")
    assert g.has("contests", state="answered")


async def cancelled(g):
    original = await denial(g)
    copies = []
    for _ in range(2):
        prompt = await g.restart(original, "Confirm", who=GM)
        copies.append(await g.press(prompt, "Resume", who=GM))
    await g.press(copies[0], "Cancel", who=GM)
    await g.press(copies[1], "Confirm", who=GM)
    assert g.shows("already cancelled") and g.has("campaign_people", status="requested")


async def stale(g, change):
    await panel(g)
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
    card = await g.cmd("gm panel", player=player(g), who="peer")
    if change == "role":
        await g.cmd("gm assistant", player=player(g, "peer"), enabled=False, who=GM)
    else:
        await g.cmd("campaign join", sheet=str(g.number("Amber")))
    await g.press(card, "Deny", who="peer")
    assert not g.has("question_records", kind="console", status="open")
    assert g.shows("no longer active" if change == "role" else "changed or closed")


async def identity(g):
    card = await review(g)
    assert g.shows("Gate") and g.shows("Amber") and g.shows("#")
    restored = await g.restart(card, "Deny", who=GM)
    assert g.shows("Gate") and g.shows("Amber") and g.shows("#")
    ask = await g.press(restored, "Deny", who=GM)
    assert g.shows("Gate") and g.shows("Amber") and g.shows("#")
    again = await g.restart(ask, "Confirm", who=GM)
    assert g.shows("Gate") and g.shows("Amber") and g.shows("#")
    await g.press(again, "Resume", who=GM)
    assert g.shows("Gate") and g.shows("Amber") and g.shows("#")


async def other(g):
    await g.cmd("campaign create", name="Bridge", who=GM)
    await g.cmd("gm invite", player=player(g, "peer"))
    assert g.shows("Only a GM") and not g.shows("add `campaign`")
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
    await g.cmd("campaign create", name="Harbor", link_channel=False, who="peer")
    cid = g.last("campaign_records", "campaign_id")
    await g.cmd("gm rename", name="Tower", who="peer")
    assert g.has("campaign_records", name="Harbor") and g.shows("add `campaign`")
    await g.cmd("gm rename", name="Tower", campaign=str(cid), who="peer")
    assert g.has("campaign_records", campaign_id=cid, name="Tower")


async def quiet(g):
    await g.cmd("campaign create", name="Quiet", link_channel=False, who=GM)
    cid = g.last("campaign_records", "campaign_id")
    assert g.shows("campaign:") and g.shows("announc")
    await g.cmd("gm invite", player=player(g), who=GM)
    assert g.shows("campaign:") and not g.shows("couldn’t notify")
    await g.cmd("campaign join", sheet=str(g.number("Amber")))
    assert g.shows("number")
    assert await g.autocomplete("campaign join", "campaign", "")
    assert not await g.autocomplete("campaign join", "campaign", "", who="peer")
    await g.cmd("campaign join", sheet=str(g.number("Amber")), campaign=str(cid))
    assert g.has("campaign_cast", campaign_id=cid, status="active")
    assert not await g.autocomplete("campaign join", "campaign", "")


async def choices(g):
    page = await g.cmd("sheet", sheet=g.number("Amber"))
    prompt = await g.press(page, "Delete")
    await seated(g)
    await g.press(prompt, "Confirm")
    assert g.shows("/campaign leave campaign:") and g.has("characters", character_id=g.number("Amber"))
    assert not g.shows("no longer available")
    assert sum((m.get("content") or "").count("Delete is off") for m in g.line["messages"]) == 1
    g.sheet("Jasper")
    assert not await g.autocomplete("campaign join", "sheet", "")
    assert not await g.autocomplete("campaign leave", "campaign", "", who=GM)
    await g.cmd("campaign create", name="Harbor", link_channel=False, who=GM)
    cid = g.last("campaign_records", "campaign_id")
    assert not await g.autocomplete("campaign join", "sheet", "Amber", campaign=str(cid))
    assert await g.autocomplete("campaign join", "sheet", "Jasper", campaign=str(cid))
    await g.cmd("gm assistant", player=player(g), enabled=True, campaign=str(cid), who=GM)
    assert not await g.autocomplete("campaign join", "sheet", "", campaign=str(cid))


def register(add):
    for change in ("join", "leave", "remove", "unlink", "link"):
        add("spend." + change, spend, change)
    add("orders.cast", orders, "hero", "peer")
    add("orders.outside", orders, "peer", "hero")
    add("answered", answered)
    add("unaware.end", unaware, "end")
    add("unaware.unlink", unaware, "unlink")
    add("card", card)
    add("stale.role", stale, "role")
    add("stale.request", stale, "request")
    for case in (burn, unlink, standalone, cancelled, identity, other, quiet, choices):
        add(case.__name__, case)
    add("table", table)
    add("mixed", mixed)
    add("missing", missing)
    add("roster", roster)
    for reach, keys in ((panel, ("Review a request",)), (review, ("Approve", "Deny", "Back")),
                        (denial, ("Confirm", "Cancel")), (resume, ("Resume",)), (end, ("Confirm", "Cancel")),
                        (leave, ("Confirm", "Cancel")), (remove, ("Confirm", "Cancel"))):
        for key in keys:
            add(reach.__name__ + "." + key.split()[0].lower(), control, reach, key)
