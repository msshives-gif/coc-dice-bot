"""Invented tasks. Acceptance fixes the latest readings in one attempt."""
from cases._roll_lookup import missing, reply
from cases.im_campaign import GM, player
from cases.im_conditions import join
from cases.im_controls import five
from cases.im_disclosure import channel, edit, grid
from cases.im_influence import APPLY, ASK, LIST, REVEAL, SELECT, WITHDRAW, preview, request
from cases.im_superiority import USE, gm
from cases.im_tests import ADD, REROLL


async def campaign(g):
    amber, birch = g.number("Amber"), g.number("Birch")
    await g.cmd("campaign create", name="Canopy", who=GM)
    await join(g, amber)
    await join(g, birch, "peer")
    await g.cmd("extended open", sheet=amber, name="Repair the bell", subject="Spark", needed=8)
    assert g.shows("Only a current GM") and all(m["private"] for m in g.line["messages"])
    await g.cmd("extended open", sheet=amber, name="Repair the bell", subject="Spark", needed=8,
                maximum=3, pace="One shift", who=GM)
    assert g.shows("0 of 8") and not g.line["messages"][0]["private"], g.line["messages"]
    task = g.last("im_tasks", "task_id")
    await g.autocomplete("test", "task", "bell")
    first = await g.cmd("test", sheet=amber, subject="Spark", task=task, feed=(1, 2))
    assert g.shows("+3 SL pending"), g.line["messages"]
    await g.cmd("extended count", task=task, who=GM)
    assert g.has("im_tasks", total=3, attempts=1) and g.shows("+3 SL counted"), g.line["messages"]
    await g.press(first, ADD)
    assert g.has("im_tasks", total=3) and g.has("im_sheets", character_id=amber, fate_now=9)
    await g.cmd("test", sheet=amber, subject="Spark", task=task, feed=(4, 7))
    assert g.shows("-1 SL pending") and g.shows("-0 SL counts as -1 SL")
    await g.cmd("extended count", task=task)
    assert g.shows("Only a current GM")
    await g.cmd("extended count", task=task, who=GM)
    assert g.has("im_tasks", total=2, attempts=2) and g.shows("-0 SL counts as -1 SL")
    await g.restart()
    await g.cmd("extended list", sheet=amber, who=GM)
    assert g.shows("2 of 8")
    await gm(g, "set", 2)
    await gm(g, "fight")
    roll = await g.cmd("test", sheet=amber, subject="Spark", task=task, feed=(8, 7))
    again = await g.press(roll, REROLL, feed=(2, 3))
    bought = await g.press(again, ADD)
    assert g.shows("+3 SL pending"), g.line["messages"]
    await g.press(bought, USE)
    assert g.shows("+5 SL pending") and g.has("im_tasks", total=2)
    await g.cmd("test", sheet=birch, subject="Whistling", task=task, who="peer", feed=(4, 2))
    assert g.shows("+1 SL pending")
    await g.cmd("extended list", sheet=amber)
    await g.cmd("extended count", task=task, who=GM)
    assert g.has("im_tasks", total=8, state="complete", attempts=3) and g.shows("8 of 8 SL") and g.shows("Complete")
    await g.cmd("extended count", task=task, who=GM)
    assert g.shows("No more attempts")
    await g.cmd("test", sheet=amber, subject="Spark", task=task)
    assert g.shows("No more attempts") and all(m["private"] for m in g.line["messages"])
    await g.cmd("rolls", number=g.last("tests", "test_id"), who="peer")
    assert g.shows("+1 SL counted") and g.shows("Complete")


async def solo(g):
    sheet = g.number("Amber")
    await g.cmd("extended open", sheet=sheet, name="Find the kite", subject="Spark", needed=5, modifier=10)
    task = g.last("im_tasks", "task_id")
    await g.cmd("extended edit", task=task, action="correct", amount=3)
    assert g.shows("0 → 3")
    await g.cmd("extended edit", task=task, action="goal", amount=8)
    assert g.shows("3 of 8")
    await g.cmd("test", sheet=sheet, subject="Spark", task=task, opposed=True)
    assert g.shows("opposition by hand")
    roll = await g.cmd("test", sheet=sheet, subject="Spark", task=task, feed=(9, 9))
    assert g.shows("Fumble") and g.shows("-4 SL pending"), g.line["messages"]
    await g.cmd("extended count", task=task)
    assert g.has("im_tasks", total=-1, state="negative") and g.shows("Failed")
    await g.restart(roll, REROLL, who="hero")
    assert g.has("im_sheets", character_id=sheet, fate_now=9)
    await g.cmd("extended open", sheet=sheet, name="Fresh start", subject="Spark", needed=5, maximum=1)
    assert g.shows("below zero") and g.shows("first attempt")
    task = g.last("im_tasks", "task_id")
    await g.cmd("test", sheet=sheet, subject="Spark", task=task, feed=(4, 4))
    assert g.shows("+0 SL counts as +1 SL")
    await g.cmd("extended count", task=task)
    assert g.has("im_tasks", total=1, state="exhausted")
    await g.cmd("extended open", sheet=sheet, name="Last try", subject="Spark", needed=5)
    task = g.last("im_tasks", "task_id")
    await g.cmd("test", sheet=sheet, subject="Spark", task=task, feed=(1, 4))
    await confirm_end(g, task, "cancel", "hero")
    assert g.shows("Cancelled") and g.shows("roll discarded")
    await g.cmd("extended count", task=task)
    assert g.shows("No more attempts")


async def manage(g):
    sheet = g.number("Amber")
    await g.press(await g.cmd("help"), g.r.MENU, value="extended")
    await g.autocomplete("extended open", "sheet", "Amb")
    await g.autocomplete("extended open", "subject", "Whist", sheet=sheet)
    await g.cmd("extended open", sheet=sheet, name="Paper boats", subject="Whistling", needed=7, difficulty="Stormy")
    task = g.last("im_tasks", "task_id")
    await g.cmd("sheet", sheet=sheet, name="Cedar")
    assert not g.has("im_tasks", character_id=g.number("Cedar"))
    await g.cmd("test", sheet=sheet, subject="Whistling", task=task, feed=(2, 7))
    assert g.shows("Target 31")
    test = g.last("tests", "test_id")
    await g.cmd("test", sheet=sheet, subject="Whistling", task=task)
    assert g.shows("already rolled")
    await g.cmd("extended edit", task=task, action="exclude", number=test)
    assert g.shows("Excluded roll") and g.has("im_tasks", attempts=0, total=0)
    await g.cmd("condition add", sheet=sheet, name="Breezy")
    await g.cmd("test", sheet=sheet, subject="Whistling", task=task, feed=(8, 3))
    assert not g.shows("Breezy")
    await g.cmd("rolls", number=g.last("tests", "test_id"))
    assert g.shows("Breezy")
    await confirm_end(g, task, "close", "hero")
    assert g.shows("Closed")
    await g.cmd("extended open", sheet=sheet, name="New boats", subject="Spark", needed=7)
    view = await g.cmd("sheet", sheet=sheet)
    await g.press(await g.press(view, "Delete"), "Confirm")
    assert not g.has("im_tasks", character_id=sheet) and not g.has("im_attempts", test_id=test)


async def together(g):
    amber, birch = g.number("Amber"), g.number("Birch")
    await g.cmd("campaign create", name="Theatre", who=GM)
    await join(g, amber)
    await join(g, birch, "peer")
    await g.cmd("extended open", sheet=amber, name="Ropes", subject="Spark", needed=2, who=GM)
    task = g.last("im_tasks", "task_id")
    await g.cmd("gm test", sheet=amber, subject="Spark", who=GM, feed=(2, 1))
    assert not g.has("im_attempts", task_id=task)
    await g.cmd("test", sheet=amber, subject="Spark", task=task, feed=(5, 3))
    prompt = await g.cmd("test", sheet=birch, subject="Spark", task=task, choose=23, who="peer")
    await g.restart(prompt, "Confirm", who="peer")
    assert g.shows("+2 SL pending"), g.line["messages"]
    await g.cmd("extended count", task=task, who=GM)
    assert g.has("im_tasks", state="open", total=1, attempts=1)
    prompt = await g.cmd("test", sheet=amber, subject="Spark", task=task, choose=15)
    await g.cmd("test", sheet=birch, subject="Spark", task=task, feed=(4, 7), who="peer")
    await g.cmd("extended count", task=task, who=GM)
    await g.press(prompt, "Confirm")
    assert g.has("im_tasks", total=0, state="open") and g.has("im_sheets", character_id=amber, fate_total=9)


async def bell(g, who=GM):
    await g.cmd("extended open", sheet=g.number("Amber"), name="Repair the bell", subject="Spark", needed=5, who=who)
    return g.last("im_tasks", "task_id")


async def strike(g, task):
    return await g.cmd("test", sheet=g.number("Amber"), subject="Spark", task=task, feed=(2, 3))


async def confirm_end(g, task, action, who):
    roll = g.last("tests", "test_id")
    prompt = await g.cmd("extended edit", task=task, action=action, who=who)
    assert g.shows(f"#{roll}") and g.shows("Fate stays spent") and channel(g) == "[]"
    assert g.has("im_tasks", task_id=task, state="open")
    assert g.last("im_attempts", "event_id", test_id=roll) is None
    await g.press(prompt, "Confirm", who=who)
    assert g.shows("roll discarded")


async def empty_edit(g, who):
    task = await theatre(g) if who == GM else await bell(g, who)
    prompt = await g.cmd("extended edit", task=task, action="cancel", who=who)
    assert g.shows("No waiting rolls") and g.has("im_tasks", state="open")
    await g.press(prompt, "Cancel", who=who)
    assert g.has("im_tasks", state="open")
    prompt = await g.cmd("extended edit", task=task, action="close", who=who)
    assert g.shows("No waiting rolls") and g.has("im_tasks", state="open")
    await g.restart(prompt, "Confirm", who=who)
    assert g.has("im_tasks", state="closed") and not g.shows("discarded")

    task = await bell(g, who)
    prompt = await g.cmd("extended edit", task=task, action="cancel", who=who)
    await g.press(await strike(g, task), ADD)
    roll = g.last("tests", "test_id")
    fresh = await g.press(prompt, "Confirm", who=who)
    assert g.shows(f"#{roll}") and g.shows("Fate stays spent") and g.has("im_tasks", task_id=task, state="open")
    await g.press(fresh, "Confirm", who=who)
    assert g.has("im_tasks", task_id=task, state="cancelled") and g.shows("roll discarded")
    assert g.has("im_sheets", character_id=g.number("Amber"), fate_now=8)


async def patron(g):
    await edit(g, await grid(g), 0, "Moon", 1)
    task = await bell(g)
    post = await strike(g, task)
    wait = await g.press(post, ASK)
    await g.cmd("extended count", task=task, who=GM)
    assert g.shows("awaits a patron decision") and not g.has("im_tasks", attempts=1) and channel(g) == "[]"
    pick = await preview(g, wait)
    await g.press(await g.press(pick, REVEAL, who=GM), "Confirm", who=GM)
    assert "+4 SL pending" in channel(g) and "+2 SL pending" not in channel(g)
    await g.cmd("extended list", sheet=g.number("Amber"), who=GM)
    assert g.shows("+4 SL")
    await g.restart()
    await g.cmd("extended count", task=task, who=GM)
    assert g.shows("+4 SL counted") and g.has("im_tasks", total=4) and ASK not in channel(g)
    await g.press(post, ASK)
    assert g.shows("roll is settled") and "settled" not in channel(g)
    post = await strike(g, task)
    pick = await preview(g, await g.press(post, ASK))
    await g.press(await g.press(pick, REVEAL, who=GM), "Confirm", who=GM)
    await g.press(post, ADD)
    assert g.shows("+3 SL pending")
    await g.cmd("extended count", task=task, who=GM)
    assert g.has("im_tasks", task_id=task, total=7) and "ask again" not in channel(g)

    task = await bell(g)
    pick = await preview(g, await g.press(await strike(g, task), ASK), slot=10)
    await g.press(pick, APPLY, who=GM)
    await g.cmd("extended count", task=task, who=GM)
    assert g.has("im_tasks", task_id=task, total=2) and "+2 SL counted" in channel(g)
    assert g.shows("Counted without private") and "private patron" not in channel(g) and "Thorns" not in channel(g)
    post = await strike(g, task)
    await g.press(await g.press(post, ASK), WITHDRAW)
    await g.cmd("extended count", task=task, who=GM)
    assert g.has("im_tasks", task_id=task, total=4) and ASK not in channel(g)
    await g.press(post, ASK)
    assert g.shows("roll is settled")


async def discarded(g):
    await grid(g)
    task = await bell(g)
    post = await strike(g, task)
    pick = await preview(g, await g.press(post, ASK))
    await g.cmd("extended edit", task=task, action="exclude", number=g.last("tests", "test_id"), who=GM)
    assert ASK not in channel(g) and WITHDRAW not in channel(g) and g.shows("roll discarded")
    await g.press(pick, APPLY, who=GM)
    assert not g.has("im_influence_requests", status="private") and g.shows("roll is settled")
    post = await strike(g, task)
    await confirm_end(g, task, "cancel", GM)
    assert ASK not in channel(g)
    await g.restart(post, ASK)
    assert g.shows("roll is settled")


async def settled(g):
    await grid(g)
    prompt = await g.cmd("wound corruption", sheet=g.number("Amber"), amount=2)
    post = await g.press(prompt, "Resist · Whistling", feed=(1, 2))
    assert ASK in channel(g)
    await g.press(post, "Apply Corruption")
    assert ASK not in channel(g)
    await g.press(post, ASK)
    assert g.shows("roll is settled") and not g.has("im_influence_requests", status="waiting")


async def theatre(g):
    await g.cmd("campaign create", name="Theatre", who=GM)
    await join(g, g.number("Amber"))
    await join(g, g.number("Birch"), "peer")
    return await bell(g)


async def departure(g, leave):
    task = await theatre(g)
    await g.cmd("test", sheet=g.number("Birch"), subject="Whistling", task=task, who="peer", feed=(4, 2))
    if leave:
        await g.press(await g.cmd("campaign leave"), "Confirm")
    else:
        await g.press(await g.cmd("gm remove", player=player(g), who=GM), "Confirm", who=GM)
    assert g.shows("Open tasks for this character")
    assert await g.autocomplete("extended list", "sheet", "bell", who=GM)
    assert await g.autocomplete("extended edit", "task", "bell", who=GM)
    await g.cmd("extended list", sheet=g.number("Amber"), who=GM)
    assert g.shows("Former lead") and g.shows("Repair the bell")
    await g.cmd("extended count", task=task, who=GM)
    assert g.has("im_tasks", total=0, state="open")
    await confirm_end(g, task, "close" if leave else "cancel", GM)
    assert g.has("im_tasks", state="closed" if leave else "cancelled") and g.shows("roll discarded")


async def ending(g):
    task = await theatre(g)
    await strike(g, task)
    await g.cmd("gm channel", link=False, who=GM)
    notice, = [m for m in g.line["messages"] if not m["private"]]
    assert notice["channel"] == g.ch and notice["mentions"] == {"parse": []}
    assert "no longer linked" in notice["content"]
    assert g.shows("Still open") and g.shows("Repair the bell")
    assert "Still open" not in channel(g) and "Repair the bell" not in channel(g)
    await g.cmd("gm channel", link=True, who=GM)
    await bell(g)
    await g.press(await g.cmd("campaign leave"), "Confirm")
    prompt = await g.cmd("gm end", who=GM)
    assert g.shows("Repair the bell") and g.shows("Fate stays spent")
    await g.restart(prompt, "Confirm", who=GM)
    assert not g.has("im_tasks", state="open") and g.shows("roll discarded")
    assert "Closed tasks" in channel(g) and "GM <@" in channel(g) and "Waiting rolls discarded" in channel(g)


async def empty_end(g):
    task = await theatre(g)
    prompt = await g.cmd("gm end", who=GM)
    assert g.shows("Repair the bell") and not g.shows("discard")
    other = await bell(g)
    fresh = await g.press(prompt, "Confirm", who=GM)
    assert g.shows(f"#{task} · Repair") and g.shows(f"#{other} · Repair") and g.has("im_tasks", state="open")
    await g.press(fresh, "Confirm", who=GM)
    assert "Closed tasks" in channel(g) and not g.shows("Waiting rolls discarded")


async def remote_end(g):
    await g.cmd("campaign create", name="Courtyard", who=GM)
    await join(g, g.number("Amber"))
    original = g.ch
    await g.cmd("gm channel", target=g.channel(923), who=GM)
    await strike(g, await bell(g))
    roll = next(m["post"] for m in g.line["messages"] if "SL pending" in str(m))
    g.at(923)
    await g.press(await g.cmd("gm end", who=GM), "Confirm", who=GM)
    edited = next(m for m in g.line["messages"] if m.get("post") == roll and m["kind"] == "edit")
    assert edited["channel"] == original and "roll discarded" in str(edited) and "SL pending" not in str(edited)


async def queue(g):
    await grid(g)
    task = await bell(g)
    await g.press(await strike(g, task), ASK)
    await confirm_end(g, task, "cancel", GM)
    await request(g)
    await g.press(await preview(g, await request(g)), APPLY, who=GM)
    menu = await g.press(await g.cmd("gm panel", who=GM), LIST, who=GM)
    waiting, answered, closed = menu.get(SELECT)[2].options
    assert waiting.description == "Waiting for a GM" and "answered privately" in answered.description
    assert "roll is settled" in closed.description


async def netting(g):
    task = await theatre(g)
    await g.cmd("extended edit", task=task, action="correct", amount=1, who=GM)
    await g.cmd("test", sheet=g.number("Amber"), subject="Spark", task=task, feed=(8, 6))
    assert g.shows("Cloudy") and g.shows("-4 SL pending")
    await g.cmd("test", sheet=g.number("Birch"), subject="Whistling", task=task, who="peer",
                difficulty="Stormy", feed=(1, 2))
    assert g.shows("Stormy") and g.shows("Target 31")
    await g.cmd("extended edit", task=task, action="exclude", number=g.last("tests", "test_id"), who=GM)
    await g.cmd("test", sheet=g.number("Birch"), subject="Whistling", task=task, who="peer", feed=(1, 2))
    await g.cmd("extended count", task=task, who=GM)
    assert g.has("im_tasks", total=0, state="open") and g.shows("net -1 SL")


async def limits(g):
    task = await theatre(g)

    async def change(action, amount):
        return await g.cmd("extended edit", task=task, action=action, amount=amount, who=GM)

    await change("limit", 2)
    assert g.has("im_tasks", maximum=2)
    await change("limit", 0)
    assert g.shows("2 → Unlimited") and not g.has("im_tasks", maximum=2)
    await strike(g, task)
    await g.cmd("extended count", task=task, who=GM)
    await g.press(await strike(g, task), ADD)
    prompt = await change("goal", 1)
    assert g.shows("Complete") and g.shows("Fate stays spent") and g.has("im_tasks", needed=5)
    await g.press(prompt, "Cancel", who=GM)
    prompt = await change("correct", -3)
    assert g.shows("below zero") and g.has("im_tasks", total=2)
    await g.cmd("test", sheet=g.number("Birch"), task=task, subject="Spark", who="peer", feed=(1, 2))
    again = await g.press(prompt, "Confirm", who=GM)
    assert g.has("im_tasks", state="open") and g.shows("Fate stays spent")
    await g.press(again, "Cancel", who=GM)
    await g.restart(await change("limit", 1), "Confirm", who=GM)
    assert g.has("im_tasks", state="exhausted") and g.shows("roll discarded")


async def confirm_edit(g, who, button):
    if who == GM:
        await g.cmd("campaign create", name="Hills", who=GM)
        await join(g, g.number("Amber"))

    async def reach(g):
        task = await bell(g, who)
        await g.press(await strike(g, task), ADD)
        prompt = await g.cmd("extended edit", task=task, action="correct", amount=-3, who=who)
        assert g.shows("Fate stays spent") and g.has("im_tasks", task_id=task, state="open")
        return prompt

    await five(g, reach, button, owner=who)
    assert g.has("im_tasks", task_id=g.last("im_tasks", "task_id"), state="negative" if button == "Confirm" else "open")


async def unavailable(g):
    await missing(g)
    task = await bell(g, "hero")
    await missing(g, "extended edit", task=task, action="exclude")
    await strike(g, task)
    await g.cmd("extended open", sheet=g.number("Amber"), name="Seal a box", subject="Spark", needed=5)
    other = g.last("im_tasks", "task_id")
    assert other != task
    await g.cmd("extended edit", task=other, action="exclude", number=g.last("tests", "test_id"))
    wrong = reply(g)
    await g.cmd("extended edit", task=other, action="exclude", code="ffeeaa")
    assert reply(g) == wrong


def register(add):
    add("unavailable", unavailable)
    add("campaign", campaign)
    add("solo", solo)
    add("manage", manage)
    add("together", together)
    for case in (patron, discarded, settled, ending, empty_end, remote_end, queue, netting, limits):
        add(case.__name__, case)
    add("leave", departure, True)
    add("remove", departure, False)
    for who in (GM, "hero"):
        add(f"edit.{who}.empty", empty_edit, who)
        for button in ("Confirm", "Cancel"):
            add(f"edit.{who}.{button}", confirm_edit, who, button)
