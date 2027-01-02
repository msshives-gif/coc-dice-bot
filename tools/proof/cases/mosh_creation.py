"""Guided sheets on an invented installation, including the plain entry fallback."""
import json
from types import SimpleNamespace

from cases._mosh_ways import challenge, events, unchanged, used


def register(add):
    for i, label in enumerate(("lantern", "pond", "rain", "wind")):
        add(label, guided, i)
    for fresh in (False, True):
        add(f"jump.{int(fresh)}", jump, fresh)
    add("discard", discard)
    add("paused", paused)
    add("typed", typed)
    from cases._warnings import attempts, box_copies, old_boxes
    add("copies", box_copies, editor, "Stats and Saves", "Lilt: 42", "Glint: 32", "Lilt: -2")
    add("old_boxes", old_boxes, editor, (("stats", "Stats and Saves"), ("saves", "Stats and Saves")))
    attempts(add, "retry", retry, "Edit again")
    for fresh in (False, True):
        add(f"corrected.{int(fresh)}", corrected, fresh)
    for case in (same_class, pdf_skill, exceptional, class_change, blank, restart_guided, custom):
        add(case.__name__, case)
    attempts(add, "pause", paused_version, "Start guided again", "Switch to typed entry")
    attempts(add, "replace", replacement, "Roll loadout", feed=(9,))
    attempts(add, "review", replaced, "Finish")
    attempts(add, "draft", incomplete, "Finish")
    attempts(add, "editor", campaign_editor, "Stats and Saves")
    attempts(add, "editor", editor, "Details")
    attempts(add, "numbers", campaign_editor, "Stats and Saves", values=("Lilt: -2\nGlint: 101\nGlee: -2\nHush: 101",))
    attempts(add, "text", editor, "Details", values=("Mist", "Navigator", ""))
    attempts(add, "picks", warned, "Take")
    attempts(add, "partial", picks, "Take")
    attempts(add, "master", master, "Take")
    async def master_review(g):
        return await g.press(await master(g), "Review")

    attempts(add, "links", master, "Back", "Review")
    attempts(add, "links", master_review, "Delete")
    attempts(add, "advance", complete, "~Next")
    add("mixed", mixed)
    add("master_gap", master_gap)
    add("old_route", old_route)
    add("old_presses", old_presses)
    for tier in ("Silver", "Ruby", "Opal", "Go to another step…"):
        for fresh in (False, True):
            add(f"menu.{tier.split()[0]}.{int(fresh)}", menu_attempt, tier, fresh)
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
        back = await g.press(await g.press(page, "Review"), "~Edit Class")
        choose = await g.press(await g.press(back, "Change class and reset skills"), "Confirm")
        review = await g.pick(choose, "Pond Singer")
        if not review.has("~Edit Skills"):
            review = await g.press(review, "Review")
        assert "Health 14/14" in str(g.line["messages"]) and not g.line["dice"]
        page = await g.press(review, "~Edit Skills")
    if index == 0:
        page = await g.option(page, "Opal")
        assert "Tea Dowsing" in str(g.line["messages"])
        page = await g.option(page, "Silver", (0, 1))
        page = await g.option(page, "Ruby", 0)
    elif index == 1:
        page = await g.option(page, "Ruby", 0)
    elif index == 2:
        page = await g.option(page, "Silver", (0, 1))
    else:
        page = await g.option(page, "Silver", 0)
        page = await g.option(page, "Ruby", 1)
        prior = page.get("Silver")[2].custom_id
        page = await g.option(page, "Silver", (0, 1))
        assert "At most 1" in str(g.line["messages"]) and page.get("Silver")[2].custom_id != prior
        assert [o.default for o in page.get("Silver")[2].options][:2] == [True, False]
        assert page.get("Ruby")[2].options[1].default
        assert "Puddle Sketching" in str(g.line["messages"])
        page = await g.option(page, "Silver", 2)
    page = await g.press(page, "Take")
    assert page.get("Take")[2].disabled
    if index == 3:
        other = await g.option(page, "Silver", 1)
    if index in (1, 3):
        page = await g.cmd("sheet", sheet=saved(g, "SELECT character_id FROM characters")[0][0])
    else:
        page = await g.press(page, "~Next")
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
    if index == 3:
        current = await g.press(other, "Take")
        assert current.has("Edit") and "draft changed. These ticks weren't saved" in str(g.line["messages"])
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
        await challenge(g, lambda who: g.fill(form, "Bud", who=who), "hero")
        first = await g.fill(form, "Bud")
        count = events(g)
        await g.fill(form, "Bud")
        unchanged(g, count)
        await g.restart(form, "form", fields={"#0": "Bud"})
        unchanged(g, count)
    ((n,),) = saved(g, "SELECT character_id FROM characters")
    page = await g.cmd("sheet", sheet=n, guided=True)
    assert page.has("Roll Stats") and first.has("Roll Stats")
    if not fresh:
        await challenge(g, lambda who: g.press(page, menu, who=who, value="skills"), "hero")
        early = await g.press(page, menu, value="skills")
        assert early.has("Roll Stats") and "Complete Stats first" in str(g.line["messages"])
        count = events(g)
        review = await g.press(page, menu, value="review")
        unchanged(g, count)
        assert review.has("~Edit Stats")
    restored = await g.restart(page, menu, value="review")
    if not fresh:
        unchanged(g, count)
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
    await g.restart(await g.press(review, "Delete"), "Cancel", components=True)
    assert saved(g, "SELECT * FROM mosh_drafts") and "Cancelled." in str(g.line["messages"]), g.line["messages"]
    review = await g.press(await g.cmd("sheet", sheet=n), "Review")
    await g.restart(await g.press(review, "Delete"), "Confirm", components=True)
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


async def skills(g, lantern=False):
    page = await g.cmd("sheet", name="Mist", guided=True)
    page = await g.press(page, "Roll Stats", feed=[1, 2, 3, 4])
    page = await g.press(page, "Roll Saves", feed=[2, 3, 4, 5])
    page = await g.pick(page, "Lantern Tender" if lantern else "Wind Dancer")
    if lantern:
        page = await g.press(page, "Glint +3")
    return await g.press(page, "Roll Health", feed=[7])


async def picks(g):
    return await g.option(await skills(g), "Silver", 0)


async def warned(g):
    return await g.option(await picks(g), "Ruby", 1)


async def skill_prompt(g):
    return await g.press(await warned(g), "Take")


async def master(g):
    page = await g.option(await skills(g, True), "Opal")
    assert page.get("Opal")[2].options[0].description == "Tea Dowsing"
    assert "Check with the Warden" in str(g.line["messages"])
    return page


async def complete(g):
    page = await g.option(await picks(g), "Ruby")
    return await g.press(page, "Take")


async def mixed(g):
    page = await g.cmd("sheet", name="Reef", guided=True)
    page = await g.press(page, "Roll Stats", feed=[1, 2, 3, 4])
    page = await g.press(page, "Roll Saves", feed=[2, 3, 4, 5])
    page = await g.pick(page, "Pond Singer")
    page = await g.press(page, "Roll Health", feed=[7])
    page = await g.option(await g.option(page, "Silver"), "Ruby")
    page = await g.press(page, "Take")
    assert page.get("~Next")[2].disabled and "1 Ruby or 2 Silver" in str(g.line["messages"])
    page = await g.press(await g.option(page, "Silver", ()), "Take")
    assert not page.get("~Next")[2].disabled


async def master_gap(g):
    from engine.table.exceptions_log import latest
    page = await master(g)
    n = saved(g, "SELECT character_id FROM characters")[0][0]
    before = saved(g, "SELECT count(*) FROM events")[0][0]
    page = await g.press(await g.press(page, "Take"), "Cancel")
    assert page.get("Opal")[2].options[0].default and not page.get("Take")[2].disabled
    assert "Check with the Warden" in str(g.line["messages"])
    page = await g.press(await g.press(page, "Take"), "Confirm")
    assert page.get("~Next")[2].disabled and "Tea Dowsing" in latest(g.db, n)[1]
    assert saved(g, "SELECT count(*) FROM events") == [(before + 1,)]
    page = await g.option(await g.option(page, "Ruby"), "Silver", (0, 1))
    page = await g.press(page, "Take")
    assert not latest(g.db, n) and not page.get("~Next")[2].disabled


async def menu_attempt(g, tier, fresh):
    page = await skills(g, True)
    if not fresh:
        count = await used(g, lambda who: g.option(page, tier, who=who), "hero")
    await g.restart(page, tier, value=page.get(tier)[2].options[0].value)
    if not fresh:
        unchanged(g, count)
    assert "Screen reopened" in str(g.line["messages"]) and "Unsaved ticks" not in str(g.line["messages"])


async def old_presses(g):
    page = await skills(g)
    await g.restart()
    for key in ("pick", "undo", "path", "paths"):
        restored = await g.dead(page, "Review", "hero", True, legacy=key)
        assert restored.has("Silver") and "Screen reopened" in str(g.line["messages"])


async def old_route(g):
    await skills(g, True)
    g.game.prepare(g, [("old_route",)])
    g.setup.append(["old_route"])
    page = await g.cmd("sheet", sheet=saved(g, "SELECT character_id FROM characters")[0][0])
    assert page.get("~Next")[2].disabled
    for tier in ("Silver", "Ruby", "Opal"):
        assert page.get(tier)[2].options[0].default
    page = await g.press(await g.option(page, "Silver", (0, 1)), "Take")
    assert not page.get("~Next")[2].disabled


async def loaded(g):
    page = await g.press(await skill_prompt(g), "Confirm")
    page = await g.press(await g.press(page, "~Next"), "Roll loadout", feed=[10, 100, 99])
    page = await g.press(page, "Roll Credits", feed=[4, 5])
    review = await g.fill(await g.press(page, "Name and details"), "Mist", "", "Fog")
    return await g.press(review, "~Edit Class")


async def reset_prompt(g):
    return await g.press(await loaded(g), "Change class and reset skills")


async def replacement(g):
    prompt = await reset_prompt(g)
    assert "Check with the Warden" not in str(g.line["messages"]) and "path" not in str(g.line["messages"])
    assert all(word in str(g.line["messages"]) for word in ("Willow hoop", "Frost Painting", "Cloud Pleating"))
    assert prompt.get("Confirm")[2].style.name == "danger"
    choose = await g.restart(prompt, "Confirm")
    page = await g.pick(choose, "Pond Singer")
    if page.has("~Edit Skills"):
        page = await g.press(page, "~Edit Skills")
    page = await g.press(await g.option(page, "Ruby", 0), "Take")
    page = await g.press(await g.press(page, "Review"), "~Edit Starting gear")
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
    review = await g.press(page, "Review")
    assert "Puddle Sketching" in str(g.line["messages"])
    page = await g.cmd("sheet", sheet=saved(g, "SELECT character_id FROM characters")[0][0])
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


async def campaign_editor(g):
    from cases.mosh_table import cast
    n = await cast(g, mate=True)
    assert g.campaign_here()
    return await g.press(await g.cmd("sheet", sheet=n), "Edit")


BAD_SCORES = "Lilt: 1\nHush: ?\nGlee: 100000000\nGlint: -100000000"


async def retry(g):
    from cases._warnings import box_retry
    return await box_retry(g, campaign_editor, "Stats and Saves", BAD_SCORES, allowed="-99999999 to 99999999")


async def corrected(g, fresh):
    """The reopened draft belongs to the original player and can save only once."""
    from cases.mosh_table import number
    form = await g.press(await retry(g), "Edit again")
    assert form.form()[0].box.input.default == BAD_SCORES
    text = "Lilt: 41"
    count = events(g)
    if not fresh:
        count = await used(g, lambda who: g.fill(form, text, who=who), "hero")
    await g.restart(form, "form", fields={"#0": text})
    unchanged(g, count)
    score, = g.db.execute("SELECT score FROM mosh_scores WHERE character_id=? AND code='lilt'", (number(g),)).fetchone()
    assert score == (42 if fresh else 41)


async def incomplete(g):
    page = await g.cmd("sheet", name="Mist")
    for form, values in (("Stats and Saves", ("Lilt: 0\nGlint: 99\nGlee: 15\nHush: 27",)),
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
    return await g.fill(await g.press(await g.press(page, "Edit"), "Stats and Saves"), "Lilt: -2\nGlint: 101")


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
    if page.has("~Edit Skills"):
        page = await g.press(page, "~Edit Skills")
    page = await g.press(await g.option(await g.option(page, "Silver"), "Ruby"), "Take")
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
