"""Public prompts, interrupted checks and controls left on an archived table."""
from cases._made import assistant_changes, notified
from cases.mosh_downtime import confirmed
from cases.mosh_ships import ALL, TAKE, board, hit, make
from cases.mosh_table import WARDEN, cast, enter, final_wound, install_death, person, scalar


async def assistants(g):
    await g.cmd("campaign create", name="Lantern", who=WARDEN)
    await assistant_changes(g, "warden", WARDEN, "peer", person(g, "peer"))
    await g.cmd("warden channel", link=False, who=WARDEN)
    await g.cmd("warden assistant", player=person(g, "peer"), enabled=True, who=WARDEN)
    message, = g.line["messages"]
    assert message["private"] and "assistant Warden" in message["content"] and "player was not told" in message["content"]


def register(add):
    add("assistants", assistants)
    from cases._roll_lookup import missing
    add("unavailable", missing)
    for kind in ("end", "leave", "remove"):
        add("carried." + kind, carried, kind)
    for case in (breach, standing, wound, archive, shared, priority, names, applications, empty_archive, typed):
        add(case.__name__, case)


async def wound(g):
    n = await cast(g)
    post = await final_wound(g, n)
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])
    await g.cmd("warden waiting", who=WARDEN)
    assert f"/vitals sheet:{n}" in str(g.line["messages"]) and "Elm" in str(g.line["messages"])
    end = await g.cmd("warden end", who=WARDEN)
    assert "Death Save · 1" in str(g.line["messages"])
    await g.press(end, "Cancel", who=WARDEN)
    await g.restart(post, "Death Save", who=WARDEN, feed=[4])
    await g.cmd("warden waiting", who=WARDEN)
    text = str(g.line["messages"])
    assert "Death Save #" in text and "Coma" not in text and "d10" not in text


def closed(g):
    replies = [m for m in g.line["messages"] if m["kind"] != "defer"]
    assert len(replies) == 1 and replies[0]["private"] and not replies[0]["controls"], replies
    text = replies[0]["content"]
    assert "ended" in text and "\n" not in text, text
    return text


async def archive(g):
    n = await cast(g, stress="2")
    ship = await make(g)
    await board(g, ship)
    offer = await g.cmd("ship check", ship=ship, subject="systems", feed=[93])
    call = await confirmed(g, "warden panic", WARDEN, sheet=n)
    cid = scalar(g, "SELECT campaign_id FROM mosh_ships")
    await confirmed(g, "warden end", WARDEN)
    edits = [m for m in g.line["messages"] if m["kind"] == "edit" and not m["private"]]
    assert len(edits) == 2 and all(not m["controls"] and m["mentions"] == {"parse": []} for m in edits), edits
    await g.dead(offer, TAKE, "hero", True)
    ended = closed(g)
    assert "manifest" not in ended
    await g.dead(call, "Panic Check required", "hero", True)
    assert closed(g) == ended
    await g.cmd("ship list", campaign=cid)
    archive_line = closed(g)
    await g.cmd("ship list")
    assert closed(g) == archive_line
    await g.cmd("ship list", who="peer")
    outsider, = [m for m in g.line["messages"] if m["kind"] != "defer"]
    assert outsider["private"] and "members" in outsider["content"] and "Rain" not in outsider["content"]


async def shared(g):
    n = await cast(g, mate=True, stress="2", other="2")
    ship = await make(g)
    await board(g, ship)
    await board(g, ship, "peer")
    post = await g.cmd("ship check", ship=ship, subject="systems", feed=[99])
    calls = await g.press(post, ALL, who=WARDEN)
    await g.dead(calls, "Open my required check", WARDEN, True, legacy="required")
    assert "No called checks" in str(g.line["messages"])
    opened = await g.restart(calls, "Open my required check", legacy="required")
    assert opened.has("Panic Check required"), g.line["messages"]
    await confirmed(g, "warden end", WARDEN)
    edits = [m for m in g.line["messages"] if m["kind"] == "edit" and not m["private"]]
    assert len(edits) == 1 and not edits[0]["controls"], edits
    await g.cmd("campaign create", name="Marsh", who=WARDEN)
    await g.cmd("warden invite", player=person(g), who=WARDEN)
    await g.cmd("campaign join", sheet=str(n))
    await confirmed(g, "warden panic", WARDEN, sheet=n)
    await g.dead(calls, "Open my required check", "hero", True)
    closed(g)
    await g.dead(calls, "Open my required check", "hero", True, legacy="required")
    answer, = [m for m in g.line["messages"] if m["kind"] != "defer"]
    assert answer["private"] and not answer["controls"] and "/campaign required" in answer["content"], answer
    assert (await g.cmd("campaign required")).has("Panic Check required")


async def priority(g):
    """A new Save has a follow-up of its own while the earlier call remains open."""
    n = await cast(g, mate=True)
    offer = await g.cmd("panic", feed=[2])
    await confirmed(g, "warden panic", WARDEN, sheet=n + 1)
    call = await g.press(offer, "1 · I am Close", who="peer")
    form = await g.press(call, "Glee required", who="peer")
    await g.fill(form, "", "", "", who="peer", feed=[99])
    first = await g.cmd("campaign required", who="peer")
    await g.restart(first, "Panic required", who="peer", feed=[6])
    next_call = await g.cmd("campaign required", who="peer")
    await g.press(next_call, "Panic Check required", who="peer", feed=[6])
    assert not scalar(g, "SELECT count(*) FROM question_records WHERE kind='crew_check' AND status='open'")


def visible_text(g):
    return "\n".join((m.get("content") or "") + "\n" + "\n".join(
        e.get("title", "") + "\n" + e.get("description", "") + "\n" + "\n".join(f["value"] for f in e.get("fields", []))
        for e in m["embeds"]) for m in g.line["messages"])


async def names(g):
    install_death(g)
    tag = f"<@{g.uid('peer')}>"
    await enter(g, name=tag)
    n = scalar(g, "SELECT character_id FROM characters")
    await g.cmd("campaign create", name="Jetty", who=WARDEN)
    await g.cmd("warden invite", player=person(g), who=WARDEN)
    notified(g, "hero")
    await g.cmd("warden invite", player=person(g), who=WARDEN)
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])
    await g.cmd("campaign join", sheet=str(n))

    def check():
        text = visible_text(g)
        assert tag not in text and tag.replace("@", "@\u200b") in text, text
        assert not any(g.uid("peer") in (m.get("mentions") or {}).get("users", []) for m in g.line["messages"])

    check()
    await confirmed(g, "warden adjust", WARDEN, sheet=n, field="health", amount=-1)
    check()
    await confirmed(g, "warden panic", WARDEN, sheet=n)
    check()
    notified(g, "hero")
    await g.cmd("warden waiting", who=WARDEN)
    check()
    await confirmed(g, "warden adjust", WARDEN, sheet=n, field="wounds", amount=2)
    ask = await g.cmd("warden damage", sheet=n, who=WARDEN, direct=True, kind="mist")
    await g.press(ask, "Confirm", who=WARDEN, feed=[10])
    check()
    notified(g, "hero")


async def applications(g):
    await enter(g)
    await enter(g, name="Birch")
    first, second = [str(n) for n, in g.db.execute("SELECT character_id FROM characters ORDER BY character_id")]
    await g.cmd("campaign create", name="Jetty", who=WARDEN)
    await g.cmd("warden assistant", player=person(g, "peer"), enabled=True, who=WARDEN)
    await g.cmd("campaign join", sheet=first)
    notified(g, WARDEN)
    await g.cmd("campaign join", sheet=first)
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])
    await g.cmd("campaign join", sheet=second)
    notified(g, WARDEN)
    prompt = await g.press(await g.cmd("sheet", sheet=int(second)), "Delete")
    await g.press(prompt, "Confirm")
    await g.cmd("campaign join", sheet=first)
    notified(g, WARDEN)
    await g.cmd("campaign join", sheet=first)
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])


async def empty_archive(g):
    await cast(g)
    cid = scalar(g, "SELECT campaign_id FROM campaign_cast")
    await confirmed(g, "warden end", WARDEN)
    await g.cmd("ship list")
    line = closed(g)
    assert "no archived ships" in line
    await g.cmd("ship list", who=WARDEN)
    assert closed(g) == line
    await g.cmd("ship list", campaign=cid)
    assert closed(g) == line
    for options in ({}, {"campaign": cid}):
        await g.cmd("ship list", who="peer", **options)
        reply, = [m for m in g.line["messages"] if m["kind"] != "defer"]
        assert reply["private"] and "members" in reply["content"] and "linked" not in reply["content"], reply


TYPED_NAME = r"A_B\C <@951234567890123456> <@&873> @everyone @here <#965>"


async def typed(g):
    """Names match raw input. Only the rendered text breaks Discord syntax."""
    name = TYPED_NAME
    shown = "A\\_B\\\\C <@\u200b951234567890123456> <@\u200b&873> @\u200beveryone @\u200bhere <#\u200b965>"

    def check():
        text = visible_text(g)
        assert shown in text and name not in text, text

    await enter(g, name=name)
    n = scalar(g, "SELECT character_id FROM characters")
    await g.cmd("campaign create", name=name, who=WARDEN)
    check()
    await g.cmd("campaign join", sheet=str(n))
    check()
    notified(g, WARDEN)
    menu = await g.cmd("warden panel", who=WARDEN)
    check()
    label = menu.get(g.r.MENU)[2].options[0].label
    assert r"A_B\C" in label and "<@\u200b951234567890123456>" in label, label
    await g.cmd("campaign create", name=name, who="peer")
    check()
    await g.cmd("warden panel", player=person(g), who=WARDEN)
    check()
    page = await g.cmd("sheet", sheet=n)
    check()
    prompt = await g.press(page, "Delete")
    check()
    await g.press(prompt, "Cancel")
    await g.cmd("warden invite", player=person(g), who=WARDEN)
    check()
    vessel = r"Jet_ty\R <#965>"
    await confirmed(g, "ship new", WARDEN, name=vessel, model="Bell Barge")
    ship = scalar(g, "SELECT character_id FROM mosh_ships")
    assert await g.autocomplete("ship list", "ship", vessel)
    await board(g, ship)
    for query in (name, "<@951234567890123456>", r"A_B\C"):
        assert await g.autocomplete("ship check", "helper", query, who=WARDEN, ship=ship)
    await g.cmd("ship check", ship=ship, subject="systems", feed=[93])
    assert scalar(g, "SELECT json_extract(record,'$.passengers[0][1]') FROM test_versions") == name
    assert scalar(g, "SELECT json_extract(record,'$.crew[0].label') FROM test_versions") == vessel
    check()
    page = await g.cmd("ship list", ship=ship)
    check()
    await g.press(page, "Ship history")
    check()
    await g.cmd("warden waiting", who=WARDEN)
    check()
    await g.cmd("warden end", who=WARDEN)
    check()


def retired(g):
    edits = [m for m in g.line["messages"] if m["kind"] == "edit" and not m["private"]]
    assert len(edits) == 1 and not edits[0]["controls"] and not edits[0]["mentions"]["parse"], g.line["messages"]
    return edits[0]["content"]


async def standing(g):
    await enter(g)
    n = scalar(g, "SELECT character_id FROM characters")
    await g.cmd("campaign create", name="Pier", who=WARDEN)
    await g.cmd("warden invite", player=person(g), who=WARDEN)
    for state in ("invited", "requested", "active"):
        if state != "invited":
            await g.cmd("campaign join", sheet=str(n))
        if state == "active":
            await g.cmd("warden invite", player=person(g), who=WARDEN)
            notified(g, "hero")
        prompt = await g.cmd("warden remove", who=WARDEN, player=person(g))
        await g.restart(prompt, "Confirm", who=WARDEN)
        notified(g, "hero")
        await g.dead(prompt, "Confirm", WARDEN, True)
        assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])


async def carried(g, kind):
    n = await cast(g)
    if kind == "end":
        wound = await final_wound(g, n)
    else:
        ask = await g.cmd("warden damage", sheet=n, direct=True, kind="chime", who=WARDEN)
        wound = await g.press(ask, "Confirm", who=WARDEN, feed=[9])
        notified(g, "hero")
        assert wound.has("Death Save") and scalar(g, "SELECT wounds FROM mosh_sheets") == 1
    await g.cmd("warden waiting", who=WARDEN)
    assert f"/vitals sheet:{n}" in str(g.line["messages"])
    end = await g.cmd("warden end", who=WARDEN)
    assert "Death Save · 1" in str(g.line["messages"])
    who = WARDEN
    if kind != "end":
        await g.press(end, "Cancel", who=WARDEN)
        if kind == "leave":
            who = "hero"
            end = await g.cmd("campaign leave")
        else:
            end = await g.cmd("warden remove", who=WARDEN, player=person(g))
        assert "Owed Death Save" in str(g.line["messages"])
    await g.restart(end, "Confirm", who=who)
    text = retired(g)
    assert f"/sheet sheet:{n}" in text and ("ended" if kind == "end" else "left") in text, text
    await g.dead(wound, "Death Save", "hero", True)
    assert "Owed Death Save" in str(g.line["messages"]) and not g.line["dice"]
    if kind == "end":
        assert "ended" in str(g.line["messages"])
    if kind == "remove":
        await g.cmd("warden invite", player=person(g), who=WARDEN)
        await g.cmd("campaign join", sheet=str(n))
    if kind == "leave":
        g.at(939)
    assert (await g.cmd("vitals", sheet=n, who=WARDEN)).has("Owed Death Save") == (kind == "remove")
    recovered = await g.cmd("vitals", sheet=n)
    assert recovered.has("Owed Death Save"), g.line["messages"]
    page = await g.cmd("sheet", sheet=n)
    prompt = await g.press(recovered if kind == "leave" else page, "Owed Death Save")
    seal = await g.restart(prompt, "Confirm", feed=[4])
    assert not any(m["kind"] == "edit" and not m["private"] for m in g.line["messages"])
    assert scalar(g, "SELECT count(*) FROM mosh_deaths WHERE test_id IS NOT NULL") == 1, g.line["messages"]
    assert scalar(g, "SELECT count(*) FROM mosh_deaths") == 1
    await g.press(page, "Owed Death Save")
    assert scalar(g, "SELECT count(*) FROM tests") == 1 and not g.line["dice"]
    await g.restart(seal, "Check vitals · one turn")
    retired(g)
    assert "Coma" in str(g.line["messages"])


async def breach(g):
    await cast(g)
    ship = await make(g)
    await board(g, ship)
    host = await hit(g, ship, scalar(g, "SELECT hull FROM mosh_ships") + 4)
    form = await g.restart(host, "Hush required")
    await g.fill(form, "Unknown", "", "")
    assert not g.line["dice"] and not any(m["kind"] == "edit" for m in g.line["messages"])
    form = await g.press(await g.cmd("campaign required"), "Hush required")
    await g.fill(form, "", "", "", feed=[8])
    assert "4 MDMG" in retired(g)
    await confirmed(g, "warden end", WARDEN)
    assert not any(m["kind"] == "edit" and not m["private"] for m in g.line["messages"])
