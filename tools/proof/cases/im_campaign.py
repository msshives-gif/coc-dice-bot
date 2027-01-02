"""Campaigns, with the same invented players and sheets as the rest of the game."""
from types import SimpleNamespace

from cases.im_controls import five, five_forms
from cases.im_experience import award, buy, by_hand, talent_card, talent_list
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
    start = await g.cmd("help")
    assert g.shows(f"sheet:{amber}") and not g.shows("/gm remove")
    await g.press(start, g.r.MENU, value="players")
    assert g.shows("/campaign join") and g.shows("In a campaign the GM awards XP and starts the session.")
    assert not g.shows("/gm remove")
    xp = await g.press(start, g.r.MENU, value="xpc")
    await g.press(xp, "Next")
    assert g.shows("For a sheet in no campaign, use /xp award")
    await g.press(start, g.r.MENU, value="fatec")
    assert g.shows("For a sheet in no campaign, use /fate session") and not g.shows("/fate session resets")
    start = await g.cmd("help", who=GM)
    await g.press(start, g.r.MENU, value="gm", who=GM)
    assert g.shows("/gm remove") and g.shows("/gm award") and g.shows("/cast fumble")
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
    assert not g.shows("ended and was unlinked")
    await g.cmd("gm channel", campaign=str(g.last("campaign_records", "campaign_id")), who=GM)
    await g.press(await g.cmd("gm end", who=GM), "Confirm", who=GM)
    await g.cmd("campaign info")
    assert g.shows("ended and was unlinked") and g.shows("Amber") and not g.shows("No campaign")
    await g.autocomplete("campaign leave", "campaign", "")
    prompt = await g.cmd("campaign leave", campaign=str(cid))
    assert g.shows("Amber")
    await g.restart(prompt, "Confirm")
    assert not g.has("campaign_cast", character_id=amber, status="active")


async def help_join(g):
    """The newer sheet plays elsewhere. Only the older one can join, including on the draft card."""
    cast = g.sheet("Jasper")
    await g.cmd("campaign create", name="Harbor", who=GM)
    await g.cmd("gm invite", player=player(g), who=GM)
    await g.cmd("campaign join", sheet=str(cast))
    assert g.has("campaign_cast", character_id=cast, status="active")
    await g.cmd("help")
    assert g.shows(f"sheet:{cast}") and g.shows("Jasper")
    g.at(934)
    await g.cmd("campaign create", name="Bridge", who=GM)
    await g.cmd("help")
    assert g.shows("Amber") and not g.shows("Jasper")
    await g.cmd("sheet", name="Cedar")
    await g.cmd("help")
    assert g.shows("Cedar") and g.shows(f"/campaign join sheet:{g.number('Amber')}") and not g.shows("Jasper")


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
    """Deleting a pending sheet withdraws the request from the GM panel."""
    await panel(g)
    prompt = await g.press(await g.cmd("sheet", sheet=g.number("Amber")), "Delete")
    await g.press(prompt, "Confirm")
    await g.cmd("gm panel", player=player(g), who=GM)
    assert g.shows("no pending request")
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
    assert g.shows("ended and was unlinked") and not g.shows("No campaign")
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
    assert g.shows("Only active members of this campaign" if change == "role" else "changed or closed")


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
    ask = await g.cmd("gm award", everyone=True, amount=27, reason="Safe return", who=GM)
    assert g.shows("Amber") and g.shows("Birch") and g.shows("27 XP")
    await g.press(ask, "Confirm", who=GM)
    for sheet, earned in ((n, 44), (other, 27)):
        assert g.has("im_sheets", character_id=sheet, xp_earned=earned)
        assert g.has("events", character_id=sheet, campaign_id=cid, reason="Safe return",
                     actor=str(g.uid(GM)), authority="keeper")
    row = await g.section(n, "XP log", 2)
    labels = [o.label for o in row.get(g.r.MENU)[2].options]
    assert all("a GM" in label and "UTC" in label and "<@" not in label and "<t:" not in label
               for label in labels)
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
    await g.cmd("cast damage", who=GM, sheet=n, amount=3)
    assert g.has("im_sheets", character_id=n, wounds=5) and g.shows(str(g.uid(GM)))
    await g.cmd("cast heal", who=GM, sheet=n, amount=1)
    assert g.has("im_sheets", character_id=n, wounds=4)
    await g.cmd("cast remove-condition", who=GM, sheet=n, name="Puzzled")
    assert not g.has("im_conditions", character_id=n, name="Puzzled")
    await g.cmd("cast critical", who=GM, sheet=n, location="Banner", feed=(4,))
    wound = g.last("im_critical_wounds", "critical_id")
    await g.cmd("cast treat", who=GM, sheet=n, critical=wound)
    assert g.has("im_critical_wounds", character_id=n, treated=1)
    await g.cmd("cast fumble", who=GM, sheet=n, feed=(4,))
    assert g.has("events", character_id=n, kind="fumble", authority="keeper")
    cid = g.last("campaign_records", "campaign_id")
    assert g.shows(f"/cast condition sheet:{n} campaign:{cid}") and g.shows(f"/condition add sheet:{n}")
    await g.cmd("gm assistant", who=GM, player=player(g, "peer"), enabled=True)
    await g.cmd("cast condition", who="peer", sheet=n, name="Puzzled", step="Humming", source="Fog", until="Dawn")
    assert g.has("events", character_id=n, kind="condition", authority="assistant")
    await g.cmd("sheet", sheet=n)
    assert g.shows(str(g.uid("peer"))) and g.shows("Puzzled")


async def source(g):
    n = g.number("Amber")
    await seated(g)
    assert any(m["kind"] == "channel" and not m["private"] for m in g.line["messages"])
    await g.cmd("condition add", sheet=n, name="Puzzled", step="Humming", source="Old tower")
    await g.cmd("cast condition", who=GM, sheet=n, name="Puzzled", step="Humming", source="Ruins")
    assert g.shows("Ruins") and not g.shows("Old tower") and not g.shows("stays as it is")
    assert any(not m["private"] and "Ruins" in m["content"] for m in g.line["messages"])
    await g.cmd("cast remove-condition", who=GM, sheet=n, name="Puzzled")
    await g.press(await g.cmd("sheet", sheet=n), "GM changes")
    assert g.shows("Ruins")


async def settled_awards(g):
    """Neither a retained receipt nor a recovered one follows a former player to a new sheet name."""
    n = g.number("Amber")
    cid = await seated(g)
    await g.cmd("gm assistant", who=GM, player=player(g, "peer"), enabled=True)
    one = await g.cmd("gm award", sheet=n, amount=13, reason="Ferry", who="peer")
    await g.press(one, "Confirm", who="peer")
    group = await g.cmd("gm award", everyone=True, amount=11, reason="Dock", who="peer")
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
    await g.cmd("cast condition", who=GM, sheet=n, name="Puzzled")
    assert g.shows("active cast") and not g.has("im_conditions", character_id=n)
    await g.press(await g.cmd("xp award", sheet=n, amount=14), "Confirm")
    assert g.has("im_sheets", character_id=n, xp_earned=14)


async def boundaries(g):
    cid = await seated(g)
    n = g.number("Amber")
    await g.cmd("campaign create", name="Harbor", link_channel=False, who="peer")
    other = g.last("campaign_records", "campaign_id")
    assert not await g.autocomplete("cast damage", "sheet", "", who="peer")
    await g.cmd("cast condition", sheet=n, name="Puzzled", who="peer")
    assert g.shows("add `campaign`")
    await g.cmd("cast condition", sheet=n, name="Puzzled", who="peer", campaign=str(other))
    assert g.shows("active cast") and not g.has("im_conditions", character_id=n)
    await g.cmd("gm sheet", sheet=n, who="peer", campaign=str(cid))
    assert not g.shows("Amber")
    g.at(969)
    await g.cmd("cast condition", sheet=n, name="Puzzled", who=GM, campaign=str(cid))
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
        return await g.cmd("gm award", everyone=True, amount=18, reason="Return", who=GM)
    await five(g, reach, key, owner=GM)


async def log_controls(g):
    n = g.number("Amber")
    await seated(g)
    await g.cmd("cast condition", sheet=n, name="Puzzled", who=GM)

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
    await g.cmd("gm award", everyone=True, amount=34, reason="Trip", who=GM)
    assert g.shows("Birch") and not g.has("im_xp_log", character_id=n)
    g.fixture("finished", "Birch", 1)
    ask = await g.cmd("gm award", everyone=True, amount=34, reason="Trip", who=GM)
    await g.cmd("gm channel", link=False, who=GM)
    await g.restart(ask, "Confirm", who=GM)
    assert g.shows("The channel link changed") and not g.has("im_xp_log", character_id=n)
    ask = await g.cmd("gm session", who=GM)
    await g.press(await g.cmd("gm end", who=GM), "Confirm", who=GM)
    assert g.shows("No place is linked")
    await g.restart(ask, "Confirm", who=GM)
    assert g.shows("no longer active") and not g.has("events", kind="session")


async def assistant(g):
    n = g.number("Amber")
    cid = await seated(g)
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
    assert await g.autocomplete("gm award", "campaign", "", who="peer", everyone=True)
    assert await g.autocomplete("gm session", "campaign", "", who="peer")
    for cmd in ("gm award", "gm take-back", "gm sheet", "cast damage", "cast heal", "cast critical",
                "cast treat", "cast fumble", "cast condition", "cast remove-condition"):
        assert await g.autocomplete(cmd, "sheet", "", who="peer", campaign=str(cid))
        assert await g.autocomplete(cmd, "campaign", "", who="peer")
    for cmd, option in (("condition", "name"), ("condition", "step"), ("remove-condition", "name"),
                        ("damage", "location"), ("critical", "location")):
        assert await g.autocomplete("cast " + cmd, option, "", who="peer", sheet=n)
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
    prompt = await g.cmd("cast heal", sheet=n, amount=4, who="peer")
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=False, who=GM)
    await g.press(prompt, "Confirm", who="peer")
    assert g.shows("current GM") and g.has("im_sheets", character_id=n, wounds=19)
    prompt = await g.cmd("cast heal", sheet=n, amount=4, who=GM)
    await g.restart(prompt, "Confirm", who=GM)
    assert g.has("im_sheets", character_id=n, wounds=15)


async def seal(g):
    g.fixture("score", "Amber", "Ti", 39)
    listed = await g.fill(await g.press(await talent_list(g), "Search"), "Guild Seal")
    return await g.pick(listed, "e:guild_seal")


async def waiting(g, entry="lantern_keeper"):
    if not g.has("campaign_cast", status="active"):
        await award(g, 129)
        await seated(g)
    if not g.has("question_records", kind="talent_request", status="open"):
        prompt = await g.press(await seal(g) if entry == "guild_seal" else await talent_card(g, entry), "Take")
        assert g.shows("Only approval spends XP") and not g.shows("Confirm only if")
        await g.press(prompt, "Confirm")
        assert g.shows("waiting for a GM") and g.shows("/gm talents")
        assert not g.has("im_talents", entry=entry)
        assert all("available" not in (m.get("content") or "") for m in g.line["messages"] if not m["private"])
    return g.last("question_records", kind="talent_request", key="question_id")


async def order(g, way):
    n = g.number("Amber")
    key = await waiting(g)
    if way in ("assistant", "revoke"):
        await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
        review = await g.cmd("gm talents", who="peer")
        if way == "revoke":
            await g.cmd("gm assistant", player=player(g, "peer"), enabled=False, who=GM)
            await g.press(review, "Approve", who="peer")
            assert g.has("question_records", question_id=key, status="open")
        else:
            await g.restart(review, "Approve", who="peer")
            assert g.has("im_sheets", character_id=n, xp_spent=43)
            assert g.has("events", kind="xp_spend", character_id=n, authority="assistant")
            return
    review = await g.cmd("gm talents", request=key, who=GM)
    assert g.shows("Lantern Keeper") and g.shows("GM to check")
    if way in ("refuse", "spent"):
        kept = await g.cmd("xp requests", request=key)
    if way == "refuse":
        await g.fill(await g.press(review, "Refuse", who=GM), "Wait for the festival", who=GM)
        await g.cmd("sheet", sheet=n)
        assert g.shows("Wait for the festival")
        await g.press(kept, "Withdraw")
        assert g.shows("Refused") and g.shows("Wait for the festival")
    elif way == "withdraw":
        await talent_card(g, "lantern_keeper")
        assert g.shows("/xp requests")
        await g.press(await g.cmd("xp requests", request=key), "Withdraw")
        await g.press(review, "Approve", who=GM)
        assert g.shows("withdrawn")
    elif way == "spent":
        await g.press(await g.cmd("xp manual", amount=100, reason="Travel"), "Confirm")
        await g.press(review, "Approve", who=GM)
        assert g.shows("29 XP") and g.has("im_sheets", character_id=n, xp_spent=100)
        assert any(not m["private"] and "Not enough XP" in m["content"] and "29 XP" not in m["content"]
                   for m in g.line["messages"])
        assert not g.has("im_talents", entry="lantern_keeper")
        await g.cmd("sheet", sheet=n)
        assert g.shows("29 XP")
        await g.press(kept, "Withdraw")
        assert g.shows("Couldn’t buy") and g.shows("Not enough XP")
        return
    elif way in ("end", "leave", "remove", "taken"):
        if way == "end":
            await g.press(await g.cmd("gm end", who=GM), "Confirm", who=GM)
            assert g.shows("Join requests and invitations closed")
        elif way == "leave":
            await g.press(await g.cmd("campaign leave"), "Confirm")
        elif way == "remove":
            await g.press(await g.cmd("gm remove", player=player(g), who=GM), "Confirm", who=GM)
        else:
            await by_hand(g, "Lantern Keeper", source="gm")
        assert g.shows("Request cancelled")
        await g.restart(review, "Approve", who=GM)
        assert g.has("question_records", question_id=key, status="stale")
        await g.cmd("sheet", sheet=n)
        assert g.shows("Request cancelled")
    else:
        await g.cmd("campaign create", name="Elsewhere", link_channel=False, who="peer")
        await g.press(review, "Approve", who="peer")
        assert g.has("question_records", question_id=key, status="open")
        await g.press(review, "Approve", who=GM)
        assert g.has("im_talents", entry="lantern_keeper", source="xp")
        await g.press(review, "Approve", who=GM)
        assert g.has("im_sheets", character_id=n, xp_spent=43)
        await g.cmd("sheet", sheet=n)
        assert g.shows("GM approved")
        log = await g.section(n, "XP log", 2)
        assert g.shows("GM approved") and g.shows(str(g.uid(GM)))
        prompt = await g.press(log, "Take back")
        assert not g.shows("GM approved")
        await g.press(prompt, "Confirm")
        assert g.has("im_xp_log", character_id=n, refund_of=2, note="")
        assert not g.has("im_talents", entry="lantern_keeper")
    assert not g.has("question_records", kind="talent_request", status="open")
    assert g.has("im_sheets", character_id=n, xp_spent=0)


async def talent_control(g, key):
    request = None

    async def reach(g):
        nonlocal request
        if g.has("im_talents", entry="lantern_keeper"):
            log = await g.section(g.number("Amber"), "XP log", 2)
            await g.press(await g.press(log, "Take back"), "Confirm")
        await waiting(g)
        if key == "Withdraw":
            return await g.cmd("xp requests")
        card = await g.cmd("gm talents", who=GM)
        request = g.line["messages"][-1]["post"]
        return await g.press(card, "Refuse", who=GM) if key == "form" else card
    if key == "form":
        await five_forms(g, reach, ("",), owner=GM)
        receipt, notice = g.line["messages"]
        assert receipt["kind"] == "edit_message" and receipt["post"] == request
        assert receipt["private"] and receipt["to"] == GM and not receipt["controls"]
        assert receipt["content"] == "Refused · Lantern Keeper. No XP spent."
        assert not notice["private"] and notice["content"].endswith(receipt["content"])
    else:
        await five(g, reach, key, owner="hero" if key == "Withdraw" else GM)


async def purchases(g):
    await award(g, 129)
    await g.press(await g.press(await seal(g), "Take"), "Confirm")
    assert g.shows("player said") and g.has("im_talents", entry="guild_seal")
    await seated(g)
    await buy(g, "pollen")
    assert g.has("im_talents", entry="pollen") and not g.has("question_records", kind="talent_request")


async def checked(g):
    await waiting(g, "guild_seal")
    review = await g.cmd("gm talents", who=GM)
    assert g.shows("Reed Guild") and g.shows("Ti ·")
    assert not g.shows("You can withdraw")
    await g.press(review, "Approve", who=GM)
    assert g.has("im_talents", entry="guild_seal")


async def repeat_request(g):
    await award(g, 129)
    await seated(g)
    await buy(g, "blue_string", "Blue String", "Harbour")
    assert g.has("im_talents", entry="blue_string", option="Harbour")
    await buy(g, "blue_string", "Blue String", "Garden", "Ferry")
    assert g.shows("Garden") and g.shows("Ferry") and g.shows("/gm talents")
    review = await g.cmd("gm talents", who=GM)
    assert g.shows("Garden") and g.shows("Ferry")
    await g.press(review, "Approve", who=GM)
    assert g.has("im_talents", entry="blue_string", option="Garden", subject="Ferry")
    await buy(g, "blue_string", "Blue String", "Harbour", "Market")
    assert g.shows("waiting for a GM")
    await take(g, "Blue String", "Garden", "Orchard", source="gm")
    assert g.shows("Another taking") and not g.has("question_records", kind="talent_request", status="open")


async def other_place(g):
    key = await waiting(g)
    review = await g.cmd("gm talents", who=GM)
    await g.cmd("gm channel", link=False, who=GM)
    await g.cmd("campaign create", name="Another table", who=GM)
    await g.press(review, "Approve", who=GM)
    assert g.has("question_records", question_id=key, status="open")
    assert not g.has("im_talents", entry="lantern_keeper")
    g.at(999)
    await g.press(await g.cmd("xp requests"), "Withdraw")
    assert not g.has("question_records", question_id=key, status="open")


async def relink_card(g):
    await seated(g)
    await g.cmd("gm channel", target=g.channel(930, "forum"), who=GM)
    g.at(931, "public_thread", 930)
    await g.cmd("combatant new", name="Bee", role="Pawn", wounds=8, melee=42, who="peer")
    bee = g.number("Bee")
    for command in ("combatant list", "combatant edit"):
        assert await g.autocomplete(command, "card", "Be", who=GM)
    await g.cmd("combatant edit", card=bee, melee=44, who=GM)
    assert g.has("im_combatants", character_id=bee, melee=44)
    g.at(965)
    await g.cmd("gm channel", target=g.channel(930, "forum"), link=False, who=GM)
    g.at(931, "public_thread", 930)
    await g.cmd("campaign create", name="Another table", who=GM)
    for command in ("combatant list", "combatant edit"):
        assert not await g.autocomplete(command, "card", "Be", who=GM)
    await g.cmd("combatant edit", card=bee, melee=46, who=GM)
    assert g.has("im_combatants", character_id=bee, melee=44)
    await g.cmd("combatant edit", card=bee, melee=47, who="peer")
    assert g.has("im_combatants", character_id=bee, melee=47)


async def late_correction(g, kept, form, reason):
    await g.press(kept, "Set added SL", who="peer")
    assert g.shows(reason)
    await g.fill(form, "1", who="peer")
    assert g.shows(reason)


async def card_fumbles(g, hazel, weapon, grub, result, kept, number):
    correct, fumble = "Set added SL", "Roll the Fumble"
    gm = await g.cmd("rolls", number=number, who=GM)
    assert gm.has(correct) and gm.has(fumble)
    await g.press(result, fumble, who="hero")
    assert g.line["messages"] and all(m["private"] and m["to"] == "hero" for m in g.line["messages"])
    assert g.shows("Only the people named here, or a GM of this campaign, can use this.")
    assert not g.has("events", kind="attack_fumble")
    await g.fill(await g.press(kept, correct, who="peer"), "1", who="peer")
    assert g.has("test_versions", test_id=number, version=2)
    fresh = await g.cmd("rolls", number=number, who="peer")
    form = await g.press(fresh, correct, who="peer")
    await g.press(fresh, fumble, who="peer", feed=(5,))
    for post in (fresh, result):
        await g.press(post, fumble, who="peer")
        assert g.shows("That Fumble is already rolled.")
    await late_correction(g, fresh, form, "result is closed")
    closed = await g.cmd("rolls", number=number, who="peer")
    assert not closed.has(correct) and not closed.has(fumble)

    async def defence():
        post = await attack(g, hazel, weapon, grub, 3, 3, 5, 7, 3, 4)
        public = await g.press(post, "Oppose: its weapon", who=GM, feed=(8, 8))
        roll = g.last("tests", "test_id")
        return public, await g.cmd("rolls", number=roll, who="peer"), roll

    public, copy, roll = await defence()
    await g.fill(await g.press(copy, correct, who="peer"), "8", who="peer")
    assert not (await g.cmd("rolls", number=roll, who="peer")).has(fumble)
    for post in (public, copy):
        await g.press(post, fumble, who="peer")
        assert g.shows("The correction removed the Fumble.")
    assert g.db.execute("SELECT count(*) FROM events WHERE kind='attack_fumble' AND character_id=?",
                        (grub,)).fetchone()[0] == 1

    _, copy, roll = await defence()
    g.later(1790)
    form = await g.press(copy, correct, who="peer")
    g.later(15)
    await late_correction(g, copy, form, "Time is up for this roll.")
    page = await g.cmd("sheet", sheet=grub, who="peer")
    await g.press(await g.press(page, "Delete", who="peer"), "Confirm", who="peer")
    assert not g.has("characters", character_id=grub)
    assert not (await g.cmd("rolls", number=roll, who=GM)).has(fumble)


async def campaign_card(g, change=None):
    await g.cmd("combatant new", name="Early", wounds=8, role="Pawn", who="peer")
    hazel, weapon = await armed_cast(g, "brolly")
    await g.cmd("combatant new", name="Grub", wounds=9, role="Pawn", melee=50, damage=4, who="peer")
    grub = g.number("Grub")
    await g.cmd("combatant list", card=grub, who=GM)
    assert g.shows("50")
    await g.cmd("combatant edit", card=grub, melee=52, who=GM)
    assert g.has("im_combatants", character_id=grub, melee=52)
    assert any(not m["private"] and "card saved" in m["content"] and "52" not in m["content"]
               for m in g.line["messages"])
    await g.cmd("sheet", sheet=grub, who="peer")
    assert g.shows("Latest GM change")
    post = await attack(g, hazel, weapon, grub, 3, 3, 5, 7, 3, 4)
    result = await g.restart(post, "Oppose: its weapon", who=GM, feed=(9, 9) if change == "fumble" else (3, 4))
    assert g.shows("Answered attack")
    assert g.has("events", kind="card_answer", character_id=grub, authority="keeper")
    number = g.last("tests", "test_id")
    kept = await g.cmd("rolls", number=number, who="peer")
    if change == "fumble":
        return await card_fumbles(g, hazel, weapon, grub, result, kept, number)
    form = await g.press(kept, "Set added SL", who="peer")
    if change == "end":
        await g.press(await g.cmd("gm end", who=GM), "Confirm", who=GM)
    elif change == "unlink":
        await g.cmd("gm channel", link=False, who=GM)
    await g.press(result, "Apply", who="peer")
    settled(g, "attack", grub, critical=True)
    await g.press(kept, "Decline", who="peer")
    assert g.shows("already applied") and not g.has("events", kind="attack_declined")
    await late_correction(g, kept, form, "result is closed")
    if change:
        return

    # Applying the critical defeated Grub. Use a fresh card for the maker's answers.
    await g.cmd("combatant new", name="Moth", wounds=9, role="Pawn", melee=52, damage=4, who="peer")

    async def another(g):
        return await attack(g, hazel, weapon, g.number("Moth"), 3, 3, 5, 7, 3, 4)

    await five(g, another, "Oppose: its weapon", owner="peer", other="hero", feed=(3, 4))
    pending = await g.press(await another(g), "No defence", who=GM)
    await g.press(pending, "Apply")
    assert g.line["messages"] and all(m["private"] and m["to"] == "hero" for m in g.line["messages"])
    assert g.shows("Only the people named here, or a GM of this campaign, can use this.")
    assert not g.has("events", kind="attack", character_id=g.number("Moth"))
    await g.press(pending, "Decline", who="peer")
    settled(g, "attack_declined", g.number("Moth"))
    await g.cmd("combatant edit", card=g.number("Early"), melee=52, who=GM)
    assert not g.has("im_combatants", character_id=g.number("Early"), melee=52)
    post = await attack(g, hazel, weapon, g.number("Early"), 3, 3, 5, 7, 3, 4)
    await g.press(post, "No defence", who=GM)
    assert g.has("contests", state="open")
    await g.press(post, "No defence", who="peer")
    assert not g.has("contests", state="open")


async def npc(g, way):
    hazel, _ = await armed_cast(g, "brolly")
    if way == "later_link":
        await g.cmd("gm channel", link=False, who=GM)
    await g.cmd("test", subject="Spark", sheet=hazel, feed=(5, 5))
    oak, club = armed(g, "Oak", GM, "brolly")
    result = await attack(g, oak, club, hazel, 3, 3, 5, 7, 3, 4, who=GM, unaware=way == "unaware")
    if way == "later_link":
        await g.cmd("gm channel", who=GM)
        result = await g.press(result, "No defence")
        assert g.has("tests", test_id=g.last("tests", "test_id"), character_id=hazel,
                     campaign_id=g.last("campaign_records", "campaign_id"))
        await g.press(result, "Apply", who=GM)
        assert g.shows("Only Hazel’s player can use this.") and not g.has("events", kind="attack")
        await g.press(result, "Apply")
        settled(g, "attack", hazel)
        return
    if way != "unaware":
        result = await g.press(result, "No defence")
    first, second = ("hero", GM) if way == "owner" else (GM, "hero")
    decline = way == "unaware"
    await g.press(result, "Decline" if decline else "Apply", who=first)
    settled(g, "attack_declined" if decline else "attack", hazel)
    await g.press(result, "Apply", who=second)
    assert g.shows("already applied")
    if first == GM:
        await g.cmd("sheet", sheet=hazel)
        assert g.shows("Declined this part" if decline else "Applied attack")


async def gm_result(g, way):
    hazel, weapon = await armed_cast(g, "peashooter" if way == "tie" else "brolly")
    willow, _ = armed(g, "Willow", "peer", "brolly")
    await g.cmd("gm invite", player=player(g, "peer"), who=GM)
    await g.cmd("campaign join", sheet=str(willow), who="peer")
    await g.cmd("test", subject="Spark", sheet=willow, who="peer", feed=(5, 5))
    if way == "tie":
        post = await attack(g, hazel, weapon, willow, 4, 10, 1, 1, 1, 1)
        result = await g.press(post, "Dodge", who="peer", feed=(4, 10))
        await g.press(result, "Close: settled by hand", who=GM)
        settled(g, "attack_manual", willow)
        return
    post = await attack(g, hazel, weapon, willow, 3, 3, 5, 7, 3, 4)
    result = await g.press(post, "Oppose: Brolly", who="peer", feed=(2, 2))
    await g.cmd("campaign create", name="Other club", link_channel=False)
    await g.press(result, "Apply")
    assert not g.has("events", kind="attack")
    if way == "end":
        await g.press(await g.cmd("gm end", who=GM), "Confirm", who=GM)
        await g.press(result, "Apply", who=GM)
        assert not g.has("events", kind="attack")
        await g.press(result, "Apply", who="peer")
        settled(g, "attack", willow)
        return
    first, second = ("peer", GM) if way == "owner" else (GM, "peer")
    await g.press(result, "Decline" if way == "decline" else "Apply", who=first)
    settled(g, "attack_declined" if way == "decline" else "attack", willow)
    await g.press(result, "Apply", who=second)
    assert g.shows("already applied")
    await g.press(result, "Apply the blow back", who=GM)
    settled(g, "attack_back", hazel)
    await g.cmd("sheet", sheet=hazel)
    assert g.shows("Applied the blow back")


async def secret(g, who=GM, subject="Spark"):
    return await g.cmd("gm test", who=who, sheet=g.number("Amber"), subject=subject, modifier=-7,
                       advantage=2, disadvantage=1, added=-1, difficulty="Stormy", feed=(8, 6))


async def secret_table(g):
    cid = await seated(g)
    amber = g.number("Amber")
    await g.cmd("campaign create", name="Harbor", link_channel=False, who="peer")
    await g.cmd("gm test", sheet=g.number("Birch"), subject="Spark", who=GM)
    for who in ("hero", "peer"):
        await secret(g, who)
        assert g.shows("Only a current GM")
        assert not await g.autocomplete("gm test", "subject", who=who, sheet=amber)
        assert not await g.autocomplete("gm test", "sheet", who=who)
    assert await g.autocomplete("gm test", "sheet", who=GM)
    assert await g.autocomplete("gm test", "subject", "spa", who=GM, sheet=amber)
    assert await g.autocomplete("gm test", "difficulty", "sto", who=GM)
    assert not g.has("tests", visibility="concealed")
    post = await secret(g)
    assert post.private().has("Reveal") and g.shows("Spark")
    public, = [m for m in g.line["messages"] if not m["private"]]
    assert public["content"] == "The GM rolled a test for **Amber**." and not public["embeds"]
    number = g.last("tests", "test_id")
    assert g.has("tests", visibility="concealed", campaign_id=cid, character_id=amber)
    assert not await g.autocomplete("attack", "target", "Amber", who="peer")
    for who in ("hero", "peer"):
        await g.cmd("rolls", who=who)
        assert not g.shows("Spark")
        await g.cmd("rolls", who=who, **g.shown(number))
        assert g.shows("couldn’t find")
    page = await g.cmd("sheet", sheet=amber)
    assert g.shows("GM rolled a test") and not g.shows("Stormy")
    await g.press(page, "GM changes")
    assert not g.shows("Spark")
    await g.cmd("gm sheet", sheet=amber, who="peer")
    assert not g.shows("Spark")
    await g.cmd("rolls", who=GM)
    assert g.shows("Spark")
    await g.restart(post.private(), "Reveal", who=GM)
    assert g.has("posts", about_kind="reveal", about_id=number)
    assert await g.autocomplete("attack", "target", "Amber", who="peer")
    await g.press(post.private(), "Reveal", who=GM)
    assert g.shows("already been revealed")
    await g.press(await g.cmd("sheet", sheet=amber), "GM changes")
    assert g.shows("Revealed")
    for who in ("hero", "peer"):
        shown = await g.cmd("rolls", who=who, **g.shown(number))
        assert g.shows("Spark") and not shown.has("Reveal")
    await g.cmd("rolls")
    assert g.shows("Spark")
    await g.cmd("test", subject="Beacon", value=51, who=GM, feed=(8, 6))
    assert "Beacon" in public_roll(g)[2]


async def secret_change(g, change):
    await seated(g)
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
    post = await secret(g, "peer", "Drumming" if change.startswith("prompt") else "Spark")
    if change == "prompt":
        await g.restart(post, "Confirm", who="peer")
        assert g.has("tests", visibility="concealed")
        await g.cmd("gm assistant", player=player(g, "peer"), enabled=False, who=GM)
        await g.restart(post, "Confirm", who="peer")
        assert g.shows("already saved") and not g.shows("Drumming")
        return
    if change in ("removed", "prompt_removed"):
        await g.cmd("gm assistant", player=player(g, "peer"), enabled=False, who=GM)
        if change == "prompt_removed":
            await g.restart(post, "Confirm", who="peer")
            assert not g.has("tests", visibility="concealed")
            return
    number = g.last("tests", "test_id")
    if change == "leave":
        await g.press(await g.cmd("campaign leave"), "Confirm")
    if change == "end":
        end = await g.cmd("gm end", who=GM)
        assert g.shows("stay hidden for good: 1")
        await g.press(end, "Confirm", who=GM)
    if change in ("link", "unlink"):
        await g.cmd("gm channel", link=False, who=GM)
        if change == "link":
            await g.cmd("campaign create", name="Harbor", who="peer")
    await g.cmd("rolls", **g.shown(number))
    assert g.shows("couldn’t find")
    await g.press(post.private(), "Reveal", who="peer")
    if change in ("removed", "link", "unlink", "end"):
        assert g.shows({"removed": "Only a current GM", "end": "campaign has ended"}.get(change, "no longer linked"))
        assert not g.has("posts", about_kind="reveal")
        await g.cmd("rolls", **g.shown(number), who="peer")
        assert g.shows("Spark") == (change in ("link", "unlink"))
        await g.cmd("rolls", who="peer")
        assert g.shows("Spark") == (change in ("link", "unlink"))
        if change == "removed":
            await g.cmd("rolls", who=GM)
            assert g.shows("Spark") and not g.shows("couldn’t find")
            copy = await g.cmd("rolls", **g.shown(number), who=GM)
            assert g.shows("Stormy")
            await g.press(copy, "Reveal", who=GM)
            assert g.has("posts", about_kind="reveal")
    else:
        assert g.has("posts", about_kind="reveal")


async def kept_attack(g):
    """The GM opened the attack and a private copy. The player settles the part first."""
    hazel, _ = await armed_cast(g, "brolly")
    await g.cmd("test", subject="Spark", sheet=hazel, feed=(5, 5))
    oak, club = armed(g, "Oak", GM, "brolly")
    post = await attack(g, oak, club, hazel, 3, 3, 5, 7, 3, 4, who=GM)
    result = await g.press(post, "No defence")
    number = g.last("tests", "test_id")
    copy = await g.cmd("rolls", who=GM, number=number)
    fresh = await g.cmd("rolls", who=GM, number=number)
    owner = await g.cmd("rolls", number=number)
    await g.press(result, "Decline")
    settled(g, "attack_declined", hazel)
    for card, key, who in ((copy, "Hazel · Apply", GM), (owner, "Apply", "hero"), (result, "Apply", GM)):
        await g.press(card, key, who=who)
        assert g.shows("already applied or declined")
    await g.press(copy, "Hazel · Apply", who="peer")
    assert g.shows("Only the person who opened") and not g.has("events", kind="attack")
    # Both sheets have controls on the GM's private copy. Settlement must survive every old press.
    for key in ("Hazel · Apply", "Hazel · Decline", "Oak · +1 SL · 1 ordinary Fate", "Oak · Set added SL"):
        copies = iter((copy, fresh))

        async def kept(g):
            return next(copies)

        await five(g, kept, key, owner=GM)
        if key.startswith("Hazel"):
            assert g.shows("already applied or declined")
    assert not g.has("events", kind="attack") and not g.has("payments")


async def late_talent(g):
    await waiting(g)
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
    owner = await g.cmd("xp requests")
    primary = await g.cmd("gm talents", who=GM)
    await g.press(await g.cmd("gm talents", who="peer"), "Approve", who="peer")
    assert g.shows("86 XP left")
    assert all("86 XP" not in (m.get("content") or "") for m in g.line["messages"] if not m["private"])
    for card, key, who in ((primary, "Approve", GM), (owner, "Withdraw", "hero")):
        await g.restart(card, key, who=who)
        assert g.shows(f"approved by <@{g.uid('peer')}>") and not g.shows("86 XP")
    assert g.has("im_sheets", character_id=g.number("Amber"), xp_spent=43)


async def refused_post(g):
    original = await secret(g)
    action = dict(press=g.address(*original.get("Reveal")), channel_failure="refused", refuse_once="followup")
    retry = await g.perform(GM, action)
    assert g.shows("couldn’t confirm the post") and not any(
        m.get("embeds") for m in g.line["messages"] if not m["private"])
    return retry


async def secret_retry(g):
    await seated(g)
    await five(g, refused_post, "Post again", owner=GM)


async def secret_interrupted(g, failure):
    await seated(g)
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
    original = await secret(g)
    number = g.last("tests", "test_id")
    copy = await g.cmd("rolls", **g.shown(number), who="peer")
    button = g.address(*original.get("Reveal"))
    if failure == "ack":
        await g.perform(GM, dict(press=button, refuse_once="defer"))
        assert not g.has("posts", about_kind="reveal", about_id=number)
        assert g.shows("Nothing changed") and not g.shows("Revealed")
        await g.cmd("rolls", **g.shown(number))
        assert g.shows("couldn’t find")
        await g.restart(copy, "Reveal", who="peer")
    else:
        await g.perform(GM, dict(stop_before_post=button))
        assert g.has("posts", about_kind="reveal", about_id=number)
        assert [m["kind"] for m in g.line["messages"]] == ["defer"]
        retry = await g.restart(copy, "Reveal", who="peer")
        assert retry.has("Post again") and g.shows("already been revealed") and g.shows("in this channel")
        await g.press(retry, "Post again", who="peer")
    public, = [m for m in g.line["messages"] if not m["private"] and m.get("embeds")]
    assert "No Fate" in public["embeds"][0]["description"] and not public["controls"]
    fresh = await g.cmd("rolls", **g.shown(number), who="peer")
    assert fresh.has("Post again") and not fresh.has("Reveal")
    await g.restart(fresh, "Post again", who="peer")
    assert g.shows("No Fate")
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=False, who=GM)
    late = await g.press(copy, "Reveal", who="peer")
    assert g.shows("already been revealed") and not late.has("Post again")
    assert not (await g.cmd("rolls", **g.shown(number), who="peer")).has("Post again")


async def secret_delivery(g, failure):
    await seated(g)
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
    await by_hand(g, "Lantern Keeper", source="gm")
    original = await secret(g, GM, "Kiting")
    number = g.last("tests", "test_id")
    copy = await g.cmd("rolls", **g.shown(number), who="peer")
    action = dict(press=g.address(*original.get("Reveal")))
    if failure == "race":
        action.update(overlap=dict(actor="peer", press=g.address(*copy.get("Reveal"))),
                      overlap_followup=True, overlap_channel=True)
    else:
        action["channel_failure"] = "lost_reply" if failure == "lost_reply" else "refused"
        if failure == "refused":
            action["refuse_once"] = "followup"
    retry = await g.perform(GM, action)
    public = [m for m in g.line["messages"] if not m["private"] and m.get("embeds")]
    assert len(public) == (0 if failure == "refused" else 1)
    if public:
        assert "No Fate" in public[0]["embeds"][0]["description"] and not public[0]["controls"]
    if failure == "race":
        assert g.shows("This test has already been revealed.")
    if failure in ("refused", "lost_reply"):
        assert retry.has("Post again") and g.shows(f"/rolls code:{g.shown(number)['code']}")
    await g.restart(copy, "Reveal", who="peer")
    assert g.shows("already been revealed")
    await g.cmd("rolls", **g.shown(number))
    assert g.shows("No Fate") and g.shows("Stormy") and not g.shows("Lantern Keeper")
    await g.press(await g.cmd("sheet", sheet=g.number("Amber")), "GM changes")
    assert g.shows("Revealed")
    assert await g.autocomplete("attack", "target", "Amber", who="peer")
    if failure == "refused":
        await g.restart(retry, "Post again", who="peer")
        assert g.shows("No Fate") and any(m.get("embeds") for m in g.line["messages"] if not m["private"])
        await g.cmd("gm assistant", player=player(g, "peer"), enabled=False, who=GM)
        await g.press(retry, "Post again", who="peer")
        assert g.shows("Only a current GM")
        await g.cmd("gm channel", link=False, who=GM)
        await g.press(retry, "Post again", who=GM)
        assert g.shows("no longer linked")


async def secret_help(g):
    await seated(g)

    async def start(g):
        return await g.cmd("help", who=GM)

    async def first(g):
        return await g.press(await start(g), g.r.MENU, who=GM, value="gm")

    async def second(g):
        page = await g.press(await first(g), "Next", who=GM)
        assert g.shows("/gm test") and g.shows("Reveal")
        return page

    await five(g, start, g.r.MENU, owner=GM, value="gm")
    await five(g, first, "Next", owner=GM)
    await five(g, second, "Previous", owner=GM)
    await five(g, second, "Back to the start", owner=GM)


async def secret_control(g):
    await seated(g)
    await five(g, secret, "Reveal", owner=GM)


async def secret_move(g):
    """The next table can read the sheet, never the former table's secret."""
    amber = g.number("Amber")
    await seated(g)
    await g.cmd("gm channel", target=g.channel(930, "forum"), who=GM)
    g.at(931, "public_thread", 930)
    post = await secret(g)
    number = g.last("tests", "test_id")
    await g.press(await g.cmd("campaign leave"), "Confirm")
    g.at(944)
    await g.cmd("campaign create", name="Harbor", who="peer")
    await g.cmd("gm invite", player=player(g), who="peer")
    await g.cmd("campaign join", sheet=str(amber))
    sheet = await g.cmd("gm sheet", who="peer", sheet=amber)
    assert g.shows("Amber") and not sheet.has("GM changes") and not g.shows("Stormy")
    await g.cmd("rolls", who="peer", **g.shown(number))
    assert g.shows("couldn’t find")
    await g.cmd("rolls", who=GM, **g.shown(number))
    assert g.shows("couldn’t find")
    g.at(931, "public_thread", 930)
    await g.cmd("rolls", who="peer", **g.shown(number))
    assert g.shows("couldn’t find")
    await g.press(await g.cmd("sheet", sheet=amber), "GM changes")
    assert g.shows("GM rolled a test") and not g.shows("Stormy")
    await g.restart(post.private(), "Reveal", who=GM)
    assert g.has("posts", about_kind="reveal", destination="931", about_id=number)
    await g.cmd("rolls", **g.shown(number))
    assert g.shows("Stormy")


async def rule_card(g, key, fresh):
    from cases._campaign_rules import exercise
    await g.cmd("campaign create", name="Lantern", who=GM)
    await g.cmd("gm invite", player=player(g), who=GM)
    await g.cmd("campaign join", sheet=str(g.number("Amber")))
    assert g.has("campaign_cast", character_id=g.number("Amber"), status="active")
    panel = await g.cmd("gm panel", who=GM)
    if key == "Back":
        panel = await g.press(panel, "Rules", who=GM)
        assert g.shows("R24") and g.shows("R27") and not panel.has("Save")
    await exercise(g, panel, key, GM, fresh)


def register(add):
    for key in ("Rules", "Back"):
        for fresh in (False, True):
            add(f"rules.{key}.{fresh}", rule_card, key, fresh)
    add("kept.attack", kept_attack)
    add("kept.talent", late_talent)
    add("secret.help", secret_help)
    add("secret.retry", secret_retry)
    for failure in ("ack", "stop"):
        add("secret." + failure, secret_interrupted, failure)
    for failure in ("race", "refused", "lost_reply", "fallback"):
        add("secret." + failure, secret_delivery, failure)
    add("secret.move", secret_move)
    add("secret.table", secret_table)
    add("secret.control", secret_control)
    for change in ("removed", "leave", "end", "link", "unlink", "prompt", "prompt_removed"):
        add("secret." + change, secret_change, change)
    for way in ("approve", "refuse", "withdraw", "spent", "leave", "end", "remove", "taken", "assistant", "revoke"):
        add("decisions.order." + way, order, way)
    for key in ("Approve", "Refuse", "Withdraw", "form"):
        add("decisions.controls." + key.lower(), talent_control, key)
    for case in (purchases, checked, campaign_card, repeat_request, other_place, relink_card):
        add("decisions." + case.__name__, case)
    for way in ("unlink", "end", "fumble"):
        add("decisions.card." + way, campaign_card, way)
    for way in ("gm", "owner", "unaware", "later_link"):
        add("decisions.npc." + way, npc, way)
    for way in ("gm", "owner", "decline", "end", "tie"):
        add("decisions.attack." + way, gm_result, way)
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
    add("help_join", help_join)
    add("mixed", mixed)
    add("missing", missing)
    add("roster", roster)
    for reach, keys in ((panel, ("Review a request",)), (review, ("Approve", "Deny", "Back")),
                        (denial, ("Confirm", "Cancel")), (resume, ("Resume",)), (end, ("Confirm", "Cancel")),
                        (leave, ("Confirm", "Cancel")), (remove, ("Confirm", "Cancel"))):
        for key in keys:
            add(reach.__name__ + "." + key.split()[0].lower(), control, reach, key)
