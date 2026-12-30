"""Opening order, group checks and the recovery invitation."""
from cases.eote_campaign import GM, cast, confirm
from cases.eote_checks import pair
from cases.eote_fights import card
from cases.eote_table import messages, private, scalar


def active(posts):
    # Restore also edits an older copy with identical, disabled controls.
    posts.views = [(v, m) for v, m in posts.views if any(not c.disabled for c in v.children)]
    return posts


def retired(g):
    assert any(m["private"] and m.get("content") for m in g.line["messages"])
    assert any(m["kind"] == "edit" and m.get("controls") for m in g.line["messages"]), messages(g)


async def opening(g):
    await cast(g)
    return await g.cmd("cast encounter", who=GM)


async def check(g, post, who="hero", skill=0, recover=False, index=0, die=4):
    form = await g.press(post, "Recover strain" if recover else "Roll initiative", who=who)
    if who == GM:
        form = await g.option(form, g.r.MENU, index, who=who)
    preview = await g.fill(form, (g.form_choice(form, 0, skill),), "1 boo", (g.form_choice(form, 2, 0),), who=who)
    assert preview.has("Confirm"), messages(g)
    return await g.press(preview, "Confirm", who=who, feed=[die]*20)


async def lookup(g, who="hero"):
    n = scalar(g, "SELECT max(test_id) FROM tests")
    await g.cmd("rolls", roll=n, who=who)
    await g.cmd("report", "Check the outcome", who=who, **g.shown(n))


async def end(g, post):
    prompt = await g.press(post, "End encounter", who=GM)
    return await g.press(prompt, "Confirm", who=GM)


async def competing(g):
    post = await opening(g)
    first = await g.press(post, "End encounter", who=GM)
    await g.press(first, "Cancel", who=GM)
    await g.press(first, "Confirm", who=GM)
    assert scalar(g, "SELECT status FROM eote_encounters") == "open"
    stale = await g.press(post, "End encounter", who=GM)
    menu = await g.cmd("cast encounter", who=GM)
    new = active(await g.press(menu, "Restore here", who=GM))
    await g.press(stale, "Confirm", who=GM)
    private(g)
    second = await g.press(new, "End encounter", who=GM)
    from cases.eote_campaign import person
    await g.cmd("gm assistant", who=GM, player=person(g, "peer"), enabled=True)
    prompt = await g.press(new, "End encounter", who="peer")
    await g.press(prompt, "Confirm", who="peer")
    await g.press(prompt, "Confirm", who="peer")
    await g.press(second, "Confirm", who=GM)
    private(g)
    assert scalar(g, "SELECT count(*) FROM eote_recovery") == 1


async def order(g):
    post = await opening(g)
    assert post.has("Roll initiative"), messages(g)
    await g.cmd("cast encounter", who=GM)
    private(g)
    await g.press(post, "Second manoeuvre")
    assert scalar(g, "SELECT strain FROM eote_sheets") == 3, messages(g)
    await check(g, post)
    assert scalar(g, "SELECT count(*) FROM eote_initiative") == 1, messages(g)
    await lookup(g)
    again = await g.press(post, "Roll initiative")
    await g.fill(again, ("star_sewing",), "", ("Save Destiny",))
    assert "Already rolled" in messages(g), messages(g)
    private(g)
    await g.press(post, "End encounter")
    private(g)
    offer = await end(g, post)
    assert offer.has("Recover strain"), messages(g)
    await g.press(post, "Second manoeuvre")
    retired(g)
    await check(g, offer, recover=True)
    assert scalar(g, "SELECT strain FROM eote_sheets") < 3, messages(g)
    await lookup(g)
    await g.press(offer, "Recover strain")
    private(g)


async def groups(g):
    a, b = await pair(g)
    await g.autocomplete("attack", "target", sheet=a)
    assert [x.value for x in g.suggestions[g.n]] == [b]
    for kind in ("rival", "nemesis", "minion"):
        await card(g, kind)
    post = await g.cmd("cast encounter", who=GM)
    for i in range(3):
        move = await g.press(post, "Second manoeuvre", who=GM)
        await g.option(move, g.r.MENU, i, who=GM)
        if i == 0:
            await g.option(move, g.r.MENU, i, who=GM)
            assert scalar(g, "SELECT max(wounds) FROM eote_sheets") == 3, messages(g)
        await check(g, post, GM, 1, index=i, die=3)
    post = await check(g, post, "hero", 1, die=3)
    assert "NPC" in messages(g) and "Player" in messages(g), messages(g)
    menu = await g.press(post, "Withdraw initiative", who=GM)
    await g.option(menu, g.r.MENU, who=GM)
    await check(g, post, "peer")
    assert scalar(g, "SELECT count(*) FROM eote_initiative WHERE withdrawn=0") == 4
    await end(g, post)


async def lapse(g):
    post = await opening(g)
    offer = await end(g, post)
    n = scalar(g, "SELECT character_id FROM characters")
    page = await g.cmd("sheet", sheet=n)
    rows = await g.press(page, "Recovery")
    await g.press(await g.press(rows, "Rest a night"), "Confirm")
    await g.press(offer, "Recover strain")
    private(g)
    for i in range(2):
        post = await g.cmd("cast encounter", who=GM)
        post = await g.press(post, "Open next encounter", who=GM)
        if i:
            await g.press(offer, "Recover strain")
            retired(g)
        offer = await end(g, post)
    await check(g, offer, skill=1, recover=True)


def close(unlink):
    async def run(g):
        post = await opening(g)
        if unlink:
            await confirm(g, "gm channel", link=False)
        else:
            await confirm(g, "gm end")
        assert scalar(g, "SELECT status FROM eote_encounters") == "closed", messages(g)
        await g.press(post, "Second manoeuvre")
        retired(g)
    return run


async def stale(g):
    post = await opening(g)
    form = await g.press(post, "Roll initiative")
    preview = await g.fill(form, ("star_sewing",), "", ("Save Destiny",))
    await end(g, post)
    await g.restart(preview, "Confirm")
    assert not scalar(g, "SELECT count(*) FROM eote_initiative"), messages(g)
    assert "closed" in messages(g), messages(g)


async def missing(g):
    from cases.eote_table import setup

    n = await cast(g)
    setup(g, "without_recovery")
    await g.cmd("cast encounter", who=GM)
    assert "recovery table" in messages(g)
    await g.cmd("cast card", name="Rain", kind="minion", who=GM)
    assert "recovery table" in messages(g)
    page = await g.cmd("sheet", sheet=n)
    rows = await g.press(page, "Recovery")
    await g.press(rows, "Rest a night")
    assert "recovery table" in messages(g)
    await confirm(g, "test", "hero", subject="root_binding", difficulty="still", feed=[3]*12)
    setup(g, "restore")
    await g.cmd("help")


async def restore(g):
    post = await opening(g)
    await check(g, post)
    origin = g.ch
    g.at(987)
    await g.cmd("gm channel", who=GM, campaign=str(scalar(g, "SELECT campaign_id FROM campaign_records")))
    menu = await g.cmd("cast encounter", who=GM)
    current = active(await g.press(menu, "Restore here", who=GM))
    g.at(origin)
    await g.press(post, "Second manoeuvre")
    retired(g)
    assert scalar(g, "SELECT count(*) FROM eote_initiative") == 1
    g.at(987)
    await end(g, current)
    g.at(origin)
    menu = await g.cmd("cast encounter", who=GM)
    offer = active(await g.press(menu, "Restore here", who=GM))
    await check(g, offer, recover=True)
    menu = await g.cmd("cast encounter", who=GM)
    restored = active(await g.press(menu, "Restore here", who=GM))
    await g.press(restored, "Recover strain")
    private(g)
    assert scalar(g, "SELECT count(*) FROM eote_encounters") == 1


async def lost(g):
    post = await opening(g)
    button = (await g.press(post, "End encounter", who=GM)).get("Confirm")
    await g.perform(GM, g.reader.ids.text(dict(press=g.address(*button), channel_failure="lost_reply")), ())
    assert "Restore here" in messages(g), messages(g)
    menu = await g.cmd("cast encounter", who=GM)
    offer = active(await g.press(menu, "Restore here", who=GM))
    await check(g, offer, recover=True)


async def relief(g, successes):
    post = await opening(g)
    for _ in range(2):
        await g.press(post, "Second manoeuvre")
    offer = await end(g, post)
    form = await g.press(offer, "Recover strain")
    prompt = await g.fill(form, (g.form_choice(form, 0, 0),), "3 boo", (g.form_choice(form, 2, 0),))
    await g.press(prompt, "Confirm", feed=[1]*successes + [3]*16)
    assert scalar(g, "SELECT strain FROM eote_sheets") == 6 - successes
    await lookup(g)


def register(add):
    for n in (0, 1, 3):
        add(f"relief{n}", relief, n)
    add("competing", competing)
    add("lost", lost)
    add("restore", restore)
    add("missing", missing)
    add("stale", stale)
    add("lapse", lapse)
    add("unlink", close(True))
    add("close", close(False))
    add("order", order)
    add("groups", groups)
