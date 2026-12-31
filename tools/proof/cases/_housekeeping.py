"""Shared owner, receiver and observer sequences through real list controls."""
from types import SimpleNamespace


def receiver(g):
    return "peer" if g.game.NAME != "coc" else 667788


async def listing(g):
    if g.game.NAME == "coc":
        return await g.cmd("character list")
    return await g.cmd("sheet")


async def card(g, n):
    page = await listing(g)
    if page.has("Manage sheets"):
        page = await g.press(page, "Manage sheets")
    if g.game.NAME != "coc" and g.db.execute(
            "SELECT 1 FROM archived_characters WHERE character_id=?", (n,)).fetchone():
        page = await g.press(page, "Every category", value="c:archived")
    return await g.press(page, 0, value=f"e:{n}")


def sheet(g):
    return g.db.execute("SELECT min(character_id) FROM characters WHERE owner=?", (str(g.uid("hero")),)).fetchone()[0]


async def cast(g):
    key = g.game.NAME
    if key == "coc":
        return sheet(g)
    if key == "mosh":
        from cases.mosh_table import cast
        await cast(g)
    else:
        if key == "eote":
            from cases.eote_table import enter
            await enter(g)
        await g.cmd("campaign create", name="Quay", who="third")
        await g.cmd("gm invite", who="third", player=SimpleNamespace(id=g.uid("hero"), bot=False))
        await g.cmd("campaign join", sheet=str(sheet(g)))
    return sheet(g)


async def loose(g):
    if g.game.NAME == "coc":
        await g.cmd("character copy", "Ada", "Pine")
    else:
        await g.cmd("sheet", name="Pine")
    return g.db.execute("SELECT character_id FROM characters WHERE name='Pine' ORDER BY character_id DESC").fetchone()[0]


async def archive(g):
    """Put away a sheet and return it. A name clash matters only in a unique collection."""
    n = await loose(g)
    if g.game.NAME == "coc":
        review = await g.press(await card(g, n), "~Archive")
        await g.press(review, "~Confirm")
        await g.cmd("character copy", "Ada", "Pine")
        await g.cmd("character restore", str(n))
        assert g.db.execute("SELECT status FROM investigators WHERE investigator_id=?", (n,)).fetchone()[0] == "archived"
        await g.cmd("character archive", "Pine")
        await g.cmd("character restore", str(n))
        assert g.db.execute("SELECT status FROM investigators WHERE investigator_id=?", (n,)).fetchone()[0] == "ready"
    else:
        await g.press(await card(g, n), "Archive")
        assert g.db.execute("SELECT 1 FROM archived_characters WHERE character_id=?", (n,)).fetchone()
        await g.cmd("sheet", name="Pine")
        await g.press(await card(g, n), "Restore")
        assert not g.db.execute("SELECT 1 FROM archived_characters WHERE character_id=?", (n,)).fetchone()


def button(g, text):
    return "~" + text if g.game.NAME == "coc" else text


async def offer(g, n, who=None):
    page = await g.press(await card(g, n), button(g, "Give"))
    return await g.press(page, 0, value=str(g.uid(who or receiver(g))))


def status(g):
    return g.db.execute("SELECT status,answer FROM question_records WHERE kind='sheet.give' "
                        "ORDER BY question_id DESC LIMIT 1").fetchone()


async def lifecycle(g):
    """Replacement, late press, bystander, withdrawal, decline and expiry."""
    n = await loose(g)
    await offer(g, n, "hero")
    assert not status(g)
    first = await offer(g, n)
    second = await offer(g, n)
    await g.press(first, button(g, "Accept"), who=receiver(g))
    await g.press(second, button(g, "Accept"), who="third")
    sent = await g.press(await listing(g), button(g, "Offers sent (1)"))
    assert not sent.has("Accept")
    await g.press(sent, button(g, "Withdraw"))
    assert status(g)[1] == "withdrawn" and private_replies(g)
    assert any(m["kind"] == "edit" and not m["private"] for m in g.line["messages"])
    post = await offer(g, n)
    await g.press(post, button(g, "Decline"), who=receiver(g))
    assert status(g)[1] == "declined"
    post = await offer(g, n)
    await g.click(post.get(button(g, "Accept")), button(g, "Accept"), receiver(g), elapsed=604801)
    assert status(g)[1] == "expired"


async def move(g):
    """Invite for the sheet's seat from another table. Withdrawal stops Confirm until reinvited."""
    n = await cast(g)
    if g.game.NAME == "coc":
        await g.cmd("character archive", "Ada")
    else:
        await g.press(await card(g, n), "Archive")
    cid, = g.db.execute("SELECT campaign_id FROM campaign_cast WHERE character_id=? AND status='active'", (n,)).fetchone()
    if g.game.NAME == "mosh":
        from cases.mosh_table import WARDEN
        await g.press(await g.cmd("warden panic", sheet=n, who=WARDEN), "Confirm", who=WARDEN)
    fixture(g, "selection")
    group = {"coc": "keeper", "mosh": "warden"}.get(g.game.NAME, "gm")
    gm = g.r.K if group == "keeper" else "third"
    person = SimpleNamespace(id=g.uid(receiver(g)), bot=False)
    home = g.ch
    g.at(810000000000000003)
    await g.cmd("campaign create", name="Elsewhere", who=gm)
    other, = g.db.execute("SELECT campaign_id FROM campaign_links WHERE channel_id=?", (str(g.ch),)).fetchone()
    assert other != cid
    await offer(g, n)
    option = "user" if group == "keeper" else "player"
    reply = private_replies(g)[-1]["content"]
    assert not status(g) and f"/{group} invite {option}:@player" in reply, g.line
    assert f"campaign #{cid}." in reply and f"`campaign:{cid}`" in reply and f"campaign:{other}" not in reply, reply
    await g.cmd(group + " invite", person, campaign=str(cid), who=gm)
    invited = g.db.execute("SELECT campaign_id FROM campaign_people WHERE user_id=? AND status='invited'",
                           (str(person.id),)).fetchall()
    assert [row[0] for row in invited] == [cid], g.line
    g.at(home)
    post = await offer(g, n)
    review = await g.press(post, button(g, "Accept"), who=receiver(g))
    remove = await g.cmd(group + " remove", person, who=gm)
    await g.press(remove, button(g, "Confirm"), who=gm)
    await g.press(review, button(g, "Confirm transfer"), who=receiver(g))
    private_refusal(g)
    reply = private_replies(g)[-1]["content"]
    assert "Ask the giver" in reply and "press Accept again" in reply and str(cid) not in reply, reply
    await g.cmd(group + " invite", person, who=gm)
    review = await g.press(post, button(g, "Accept"), who=receiver(g))
    await g.restart()
    await g.dead(review, button(g, "Confirm transfer"), receiver(g), True, components=True)
    assert status(g)[1] == "accepted", (tuple(status(g)), g.line)
    new = str(g.uid(receiver(g)))
    assert g.db.execute("SELECT 1 FROM campaign_people JOIN campaign_cast USING(campaign_id,user_id) "
                        "WHERE character_id=? AND user_id=? AND campaign_people.status='active' "
                        "AND pending_character_id IS NULL AND invited_by=?", (n, new, str(g.uid(gm)))).fetchone()
    for table, column in (("characters", "owner"), ("campaign_cast", "user_id"), ("active_characters", "user_id")):
        assert g.db.execute(f"SELECT 1 FROM {table} WHERE character_id=? AND {column}=?", (n, new)).fetchone()
    await g.dead(review, button(g, "Confirm transfer"), receiver(g), True, components=True)
    await g.dead(post, button(g, "Withdraw"), "hero", True, components=True)
    assert g.db.execute("SELECT count(*) FROM events WHERE kind='sheet.transfer'").fetchone()[0] == 1
    if g.game.NAME == "mosh":
        page = await g.cmd("campaign required", who="peer")
        await g.press(page, "Panic Check required", who="peer", feed=[2])
        assert g.db.execute("SELECT answered_by FROM question_records WHERE kind='crew_check'").fetchone()[0] == new


def fixture(g, op):
    g.setup.append(["housekeeping", op])
    prepare(g, op)


def window(g, n, op):
    """Between the review and the press, change one live precondition on the fixture."""
    import json
    from engine.config import GAME
    from engine.storage import builds, questions

    db = g.db
    old = str(g.uid("hero"))
    db.execute("DELETE FROM open_builds WHERE run='850001'")
    if GAME.made_variants:
        db.execute("UPDATE characters SET variant=? WHERE character_id=?",
                   (GAME.made_variants[0] if op == "card" else GAME.default_variant, n))
    for key, in db.execute("SELECT question_id FROM question_records WHERE channel_id='850001' "
                           "AND status='open'").fetchall():
        questions.finish(db, key, "stale", old, "expired")
    if op == "build":
        builds.start(db, n, old, "5", "850001", "850001")
    if op == "confirm":
        raw = dict(asker="roll", terms=dict(start=dict(character=n)), until=9999999999)
        questions.ask(db, op, json.dumps(raw), "actor", user=old, channel="850001")
    if op == "attack.action":
        raw = dict(data=dict(target=n), until=9999999999)
        questions.ask(db, op, json.dumps(raw), "opener", user=old, channel="850001")


def prepare(g, op):
    from engine.config import GAME

    n = sheet(g)
    if op == "retire-helper":
        g.db.execute("INSERT INTO archived_characters SELECT character_id,1,owner FROM characters "
                     "WHERE name='Puff'")
        return g.db.commit()
    if op == "selection":
        return select(g)
    if op.startswith("window."):
        window(g, n, op.split(".", 1)[1])
        return g.db.commit()
    new = str(g.uid(receiver(g)))
    cid, = g.db.execute("SELECT campaign_id FROM campaign_cast WHERE character_id=? AND status='active'", (n,)).fetchone()
    if op in ("assistant", "removed", "seated", "invited"):
        role = "assistant" if op == "assistant" else GAME.campaign_player_role
        status = "active" if op in ("assistant", "seated") else op
        g.db.execute("INSERT OR REPLACE INTO campaign_people(campaign_id,user_id,role,status) VALUES (?,?,?,?)",
                     (cid, new, role, status))
    elif op == "revision":
        g.db.execute("UPDATE characters SET revision=revision+1 WHERE character_id=?", (n,))
    elif op in ("full", "clash"):
        if g.game.NAME == "coc":
            from cocbot.db import repo_investigators
            names = ["Ada"] if op == "clash" else [f"Elm {i}" for i in range(24)]
            for name in names:
                repo_investigators.insert(g.db, new, dict(name=name, status="draft"))
        else:
            g.db.executemany("INSERT INTO characters(owner,name,variant) VALUES (?,?,?)",
                             [(new, f"Elm {i}", g.game.NAME) for i in range(100)])
    else:
        raise ValueError(op)
    g.db.commit()


def private_replies(g):
    """The only public change may be disabling an existing offer without pinging again."""
    replies = []
    for message in g.line["messages"]:
        if message["kind"] == "defer":
            continue
        if message["private"]:
            replies.append(message)
        else:
            assert message["kind"] == "edit" and message["mentions"] == {"parse": []}, message
            assert [b["label"] for b in message["controls"]] == ["Accept", "Decline", "Withdraw"]
            assert all(b["disabled"] for b in message["controls"])
    return replies


def private_refusal(g):
    sent = [m for m in g.line["messages"] if m["kind"] != "defer"]
    assert sent and all(m["private"] for m in sent), g.line
    assert status(g)[0] == "open" and sheet(g), g.line


async def refusals(g):
    """Member, role, capacity and stale revision refusals. No refusal takes the seat."""
    n = await cast(g)
    gm, = g.db.execute("SELECT campaign_people.user_id FROM campaign_people JOIN campaign_cast USING(campaign_id) "
                       "WHERE character_id=? AND role NOT IN ('player','assistant')", (n,)).fetchone()
    for uid in (660001, 660002, int(gm)):
        await offer(g, n, uid)
        assert not status(g), g.line
    for op in ("assistant", "removed", "seated"):
        fixture(g, op)
        await offer(g, n)
        assert not status(g), g.line
    fixture(g, "invited")
    post = await offer(g, n)
    page = await g.press(post, button(g, "Accept"), who=receiver(g))
    from engine.config import GAME

    picker = await g.press(await card(g, n), button(g, "Give"))
    conditions = ["build"]
    if GAME.made_variants:
        conditions.append("card")
    if g.game.NAME != "coc":
        conditions.append("confirm")
    if g.game.NAME == "im":
        conditions.append("attack.action")
    for condition in conditions:
        fixture(g, "window." + condition)
        await g.press(page, button(g, "Confirm transfer"), who=receiver(g))
        private_refusal(g)
        await g.press(picker, 0, value=str(g.uid(receiver(g))))
        private_refusal(g)
    fixture(g, "window.clear")
    await g.press(post, button(g, "Accept"), who=receiver(g))
    for op in ("assistant", "removed", "seated"):
        fixture(g, op)
        await g.press(page, button(g, "Confirm transfer"), who=receiver(g))
        private_refusal(g)
    fixture(g, "invited")
    page = await g.press(post, button(g, "Accept"), who=receiver(g))
    fixture(g, "revision")
    await g.press(page, button(g, "Confirm transfer"), who=receiver(g))
    assert status(g)[1] == "changed", g.line
    if g.game.NAME == "coc":
        fixture(g, "clash")
        await offer(g, n)
        assert status(g)[1] == "changed", g.line
    fixture(g, "full")
    await offer(g, n)
    assert status(g)[1] == "changed" and n == sheet(g), g.line


async def busy(g):
    """Check the offer and the final press against a live contest, fight, hold or sealed roll."""
    n = await cast(g)
    fixture(g, "invited")
    post = await offer(g, n)
    page = await g.press(post, button(g, "Accept"), who=receiver(g))
    if g.game.NAME == "coc":
        await g.check("Spot Hidden", 41, opposed=True)
        assert g.db.execute("SELECT 1 FROM contests WHERE state='open'").fetchone()
    elif g.game.NAME == "im":
        await g.cmd("gm superiority", action="set", amount=2, who="third")
        await g.cmd("gm superiority", action="fight", who="third")
        assert g.has("im_superiority", phase="fight")
    elif g.game.NAME == "eote":
        from cases.eote_campaign import confirm
        await confirm(g, "destiny set", light=3, dark=2, reason="Harbor")
        await confirm(g, "destiny reserve", sheet=n)
    else:
        from cases.mosh_table import final_wound, WARDEN
        await g.press(await final_wound(g, n), "Death Save", who=WARDEN, feed=[10])
        assert g.db.execute("SELECT 1 FROM tests WHERE visibility='sealed'").fetchone()
    await g.press(page, button(g, "Confirm transfer"), who=receiver(g))
    assert n == sheet(g) and private_replies(g), g.line
    await offer(g, n)
    assert g.db.execute("SELECT count(*) FROM question_records WHERE kind='sheet.give'").fetchone()[0] == 1


async def stale(g):
    """Archive and restore never re-enable a stored offer or a live picker."""
    n = await loose(g)
    page = await g.press(await card(g, n), button(g, "Give"))
    post = await offer(g, n)
    if g.game.NAME == "coc":
        await g.cmd("character archive", "Pine")
    else:
        await g.press(await card(g, n), "Archive")
    await g.press(page, 0, value=str(g.uid(receiver(g))))
    await g.press(post, button(g, "Accept"), who=receiver(g))
    assert status(g)[1] == "archived"
    if g.game.NAME == "coc":
        await g.cmd("character restore", str(n))
    else:
        await g.press(await card(g, n), "Restore")
    await g.press(post, button(g, "Accept"), who=receiver(g))
    assert status(g)[1] == "archived"

    if g.game.NAME == "coc":
        await offer(g, n)
        inbox = await g.cmd("character list", who=receiver(g))
        open_offer = await g.press(inbox, "~Offers waiting", who=receiver(g))
        assert not open_offer.has("Withdraw")
        preview = await g.press(open_offer, "~Accept", who=receiver(g))
        await g.press(preview, "~Confirm transfer", who=receiver(g))
        assert status(g)[1] == "accepted" and private_replies(g), g.line


async def race(g):
    """Withdraw during delivery of the private receipt for Confirm."""
    n = await cast(g)
    fixture(g, "invited")
    post = await offer(g, n)
    preview = await g.press(post, button(g, "Accept"), who=receiver(g))
    competing = dict(actor="hero", press=g.address(*post.get(button(g, "Withdraw"))))
    await g.perform(receiver(g), dict(press=g.address(*preview.get(button(g, "Confirm transfer"))),
                                     overlap=competing, overlap_dm=True))
    assert status(g)[1] == "accepted", g.line
    assert g.db.execute("SELECT count(*) FROM events WHERE kind='sheet.transfer'").fetchone()[0] == 1


def select(g):
    g.db.execute("INSERT OR REPLACE INTO active_characters(user_id,scope,character_id) VALUES (?,'global',?)",
                 (str(g.uid("hero")), sheet(g)))
    g.db.commit()


async def roll_window(g):
    """Leave an actor-bound choice in roll history, without a separate question."""
    n = await cast(g)
    if g.game.NAME == "im":
        await g.cmd("test", subject="Spark", sheet=n, feed=[8, 6])
        label = "Fate"
    else:
        await g.cmd("test", subject="Glee", sheet=n, feed=[99])
        label = "Panic"
    await offer(g, n)
    assert not status(g) and label in str(private_replies(g)), g.line


def register(add, *, complete=False):
    for action in ("Archive", "Delete"):
        for answer in ("Confirm", "Cancel"):
            for fresh in (False, True):
                case = f"warning.{action.lower()}.{answer.lower()}" + (".fresh" if fresh else "")
                add(case, warning, action, answer, fresh)
    add("archive", archive)
    add("lifecycle", lifecycle)
    add("move", move)
    add("refusals", refusals)
    add("race", race)
    add("busy", busy)
    add("stale", stale)
    if complete:
        for key in ("Manage sheets", "Your sheets", "Give", "Choose a server member",
                    "Accept", "Withdraw", "Decline", "Confirm transfer", "Archive", "Restore", "Back to the list",
                    "View", "Delete", "Offers waiting (1)", "Offers sent (1)", "Last offer", "categories"):
            add("controls." + key.lower().replace(" ", "-").replace("(1)", "one"), controls, key)

async def controls(g, key):
    """A stranger, the right person twice, then a used and an unused copy across restarts."""
    from cases._warnings import three_presses, check_used
    n = await loose(g)
    owner = "peer" if key in ("Accept", "Decline", "Confirm transfer", "Offers waiting (1)") else "hero"
    value = None
    if key == "Your sheets":
        value = f"e:{n}"
    if key == "Choose a server member":
        value = str(g.uid("peer"))
    if key == "categories":
        value = "c:archived"

    async def reach():
        if key == "Manage sheets":
            return await listing(g)
        if key == "Your sheets":
            return await g.press(await listing(g), "Manage sheets")
        if key == "Choose a server member":
            return await g.press(await card(g, n), "Give")
        if key in ("Accept", "Decline", "Withdraw", "Confirm transfer", "Offers waiting (1)", "Offers sent (1)", "Last offer"):
            post = await offer(g, n)
            if key == "Confirm transfer":
                return await g.press(post, "Accept", who="peer")
            if key == "Offers sent (1)":
                return await listing(g)
            if key == "Offers waiting (1)":
                return await g.cmd("sheet", who="peer")
            if key == "Last offer":
                await g.press(post, "Withdraw")
                return await listing(g)
            return post
        if key in ("Restore", "categories"):
            if not g.db.execute("SELECT 1 FROM archived_characters WHERE character_id=?", (n,)).fetchone():
                await g.press(await card(g, n), "Archive")
            if key == "categories":
                return await listing(g)
        return await card(g, n)

    page = await reach()
    button = "Every category" if key == "categories" else "~Last offer" if key == "Last offer" else key
    original = page.get(button)

    async def click(who):
        await g.click(original, button, who, value)

    saved = await three_presses(g, click, owner, "third")
    await g.restart()
    await g.dead(page, button, owner, True, value=value, components=True)
    check_used(g, saved)
    if key in ("Archive", "Confirm transfer"):
        n = await loose(g) if key != "Archive" else n
        if key == "Archive":
            await g.press(await card(g, n), "Restore")
    fresh = await reach()
    await g.restart()
    await g.dead(fresh, button, owner, True, value=value, components=True)


async def warning(g, action, answer, fresh):
    """Try an owner's warning with another player, twice, and on both sides of a restart."""
    from cases._warnings import three_presses, check_used
    if g.game.NAME == "coc":
        from cases.pending_answers import membership, rolls
        if action == "Archive":
            await membership(g, "join")
        else:
            await rolls(g, "psychic")
            await g.leave()
            await g.press(await g.cmd("character archive", g.name["hero"]), "~Confirm")
        page = await g.cmd("character " + action.lower(), g.name["hero"])
    else:
        if g.game.NAME == "mosh":
            from cases.mosh_table import enter
            await enter(g)
        elif g.game.NAME == "eote":
            from cases.eote_table import enter
            await enter(g)
        await g.cmd("campaign create", name="Quay", who="third")
        await g.cmd("campaign join", sheet=str(sheet(g)))
        page = await g.press(await card(g, sheet(g)), action)
    n = sheet(g)
    cost = g.game.NAME == "coc" and action == "Delete"
    warning = "unpaid CON cost" if cost else "Request to join " + ("Masks" if g.game.NAME == "coc" else "Quay")
    assert any(warning in (m.get("content") or "") for m in private_replies(g)), g.line["messages"]
    q, = g.db.execute("SELECT max(question_id) FROM question_records WHERE kind='confirm'").fetchone()

    def check(status, reply, *, first=False):
        messages = [m for m in g.line["messages"] if m["kind"] != "defer"]
        assert any(m["private"] and reply in (m.get("content") or "") for m in messages), messages
        notices = [m for m in messages if not m["private"]]
        assert len(notices) == int(first and status == "answered"), notices
        if notices:
            text = notices[0]["content"]
            assert notices[0]["mentions"] == {"parse": []}
            if cost:
                assert "unpaid CON cost" in text and "Keeper, resolve them by hand" in text, text
            else:
                assert "withdrew the request" in text and action.lower() + "d" in text, text

        assert g.db.execute("SELECT status FROM question_records WHERE question_id=?", (q,)).fetchone()[0] == status
        saved = status == "answered"
        deleted = saved and action == "Delete"
        assert bool(g.db.execute("SELECT 1 FROM characters WHERE character_id=?", (n,)).fetchone()) != deleted
        if not deleted:
            if g.game.NAME == "coc":
                phase, = g.db.execute("SELECT status FROM investigators WHERE investigator_id=?", (n,)).fetchone()
                archived = phase == "archived"
            else:
                archived = bool(g.db.execute("SELECT 1 FROM archived_characters WHERE character_id=?", (n,)).fetchone())
            assert archived == (cost or saved)
        if cost:
            state, = g.db.execute("SELECT json_extract(psychic_cost_json,'$.con') FROM coc_psychic_costs").fetchone()
            assert state == ("abandoned" if saved else "pending")
        else:
            count, = g.db.execute("SELECT count(*) FROM campaign_people WHERE status='requested'").fetchone()
            assert count == int(not saved)

    key = button(g, answer)
    if answer == "Cancel":
        status, receipt, repeated = "withdrawn", "Cancelled.", "This was already cancelled."
    else:
        receipt = action.lower() + "d." if g.game.NAME == "coc" else action + "d "
        status, repeated = "answered", "This was already saved."
    if not fresh:
        original = page.get(key)
        expected = iter((("open", "Only the person who opened this can use it.", False),
                         (status, receipt, True), (status, repeated, False)))

        async def click(who):
            await g.click(original, key, who)
            state, text, first = next(expected)
            check(state, text, first=first)

        saved = await three_presses(g, click, "hero")
    await g.restart()
    await g.dead(page, key, "hero", True, components=True)
    check(status, receipt if fresh else repeated, first=fresh)
    if not fresh:
        check_used(g, saved)
