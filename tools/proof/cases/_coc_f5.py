"""Exercise the two private resend choices and answer each real public prompt."""
from cases._coc_changes import changes
from cases._coc_effects import controls, facts, inert, messages, refusal, text
from cases._coc_ways import answer, locate, recovered, send


def register(show):
    for std in (False, True):
        for zh in (False, True):
            for key, en, cn in (("confirm", "Send another prompt", "再发一次提示"), ("cancel", "Cancel", "取消")):
                action = f"apps.discord_bot.posts.panels.ConfirmView._{key},stored=party.repeat"
                show("keeper.f5." + key, five, None, action, cn if zh else en, key, std=std, zh=zh)


def stories(add):
    for case in ("picked", "loss", "award", "all", "group", "lowest"):
        add("f5." + case, twice, case)
    for std in (False, True):
        for zh in (False, True):
            variant = ("std" if std else "pulp") + ("_zh" if zh else "")
            for case in ("loss", "award"):
                add("f5.everyone." + case + "." + variant, twice, case, True, std=std, zh=zh)
    for name, fault in (("id", "id_only"), ("empty", "empty"), ("lost", "lost_reply")):
        add("f5.award." + name, delivery, fault)
    for zh in (False, True):
        add("f5.changed." + ("zh" if zh else "en"), changed, zh=zh)
    add("f5.refused", refused, "picked")
    add("f5.award.refused", refused, "award")


def button(g, posts, key):
    view, msg, item = posts.get(key)
    return dict(press=g.reader.ids.text(g.address(view, msg, item)))


async def readout(g, case, everyone=False):
    k = g.r.K
    subject = {"picked": "Spot Hidden", "all": "Spot Hidden", "loss": "SAN"}.get(case, "Luck")
    panel = await g.keep("party", subject)
    if case == "loss":
        await g.submit(await g.press(panel, "loss_button", k), k, loss="0/3")
    if case == "award":
        await g.submit(await g.press(panel, "award_button", k), k, award="1D6")
    if not everyone and case not in ("group", "all"):
        await g.press(panel, "pick", k, (str(g.iid["hero"]),))
    key = {"group": "group_button", "lowest": "group_button", "all": "all_button"}.get(case, "picked_button")
    return button(g, panel, "all_button" if everyone else key)


async def start(g, case, everyone=False):
    publish = await readout(g, case, everyone)
    first = public(g, await send(g, publish, "keeper", ()), case)
    question(g, await send(g, publish, "keeper", ()), first)
    return publish, first


def public(g, row, case):
    post, = [m for m in messages(row) if not m["private"]]
    assert post["kind"] == "channel"
    assert post["channel"] == g.ch and g.name["hero"] in post["content"]
    assert not row["dice"] and not facts(row, "history")
    labels = {"Roll my award", "掷我的奖励"} if case == "award" else {"Roll", "掷骰"}
    target = recovered(row, labels)
    assert target and target[0] == post["post"]
    return target


def question(g, row, target, person="hero", *, unknown=False):
    assert not row["dice"] and all(k.startswith("decision/") for k in row["facts"]), row
    assert all(m["private"] and m["to"] == "keeper" for m in messages(row))
    msg = g.views[target[:2]][1]
    assert g.name[person] in text(row)
    if unknown:
        assert "Check the channel" in text(row) and "discord.com/channels/" not in text(row)
    else:
        assert f"/{g.ch}/{msg.id})" in text(row), text(row)
    assert [c["style"] for c in controls(row)] == [3, 2]


def quiet(row):
    assert not row["dice"] and not row["facts"] and not controls(row)
    assert all(m["private"] and m["to"] == "keeper" for m in messages(row))
    assert any(word in text(row) for word in ("already sent", "已发送", "Cancelled", "已取消", "/keeper party")), text(row)


def cancelled(row):
    assert not row["dice"] and not controls(row)
    assert all(k.startswith("decision/") for k in row["facts"])
    assert all(m["private"] and m["to"] == "keeper" for m in messages(row))
    assert "Cancelled" in text(row) or "已取消" in text(row)


async def five(g, check, way):
    action, caption, owner, choice, _, _, other, _ = check
    publish, first = await start(g, "picked")
    target = locate(g, action, caption)
    assert target[-1] == owner
    data = answer(g, target)

    async def act(press):
        row = await send(g, press, owner, ())
        if choice.outcome == "cancel":
            cancelled(row)
            return first
        second = public(g, row, "picked")
        assert second[0] != first[0]
        await play(g, second, "picked", 0)
        return second

    if way == "used":
        g.require_player(other)
        refusal(await send(g, data, other, ()))
        last = await act(data)
        quiet(await send(g, data, owner, ()))
        await g.restart()
        quiet(await send(g, data, owner, (), old=True))
        repeated = await send(g, publish, owner, (), old=True)
        quiet(repeated)
        assert "/keeper party" in text(repeated) and f"/{g.ch}/{g.views[last[:2]][1].id})" in text(repeated)
    else:
        await g.restart()
        restored = await send(g, data, owner, (), old=True)
        assert "/keeper party" in text(restored) and not controls(restored) and not restored["dice"]
        assert all(m["private"] and m["to"] == owner for m in messages(restored))
        assert all(k.startswith("decision/") for k in restored["facts"])
        q, = [q for q in facts(restored, "decision") if "kind" in q]
        assert (q["kind"], q["status"], q["answer"]) == ("party.repeat", "withdrawn", "expired")
        # Follow the command, then exercise the same choice on its new readout.
        _, first = await start(g, "picked")
        await act(button(g, g.posts, choice.outcome + "_button"))
        quiet(await send(g, data, owner, (), old=True))


async def play(g, post, case, n):
    feed = {"loss": (9, 6), "award": (3,)}.get(case, (2, 3))
    press = answer(g, post)
    row = await send(g, press, "hero", feed)
    hero = g.reader.ids.get("hero", g.iid["hero"])
    rolls = [r for r in facts(row, "roll") if "natural" in r]
    if case == "award":
        assert not rolls and len(row["dice"]) == 1
    else:
        roll, = rolls
        expected = {"loss": "SAN", "group": "LUCK", "lowest": "LUCK"}.get(case, "spot_hidden")
        assert (roll["hero"], roll["subjectKey"], roll["natural"]) == (hero, expected, 69 if case == "loss" else 32)
    if case in ("loss", "award"):
        field, start, change = ("san", 45, -3) if case == "loss" else ("luck", 50, 3)
        before = start + n * change
        event, = facts(row, "history")
        assert (event["campaign"], event["hero"], event["field"], event["oldValue"], event["newValue"]) == (
            g.reader.ids.get("campaign", g.cid), hero, field, str(before), str(before + change))
    repeat = await send(g, press, "hero", feed)
    inert(repeat)
    assert not repeat["facts"]


async def twice(g, case, everyone=False):
    publish, first = await start(g, case, everyone)
    cancel = button(g, g.posts, "cancel_button")
    confirm = button(g, g.posts, "confirm_button")
    cancelled(await send(g, cancel, "keeper", ()))
    quiet(await send(g, confirm, "keeper", ()))
    question(g, await send(g, publish, "keeper", ()), first)
    confirm = button(g, g.posts, "confirm_button")
    second = public(g, await send(g, confirm, "keeper", ()), case)
    assert second[0] != first[0]
    quiet(await send(g, confirm, "keeper", ()))
    for n, post in enumerate((first, second)):
        await play(g, post, case, n)


async def publishing_again(g, first, repeat, way):
    """A repeated invitation offers only the private resend choices. Try both copies."""
    seat = "peer" if ".group.pick." in g.scenario or ".prompt_picked." in g.scenario else "hero"
    original = recovered(first, {"Roll", "掷骰"})
    question(g, repeat, original, seat)
    if way != "copies":
        return
    confirm = button(g, g.posts, "confirm_button")
    cancel = button(g, g.posts, "cancel_button")
    publish = dict(press=first["input"]["press"])
    question(g, await send(g, publish, "keeper", ()), original, seat)
    other = button(g, g.posts, "confirm_button")
    other_cancel = button(g, g.posts, "cancel_button")
    cancelled(await send(g, cancel, "keeper", ()))
    quiet(await send(g, cancel, "keeper", ()))
    quiet(await send(g, confirm, "keeper", ()))
    with changes(g, "old"):
        post = await send(g, other, "keeper", ())
        second = recovered(post, {"Roll", "掷骰"})
        assert second and second[0] != original[0]
        assert len([m for m in messages(post) if not m["private"]]) == 1
        quiet(await send(g, other, "keeper", ()))
        quiet(await send(g, other_cancel, "keeper", ()))
    for target in (original, second):
        data = answer(g, target)
        row = await send(g, data, seat, (2, 3))
        roll, = [r for r in facts(row, "roll") if "natural" in r]
        assert (roll["hero"], roll["natural"]) == (g.reader.ids.get("hero", g.iid[seat]), 32)
        inert(await send(g, data, seat, (2, 3)))


async def faulted(g, press, fault):
    action = dict(press, channel_failure=fault)
    expected = [fault]
    if fault == "refused":
        action["refuse_once"] = "followup"
        expected.append("followup")
    row = await send(g, action, "keeper", ())
    assert g.send_faults == expected, (expected, g.send_faults)
    return row


async def delivery(g, fault):
    publish = await readout(g, "award")
    row = await faulted(g, publish, fault)
    first = public(g, row, "award")
    receipt, = [q for q in facts(row, "decision") if q.get("kind") == "party.sent"]
    address = str(g.views[first[:2]][1].id) if fault == "id_only" else None
    assert receipt["snapshot"]["data"]["post"] == address
    assert receipt["answer"] == ("uncertain" if fault == "lost_reply" else "sent")
    if fault == "lost_reply":
        assert any(m["to"] == "keeper" and m["private"] and "Delivery is uncertain" in m["content"]
                   for m in messages(row))
    question(g, await send(g, publish, "keeper", ()), first, unknown=fault != "id_only")
    confirm = button(g, g.posts, "confirm_button")
    second = public(g, await send(g, confirm, "keeper", ()), "award")
    quiet(await send(g, confirm, "keeper", ()))
    assert first[0] != second[0]
    for n, post in enumerate((first, second)):
        await play(g, post, "award", n)


async def no_send(g, confirm):
    for old in (False, True):
        if old:
            await g.restart()
        row = await send(g, confirm, "keeper", (), old=old)
        quiet(row)
        assert "/keeper party" in text(row)
        assert "No new prompt" in text(row) or "没有发送新提示" in text(row)


async def changed(g):
    k = g.r.K
    panel = await g.keep("party", "Luck")
    await g.press(panel, "pick", k, (str(g.iid["hero"]),))
    publish = button(g, panel, "group_button")
    first = public(g, await send(g, publish, "keeper", ()), "lowest")
    await g.press(panel, "pick", k, (str(g.iid["hero"]), str(g.iid["peer"])))
    row = await send(g, button(g, panel, "group_button"), "keeper", ())
    question(g, row, first)
    old, new = text(row).splitlines()[:2]
    assert g.name["peer"] not in old and g.name["peer"] in new
    assert all(line.count(g.name["hero"]) == 2 for line in (old, new))
    confirm = button(g, g.posts, "confirm_button")
    await g.press(await g.cmd("campaign leave", who="peer"), "confirm_button", "peer")
    with changes(g, "old"):
        denied = await send(g, confirm, "keeper", ())
        assert "/keeper party" in text(denied) and not denied["dice"] and not controls(denied)
        assert all(m["private"] for m in messages(denied))
        assert any(q.get("answer") == "not_sent" for q in facts(denied, "decision"))
        await no_send(g, confirm)
        quiet(await send(g, publish, "keeper", (), old=True))


async def refused(g, case):
    publish = await readout(g, case)
    failed = await faulted(g, publish, "refused")
    assert "Could not post" in text(failed) and all(m["private"] for m in messages(failed))
    if case == "picked":
        assert not failed["facts"]
    else:
        # An award prepares the player's question before sending. It has no public address.
        assert not failed["dice"] and all(k.startswith("decision/") for k in failed["facts"])
        assert [(q["kind"], q["message"]) for q in facts(failed, "decision") if "kind" in q] == [("party", None)]
    first = public(g, await send(g, publish, "keeper", ()), case)
    question(g, await send(g, publish, "keeper", ()), first)
    confirm = button(g, g.posts, "confirm_button")
    failed = await faulted(g, confirm, "refused")
    assert not failed["dice"] and all(m["private"] for m in messages(failed))
    assert "Could not post" in text(failed)
    assert any(q.get("answer") == "not_sent" for q in facts(failed, "decision"))
    assert not any(q.get("kind") == "party.sent" for q in facts(failed, "decision"))
    question(g, await send(g, publish, "keeper", ()), first)
    cancelled(await send(g, button(g, g.posts, "cancel_button"), "keeper", ()))
    await play(g, first, case, 0)
    await no_send(g, confirm)
