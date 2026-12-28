"""The same roll controls on the channel post and on the private copies that name each side."""
from functools import partial

from cases.im_card_rolls import GM, attack, ready, table
from cases.im_conditions import LIMIT, slippery
from cases.im_controls import five, five_forms
from cases.im_influence import grid
from cases.im_npc import card, checked
from cases.im_superiority import gm, patron_prompt
from cases.im_tests import ADD


async def paid_prompt(g):
    if g.has("characters", name="Thread"):
        thread = g.number("Thread")
        weapon = g.last("im_weapons", "weapon_id", character_id=thread)
        post = await attack(g, thread, weapon, g.number("Ray"), 5, 2, 4, 6, 1, 1)
    else:
        post = await slippery(g)
    return await g.press(await g.press(post, ADD), LIMIT)


async def question(g, source, key):
    if source == "limit":
        reach = paid_prompt
    else:
        await grid(g)
        await gm(g, "set", 2)
        await gm(g, "fight")
        reach = partial(patron_prompt, reveal=source == "channel")
    await five(g, reach, key)
    number = g.last("tests", "test_id")
    initial = 2 if source == "limit" else 1
    assert g.last("test_versions", "version", test_id=number) == initial + (key == "Confirm")


async def bonus(g, amount, private):
    hero = await table(g)
    await gm(g, "set", amount)
    await gm(g, "fight")

    async def reach(g):
        post = await g.cmd("test", sheet=hero, subject="Spark", feed=(8, 6))
        return await g.cmd("rolls", number=g.last("tests", "test_id")) if private else post

    await five(g, reach, f"Use Superiority · +{amount} SL")
    assert g.shows(f"Superiority +{amount} SL")


async def profile(g):
    await g.cmd("combatant new", name="Lark", wounds=42, role="Pawn", who=GM)
    n = g.number("Lark")

    async def reach(g):
        return await g.cmd("combatant profile", card=n, who=GM)

    await five_forms(g, reach, ("Sp 71",), owner=GM)
    assert g.has("im_card_scores", character_id=n, subject="stat:Sp", score=71)
    await g.fill(await reach(g), "Sp 72", who=GM)
    assert g.has("im_card_scores", character_id=n, subject="stat:Sp", score=72)


async def defence(g, key, private):
    if key == "Oppose: Paddle":
        source, blade, _ = await card(g)
        target, _, _ = await card(g, "Wren")
        attacker, defender = GM, GM
    else:
        source, blade, target, cane = await ready(g)
        attacker, defender = "hero", GM
        if key == "Oppose: Mittens":
            await g.cmd("combatant weapon", card=target, entry="mittens", score=40, who=GM)
        if key in ("Dodge", "Oppose: Brolly"):
            source, blade, target = target, cane, source
            attacker, defender = GM, "hero"

    async def reach(g):
        post = await attack(g, source, blade, target, 2, 3, 4, 5, 1, 1, who=attacker)
        if private:
            return await g.cmd("rolls", number=g.last("tests", "test_id"), who=defender)
        return post

    await five(g, reach, key, owner=defender, feed=(2, 8))
    assert g.has("contests", contest_id=g.last("contests", "contest_id"), state="answered")


async def result(g, name, action):
    cards = name != "Rill"
    if cards:
        source, blade, _ = await card(g)
        target, _, _ = await card(g, "Wren")
    else:
        source, blade, target, _ = await ready(g)

    async def reach(g):
        if cards:
            opening, defence = ((2, 3), (2, 8)) if action.startswith("Close") else ((2, 8), (3, 3))
            post = await attack(g, source, blade, target, *opening, 4, 5, 1, 1, who=GM)
            answer = await g.press(post, "Oppose: Paddle", who=GM, feed=defence)
        else:
            post = await attack(g, source, blade, target, 2, 3, 4, 5, 1, 1)
            answer = await g.press(post, "Oppose: Fan", who=GM, feed=(5, 5))
        return answer.private()

    await five(g, reach, f"{name} · {action}", owner=GM)


def register(add):
    for source in ("limit", "channel", "private"):
        for key in ("Confirm", "Cancel"):
            add(f"{source}.{key}", question, source, key)
    for place in ("channel", "private"):
        for amount in range(1, 6):
            add(f"bonus.{place}.{amount}", bonus, amount, place == "private")
    add("profile", profile)
    for place, weapons in (("channel", ("Cane", "Mittens", "Paddle")),
                           ("private", ("Brolly", "Cane", "Fan", "Paddle", "Dodge"))):
        for weapon in weapons:
            key = "Dodge" if weapon == "Dodge" else "Oppose: " + weapon
            add(f"defence.{place}.{weapon}", defence, key, place == "private")
    for name in ("Wren", "Lark", "Rill"):
        suffix = "" if name == "Wren" else " the blow back"
        actions = {"Apply": "Apply" + suffix, "Decline": "Decline" + suffix}
        if name != "Rill":
            actions["Set"] = "Set added SL"
        if name == "Wren":
            actions["Close"] = "Close: settled by hand"
        for short, action in actions.items():
            play = partial(result, name=name, action=action)
            add(f"result.{name}.{short}", partial(checked, play=play))
