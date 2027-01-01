"""The laptop rehearsal, from both seats."""


def seen(g):
    return str(g.line["messages"])


def public(g):
    posts = [m for m in g.line["messages"] if m.get("to") == "everyone"]
    assert posts and all(m["kind"] == "channel" for m in posts), posts


def sheet_buttons(message):
    """Check the current edition of the receipt, including buttons renamed on joining."""
    view = message.view
    assert message.embeds and view
    keys = {key for key, button in vars(view).items()
            if key.endswith("_button") and button in view.children}
    assert {"characteristics_button", "bio_button", "skill_button", "resources_button",
            "select_button", "archive_button", "story_button"} <= keys, keys
    return keys


def joined_sheet(message, before):
    assert sheet_buttons(message) == before - {"join_button"}
    assert len(message.view.children) == len(before) - 1
    assert not message.view.bio_button.disabled


async def player(g):
    r = g.r
    g.at(810000000000000003)
    await g.cmd("campaign create", "R2 Pulp", True, r.play.choice("pulp"), who=r.K)
    public(g)
    await g.keep("invite", {"user": g.uid("hero")})
    public(g)
    found = await g.autocomplete("character create", "campaign", "R2 Pulp")

    assert len(found) == 1 and "R2 Pulp" in seen(g)
    number = int(g.suggestions[g.n][0].value)
    found = await g.autocomplete("character create", "campaign", g.stored("campaign", number))
    assert g.suggestions[g.n][0].name.startswith("R2 Pulp") and "No campaign" not in seen(g)
    page = await g.submit(await g.cmd("character create", campaign=found[0]), **r.BIO)
    await g.press(page, "arch_select", value="beefcake")
    assert "Beefcake" in seen(g) and "No archetype chosen" not in seen(g)
    assert "\n\n\n" not in g.line["messages"][0]["embeds"][0]["description"]
    page = await r.accountant(g, await r.numbers(g, page, "manual"))
    await r.allocate(g, page, "occupation", {"Credit Rating": 40, "Charm": 30})
    receipt = next(m for m in g.line["messages"] if m.get("embeds"))
    assert "Saved" in receipt["content"] and "230 left" not in receipt["content"]
    assert "230 left" in receipt["embeds"][0]["description"]
    review = await g.press(await g.edit(r.HERO), "finish_button")
    embed = g.line["messages"][0]["embeds"][0]
    assert "Mixed rules" not in embed["description"] and "1 = " not in embed["description"]
    assert "R2 Pulp" in embed["description"] and "230 left" in embed["description"]
    skills = embed["fields"][0]["value"]
    assert "Charm 45=15+30o" in skills and max(map(len, skills.splitlines())) <= 30
    done = await g.press(review, "finish_btn")
    if done.has("finish_btn"):
        done = await g.press(done, "finish_btn")
    receipt = next(m for m in g.line["messages"] if "is created" in (m.get("content") or ""))
    assert [c["label"] for c in receipt["controls"] if c.get("style") == 3] == ["Join R2 Pulp"]
    assert "**Join R2 Pulp**" in receipt["content"]
    message = done.get("join_button")[1]
    before = sheet_buttons(message)
    await g.press(done, "=Join R2 Pulp")
    joined_sheet(message, before)
    public(g)
    await g.keep("panel")
    assert "Morgan" in seen(g)
    await g.press(await g.keep("end"), "confirm_button", r.K)
    public(g)


async def pushed_name(g):
    r = g.r
    await g.submit(await r.edit_form(g, await g.edit(g.name["hero"]), "bio"), name_input="R2 Hero", age_input="34",
                   occupation_input="Sailor", residence_input="Boston", birthplace_input="Leeds")
    post = await g.check("Spot Hidden", 92)
    await r.push(g, post, 96)
    await g.keep("panel")
    assert "`R2 Hero` · pushed roll failed" in seen(g)
    # Exercise the existing Ada table-effect control after checking the longer Console name.
    await g.submit(await r.edit_form(g, await g.edit("R2 Hero"), "bio"), name_input="Ada", age_input="34",
                   occupation_input="Sailor", residence_input="Boston", birthplace_input="Leeds")
    pushed = await r.push(g, await g.check("POW", 75, difficulty=r.play.choice("hard")), 85)
    await g.press(pushed, "~Failed casting", r.K, feed=(12, 1, 2))
    await g.press(pushed, "~Failed casting", "peer")
    assert "Keepers" in seen(g) and "used already" not in seen(g)


async def casting(g):
    r = g.r
    await r.push(g, await g.check("POW", 75, difficulty=r.play.choice("hard")), 85)


async def sanity(g):
    k = g.r.K
    post = await g.check("SAN", 89)
    form = await g.press(post, "sanity_button", k)
    await g.submit(form, k, loss="1/3", creature="")
    assert "Check SAN loss" in seen(g) and "after revert" not in seen(g)


async def opposed(g):
    r = g.r
    post = await r.opposed(g, "Brawl", 34, "45", 4, r.K, weapon="Club")
    await g.press(post, "~Dodged", r.K)
    assert "See the result below" in seen(g) and "judged again" not in seen(g)


async def luck(g):
    g.talent("heavy_hitter")
    await g.r.opposed(g, "Brawl", 4, "Brawl", 5, weapon="Kitchen knife")
    assert "talent:heavy_hitter" in seen(g) and "press **Confirm**" in seen(g)
    choice, = await g.autocomplete("pulp talent_luck", "talent", "heavy_hitter")
    await g.cmd("pulp talent_luck", choice)
    assert "Auto" in seen(g) and "Manual" not in seen(g)


async def heal(g):
    await g.r.initial(g, "zero")
    await g.press(await g.check("First Aid", 3), "heal_button")
    assert "Erin, Cy" in seen(g) and "/keeper panel" in seen(g)


async def invitation(g, campaign):
    r = g.r
    if campaign in ("Maps", "R2 Pulp"):
        await g.keep("rename", campaign)
    await g.leave()
    await g.keep("invite", {"user": g.uid("hero")})
    page = await r.numbers(g, await g.submit(await g.cmd("character create"), **r.BIO), "manual")
    done = await g.press(await g.press(page, "finish_button"), 0)
    key = ("=加入 " if g.lang == "zh" else "=Join ") + campaign
    return done, key


async def invite(g, fresh, campaign="Masks"):
    done, key = await invitation(g, campaign)
    message = done.get(key)[1]
    before = sheet_buttons(message)
    assert "join_button" in before
    if fresh:
        await g.restart()
        done = await g.dead(done, key, "hero", True, fresh=True, components=True)
        assert done.get(key)[1] is message
        assert sheet_buttons(message) == before
    else:
        g.require_player("peer")
        await g.press(done, key, "peer")
        assert g.line["messages"][0].get("private") and not g.line["messages"][0].get("controls")
        assert sheet_buttons(message) == before
    joined = await g.press(done, key)
    joined_sheet(message, before)
    assert message.view.select_button.style.value == 2
    if not g.standard and campaign == "Masks":
        lines = message.embeds[0].description.splitlines()
        assert lines[:3] == [("修改这张已完成的角色卡会在本频道公布。" if g.lang == "zh" else
                              "Edits to this finished sheet are posted in this channel."),
                             ("归档：请先退出Masks。" if g.lang == "zh" else "Archive: leave Masks first."),
                             "✅ Basic sheet complete  ·  ⭐ Active here"], lines
    assert campaign in seen(g) and "Morgan" in seen(g)
    public(g)
    if fresh:
        (await g.press(joined, "bio_button")).form()
    else:
        await g.again("hero")
        assert ("已被使用" if g.lang == "zh" else "used already") in seen(g)
        joined_sheet(message, before)
        await g.restart()
        await g.dead(done, key, "hero", True, components=True)
        assert not any(m.get("to") == "everyone" for m in g.line["messages"])
        joined_sheet(message, before)
    await g.keep("panel")
    assert "Morgan" in seen(g)


async def refused(g, ended):
    done, key = await invitation(g, "Masks")
    message = done.get(key)[1]
    before = sheet_buttons(message)
    if ended:
        await g.press(await g.keep("end"), "confirm_button", g.r.K)
    else:
        await g.cmd("campaign join", g.name["hero"])
    await g.press(done, key)
    assert ("campaign has ended" if ended else "already play") in seen(g), seen(g)
    assert not any(m.get("to") == "everyone" for m in g.line["messages"])
    assert sheet_buttons(message) == before


async def destinations(g):
    r = g.r
    home = g.ch
    await g.leave()
    await g.keep("invite", {"user": g.uid("hero")})
    g.at(810000000000000003)
    await g.cmd("campaign create", "Maps", True, r.play.choice("pulp"), who=r.K)
    await g.keep("invite", {"user": g.uid("hero")})
    g.at(home)
    target, = await g.autocomplete("character create", "campaign", "Maps")
    form = await g.cmd("character create", campaign=target)
    page = await r.numbers(g, await g.submit(form, **r.BIO), "manual")
    done = await g.press(await g.press(page, "finish_button"), 0)
    message = done.get("=Join Maps")[1]
    before = sheet_buttons(message)
    await g.restart()
    revived = await g.dead(done, "=Join Masks", "hero", True, fresh=True, components=True)
    assert revived.get("=Join Maps")[1] is revived.get("=Join Masks")[1] is message
    await g.press(revived, "=Join Masks")
    joined_sheet(message, before)
    public(g)
    await g.keep("panel")
    assert "Morgan" in seen(g)


async def activate(g, fresh):
    r = g.r
    await g.leave()
    page = await r.numbers(g, await g.submit(await g.cmd("character create"), **r.BIO), "manual")
    done = await g.press(await g.press(page, "finish_button"), 0)
    key = "select_button"
    assert done.get(key)[2].style.value == 2
    if fresh:
        await g.restart()
        revived = await g.dead(done, key, "hero", True, fresh=True, components=True)
        if revived.has(key):
            await g.press(revived, key)
    else:
        await g.press(done, key, "peer")
        assert g.line["messages"][0].get("private")
        await g.press(done, key)
        await g.again("hero")
        await g.restart()
        await g.dead(done, key, "hero", True, components=True)
    await g.cmd("character list")
    assert ("**此处使用：** Morgan" if g.lang == "zh" else "**Active here:** Morgan") in seen(g)


async def archetype(g, fresh):
    r = g.r
    page = await g.submit(await g.cmd("character create"), **r.BIO)
    key, value = "arch_select", "beefcake"
    if fresh:
        await g.restart()
        revived = await g.dead(page, key, "hero", True, fresh=True, value=value, components=True)
        if not revived.has(key):
            revived = await g.press(await g.edit(r.HERO), "creation_button")
        if not revived.has(key):
            revived = await g.press(revived, "step_menu", value="archetype")
        await g.press(revived, key, value=value)
        assert "Beefcake" in seen(g)
    else:
        await g.press(page, key, "peer", value)
        assert g.line["messages"][0].get("private")
        await g.press(page, key, value=value)
        assert "Beefcake" in seen(g)
        await g.again("hero")
        await g.restart()
        await g.dead(page, key, "hero", True, value=value, components=True)


def register(add):
    for case in (player, pushed_name, sanity, opposed, luck, heal):
        add(case.__name__, case)
    add("casting.zh", casting, zh=True)
    add("invite.used", invite, False)
    add("invite.fresh", invite, True)
    add("invite.ended", refused, True)
    add("invite.seated", refused, False)
    add("invite.destinations", destinations)
    for suffix, fresh in (("used", False), ("fresh", True)):
        base = "extra." + suffix + "."
        add(base + "invite.zh", invite, fresh, zh=True)
        add(base + "invite.r2", invite, fresh, "R2 Pulp")
        for lang in ("en", "zh"):
            add(base + "standard." + lang, invite, fresh, "Lamp", std=True, zh=lang == "zh")
            add(base + "active." + lang, activate, fresh, zh=lang == "zh")
            add(base + "arch." + lang, archetype, fresh, zh=lang == "zh")
