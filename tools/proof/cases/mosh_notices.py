"""Public prompts, interrupted checks and controls left on an archived table."""
from cases.mosh_downtime import confirmed
from cases.mosh_ships import ALL, TAKE, board, make
from cases.mosh_table import WARDEN, cast, enter, final_wound, install_death, person, scalar


def register(add):
    from cases._roll_lookup import missing
    add("unavailable", missing)
    for case in (wound, archive, shared, priority, names, applications, empty_archive, typed):
        add(case.__name__, case)


def notified(g, who):
    assert [m["mentions"]["users"] for m in g.line["messages"]
            if (m.get("mentions") or {}).get("users")] == [[g.uid(who)]], g.line["messages"]


async def wound(g):
    n = await cast(g)
    post = await final_wound(g, n)
    notified(g, "hero")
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
        text = "\n".join(str(m.get("content") or "") for m in g.line["messages"])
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
    await g.cmd("ship list", campaign=cid)
    assert closed(g) == line
    for options in ({}, {"campaign": cid}):
        await g.cmd("ship list", who="peer", **options)
        reply, = [m for m in g.line["messages"] if m["kind"] != "defer"]
        assert reply["private"] and "members" in reply["content"] and "linked" not in reply["content"], reply


async def typed(g):
    """Names match raw input. Only the rendered text breaks Discord syntax."""
    name = r"A_B\C <@951234567890123456> <@&873> @everyone @here <#965>"
    shown = "A\\_B\\\\C <@\u200b951234567890123456> <@\u200b&873> @\u200beveryone @\u200bhere <#\u200b965>"

    def check():
        text = "\n".join((m.get("content") or "") + "\n" + "\n".join(
            e.get("title", "") + "\n" + e.get("description", "") + "\n" + "\n".join(f["value"] for f in e.get("fields", []))
            for e in m["embeds"]) for m in g.line["messages"])
        assert shown in text and name not in text, text

    await enter(g, name=name)
    n = scalar(g, "SELECT character_id FROM characters")
    await g.cmd("campaign create", name=name, who=WARDEN)
    check()
    await g.cmd("campaign join", sheet=str(n))
    check()
    notified(g, WARDEN)
    await g.cmd("warden panel", who=WARDEN)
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
