"""Recover a public post through the player's private copy and old buttons."""
import re


async def spend(g, menu):
    post = await g.check("Spot Hidden", 75)
    footer = g.line["messages"][0]["embeds"][0]["footer"]["text"]
    number = int(re.search(r"#(\d+)", footer)[1])
    if menu:
        await g.press(post, "luck_button")
    await g.restart()
    if not menu:
        await g.dead(post, "luck_button", "peer", True)
        await g.dead(post, "luck_button", "hero", True)
    copy = await g.cmd("rolls", roll=number)
    if not copy.has("option_buttons.0"):
        copy = await g.press(copy, "luck_button")
    await g.press(copy, "option_buttons.0")
    await g.cmd("rolls", roll=number)


async def correction(g):
    await g.check("Spot Hidden", 75)
    number = int(re.search(r"#(\d+)", g.line["messages"][0]["embeds"][0]["footer"]["text"])[1])
    plain = await g.cmd("rolls", roll=number)     # plain controls, no roll footer
    await g.restart()
    await g.dead(plain, "luck_button", "hero", True, legacy="roll")


async def private_push(g):
    await g.check("Spot Hidden", 75)
    copy = await g.detail("hero", 1)
    await g.r.push(g, copy, 18)


async def replaced(g):
    g.talent("power_lifter")
    post = await g.check("STR", 99)
    await g.press(post, "apply_buttons.0", feed=(7,))
    await g.r.buy(g, await g.detail("hero", 2))


async def tick_luck(g):
    post = await g.check("Spot Hidden", 20, also="Psychology", need=g.r.play.choice("both"))
    updated = await g.press(post, "tick_button")
    await g.r.buy(g, updated)


def register(add):
    add("push.copy", private_push)
    add("replacement", replaced)
    add("tick.luck", tick_luck, std=True)
    for zh in (False, True):
        lang = "zh" if zh else "en"
        add("footer." + lang, spend, False, zh=zh)
        add("correction." + lang, correction, zh=zh)
        add("menu." + lang, spend, True, zh=zh)
