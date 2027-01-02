"""Fresh and used controls added to Edge's creation, Finish and sharing screens."""
from cases._finish_offers import join
from cases.eote_campaign import person
from cases.eote_controls import then
from cases.eote_creation import answers, split
from cases.eote_guidance import hidden, shopping
from cases.eote_open import start
from cases.eote_progress_controls import funded
from cases.eote_table import enter, messages, private, scalar


async def presses(g, page, key, fresh):
    """Yield the first live response, repeat and recovered copy for effect checks."""
    args = {}
    if key is None:
        key = g.r.MENU
        args["value"] = page.get(key)[2].options[0].value
    if not fresh:
        before = scalar(g, "SELECT count(*) FROM events")
        await g.press(page, key, who="peer", **args)
        private(g)
        assert scalar(g, "SELECT count(*) FROM events") == before
        yield "first", await g.press(page, key, **args)
        yield "repeat", await g.press(page, key, **args)
    yield "restart", await g.restart(page, key, **args)


async def carried_join(g, name, fresh):
    """Request one campaign after restart, then use the invitation still on the receipt."""
    other = "Quay" if name == "Bay" else name
    await g.cmd("campaign create", name=name, who="third")
    invited = scalar(g, "SELECT campaign_id FROM campaign_records")
    await g.cmd("gm invite", player=person(g), who="third")
    await g.cmd("gm channel", link=False, who="third")
    await g.cmd("campaign create", name=other, who="peer")
    requested, = g.db.execute("SELECT campaign_id FROM campaign_records WHERE campaign_id<>?", (invited,)).fetchone()
    page = await enter(g)
    sheet = scalar(g, "SELECT character_id FROM characters")
    label = "Join " + name
    original = page.get(label + (f" #{invited}" if name == other else ""))[2].custom_id
    request = "Join " + other + (f" #{requested}" if name == other else "")
    post = g.line["messages"][0]["post"]
    remaining = await g.restart(page, request, components=True)
    assert remaining.private().get(label)[2].custom_id == original and not remaining.has(request)
    reply, notice = g.line["messages"]
    assert reply["private"] and reply["post"] == post and reply["to"] == "hero"
    assert reply["content"].startswith(f"You asked to join **{other}** with **Pip**.")
    assert not notice["private"] and f"wants to join **{other}** with **Pip**." in notice["content"]

    def check(joined):
        assert not g.line["dice"]
        hero = str(g.uid("hero"))
        assert [tuple(r) for r in g.db.execute(
            "SELECT campaign_id, pending_character_id, user_id FROM campaign_people WHERE status='requested'"
        )] == [(requested, sheet, hero)]
        assert [tuple(r) for r in g.db.execute(
            "SELECT campaign_id, character_id, user_id FROM campaign_cast WHERE status='active'"
        )] == ([(invited, sheet, hero)] if joined else [])
        assert scalar(g, "SELECT count(*) FROM events WHERE kind='join'") == int(joined)

    def refused(who, text, events):
        reply, = g.line["messages"]
        assert reply["kind"] == "send_message" and reply["private"] and reply["to"] == who
        assert reply["content"] == text, messages(g)
        assert scalar(g, "SELECT count(*) FROM events") == events

    check(False)
    if not fresh:
        events = scalar(g, "SELECT count(*) FROM events")
        await g.press(remaining, label, who="peer")
        refused("peer", "⚠️ Only the person who opened this can use it.", events)
        check(False)
    joined = await g.restart(remaining, label, components=True) if fresh else await g.press(remaining, label)
    check(True)
    receipt = g.line["messages"][0]
    assert all(m["private"] and m["to"] == "hero" for m in g.line["messages"])
    assert receipt["kind"] == "edit_message" and receipt["post"] == post
    assert receipt["content"].splitlines()[0] == f"**Pip** joined **{name}**."
    assert not joined.has(label) and not joined.has(request)
    if not fresh:
        events = scalar(g, "SELECT count(*) FROM events")
        lead = "This screen timed out or the bot restarted. Nothing was saved by this press.\n"
        hint = "\nUse /sheet to open your list again."
        await g.press(remaining, label)
        refused("hero", lead + "This was already saved." + hint, events)
        check(True)
        # After restart the edited receipt no longer contains the pressed ID.
        await g.restart(remaining, label, components=True)
        refused("hero", lead + "This is no longer available." + hint, events)
        check(True)


async def reroll(g, reach, result, fresh):
    page = await reach(g)
    saved = answers(g)
    async for mode, response in presses(g, page, "Roll again", fresh):
        assert not g.line["dice"] and answers(g) == saved
        if mode == "first":
            assert response.get("Confirm")[2].style.name == "danger" and result in messages(g)
        if mode == "restart":
            assert response.has("Roll again")


async def share(g, label, fresh):
    if label == "Post it again":
        page = await g.restart(await start(g), "Review")
    else:
        page = await g.cmd("sheet", name="Leaf", guided=True, open_build=True)

    def runs():
        return [tuple(r) for r in g.db.execute("SELECT run,message FROM open_builds")]

    original = runs()
    expected = original
    async for mode, reply in presses(g, page, label, fresh):
        if mode == "first" and label != "Cancel":
            expected = runs()
            assert len(expected) == 1 and expected != original and reply.has("Stop sharing")
        else:
            private(g)
            assert runs() == expected
            if mode == "first":
                assert "Not shared" in messages(g)


async def weapons(g, source, label, expected, fresh):
    page = await source(g)
    async for mode, reply in presses(g, page, label, fresh):
        assert scalar(g, "SELECT credits FROM eote_sheets") == 100
        assert not scalar(g, "SELECT count(*) FROM eote_weapons")
        if mode == "first":
            if expected == "form":
                assert reply.form()[0].title == "Weapon"
            else:
                assert reply.has(expected), messages(g)


async def purchase(g, source, paid, label, fresh):
    page = await source(g)
    async for mode, _ in presses(g, page, label, fresh):
        bought = label == "Confirm"
        assert scalar(g, "SELECT credits FROM eote_sheets") == (71 if paid and bought else 100)
        assert [r[0] for r in g.db.execute("SELECT name FROM eote_weapons")] == (["Sky bell"] if bought else [])


async def adjust(g, submit, fresh):
    page = await g.press(await shopping(g), "Weapons")
    if submit:
        form = await g.press(page, "Adjust credits")
        if not fresh:
            await g.fill(form, "410", who="peer")
            assert scalar(g, "SELECT credits FROM eote_sheets") == 440
            for _ in range(2):
                await g.fill(form, "410")
                assert scalar(g, "SELECT credits FROM eote_sheets") == 410
        await g.restart(form, "form", fields={"#0": "410"})
        assert scalar(g, "SELECT credits FROM eote_sheets") == (440 if fresh else 410)
    else:
        async for mode, reply in presses(g, page, "Adjust credits", fresh):
            assert scalar(g, "SELECT credits FROM eote_sheets") == 440
            if mode == "first":
                assert reply.form()[0].title == "Adjust credits"


def register(add):
    def both(name, script, *args):
        for fresh in (False, True):
            add(name + (".fresh" if fresh else ".used"), script, *args, fresh)

    for name in ("Dusk", "Harbor", "Quay"):
        for fresh in (False, True):
            add("join." + name + (".fresh" if fresh else ".used"), join, enter, "gm", name, fresh)
    for route in ("invite", "request"):
        for fresh in (False, True):
            add("join.Myrtle." + route + (".fresh" if fresh else ".used"), join, enter, "gm", "Myrtle", fresh, route)
    for name in ("Bay", "Myrtle"):
        both("join.carried." + name, carried_join, name)
    both("open", share, "Open build here")
    both("decline", share, "Cancel")
    both("repost", share, "Post it again")
    both("obligation", reroll, split, "Tide")
    both("motive", reroll, hidden, "Sand")
    both("adjust", adjust, False)
    both("adjust.form", adjust, True)
    rows = then(funded, "Weapons")
    picker = then(rows, "Pick from list")
    card = then(picker, None)
    both("list", weapons, rows, "Pick from list", "Type it")
    both("pick", weapons, picker, None, "Add and pay")
    both("type", weapons, picker, "Type it", "form")
    both("cancel", weapons, picker, "Cancel", "Add weapon")
    both("back", weapons, card, "Back to the list", "Type it")
    for key, action in (("pay", "Add and pay"), ("free", "Add free")):
        both(key, weapons, card, action, "Confirm")
        for label in ("Confirm", "Cancel"):
            both(key + "." + label, purchase, then(card, action), key == "pay", label)
