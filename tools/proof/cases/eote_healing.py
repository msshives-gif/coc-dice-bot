"""Patient choices and effects saved with the reading."""
from cases.eote_campaign import GM, cast, confirm, response_rules
from cases.eote_fights import card
from cases.eote_checks import pair
from cases.eote_encounters import end, lookup
from cases.eote_hit_controls import saved, owed
from cases.eote_table import edit, enter, messages, private, scalar


async def hurt(g):
    page = await enter(g)
    page = await edit(g, page, "Wounds and strain", "9", "17", "6", "4")
    return await g.press(page, "Recovery")


async def sleep(g):
    rows = await hurt(g)
    for key in ("Stimpack", "Stimpack", "Stimpack", "Repair patch", "A day has passed", "Rest a night", "Rest a week"):
        preview = await g.press(rows, key)
        assert preview.has("Confirm"), messages(g)
        rows = await g.press(preview, "Confirm")
        assert rows.has("Rest a night"), messages(g)
        assert not scalar(g, "SELECT count(*) FROM eote_treatments WHERE closed=0")
    assert scalar(g, "SELECT wounds+strain+stims+patches FROM eote_sheets") == 0


async def aid(g):
    a, b = await pair(g)
    await confirm(g, "cast adjust", sheet=b, field="wounds", amount=6, reason="Fall")
    await g.autocomplete("test", "target", subject="root_binding")
    await g.cmd("test", subject="root_binding", target=b, difficulty="still")
    private(g)
    preview = await g.cmd("test", subject="root_binding", target=b)
    assert preview.has("No proper equipment"), messages(g)
    preview = await g.press(preview, "No proper equipment")
    result = await g.press(preview, "Confirm", feed=[4, 4, 4]+[3]*12)
    assert result.has("Apply healing"), messages(g)
    await g.press(result, "Apply healing")
    private(g)
    await g.restart(result, "Apply healing", who="peer")
    assert scalar(g, "SELECT max(wounds) FROM eote_sheets") < 6, messages(g)
    await lookup(g)
    await confirm(g, "test", "hero", subject="bell_forging", target=a, feed=[4]*20)


async def weekly(g):
    rows = await g.press(await saved(g), "Recovery", who="peer")
    rows = await g.option(rows, g.r.MENU, who="peer")
    preview = await g.press(rows, "Week with check", who="peer")
    assert preview.has("Confirm"), messages(g)
    await g.press(preview, "Confirm", who="peer", feed=[1, 3, 3, 3, 3, 3, 3])
    assert not scalar(g, "SELECT count(*) FROM eote_injuries"), messages(g)
    assert not scalar(g, "SELECT count(*) FROM eote_treatments WHERE closed=0")


async def injuries(g, single=False):
    if single:
        await saved(g)
    else:
        post = await owed(g)
        await g.press(post, "Apply 85 · Wilt", who="peer")
    n = scalar(g, "SELECT max(character_id) FROM eote_injuries")
    page = await g.cmd("sheet", sheet=n, who="peer")
    section = await g.press(page, "Skills", who="peer")
    picker = await g.press(section, "Choose skill", who="peer")
    skill = await g.option(picker, g.r.MENU, 13, who="peer")
    section = await g.press(skill, "Take", who="peer")
    selected = await g.option(section, g.r.MENU, who="peer")
    await g.fill(await g.press(selected, "Edit", who="peer"), "1", "1", who="peer")
    assert scalar(g, "SELECT code FROM eote_skills WHERE character_id=(SELECT max(character_id) FROM eote_injuries)") == "lake_singing", messages(g)
    page = await g.cmd("sheet", sheet=n, who="peer")
    rows = await g.press(page, "Recovery", who="peer")
    rows = await g.option(rows, g.r.MENU, who="peer")
    return await g.press(rows, "Week with check", who="peer")


async def triumph(g):
    preview = await injuries(g)
    preview = await g.option(preview, g.r.MENU, 1, who="peer")
    await g.press(preview, "Confirm", who="peer", feed=[1, 1] + [3]*12)
    assert not scalar(g, "SELECT count(*) FROM eote_injuries"), messages(g)
    await lookup(g, "peer")


async def treatment(g):
    await saved(g)
    n = scalar(g, "SELECT character_id FROM eote_injuries")
    for i in range(2):
        preview = await g.cmd("test", subject="roo", target=n)
        preview = await g.option(preview, g.r.MENU, 1)
        if i:
            assert "Previous attempt" in messages(g), messages(g)
        post = await g.press(preview, "Confirm", feed=([1]*3 if i else []) + [3]*12)
    await g.press(post, "Apply healing", who="peer")
    assert not scalar(g, "SELECT count(*) FROM eote_injuries"), messages(g)


async def during(g):
    a, n = await pair(g)
    post = await g.cmd("cast encounter", who=GM)
    room = g.ch
    g.at(987)
    await g.cmd("test", subject="root_binding", sheet=n, target=n, who="peer")
    assert "linked channel" in messages(g), messages(g)
    private(g)
    g.at(room)
    await confirm(g, "test", "hero", subject="root_binding", target=n, feed=[3]*12)
    await g.cmd("test", subject="root_binding", target=n)
    assert "already treated" in messages(g), messages(g)
    await end(g, post)
    preview = await g.cmd("test", subject="root_binding", target=n)
    assert "Earlier treatment" in messages(g), messages(g)
    await g.press(preview, "Cancel")
    await confirm(g, "cast adjust", sheet=n, field="wounds", amount=10, reason="Fall")
    offer = await confirm(g, "test", "hero", subject="root_binding", target=n, feed=[1]*3 + [3]*12)
    await g.cmd("test", subject="root_binding", target=n)
    private(g)
    assert "/rolls pending:true" in messages(g), messages(g)
    await confirm(g, "cast adjust", sheet=n, field="wounds", amount=1, reason="Fall")
    await g.press(offer, "Apply healing", who="peer")
    assert any(m["private"] and "press again" in (m.get("content") or "") for m in g.line["messages"])
    assert scalar(g, "SELECT max(wounds) FROM eote_sheets") == 11, messages(g)
    refreshed = await g.cmd("rolls", roll=scalar(g, "SELECT max(test_id) FROM tests"), who="peer")
    await g.press(refreshed, "Apply healing", who="peer")
    assert scalar(g, "SELECT max(wounds) FROM eote_sheets") == 8, messages(g)
    await confirm(g, "test", "hero", subject="roo", target=a, feed=[1]*3 + [3]*12)


async def moving(g):
    from cases._housekeeping import card as listed
    from engine.table import transfer, recovery

    n = await cast(g)
    npc = await card(g)
    await confirm(g, "cast adjust", sheet=n, field="wounds", amount=2, reason="Fall")
    post = await g.cmd("cast encounter", who=GM)
    offer = await confirm(g, "test", subject="root_binding", sheet=npc, target=n, feed=[1]*3 + [3]*12)
    await end(g, post)
    number = scalar(g, "SELECT coalesce(shown_id,test_id) FROM tests ORDER BY test_id DESC")
    leaving = await g.cmd("campaign leave")
    assert "unapplied healing" in messages(g) and f"/rolls number:{number}" in messages(g), messages(g)
    await g.press(leaving, "Confirm")
    for hidden in (True, False):
        assert any(m["private"] == hidden and "unapplied healing" in str(m) and f"/rolls number:{number}" in str(m)
                   for m in g.line["messages"]), messages(g)
    await g.cmd("rolls", pending=True, who=GM)
    assert "No open attack or healing decisions" in messages(g), messages(g)
    prompt = await g.press(await listed(g, n), "Archive")
    assert "no treatment applied" in messages(g), messages(g)
    await g.press(prompt, "Cancel")
    problems, _ = transfer.host_move(g.bot.db_path, g.db, n, str(g.uid("peer")))
    assert {p.kind for p in problems if isinstance(p, recovery.Item)} >= {"healing", "strain"}, problems
    await g.press(offer, "Decline healing")
    await g.press(await listed(g, n), "Archive")
    assert scalar(g, "SELECT lapsed FROM eote_recovery") == 1, messages(g)
    await g.press(await listed(g, n), "Restore")
    assert not scalar(g, "SELECT count(*) FROM archived_characters")


async def cards(g):
    n = await cast(g)
    npc = await card(g, "nemesis")
    await confirm(g, "destiny set", light=2, dark=2, reason="Rain")
    await response_rules(g)
    await confirm(g, "destiny reserve", "hero")
    offer = await confirm(g, "test", subject="root_binding", target=n, sheet=npc, destiny=True, feed=[3]*12)
    assert not offer.has("Apply healing"), messages(g)
    await lookup(g, GM)
    await confirm(g, "destiny withdraw", "hero")
    await confirm(g, "destiny reserve", sheet=n)
    preview = await g.cmd("test", subject="root_binding", target=npc)
    assert not preview.has("Confirm"), messages(g)
    private(g)
    healer = await card(g)
    page = await g.cmd("sheet", sheet=npc, who=GM)
    await edit(g, page, "Wounds and strain", "5", "4", "4", "0", who=GM)
    for decision in ("Decline healing", "Apply healing", None):
        post = await confirm(g, "test", sheet=healer, subject="root_binding", target=npc, feed=[1]*3 + [3]*12)
        assert post.has("Apply healing"), messages(g)
        if decision:
            await g.press(post, decision, who=GM)
    page = await g.cmd("sheet", sheet=npc, who=GM)
    deletion = await g.press(page, "Delete", who=GM)
    assert messages(g).count("no treatment applied") == 1, messages(g)
    await g.press(deletion, "Cancel", who=GM)
    await g.cmd("test", sheet=npc, subject="root_binding", target=npc, who=GM)
    assert "/rolls pending:true" in messages(g), messages(g)
    await g.cmd("rolls", pending=True, who=GM)
    assert "Healing #" in messages(g), messages(g)
    await confirm(g, "gm channel", link=False)
    assert not scalar(g, "SELECT count(*) FROM eote_treatments WHERE closed=0")


async def stacked(g):
    _, patient = await pair(g)
    mechanic = await card(g)
    await confirm(g, "cast adjust", sheet=patient, field="wounds", amount=2, reason="Slip")
    options = dict(subject="root_binding", target=patient)
    earlier = await g.cmd("test", **options)
    await confirm(g, "test", "hero", **options, feed=[1]*3 + [3]*12)
    number = scalar(g, "SELECT test_id FROM eote_treatments")
    await g.cmd("test", who=GM, sheet=mechanic, subject="bell_forging", target=patient)
    private(g)
    assert f"Healing #{number}" in messages(g), messages(g)
    for who in ("hero", "peer"):
        await g.cmd("test", who=who, **options)
        private(g)
        assert f"Healing #{number}" in messages(g) and "/rolls pending:true" in messages(g), messages(g)
    await g.press(earlier, "Confirm")
    private(g)
    assert "/rolls pending:true" in messages(g), messages(g)
    assert scalar(g, "SELECT count(*) FROM eote_treatments") == 1
    await confirm(g, "cast adjust", sheet=patient, field="wounds", amount=6, reason="Fall")
    await g.cmd("rolls", pending=True, who="peer")
    private(g)
    assert f"Healing #{number}" in messages(g), messages(g)
    first = await g.cmd("rolls", roll=number, who="peer")
    await g.press(first, "Apply healing", who="peer")
    assert scalar(g, "SELECT max(wounds) FROM eote_sheets") == 6
    next_offer = await confirm(g, "test", "hero", **options, feed=[1]*3 + [3]*12)
    await g.press(next_offer, "Decline healing", who="peer")
    await g.cmd("rolls", pending=True, who="peer")
    assert "Healing #" not in messages(g)
    await confirm(g, "test", "peer", **options, feed=[3]*12)
    assert scalar(g, "SELECT count(*) FROM eote_treatments WHERE closed=0") == 0


async def archived_card(g):
    from cases._housekeeping import fixture

    await cast(g)
    await g.cmd("cast card", name="Puff", kind="rival", who=GM)
    target = scalar(g, "SELECT character_id FROM eote_cards")
    await g.cmd("test", subject="root_binding", target=target)
    before = g.line["messages"][0]["content"]
    fixture(g, "retire-helper")
    assert scalar(g, "SELECT count(*) FROM archived_characters") == 1
    await g.cmd("test", subject="root_binding", target=target)
    private(g)
    assert "Only a GM" in before and g.line["messages"][0]["content"] == before, messages(g)


async def guide(g):
    await g.option(await g.cmd("help"), g.r.MENU, 9)
    assert "Recover" in messages(g) or "recovery" in messages(g), messages(g)
    await g.autocomplete("pdf export", "sheet")


async def failure(g):
    rows = await g.press(await saved(g), "Recovery", who="peer")
    rows = await g.option(rows, g.r.MENU, who="peer")
    preview = await g.press(rows, "Week with check", who="peer")
    await g.press(preview, "Confirm", who="peer", feed=[3]*12)
    assert scalar(g, "SELECT count(*) FROM eote_injuries") == 1
    for history in (False, True):
        if history:
            await g.cmd("rolls", roll=scalar(g, "SELECT max(test_id) FROM tests"), who="peer")
        assert messages(g).count("wound recovery limit") == 1 and "Seven nights" not in messages(g), messages(g)
        assert "Injury kept" in messages(g)
    await lookup(g, "peer")


async def capped(g):
    _, n = await pair(g)
    empty = await confirm(g, "test", "hero", subject="roo", target=n, feed=[1]*3 + [3]*12)
    assert not empty.has("Apply healing"), messages(g)
    await confirm(g, "cast adjust", sheet=n, field="wounds", amount=1, reason="Slip")
    await confirm(g, "test", "hero", subject="roo", target=n, feed=[1]*3 + [3]*12)
    await confirm(g, "cast adjust", sheet=n, field="wounds", amount=4, reason="Fall")
    refreshed = await g.cmd("rolls", roll=scalar(g, "SELECT max(test_id) FROM tests"), who="peer")
    await g.press(refreshed, "Apply healing", who="peer")
    assert scalar(g, "SELECT max(wounds) FROM eote_sheets") == 4, messages(g)


async def optional(g):
    rows = await g.press(await saved(g), "Recovery", who="peer")
    preview = await g.press(rows, "Rest a week", who="peer")
    await g.press(preview, "Confirm", who="peer")
    assert scalar(g, "SELECT count(*) FROM eote_injuries") == 1


def extra(success):
    async def run(g):
        preview = await injuries(g)
        if not success:
            preview = await g.option(preview, g.r.MENU, 1, who="peer")
        feed = [1, 1] if success else [1, 3, 1]
        await g.press(preview, "Confirm", who="peer", feed=feed + [3]*12)
        assert scalar(g, "SELECT count(*) FROM eote_injuries") == (1 if success else 2), messages(g)
        assert "/sheet" in messages(g), messages(g)
    return run


async def blockers(g, npc):
    from cases.eote_fights import equip

    n = await cast(g)
    target = await card(g)
    healer = await card(g, "nemesis")
    if npc:
        actor, patient, who, owner = n, target, "hero", GM
        page = await g.cmd("sheet", sheet=target, who=GM)
        await edit(g, page, "Wounds", "5", "2", who=GM)
    else:
        actor, patient, who, owner = target, n, GM, "hero"
        await confirm(g, "cast adjust", sheet=n, field="wounds", amount=2, reason="Fall")
    weapon = await equip(g, actor, who=who)
    await confirm(g, "test", sheet=healer, subject="root_binding", target=patient, feed=[1]*3 + [3]*12)
    for _ in range(7):
        await confirm(g, "attack", who, sheet=actor, weapon=weapon, target=patient, feed=[4, 4, 1] + [3]*12)
    page = await g.cmd("sheet", sheet=patient, who=owner)
    if npc:
        prompt = await g.press(page, "Delete", who=owner)
        assert messages(g).count("hit and injury choices") == 7 and "no treatment applied" in messages(g)
        await g.press(prompt, "Confirm", who=owner)
        assert scalar(g, "SELECT count(*) FROM events WHERE kind='sheet.retired'") == 8
        assert scalar(g, "SELECT count(*) FROM eote_treatments WHERE closed=0") == 0
        await g.cmd("rolls", who=GM, roll=scalar(g, "SELECT test_id FROM eote_treatments"))
        assert "Treatment closed because" in messages(g), messages(g)
        return
    assert page.get("Delete")[2].disabled
    assert messages(g).count("Attack #") == 4
    assert "and 3 more" in messages(g) and "Healing #" in messages(g), messages(g)


async def alerts(g):
    from cases._made import notified
    from cases.eote_checks import quiet

    a, b = await pair(g)
    npc = await card(g)
    await confirm(g, "cast adjust", sheet=b, field="wounds", amount=3, reason="Fall")
    for sheet, actor in ((npc, GM), (a, "hero"), (b, "peer")):
        await confirm(g, "test", actor, sheet=sheet, subject="root_binding", target=b, feed=[3]*12)
        quiet(g)
    await confirm(g, "test", sheet=npc, subject="root_binding", target=b, feed=[1]*3+[3]*12)
    notified(g, "peer")


async def single_dose(g):
    from cases.eote_table import setup

    setup(g, "single_dose")
    rows = await hurt(g)
    for _ in range(2):
        rows = await g.press(await g.press(rows, "Stimpack"), "Confirm")
    assert "one wound" in messages(g), messages(g)
    setup(g, "restore")
    await g.cmd("sheet")


async def single_triumph(g):
    ask = await injuries(g, single=True)
    await g.press(ask, "Confirm", who="peer", feed=[1] + [3]*12)
    assert not scalar(g, "SELECT count(*) FROM eote_injuries")
    await lookup(g, "peer")


async def pending_care(g):
    _, patient = await pair(g)
    await confirm(g, "cast adjust", sheet=patient, field="wounds", amount=6, reason="Fall")
    await confirm(g, "test", "hero", subject="root_binding", target=patient, feed=[1]*3 + [3]*12)
    return await g.cmd("rolls", pending=True, who=GM)


async def dismissed_care(g):
    page = await pending_care(g)
    hidden = await g.option(page, g.r.MENU, who=GM)
    page = await g.press(hidden, "Show dismissed (1)", who=GM)
    private(g)
    assert page.has("Restore an item…")
    assert scalar(g, "SELECT count(*) FROM waiting_hidden") == 1
    return page


async def remaining_hit(g):
    from cases.eote_fights import opening
    post = await opening(g)
    page = await g.cmd("rolls", pending=True, who=GM)
    await g.option(page, g.r.MENU, who=GM)
    await g.fill(await g.press(post, "Buy critical (1–1)"), "1", feed=(13,))
    test = scalar(g, "SELECT test_id FROM tests")
    copy = await g.cmd("rolls", who="peer", roll=test)
    await g.press(copy, "Apply 13 · Bruise", who="peer")
    page = await g.cmd("rolls", pending=True, who=GM)
    assert page.get(g.r.MENU)[2].options[0].value.startswith("hit:"), messages(g)


def register(add):
    from cases.eote_controls import attempt, then

    add("remaining_hit", remaining_hit)

    for fresh in (True, False):
        add(f"restore.{fresh}", attempt(dismissed_care, None, GM, fresh, None))
        add(f"hide.{fresh}", attempt(pending_care, None, GM, fresh, None))
        add(f"browse.{fresh}", attempt(then(pending_care, None, GM), "Show dismissed (1)", GM, fresh, None))
        add(f"undo.{fresh}", attempt(then(pending_care, None, GM), "Undo", GM, fresh, None))

    add("single_dose", single_dose)
    add("single_triumph", single_triumph)
    add("alerts", alerts)
    add("player-blockers", blockers, False)
    add("card-blockers", blockers, True)
    add("stacked", stacked)
    add("archived_card", archived_card)
    add("unselected", extra(True))
    add("disputed", extra(False))
    add("optional", optional)
    add("capped", capped)
    add("cards", cards)
    add("guide", guide)
    add("failure", failure)
    add("triumph", triumph)
    add("treatment", treatment)
    add("during", during)
    add("moving", moving)
    add("sleep", sleep)
    add("aid", aid)
    add("weekly", weekly)
