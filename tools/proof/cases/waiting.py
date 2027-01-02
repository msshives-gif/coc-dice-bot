"""Waiting list range controls and sources the viewer cannot open."""
import re


async def seven(g):
    k = g.r.K
    for _ in range(7):
        await g.press(await g.check("SAN", 45), "sanity_button", k)
    roster, detail = await g.keep("panel"), await g.panel()
    next_page = "~Show items"
    await g.press(roster, next_page, g.r.A)
    here = g.ch
    g.at(g.r.rs.LOUNGE)
    await g.press(roster, next_page, k)
    g.at(here)
    last = await g.press(roster, next_page, k)
    await g.again(k, same=True)
    await g.press(last, next_page, k)
    await g.dead(detail, next_page, k, False)
    assistant = await g.cmd("keeper panel", who=g.r.A)
    await g.keep("assistant", {"user": g.r.A}, False)
    await g.restart()
    await g.dead(assistant, next_page, g.r.A, True)
    await g.keep("assistant", {"user": g.r.A}, True)
    await g.dead(roster, next_page, g.r.A, True)
    for panel in (roster, detail):
        await g.dead(panel, next_page, k, True)
        await g.dead(panel, next_page, k, True, legacy="console")
    await g.dead(detail, next_page, g.r.P, True, legacy="console")


async def invisible(g):
    g.talent("insane_constitution")
    await g.cmd("pulp wound", 7, False)
    await g.keep("check", g.name[g.r.P], "SAN", feed=g.r.dice(95))
    await g.keep("panel")
    await g.cmd("keeper panel", who=g.r.A)


async def reveal(g):
    """Only the roller sees the reminder until the check is posted."""
    check = await g.keep("check", g.name[g.r.P], "SAN", feed=g.r.dice(95))
    for posted in (False, True):
        if posted:
            await g.press(check, "post_button", g.r.K)
            await g.restart()
        for viewer in (g.r.K, g.r.A):
            roster = await g.cmd("keeper panel", who=viewer)
            await g.press(roster, "pick", viewer, g.iid[g.r.P])
        await g.cmd("rolls", who=g.r.K)


async def reissued(g):
    """Reissue a treatment decision in another linked channel and settle it after a restart."""
    from cases import pending_answers
    r = g.r
    await pending_answers.wounds(g, "fatal.rule")
    await g.leave()
    g.at(r.rs.LOUNGE)
    await g.keep("channel", True, str(g.cid))
    await g.keep("invite", pending_answers.member(g))
    joined = await g.cmd("campaign join", g.name["hero"])
    ruling = await g.press(joined, "~Ask about treatment", r.K)
    for restart in (False, True):
        if restart:
            await g.restart()
        for viewer in (r.K, r.A):
            panel = await g.cmd("keeper panel", who=viewer)
            await g.press(panel, "pick", viewer, g.iid["hero"])
    recovered = await g.dead(ruling, "other", r.A, True)
    if recovered.has("~Resume"):
        recovered = await g.press(recovered, "~Resume", r.A)
    await g.press(recovered, "other", r.A)
    await g.keep("panel")


def menu(page, zh=False):
    caption = "移除一项…" if zh else "Dismiss an item…"
    pick, = [i for view, _ in page.views for i, item in enumerate(view.children)
             if getattr(item, "placeholder", None) == caption]
    return pick


async def abandoned(g, undo=False):
    k = g.r.K
    result = await g.r.opposed(g, "Brawl", 34, "45", 4, k, weapon="Club")
    won = await g.press(result, 1, k)
    await g.press(won, "damage_buttons.0", k)
    page = await g.keep("panel")
    pick = menu(page, g.lang == "zh")
    if undo:
        page = await g.option(page, pick, who=k)
    return page, pick


async def hide(g):
    page, pick = await abandoned(g)
    k = g.r.K
    key = page.get(pick)[2].options[0].value
    hidden = await g.option(page, pick, who=k)
    await g.restart(hidden, "=撤销" if g.lang == "zh" else "=Undo", k)
    assert ("已放回" if g.lang == "zh" else "Back on your list") in str(g.line["messages"])
    for actor in (g.r.P, k, k):
        await g.dead(page, pick, actor, True, value=key)
    assert ("该项仍待处理" if g.lang == "zh" else "it is still open") in str(g.line["messages"])
    assert g.posts.has("=撤销" if g.lang == "zh" else "=Undo")


async def dismissed(g, _step=None):
    page, _ = await abandoned(g, True)
    await g.press(page, "=查看已移除项（1）" if g.lang == "zh" else "=Show dismissed (1)", g.r.K)


async def invitations(g):
    k = g.r.K
    # Put the public counter behind the row IDs. Read the actual post footers
    # before the recorder replaces any numbers with handles.
    await g.keep("check", g.name[g.r.P], "STR", feed=g.r.dice(45))
    numbers = []
    for face in (23, 25):
        await g.check("STR", face, opposed=True)
        footer = g.line["messages"][0]["embeds"][0]["footer"]["text"]
        numbers.append(re.search(r"#\d+", footer)[0])
    assert numbers == ["#1", "#2"]
    assert g.db.execute("SELECT max(test_id) FROM tests").fetchone()[0] == 3
    page = await g.keep("panel")
    pick = menu(page)
    one, two = page.get(pick)[2].options
    assert [re.findall(r"#\d+", opt.label) for opt in (one, two)] == [[n] for n in numbers]
    assert "Roll against" in two.label
    hidden = await g.option(page, pick, 1, who=k)
    assert re.findall(r"#\d+", g.line["messages"][0]["content"]) == numbers[1:]
    browse = await g.press(hidden, "=Show dismissed (1)", k)
    restore, = [i for view, _ in browse.views for i, c in enumerate(view.children)
                if getattr(c, "placeholder", "") == "Restore an item…"]
    assert re.findall(r"#\d+", browse.get(restore)[2].options[0].label) == numbers[1:]
    await g.option(browse, restore, who=k)
    assert re.findall(r"#\d+", g.line["messages"][0]["content"]) == numbers[1:]
    hidden = await g.option(g.posts, menu(g.posts), 1, who=k)
    await g.press(hidden, "=Undo", k)
    assert re.findall(r"#\d+", g.line["messages"][0]["content"]) == numbers[1:]


async def paired(g, restart=False):
    k = g.r.K
    post = await g.r.opposed(g, "Brawl", 34, "45", 4, k, weapon="Club")
    page = await g.keep("panel")
    pick = menu(page)
    choice, = page.get(pick)[2].options
    assert all(word in choice.label for word in ("switch the attacker?", "dodge or fight back?", "#1"))
    if restart:
        await g.restart()
        hidden = await g.dead(page, pick, k, True, value=choice.value)
        assert "Waiting on you (0) · 1 dismissed" in str(g.line["messages"])
        await g.restart()
        browse = await g.dead(hidden, "=Show dismissed (1)", k, True)
        restore, = [i for view, _ in browse.views for i, c in enumerate(view.children)
                    if getattr(c, "placeholder", "") == "Restore an item…"]
        option, = [o for o in browse.get(restore)[2].options if o.value != "back"]
        assert all(word in option.label for word in ("switch the attacker?", "dodge or fight back?", "#1"))
        await g.restart()
        await g.dead(browse, restore, k, True, value=option.value)
        assert "Waiting on you (1)" in str(g.line["messages"])
        assert not g.db.execute("SELECT 1 FROM waiting_hidden").fetchone()
        return
    hidden = await g.option(page, pick, who=k)
    assert "Waiting on you (0) · 1 dismissed" in str(g.line["messages"])
    await g.press(hidden, "=Undo", k)
    assert "Waiting on you (1)" in str(g.line["messages"])
    await g.press(post, 1, k)
    await g.keep("panel")
    assert "dodge or fight back?" not in str(g.line["messages"])


async def renewed(g, roll):
    k, a = g.r.K, g.r.A
    post = await g.check("SAN", roll)
    page = await g.keep("panel")
    pick = menu(page)
    for _ in range(2):
        old = page.get(pick)[2].options[0].value
        await g.option(page, pick, who=k)
        form = await g.press(post, "sanity_button", k)
        await g.submit(form, k, loss="1/1", creature="")
        # The assistant's History never draws the Keeper's list while the loss stands.
        roster = await g.cmd("keeper panel", who=a)
        detail = await g.press(roster, "pick", a, g.iid["hero"])
        history = await g.press(detail, "~History", a)
        ask = await g.option(history, "revert_select", who=a)
        await g.press(ask, "confirm_button", a)
        current = await g.keep("panel")
        option, = current.get(pick)[2].options
        assert option.value != old and option.value.startswith("roll:")
        await g.option(page, pick, who=k)
        assert not g.posts.has("=Undo")
        page = current


async def revived(g):
    k = g.r.K
    post = await g.r.attack(g, "sweep")
    for i in range(3):
        result = await g.r.apply(g, "sweep", post, index=i)
        if result.has("resist"):
            await g.press(result, "take")
        if i == 1:
            page = await g.keep("panel")
            await g.option(page, menu(page), who=k)
    assert g.db.execute("SELECT status FROM questions WHERE kind='damage.post'").fetchone()[0] == "answered"
    await g.revert()
    page = await g.keep("panel")
    assert "hits left to apply" in str(g.line["messages"])
    await g.option(page, menu(page), who=k)
    assert g.posts.has("=Undo")


async def payment(g):
    g.talent("tough_guy")
    await g.r.pay_tough(g)
    page = await g.keep("panel")
    pick = menu(page)
    key = page.get(pick)[2].options[0].value
    await g.option(page, pick, who=g.r.K)
    payment_id, = g.db.execute("SELECT event_id FROM pulp_events WHERE kind='talent_spend'").fetchone()
    assert g.reader.ids.field("dismissal", "entry", key, {}, {})[-1] == g.reader.ids.get("payment", payment_id)


async def psychic(g):
    from cocbot.ui.keeper_text import waiting_feed
    from engine.table.console_text import entry_key

    await g.r.divination(g)
    await g.check("Divination", 30)
    due, = waiting_feed(g.db, g.cid, None, g.uid(g.r.K), g.lang)
    assert due.kind == "psychic" and not due.decision and 0 < len(entry_key(due)) <= 90
    page = await g.keep("panel")
    await g.option(page, menu(page), who=g.r.K)
    assert g.posts.has("=Undo") and "1 dismissed" in str(g.line["messages"])


def register(add):
    add("invitations", invitations)
    add("paired", paired)
    add("paired.restart", paired, True)
    add("renewed.pass", renewed, 21)
    add("renewed.fail", renewed, 90)
    add("revived", revived)
    add("payment", payment)
    add("psychic", psychic)
    add("hide", hide)
    add("hide.zh", hide, zh=True)
    add("seven", seven)
    add("invisible", invisible)
    add("reveal", reveal)
    add("reveal.zh", reveal, zh=True)
    add("reissued", reissued, std=True)
