"""Offline receipts with independent choices, followed through a restart."""
from cases.mosh_contractors import hire, table
from cases.mosh_downtime import confirmed
from cases.mosh_ships import ALL, board, hit, make
from cases.mosh_table import WARDEN, cast, enter, final_wound, pay, person, scalar


def register(add):
    for action in ("leave", "remove", "end"):
        add("unpaid." + action, unpaid, action)
    add("new_table", rejoin, True)
    add("paid_first", together, True)
    add("removed", covered, True)
    add("revealed_end", revealed_end)
    add("revealed_return", revealed_return)
    add("unclaimed", unclaimed)
    add("healer_left", healer_left)
    add("shared_remove", shared_remove)
    add("shared_breach", shared_breach)
    add("open_share", open_share)
    add("deleted_call", deleted_call)
    for case in (failed_breach, single_breach, distress, many_calls, care_costs, unlinked_save):
        add(case.__name__, case)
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


async def shared_breach(g):
    await cast(g, mate=True)
    ship = await make(g)
    await board(g, ship)
    await board(g, ship, "peer")
    await hit(g, ship, scalar(g, "SELECT hull FROM mosh_ships") + 4)
    await confirmed(g, "campaign leave")
    text = changed(g, "Open my required check")["content"]
    assert "4 MDMG" in text and "Hush · closed" in text and "Hush · open" in text, text
    assert f"<@{g.uid('hero')}>" not in text and f"<@{g.uid('peer')}>" in text


async def shared_ship(g):
    n = await cast(g, mate=True)
    ship = await make(g)
    await board(g, ship)
    await board(g, ship, "peer")
    return n, ship


async def delete_passenger(g, n):
    from cases._housekeeping import card
    await confirmed(g, "campaign leave")
    await g.press(await g.press(await card(g, n), "Delete"), "Confirm")
    assert not g.db.execute("SELECT 1 FROM characters WHERE character_id=?", (n,)).fetchone()


async def open_share(g):
    n, ship = await shared_ship(g)
    await g.cmd("ship check", ship=ship, subject="systems", feed=[93])
    await delete_passenger(g, n)
    await g.cmd("warden waiting", who=WARDEN)
    waiting = str(g.line["messages"])
    assert "Open ship offer" in waiting and "Ash" in waiting and "Elm" not in waiting, waiting
    await g.cmd("rolls", roll=scalar(g, "SELECT max(test_id) FROM tests"), who=WARDEN)
    history = str(g.line["messages"])
    assert "Elm" in history and "Ash" in history, history


async def deleted_call(g):
    n, ship = await shared_ship(g)
    await hit(g, ship, scalar(g, "SELECT hull FROM mosh_ships") + 4)
    await delete_passenger(g, n)
    last = scalar(g, "SELECT question_id FROM question_records WHERE kind='crew_check' AND status='open'")
    await confirmed(g, "warden withdraw", WARDEN, call=last)
    text = changed(g)["content"]
    assert "Hush · closed" in text and "Hush · withdrawn" in text, text


async def failed_breach(g):
    n = await cast(g, mate=True)
    ship = await make(g)
    await board(g, ship)
    await board(g, ship, "peer")
    calls = await hit(g, ship, scalar(g, "SELECT hull FROM mosh_ships") + 4)
    opened = await g.restart(calls, "Open my required check")
    form = await g.press(opened, "Hush required")
    await g.fill(form, "", "", "", feed=[95])
    first = changed(g, "Open my required check")["content"]
    await confirmed(g, "campaign leave", "peer")
    last = changed(g)["content"]
    for text in (first, last):
        assert "Hush · answered" in text and f"/warden damage sheet:{n} " in text, text
        assert "Critical failure" in text and f"<@{g.uid('hero')}>" not in text
    assert "Hush · closed" in last and f"damage sheet:{n+1} " not in last and "/campaign required" not in last


async def single_breach(g):
    n = await cast(g)
    ship = await make(g)
    await board(g, ship)
    await hit(g, ship, scalar(g, "SELECT hull FROM mosh_ships") + 4)
    await confirmed(g, "campaign leave")
    text = changed(g)["content"]
    assert "Hush · closed" in text and f"#{n}" in text and f"<@{g.uid('hero')}>" not in text
    assert "/campaign required" not in text and "/warden damage" not in text


async def distress(g):
    from cases._mosh_ways import challenge, events, unchanged
    from cases.mosh_economy import accept, begin
    ship = await begin(g, True)
    await board(g, ship, "peer")
    calls = await accept(g, "distress", 2, 3, ship=ship, who="hero")
    n = scalar(g, "SELECT min(character_id) FROM mosh_ship_crew")
    button = "Open my required check"

    async def opens(press, post, who, sheet):
        opened = await press(post, button, who=who)
        reply, = g.line["messages"]
        assert reply["private"] and f"Required · #{sheet} · Glee" in reply["content"], reply
        assert opened.has("Glee required") and not g.line["dice"]

    # This shared button must open each player's own pending check.
    await challenge(g, lambda who: opens(g.press, calls, who, n+1), "hero", other="peer", screen=True)
    await opens(g.press, calls, "hero", n)
    count = events(g)
    for press in (g.press, g.restart):
        await opens(press, calls, "hero", n)
        unchanged(g, count)
    redrawn = await confirmed(g, "campaign leave")
    text = changed(g, button)["content"]
    assert f"/warden adjust sheet:{n} " not in text and f"/warden adjust sheet:{n+1} " in text, text
    await g.restart(redrawn, button)
    reply, = g.line["messages"]
    assert reply["private"] and reply["content"] == "No called checks waiting.", reply
    await opens(g.press, redrawn, "peer", n+1)
    await confirmed(g, "warden end", WARDEN)
    text = changed(g)["content"]
    assert "campaign has ended" in text and "/warden adjust" not in text and "<@" + str(g.uid("peer")) not in text


async def many_calls(g):
    n = await cast(g)
    # Other unsettled work makes even the grouped departure longer than a Discord post.
    for _ in range(11):
        offer = await g.cmd("dose", drug="lime", wound="mist", level=5)
        await g.press(offer, "Take dose", feed=[2, 4])
    for _ in range(34):
        await confirmed(g, "warden panic", WARDEN, sheet=n)
    calls = [str(k) for k, in g.db.execute("SELECT question_id FROM question_records "
                                         "WHERE kind='crew_check' ORDER BY question_id")]
    assert len(calls) == 34
    ask = await g.cmd("campaign leave")
    await g.click(ask.get("Confirm"), "Confirm", "hero", fail_edit=True)
    assert sum("Panic Check · closed" in str(m) for m in edits(g)) == 33
    for hidden in (False, True):
        parts = [m["content"] for m in g.line["messages"] if m["private"] == hidden
                 and m.get("content") and (hidden or m["kind"] != "edit")]
        assert len(parts) > 1 and all(len(part) <= 2000 for part in parts), parts
        text = "\n".join(parts)
        assert "Panic Check calls " + ", ".join("#" + key for key in calls) in text, text
        assert "Roll Panic by hand" in text and text.count("Damage 2") == 11, text


async def care_costs(g):
    n = await cast(g, mate=True)
    fog = await g.cmd("hazard", hazard="fog", wound="mist", feed=[12])
    await g.press(fog, "Roll damage", feed=[5])
    dose = await g.cmd("dose", drug="lime", patient=n+1, wound="mist", level=5)
    await g.press(dose, "Take dose", who="peer", feed=[2, 4])
    stim = await g.cmd("dose", drug="plum", doses=3)
    await g.press(stim, "Take dose", feed=[2, 3, 1])
    plan = await g.cmd("treat", treatment="sap", patient=n+1, target="glee", maximum=50)
    risk = await g.press(plan, "Apply care", who="peer", feed=[3])
    ask = await g.cmd("campaign leave")
    await g.press(risk, "Side effect", who="peer", feed=[1, 7])
    again = await g.restart(ask, "Confirm")
    assert "Glint loss roll" in str(g.line["messages"]) and "1d5" in str(g.line["messages"])
    await g.press(again, "Confirm")
    receipts = [m["content"] for m in edits(g) if m.get("content")]
    departure, = [m["content"] for m in g.line["messages"] if not m["private"] and m["kind"] != "edit"]
    for details in (("2 or 3", "halve 5", "Wound mist", "armour"),
                    ("Damage 2", "Wound mist", "armour", "Radiation 5 → 3", "still stands"),
                    ("overdose roll", "1d8", "Below 3 doses"), ("Glint loss roll", "1d5")):
        assert all(word in departure for word in details), departure
        assert any(all(word in text for word in details) and "Review damage" not in text for text in receipts), receipts


async def unlinked_save(g):
    n = await cast(g)
    await g.cmd("warden channel", target=g.channel(930, "forum"), who=WARDEN)
    g.at(931, "public_thread", 930)
    seal = await g.press(await final_wound(g, n), "Death Save", feed=[10])
    await g.press(seal, "Check vitals · one turn")
    g.at(939)
    await g.cmd("warden waiting", who=WARDEN)
    assert f"/vitals sheet:{n} in <#931>" in str(g.line["messages"]), g.line["messages"]
    await g.cmd("warden channel", target=g.channel(930, "forum"), link=False, who=WARDEN)
    await g.cmd("warden waiting", who=WARDEN)
    text = str(g.line["messages"])
    assert "Relink <#931>" in text and "by hand" in text and "/vitals" not in text, text


async def shared_remove(g):
    await cast(g, mate=True, stress="2", other="2")
    ship = await make(g)
    await board(g, ship)
    await board(g, ship, "peer")
    post = await g.cmd("ship check", ship=ship, subject="systems", feed=[99])
    calls = await g.press(post, ALL, who=WARDEN)
    elm, ash = [n for n, in g.db.execute(
        "SELECT question_id FROM question_records WHERE kind='crew_check' ORDER BY character_id")]
    await confirmed(g, "warden remove", WARDEN, player=person(g))
    assert any(f"call #{elm} for Elm closed" in str(m) and not m["private"] for m in g.line["messages"])
    text = changed(g, "Open my required check")["content"]
    assert "Roll Panic by hand" in text
    assert f"Call #{elm} · Panic Check · closed" in text and f"Call #{ash} · Panic Check · open" in text, text
    assert f"<@{g.uid('hero')}>" not in text and f"<@{g.uid('peer')}>" in text
    required = await g.restart(calls, "Open my required check", who="peer")
    await g.press(required, "Panic Check required", who="peer", feed=[6])
    assert f"Call #{ash} · Panic Check · answered" in changed(g)["content"]


async def healer_left(g):
    n = await cast(g, mate=True)
    offer = await g.cmd("treat", treatment="sap", patient=n+1, target="glee", maximum=50)
    risk = await g.press(offer, "Apply care", who="peer", feed=[3])
    await confirmed(g, "campaign leave")
    receipt = changed(g)["content"]
    departure, = [m["content"] for m in g.line["messages"] if not m["private"] and m["kind"] != "edit"]
    for text in (receipt, departure):
        assert "Elm left. Ash’s side-effect roll" in text and "by hand" in text and "still stands" in text, text
        assert "1d100" in text and "5 or less" in text and "Glint loss d5" in text
    await g.dead(risk, "Side effect", "peer", True)
    assert not g.line["dice"] and "closed" in str(g.line["messages"]).lower()
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='glee' ORDER BY character_id DESC") == 39


async def unclaimed(g):
    n = await cast(g, mate=True)
    await confirmed(g, "warden session", WARDEN)
    ask = await g.cmd("campaign leave")
    due = f"Unclaimed High Score for session 1 · #{n} Elm"
    assert "+1 High Score" in str(g.line["messages"])
    assert due in str(g.line["messages"]) and "Ash" not in str(g.line["messages"])
    await g.restart(ask, "Confirm")
    assert any(due in str(m) and not m["private"] for m in g.line["messages"]), g.line["messages"]
    await confirmed(g, "warden session", WARDEN)
    assert f"Unclaimed High Score for session 1 · #{n+1} Ash" in str(g.line["messages"])
    assert "Elm" not in str(g.line["messages"])
    assert not scalar(g, "SELECT count(*) FROM mosh_accounts WHERE survived>0")


async def revealed_return(g):
    n = await cast(g)
    seal = await g.press(await final_wound(g, n), "Death Save", feed=[10])
    revealed = await g.press(seal, "Check vitals · one turn")
    await g.press(revealed, "Roll duration", feed=[1, 2])
    ask = await g.cmd("warden remove", who=WARDEN, player=person(g))
    assert "Elm still needs maximum Health loss" in str(g.line["messages"])
    await g.restart(ask, "Confirm", who=WARDEN)
    assert len(edits(g)) == 2
    for post in edits(g):
        assert "by hand while away" in str(post) and "needs duration" not in str(post)
    assert not (await g.cmd("vitals", sheet=n)).has("Lose Max Health")
    await g.cmd("warden waiting", who=WARDEN)
    assert "No called checks waiting" in str(g.line["messages"]), g.line["messages"]
    await g.cmd("warden invite", player=person(g), who=WARDEN)
    await g.cmd("campaign join", sheet=str(n))
    assert len(edits(g)) == 2 and "still needs" not in str(edits(g)), g.line["messages"]
    await g.cmd("warden waiting", who=WARDEN)
    assert "Elm still needs maximum Health loss" in str(g.line["messages"])
    controls = await g.cmd("vitals", sheet=n)
    assert not controls.has("Roll duration")
    await g.restart(controls, "Lose Max Health", feed=[2])
    assert len(edits(g)) == 2
    for message in g.by_id.values():
        if not message.flags.ephemeral:
            assert "still needs" not in str((message.content, [e.to_dict() for e in message.embeds])), message.content
    assert scalar(g, "SELECT max_health FROM mosh_sheets") == 12


async def revealed_end(g):
    n = await cast(g)
    seal = await g.press(await final_wound(g, n), "Death Save", feed=[10])
    revealed = await g.press(seal, "Check vitals · one turn")
    due = "Elm still needs duration and maximum Health loss"
    await g.cmd("warden waiting", who=WARDEN)
    assert due in str(g.line["messages"])
    ask = await g.cmd("warden end", who=WARDEN)
    assert due in str(g.line["messages"])
    await g.restart(ask, "Confirm", who=WARDEN)
    receipt = str(edits(g))
    assert "Death Save rolled" in receipt and due in receipt and "by hand" in receipt and "/vitals" not in receipt, receipt
    await g.dead(revealed, "Roll duration", "peer", True)
    assert "Death Save" not in str(g.line["messages"]) and not g.line["dice"]
    for who in ("hero", WARDEN):
        await g.dead(revealed, "Roll duration", who, True)
        text = str(g.line["messages"])
        assert not g.line["dice"] and "ended" in text and "by hand" in text and "/vitals" not in text, text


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
    await g.cmd("warden waiting", who=WARDEN)
    assert "No called checks waiting" in str(g.line["messages"]), g.line["messages"]
    await g.cmd("warden invite", who=WARDEN, player=person(g))
    await g.cmd("campaign join", sheet=str(n))
    await g.cmd("warden waiting", who=WARDEN)
    assert f"/vitals sheet:{n}" in str(g.line["messages"])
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
    await confirmed(g, "warden end", gm)
    assert "Death Save rolled" not in str(edits(g)), edits(g)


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
