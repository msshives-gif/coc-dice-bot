"""Progress on the first step and its restored edition."""
from cases._step_colours import buttons, focus, revisit
from cases.eote_guidance import BACK, raise_root
from cases.eote_table import scalar


async def walk(g, restart):
    page = await g.cmd("sheet", name="Leaf", guided=True)
    focus(page, "Roll d100")
    page = await g.option(page, "Party size", 0)
    focus(page, "Roll d100")
    page = await g.option(page, "Choose type", 0)
    focus(page, "Next")
    if restart:
        page = await g.restart(page, "~Next")
        focus(page, "Next")
    extra = await g.press(page, "~Next")
    assert extra.has("Next: Species") and not extra.has("Delete")
    focus(extra)


def register(add):
    add("live", walk, False)
    add("restored", walk, True)
    add("all", whole)
    add("split", split)
    add("resave", resave)


async def foundation(g, split):
    page = buttons(await g.cmd("sheet", name="Leaf", guided=True), "Roll d100")
    page = buttons(await g.option(page, "Party size", 0), "Roll d100")
    page = buttons(await g.option(page, "Choose type", 0), "Next")
    page = buttons(await g.press(page, "~Next"), key="extras")
    page = buttons(await g.press(page, "Spark"), "Next")
    page = buttons(await g.press(page, "Nest"), "Next")
    for menu, index in (("Species", 1 if split else 2), ("Career", 0), ("Specialisation", 0)):
        page = buttons(await g.press(page, "~Next"))
        page = buttons(await g.option(page, menu, index), "Next")
    groups = (("basic", ("Career",)), ("bonus", ("Bonus",)), ("outside_pick", ("Species",))) if split else (
        ("ranks", ("Career", "Bonus")),)
    for key, menus in groups:
        page = buttons(await g.press(page, "~Next"), key=key)
        for name in menus:
            page = buttons(await g.option(page, name, tuple(range(page.get(name)[2].max_values))))
        controls = [b.label for b in page.get("Take")[0].children if hasattr(b, "label")]
        assert controls.index("Take") < controls.index("Back")
        page = buttons(await g.press(page, "Take"), "Next")
    page = buttons(await g.press(page, "~Next"), key="apply")
    assert page.get("Apply")[2].style.value == 3
    order = ("obligation", "extras", "species", "career", "spec", *(k for k, _ in groups), "apply")
    review = await revisit(g, page, order, pending=("apply",))
    return await g.press(review, "Go to another step…", value="apply")


async def saved_thresholds(g):
    page = buttons(await foundation(g, False))
    page = buttons(await g.press(await g.press(page, "Apply"), "Confirm"), "Next", key="xp_step")
    assert "Step 8 of 11" in str(g.line["messages"])
    page = buttons(await g.press(page, "~Next"), key="thresholds")
    return buttons(await g.press(page, "Save thresholds"), "Next")


async def resave(g):
    page = await saved_thresholds(g)
    xp = await g.press(page, "Back")
    xp = await g.press(await raise_root(g, xp), BACK)
    assert scalar(g, "SELECT score FROM eote_scores WHERE code='root'") == 3
    page = buttons(await g.press(xp, "~Next"), key="thresholds")
    page = buttons(await g.restart(page, "Save thresholds"), key="thresholds")
    assert scalar(g, "SELECT wound_threshold FROM eote_sheets") == 11
    assert page.get("Save thresholds")[2].style.value == 3
    page = buttons(await g.press(page, "Save thresholds"), "Next", key="thresholds")
    assert scalar(g, "SELECT wound_threshold FROM eote_sheets") == 12
    assert page.get("Save thresholds")[2].disabled
    buttons(await g.restart(page, "~Next"), "Next", key="thresholds")


async def whole(g):
    page = await saved_thresholds(g)
    page = buttons(await g.press(page, "~Next"), "Roll Motivation", key="motivation")
    page = buttons(await g.press(page, "Roll Motivation", feed=[2, 14]), "Next")
    page = buttons(await g.press(page, "~Next"), "Name and details", key="shopping")
    page = buttons(await g.fill(await g.press(page, "Name and details"), "Lake", "Tea"), "Next")
    await revisit(g, page, ("apply", "xp_step", "thresholds", "motivation", "shopping"))


async def split(g):
    await foundation(g, True)
