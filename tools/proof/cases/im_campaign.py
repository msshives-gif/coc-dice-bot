"""Campaigns, with the same invented players and sheets as the rest of the game."""
from types import SimpleNamespace

from cases.im_controls import five
from cases.im_attacks import armed, attack, settled
from cases.im_contests import ANSWER
from cases.im_tests import ADD, BURN, REROLL
from cases.im_talents import take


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
    assert g.shows("GM awards XP and starts the session")
    assert g.shows("For a sheet in no campaign, use /xp award")
    assert g.shows("For a sheet in no campaign, use /fate session") and not g.shows("/fate session resets")
    await g.cmd("help", who=GM)
    assert g.shows("/gm remove") and g.shows("/gm award-all") and g.shows("/gm fumble")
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
    assert g.shows("Lantern") and g.shows(f"/sheet sheet:{amber} ")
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
    assert g.shows("Amber")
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


async def pair(g):
    cid = await seated(g)
    await g.cmd("gm invite", player=player(g, "peer"), who=GM)
    await g.cmd("campaign join", sheet=str(g.number("Birch")), who="peer")
    return cid


async def awards(g):
    n, other = g.number("Amber"), g.number("Birch")
    old = await g.cmd("xp award", sheet=n, amount=33)
    cid = await pair(g)
    await g.press(old, "Confirm")
    assert g.shows(str(g.uid(GM))) and not g.has("im_xp_log", character_id=n)
    await g.cmd("xp award", sheet=n, amount=13)
    assert g.shows(str(g.uid(GM))) and g.shows("Bridge")
    ask = await g.cmd("gm award", sheet=n, amount=17, reason="Scouting", who=GM)
    assert g.shows("Amber") and not g.shows("Birch")
    await g.restart(ask, "Confirm", who=GM)
    assert g.shows("Scouting") and g.shows(str(g.uid(GM)))
    assert g.has("im_sheets", character_id=n, xp_earned=17)
    assert g.has("im_sheets", character_id=other, xp_earned=0)
    ask = await g.cmd("gm award-all", amount=27, reason="Safe return", who=GM)
    assert g.shows("Amber") and g.shows("Birch") and g.shows("27 XP")
    await g.press(ask, "Confirm", who=GM)
    for sheet, earned in ((n, 44), (other, 27)):
        assert g.has("im_sheets", character_id=sheet, xp_earned=earned)
        assert g.has("events", character_id=sheet, campaign_id=cid, reason="Safe return",
                     actor=str(g.uid(GM)), authority="keeper")
    row = await g.section(n, "XP log", 2)
    assert row.get("Take back")[2].disabled and g.shows("Safe return") and g.shows("Scouting")
    ask = await g.cmd("gm take-back", sheet=n, who=GM)
    await g.press(ask, "Confirm", who=GM)
    assert g.has("im_sheets", character_id=n, xp_earned=17)
    assert g.has("im_xp_log", character_id=n, refund_of=2, amount=-27)
    await g.press(await g.cmd("xp manual", amount=12, sheet=n, reason="Maps"), "Confirm")
    await g.cmd("gm take-back", sheet=n, who=GM)
    assert g.shows("Only 5 XP") and g.has("im_sheets", character_id=n, xp_spent=12)


async def refresh(g):
    n, other = g.number("Amber"), g.number("Birch")
    await g.press(await take(g, "Knotter", source="role"), "Mark used")
    assert g.has("im_talents", character_id=n, used=1)
    await seated(g)
    g.fixture("fate", "Amber", 7, 2, 3)
    g.fixture("fate", "Birch", 8, 4, 1)
    await g.cmd("fate session", sheet=n)
    assert g.shows(str(g.uid(GM)))
    await g.cmd("test", subject="Spark", sheet=n, opposed=True, feed=(8, 6))
    ask = await g.cmd("gm session", who=GM)
    await g.cmd("gm invite", player=player(g, "peer"), who=GM)
    await g.cmd("campaign join", sheet=str(other), who="peer")
    again = await g.press(ask, "Confirm", who=GM)
    assert g.shows("Amber") and g.shows("Birch") and not g.has("events", kind="session")
    await g.restart(again, "Confirm", who=GM)
    assert g.has("im_sheets", character_id=n, fate_now=7, fate_total=7, fate_extra=3)
    assert g.has("im_sheets", character_id=other, fate_now=8, fate_total=8, fate_extra=1)
    assert g.has("im_talents", character_id=n, used=0)
    await g.cmd("sheet", sheet=n)
    assert g.shows("Ready again")
    await g.cmd("sheet", sheet=other, who="peer")
    assert g.shows("New session") and g.shows("4 → 8")


async def injuries(g):
    n = g.sheet()
    await g.cmd("campaign create", name="Bridge", who=GM)
    await g.cmd("gm invite", player=player(g), who=GM)
    await g.cmd("campaign join", sheet=str(n))
    await g.cmd("wound damage", sheet=n, amount=2)
    await g.cmd("condition add", sheet=n, name="Puzzled")
    await g.cmd("gm damage", who=GM, sheet=n, amount=3)
    assert g.has("im_sheets", character_id=n, wounds=5) and g.shows(str(g.uid(GM)))
    await g.cmd("gm heal", who=GM, sheet=n, amount=1)
    assert g.has("im_sheets", character_id=n, wounds=4)
    await g.cmd("gm remove-condition", who=GM, sheet=n, name="Puzzled")
    assert not g.has("im_conditions", character_id=n, name="Puzzled")
    await g.cmd("gm critical", who=GM, sheet=n, location="Banner", feed=(4,))
    wound = g.last("im_critical_wounds", "critical_id")
    await g.cmd("gm treat", who=GM, sheet=n, critical=wound)
    assert g.has("im_critical_wounds", character_id=n, treated=1)
    await g.cmd("gm fumble", who=GM, sheet=n, feed=(4,))
    assert g.has("events", character_id=n, kind="fumble", authority="keeper")
    cid = g.last("campaign_records", "campaign_id")
    assert g.shows(f"/gm condition sheet:{n} campaign:{cid}") and g.shows(f"/condition add sheet:{n}")
    await g.cmd("gm assistant", who=GM, player=player(g, "peer"), enabled=True)
    await g.cmd("gm condition", who="peer", sheet=n, name="Puzzled", step="Humming", source="Fog", until="Dawn")
    assert g.has("events", character_id=n, kind="condition", authority="assistant")
    await g.cmd("sheet", sheet=n)
    assert g.shows(str(g.uid("peer"))) and g.shows("Puzzled")


async def source(g):
    n = g.number("Amber")
    await seated(g)
    assert any(m["kind"] == "channel" and not m["private"] for m in g.line["messages"])
    await g.cmd("condition add", sheet=n, name="Puzzled", step="Humming", source="Old tower")
    await g.cmd("gm condition", who=GM, sheet=n, name="Puzzled", step="Humming", source="Ruins")
    assert g.shows("Ruins") and not g.shows("Old tower") and not g.shows("stays as it is")
    assert any(not m["private"] and "Ruins" in m["content"] for m in g.line["messages"])
    await g.cmd("gm remove-condition", who=GM, sheet=n, name="Puzzled")
    await g.press(await g.cmd("sheet", sheet=n), "GM changes")
    assert g.shows("Ruins")


async def settled_awards(g):
    """Neither a retained receipt nor a recovered one follows a former player to a new sheet name."""
    n = g.number("Amber")
    cid = await seated(g)
    await g.cmd("gm assistant", who=GM, player=player(g, "peer"), enabled=True)
    one = await g.cmd("gm award", sheet=n, amount=13, reason="Ferry", who="peer")
    await g.press(one, "Confirm", who="peer")
    group = await g.cmd("gm award-all", amount=11, reason="Dock", who="peer")
    await g.press(group, "Confirm", who="peer")
    await g.cmd("gm assistant", who=GM, player=player(g, "peer"), enabled=False)
    await g.press(await g.cmd("campaign leave"), "Confirm")
    g.fixture("rename", "Amber", "Pearl")
    for prompt in (one, group):
        await g.press(prompt, "Confirm", who="peer")
        assert g.shows("already saved") and not g.shows("Pearl")
        await g.restart(prompt, "Confirm", who="peer")
        assert g.shows("already saved") and not g.shows("Pearl")
    assert g.has("im_sheets", character_id=n, xp_earned=24)
    g.at(939)
    await g.cmd("campaign create", name="Other", who="peer")
    await g.cmd("gm invite", player=player(g), who="peer")
    await g.cmd("campaign join", sheet=str(n))
    await g.cmd("gm take-back", sheet=n, who="peer")
    assert g.shows(f"Campaign #{cid}") and g.shows("no campaign")
    row = await g.section(n, "XP log", 2)
    assert row.get("Take back")[2].disabled and g.shows(f"Campaign #{cid}") and not g.shows("Your GMs")


async def withdrawn(g):
    n = g.number("Amber")
    await seated(g)
    await g.cmd("gm assistant", who=GM, player=player(g, "peer"), enabled=True)
    ask = await g.cmd("gm award", sheet=n, amount=17, reason="Hike", who="peer")
    await g.cmd("gm assistant", who=GM, player=player(g, "peer"), enabled=False)
    await g.restart(ask, "Confirm", who="peer")
    assert g.shows("current GM") and not g.has("im_xp_log", character_id=n)
    ask = await g.cmd("gm award", sheet=n, amount=12, reason="Harbor", who=GM)
    await g.press(await g.cmd("campaign leave"), "Confirm")
    await g.press(ask, "Confirm", who=GM)
    assert g.shows("active cast") and not g.has("im_xp_log", character_id=n)
    await g.cmd("gm condition", who=GM, sheet=n, name="Puzzled")
    assert g.shows("active cast") and not g.has("im_conditions", character_id=n)
    await g.press(await g.cmd("xp award", sheet=n, amount=14), "Confirm")
    assert g.has("im_sheets", character_id=n, xp_earned=14)


async def boundaries(g):
    cid = await seated(g)
    n = g.number("Amber")
    await g.cmd("campaign create", name="Harbor", link_channel=False, who="peer")
    other = g.last("campaign_records", "campaign_id")
    assert not await g.autocomplete("gm damage", "sheet", "", who="peer")
    await g.cmd("gm condition", sheet=n, name="Puzzled", who="peer")
    assert g.shows("add `campaign`")
    await g.cmd("gm condition", sheet=n, name="Puzzled", who="peer", campaign=str(other))
    assert g.shows("active cast") and not g.has("im_conditions", character_id=n)
    await g.cmd("gm sheet", sheet=n, who="peer", campaign=str(cid))
    assert not g.shows("Amber")
    g.at(969)
    await g.cmd("gm condition", sheet=n, name="Puzzled", who=GM, campaign=str(cid))
    assert g.shows("Puzzled") and all(m["private"] for m in g.line["messages"])
    assert g.shows("isn’t linked") and g.shows("owner")
    page = await g.cmd("sheet", sheet=n)
    assert g.shows("Latest GM change") and g.shows(str(g.uid(GM)))
    await g.press(page, "GM changes")
    assert g.shows("Puzzled") and g.shows("Amber") and g.shows("<t:")


async def read_only(g):
    n = g.number("Amber")
    menu = await g.press(await g.cmd("sheet", sheet=n), "Edit")
    await g.fill(await g.press(menu, "Character details"), "Amber", "left", "Quiet plans", "Private maps")
    assert g.has("im_sheets", character_id=n, notes="Private maps")
    await g.press(await g.cmd("xp award", sheet=n, amount=23), "Confirm")
    await g.press(await g.cmd("xp manual", sheet=n, amount=3, reason="Secret map"), "Confirm")
    await seated(g)
    page = await g.cmd("gm sheet", sheet=n, who=GM)
    assert g.shows("Amber") and all(m["private"] for m in g.line["messages"])
    while True:
        assert not page.has("Edit") and not page.has("Delete")
        assert not g.shows("Private maps") and not g.shows("Quiet plans")
        if page.has("XP log"):
            log = await g.press(page, "XP log", who=GM)
            log = await g.press(log, g.r.MENU, value=2, who=GM)
            assert g.shows("3 XP") and not g.shows("Secret map") and not log.has("Take back")
            assert not log.has("Spend XP") and not log.has("Talent")
            page = await g.press(log, "View sheet", who=GM)
        if not page.has("Next"):
            break
        page = await g.press(page, "Next", who=GM)
    await g.press(await g.cmd("campaign leave"), "Confirm")
    await g.press(page, "Previous", who=GM)
    assert not g.shows("Amber")


async def gm_control(g, key):
    await seated(g)

    async def reach(g):
        return await g.cmd("gm award-all", amount=18, reason="Return", who=GM)
    await five(g, reach, key, owner=GM)


async def log_controls(g):
    n = g.number("Amber")
    await seated(g)
    await g.cmd("gm condition", sheet=n, name="Puzzled", who=GM)

    async def sheet(g):
        return await g.cmd("sheet", sheet=n)

    async def log(g):
        return await g.press(await sheet(g), "GM changes")

    await five(g, sheet, "GM changes")
    await five(g, log, "View sheet")
    await five(g, log, g.r.MENU, value=1)


async def blocked(g):
    await pair(g)
    n = g.number("Amber")
    ask = await g.cmd("gm session", who=GM)
    g.fixture("finished", "Birch", 0)
    await g.press(ask, "Confirm", who=GM)
    assert g.shows("Birch") and g.shows("/campaign info") and not g.has("events", kind="session")
    await g.cmd("gm award-all", amount=34, reason="Trip", who=GM)
    assert g.shows("Birch") and not g.has("im_xp_log", character_id=n)
    g.fixture("finished", "Birch", 1)
    ask = await g.cmd("gm award-all", amount=34, reason="Trip", who=GM)
    await g.cmd("gm channel", link=False, who=GM)
    await g.restart(ask, "Confirm", who=GM)
    assert g.shows("link here changed") and not g.has("im_xp_log", character_id=n)
    ask = await g.cmd("gm session", who=GM)
    await g.press(await g.cmd("gm end", who=GM), "Confirm", who=GM)
    assert g.shows("No place is linked")
    await g.restart(ask, "Confirm", who=GM)
    assert g.shows("no longer active") and not g.has("events", kind="session")


async def assistant(g):
    n = g.number("Amber")
    cid = await seated(g)
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
    for cmd in ("award-all", "session"):
        assert await g.autocomplete("gm " + cmd, "campaign", "", who="peer")
    for cmd in ("award", "take-back", "sheet", "damage", "heal", "critical", "treat", "fumble",
                "condition", "remove-condition"):
        assert await g.autocomplete("gm " + cmd, "sheet", "", who="peer", campaign=str(cid))
        assert await g.autocomplete("gm " + cmd, "campaign", "", who="peer")
    for cmd, option in (("condition", "name"), ("condition", "step"), ("remove-condition", "name"),
                        ("damage", "location"), ("critical", "location")):
        assert await g.autocomplete("gm " + cmd, option, "", who="peer", sheet=n)
    await g.cmd("gm award", sheet=n, amount=5, reason=" ", who="peer")
    assert g.shows("Give a reason")
    await g.cmd("xp award", sheet=n, amount=7)
    assert all(g.shows(str(g.uid(who))) for who in ("peer", GM))
    await g.press(await g.cmd("gm award", sheet=n, amount=22, reason="Trip", who=GM), "Confirm", who=GM)
    await g.press(await g.cmd("gm take-back", sheet=n, who="peer"), "Confirm", who="peer")
    assert g.has("im_xp_log", character_id=n, refund_of=1, amount=-22)
    await g.cmd("gm take-back", sheet=n, who="peer")
    assert g.shows("XP log")
    await g.cmd("campaign create", name="Wind", link_channel=False)
    await g.cmd("gm session", campaign=str(g.last("campaign_records", "campaign_id")))
    assert g.shows("no characters")
    await g.cmd("gm session")
    assert g.shows("add `campaign`") and not g.has("events", kind="session")
    await g.cmd("fate session", sheet=n)
    assert g.shows("Bridge") and g.shows(str(g.uid(GM)))


async def heal(g):
    n = g.sheet(wounds=19)
    await g.cmd("campaign create", name="Bridge", who=GM)
    await g.cmd("gm invite", player=player(g), who=GM)
    await g.cmd("campaign join", sheet=str(n))
    await g.cmd("condition add", sheet=n, name="Damp")
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
    prompt = await g.cmd("gm heal", sheet=n, amount=4, who="peer")
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=False, who=GM)
    await g.press(prompt, "Confirm", who="peer")
    assert g.shows("current GM") and g.has("im_sheets", character_id=n, wounds=19)
    prompt = await g.cmd("gm heal", sheet=n, amount=4, who=GM)
    await g.restart(prompt, "Confirm", who=GM)
    assert g.has("im_sheets", character_id=n, wounds=15)


def register(add):
    add("powers.settled_awards", settled_awards)
    add("powers.source", source)
    for case in (awards, refresh, injuries, withdrawn, boundaries, read_only, log_controls, blocked, assistant, heal):
        add("powers." + case.__name__, case)
    for key in ("Confirm", "Cancel"):
        add("powers." + key.lower(), gm_control, key)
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
