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
        choose = await g.press(back, "Change class and reset skills")
        review = await g.pick(choose, "Pond Singer")
        assert "Health 14/14" in str(g.line["messages"]) and not g.line["dice"]
        page = await g.press(review, "Edit Skills")
    if index == 0:
        page = await g.press(page, "Cloud Pleating +7")
        assert page.get("Frost Painting +10")[2].disabled and "Puddle Sketching" in str(g.line["messages"])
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
        assert page.get("Frost Painting +10")[2].disabled and "Puddle Sketching" in str(g.line["messages"])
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
    assert not saved(g, "SELECT 1 FROM characters WHERE name='Branch'")
    page = await g.cmd("sheet", sheet=n)
    review = await g.press(page, "Review")
    assert review.get("Finish")[2].disabled and "Lilt 23" in str(g.line["messages"])
    await g.press(await g.press(review, "Delete"), "Confirm")
    assert not saved(g, "SELECT * FROM mosh_drafts") and not saved(g, "SELECT * FROM characters")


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
                assert question.has("Confirm switch") and "Permanently" in str(g.line["messages"])
                page = await g.press(question, "Back")
                assert saved(g, "SELECT manual FROM mosh_drafts") == [(0,)]
                question = await g.press(await g.press(page, "Review"), "Switch to typed entry")
                await g.press(question, "Confirm switch", who="peer")
                assert saved(g, "SELECT manual FROM mosh_drafts") == [(0,)]
                page = await g.press(question, "Confirm switch")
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
            assert "typed entry only" in str(g.line["messages"]) and not saved(g, "SELECT * FROM characters")
    page = await g.cmd("sheet", name="Ink")
    choices = await g.press(await g.press(page, "Skills"), "Choose skill")
    card = await g.option(choices, g.r.MENU, 2)
    assert "Cloud Pleating" in str(g.line["messages"])
    await g.press(card, "Take")
    assert saved(g, "SELECT code FROM mosh_skills") == [("tea_dowsing",)]
    assert "Cloud Pleating" in str(g.line["messages"])
