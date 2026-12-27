"""The second game's menus picked again as a live client picks them (driver: live_press), after the screen was drawn
again: each draw must publish the menu with an ID the post has not shown (cases/gateway_menus.py unseen). A press on
a copy drawn before that part existed (LEGACY "unsuffixed") still does what it did."""
from cases.gateway_menus import entry, posted, unseen
from cases.im_campaign import panel
from cases.im_patron import GM, start

STEP = "Choose a step"
REQUESTS = "Review a request"


async def patron_step(g):
    """The public patron board's step menu: Faction, Duty, Faction again (apps/im_bot/patrons.py Board); then a press
    on a copy without the new part, after a restart."""
    await start(g, ("hero", "Amber"), ("peer", "Birch"))
    post = await g.press(await g.cmd("patron", action="create"), "Faction", value="Lantern Guild")
    seen = {posted(g, post, STEP)}
    for step in ("faction", "duty", "faction"):
        post = await g.live_press(post, STEP, entry(post, STEP, step))
        unseen(g, post, STEP, seen, "patron step menu")
    await g.restart()
    await g.dead(post, STEP, "hero", True, value="duty", legacy="unsuffixed")


async def requests_again(g):
    """The GM's join requests: a request opened, Back, the same request again (apps/im_bot/campaigns.py _panel);
    then a press on a copy without the new part, after a restart."""
    shown = await panel(g)
    hero = str(g.uid("hero"))
    index = entry(shown, REQUESTS, hero)
    seen = {posted(g, shown, REQUESTS)}
    for _ in range(2):
        review = await g.live_press(shown, REQUESTS, index, GM)
        shown = await g.live_press(review, "Back", None, GM)
        unseen(g, shown, REQUESTS, seen, "requests menu")
    await g.live_press(shown, REQUESTS, index, GM)
    await g.restart()
    await g.dead(shown, REQUESTS, GM, True, value=hero, legacy="unsuffixed")


def register(add):
    add("patron-step", patron_step)
    add("requests-again", requests_again)
