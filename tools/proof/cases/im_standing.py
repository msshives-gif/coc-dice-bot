"""Personal standing through the real forms, GM scopes, suggestions and roll histories."""
from cases.im_campaign import GM, player, seated
from cases.im_controls import button, form, press_then
from cases.im_corruption import gain
from cases.im_disclosure import edit, grid
from cases.im_influence import APPLY, ASK, DECLINE, REVEAL, preview
from cases.im_patron import start
from cases.im_talents import take
from cases.im_tests import ADD, REROLL


async def add(g, page, faction, level, name="", bonus=""):
    return await g.fill(await g.press(page, "Add Influence"), faction, name, str(level), bonus)


async def guided(g):
    page = await g.cmd("sheet", name="Rill", guided=True)
    n = g.number("Rill")
    page = await g.press(await g.press(page, "Roll", feed=(4, 4, 4)*9), "Keep · 31 XP")
    page = await g.press(await g.pick(page, "hilltop"), "Apply grants")
    page = await g.pick(await g.pick(page, "pipers"), "box")
    for value in ("Kiting", "Drumming", "Whistling", "Kiting", "canvas"):
        page = await g.pick(page, value)
    page = await g.fill(await g.press(page, "Add details"), "Blue Weft")
    page = await g.pick(await g.pick(page, "Tin cup"), "Silk cord")
    page = await g.fill(await g.press(page, "Add details"), "Fife, Hill")
    page = await g.press(page, "Apply grants")
    page = await g.press(await g.pick(page, "rover"), "Apply grants")
    page = await g.press(await g.press(page, "Review"), "Continue to editor")
    await g.press(page, "Finish")
    assert g.has("im_sheets", character_id=n, finished=1)
    assert g.has("im_standing", character_id=n, faction="Pipers", rating=2)
    assert g.has("im_standing", character_id=n, faction="Hill", contact="Fife")
    await g.page(n, "Influence")
    assert g.shows("unrated") and not g.shows("Check Notes")


async def backfill(g):
    g.fixture("older_standing", "Amber", "Kit,  gLaZiErS ", "Birch", "old friend of the lighthouse")
    n = g.number("Amber")
    await g.page(n, "Influence")
    assert g.shows("Kit") and g.shows("unrated") and g.shows("Check Notes")
    assert g.has("im_standing", character_id=n, faction="Pipers", rating=2)
    await g.page(g.number("Birch"), "Influence", who="peer")
    assert g.shows("old friend of the lighthouse") and g.shows("missing details")


async def owner(g):
    n = g.number("Amber")
    page = await g.section(n, "Influence")
    page = await add(g, page, "Hill", 2)
    assert g.has("im_standing", faction="Hill", rating=2)
    page = await add(g, page, "Hill", -2, "Kite", "4")
    page = await g.fill(await g.press(page, "Edit"), "Hill", "Kite", "-1", "4")
    assert g.has("im_standing", contact="Kite", rating=-1, temporary=4)
    await g.cmd("sheet", sheet=n, name="Ash")
    copy = g.number("Ash")
    assert g.has("im_standing", character_id=copy, contact="Kite", rating=-1, temporary=4)
    await g.press(await g.press(page, "Remove"), "Confirm")
    assert not g.has("im_standing", character_id=n, contact="Kite")
    await g.page(copy, "Influence")
    assert g.shows("Kite") and g.shows("temporary +4")
    change = await add(g, await g.section(n, "Influence"), "Loft", 6)
    assert g.shows("ceiling")
    await g.press(change, "Confirm")
    assert g.has("im_standing", character_id=n, faction="Loft", rating=6)
    await g.press(await g.cmd("help"), g.r.MENU, value="standing")


async def gm_edit(g, sheet, faction, level, contact=None):
    prompt = await g.cmd("cast influence", sheet=sheet, faction=faction, rating=level, contact=contact, who=GM)
    return await g.press(prompt, "Confirm", who=GM)


async def mission(g):
    await start(g, ("hero", "Amber"), ("peer", "Birch"))
    n = g.number("Amber")
    await gm_edit(g, n, "Hill", 2)
    assert any(not m["private"] and "Hill" in str(m) for m in g.line["messages"])
    page = await g.section(n, "Influence")
    for name in ("Ink", "Mist", "Puff", "Crane"):
        page = await add(g, page, "Hill", -2, name)
    assert g.shows("Loss due") and not any("Crane" in str(m) for m in g.line["messages"] if not m["private"])
    for name in ("Rose", "Blue", "Flax", "Plum"):
        page = await add(g, page, "Dell", 2, name)
    assert g.shows("consolidation")
    g.at(923)
    await gm_edit(g, g.number("Birch"), "Tower", -2)
    assert all("Tower" not in str(m) for m in g.line["messages"] if not m["private"])
    g.at(965)
    prompt = await g.cmd("gm mission", mission="First snow", who=GM)
    assert g.shows("Amber") and g.shows("Birch") and g.shows("Mist")
    await g.restart(prompt, "Confirm", who=GM)
    assert g.has("im_standing", faction="Hill", contact="", rating=1)
    assert g.has("im_standing", contact="Mist", rating=-1)
    assert g.has("im_standing", contact="Rose", rating=2)
    await g.cmd("gm mission", mission="First snow", who=GM)
    assert g.shows("Already reviewed")
    await g.press(await g.cmd("sheet", sheet=n), "GM changes")
    assert g.shows("First snow")
    await g.press(await g.cmd("help", who=GM), g.r.MENU, value="standinggm", who=GM)


async def social(g):
    n = g.number("Amber")
    page = await add(g, await g.section(n, "Influence"), "Hill", -2)
    await add(g, page, "Hill", 1, "Kite", "3")
    assert not await g.autocomplete("test", "influence", "Hill", who="peer", sheet=n)
    faction, plain, special = await g.autocomplete("test", "influence", "Hill", sheet=n)
    post = await g.cmd("test", sheet=n, subject="Spark", influence=faction, feed=(6, 4))
    assert g.shows("Influence -4") and g.shows("-6 SL")
    post = await g.restart(post, REROLL, feed=(2, 3))
    assert g.shows("-2 SL")
    post = await g.press(post, ADD)
    assert g.shows("-1 SL")
    await g.fill(await g.press(post, "Set added SL"), "2")
    assert g.shows("Influence -4") and g.shows("+1 SL")
    await g.cmd("condition add", sheet=n, name="Breezy")
    await g.cmd("test", sheet=n, subject="Whistling", influence=special, feed=(8, 6))
    assert g.shows("86 → 68") and g.shows("Influence +1") and g.shows("temporary +3")
    await g.cmd("test", sheet=n, subject="Spark", influence=plain, opposed=True, feed=(2, 3))
    contest = g.last("contests", "contest_id")
    await g.cmd("answer", contest=contest, subject="Spark", who="peer", feed=(3, 2))
    assert g.shows("Influence -2")
    await g.cmd("test", sheet=g.number("Birch"), subject="Spark", opposed=True, who="peer", feed=(4, 8))
    choice = (await g.autocomplete("answer", "influence", "Kite", sheet=n))[0]
    await g.cmd("answer", contest=g.last("contests", "contest_id"), sheet=n, subject="Spark",
                influence=choice, feed=(1, 2))
    assert g.shows("Influence -2")


async def secrecy(g):
    await seated(g)
    n = g.number("Amber")
    await add(g, await g.section(n, "Influence"), "Hill", 2)
    assert not await g.autocomplete("gm test", "influence", sheet=n)
    choice, = await g.autocomplete("gm test", "influence", who=GM, sheet=n)
    post = await g.cmd("gm test", sheet=n, subject="Spark", influence=choice, who=GM, feed=(6, 4))
    assert g.shows("Influence +4")
    assert not any("Hill" in str(m) for m in g.line["messages"] if not m["private"])
    revealed = await g.press(post.private(), "Reveal", who=GM)
    assert g.shows("Hill") and not revealed.has(ADD)


async def patron(g):
    await grid(g)
    n = g.number("Amber")
    page = await add(g, await g.section(n, "Influence"), "Lantern Guild", -2)
    await add(g, page, "Lantern Guild", 1, "Kite")
    faction, personal, proxy = await g.autocomplete("test", "influence", "", sheet=n)
    assert "Thorns" not in str(g.line["messages"])
    post = await g.cmd("test", sheet=n, subject="Spark", influence=personal, feed=(8, 6))
    assert post.get(ASK)[2].disabled and g.shows("Influence -2")
    assert g.shows("patron replaces")
    post = await g.cmd("test", sheet=n, subject="Spark", influence=proxy, feed=(8, 6))
    assert g.shows("Influence +2")
    view = await preview(g, await g.press(post, ASK))
    assert g.shows("Target 44 · +4 SL")
    await g.press(view, APPLY, who=GM)
    assert g.shows("Unadjusted result") and not g.shows("Thorns")
    post = await g.cmd("test", sheet=n, subject="Spark", influence=proxy, feed=(8, 6))
    view = await preview(g, await g.press(post, ASK))
    await g.press(await g.press(view, REVEAL, who=GM), "Confirm", who=GM)
    assert g.shows("Adjusted result") and g.shows("Influence +2")


async def grants(g):
    await take(g, "Blue String", "Hill", source="creation")
    await add(g, await g.section(g.number("Amber"), "Influence"), "Hill", -2)
    await g.page(g.number("Amber"), "Influence")
    assert g.shows("Blue String") and g.shows("total with talents +2")
    choice, = await g.autocomplete("test", "influence", "Hill")
    await g.cmd("test", subject="Spark", influence=choice, feed=(6, 4))
    assert g.shows("Influence +4") and g.shows("+2 SL")


async def details(g):
    return await g.page(g.number("Amber"), "Influence")


async def entered(g):
    page = await g.section(g.number("Amber"), "Influence")
    if not g.has("im_standing", faction="Hill"):
        return await add(g, page, "Hill", 2)
    return await g.press(page, g.r.MENU, value=str(g.last("im_standing", "standing_id")))


async def unusual(g):
    faction = "Hill" if not g.has("im_standing", faction="Hill") else "Loft"
    return await add(g, await g.section(g.number("Amber"), "Influence"), faction, 6)


async def conditional(g):
    n = g.number("Amber")
    if not g.has("im_standing", faction="Hill"):
        await entered(g)
        await g.cmd("condition add", sheet=n, name="Breezy")
    choice, = await g.autocomplete("test", "influence", "Hill", sheet=n)
    return await g.cmd("test", sheet=n, subject="Spark", influence=choice, feed=(2, 3))


async def private_effect(g):
    await conditional(g)
    return await g.cmd("rolls", number=g.last("tests", "test_id"))


async def audience(g, event):
    await start(g, ("hero", "Amber"))
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
    n = g.number("Amber")
    cid = str(g.last("campaign_records", "campaign_id"))
    for link in (True, False):
        if link:
            await g.cmd("gm channel", link=False, who=GM)
        if event == "xp_award":
            prompt = await g.cmd("gm award", sheet=n, amount=17, reason="Scouting", campaign=cid, who="peer")
        elif event == "standing_mission":
            prompt = await g.cmd("gm mission", mission="Dusk" if link else "Day", campaign=cid, who="peer")
        else:
            prompt = await g.cmd("cast influence", sheet=n, faction="Hill", contact="Kit", rating=-2,
                                 campaign=cid, who="peer")
        await g.cmd("gm channel", link=link, campaign=cid, who=GM)
        await g.press(prompt, "Confirm", who="peer")
        assert g.shows("Run the command again") and all(m["private"] for m in g.line["messages"])
        assert not g.has("events", kind=event)


async def restricted(g):
    g.fixture("score", "Amber", "Bl", 32)
    await edit(g, await grid(g), 1, "Hill", 1)
    n = g.number("Amber")
    await add(g, await g.section(n, "Influence"), "Hill", 1, "Kite")
    await g.cmd("condition add", sheet=n, name="Muted")
    for personal in (True, False):
        args = {}
        if personal:
            args["influence"] = (await g.autocomplete("test", "influence", "Kite", sheet=n))[1]
        for reveal in (False, True):
            post = await g.cmd("test", sheet=n, subject="Spark", feed=(2, 3), **args)
            view = await preview(g, await g.press(post, ASK), slot=1)
            expected = "Hill +1 · Influence +2 SL · Roll 23 · Target 44 · +3 SL"
            assert g.shows(expected)
            if reveal:
                await g.press(await g.press(view, REVEAL, who=GM), "Confirm", who=GM)
            else:
                await g.press(view, APPLY, who=GM)
            assert any(expected in (m.get("content") or "") and m["private"] for m in g.line["messages"])
            assert any(expected in (m.get("content") or "") and not m["private"] for m in g.line["messages"]) == reveal
    post = await g.cmd("test", sheet=n, subject="Whistling", feed=(2, 3))
    post = await g.press(post, "Automatic failure · effect 2")
    view = await preview(g, await g.press(post, ASK))
    assert g.shows("Influence +6 SL · Roll 23 · Target 44 · -0 SL")
    await g.press(view, APPLY, who=GM)
    assert g.shows("Influence +6 SL · Roll 23 · Target 44 · -0 SL")


async def restore(g):
    await grid(g)
    n = g.number("Amber")
    page = await add(g, await g.section(n, "Influence"), "Hill", 2)
    await add(g, page, "Hill", 1, "Kite")
    proxy = (await g.autocomplete("test", "influence", "Kite", sheet=n))[1]
    post = await g.cmd("test", sheet=n, subject="Spark", influence=proxy, feed=(8, 6))
    view = await preview(g, await g.press(post, ASK))
    post = await g.fill(await g.press(view, DECLINE, who=GM), "Try Hill", who=GM)
    post = await g.restart(post, "Restore personal faction")
    assert g.shows("Hill +2 · Kite +1 → +6 SL") and post.get(ASK)[2].disabled
    post = await g.fill(await g.press(post, "Set added SL"), "1")
    assert g.shows("Influence +6") and g.shows("+3 SL") and post.get(ASK)[2].disabled


async def rename(g):
    n = g.number("Amber")
    page = await add(g, await g.section(n, "Influence"), "Hill", 2)
    row = g.last("im_standing", "standing_id")
    await add(g, page, "Hill", 1, "Kite")
    page = await g.section(n, "Influence", row)
    await g.fill(await g.press(page, "Edit"), "Hills", "", "2", "")
    assert g.shows("Move the contacts")
    choice, = await g.autocomplete("test", "influence", "Kite", sheet=n)
    await g.cmd("test", sheet=n, subject="Spark", influence=choice, feed=(2, 3))
    assert g.shows("Hill +2 · Kite +1 → +6 SL")


async def replacement(g):
    await start(g, ("hero", "Amber"))
    await g.press(await g.cmd("gm mission", mission="Dusk", who=GM), "Confirm", who=GM)
    await g.cmd("sheet", sheet=g.number("Amber"), name="Twin")
    await g.press(await g.cmd("campaign leave"), "Confirm")
    await g.cmd("gm invite", player=player(g), who=GM)
    await g.cmd("campaign join", sheet=str(g.number("Twin")))
    await g.cmd("gm mission", mission="  dUSk ", who=GM)
    assert g.shows("Already reviewed") and g.has("campaign_cast", character_id=g.number("Twin"), status="active")


async def bounds(g):
    n = g.number("Amber")
    await add(g, await g.section(n, "Influence"), "Hill", 5)
    await take(g, "Blue String", "Hill", source="creation")
    await g.page(n, "Influence")
    assert g.shows("capped at +7")
    await g.page(n, "Talents")
    assert g.shows("Capped")
    choice, = await g.autocomplete("test", "influence", "Hill", sheet=n)
    assert "Capped" in str(g.line)
    await g.cmd("test", sheet=n, subject="Spark", influence=choice, feed=(2, 3))
    assert g.shows("Hill +7 → +14 SL")
    await start(g, ("hero", "Amber"), ("peer", "Birch"))
    await gm_edit(g, n, "Hill", -7)
    for name in ("Ink", "Mist", "Puff", "Crane"):
        await gm_edit(g, n, "Hill", -1, name)
    quote = await g.cmd("cast influence", sheet=n, faction="Hill", rating=-8, who=GM)
    assert g.shows("faction -8")
    await g.press(quote, "Cancel", who=GM)
    other = g.number("Birch")
    await gm_edit(g, other, "Dell", -7)
    for name in ("Leaf", "Pine", "Ash", "Oak"):
        await gm_edit(g, other, "Dell", -1, name)
    quote = await g.cmd("gm mission", mission="Bells", who=GM)
    assert g.shows("Dell would fall below") and g.shows("Hill · faction -8")
    await g.press(quote, "Confirm", who=GM)
    assert g.shows("Dell would fall below") and g.has("im_standing", character_id=n, rating=-8)
    assert g.has("im_standing", character_id=other, contact="Leaf", rating=-1)


async def legacy(g):
    g.fixture("older_standing", "Amber", "Kit, retired")
    await g.page(g.number("Amber"), "Influence")
    assert not g.has("im_standing", faction="retired") and g.shows("Kit, retired") and g.shows("Check Notes")
    await g.page(g.number("Birch"), "Influence", who="peer")
    assert g.shows("Check Notes")
    n = g.number("Amber")
    await g.press(await g.section(n, "Influence"), "Dismiss Notes reminder")
    await g.page(n, "Influence")
    assert not g.shows("Check Notes") and g.shows("Kit, retired")


async def search(g):
    n = g.number("Amber")
    page = await g.section(n, "Influence")
    for i in range(25):
        page = await add(g, page, "Hill", 1, f"Kite {i}")
    page = await add(g, page, "Hill", 1, "Kite")
    await add(g, page, "Kite", 2)
    choices = await g.autocomplete("test", "influence", "Kite", sheet=n)
    await g.cmd("test", sheet=n, subject="Spark", influence=choices[0], feed=(2, 3))
    assert g.shows("Kite +1")
    await g.cmd("test", sheet=n, subject="Spark", influence=choices[1], feed=(2, 3))
    assert g.shows("Kite +2 → +4 SL")


async def shortened(g):
    n = g.number("Amber")
    page = await g.section(n, "Influence")
    for letter in "AB":
        page = await add(g, page, "H" * 47 + letter + "ill", 2, "K" * 61)
    await g.autocomplete("test", "influence", "KK", sheet=n)
    labels = [r["label"] for r in g.line["messages"][-1]["choices"]]
    assert len(set(labels)) == 2 and all(len(s) <= 100 for s in labels)


async def together(g):
    n = g.number("Amber")
    g.fixture("score", "Amber", "Bl", 22)
    g.fixture("score", "Amber", "Fl", 25)
    await take(g, "Pebble", feed=(22, 37))
    await gain(g, n, 7)
    await g.press(await g.cmd("wound corruption", sheet=n), "Test · Kiting", feed=(9, 9))
    await add(g, await g.section(n, "Influence"), "Hill", 2)
    assert g.has("im_corruption", character_id=n, total=7, test_id=g.last("tests", "test_id"))
    await g.press(await g.cmd("wound corruption", sheet=n), "Apply Corruption")
    assert g.shows("Lost 2 Corruption")
    await g.press(await g.cmd("wound corruption", sheet=n), "Resolved by hand")
    await g.cmd("sheet", sheet=n, name="Twin")
    twin = g.number("Twin")
    assert g.has("im_corruption", character_id=twin, total=5, due=0)
    assert g.has("im_afflictions", character_id=twin, name="Fog")
    assert g.has("im_standing", character_id=twin, faction="Hill", rating=2)
    await g.page(twin, "Influence")
    assert not g.shows("Check Notes")


async def previous(g):
    page = await g.section(g.number("Amber"), "Influence")
    if g.has("im_standing", contact="Kite 25"):
        return await g.press(page, "Next")
    for i in range(26):
        page = await add(g, page, "Hill", 1, f"Kite {i}")
    return page


async def first_contacts(g):
    if not g.has("im_standing", contact="Kite 25"):
        await previous(g)
    return await g.section(g.number("Amber"), "Influence")


async def private_grant(g):
    await grant_press(g)
    return await g.cmd("rolls", number=g.last("tests", "test_id"))


async def grant_press(g):
    if not g.has("im_talents", entry="blue_string"):
        await take(g, "Blue String", "Hill", source="creation")
    return await g.cmd("test", sheet=g.number("Amber"), subject="Spark", feed=(2, 3))


async def checked(g):
    n = g.number("Amber")
    await start(g, ("hero", "Amber"))
    prompt = await g.cmd("cast influence", sheet=n, checked=True, who=GM)
    await g.press(prompt, "Confirm", who=GM)
    await g.page(n, "Influence")
    assert not g.shows("Check Notes")


async def reminder(g):
    n = g.number("Amber")
    if g.has("im_standing_seed", character_id=n):
        n = g.sheet("Copper")
        await g.restart()
    return await g.section(n, "Influence")


async def omitted(g):
    n = g.number("Amber")
    if not g.has("im_standing", contact="Kit"):
        await start(g, ("hero", "Amber"))
        await add(g, await g.section(n, "Influence"), "Hill", 1, "Kit")
    choice = (await g.autocomplete("test", "influence", "Kit", sheet=n))[1]
    return await g.cmd("test", sheet=n, subject="Spark", influence=choice, feed=(2, 3))


async def omitted_private(g):
    await omitted(g)
    return await g.cmd("rolls", number=g.last("tests", "test_id"))


def register(add):
    add("fix.together", together)
    add("fix.shortened", shortened)
    add("fix.previous", button(previous, "Previous"))
    add("fix.next", button(first_contacts, "Next"))
    add("fix.privategrant", button(private_grant, "+3 SL · Blue String · Hill"))
    add("fix.grant", button(grant_press, "+3 SL · Blue String · Hill"))
    add("fix.checked", checked)
    add("fix.dismiss", button(reminder, "Dismiss Notes reminder"))
    add("fix.personal", button(omitted, "Restore personal faction"))
    add("fix.private", button(omitted_private, "Restore personal faction"))
    add("fix.link", audience, "standing")
    add("fix.linkmission", audience, "standing_mission")
    add("fix.linkaward", audience, "xp_award")
    for case in (restricted, restore, rename, replacement, bounds, legacy, search):
        add("fix." + case.__name__, case)
    for case in (guided, backfill, owner, mission, social, secrecy, patron, grants):
        add(case.__name__, case)
    section = press_then(details, "Influence")
    add("controls.open", button(details, "Influence"))
    add("controls.back", button(section, "View sheet"))
    add("controls.add", button(section, "Add Influence"))
    add("controls.form", form(section, "Add Influence", ("Hill", "Kite", "-2", "3")))
    add("controls.edit", button(entered, "Edit"))
    add("controls.remove", button(entered, "Remove"))
    for key in ("Confirm", "Cancel"):
        add("controls.drop." + key.lower(), button(press_then(entered, "Remove"), key))
        add("controls.unusual." + key.lower(), button(unusual, key))
    add("controls.effect", button(conditional, "+1 Disadvantage · effect 1"))
    add("controls.private", button(private_effect, "+1 Disadvantage · effect 1"))
