"""Campaign context, explicit destinations, roles and changes of rules."""
from cases._made import assistant_changes, notified, standing_elsewhere

FORUM = 810000000000000001
THREAD = 810000000000000002
ROOM = 810000000000000003
SIDE = 810000000000000004
GUEST = 820000000000000001


async def campaign(g):
    choices = await g.autocomplete("keeper panel", "campaign", "Lamp" if g.standard else "Masks", who=g.r.K)
    return choices[0]


async def create(g):
    choice = g.r.play.choice
    await g.cmd("campaign create", "Collision")
    g.at(ROOM)
    g.permissions("hero", manage_channels=False)
    await g.cmd("campaign info")
    for name in ("  ", "a" * 120, "Masks"):
        await g.cmd("campaign create", name)
    await g.cmd("campaign create", "  Blue   Kite  ", True, choice("pulp"))
    notice, = [m for m in g.line["messages"] if m.get("content") and not m["private"]]
    assert notice["kind"] == "channel" and notice["mentions"] == {"parse": []}
    await g.cmd("campaign info")
    await g.cmd("campaign info", who="peer")
    await g.cmd("campaign create", "blue kite", False)
    await g.cmd("keeper rename", "Blue Kite")
    await g.cmd("keeper rename", "Lamp")
    await g.cmd("keeper rename", " ")
    await g.cmd("keeper rename", "R" * 120)
    await g.cmd("keeper rename", "Ember")
    await g.restart()
    await g.cmd("campaign info")
    await g.cmd("keeper rename", "Drift")
    await g.cmd("campaign create", "Vale", False, choice("coc7e"))
    g.at(SIDE)
    await g.cmd("campaign info")
    await g.cmd("keeper rename", "Ambiguous")
    await g.cmd("keeper channel", True)
    await g.cmd("keeper assistant", {"user": GUEST}, True)
    await g.cmd("keeper low_hp", "Absent", True)
    await g.cmd("campaign create", "Cove")
    await g.cmd("campaign info")


async def end_quiet(g):
    await g.cmd("campaign create", "Quiet", False, who=g.r.K)
    cid, = await g.autocomplete("keeper panel", "campaign", "Quiet", who=g.r.K)
    await g.press(await g.keep("end", campaign=cid), "confirm_button", g.r.K)
    assert all(m.get("private") for m in g.line["messages"] if m.get("content"))
    assert "nothing was announced" in str(g.line["messages"]) or "没有发布公告" in str(g.line["messages"])


async def links(g):
    cid = await campaign(g)
    forum = g.channel(FORUM, "forum")
    thread = g.channel(THREAD, "public_thread", FORUM)
    room = g.channel(ROOM)
    other = g.channel(SIDE, "private_thread", ROOM)
    await g.keep("channel", True, cid, g.channel(g.r.rs.LAMP_CH))
    await g.keep("channel", True, cid, g.channel(ROOM, "voice"))
    await g.keep("channel", True, cid, g.channel(ROOM, guild=999))
    await g.keep("channel", False, cid, room)
    await g.keep("channel", True, cid, room)
    await g.keep("channel", True, cid, room)
    g.at(ROOM)
    await g.cmd("campaign info")
    await g.keep("channel", True, cid, other)
    g.at(SIDE, "private_thread", ROOM)
    await g.cmd("campaign info")
    await g.keep("channel", False, cid)
    await g.cmd("campaign info")
    await g.keep("channel", True, cid, forum)
    g.at(THREAD, "public_thread", FORUM)
    await g.cmd("campaign info")
    await g.cmd("character view")
    await g.keep("channel", False, cid, thread)
    await g.keep("channel", True, cid, thread)
    notice, = [m for m in g.line["messages"] if m.get("content") and not m["private"]]
    assert notice["kind"] == "channel" and notice["mentions"] == {"parse": []}
    await g.restart()
    await g.cmd("campaign info")
    await g.keep("channel", False, cid)
    await g.cmd("campaign info")
    await g.keep("channel", False, cid, forum)
    await g.cmd("campaign info")
    await g.keep("channel", True, cid)
    await g.cmd("campaign info")
    await g.keep("channel", False, cid, room)


async def roles(g):
    cid = await campaign(g)
    guest = {"user": GUEST}
    g.permissions("hero", manage_channels=False)
    for actor in ("hero", g.r.A, g.r.K):
        for cmd, args in (("assistant", (guest, True)), ("channel", (True,)), ("rename", ("Flint",))):
            await g.cmd("keeper " + cmd, *args, campaign=cid, who=actor)
    await g.keep("assistant", {"user": g.r.K}, True, cid)
    await g.keep("assistant", {"user": g.uid("hero")}, True, cid)
    await g.keep("assistant", {"user": g.uid("peer")}, False, cid)
    await g.cmd("campaign info", who=GUEST)
    await g.cmd("keeper panel", who=GUEST)
    await g.restart()
    await g.cmd("campaign info", who=GUEST)
    await g.keep("assistant", guest, False, cid)
    await g.keep("assistant", guest, False, cid)
    await g.cmd("campaign info", who=GUEST)
    await g.cmd("keeper panel", who=GUEST)
    await g.keep("rename", "Pebble", cid)
    await g.cmd("campaign info")
    g.at(g.r.rs.LOUNGE)
    for cmd, args in (("assistant", (guest, True)), ("channel", (True,)),
                      ("low_hp", ("Ada", True)), ("rename", ("Dust",))):
        await g.cmd("keeper " + cmd, *args)
        await g.keep(cmd, *args)
        await g.keep(cmd, *args, campaign="unknown")


async def settings(g):
    cid = await campaign(g)
    hero = g.name["hero"]
    assistant = await g.cmd("keeper panel", campaign=cid, who=g.r.A)
    read = await g.press(assistant, "=规则" if g.lang == "zh" else "=Rules", g.r.A)
    assert all(control.disabled for control in read.get(0)[0].children[:-1])
    await g.r.campaign_options(g, campaign=cid, critical_max=3, fumble=True,
                               luck_spending=True, luck_cap=10, skill_cap=85, improvement_on=True,
                               experience_packages=True, modern_game=True, mythos_hardened=True,
                               **({"age_modifiers": False} if g.standard else {}))
    if not g.standard:
        await g.r.campaign_options(g, campaign=cid, pulp_talents=3, pulp_avoid_death=True, pulp_halve_san=True,
                                   pulp_fumble_cost=25, allow_other_ruleset=True, talent_pick=True, pulp_low_hp=True,
                                   age_modifiers=False)
    await g.cmd("campaign info")
    await g.cmd("keeper low_hp", hero, True)
    await g.keep("low_hp", "Absent", True, cid)
    await g.keep("low_hp", hero, False, cid)
    await g.keep("low_hp", hero, True, cid)
    await g.keep("low_hp", hero, True, cid)
    await g.cmd("character view")
    await g.restart()
    await g.cmd("campaign info")
    await g.cmd("keeper low_hp", hero, False, cid, who=g.r.A)
    await g.cmd("character view")
    await g.r.campaign_options(g, campaign=cid)
    await g.r.campaign_options(g, campaign=cid, ruleset="pulp" if g.standard else "coc7e",
                               allow_other_ruleset=False)


async def in_play(g):
    g.setup.append(["creation_talent", "keen_vision"])
    g.game.prepare(g, g.setup[-1:])
    g.skill("Cthulhu Mythos", 70)
    page = await g.keep("panel")
    page = await g.press(page, "=Rules", g.r.K)
    ticks = page.get(1)[2].options
    page = await g.press(page, 1, g.r.K, tuple(o.value for o in ticks if o.default or
                                              o.value in ("e:pulp_low_hp", "e:mythos_hardened")))
    box = await g.press(page, "=Numbers…", g.r.K)
    page = await g.submit(box, who=g.r.K, raw="talents per hero: 0")
    warning = await g.press(page, "=Save", g.r.K)
    text = str(g.line["messages"])
    assert "Mythos Hardened marks Ada" in text and "Ada keeps different HP" in text, text
    assert "Ada keeps all" in text and "at Finish" in text, text
    await g.press(warning, "=Confirm", g.r.K)
    assert "Rules saved" in str(g.line["messages"])
    blocked = await g.r.campaign_options(g, ruleset="coc7e")
    assert blocked.get("=Save")[2].disabled and "Ada" in str(g.line["messages"])
    await g.r.campaign_options(g, ruleset="coc7e", allow_other_ruleset=True)
    assert "Pulp → Standard 7e" in str(g.line["messages"])


async def retry(g):
    """Correct one line without retyping the rest or following a second panel."""
    from cases._campaign_rules import counts
    zh, k = g.lang == "zh", g.r.K
    number = "=数值…" if zh else "=Numbers…"
    panel = await g.keep("panel")
    page = await g.press(panel, "=规则" if zh else "=Rules", k)
    before = counts(g)
    box = await g.press(page, number, k)
    for value in ("-5", "23", "201"):
        text = f"critical_max: 3\n# note\nskill_cap: {value}"
        await g.submit(box, who=k, raw=text)
        notice, = g.line["messages"]
        assert notice["private"] and not notice["controls"] and "0, 30–200" in notice["content"]
        lines = notice["content"].splitlines()
        assert lines[0] == ("未保存任何更改。" if zh else "Nothing saved.")
        assert lines[1].startswith("第 3 行" if zh else "Line 3")
        assert lines[-1] == ("重新打开「数值…」即可修改原输入。" if zh else "Reopen Numbers… to correct your entries.")
        assert len(notice["content"]) < 150 and counts(g) == before
        box = await g.press(page, number, k)
        assert box.form()[0].raw.default == text
    updated = await g.submit(box, who=k, raw="critical_max: 3\nskill_cap: 30")
    assert counts(g) == before and updated.get(number)[0].draft.values["critical_max"] == 3
    box = await g.press(updated, number, k)
    assert "# note" not in box.form()[0].raw.default


async def retry_after_change(g, other):
    k = g.r.K
    page = await g.press(await g.keep("panel"), "=Rules", k)
    box = await g.press(page, "=Numbers…", k)
    original = box.form()[0].raw.default
    cap = "Starting skill cap (0 unlimited): "
    before = next(line for line in original.splitlines() if line.startswith(cap))
    text = original.replace(before, cap + "21").replace("critical range: 1", "critical range: 01")
    await g.submit(box, who=k, raw=text)
    assert "0, 30–200" in str(g.line["messages"])

    def hand_over(enabled):
        g.setup.append(["other_keeper", enabled])
        g.game.prepare(g, g.setup[-1:])

    if other:
        hand_over(True)
    writer = g.r.A if other else k
    second = await g.cmd("keeper panel", who=writer)
    second = await g.press(second, "=Rules", writer)
    edit = await g.press(second, "=Numbers…", writer)
    edit = await g.submit(edit, who=writer, raw="critical_max: 4")
    await g.press(edit, "=Save", writer)
    assert "Rules saved." in str(g.line["messages"])
    if other:
        hand_over(False)
    page = await g.press(page, "=Numbers…", k)
    msg = g.line["messages"][-1]["content"]
    actor = f"<@{writer}> changed critical range." if other else "You changed critical range on another copy"
    assert actor in msg and "Kept the saved value of 4" in msg and f"<@{k}>" not in msg, msg
    assert "is still in Numbers…" not in msg, msg
    reopened = page.form()[0].raw.default
    assert reopened == text.replace("critical range: 01", "critical range: 4"), reopened
    page = await g.submit(page, who=k, raw=reopened.replace(cap + "21", cap + "50"))
    await g.press(page, "=Save", k)
    _, saved = g.r.CampaignService(g.db).channel_rules(g.cid)
    assert saved.critical_max == 4 and saved.skill_cap == 50


async def retry_edited_range(g, attempted, final):
    """A correction may deliberately restore the value from before another copy saved."""
    k = g.r.K
    page = await g.r.campaign_options(g)
    box = await g.press(page, "=Numbers…", k)
    assert "critical range: 1" in box.form()[0].raw.default.splitlines()
    text = f"critical range: {attempted}\nskill_cap: 21"
    await g.submit(box, who=k, raw=text)
    notice, = g.line["messages"]
    assert notice["private"] and "0, 30–200" in notice["content"]
    assert ("Line 1" in notice["content"]) == (attempted == 99)

    await g.r.campaign_options(g, critical_max=4)
    page = await g.press(page, "=Numbers…", k)
    assert page.get(0)[0].draft.values["critical_max"] == 4
    msg = g.line["messages"][-1]["content"]
    assert "Kept the saved value of 4" in msg
    assert ("Your 5 is still in Numbers…" in msg) == (attempted == 5), msg
    assert page.form()[0].raw.default == text
    page = await g.submit(page, who=k, raw=f"critical range: {final}\nskill_cap: 50")
    await g.press(page, "=Save", k)
    assert "discarded" not in str(g.line["messages"])
    _, saved = g.r.CampaignService(g.db).channel_rules(g.cid)
    result = saved.critical_max, saved.skill_cap
    assert result == (final, 50), result


async def save_with_retry(g):
    """Saving another change clears the rejected form and tells only the Keeper."""
    zh, k = g.lang == "zh", g.r.K
    numbers = "=数值…" if zh else "=Numbers…"
    notice = "已丢弃「数值…」中未保存的输入。" if zh else "Unsaved Numbers entries were discarded."
    page = await g.r.campaign_options(g)
    box = await g.press(page, numbers, k)
    original = box.form()[0].raw.default
    await g.submit(box, who=k, raw="skill_cap: 21")
    assert "0, 30–200" in str(g.line["messages"])
    ticks = page.get(1)[2].options
    selected = tuple(o.value for o in ticks if o.default or o.value == "e:modern_game")
    page = await g.press(page, 1, k, selected)
    assert notice not in str(g.line["messages"])
    page = await g.press(page, "=保存" if zh else "=Save", k)
    assert [m["private"] for m in g.line["messages"] if notice in m.get("content", "")] == [True]
    box = await g.press(page, numbers, k)
    assert box.form()[0].raw.default == original


async def retry_after_switch(g):
    k = g.r.K
    page = await g.press(await g.keep("panel"), "=Rules", k)
    box = await g.press(page, "=Numbers…", k)
    text = "pulp_talents: 3\npulp_fumble_cost: 7\nskill_cap: 21\ncritical_max: 03"
    await g.submit(box, who=k, raw=text)
    page = await g.press(page, 0, k, "coc7e")
    box = await g.press(page, "=Numbers…", k)
    assert box.form()[0].raw.default == text
    page = await g.submit(box, who=k, raw=text.replace("21", "50"))
    msg = g.line["messages"][0]["content"]
    assert "Not used with these rules · talents per hero, Luck to ignore a fumble" in msg, msg
    assert "Unknown name" not in msg
    draft = page.get(0)[0].draft
    assert draft.values["skill_cap"] == 50 and draft.values["critical_max"] == 3
    assert not draft.explicit.intersection({"pulp_talents", "pulp_fumble_cost"})


async def retry_switch_two_copies(g, switch_first):
    """An unsaved local ruleset can hide a number the other copy just saved."""
    k = g.r.K
    page = await g.r.campaign_options(g)
    box = await g.press(page, "=Numbers…", k)
    text = "pulp_talents: 3\nskill_cap: 21"
    await g.submit(box, who=k, raw=text)
    assert "Nothing saved." in g.line["messages"][0]["content"]
    if switch_first:
        page = await g.press(page, 0, k, "coc7e")
    await g.r.campaign_options(g, pulp_talents=1)
    page = (await g.press(page, "=Numbers…", k) if switch_first else
            await g.press(page, 0, k, "coc7e"))
    msg = g.line["messages"][-1]["content"]
    assert "Not used with these rules · talents per hero" in msg, msg
    assert "is still in Numbers…" not in msg and "changed talents per hero" not in msg, msg
    box = page if switch_first else await g.press(page, "=Numbers…", k)
    assert box.form()[0].raw.default == text
    page = await g.submit(box, who=k, raw=text.replace("21", "50"))
    values = page.get(0)[0].draft.values
    assert (values["ruleset"], values["pulp_talents"], values["skill_cap"]) == ("coc7e", 1, 50)


async def edit_after_return(g, numbers):
    k = g.r.K
    page = await g.r.campaign_options(g)
    menu = page.get(1)[2]
    page = await g.press(page, 1, k, tuple(o.value for o in menu.options if o.default or o.value == "e:pulp_low_hp"))
    question = await g.press(page, "=Save", k)
    assert question.has("=Confirm")
    page = await g.press(question, "=Back", k)
    if numbers:
        page = await g.submit(await g.press(page, "=Numbers…", k), who=k, raw="critical_max: 3")
    else:
        options = page.get(1)[2].options
        page = await g.press(page, 1, k, tuple(o.value for o in options if o.default or o.value == "e:modern_game"))
    await g.press(page, "=Back", k)
    msg = g.line["messages"][0]["content"]
    assert "You left without pressing Save." in msg and "left before confirming" not in msg, msg


async def control(g, step, fresh):
    from cases._campaign_rules import exercise
    k = g.r.K
    zh = g.lang == "zh"
    labels = {"Rules": "规则", "Back": "返回", "Numbers…": "数值…", "Save": "保存", "Confirm": "确认"}

    def button(label):
        return "=" + (labels[label] if zh else label)

    line = "大成功范围: 3" if zh else "critical range: 3"
    page = await g.keep("panel")
    if step != "Rules":
        page = await g.press(page, button("Rules"), k)
    if step in ("submit", "Save", "Confirm", "return", "Back", "ticks"):
        page = await g.press(page, button("Numbers…"), k)
        if step != "submit":
            page = await g.submit(page, who=k, raw=line)
    if step in ("Confirm", "return"):
        menu = page.get(1)[2]
        page = await g.press(page, 1, k, tuple(o.value for o in menu.options if o.default or o.value == "e:pulp_low_hp"))
        page = await g.press(page, button("Save"), k)
        assert "Ada" in str(g.line["messages"])
    key = {"submit": "form", "ticks": 1, "choice": 0, "return": button("Back")}.get(step)
    if key is None:
        key = button(step)
    value = None
    if step == "ticks":
        value = tuple(o.value for o in page.get(1)[2].options if o.default or o.value == "e:modern_game")
    if step == "choice":
        value = page.get(0)[2].options[0].value
    limit = "初始技能上限（0不限）: 70" if zh else "Starting skill cap (0 unlimited): 70"
    fields = {"raw": line + "\n" + limit} if step == "submit" else None
    if step in ("choice", "ticks", "submit"):
        await g.r.campaign_options(g, skill_cap=65)

    def verify(result, text):
        if step in ("choice", "ticks", "submit"):
            assert ("你在另一个窗口更改了" if zh else "You changed Starting skill cap") in text and "65" in text, text
            assert (zh or "on another copy" in text) and f"<@{k}>" not in text, text
            assert result.get(0)[0].draft.values["skill_cap"] == 65
            values = result.get(0)[0].draft.values
            if step == "choice":
                assert values["ruleset"] == "coc7e" and result.get(0)[0].draft.dirty
            else:
                assert values["critical_max"] == 3
                if step == "ticks":
                    assert values["modern_game"]
                if step == "submit":
                    assert ("未保存的 70 已被 65 替换。" if zh else "Your unsaved 70 was replaced by 65.") in text, text
                    assert any(m["private"] and line + "\n> " + limit in m.get("content", "")
                               for m in g.line["messages"]), text
        if step == "Back":
            assert ("未按「保存」，已保存的选择未变。" if zh else "without pressing Save. Your saved choices are unchanged.") in text
            assert "1 → 3" in text, text
        if step == "return":
            assert not result.get(button("Save"))[2].disabled

    await exercise(g, page, key, k, fresh, value=value, fields=fields, verify=verify, saved=step in ("Save", "Confirm"),
                   recovered=button("Back"), entry=button("Rules"),
                   leave=(("规则 · 你在确认前离开，未保存。已保存的选择未变。" if zh else
                           "Rules · Not saved: you left before confirming. Your saved choices are unchanged."), "1 → 3")
                   if step == "return" else ())


async def transitions(g, step, fresh):
    """Two copies, a linked unfinished hero and a round trip with a deliberate Luck edit."""
    from cases._campaign_rules import exercise
    k = g.r.K
    page = await g.r.campaign_options(g, allow_other_ruleset=True, pulp_low_hp=True, pulp_talents=1,
                                      luck_spending=False)
    g.setup.append(["campaign_draft", "Finch"])
    g.game.prepare(g, g.setup[-1:])
    page = await g.press(page, 0, k, "coc7e")
    assert "Draft Finch · Max HP 12 → 24" in str(g.line["messages"])
    if step == "hidden":
        other = await g.r.campaign_options(g)
        box = await g.press(other, "=Numbers…", k)
    if step == "round":
        page = await g.press(page, 0, k, "pulp")
        assert page.get("=Save")[2].disabled
        page = await g.press(page, 0, k, "coc7e")
    warning = await g.press(page, "=Save", k)
    assert "Talents 1 → 2" in str(g.line["messages"]) and "uses its own talent setting" in str(g.line["messages"])

    def verify(result, text):
        if step == "hidden":
            assert "talents per hero is now hidden" in text and "critical range: 4" in text, text
            assert result.get(0)[0].draft.values["pulp_talents"] == 1
        elif step == "round":
            assert "Draft Finch · Max HP 24 → 12 · Talents 2 → 1" in text
            assert "Choose exactly 1 before Finish" in text
        elif step == "undo":
            assert not result.get(0)[0].draft.values["luck_spending"] and result.get("=Save")[2].disabled
        elif step == "deliberate":
            assert not result.get(0)[0].draft.values["luck_spending"]
        else:
            assert "Rules saved" in text

    if step == "confirm":
        return await exercise(g, warning, "=Confirm", k, fresh, verify=verify, recovered="=Back", entry="=Rules", saved=True)
    page = await g.press(warning, "=Confirm", k)
    if step == "hidden":
        return await exercise(g, box, "form", k, fresh, verify=verify, recovered="=Back", entry="=Rules",
                              fields={"raw": "critical range: 4\ntalents per hero: 4"})
    if step in ("undo", "deliberate"):
        page = await g.press(page, 0, k, "pulp")
        assert page.get(0)[0].draft.values["luck_spending"]
        if step == "deliberate":
            selected = tuple(o.value for o in page.get(1)[2].options if o.default and o.value != "e:luck_spending")
            page = await g.press(page, 1, k, selected)
            page = await g.press(page, 0, k, "coc7e")
    else:
        await g.r.campaign_options(g, skill_cap=70)
    await exercise(g, page, 0, k, fresh, verify=verify, recovered="=Back", entry="=Rules", value="coc7e" if step == "undo" else "pulp")


async def explicit(g):
    cid = await campaign(g)
    hero = g.name["hero"]
    await g.cmd("adjust", mp="-1", reason="Night watch")
    await g.keep("adjust", hero, mp="-1", luck="-2", san="-1", reason="Lost map", campaign=cid)
    await g.keep("sheet", hero, cid)
    await g.keep("pdf", hero, cid)
    await g.keep("check", hero, "Spot Hidden", difficulty=g.r.play.choice("hard"),
                 bonus=2, penalty=1, campaign=cid, feed=(2, 5, 3))
    await g.keep("development", campaign=cid)
    await g.keep("luck_recovery", campaign=cid)
    await g.keep("panel", campaign=cid)
    await g.keep("invite", {"user": GUEST}, campaign=cid)
    await g.keep("remove", {"user": g.uid("peer")}, reason="Retired", campaign=cid)
    await g.press(await g.cmd("campaign leave", cid), "confirm_button")
    await g.cmd("campaign join", hero, cid)
    await g.keep("end", campaign=cid)


async def boundary(g):
    cid = await campaign(g)
    await g.r.initial(g, "below")
    await g.cmd("character view")
    await g.keep("low_hp", g.name["hero"], True, cid)
    await g.cmd("character view")
    await g.press(await g.keep("end", campaign=cid), "confirm_button", g.r.K)
    await g.keep("rename", "Dawn", cid)
    await g.keep("assistant", {"user": GUEST}, True, cid)
    await g.keep("channel", True, cid)
    await g.keep("low_hp", g.name["hero"], False, cid)
    await g.cmd("campaign info")


async def names(g):
    # Same display name, different owners. Keep a real pick across a roster change.
    cid = await campaign(g)
    await g.form(await g.edit(), "bio_button", name_input=g.name["peer"])
    await g.keep("low_hp", g.name["peer"], True, cid)
    picks = await g.autocomplete("keeper low_hp", "investigator", g.name["peer"],
                                 campaign=cid, who=g.r.K)
    await g.leave()
    for pick in picks:
        await g.keep("low_hp", pick, True, cid)


async def deleted_request(g):
    """A different sheet needs a new decision even after the pending one was deleted."""
    g.at(ROOM)
    await g.cmd("campaign create", "Lantern", True, g.r.play.choice("pulp"), who=g.r.K)
    for name in ("Hazel", "Birch"):
        await g.cmd("character copy", g.name["hero"], name)
        await g.cmd("campaign join", name)
        notified(g, g.r.K)
        if name == "Hazel":
            await g.press(await g.cmd("character archive", name), "~Confirm")
            await g.press(await g.cmd("character delete", name), 0)
    await g.cmd("campaign join", "Birch")
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])
    await g.keep("invite", {"user": g.uid("hero")})
    notified(g, "hero")


async def assistants(g):
    g.at(ROOM)
    await g.cmd("campaign create", "Lantern", True, g.r.play.choice("pulp"), who=g.r.K)
    await assistant_changes(g, "keeper", g.r.K, GUEST, {"user": GUEST})


async def elsewhere(g):
    g.at(ROOM)
    await g.cmd("campaign create", "Lantern", True, g.r.play.choice("pulp"), who=g.r.K)
    await g.cmd("character copy", g.name["hero"], "Birch")
    cid, = await g.autocomplete("keeper panel", "campaign", "Lantern", who=g.r.K)
    await standing_elsewhere(g, "keeper", g.r.K, cid, "Birch", side=SIDE, menu="requests",
                             confirm="confirm_button", revoked="withdrawn")


def register(add):
    add("in_play", in_play)
    for step in ("confirm", "hidden", "round", "undo", "deliberate"):
        for fresh in (False, True):
            add(f"rules.transition.{step}.{fresh}", transitions, step, fresh)
    for step in ("Rules", "Back", "choice", "ticks", "Numbers…", "submit", "Save", "Confirm", "return"):
        for fresh in (False, True):
            for lang in ("en", "zh"):
                add(f"rules.{step.replace('…', '')}.{fresh}.{lang}", control, step, fresh, zh=lang == "zh")
    add("elsewhere", elsewhere)
    add("assistants", assistants)
    add("deleted_request", deleted_request)
    for zh in (False, True):
        lang = "zh" if zh else "en"
        for case in (create, links, end_quiet, roles, settings, explicit, boundary, names):
            add(f"{case.__name__}.{lang}", case, zh=zh)
        add(f"standard.{lang}", settings, std=True, zh=zh)
        add(f"rules.retry.{lang}", retry, zh=zh)
        add(f"rules.retry.discard.{lang}", save_with_retry, zh=zh)
    add("rules.retry.self", retry_after_change, False)
    add("rules.retry.other", retry_after_change, True)
    add("rules.retry.restore_edited", retry_edited_range, 5, 1)
    add("rules.retry.restore_refused", retry_edited_range, 99, 1)
    add("rules.retry.keep_edited", retry_edited_range, 5, 5)
    add("rules.retry.switch", retry_after_switch)
    for first in (False, True):
        add(f"rules.retry.switch_two.{first}", retry_switch_two_copies, first)
    for numbers in (False, True):
        add(f"rules.after_return.{numbers}", edit_after_return, numbers)
