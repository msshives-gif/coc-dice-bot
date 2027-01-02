"""From a confirmed foundation to a finished sheet, using only displayed controls."""
from cases.eote_controls import attempt, then
from cases.eote_creation import READY, answers, menu_attempt, steps
from cases.eote_table import messages, private, reopen, scalar, setup
from cases.eote_trees import accept, select


BACK = "Back to guided creation"
FINDINGS = ("7. Edit Apply", "8. Edit XP and purchases", "9. Edit Thresholds",
            "10. Edit Motivation", "11. Edit Gear and details")


async def applied(g):
    return await steps(g, *READY, "Apply", "Confirm")


async def motives(g):
    page = await applied(g)
    for label in ("~Next", "Save thresholds", "~Next"):
        page = await g.press(page, label)
    return page


async def secret(g):
    return await g.press(await motives(g), "Keep secret")


async def hidden(g):
    return await g.press(await secret(g), "Roll Motivation", feed=[3, 60])


async def pair(g):
    return await g.press(await motives(g), "Roll Motivation", feed=[10])


async def shopping(g):
    page = await g.press(await motives(g), "Roll Motivation", feed=[2, 14])
    return await g.press(page, "~Next")


async def ready(g):
    return await g.press(await shopping(g), "Review")


async def finish(g):
    return await g.press(await ready(g), "Finish")


async def raise_root(g, page):
    stats = await g.press(await g.press(page, "Advancement"), "Raise characteristic")
    assert "now 2 → 3 · 18 XP" in stats.get(g.r.MENU)[2].options[0].description
    return await accept(g, await g.option(stats, g.r.MENU, 0))


async def buy(g, page):
    assert page.get("~Next")[2].style.name == "primary"
    skills = await g.press(page, "Skills")
    assert "XP left" in messages(g)
    selected = await g.option(skills, g.r.MENU, 1)
    prompt = await g.press(selected, "Train")
    section = await accept(g, prompt)
    assert scalar(g, "SELECT rank FROM eote_skills WHERE code='star_sewing'") == 2
    await g.press(selected, "Train")
    assert scalar(g, "SELECT experience FROM eote_sheets") == 73
    page = await g.press(section, BACK)
    section = await raise_root(g, page)
    assert scalar(g, "SELECT score FROM eote_scores WHERE code='root'") == 3
    page = await g.restart(section, BACK)
    assert page.has("Talent trees"), messages(g)
    drawing = await g.option(await g.press(page, "Talent trees"), g.r.MENU)
    preview = await select(g, await g.press(drawing, "Buy talent here"), "Row 1 · column 1")
    page = await g.press(await accept(g, preview), BACK)
    assert scalar(g, "SELECT experience FROM eote_sheets") == 53
    page = await g.press(await g.press(page, "~Next"), "Save thresholds")
    assert tuple(g.db.execute("SELECT wound_threshold,strain_threshold FROM eote_sheets").fetchone()) == (12, 13)
    page = await g.press(await g.press(page, "~Next"), "Roll Motivation", feed=[1, 77])
    assert any("Foam" in str(m) for m in g.line["messages"] if m["to"] == "everyone")
    page = await g.press(page, "~Next")
    section = await g.press(page, "Gear")
    item = await g.option(await g.press(section, "Pick from list"), g.r.MENU)
    receipt = await accept(g, await g.press(item, "Add and pay"))
    assert scalar(g, "SELECT credits FROM eote_sheets") == 423
    return await g.press(receipt, BACK)


async def complete(g):
    page = await buy(g, await applied(g))
    page = await g.fill(await g.press(page, "Name and details"), "Lake", "Slow to trust")
    assert "Slow to trust" in messages(g)
    review = await g.press(page, "Review")
    assert "53 XP" in messages(g) and "423 credits" in messages(g)
    first = await g.press(review, "Finish")
    assert first.get("Confirm")[2].style.name == "success"
    review_back = await g.press(first, "Cancel")
    assert review_back.has("Finish"), messages(g)
    assert not scalar(g, "SELECT finished FROM eote_sheets")
    second = await g.press(await reopen(g), "Finish")
    await g.restart(second, "Confirm", feed=[4, 7])
    assert any(m["to"] == "everyone" and all(s in str(m) for s in ("Lake", "Fog", "4 + 7", "11 credits"))
               for m in g.line["messages"]), messages(g)
    assert tuple(g.db.execute("SELECT finished,credits,experience FROM eote_sheets").fetchone()) == (1, 434, 53)
    assert not scalar(g, "SELECT count(*) FROM eote_creation")
    notes = scalar(g, "SELECT notes FROM eote_sheets")
    assert "Fog 11" in notes and "Foam" in notes and notes.endswith("Slow to trust")
    await g.press(review, "Finish")
    private(g)
    assert "already finished" in messages(g), messages(g)
    assert scalar(g, "SELECT credits FROM eote_sheets") == 434


async def undo(g):
    page = await applied(g)

    def values():
        return [list(map(tuple, g.db.execute("SELECT " + fields + " FROM eote_" + table))) for table, fields in (
            ("sheets", "species,career,specialisations,wound_threshold,strain_threshold,credits,earned,experience"),
            ("scores", "code,score"), ("skills", "code,rank,career_skill"),
            ("talents", "name,tree,paid,granted"), ("gear", "name,paid"))]
    original = values()
    page = await buy(g, page)
    page = await g.fill(await g.press(page, "Name and details"), "Lake", "Long memory")
    page = await g.press(await g.press(page, "Review"), FINDINGS[0])
    preview = await g.press(page, "Undo foundation")
    assert preview.get("Confirm")[2].style.name == "danger"
    assert all(s in messages(g) for s in ("Star Sewing 2", "Root 3", "18 XP", "17 credits", "Moss"))
    page = await g.restart(preview, "Confirm")
    assert page.has("Apply") and not scalar(g, "SELECT count(*) FROM eote_scores")
    assert scalar(g, "SELECT notes FROM eote_sheets") == "Long memory"
    assert answers(g)["motive"]["items"] == [["shore", "foam"]]
    await accept(g, await g.press(page, "Apply"))
    assert values() == original


async def warning(g):
    review = await ready(g)
    old = await g.press(review, "Finish")
    xp = await g.press(review, FINDINGS[1])
    section = await raise_root(g, xp)
    assert section.has(BACK)
    page = await g.press(section, BACK)
    assert page.has("~Next")
    await g.press(old, "Confirm")
    assert not scalar(g, "SELECT finished FROM eote_sheets")
    review = await g.press(page, "Review")
    assert review.has(FINDINGS[2]) and FINDINGS[2] in messages(g)
    prompt = await g.press(review, "Finish")
    assert prompt.has("Cancel") and "Cancel → " + FINDINGS[2] in messages(g)
    await g.press(prompt, "Confirm", feed=[1, 2])
    assert tuple(g.db.execute("SELECT wound_threshold,credits,finished FROM eote_sheets").fetchone()) == (11, 443, 1)


async def private_rolls(g):
    page = await hidden(g)
    private(g)
    assert "Sand" in messages(g)
    page = await g.press(page, "False front", feed=[10])
    private(g)
    page = await g.option(page, "First category", 1)
    page = await g.option(page, "Second category", feed=[29, 100])
    private(g)
    assert all(s in messages(g) for s in ("Grove", "Oak", "Foam", "Sand"))
    preview = await g.press(await g.press(page, "Review"), "Finish")
    await g.press(preview, "Confirm", feed=[5, 5])
    notes = scalar(g, "SELECT notes FROM eote_sheets")
    for label in ("Oak", "Foam", "Sand"):
        assert label in notes
        assert all(label not in str(m) for m in g.line["messages"] if m["to"] == "everyone")


async def both(g):
    page = await pair(g)
    assert any(m["to"] == "everyone" and "d10" in str(m) for m in g.line["messages"])
    page = await g.option(page, "First category")
    page = await g.option(page, "Second category", feed=[1, 100])
    assert any(m["to"] == "everyone" and "Shell" in str(m) and "Yew" in str(m) for m in g.line["messages"])
    for i in (0, 1):
        for j in (0, 1, 2):
            page = await g.option(page, "Choose category", i)
            page = await g.option(page, "Choose Motivation", j)
    page = await g.fill(await g.press(page, "Own Motivation"), "*Mist*")
    page = await g.press(page, "Keep secret")
    page = await g.press(page, "False front", feed=[5, 30])
    private(g)
    page = await g.press(page, "Roll publicly")
    assert "Cleared" in messages(g) and "front" not in answers(g)
    page = await accept(g, await g.press(await g.press(page, "Review"), "Continue typed"))
    assert page.has("Edit") and "*Mist*" in scalar(g, "SELECT notes FROM eote_sheets")


async def overflow(g):
    page = await shopping(g)
    form = await g.press(page, "Name and details")
    size = form.form()[0].parts[1][1].max_length
    page = await g.fill(form, "Lake", "z" * size)
    page = await g.press(await g.press(page, "Review"), FINDINGS[3])
    page = await g.fill(await g.press(page, "Own Motivation"), "A" * 40)
    review = await g.press(page, "Review")
    assert "will not fit" in messages(g)
    await g.press(await g.press(review, "Finish"), "Confirm", feed=[2, 2])
    assert "Record this by hand" in messages(g) and "A" * 40 in messages(g)
    assert scalar(g, "SELECT notes FROM eote_sheets") == "z" * size


async def paused(g):
    await shopping(g)
    setup(g, "without_creation")
    page = await reopen(g)
    assert "paused" in messages(g)
    await accept(g, await g.press(page, "Continue typed"))
    assert "Fog 11" in scalar(g, "SELECT notes FROM eote_sheets")
    assert scalar(g, "SELECT earned FROM eote_sheets") == 79
    setup(g, "restore")
    await reopen(g)


async def replaced(g):
    xp = await applied(g)
    page = await g.press(await raise_root(g, xp), BACK)
    setup(g, "reorder_scores")
    page = await g.press(await g.press(page, "~Next"), "Save thresholds")
    assert tuple(g.db.execute("SELECT wound_threshold,strain_threshold FROM eote_sheets").fetchone()) == (12, 13)
    page = await g.press(await g.press(page, "~Next"), "Roll Motivation", feed=[1, 77])
    form = await g.press(await g.press(page, "~Next"), "Name and details")
    page = await g.fill(form, "Lake", "Keep me")
    setup(g, "replace_tree")
    assert (await reopen(g)).has("Continue typed"), messages(g)
    paused = await g.press(page, "Review")
    assert paused.has("Continue typed"), messages(g)
    await accept(g, await g.press(paused, "Continue typed"))
    assert not scalar(g, "SELECT count(*) FROM eote_creation")
    assert scalar(g, "SELECT experience FROM eote_sheets") == 61
    assert scalar(g, "SELECT score FROM eote_scores WHERE code='root'") == 3
    assert scalar(g, "SELECT specialisations FROM eote_sheets") == "Spindle"
    notes = scalar(g, "SELECT notes FROM eote_sheets")
    assert all(text in notes for text in ("Fog 11", "Foam", "Keep me"))
    setup(g, "restore")
    await reopen(g)


async def manual(g):
    page = await applied(g)
    skills = await g.option(await g.press(page, "Skills"), g.r.MENU, 1)
    await g.fill(await g.press(skills, "Edit"), "3", "1")
    assert scalar(g, "SELECT rank FROM eote_skills WHERE code='star_sewing'") == 1
    page = await g.fill(await g.press(skills, "Edit"), "2", "1")
    assert scalar(g, "SELECT rank FROM eote_skills WHERE code='star_sewing'") == 2
    page = await g.press(await g.press(await g.press(page, BACK), "~Next"), "Save thresholds")
    page = await g.press(await g.press(page, "~Next"), "Roll Motivation", feed=[1, 50])
    form = await g.press(await g.press(await g.press(page, "~Next"), "Weapons"), "Add weapon")
    page = await g.fill(form, "Flute", "kit", "+4 2 nes 3", "", "")
    assert scalar(g, "SELECT count(*) FROM eote_weapons") == 1
    gear = await g.press(await g.press(page, BACK), "Gear")
    item = await g.option(await g.press(gear, "Pick from list"), g.r.MENU)
    page = await accept(g, await g.press(item, "Add free"))
    page = await g.press(await g.press(page, BACK), "Review")
    for action in ("Finish", "Cancel"):
        assert all(s in messages(g) for s in ("Skill corrections", "Gear corrections", "Adjust credits")), messages(g)
        page = await g.press(page, action)
    assert tuple(g.db.execute("SELECT experience,credits FROM eote_sheets").fetchone()) == (79, 440)


def first(source, label):
    async def pick(g):
        return await g.option(await source(g), label)
    return pick


def register(add):
    for case in (complete, undo, warning, private_rolls, both, overflow, paused, replaced, manual):
        add(case.__name__, case)

    def control(source, *labels, values=None, feed=()):
        nonlocal index
        for label in labels:
            index += 1
            for fresh in (False, True):
                add(f"press{index}.{int(fresh)}", attempt(source, label, "hero", fresh, values, feed))

    index = 0
    control(applied, "Skills", "Advancement", "Talent trees")
    control(then(applied, "Talent trees"), "Talents")
    control(then(applied, "Back"), "Undo foundation")
    control(then(applied, "Skills"), BACK)
    control(then(applied, "~Next"), "Save thresholds")
    control(motives, "Roll Motivation", feed=(1, 20))
    control(motives, "Own Motivation", "Keep secret")
    control(motives, "Own Motivation", values=("Stars",))
    control(secret, "Roll publicly")
    control(hidden, "False front", feed=(7, 30))
    control(shopping, "Gear", "Name and details", "Weapons")
    control(shopping, "Name and details", values=("Cloud", "Gentle"))
    control(ready, *FINDINGS, "Finish")
    control(then(then(applied, "Back"), "Undo foundation"), "Confirm", "Cancel")
    control(finish, "Confirm", feed=(3, 5))
    control(finish, "Cancel")
    for i, (source, label) in enumerate(((motives, "Choose category"),
                                         (first(motives, "Choose category"), "Choose Motivation"),
                                         (pair, "First category"), (first(pair, "First category"), "Second category"))):
        for fresh in (False, True):
            add(f"menu{i}.{int(fresh)}", menu_attempt, source, label, fresh)
