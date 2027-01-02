"""Progress on the first step and its restored edition."""
import json

from cases._step_colours import buttons, focus, revisit


async def walk(g, restart):
    page = await g.cmd("sheet", name="Leaf", guided=True)
    focus(page, "Roll Stats")
    saves = await g.press(page, "Roll Stats", feed=[1, 2, 3, 4])
    focus(saves, "Roll Saves")
    page = await g.press(saves, "Back")
    focus(page, "Next")
    if restart:
        page = await g.restart(page, "~Next")
        focus(page, "Next")
    focus(await g.press(page, "~Next"), 'Roll Saves')


def register(add):
    add("live", walk, False)
    add("restored", walk, True)
    add("all", whole)


async def whole(g):
    page = buttons(await g.cmd("sheet", name="Bud", guided=True), "Roll Stats", key="stats")
    page = buttons(await g.press(page, "Roll Stats", feed=[1, 2, 3, 4]), "Roll Saves", key="saves")
    page = buttons(await g.restart(page, "Roll Saves"), "Roll Saves", key="saves")
    page = buttons(await g.press(page, "Roll Saves", feed=[2, 3, 4, 5]), key="class")
    page = buttons(await g.pick(page, "Lantern Tender"))
    page = buttons(await g.press(page, "Glint +3"), "Roll Health", key="health")
    page = buttons(await g.press(page, "Roll Health", feed=[7]), key="skills")
    for name, index in (("Opal", 0), ("Silver", (0, 1)), ("Ruby", 0)):
        page = buttons(await g.option(page, name, index))
    page = buttons(await g.press(page, "Take"), "Next")
    page = buttons(await g.press(page, "~Next"), key="kit")
    page = buttons(await g.press(page, "Roll loadout", feed=[10, 100, 99]), "Roll Credits", key="credits")
    page = buttons(await g.press(page, "Roll Credits", feed=[4, 5]), "Name and details", key="identity")
    page = buttons(await g.restart(page, "Name and details"), "Name and details", key="identity")
    review = await g.fill(await g.press(page, "Name and details"), "Rowan", "they", "Blue skies")
    draft = json.loads(g.db.execute("SELECT answers FROM mosh_drafts").fetchone()[0])
    assert (draft["name"], draft["pronouns"], draft["notes"]) == ("Rowan", "they", "Blue skies")
    buttons(review, terminal=True)
    await revisit(g, review, ("stats", "saves", "class", "health", "skills", "kit", "credits", "identity"))
