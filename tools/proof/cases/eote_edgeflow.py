"""Regression journeys for guided creation, using the installed invented tables."""
import json

from cases.eote_campaign import GM, person
from cases.eote_creation import answers, steps, TREE
from cases.eote_guidance import BACK, applied, hidden, ready, shopping
from cases.eote_open import start
from cases.eote_table import messages, private, ready as typed, reopen, scalar, setup


async def elsewhere(g):
    await start(g)
    g.at(931)
    pointer = await reopen(g)
    assert pointer.has("Stop sharing")
    await g.restart(pointer, "Stop sharing", who="peer")
    assert scalar(g, "SELECT count(*) FROM open_builds") == 1
    await g.restart(pointer, "Stop sharing")
    assert not scalar(g, "SELECT count(*) FROM open_builds")
    assert "Sharing ended" in messages(g)


async def second_restart(g):
    page = await g.restart(await start(g), "Review")
    original = scalar(g, "SELECT message FROM open_builds")
    again = await g.restart(page, "Post it again")
    private(g)
    assert again.has("Stop sharing") and "/sheet" in messages(g)
    assert scalar(g, "SELECT message FROM open_builds") == original


async def retry(g, label, values):
    await typed(g)
    setup(g, "without_trees")
    page = await g.press(await reopen(g), "Advancement")
    reply = await g.fill(await g.press(page, label), *values)
    private(g)
    form = await g.press(reply, "Edit again")
    assert tuple(f.component.default for f in form.form()[0].children) == values
    setup(g, "restore")
    await reopen(g)


async def duplicate(g):
    await g.cmd("campaign create", name="Myrtle", who=GM)
    await g.cmd("gm invite", who=GM, player=person(g))
    await g.cmd("gm channel", who=GM, link=False)
    await g.cmd("campaign create", name="Myrtle", who="peer")
    page = await g.press(await g.press(await ready(g), "Finish"), "Confirm", feed=[3, 2])
    first, second = [r[0] for r in g.db.execute("SELECT campaign_id FROM campaign_records ORDER BY campaign_id")]
    for n in (first, second):
        assert page.has(f"Join Myrtle #{n}"), messages(g)
    await g.restart(page, f"Join Myrtle #{first}")
    assert scalar(g, "SELECT campaign_id FROM campaign_cast WHERE status='active'") == first


async def losses(g):
    page = await g.press(await hidden(g), "False front", feed=[5, 30])
    before = answers(g)
    ask = await g.press(page, "Roll again")
    private(g)
    assert all(name in messages(g) for name in ("Shore", "Sand", "Grove", "Elm"))
    page = await g.press(ask, "Cancel")
    assert answers(g) == before
    front = await g.press(page, "False front")
    assert "Grove" in messages(g) and "Elm" in messages(g) and "Shore" not in messages(g)
    page = await g.press(front, "Cancel")
    await g.restart(await g.press(page, "Roll again"), "Confirm", feed=[3, 25])
    assert "front" not in answers(g)


async def listed(g, page, index=0, pay=True):
    menu = await g.press(page, "Pick from list")
    card = await g.option(menu, g.r.MENU, index)
    return await g.press(await g.press(card, "Add and pay" if pay else "Add free"), "Confirm")


async def undo(g, page):
    review = await g.press(await g.press(page, BACK), "Review")
    return await g.press(await g.press(review, "7. Edit Apply"), "Undo foundation")


async def removal(g):
    page = await listed(g, await g.press(await shopping(g), "Weapons"))
    row = await g.option(page, g.r.MENU)
    ask = await g.press(row, "Remove weapon")
    assert scalar(g, "SELECT count(*) FROM eote_weapons") == 1
    assert ask.get("Confirm")[2].style.name == "danger"
    assert "Sky bell" in messages(g) and "No credits" in messages(g)
    await g.press(ask, "Cancel")
    assert scalar(g, "SELECT count(*) FROM eote_weapons") == 1
    stale = await g.press(row, "Remove weapon")
    changed = await g.fill(await g.press(row, "Adjust credits"), "410")
    await g.press(stale, "Confirm")
    assert scalar(g, "SELECT count(*) FROM eote_weapons") == 1
    selected = await g.option(changed, g.r.MENU)
    page = await g.restart(await g.press(selected, "Remove weapon"), "Confirm")
    assert not scalar(g, "SELECT count(*) FROM eote_weapons")
    assert scalar(g, "SELECT credits FROM eote_sheets") == 410
    page = await g.fill(await g.press(page, "Add weapon"), "Sky bell", "win", "6 2 rid", "", "")
    prompt = await undo(g, page)
    assert "Sky bell" in messages(g) and "Remove weapons" not in messages(g)
    await g.press(prompt, "Confirm")
    assert scalar(g, "SELECT count(*) FROM eote_weapons") == 1


async def profiles(g):
    page = await g.press(await shopping(g), "Weapons")
    position = 0
    for i, item in enumerate(json.loads(g.r.fixture)["combat"]["weapons"]):
        page = await listed(g, page, i)
        row = await g.option(page, g.r.MENU, position)
        position += 2 if item.get("stun_setting") else 1
        form = await g.press(row, "Edit")
        fields = [f.component.default or "" for f in form.form()[0].children]
        assert fields[0] == item["label"]
        fields[-1] = "A new note"
        page = await g.fill(form, *fields)
        saved = g.db.execute("SELECT * FROM eote_weapons WHERE name=?", (item["label"],)).fetchone()
        assert saved["note"] == fields[-1]
        assert all(saved[k] == item[k] for k in ("skill", "damage", "adds", "rating", "band", "encumbrance"))
        if item["key"] == "kite_stick":
            assert json.loads(saved["qualities"]) == {"dust": 4, "flare": 0}
            assert set(json.loads(saved["notices"])) == {"organic", "minimum", "brawl"}
        else:
            assert json.loads(saved["qualities"]) == item["qualities"]
            assert json.loads(saved["notices"]) == item.get("notices", [])
    row = await g.option(page, g.r.MENU, 0)
    number = scalar(g, "SELECT weapon_id FROM eote_weapons WHERE name='Sky bell'")
    form = await g.press(row, "Edit")
    fields = [f.component.default or "" for f in form.form()[0].children]
    page = await g.fill(form, "My own star", *fields[1:])
    prompt = await undo(g, page)
    assert "Sky bell" in messages(g) and f"#{number} My own star" in messages(g)
    await g.press(prompt, "Confirm")
    assert not scalar(g, "SELECT count(*) FROM eote_weapons")


async def quality(g):
    page = await g.press(await typed(g), "Weapons")
    await g.fill(await g.press(page, "Add weapon"), "Bell", "win", "6 2 rid", "cra", "")
    assert "needs a rank" in messages(g)


async def budget(g):
    page = await g.press(await shopping(g), "Weapons")
    page = await g.fill(await g.press(page, "Adjust credits"), "10")
    denied = await g.fill(await g.press(page, "Adjust credits"), "999999")
    assert scalar(g, "SELECT credits FROM eote_sheets") == 10
    assert "0 to 10" in messages(g) and denied.has("Edit again")
    page = await g.fill(await g.press(denied, "Edit again"), "0")
    assert scalar(g, "SELECT credits FROM eote_sheets") == 0


async def free(g):
    page = await listed(g, await g.press(await shopping(g), "Weapons"), pay=False)
    review = await g.press(await g.press(page, BACK), "Review")
    ask = await g.press(review, "Finish")
    assert "Add free" in messages(g)
    review = await g.press(ask, "Cancel")
    prompt = await g.press(await g.press(review, "7. Edit Apply"), "Undo foundation")
    await g.press(prompt, "Confirm")
    assert scalar(g, "SELECT count(*) FROM eote_weapons") == 1


async def armour(g):
    page = await listed(g, await g.press(await shopping(g), "Gear"), 1)
    review = await g.press(await g.press(page, BACK), "Review")
    assert "Use Wear in Gear" in messages(g)
    await g.press(review, "Finish")
    assert "Use Wear in Gear" in messages(g)


async def cap(g):
    page = await g.press(await typed(g), "Advancement")
    menu = await g.press(page, "Raise characteristic")
    options = menu.get(g.r.MENU)[2].options
    assert "at cap" in next(o.description for o in options if o.label == "Mist")


async def unchanged(g):
    page = await steps(g, *TREE)
    page = await g.press(page, "Back")
    before = answers(g)
    await g.option(await g.press(page, "Change career"), "Career", 0)
    assert before == answers(g) and "No change" in messages(g)


async def paused(g):
    await shopping(g)
    setup(g, "new_budget")
    await reopen(g)
    assert "paused" in messages(g) and "Step 1 of 1" not in messages(g)
    setup(g, "restore")
    await reopen(g)


async def raised(g):
    menu = await g.press(await g.press(await applied(g), "Advancement"), "Raise characteristic")
    await g.press(await g.option(menu, g.r.MENU), "Confirm")
    assert "Next: Thresholds" in messages(g)


def register(add):
    for case in (elsewhere, second_restart, duplicate, losses, removal, profiles, quality,
                 budget, free, armour, cap, unchanged, paused, raised):
        add(case.__name__, case)
    add("talent", retry, "Buy talent", ("Nail", "Loom", "x"))
    add("specialise", retry, "Buy specialisation", ("Thread", "x"))
