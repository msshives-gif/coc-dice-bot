"""Exercise each registered option with the same searches from different seats."""


async def searches(g, away):
    hero = g.name["hero"]
    skill = "侦查" if g.lang == "zh" else "Spot"
    await g.cmd("character copy", hero, "Fern")
    await g.cmd("character archive", "Fern")
    if not g.standard:
        g.talent("keen_vision")
        g.talent("tough_guy")
        g.talent("insane_skill_augmentation")
        g.skill("Cthulhu Mythos", 20)
    if away:
        g.at(g.r.rs.LOUNGE)
    await g.restart()
    for actor in ("hero", "peer", g.r.K, g.r.A):
        async def query(command, option, typed, **context):
            await g.autocomplete(command, option, who=actor, **context)
            await g.autocomplete(command, option, typed, who=actor, **context)

        for verb in ("allocate", "archive", "copy", "creation", "delete", "development", "edit",
                     "occupation", "pdf", "restore", "select", "skill", "tick", "view"):
            await query("character " + verb, "investigator", "Fer" if verb in ("restore", "delete") else hero)
        for verb in ("allocate", "skill", "tick"):
            await query("character " + verb, "skill", skill, investigator=hero)
        await query("character occupation", "occupation", "Acc", investigator=hero)
        await query("campaign join", "investigator", hero)
        campaign = "Lamp" if g.standard else "Masks"
        for command in ("character create", "campaign leave"):
            await query(command, "campaign", campaign)
        for verb in ("adjust", "assistant", "change", "channel", "check", "development", "end", "invite",
                     "low_hp", "luck_recovery", "panel", "pdf", "remove", "rename", "rules", "sheet"):
            await query("keeper " + verb, "campaign", campaign)
        for verb in ("adjust", "change", "check", "low_hp", "pdf", "sheet"):
            await query("keeper " + verb, "investigator", hero)
        await query("keeper change", "what", skill, investigator=hero)
        await query("keeper party", "what", skill)
        await query("pulp table", "investigator", hero)
        await query("pulp talent_add", "talent", "Res", kind="pulp")
        await query("pulp talent_add", "talent", "Ins", kind="insane")
        await query("pulp talent_luck", "talent", "Tough")
        await query("pulp talent_remove", "talent", "Keen")
        for option in ("also", "target_or_skill"):
            await query("check", option, skill)
            await g.autocomplete("check", option, "65", who=actor)
        await query("check", "weapon", "gun", target_or_skill="Handgun")
        await query("check", "declare", "augmentation", target_or_skill="Spot Hidden", bonus_penalty=1,
                    difficulty="hard")

    keep = g.r.K
    choices = await g.autocomplete("keeper sheet", "campaign", campaign, who=keep)
    targets = await g.autocomplete("keeper sheet", "investigator", hero, campaign=choices[0], who=keep)
    await g.keep("sheet", targets[0], choices[0])
    for verb in ("adjust", "change", "check", "low_hp", "pdf"):
        await g.autocomplete("keeper " + verb, "investigator", campaign=choices[0], who=keep)
    await g.autocomplete("keeper change", "what", campaign=choices[0], investigator=targets[0], who=keep)
    await g.autocomplete("check", "weapon", target_or_skill="Brawl")
    await g.autocomplete("check", "declare")
    await g.autocomplete("check", "target_or_skill", "NoSuchSkill")
    pick = await g.autocomplete("character view", "investigator", hero)
    await g.cmd("character view", pick[0])


async def padded(g):
    matches = await g.autocomplete("keeper panel", "campaign", "  Masks  ", who=g.r.K)
    await g.keep("panel", matches[0])


def register(add):
    add("padded", padded)
    for zh in (False, True):
        for standard in (False, True):
            for away in (False, True):
                name = ".".join(("outside" if away else "table", "standard" if standard else "pulp",
                                 "zh" if zh else "en"))
                add(name, searches, away, std=standard, zh=zh)
