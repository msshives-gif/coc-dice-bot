"""Pulp command receipts, permission boundaries and stale confirmations."""


async def confirm(g, command, *args, feed=(), **options):
    prompt = await g.cmd("pulp " + command, *args, **options)
    await g.press(prompt, "confirm_button", feed=feed)


async def conscious(g):
    await g.cmd("pulp conscious", 1)
    await g.r.initial(g, "zero")
    await confirm(g, "conscious", 1)
    await g.cmd("character view")
    await g.restart()
    await confirm(g, "conscious", 2)
    await g.cmd("pulp conscious", 10)
    await g.cmd("character view")


async def healing(g):
    choice = g.r.play.choice
    await g.cmd("pulp heal", choice("first_aid"))
    await g.cmd("pulp wound", 11, apply=False)
    await g.cmd("pulp wound", 11, apply=True)
    await g.cmd("pulp heal", choice("first_aid"), extreme=True)
    await g.cmd("pulp heal", choice("medicine"), feed=(2,))
    await g.cmd("pulp heal", choice("medicine"), extreme=True)
    await g.cmd("character view")
    await g.restart()
    await g.cmd("pulp heal", choice("natural"), medicine=True, feed=(2, 1))
    await g.cmd("pulp heal", choice("natural"), medicine=False, feed=(1,))
    await g.cmd("character view")


async def recovery(g):
    await g.cmd("pulp recover")
    table = g.ch
    g.at(g.r.rs.LOUNGE)
    await g.cmd("pulp recover")
    g.at(table)
    await g.leave()
    g.at(g.r.rs.LOUNGE)
    await g.cmd("pulp recover", feed=(92, 4, 3))
    await g.restart()
    await g.press(await g.cmd("pulp recover"), "cancel_button")
    await confirm(g, "recover", feed=(12, 2))
    stale = await g.cmd("pulp recover")
    await g.cmd("character copy", g.name["hero"], "Robyn")
    await g.cmd("character select", "Robyn")
    await g.press(stale, "confirm_button")
    await g.cmd("character view")


async def reference(g):
    for topic in ("luck", "healing", "dying", "combat", "psychic", "casting", "dual_wielding",
                  "mooks", "cash", "sanity", "firearms"):
        await g.cmd("pulp reference", g.r.play.choice(topic))
    await g.r.campaign_options(g, modern_game=True)
    await g.restart()
    for actor in ("hero", g.r.K, 820000000000000001):
        await g.cmd("pulp reference", g.r.play.choice("firearms"), who=actor)


async def sanity(g):
    await g.cmd("pulp sanity", 3, halve=False)
    await g.cmd("pulp sanity", 3, resilient=1, halve=False)
    await g.check("SAN", 21)
    await g.cmd("pulp sanity", 4)
    await g.check("SAN", 86)
    await confirm(g, "sanity", 4)
    await g.cmd("character view")
    await g.r.campaign_options(g, pulp_halve_san=False)
    await g.cmd("pulp sanity", 3)
    await g.cmd("pulp talent_add", "resilient", g.r.play.choice("pulp"))
    await g.cmd("pulp sanity", 2, resilient=3, halve=False)
    await g.restart()
    await confirm(g, "sanity", 3, resilient=1, halve=False)
    await g.r.campaign_options(g, pulp_halve_san=True)
    await g.check("SAN", 88)
    await confirm(g, "sanity", 5, resilient=1, halve=True)
    await g.cmd("pulp sanity", 100, resilient=50, halve=False)
    await g.cmd("character view")


async def scratch(g):
    await g.cmd("pulp scratch")
    await g.cmd("pulp wound", 9)
    await g.press(await g.cmd("pulp scratch"), "cancel_button")
    old = await g.cmd("pulp scratch")
    await g.cmd("adjust", luck="-1")
    await g.press(old, "confirm_button", feed=(3,))
    await g.restart()
    await confirm(g, "scratch", feed=(2,))
    await g.cmd("pulp scratch")
    await g.cmd("character view")


async def talents(g):
    choice = g.r.play.choice
    await g.cmd("pulp talents")
    await g.cmd("pulp talent_add", "No Such Talent", choice("pulp"))
    await g.cmd("pulp talent_remove", "No Such Talent")
    found = await g.autocomplete("pulp talent_add", "talent", "Keen Vision", kind="pulp")
    await g.cmd("pulp talent_add", found[0], choice("pulp"))
    await g.cmd("pulp talent_add", "keen_vision", choice("pulp"))
    await g.cmd("pulp talent_add", "insane_understanding", choice("insane"))
    await g.cmd("pulp talents")
    await g.restart()
    await g.cmd("pulp talents")
    held = await g.autocomplete("pulp talent_remove", "talent", "Keen")
    await g.cmd("pulp talent_remove", held[0])
    await g.cmd("pulp talent_remove", "keen_vision")
    await g.cmd("pulp talent_remove", "insane_understanding")
    await g.cmd("pulp talent_add", "lore", choice("pulp"))
    await g.cmd("pulp talents")
    await g.cmd("character view")


async def exercise(g, actor):
    choice = g.r.play.choice
    for command, args in (("conscious", (1,)), ("heal", (choice("medicine"),)), ("recover", ()),
                          ("sanity", (4,)), ("scratch", ()), ("talents", ()),
                          ("talent_add", ("keen_vision", choice("pulp"))), ("talent_remove", ("keen_vision",))):
        await g.cmd("pulp " + command, *args, who=actor)


async def scope(g):
    await exercise(g, g.r.K)
    if g.standard:
        await g.r.campaign_options(g, luck_spending=False)
        await exercise(g, "hero")
        await g.r.campaign_options(g, luck_spending=True)
        await g.cmd("pulp conscious", 1)
        return
    g.at(g.r.rs.LOUNGE)
    await exercise(g, "hero")
    await g.cmd("character unselect")
    await g.cmd("character unselect", True)
    await exercise(g, "hero")
    await g.submit(await g.r.new_sheet(g, "free"), **g.r.BIO)
    await g.cmd("character select", g.r.HERO)
    await exercise(g, "hero")


async def wounds(g, state):
    await g.r.initial(g, state)
    for kind in ("natural", "medicine", "first_aid"):
        await g.cmd("pulp heal", g.r.play.choice(kind))
    await g.cmd("pulp scratch")
    await g.cmd("pulp conscious", 1)
    await g.cmd("character view")
    if state == "dead":
        await g.leave()
        g.at(g.r.rs.LOUNGE)
        await g.cmd("pulp recover")


async def restrictions(g):
    await g.r.divination(g)
    await g.cmd("pulp talent_remove", "psychic_power")
    await g.cmd("pulp talent_add", "resilient", g.r.play.choice("pulp"))
    await g.keep("change", g.name["hero"], "Cthulhu Mythos", "50")
    await g.r.campaign_options(g, mythos_hardened=True)
    await g.cmd("pulp sanity", 4)
    await g.cmd("pulp table", g.r.play.choice("bout_real_time"), g.name["hero"], who=g.r.K, feed=(1, 5))
    await g.cmd("pulp sanity", 4, resilient=1, halve=False)
    await g.cmd("pulp talents")


async def solo(g):
    await g.leave()
    g.at(g.r.rs.LOUNGE)
    await g.cmd("pulp wound", 8, apply=True)
    await confirm(g, "scratch", feed=(2,))
    await g.cmd("pulp heal", g.r.play.choice("medicine"), extreme=True)
    await confirm(g, "conscious", 1)
    await confirm(g, "sanity", 4)
    await g.cmd("pulp talent_add", "resilient", g.r.play.choice("pulp"))
    await g.cmd("pulp talents")
    await g.cmd("pulp talent_remove", "resilient")
    await g.cmd("character view")
    old = await g.cmd("pulp conscious", 2)
    await g.cmd("character copy", g.name["hero"], "Willow")
    await g.cmd("character select", "Willow")
    await g.press(old, "confirm_button")
    await g.cmd("character view")


async def incomplete(g, draft_only=False):
    if draft_only:
        await g.leave()
        g.at(g.r.rs.LOUNGE)
        await g.cmd("character archive", g.name["hero"])
    await g.r.limits(g, True, "chars2", {"LUCK": "50"})
    await g.cmd("character select", g.r.HERO)

    async def check(command, expected, *args):
        await g.cmd(command, *args)
        if draft_only:
            text = expected[1] if g.lang == "zh" else expected[0]
            assert text in str(g.line["messages"]), g.line["messages"]

    if draft_only:
        await check("character list", ("`/character edit` → **Finish**", "`/character edit` → **完成**"))
    unknown = ("hit points are not known yet", "生命值尚未确定")
    await check("pulp heal", unknown, g.r.play.choice("natural"))
    await check("pulp scratch", unknown)
    await check("pulp sanity", ("Sanity is not known yet", "理智值尚未确定"), 3)
    await g.submit(await g.r.edit_form(g, await g.edit(g.r.HERO), "chars1"), CON="1", SIZ="1")
    zero = ("hit point maximum of 0", "生命值上限为 0")
    await check("pulp heal", zero, g.r.play.choice("medicine"))
    await check("pulp scratch", zero)


def register(add):
    for zh in (False, True):
        lang = "zh" if zh else "en"
        for case in (conscious, healing, recovery, reference, sanity, scratch, talents, scope, solo,
                     restrictions, incomplete):
            add(f"{case.__name__}.{lang}", case, zh=zh)
        add(f"incomplete.draft_only.{lang}", incomplete, True, zh=zh)
        for case in (scope, recovery, reference):
            add(f"standard.{case.__name__}.{lang}", case, std=True, zh=zh)
        for state in ("dead", "dying"):
            add(f"{state}.{lang}", wounds, state, zh=zh)
