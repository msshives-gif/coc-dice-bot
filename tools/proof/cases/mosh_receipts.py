"""Offline receipts with independent choices, followed through a restart."""
from cases.mosh_contractors import hire, table
from cases.mosh_downtime import confirmed
from cases.mosh_ships import board, make
from cases.mosh_table import WARDEN, cast, enter, final_wound, pay, person, scalar


def register(add):
    for action in ("leave", "remove", "end"):
        add("unpaid." + action, unpaid, action)
    add("new_table", rejoin, True)
    add("paid_first", together, True)
    add("removed", covered, True)
    for case in (separate, together, shore, departure, covered, rejoin, overflow, loyalty):
        add(case.__name__, case)


def edits(g):
    rows = [m for m in g.line["messages"] if m["kind"] == "edit" and not m["private"]]
    assert all(m["mentions"] == {"parse": []} for m in rows), rows
    return rows


def changed(g, *choices):
    row, = edits(g)
    assert [b["label"] for b in row["controls"]] == list(choices), row
    return row


async def wound(g, n, kind, *faces):
    prompt = await g.cmd("warden damage", sheet=n, direct=True, kind=kind, who=WARDEN)
    return await g.press(prompt, "Confirm", who=WARDEN, feed=list(faces))


async def separate(g):
    n = await cast(g, stress="2")
    first = await wound(g, n, "chime", 9)
    second = await wound(g, n, "mist", 4)
    assert first.has("Death Save") and not first.has("Effect") and second.has("Effect")
    await g.restart(first, "Death Save", feed=[4])
    old = changed(g)
    assert "Death Save rolled" in old["content"] and "\n\n" not in old["content"]
    assert scalar(g, "SELECT stress FROM mosh_sheets") == 2
    await g.press(second, "Effect", feed=[2])
    assert changed(g)["post"] != old["post"]
    assert scalar(g, "SELECT stress FROM mosh_sheets") == 4
    later = await wound(g, n, "mist", 4)
    await g.dead(second, "Effect", "hero", True, feed=[1])
    assert later.has("Effect") and not g.line["dice"] and not edits(g)


async def together(g, pay_first=False):
    n = await cast(g, stress="2")
    both = await wound(g, n, "mist&chime", 4, 9)
    assert both.has("Death Save") and both.has("Effect")
    if pay_first:
        remaining = await g.restart(both, "Effect", feed=[2])
        prior = changed(g, "Death Save")
        await g.press(remaining, "Death Save", feed=[4])
    else:
        remaining = await g.press(both, "Death Save", feed=[4])
        prior = changed(g, "Effect", "Effect [+]", "Effect [−]")
        await g.restart(remaining, "Effect", feed=[2])
    assert changed(g)["post"] == prior["post"]
    assert scalar(g, "SELECT stress FROM mosh_sheets") == 4
    assert scalar(g, "SELECT count(*) FROM mosh_deaths WHERE test_id IS NOT NULL") == 1


async def shore(g):
    await enter(g, stress="6")
    await confirmed(g, "credits change", amount=100, reason="Wages")
    quote = await g.cmd("downtime shore", port="Ferry", advantage=True, feed=[1, 2, 3, 4])
    paid = await g.press(quote, "Confirm · pay 6 cr")
    retired = {changed(g)["post"]}
    post = await g.press(paid, "Roll Glee [−]", feed=[12, 15])
    retired.add(changed(g)["post"])
    choice = await g.restart(post, "Convert", feed=[1, 1, 2, 3])
    retired.add(changed(g)["post"])
    await g.restart(choice, "Above minimum · 4")
    retired.add(changed(g)["post"])
    assert len(retired) == 4
    await g.dead(post, "Convert", "hero", True, feed=[1, 1, 1, 1])
    assert not g.line["dice"] and not edits(g)


async def departure(g):
    await cast(g, mate=True)
    offers = await g.cmd("panic", feed=[2])
    assert offers.has("1 · I am Close") and offers.has("2 · I am Close")
    await confirmed(g, "campaign leave", "peer")
    old = changed(g)
    assert scalar(g, "SELECT count(*) FROM mosh_offers WHERE status='left'") == 2
    hazard = await g.cmd("hazard", hazard="ice")
    assert hazard.has("Record reminder")
    await confirmed(g, "warden end", WARDEN)
    assert "Record reminder" in changed(g)["content"] and old["post"] != edits(g)[0]["post"]
    assert scalar(g, "SELECT stage FROM mosh_care") == "left"


async def covered(g, remove=False):
    n = await cast(g)
    post = await final_wound(g, n)
    seal = await g.press(post, "Death Save", who=WARDEN, feed=[4 if remove else 10])
    assert "\n\n" not in changed(g)["content"]
    if remove:
        await confirmed(g, "warden remove", WARDEN, player=person(g))
    else:
        await confirmed(g, "campaign leave")
    assert not edits(g)
    await g.cmd("warden invite", who=WARDEN, player=person(g))
    await g.cmd("campaign join", sheet=str(n))
    await g.restart(seal, "Check vitals · one turn")
    changed(g)
    if remove:
        assert "Coma" in str(g.line["messages"])
    else:
        from engine.table import results
        event = scalar(g, "SELECT seal_event FROM mosh_deaths")
        covered_post = results.receipt_address(g.db, event, "covered")
        revealed_post = results.receipt_address(g.db, event, "revealed")
        assert covered_post and revealed_post and covered_post[1] != revealed_post[1]
        assert covered_post[0] == revealed_post[0] == "965"


async def rejoin(g, another=False):
    n = await cast(g)
    post = await final_wound(g, n)
    await confirmed(g, "campaign leave")
    gm = "peer" if another else WARDEN
    if another:
        g.at(939)
        await g.cmd("campaign create", name="Willow", who=gm)
    await g.cmd("warden invite", who=gm, player=person(g))
    await g.cmd("campaign join", sheet=str(n))
    if another:
        g.at(965)
    await g.dead(post, "Death Save", "hero", True)
    late = str(g.line["messages"])
    assert not g.line["dice"] and ("left" in late if another else "/vitals" in late and "left" not in late)
    if another:
        await g.cmd("warden waiting", who=WARDEN)
        assert "Carried" not in str(g.line["messages"])
        g.at(939)
        assert not (await g.cmd("vitals", sheet=n, who=WARDEN)).has("Owed Death Save")
    await g.cmd("warden waiting", who=gm)
    assert "Carried Death Save" in str(g.line["messages"]) and f"/vitals sheet:{n}" in str(g.line["messages"])
    preview = await g.cmd("warden end", who=gm)
    assert "Carried Death Save · 1" in str(g.line["messages"])
    await g.press(preview, "Cancel", who=gm)
    called = await g.cmd("vitals", sheet=n, who=gm)
    prompt = await g.press(called, "Owed Death Save", who=gm)
    sealed = await g.restart(prompt, "Confirm", who=gm, feed=[4])
    assert not edits(g) and sealed.has("Check vitals · one turn"), g.line["messages"]
    assert scalar(g, "SELECT campaign_id FROM mosh_deaths") == scalar(
        g, "SELECT campaign_id FROM campaign_cast WHERE status='active'")
    test = scalar(g, "SELECT test_id FROM mosh_deaths")
    code = g.shown(test)["code"]
    assert f"Death Save #{code}" in str(g.line["messages"])
    assert code in scalar(g, "SELECT lines FROM events WHERE kind='vitals'")
    await g.cmd("warden waiting", who=gm)
    assert f"Death Save #{code}" in str(g.line["messages"])
    preview = await g.cmd("warden end", who=gm)
    assert f"Death Save #{code}" in str(g.line["messages"])
    await g.press(preview, "Cancel", who=gm)
    await g.press(sealed, "Check vitals · one turn")
    assert "Coma" in str(g.line["messages"])
    await g.dead(sealed, "Check vitals · one turn", gm, True)
    assert f"/rolls code:{code}" in str(g.line["messages"])
    await g.cmd("rolls", **g.shown(test), who=gm)
    assert "Coma" in str(g.line["messages"])


async def overflow(g):
    n = await cast(g)
    ship = await make(g)
    await board(g, ship)
    page = await g.cmd("sheet", sheet=n)
    picker = await g.press(await g.press(page, "Skills"), "Choose skill")
    filtered = await g.fill(await g.press(picker, "Search"), "Cloud")
    await g.press(await g.option(filtered, g.r.MENU), "Take")
    for i in range(8):
        await confirmed(g, "warden condition", WARDEN, sheet=n, note=str(i) + "a" * 130)
    await g.cmd("ship check", who=WARDEN, ship=ship, subject="systems", helper=n, skill="cloud_pleating", feed=[21])
    roll = scalar(g, "SELECT max(test_id) FROM tests")
    g.setup.append(["without_ships"])
    g.game.prepare(g, g.setup)
    await g.cmd("rolls", **g.shown(roll), who=WARDEN)
    assert "No ship data installed" in str(g.line["messages"]) and "Campaign ended" not in str(g.line["messages"])
    g.setup.append(["restore_content"])
    g.game.prepare(g, g.setup)
    await g.cmd("rolls", **g.shown(roll), who=WARDEN)


async def loyalty(g):
    await table(g)
    card, first = await hire(g, occupation="Kite mender")
    assert first.has("Pay first month")
    await confirmed(g, "contractor adjust", WARDEN, card=card, field="loyalty", amount=25)
    public = await g.cmd("contractor check", card=card, subject="loyalty", feed=[7])
    assert public.has("Override Loyalty · Warden"), g.line["messages"]
    private = await g.cmd("contractor check", card=card, subject="loyalty", who=WARDEN, secret=True, feed=[7])
    await g.press(private, "Reveal", who=WARDEN)
    assert any(b["label"].startswith("Override Loyalty") for m in g.line["messages"]
               if not m["private"] for b in m.get("controls", ()))
    await confirmed(g, "warden end", WARDEN)
    closed = edits(g)
    assert len({m["post"] for m in closed}) == 3 and all(not m["controls"] for m in closed), g.line["messages"]


async def unpaid(g, action):
    n = await cast(g, stress="2")
    hit = await wound(g, n, "mist", 4)
    assert hit.has("Effect") and not hit.has("Death Save")
    if action == "leave":
        await confirmed(g, "campaign leave")
    elif action == "remove":
        await confirmed(g, "warden remove", WARDEN, player=person(g))
    else:
        await confirmed(g, "warden end", WARDEN)
    changed(g)
    if action == "remove":
        await g.cmd("warden invite", who=WARDEN, player=person(g))
        await g.cmd("campaign join", sheet=str(n))
    await g.dead(hit, "Effect", "hero", True, feed=[2])
    assert not g.line["dice"] and "Armour & Bleeding" in str(g.line["messages"]), g.line["messages"]
    assert scalar(g, "SELECT stress FROM mosh_sheets") == 2
    g.at(939)
    await pay(g, "Effect", 2)
    assert not edits(g) and scalar(g, "SELECT stress FROM mosh_sheets") == 4
