"""Shared and private patron play, using only the invented installation."""
from types import SimpleNamespace

import screens
from cases.im_controls import five, five_forms

GM = "third"


async def start(g, *players):
    await g.cmd("campaign create", name="Wick", who=GM)
    for who, name in players:
        await g.cmd("gm invite", player=SimpleNamespace(id=g.uid(who), bot=False), who=GM)
        await g.cmd("campaign join", who=who, sheet=str(g.number(name)))


def hidden(g):
    for msg in g.line["messages"]:
        if not msg.get("private") and msg["kind"] not in ("defer", "send_modal"):
            assert not any(secret in str(msg) for secret in ("Brass Shadow", "Violet", "Liabilities", "Bent Key"))


async def fill(g, post, field, *values, who=GM):
    form = await g.press(post, field, who=who)
    return await g.submit(form, who=who, **{str(i): v for i, v in enumerate(values)})


async def party(g):
    await start(g, ("hero", "Amber"), ("peer", "Birch"))
    post = await g.cmd("patron", action="create")
    original = post.get("Faction")[1]
    assert not original.flags.ephemeral
    post = await g.press(post, "Faction", value="Lantern Guild")
    assert post.get("Duty")[1].id == original.id
    post = await g.press(post, "Duty", value="Lamplighter", who="peer")
    assert g.shows("Spare Wick")
    await g.restart()
    post = await g.dead(post, "Motivation", "hero", True, value="Curiosity")
    post = await g.press(post, "Demeanour", value="Playful")
    post = await g.press(post, "Extra Boons", value="Signal Bell")
    post = await g.press(post, "Done with Boons")
    await g.press(post, "GM view")
    assert g.shows("current GM")
    post = await g.press(post, "GM view", who=GM)
    post = await g.press(post, "Liabilities", value="Brass Shadow", who=GM)
    hidden(g)
    post = await g.press(post.private(), "Skip this one", who=GM)
    hidden(g)
    post = await fill(g, post, "Public background", "Harbour", who="hero")
    post = await g.press(post, "GM view", who=GM)
    assert g.shows("Orchard -2")
    post = await g.press(post, "Accept rows", who=GM)
    hidden(g)
    assert g.shows("Party’s turn · Payment grade")
    assert post.get("GM view")[1].id == original.id
    post = await g.press(post, "Payment grade", value="Tin", who="peer")
    post = await fill(g, post, "Name", "Robin", who="peer")
    post = await g.press(post, "GM view", who=GM)
    post = await g.press(await g.press(post, "Finish", who=GM), "Confirm", who=GM)
    hidden(g)
    assert g.shows("finished the patron")
    assert post.get("View patron")[1].id != original.id
    post = await g.dead(post, "View patron", "hero", True)
    shown = str(g.line["messages"])
    assert "Robin" in shown and "Lantern Guild +3" in shown and "Orchard" not in shown
    await g.press(post, "History")
    assert not g.shows("Brass Shadow")
    await g.cmd("patron", action="create")
    assert g.shows("already has")


async def solo(g):
    """No cast. The GM edits a live number without moving the starting snapshot."""
    await start(g)
    post = await g.cmd("patron", action="private", who=GM)
    for key, value in CHOICES:
        post = await g.press(post, key, who=GM, value=value)
        hidden(g)
        assert all("Lantern Guild" not in str(m) for m in g.line["messages"] if not m["private"])
    post = (await fill(g, post, "Public background", "Beacon")).private()
    post = (await g.press(post, "Accept rows", who=GM)).private()
    post = await g.press(post, "Payment grade", who=GM, value="Tin")
    post = await fill(g, post, "Name", "Robin")
    result = await g.press(await g.press(post, "Finish", who=GM), "Confirm", who=GM)
    hidden(g)
    assert result.has("View patron")
    post = await g.press(result.private(), "Choose a step", value="influence", who=GM)
    form = await g.press(post, ROW, value="0", who=GM)
    await g.fill(form, "Lantern Guild", "-8", "Violet", "", who=GM)
    assert g.shows("from -7 to 7")
    form = await g.press(post, ROW, value="0", who=GM)
    post = await g.fill(form, "Lantern Guild", "-6", "Violet", "Ink", who=GM)
    hidden(g)
    post = await g.press(post, "Choose a step", value="name", who=GM)
    post = (await fill(g, post, "Name", "Lark")).private()
    assert g.shows("Name · Lark")
    await g.press(post, "History", who=GM)
    assert g.shows("Violet")
    await g.cmd("gm invite", player=SimpleNamespace(id=g.uid("hero"), bot=False), who=GM)
    await g.cmd("campaign join", sheet=str(g.number("Amber")))
    post = await g.press(result, "View patron")
    shown = str(g.line["messages"])
    assert "Lark" in shown and "Lantern Guild +3" in shown and "-6" not in shown
    post = await g.press(post, "History")
    while True:
        shown = str(g.line["messages"])
        assert all(word not in shown for word in ("Violet", "Ink", "Brass Shadow", "Bent Key", "-6"))
        if not post.has("Next") or post.get("Next")[2].disabled:
            break
        post = await g.press(post, "Next")


async def takeover(g):
    await start(g, ("hero", "Amber"))
    post = await g.cmd("patron", action="create")
    post = await g.press(post, "Faction", value="Lantern Guild")
    post = await g.press(post, "Duty", value="Lamplighter")
    form = await g.press(post, "Write your own")
    post = await g.press(post, "Choose a step", value="duty")
    await g.cmd("patron", action="create", who=GM)
    assert g.shows("already has")
    gm = await g.press(post, "GM view", who=GM)
    ask = await g.press(gm, "Take over privately", who=GM)
    gm = await g.dead(ask, "Confirm", GM, True, elapsed=901)
    assert gm.private().has("Take over privately") and all(m["private"] for m in g.line["messages"])
    await g.restart()
    gm = await g.dead(gm, "History", GM, True)
    assert gm.private().has("Motivation") and all(m["private"] for m in g.line["messages"])
    ask = await g.press(gm, "Take over privately", who=GM)
    gm = await g.press(ask, "Confirm", who=GM)
    await g.fill(form, "Unsent")
    assert g.shows("Unsent") and g.shows("working in private")
    await g.press(post, "Duty", value="Glassblower")
    assert g.shows("working in private")
    gm = await g.dead(post, "Duty", GM, True, value="Glassblower")
    assert gm.private().has("Motivation") and not g.shows("working in private")
    await g.cmd("patron")
    assert g.shows("working in private")
    await g.restart()
    gm = await g.cmd("patron", who=GM)
    for key, value in CHOICES[2:]:
        gm = await g.press(gm, key, value=value, who=GM)
        hidden(g)
    gm = await fill(g, gm, "Public background", "Bridge")
    gm = await g.press(gm, "Accept rows", who=GM)
    gm = await g.press(gm, "Payment grade", value="Tin", who=GM)
    gm = await fill(g, gm, "Name", "Reed")
    gm = await g.press(gm, "Finish", who=GM)
    await g.press(gm, "Confirm", who=GM)
    hidden(g)
    assert g.shows("finished the patron")


async def delivery(g, failure):
    await start(g)
    action = dict(command="patron", options={"action": "create"}, channel_failure="refused")
    if failure:
        action["refuse_once"] = "followup"
    post = await g.perform(GM, action)
    if failure:
        assert g.shows("couldn’t update") and not g.shows("Check the shared screen")
        assert len({m["post"] for m in g.line["messages"] if m.get("content")}) == 1
        post = await g.cmd("patron", who=GM)
    assert post.has("Faction") and g.last("im_patrons", "revision") == 1


async def relink(g):
    await start(g)
    old = await g.cmd("patron", who=GM, action="private")
    await g.cmd("gm channel", link=False, who=GM)
    await g.cmd("campaign create", name="Dawn", who=GM)
    await g.cmd("patron", who=GM, action="private")
    await g.press(old, "Faction", who=GM, value="Orchard")
    assert g.shows("linked to this campaign")
    assert g.last("im_patrons", "revision") == 1


async def access(g):
    await start(g, ("hero", "Amber"))
    post = await g.cmd("patron", action="create")
    await g.press(post, "Faction", who="peer", value="Orchard")
    assert g.shows("active cast")
    await g.cmd("patron", action="private")
    assert g.shows("current GM")
    g.at(930)
    await g.cmd("campaign create", name="East", who="peer")
    g.at(965)
    await g.cmd("patron", who="peer")
    assert g.shows("active cast")
    peer = SimpleNamespace(id=g.uid("peer"), bot=False)
    await g.cmd("gm assistant", player=peer, enabled=True, who=GM)
    gm = await g.press(post, "GM view", who="peer")
    ask = await g.press(gm, "Take over privately", who="peer")
    await g.cmd("gm assistant", player=peer, enabled=False, who=GM)
    await g.press(ask, "Confirm", who="peer")
    assert g.shows("current GM")
    await g.press(gm, "History", who="peer")
    assert g.shows("current GM")
    await g.dead(gm, "History", "peer", True)
    assert g.shows("Use /patron here to open the latest screen.") and not g.shows("GM only")
    await g.press(await g.cmd("gm end", who=GM), "Confirm", who=GM)
    await g.press(post, "Faction", value="Orchard")
    assert g.shows("has ended")
    await g.cmd("campaign create", name="West", who=GM)
    await g.press(post, "History")
    assert g.shows("has ended")


def pick(g, post, key, value):
    control = post.get(key)
    return dict(press=g.address(*control), choose=screens.choices(control[2], value))


async def race(g):
    await start(g, ("hero", "Amber"), ("peer", "Birch"))
    post = await g.cmd("patron", action="create")
    post = await g.perform("hero", dict(**pick(g, post, "Faction", "Lantern Guild"), overlap_edit=True,
                                         overlap=dict(actor="peer", **pick(g, post, "Faction", "Orchard"))))
    assert g.shows("patron changed") and g.last("im_patrons", "revision") == 2
    assert all("<@872>" in str(m["embeds"]) and "Lantern Guild" in m["content"]
               for m in g.line["messages"] if m.get("embeds"))
    assert post.has("Faction")
    post = await g.press(post, "Choose a step", value="duty")
    post = await g.press(post, "Duty", value="Lamplighter")
    form = await g.press(post, "Write your own", who="peer")
    await g.press(post, "Motivation", value="Shelter")
    post = await g.fill(form, "Lost words", who="peer")
    assert g.shows("Lost words") and post.has("Motivation")
    assert all("Lost words" not in str(m) for m in g.line["messages"] if not m.get("private"))
    assert g.shows("Shelter")
    form = await g.press(post, "Write your own")
    await g.dead(form, "form", "hero", True, fields={"#0": "Carry this back"})
    assert g.shows("Carry this back") and g.shows("/patron")


async def move(g):
    await start(g, ("hero", "Amber"))
    old = await g.cmd("patron", action="create")
    post = await g.cmd("patron")
    assert old.get("Faction")[1].id != post.get("Faction")[1].id and g.shows("closed")
    await g.press(old, "Faction", value="Orchard")
    assert g.shows("moved")
    for failure, key, value in ((True, "Faction", "Lantern Guild"), ("forbidden", "Duty", "Lamplighter")):
        previous = post.get(key)[1].id
        post = await g.perform("hero", dict(**pick(g, post, key, value), fail_edit=failure))
        assert post.get("GM view")[1].id != previous and g.shows(value)
    assert g.last("im_patrons", "revision") == 3


async def corrections(g):
    """A path pick can go without costing the other extras. History states the reset."""
    await start(g, ("hero", "Amber"), ("peer", "Birch"))
    post = await g.cmd("patron", action="create")
    for key, value in (("Faction", "Quarry"), ("Duty", "Carver"), ("Philosophy", "Stone")):
        post = await g.press(post, key, value=value)
    assert g.shows("Philosophy · Stone")
    post = await g.press(post, "Demeanour", value="Playful")
    assert post.get("Done with Boons")[2].disabled
    for name in ("Dividend", "Signal Bell", "Secret Path"):
        post = await g.press(post, "Extra Boons", value=name)
    post = await g.press(post, "Remove a choice", value="0")
    assert g.shows("Removed · Dividend") and not post.has("Confirm") and not g.shows("private part")
    assert post.get("Done with Boons")[2].disabled
    assert [o.label for o in post.get("Remove a choice")[2].options] == ["1 · Signal Bell", "2 · Secret Path"]
    history = await g.press(post, "History")
    assert g.shows("Removed · Dividend") and not g.shows("Cleared") and g.shows("Philosophy · Stone")
    post = await g.press(history, "Back")
    gm = await g.press(post, "GM view", who=GM)
    await g.press(gm, "History", who=GM)
    assert g.shows("Removed · Dividend") and not g.shows("Cleared")
    post = await g.press(post, "Choose a step", value="faction")
    ask = await g.press(post, "Faction", value="Orchard")
    assert g.shows("Duty Boon") and g.shows("Philosophy") and not g.shows("private part")
    await g.press(ask, "Confirm", who="peer")
    assert g.shows("Only the person")
    post = await g.press(ask, "Confirm")
    assert post.has("Duty") and "Playful" in str(g.line["messages"])


RESOLVE = "Resolve the flagged rows before accepting or finishing."


async def revised(g, *, place=None, stop=False):
    if place is None:
        await start(g, ("hero", "Amber"))
        who = "hero"
    else:
        g.at(place)
        await g.cmd("campaign create", name=f"Bell {place}", who=GM)
        who = GM
    post = await g.cmd("patron", action="create", who=who)
    for key, value in CHOICES[:6]:
        post = await g.press(post, key, value=value, who=who)
    gm = await g.press(post, "GM view", who=GM)
    post = await g.press(gm, "Liabilities", value="Brass Shadow", who=GM)
    hidden(g)
    post = await g.press(post, "Choose a step", value="boons", who=who)
    post = await g.press(post, "Extra Boons", value="Dividend", who=who)
    post = await g.press(post, "Done with Boons", who=who)
    gm = await g.press(post, "GM view", who=GM)
    assert "Brass Shadow" in str(g.line["messages"]) and g.shows("2 left")
    for _ in range(2):
        gm = await g.press(gm.private(), "Skip this one", who=GM)
    post = await fill(g, gm, "Public background", "Wick", who=who)
    gm = await g.press(post, "GM view", who=GM)
    gm = await g.fill(await g.press(gm, ROW, value="1", who=GM), "Orchard", "2", "Violet", "Ink", who=GM)
    post = await g.press(gm.private(), "Accept rows", who=GM)
    post = await g.press(post, "Payment grade", value="Tin", who=who)
    post = await fill(g, post, "Name", "Robin", who=who)
    post = await g.press(post, "Choose a step", value="boons", who=who)
    post = await g.press(post, "Extra Boons", value="Secret Path", who=who)
    post = await g.press(post, "Done with Boons", who=who)
    gm = await g.press(post, "GM view", who=GM)
    gm = (await g.press(gm, "Skip this one", who=GM)).private()
    assert gm.get("Accept rows")[2].disabled and gm.get("Finish")[2].disabled and g.shows("Check row 3")
    if stop:
        return gm
    gm = await g.press(gm, RESOLVE, value="use:2", who=GM)
    gm = await g.fill(await g.press(gm.private(), ROW, value="2", who=GM), "Orchard", "4", "Violet", "", who=GM)
    post = await g.press(gm.private(), "Accept rows", who=GM)
    post = await g.press(post, "Choose a step", value="boons")
    ask = await g.press(post, "Remove a choice", value="2")
    assert g.shows("private part")
    post = await g.press(ask, "Confirm")
    post = await g.press(post, "Done with Boons")
    gm = await g.press(post, "GM view", who=GM)
    assert g.shows("Check row 3 · Empty") and gm.get("Accept rows")[2].disabled and gm.get("Finish")[2].disabled
    gm = await g.press(gm, RESOLVE, value="use:2", who=GM)
    gm = await g.press(gm.private(), "Accept rows", who=GM)
    ask = await g.press(gm.private(), "Finish", who=GM)
    await g.press(ask, "Confirm", who=GM)
    hidden(g)
    shown = str([m for m in g.line["messages"] if not m.get("private")])
    assert "Orchard +2" in shown and "+4" not in shown and "Secret Path" not in shown


async def reset_buttons(g, key):
    places = iter((965, 930))

    async def reach(g):
        place = next(places)
        if key == RESOLVE:
            return await revised(g, place=place, stop=True)
        g.at(place)
        await g.cmd("campaign create", name=f"Leaf {place}", who=GM)
        post = await g.cmd("patron", action="create", who=GM)
        for field, value in CHOICES[:6]:
            post = await g.press(post, field, value=value, who=GM)
        if key == "Faction":
            post = await g.press(post, "Choose a step", value="faction", who=GM)
            return await g.press(post, "Faction", value="Orchard", who=GM)
        post = await g.press(post, "Choose a step", value="boons", who=GM)
        post = await g.press(post, "Extra Boons", value="Dividend", who=GM)
        ask = await g.press(post, "Remove a choice", value="0", who=GM)
        assert g.shows("the GM’s private part (any choices that no longer fit)")
        return ask

    await five(g, reach, "Confirm" if key == "Faction" else key, owner=GM, value="keep:2" if key == RESOLVE else None)




ROW = "Live Influence · Choose a row to edit"
CHOICES = (("Faction", "Lantern Guild"), ("Duty", "Lamplighter"), ("Motivation", "Shelter"),
           ("Demeanour", "Patient"), ("Extra Boons", "Signal Bell"), ("Done with Boons", None),
           ("Liabilities", "Brass Shadow"), ("Skip this one", None))


async def controls(g, key, value, form):
    """Repeat and restart a control on two independent copies, including a press by a stranger."""
    places = iter((965, 930))

    async def reach(g):
        place = next(places)
        g.at(place)
        await g.cmd("campaign create", name=f"Wick {place}", who=GM)
        post = await g.cmd("patron", action="create", who=GM)
        if key == "GM view":
            return post
        if key == "Philosophy":
            post = await g.press(post, "Faction", value="Quarry", who=GM)
            return await g.press(post, "Duty", value="Carver", who=GM)
        post = await g.press(post, "GM view", who=GM)
        if key == "Take over privately":
            return post
        if key == "Take":
            return await g.press(post, "Take over privately", who=GM)
        if key in ("GM notes", "More GM notes"):
            return await g.press(post, "Choose a step", who=GM, value="notes" if key == "GM notes" else "notes2")
        if key in ("notes", "notes2"):
            post = await g.press(post, "Choose a step", who=GM, value=key)
            return await g.press(post, "GM notes" if key == "notes" else "More GM notes", who=GM)
        for field, choice in CHOICES:
            if key == field or key == "Choose a step":
                break
            if key == "Remove a choice" and field == "Done with Boons":
                break
            if key == "Write your own" and field == "Motivation":
                break
            post = (await g.press(post, field, who=GM, value=choice)).private()
        else:
            if key in ("History", "Next", "Previous", "Back"):
                if key != "History":
                    post = await g.press(post, "History", who=GM)
                if key == "Previous":
                    post = await g.press(post, "Next", who=GM)
            elif key != "Public background":
                post = (await fill(g, post, "Public background", "Beacon")).private()
                if key not in ("Accept rows", ROW):
                    post = (await g.press(post, "Accept rows", who=GM)).private()
                    if key != "Payment grade":
                        post = (await g.press(post, "Payment grade", value="Tin", who=GM)).private()
                        if key != "Name":
                            post = (await fill(g, post, "Name", "Lark")).private()
                            if key != "Finish":
                                post = await g.press(post, "Finish", who=GM)
                                if key == "View patron":
                                    post = await g.press(post, "Confirm", who=GM)
        if form:
            return await g.press(post, key, who=GM, value=value)
        return post

    if form:
        await five_forms(g, reach, form, owner=GM)
    else:
        await five(g, reach, "Confirm" if key == "Take" else key, owner=GM, value=value)


def register(add):
    add("party", party)
    add("solo", solo)
    add("access", access)
    add("takeover", takeover)
    add("race", race)
    add("move", move)
    add("corrections", corrections)
    add("revised", revised)
    add("resolve", reset_buttons, RESOLVE)
    add("reset", reset_buttons, "Confirm")
    add("reset_faction", reset_buttons, "Faction")
    add("relink", relink)
    add("fallback", delivery, False)
    add("refused", delivery, True)
    for key, value in (*CHOICES, ("Philosophy", "Stone"), ("Payment grade", "Tin"), ("Choose a step", "faction"), (ROW, "0"), ("Remove a choice", "0")):
        add("pick." + key.split()[0].lower(), controls, key, value, ())
    for key in ("GM notes", "More GM notes", "GM view", "History", "Next", "Previous", "Back", "Take over privately",
                "Take", "Public background", "Write your own", "Accept rows", "Name", "Finish", "Confirm", "View patron"):
        add("press." + key.lower().replace(" ", "_"), controls, key, None, ())
    for key in ("Public background", "Write your own", "Name", "notes", "notes2", ROW):
        add("form." + key.split()[0].lower(), controls, key, "0" if key == ROW else None,
            ("Lantern Guild", "-2", "Violet", "Ink") if key == ROW else ("Grove",))
