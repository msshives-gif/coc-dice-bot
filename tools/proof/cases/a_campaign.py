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
    choice = g.r.play.choice
    await g.cmd("keeper rules", campaign=cid, modern=True, who=g.r.A)
    await g.keep("rules", campaign=cid, critical_max=3, fumble=choice("only_100"),
                 luck_spending=True, ruleset=choice("coc7e" if g.standard else "pulp"),
                 luck_cap=choice(10), skill_cap=85, improvement=choice("failure"),
                 packages=True, age=False, modern=True, mythos_hardened=True)
    await g.keep("rules", campaign=cid, talents=3, certain_death=True, halve_sanity=True,
                 fumble_cost=choice(25), other_rulesets=True, talent_pick=choice("player"), low_hp=True)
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
    await g.keep("rules", campaign=cid)
    await g.keep("rules", campaign=cid, ruleset=choice("coc7e"), low_hp=True)
    await g.keep("rules", campaign=cid, ruleset=choice("pulp" if g.standard else "coc7e"),
                 other_rulesets=False)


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
    add("elsewhere", elsewhere)
    add("assistants", assistants)
    add("deleted_request", deleted_request)
    for zh in (False, True):
        lang = "zh" if zh else "en"
        for case in (create, links, end_quiet, roles, settings, explicit, boundary, names):
            add(f"{case.__name__}.{lang}", case, zh=zh)
        add(f"standard.{lang}", settings, std=True, zh=zh)
