"""The owner sees exactly which other people's work will close."""
from cases._housekeeping import card
from cases.im_campaign import GM, player, review
from cases.im_conditions import join
from cases.im_controls import _fighters, struck_back
from cases.im_extended import theatre
from cases.im_influence import WITHDRAW, grid, request


def notice(g, text):
    posts = [m for m in g.line["messages"] if m["kind"] == "channel" and not m.get("private") and text in (m.get("content") or "")]
    assert len(posts) == 1 and posts[0]["mentions"] == {"parse": []}, g.line["messages"]
    return posts[0]["content"]


async def leave(g):
    await g.press(await g.cmd("campaign leave"), "Confirm")


async def lead(g, changed):
    task = await theatre(g)
    n = g.number("Amber")
    await g.cmd("test", sheet=g.number("Birch"), subject="Whistling", task=task, who="peer", feed=(4, 2))
    roll = g.last("tests", "test_id")
    await leave(g)
    prompt = await g.press(await card(g, n), "Delete")
    assert g.shows(f"#{task} Repair the bell") and g.shows("discards"), g.line["messages"]
    if changed:
        await g.press(await g.cmd("extended edit", task=task, action="cancel", who=GM), "Confirm", who=GM)
        prompt = await g.press(prompt, "Confirm")
        assert g.has("characters", character_id=n) and not g.shows("Repair the bell")
    await g.restart(prompt, "Confirm")
    assert not g.has("characters", character_id=n), g.line["messages"]
    assert not g.has("im_tasks", task_id=task)
    assert g.db.execute("""
        SELECT 1 FROM events JOIN event_causes USING(event_id)
        WHERE events.kind='extended' AND event_causes.record_id=? AND events.campaign_id IS NOT NULL
        AND lines LIKE '%cancelled%' AND lines LIKE '%discard%'
    """, (roll,)).fetchone()
    if not changed:
        edits = [m for m in g.line["messages"] if m["kind"] == "edit"]
        assert any("Repair the bell" in str(m) and "Cancelled" in str(m) for m in edits)
        assert any("This roll was discarded" in str(m) for m in edits)
        line = notice(g, "Repair the bell")
        assert f"#{next(iter(g.shown(roll).values()))}" in line and f"<@{g.uid('peer')}>" in line and "deleted" in line
        await g.cmd("rolls", number=roll, who="peer")
        assert g.shows("This roll was discarded"), g.line["messages"]


async def attack(g, action):
    n, _ = await _fighters(g, "brolly")
    await g.cmd("campaign create", name="Bridge", who=GM)
    await join(g, n)
    await join(g, g.number("Guard"), "peer")
    await struck_back(g)
    await leave(g)
    prompt = await g.press(await card(g, n), action)
    assert g.shows("return blow") and g.shows("no damage"), g.line["messages"]
    await g.press(prompt, "Confirm")
    notice(g, "return blow")
    assert g.has("events", kind="sheet.retired", character_id=n)
    if action == "Archive":
        assert g.has("archived_characters", character_id=n)
    else:
        assert not g.has("characters", character_id=n)


async def influence(g, action):
    await grid(g)
    old = await request(g)
    who = "hero" if action == "leave" else GM
    cmd = "campaign leave" if action == "leave" else "gm " + action
    prompt = await g.cmd(cmd, who=who, **({"player": player(g)} if action == "remove" else {}))
    assert g.shows("Influence request on #") and g.shows("will close"), g.line["messages"]
    await g.press(prompt, "Confirm", who=who)
    assert g.has("im_influence_requests", status="released")
    assert g.has("events", kind="influence_cancel")
    assert any("Closed Influence request on #" in str(m) and not m["private"] for m in g.line["messages"])
    assert any("Closed Influence request" in str(m) and m["private"] for m in g.line["messages"])
    await g.press(old, WITHDRAW)
    assert g.shows("request closed")


async def application(g):
    old = await review(g)
    prompt = await g.press(await card(g, g.number("Amber")), "Archive")
    assert g.shows("Request to join Gate"), g.line["messages"]
    await g.press(prompt, "Confirm")
    assert "Gate" in notice(g, "withdrew")
    await g.press(old, "Approve", who=GM)
    assert g.shows("withdrawn when the sheet was archived"), g.line["messages"]
    await g.cmd("gm panel", who=GM)
    assert not g.has("campaign_people", status="requested")


async def exposure(g, action, rolled=False):
    from cases.im_campaign import seated
    n = g.number("Amber")
    await seated(g)
    opened = await g.cmd("cast corruption", sheet=n, amount=3, who=GM)
    copies = [(opened, "Take full"), (await g.cmd("wound corruption", sheet=n), "Cancel exposure")]
    if rolled:
        rolled_post = await g.press(opened, "Resist · Whistling", who=GM, feed=(1, 2))
        copies.append((rolled_post, "Apply Corruption"))
        assert g.has("tests", character_id=n), g.line["messages"]
    await leave(g)
    prompt = await g.press(await card(g, n), action)
    assert g.shows("pending Corruption choice"), g.line["messages"]
    live = action == "Archive" and not rolled
    await (g.press if live else g.restart)(prompt, "Confirm")
    notice(g, "pending Corruption choice")
    assert g.has("events", character_id=n, kind="corruption", actor=str(g.uid("hero")))
    edits = [m for m in g.line["messages"] if m["kind"] == "edit" and not m["private"]]
    assert len(edits) == len(copies) and all(not m["controls"] for m in edits), edits
    for old, key in copies:
        if live:
            await g.press(old, key, who=GM)
        else:
            await g.dead(old, key, GM, True)
        assert g.shows("closed because a sheet was " + action.lower() + "d"), g.line["messages"]
        assert not g.line["dice"] and all(m["private"] for m in g.line["messages"])


async def threshold(g, action):
    from cases.im_corruption import gain
    n = g.sheet(Sp=44, Bl=24, Fl=26)
    first = await gain(g, n, 8)
    test = await g.press(first, "Test · Whistling", feed=(1, 2))
    resumed = await g.cmd("wound corruption", sheet=n)
    await g.press(await g.press(await card(g, n), action), "Confirm")
    edits = [m for m in g.line["messages"] if m["kind"] == "edit" and not m["private"]]
    assert len(edits) == 3 and all(not m["controls"] for m in edits), g.line["messages"]
    if action == "Archive":
        assert g.db.execute("SELECT 1 FROM im_corruption WHERE character_id=? AND due=1 AND test_id IS NULL",
                            (n,)).fetchone()
    for post, key in ((first, "Test · Whistling"), (test, "Apply Corruption"), (resumed, "Apply Corruption")):
        await g.press(post, key)
        assert g.shows("closed because a sheet was " + action.lower() + "d") and not g.line["dice"]
    await g.dead(first, "Test · Whistling", "hero", True)
    assert g.shows("closed because a sheet was " + action.lower() + "d") and not g.line["dice"]


async def granted_threshold(g):
    from cases.im_talents import take
    n = g.number("Amber")
    g.fixture("score", "Amber", "Bl", 29)
    g.fixture("score", "Amber", "Fl", 25)
    await take(g, "Blue String", "Harbour")
    assert g.has("events", character_id=n) and not g.has("events", character_id=n, kind="corruption")
    post = await g.cmd("wound corruption", sheet=n)
    test = await g.press(post, "Test · Kiting", feed=(1, 2))
    assert g.has("im_corruption", character_id=n, due=1)
    opening, = g.db.execute("SELECT follows FROM events WHERE character_id=? AND kind='corruption'", (n,)).fetchone()
    assert opening is None
    await g.press(await g.press(await card(g, n), "Archive"), "Confirm")
    await g.press(test, "Apply Corruption")
    assert g.shows("closed because a sheet was archived") and not g.line["dice"]


async def fumble(g):
    from cases import im_card_rolls as cards
    hero, blade, n, _ = await cards.ready(g)
    post = await cards.attack(g, hero, blade, n, 2, 3, 4, 5, 1, 1)
    await g.press(post, "Oppose: Cane", who=GM, feed=(8, 8))
    choice = await g.cmd("rolls", number=g.last("tests", "test_id"), who=GM)
    assert choice.has("Roll the Fumble")
    await g.press(choice, "Apply", who=GM)
    prompt = await g.press(await g.cmd("sheet", sheet=n, who=GM), "Delete", who=GM)
    assert g.shows("unrolled Fumble"), g.line["messages"]
    await g.restart(prompt, "Confirm", who=GM)
    notice(g, "unrolled Fumble")
    assert not g.has("events", kind="attack_fumble")
    await g.cmd("rolls", number=g.last("tests", "test_id"), who=GM)
    assert "Fumble left unrolled" in str(g.line["messages"]), g.line["messages"]


async def reapplied(g):
    await review(g)
    n = g.number("Amber")
    prompt = await g.press(await card(g, n), "Archive")
    await g.cmd("campaign join", sheet=str(n))
    again = await g.restart(prompt, "Confirm")
    assert g.has("campaign_people", status="requested") and g.shows("Request to join Gate")
    await g.press(again, "Confirm")
    notice(g, "withdrew")


async def manual(g, shooter, fresh=False):
    from cases import im_attacks as attacks
    hazel, gun = attacks.armed(g, "Hazel", "hero", "peashooter")
    birch, _ = await attacks.seated(g, "Birch", "peer")
    post = await attacks.attack(g, hazel, gun, birch, 4, 10, 1, 1, 1, 1)
    await g.press(post, "Dodge", who="peer", feed=(4, 10))
    roll = g.last("tests", "test_id")
    who, sheet = ("hero", hazel) if shooter else ("peer", birch)
    page = await g.cmd("sheet", sheet=sheet, who=who)
    prompt = await g.press(page, "Delete", who=who)
    assert g.shows("stays with its owner" if shooter else "manual ruling"), g.line["messages"]
    await g.press(prompt, "Confirm", who=who)
    assert not g.has("characters", character_id=sheet)
    view = await g.cmd("rolls", number=roll, who="peer" if shooter else "hero")
    assert "declined" not in str(g.line["messages"]), g.line["messages"]
    if shooter:
        key = "Close: settled by hand"
        original = view.get(key)

        def check(answer, *, closed):
            lines = [m for m in g.line["messages"] if m["kind"] != "defer"]
            assert any(m["private"] and answer in str(m) for m in lines), lines
            assert all(m["private"] or m["kind"] == "edit" for m in lines), lines
            actors = g.db.execute("SELECT actor FROM events WHERE kind='attack_manual' AND character_id=?",
                                  (birch,)).fetchall()
            assert [actor for actor, in actors] == ([str(g.uid("peer"))] if closed else [])

        if not fresh:
            await g.click(original, key, "hero")
            check("Only the person who opened", closed=False)
            await g.click(original, key, "peer")
            check("Birch: settled by hand", closed=True)
            await g.click(original, key, "peer")
            check("already applied or declined", closed=True)
        await g.restart()
        await g.dead(view, key, "peer", True, components=True)
        check("Birch: settled by hand" if fresh else "already applied or declined", closed=True)
    else:
        assert "manual ruling closed" in str(g.line["messages"]), g.line["messages"]


async def many(g):
    await grid(g)
    for _ in range(52):
        await request(g)
    await leave(g)
    for private in (False, True):
        text = "\n".join(m.get("content") or "" for m in g.line["messages"] if m["private"] == private)
        assert text.count("Closed Influence request on #") == 52, text


async def unrelated(g):
    from cases.im_attacks import armed, attack, seated
    hero, weapon = armed(g, "Lily", "hero", "brolly")
    other, _ = await seated(g, "Ray", "peer")
    await g.cmd("condition add", sheet=other, name="Tangled", who="peer")
    old = await attack(g, hero, weapon, other)
    await g.cmd("campaign create", name="NewTable", who=GM)
    g.at(929)
    page = await g.cmd("sheet", sheet=other, who="peer")
    prompt = await g.press(page, "Delete", who="peer")
    assert g.shows("Private confirmation"), g.line["messages"]
    await g.restart(prompt, "Confirm", who="peer")
    assert not g.has("characters", character_id=other)
    assert not any(not m["private"] and str(m["channel"]) == "965" for m in g.line["messages"])
    g.at(965)
    await g.press(old, "Confirm")
    assert g.shows("sheet was deleted"), g.line["messages"]


async def discarded_request(g):
    from cases.im_influence import ASK
    await grid(g)
    amber, birch = g.number("Amber"), g.number("Birch")
    await join(g, birch, "peer")
    await g.cmd("extended open", sheet=amber, name="Repair the bell", subject="Spark", needed=8, who=GM)
    task = g.last("im_tasks", "task_id")
    roll = await g.cmd("test", sheet=birch, subject="Whistling", task=task, who="peer", feed=(4, 2))
    await g.press(roll, ASK, who="peer")
    assert g.has("im_influence_requests", status="waiting"), g.line["messages"]
    await leave(g)
    await g.press(await g.press(await card(g, amber), "Delete"), "Confirm")
    assert g.has("im_influence_requests", status="released"), g.line["messages"]
    assert "stopped playing" not in str(g.line["messages"])
    leaving = await g.cmd("campaign leave", who="peer")
    assert not g.shows("Influence request")
    await g.press(leaving, "Confirm", who="peer")
    assert not g.has("events", kind="influence_cancel")


def register(add):
    add("threshold.granted", granted_threshold)
    add("discarded", discarded_request)
    add("unrelated", unrelated)
    add("manual.shooter", manual, True)
    add("manual.shooter.fresh", manual, True, True)
    add("manual.target", manual, False)
    add("many", many)
    add("fumble", fumble)
    add("discard", exposure, "Delete", True)
    add("reapplied", reapplied)
    for action in ("Delete", "Archive"):
        add("exposure." + action, exposure, action)
        add("threshold." + action, threshold, action)
    add("lead", lead, False)
    add("changed", lead, True)
    add("join", application)
    for action in ("Delete", "Archive"):
        add("attack." + action, attack, action)
    for action in ("leave", "remove", "end"):
        add("influence." + action, influence, action)
