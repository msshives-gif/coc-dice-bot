"""Guided sheets on an invented installation, including the plain entry fallback."""
import json
from types import SimpleNamespace


def register(add):
    for i, label in enumerate(("lantern", "pond", "rain", "wind")):
        add(label, guided, i)
    for fresh in (False, True):
        add(f"jump.{int(fresh)}", jump, fresh)
    add("discard", discard)
    add("paused", paused)
    add("typed", typed)
    from cases._warnings import attempts
    for case in (same_class, pdf_skill, exceptional, class_change, blank, restart_guided, custom):
        add(case.__name__, case)
    attempts(add, "pause", paused_version, "Start guided again", "Switch to typed entry")
    attempts(add, "replace", replacement, "Roll loadout", feed=(9,))
    attempts(add, "review", replaced, "Finish")
    attempts(add, "draft", incomplete, "Finish")
    attempts(add, "editor", editor, "Stats", "Saves", "Details")
    attempts(add, "numbers", editor, "Stats", "Saves", values=("-2", "101"))
    attempts(add, "text", editor, "Details", values=("Mist", "Navigator", ""))
    attempts(add, "picks", picks, "Frost Painting +10")
    attempts(add, "class", loaded, "Change class and reset skills")
    attempts(add, "reviewed", flagged, "Mark exception reviewed", owner="third")
    attempts(add, "typed_skill", typed_card, "Take")
    attempts(add, "remove_skill", learned_card, "Remove")
    for reach in (typed_prompt, removal_prompt, pdf_warning, unusual, missing, reset_prompt, skill_prompt, paused_prompt):
        attempts(add, reach.__name__, reach, "Confirm", "Cancel")


def saved(g, sql):
    return [tuple(row) for row in g.db.execute(sql)]


async def guided(g, index):
    """Complete each grant pattern, then check the ordinary sheet and roll archive."""
    first = await g.cmd("sheet", name="Bud", guided=True)
    if index == 0:
        await g.press(first, "Roll Stats", who="peer")
        assert not g.line["dice"] and "everyone" not in str(g.line["messages"])
    saves = await g.press(first, "Roll Stats", feed=[1, 2, 3, 4])
    assert any(m["to"] == "everyone" and "Bud" in str(m) and "Lilt" in str(m) for m in g.line["messages"])
    if index == 0:
        await g.press(first, "Roll Stats")
        assert not g.line["dice"]
        saves = await g.restart(saves, "Roll Saves")
        assert saves.has("Roll Saves")
    choose = await g.press(saves, "Roll Saves", feed=[2, 3, 4, 5])
    triggers = ("fails a Glee Save", "character panics", "Hush Save near", "character’s Panic Check")
    assert all(trigger in str(g.line["messages"]) for trigger in triggers)
    page = await g.pick(choose, ("Lantern Tender", "Pond Singer", "Rain Caller", "Wind Dancer")[index])
    if index in (0, 2):
        page = await g.press(page, ("Glint +3" if index == 0 else "Lilt -4"))
    page = await g.press(page, "Roll Health", feed=[7])
    if index == 1:
        back = await g.press(await g.press(page, "Review"), "Edit Class")
        choose = await g.press(await g.press(back, "Change class and reset skills"), "Confirm")
        review = await g.pick(choose, "Pond Singer")
        if not review.has("Edit Skills"):
            review = await g.press(review, "Review")
        assert "Health 14/14" in str(g.line["messages"]) and not g.line["dice"]
        page = await g.press(review, "Edit Skills")
    if index == 0:
        page = await g.press(page, "Cloud Pleating +7")
        assert not page.get("Frost Painting +10")[2].disabled and "Puddle Sketching" in str(g.line["messages"])
        page = await g.press(await g.press(page, "Tea Dowsing +10"), "Sky Tending +13")
        page = await g.press(page, "Kite Bells +7")
    elif index == 1:
        page = await g.press(await g.press(page, "Ruby"), "Tea Dowsing +10")
        page = await g.cmd("sheet", sheet=saved(g, "SELECT character_id FROM characters")[0][0])
    elif index == 2:
        page = await g.press(page, "Silver + Silver")
        page = await g.press(await g.press(page, "Kite Bells +7"), "Cloud Pleating +7")
    else:
        page = await g.press(page, "Cloud Pleating +7")
        assert not page.get("Frost Painting +10")[2].disabled and "Puddle Sketching" in str(g.line["messages"])
        enabled = await g.press(await g.press(page, "Undo last pick"), "Puddle Sketching +7")
        page = await g.press(await g.press(enabled, "Undo last pick"), "Cloud Pleating +7")
        await g.press(enabled, "Frost Painting +10")
        assert not g.line["dice"] and "Frost Painting" in str(g.line["messages"])
        page = await g.press(await g.press(page, "Undo last pick"), "Puddle Sketching +7")
        page = await g.press(page, "Frost Painting +10")
    if index == 2:
        page = await g.press(page, "Skip loadout", feed=[100, 99])
        assert "starting clothing" in str(g.line["messages"])
    else:
        page = await g.press(page, "Roll loadout", feed=[10 if index != 1 else 9, 100, 99])
    page = await g.press(page, "Roll Credits", feed=[4, 5])
    review = await g.fill(await g.press(page, "Name and details"), "Rowan", "they", "Blue skies")
    assert review.has("Finish") and "Blue skies" in str(g.line["messages"])
    assert triggers[index] in str(g.line["messages"])
    assert saved(g, "SELECT finished FROM mosh_sheets") == [(0,)]
    page = await g.press(review, "Finish")
    if index == 0:
        await g.again("hero", same=True)
    assert page.has("Edit") and not saved(g, "SELECT * FROM mosh_drafts")
    assert saved(g, "SELECT health,max_health,wounds,max_wounds,stress,minimum FROM mosh_sheets") == [
        (14, 14, 0, (4, 5, 5, 4)[index], 1, 1)]
    assert dict(saved(g, "SELECT code,score FROM mosh_scores")) == dict(zip(
        ("lilt", "glint", "glee", "hush"), ((17, 31, 30, 17), (23, 21, 22, 30),
                                            (13, 33, 13, 52), (20, 24, 21, 25))[index]))
    assert saved(g, "SELECT credits,survived FROM mosh_accounts") == [(360 if index == 2 else 36, 0)]
    note = saved(g, "SELECT notes FROM mosh_sheets")[0][0]
    assert all(x in note for x in ("River stone 0", "Comet 99", "they", "Blue skies", "360 cr" if index == 2 else "36 cr"))
    if index in (0, 3):
        assert saved(g, "SELECT shots FROM mosh_weapons ORDER BY weapon_id") == [(1,), (None,)]
        assert saved(g, "SELECT armour,ap,dr FROM mosh_defence") == [("Willow hoop", 4, 1)]
        lines = json.loads(saved(g, "SELECT lines FROM events WHERE kind='finish'")[0][0])
        equipment = [line["new"] for line in lines if line["key"] == "gear"]
        assert "Willow hoop" in equipment[0] and len(equipment) == 3
    elif index == 1:
        assert saved(g, "SELECT armour,ap FROM mosh_defence") == [("Moss wrap", 2)]
    else:
        assert not saved(g, "SELECT * FROM mosh_defence")
    await g.press(page, "Creation rolls")
    assert "Lilt" in str(g.line["messages"])
    if index == 0:
        await viewers(g, note)


async def viewers(g, note):
    """Class advice stays with the sheet even when the reader has no roll archive."""
    def check(changed=False):
        shown = str(g.line["messages"])
        assert "Guided Finish applied the original class adjustments once." in shown
        assert ("Class changed." in shown) == changed
        assert "Typed entry takes" not in shown

    n = saved(g, "SELECT character_id FROM characters")[0][0]
    copy = await g.cmd("sheet", sheet=n, name="Sprout")
    check()
    assert not copy.has("Creation rolls")
    await g.cmd("campaign create", name="Tin Harbor", who="third")
    await g.cmd("warden invite", player=SimpleNamespace(id=g.uid("hero"), bot=False), who="third")
    await g.cmd("campaign join", sheet=str(n))
    await g.cmd("warden sheet", sheet=n, who="third")
    check()
    assert "Blue skies" not in str(g.line["messages"]) and "Creation rolls" not in str(g.line["messages"])
    original = await g.cmd("sheet", sheet=n)
    check()
    form = await g.press(await g.press(original, "Edit"), "Details")
    changed = await g.fill(form, "Rowan", "Wind Dancer", note)
    check(True)
    assert changed.has("Creation rolls")
    await g.cmd("warden sheet", sheet=n, who="third")
    check(True)
    await g.cmd("sheet", sheet=n, name="Reed")
    check(True)
    assert saved(g, "SELECT DISTINCT score FROM mosh_scores WHERE code='glint'") == [(31,)]
    await g.cmd("sheet", sheet=saved(g, "SELECT character_id FROM characters WHERE name='Sprout'")[0][0])
    check()


async def jump(g, fresh):
    """Start from the command form, resume by number and jump without spending a roll."""
    menu = "Go to another step…"
    form = await g.cmd("sheet", guided=True)
    if fresh:
        await g.restart(form, "form", fields={"#0": "Bud"})
        return_form = await g.cmd("sheet", guided=True)
        first = await g.fill(return_form, "Bud")
    else:
        await g.fill(form, "Bud", who="peer")
        first = await g.fill(form, "Bud")
        await g.fill(form, "Bud")
        await g.restart(form, "form", fields={"#0": "Bud"})
    ((n,),) = saved(g, "SELECT character_id FROM characters")
    page = await g.cmd("sheet", sheet=n, guided=True)
    assert page.has("Roll Stats") and first.has("Roll Stats")
    if not fresh:
        await g.press(page, menu, who="peer", value="skills")
        early = await g.press(page, menu, value="skills")
        assert early.has("Roll Stats") and "Complete Stats first" in str(g.line["messages"])
        review = await g.press(page, menu, value="review")
        assert review.has("Edit Stats")
    restored = await g.restart(page, menu, value="review")
    assert restored.has("Roll Stats") and not saved(g, "SELECT * FROM events WHERE kind='creation'")


async def discard(g):
    """Resume by number, inspect an incomplete review and confirm abandonment."""
    start = await g.press(await g.cmd("sheet"), "Guided creation")
    page = await g.fill(start, "Moss")
    await g.press(page, "Roll Stats", feed=[5, 4, 3, 2])
    n = saved(g, "SELECT character_id FROM characters")[0][0]
    await g.cmd("sheet", sheet=n, name="Branch")
    assert saved(g, "SELECT method FROM characters JOIN mosh_origins USING(character_id) WHERE name='Branch'") == [("typed",)]
    page = await g.cmd("sheet", sheet=n)
    review = await g.press(page, "Review")
    assert review.get("Finish")[2].disabled and "Lilt 23" in str(g.line["messages"])
    await g.press(await g.press(review, "Delete"), "Confirm")
    assert not saved(g, "SELECT * FROM mosh_drafts") and not saved(g, "SELECT * FROM characters WHERE name='Ash'")


async def paused(g):
    """Removing creation data allows restoration or typed continuation with the same rolls."""
    start = await g.cmd("sheet", name="Juniper", guided=True)
    await g.press(start, "Roll Stats", feed=[5, 4, 3, 2])
    n = saved(g, "SELECT character_id FROM characters")[0][0]
    for i, op in enumerate(("old_content", "restore_content", "old_content", "restore_content")):
        g.game.prepare(g, [(op,)])
        g.setup.append([op])
        if op == "old_content":
            assert not (await g.cmd("sheet")).has("Guided creation")
        page = await g.cmd("sheet", sheet=n)
        if op == "old_content":
            assert "bot operator" in str(g.line["messages"])
            if i == 2:
                question = await g.press(page, "Switch to typed entry")
                assert question.has("Confirm") and "Permanently" in str(g.line["messages"])
                page = await g.press(question, "Cancel")
                assert saved(g, "SELECT manual FROM mosh_drafts") == [(0,)]
                question = await g.press(page, "Switch to typed entry")
                await g.press(question, "Confirm", who="peer")
                assert saved(g, "SELECT manual FROM mosh_drafts") == [(0,)]
                page = await g.press(question, "Confirm")
                assert page.has("Edit") and page.has("Creation rolls")
        elif i == 1:
            assert page.has("Roll Saves")
        else:
            assert page.has("Edit") and "Typed entry takes" in str(g.line["messages"])
            await g.press(page, "Creation rolls")
            assert "Lilt" in str(g.line["messages"]) and not g.line["dice"]


async def typed(g):
    """Legacy content refuses guidance. Ordinary entry can take a skill without a link."""
    for op in ("old_content", "restore_content"):
        g.game.prepare(g, [(op,)])
        g.setup.append([op])
        if op == "old_content":
            await g.cmd("sheet", name="Ash", guided=True)
            assert "typed entry only" in str(g.line["messages"]) and not saved(g, "SELECT * FROM characters WHERE name='Ash'")
    prompt = await typed_prompt(g)
    assert "Cloud Pleating" in str(g.line["messages"])
    await g.restart(prompt, "Confirm")
    assert saved(g, "SELECT code FROM mosh_skills") == [("tea_dowsing",)]
    assert "Cloud Pleating" in str(g.line["messages"])


async def typed_card(g):
    page = await g.cmd("sheet", name="Ink")
    choices = await g.press(await g.press(page, "Skills"), "Choose skill")
    return await g.option(choices, g.r.MENU, 2)


async def typed_prompt(g):
    return await g.press(await typed_card(g), "Take")


async def learned_card(g):
    await g.press(await typed_prompt(g), "Confirm")
    n, = g.db.execute("SELECT character_id FROM characters WHERE name='Ink'").fetchone()
    section = await g.press(await g.cmd("sheet", sheet=n), "Skills")
    choices = await g.press(section, "Choose skill")
    await g.press(await g.option(choices, g.r.MENU, 0), "Take")
    from engine.table import exceptions_log
    assert not exceptions_log.latest(g.db, n)
    section = await g.press(await g.cmd("sheet", sheet=n), "Skills")
    return await g.option(section, g.r.MENU, 1)


async def removal_prompt(g):
    prompt = await g.press(await learned_card(g), "Remove")
    assert "Cloud Pleating" in str(g.line["messages"]) and prompt.has("Confirm")
    return prompt


async def picks(g):
    page = await g.cmd("sheet", name="Mist", guided=True)
    page = await g.press(page, "Roll Stats", feed=[1, 2, 3, 4])
    page = await g.press(page, "Roll Saves", feed=[2, 3, 4, 5])
    page = await g.pick(page, "Wind Dancer")
    page = await g.press(page, "Roll Health", feed=[7])
    return await g.press(page, "Cloud Pleating +7")


async def skill_prompt(g):
    return await g.press(await picks(g), "Frost Painting +10")


async def loaded(g):
    page = await g.press(await skill_prompt(g), "Confirm")
    page = await g.press(page, "Roll loadout", feed=[10, 100, 99])
    page = await g.press(page, "Roll Credits", feed=[4, 5])
    review = await g.fill(await g.press(page, "Name and details"), "Mist", "", "Fog")
    return await g.press(review, "Edit Class")


async def reset_prompt(g):
    return await g.press(await loaded(g), "Change class and reset skills")


async def replacement(g):
    prompt = await reset_prompt(g)
    assert all(word in str(g.line["messages"]) for word in ("Willow hoop", "Frost Painting", "Cloud Pleating"))
    assert prompt.get("Confirm")[2].style.name == "danger"
    choose = await g.restart(prompt, "Confirm")
    page = await g.pick(choose, "Pond Singer")
    if page.has("Edit Skills"):
        page = await g.press(page, "Edit Skills")
    page = await g.press(await g.press(page, "Ruby"), "Tea Dowsing +10")
    if page.has("Edit Kit"):
        page = await g.press(page, "Edit Kit")
    return page


async def replaced(g):
    return await g.press(await replacement(g), "Roll loadout", feed=[9])


async def class_change(g):
    review = await replaced(g)
    assert len(g.line["dice"]) == 1
    await g.press(review, "Finish")
    assert saved(g, "SELECT armour FROM mosh_defence") == [("Moss wrap",)]
    assert saved(g, "SELECT credits FROM mosh_accounts") == [(36,)]
    assert "River stone 0" in saved(g, "SELECT notes FROM mosh_sheets")[0][0]


async def exceptional(g):
    page = await g.restart(await skill_prompt(g), "Confirm")
    page = await g.press(page, "Skip loadout", feed=[100, 99])
    page = await g.press(page, "Roll Credits", feed=[4, 5])
    review = await g.fill(await g.press(page, "Name and details"), "Mist", "", "")
    await g.press(review, "Finish")
    assert "Outside the book" in str(g.line["messages"]) and "Puddle Sketching" in str(g.line["messages"])


async def paused_version(g):
    page = await g.cmd("sheet", name="Fern", guided=True)
    await g.press(page, "Roll Stats", feed=[5, 4, 3, 2])
    g.game.prepare(g, [("new_version",)])
    g.setup.append(["new_version"])
    return await g.cmd("sheet", sheet=saved(g, "SELECT character_id FROM characters")[0][0])


async def paused_prompt(g):
    return await g.press(await paused_version(g), "Start guided again")


async def restart_guided(g):
    page = await g.restart(await paused_prompt(g), "Confirm")
    assert page.has("Roll Stats") and saved(g, "SELECT name FROM characters") == [("Fern",)]
    assert saved(g, "SELECT count(*) FROM events WHERE kind='creation'") == [(2,)]


async def editor(g):
    return await g.press(await g.cmd("sheet", name="Mist"), "Edit")


async def incomplete(g):
    page = await g.cmd("sheet", name="Mist")
    for form, values in (("Stats", ("0", "99")), ("Saves", ("15", "27")),
                         ("Health and Wounds", ("11", "14", "0", "3"))):
        page = await g.fill(await g.press(await g.press(page, "Edit"), form), *values)
    return page


async def missing(g):
    return await g.press(await incomplete(g), "Finish")


async def blank(g):
    page = await g.restart(await missing(g), "Confirm")
    assert page.has("Edit")
    from cases._warnings import rename
    await rename(g, page, 1)
    await g.cmd("panic", feed=[6, 6])
    assert g.line["dice"]


async def unusual(g):
    page = await g.cmd("sheet", name="Bud")
    return await g.fill(await g.press(await g.press(page, "Edit"), "Stats"), "-2", "101")


async def pdf_warning(g):
    from cases.mosh_sheet_forms import install, file, blank
    install(g, "character")
    return await g.cmd("pdf import", file=file(g, blank("character", {"Alias": "Hill", "Lilt": "103"})))


async def flagged(g):
    from cases.mosh_table import cast
    n = await cast(g)
    page = await g.cmd("sheet", sheet=n)
    prompt = await g.fill(await g.press(await g.press(page, "Edit"), "Details"), "Elm", "Navigator", "")
    await g.restart(prompt, "Confirm")
    return await g.cmd("warden sheet", sheet=n, who="third")


async def custom(g):
    page = await flagged(g)
    assert "Navigator" in str(g.line["messages"])
    from cases._warnings import copied
    source = saved(g, "SELECT character_id FROM characters")[0][0]
    clone = await copied(g, source)
    await g.press(page, "Mark exception reviewed", who="third")
    from engine.table.exceptions_log import latest
    assert latest(g.db, clone)
    assert "Outside the book" not in str(g.line["messages"])
    await g.cmd("test", sheet=source, subject="Glee", feed=[17])
    assert "not installed" in str(g.line["messages"]), g.line["messages"]
    assert g.line["dice"]
    await g.cmd("panic", sheet=source, feed=[6, 6])
    assert "not installed" in str(g.line["messages"])
    assert g.line["dice"]


async def same_class(g):
    choose = await g.restart(await reset_prompt(g), "Confirm")
    page = await g.pick(choose, "Wind Dancer")
    a = json.loads(saved(g, "SELECT answers FROM mosh_drafts")[0][0])
    assert a["loadout"] == 0 and a["kit"] == "kit" and not g.line["dice"]
    from engine.table.exceptions_log import latest
    assert not latest(g.db, saved(g, "SELECT character_id FROM characters")[0][0])
    if page.has("Edit Skills"):
        page = await g.press(page, "Edit Skills")
    page = await g.press(await g.press(page, "Cloud Pleating +7"), "Tea Dowsing +10")
    assert not page.has("Roll loadout") and not g.line["dice"]


async def pdf_skill(g):
    from cases.mosh_sheet_forms import install, file, blank
    install(g, "character")
    g.game.prepare(g, [("prerequisite_form",)])
    g.setup.append(["prerequisite_form"])
    data = {"Alias": "Bay", "Trade": "Navigator", "Kite_Bells": True, "Lilt": "+42", "Hush": "−2"}
    prompt = await g.cmd("pdf import", file=file(g, blank("character", data)))
    assert all(v in str(g.line["messages"]) for v in ("Cloud Pleating", "Navigator", "-2"))
    await g.restart(prompt, "Confirm")
    assert dict(saved(g, "SELECT code,score FROM mosh_scores")) == {"lilt": 42, "hush": -2}
    assert saved(g, "SELECT career FROM mosh_sheets") == [("Navigator",)]
    assert saved(g, "SELECT code FROM mosh_skills") == [("tea_dowsing",)]
    assert len(json.loads(saved(g, "SELECT lines FROM events WHERE kind='outside'")[0][0])) == 3
