"""Sheet selection, removal, development and display preferences."""


async def selection(g):
    hero = g.name["hero"]
    await g.cmd("character copy", hero, "Nell")
    await g.cmd("character select", hero, everywhere=True)
    await g.cmd("character view")
    await g.cmd("character select", "Nell", everywhere=False)
    await g.cmd("character view")
    g.at(g.r.rs.LOUNGE)
    await g.cmd("character view")
    await g.restart()
    await g.cmd("character view")
    for everywhere in (False, False, True, True):
        await g.cmd("character unselect", everywhere=everywhere)
        await g.cmd("character view")
    await g.cmd("character select", "Nell")
    await g.cmd("character view")
    await g.cmd("character select", hero, who="peer")
    await g.cmd("character view", who="peer")
    await g.cmd("character select", "Absent")
    await g.cmd("character view")


async def removal(g):
    hero = g.name["hero"]
    await g.cmd("character archive", hero)
    await g.cmd("character view", hero)
    await g.cmd("character delete", hero)
    await g.cmd("character view", hero)
    await g.cmd("character copy", hero, "Hazel")
    for verb in ("archive", "delete"):
        await g.cmd("character " + verb, "Hazel", who="peer")
    await g.cmd("character select", "Hazel", everywhere=True)
    await g.cmd("character archive", "Hazel")
    await g.cmd("character select", "Hazel")
    await g.cmd("character archive", "Hazel")
    await g.cmd("character view", "Hazel")
    await g.cmd("character list", True)
    await g.press(await g.cmd("character delete", "Hazel"), "cancel")
    await g.cmd("character view", "Hazel")
    old = await g.cmd("character delete", "Hazel")
    await g.cmd("character restore", "Hazel")
    await g.press(old, "confirm")
    await g.cmd("character view", "Hazel")
    await g.restart()
    await g.cmd("character archive", "Hazel")
    await g.cmd("character view", "Hazel")
    choices = await g.autocomplete("character delete", "investigator", "Haz")
    await g.cmd("character select", choices[0])
    await g.cmd("character archive", choices[0])
    await g.cmd("character delete", choices[0], who="peer")
    prompt = await g.cmd("character delete", choices[0])
    await g.press(prompt, "confirm", "peer")
    await g.press(prompt, "confirm")
    await g.cmd("character delete", choices[0])
    await g.cmd("character delete", "Hazel")
    await g.cmd("character view", "Hazel")
    await g.cmd("character list", True)


async def development(g):
    hero = g.name["hero"]
    await g.cmd("character development", hero)
    await g.cmd("character view", hero)
    await g.cmd("character development", hero, who="peer")
    await g.leave()
    g.at(g.r.rs.LOUNGE)
    await g.cmd("character unselect", True)
    await g.cmd("character unselect")
    await g.cmd("character development")
    await g.cmd("character select", hero)
    await g.cmd("character development")
    await g.cmd("character skill", "Fighting (Lantern)", value=48, base=17, investigator=hero)
    await g.cmd("character tick", "Spot Hidden", investigator=hero)
    await g.cmd("character view", hero)
    await g.restart()
    await g.cmd("character development", hero, feed=(99, 4, 2, 3))
    await g.pages()
    await g.cmd("character tick", "Spot Hidden")
    await g.cmd("character development", feed=(2,))
    await g.cmd("character view")


async def allocation(g):
    r = g.r
    page = await g.submit(await r.new_sheet(g, "free"), **r.BIO)
    await g.cmd("character development", r.HERO)
    await g.cmd("character view", r.HERO)
    await r.accountant(g, await r.numbers(g, page, "manual"))
    preview = await g.cmd("character allocate", "Spot Hidden", interest_points=7, investigator=r.HERO)
    await g.press(preview, "save_button")
    await g.cmd("character view", r.HERO)


async def language(g):
    await g.cmd("language")
    for lang in ("zh", "both", "en"):
        await g.cmd("language", g.r.play.choice(lang))
        await g.cmd("character view")
        await g.restart()
        await g.cmd("language")
        await g.cmd("character view")
        await g.cmd("language", who="peer")


def register(add):
    for zh, lang in ((False, "en"), (True, "zh")):
        for std, rules in ((False, "pulp"), (True, "standard")):
            for case in (selection, removal, development):
                add(f"{case.__name__}.{rules}.{lang}", case, std=std, zh=zh)
        add(f"points.{lang}", allocation, std=True, zh=zh)
    add("language", language)
