"""Patron knowledge through the real offline controls, including retained private buttons."""
from cases.im_campaign import player
from cases.im_controls import five
from cases.im_patron import GM, ROW, start
from cases.im_patron_sheet import PARTY, create, finish, private, upload

MOVE = "Move row"
TARGET = "Move to an empty row or swap with a filled row"
PICK = "Choose a row to share"
ON = "Players follow this row · Turn on"
OFF = "Players follow this row · Turn off"
ENTRY = "Choose a Liability to reveal"
DAY = "Show daily pay first"
MISSION = "Show mission pay first"
LINK = "Open /patron"


def public(g):
    text = str([m for m in g.line["messages"] if not m.get("private")])
    assert all(marker not in text for marker in ("Thorns", "Raven", "Quill", "Violet", "Ink", "-6"))
    return text


async def change(g, post, value):
    form = await choose(g, post, ROW, 0, who=GM)
    return await g.fill(form, "Orchard", value, "Violet", "Ink", who=GM)


def announcement(g):
    edit, notice = [m for m in g.line["messages"] if not m.get("private") and m.get("content")]
    assert edit["kind"] == "edit" and notice["kind"] == "channel"
    assert notice["content"] == edit["content"] and not notice["embeds"] and not notice["controls"]


async def replacement(g):
    choice = await choose(g, await grid(g), PICK, 10)
    await g.click(choice.get("Reveal now"), "Reveal now", GM, fail_edit=True)
    board, = [m for m in g.line["messages"] if not m.get("private") and m.get("content")]
    assert board["kind"] == "channel" and board["embeds"] and "Thorns contact -6" in board["content"]


async def retry_notice(g):
    await grid(g)
    slots = iter((10, 1))

    async def reach(g):
        slot = next(slots)
        board = await g.cmd("patron")
        post = await g.press(board, "GM view", who=GM)
        post = await g.press(post, "Choose a step", value="influence", who=GM)
        if slot == 1:
            post = await edit(g, post, slot, "Oak", 1)
        choice = await choose(g, post, PICK, slot)
        failed = await g.perform(GM, dict(press=g.address(*choice.get("Reveal now")), channel_failure="refused"))
        assert "standing with" in channel(g) and failed.has("Post again")
        assert not any(m["kind"] == "channel" for m in g.line["messages"])
        return failed

    failed = await reach(g)
    revision = g.last("im_patrons", "revision")
    await g.press(failed, "Post again", who="peer")
    private(g)
    await g.press(failed, "Post again", who=GM)
    sent, = [m for m in g.line["messages"] if m["kind"] == "channel"]
    assert "Thorns contact -6" in sent["content"] and g.last("im_patrons", "revision") == revision
    await g.press(failed, "Post again", who=GM)
    private(g)
    await g.restart(failed, "Post again", who=GM)
    await g.restart(await reach(g), "Post again", who=GM)


async def play(g):
    await start(g, ("hero", "Amber"))
    sheet = g.number("Amber")
    assert not (await g.cmd("sheet", sheet=sheet)).has(LINK)
    board = await finish(g, await create(g))
    assert "Orchard +3" in public(g) and "76 per successful mission" in public(g)
    post = await g.press(board.private(), "Choose a step", value="influence", who=GM)
    post = await change(g, post, "-4")
    assert "Orchard +3" in public(g) and "-4" not in public(g) and "updated the patron." in public(g)
    pick = await choose(g, post, PICK, 0, who=GM)
    post = await g.press(pick, "Reveal now", who=GM)
    announcement(g)
    assert "standing with Orchard -4" in public(g)
    await g.press(pick, "Reveal now", who=GM)
    private(g)
    assert g.shows("already knows")
    await g.restart()
    post = await g.dead(post.private(), "Choose a step", GM, True, value="influence")
    post = await g.press(post, "Choose a step", value="influence", who=GM)
    post = await choose(g, post, PICK, 0, who=GM)
    post = await g.press(post, ON, who=GM)
    announcement(g)
    assert "follow Orchard -4" in public(g)
    post = await change(g, post, "2")
    announcement(g)
    assert "standing with Orchard +2" in public(g)
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
    board = await g.cmd("patron")
    post = await g.press(board, "GM view", who="peer")
    post = await g.press(post, "Choose a step", value="influence", who="peer")
    post = await choose(g, post, PICK, 0, who="peer")
    post = await g.press(post, OFF, who="peer")
    assert "keep the last value" in public(g)
    kept = await choose(g, post, PICK, 10, who="peer")
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=False, who=GM)
    await g.press(kept, "Reveal now", who="peer")
    private(g)
    assert g.shows("current GM") and not g.shows("Thorns")
    # Keep the five states together across the linked reader, sheet, PDF, roll and /rolls.
    post = await g.press(board, "GM view", who=GM)
    post = await g.press(post, "Choose a step", value="influence", who=GM)
    post = await edit(g, post, 1, "Harbour", 1)
    post = await share(g, post, 1, ON)
    post = await edit(g, post, 2, "Birch", 3)
    post = await share(g, post, 2, "Reveal now")
    post = await edit(g, post, 2, "Hidden Grove", -5)
    post = await edit(g, post, 3, "Pine", -1)
    post = await share(g, post, 3, "Reveal now")
    ask = await edit(g, post, 3)
    await g.press(ask, "Confirm", who=GM)
    page = await g.cmd("sheet", sheet=sheet)
    assert g.shows("Lark · Lantern Guild")
    reader = await g.press(page, LINK)
    assert "Orchard +2" in str(g.line["messages"]) and "Thorns" not in str(g.line["messages"])
    shown = str(g.line["messages"])
    assert all(x in shown for x in ("Harbour +1", "Following", "Birch +3"))
    assert not any(x in shown for x in ("Pine", "Hidden Grove", "Thorns"))
    await g.press(reader, "History")
    assert g.shows("Pine -1") and not g.shows("Thorns") and not g.shows("Hidden Grove")
    await g.press(reader, "Sheet (PDF)")
    private(g)
    assert any(m.get("files") for m in g.line["messages"])
    await g.cmd("test", sheet=sheet, subject="Spark", feed=(8, 6))
    assert not g.shows("Thorns")
    await g.cmd("rolls")
    assert not g.shows("Thorns")
    await g.press(await g.cmd("campaign leave"), "Confirm")
    assert not (await g.cmd("sheet", sheet=sheet)).has(LINK) and not g.shows("Lark")
    await g.press(page, LINK)
    assert not g.shows("Orchard")


async def remove_control(g, entry):
    places = iter((965, 930))

    async def reach(g):
        place = next(places)
        g.at(place)
        await g.cmd("campaign create", name=f"Garden {place}", who=GM)
        post = (await finish(g, await create(g))).private()
        if not entry:
            post = await g.press(post, "Choose a step", value="influence", who=GM)
            return await edit(g, post, 0)
        post = await g.press(post, "Choose a step", value="liabilities", who=GM)
        post = await g.press(post, ENTRY, who=GM)
        post = await g.press(post, ENTRY, value="0", who=GM)
        post = await g.press(post, "Reveal", who=GM)
        post = await g.press(post.private(), "Back", who=GM)
        return await g.press(post, "Remove a choice", value="0", who=GM)

    await five(g, reach, "Confirm", owner=GM)


async def controls(g, key):
    places = iter((965, 930))

    async def reach(g):
        place = next(places)
        g.at(place)
        await g.cmd("campaign create", name=f"Wind {place}", who=GM)
        post = (await finish(g, await create(g))).private()
        if key == LINK:
            character = g.sheet(name=f"Fern{place}")
            await g.cmd("gm invite", player=player(g), who=GM)
            await g.cmd("campaign join", sheet=str(character))
            return await g.cmd("sheet", sheet=character)
        step = "payment" if key in (DAY, MISSION) else "liabilities" if key in (ENTRY, "Reveal", "entry") else "influence"
        post = await g.press(post, "Choose a step", value=step, who=GM)
        if key == MISSION:
            return await g.press(post, DAY, who=GM)
        if key in ("Reveal", "entry"):
            post = await g.press(post, ENTRY, who=GM)
            if key == "Reveal":
                return await g.press(post, ENTRY, value="0", who=GM)
        if key in ("Reveal now", ON, OFF, MOVE, TARGET):
            post = await choose(g, post, PICK, 10, who=GM)
            if key == TARGET:
                return await g.press(post, MOVE, who=GM)
            if key == OFF:
                return await g.press(post, ON, who=GM)
        return post

    await five(g, reach, ENTRY if key == "entry" else key, owner="hero" if key == LINK else GM,
               value="1" if key == PICK else "0" if key in ("entry", TARGET) else None)


async def grid(g):
    await start(g, ("hero", "Amber"))
    post = await finish(g, await create(g))
    return await g.press(post.private(), "Choose a step", value="influence", who=GM)


def row_value(post, key, slot, kind="Faction"):
    prefix = f"{slot+1} · " if key == PICK else f"Row {slot+1}"
    return next(o.value for o in post.get(key)[2].options
                if (o.label.startswith(prefix) if key == PICK else o.label in (prefix, prefix + " · " + kind)))


async def choose(g, post, key, slot, who=GM, kind="Faction"):
    return await g.press(post, key, value=row_value(post, key, slot, kind), who=who)


async def edit(g, post, slot, name="", number="", contact="", *, kind="Faction"):
    form = await choose(g, post, ROW, slot, kind=kind)
    return await g.fill(form, name, str(number), contact, "", who=GM)


async def share(g, post, slot, action):
    chosen = await choose(g, post, PICK, slot)
    return await g.press(chosen, action, who=GM)


def channel(g):
    return str([m for m in g.line["messages"] if not m.get("private")])


async def identities(g):
    first = await grid(g)
    post = await edit(g, first, 0, "Grove", 3)
    assert "Orchard +3" in channel(g) and "Grove" not in channel(g)
    fresh = await choose(g, first, PICK, 0, who=GM)
    assert g.shows("Check the updated step") and fresh.has(PICK)
    post = await share(g, fresh, 0, "Reveal now")
    assert "Grove +3" in channel(g) and "Orchard" not in channel(g)
    post = await share(g, post, 0, ON)
    post = await edit(g, post, 0, "Orchard", 3)
    assert "standing with Grove is now Orchard +3" in channel(g)
    post = await edit(g, post, 1, "Orchard", 4, "Quill", kind="Contact")
    assert "contact +4" not in channel(g)
    post = await share(g, post, 1, ON)
    assert "Orchard contact +4" in channel(g)
    post = await g.press(post.private(), MOVE, who=GM)
    post = await g.press(post, TARGET, value="0", who=GM)
    assert "Orchard contact +4" in channel(g)
    post = await edit(g, post, 0, "Orchard", 6, "Quill")
    assert "standing with Orchard contact +6" in channel(g)
    post = await g.press(post.private(), MOVE, who=GM)
    post = await g.press(post, TARGET, value="1", who=GM)
    post = await share(g, post, 1, OFF)
    post = await edit(g, post, 1, "Thorns", 5, "Quill")
    post = await share(g, post, 0, OFF)
    post = await edit(g, post, 0, "Orchard", -3)
    post = await share(g, post, 0, "Reveal now")
    assert "Orchard contact +6" in channel(g) and "Thorns" not in channel(g)
    ask = await edit(g, post, 1)
    private(g)
    assert g.shows("removes Orchard contact +6")
    post = await g.press(ask, "Confirm", who=GM)
    assert "contact +6" not in channel(g)
    post = await edit(g, post, 1, "Orchard", -7)
    assert "-7" not in channel(g)
    post = await share(g, post, 1, ON)
    assert "Orchard -7" in channel(g) and "contact" not in channel(g)
    ask = await edit(g, post, 1)
    assert g.shows("stops following")
    post = await g.press(ask, "Confirm", who=GM)
    assert "no longer follow Orchard" in channel(g) and "-7" not in channel(g)
    await g.press(await g.press(post, "View patron"), "History")
    assert g.shows("Orchard -7")


async def imports(g):
    post = await grid(g)
    post = await edit(g, post, 1, "Orchard", -2)
    post = await share(g, post, 0, ON)
    same = {"FACTION 2": "Orchard", "INFL 2": "-2"}
    rev = g.last("im_patrons", "revision")
    ask = await upload(g, same)
    assert g.shows("Nothing changed")
    await g.press(ask, "Confirm", who=GM)
    private(g)
    assert g.last("im_patrons", "revision") == rev
    ask = await upload(g, {**same, "INFL 11": "-7"})
    assert not g.shows("stops following")
    post = await g.press(ask, "Confirm", who=GM)
    assert "updated the patron." in public(g) and "Following" in public(g) and "-7" not in public(g)
    post = await g.press(post.private(), "Choose a step", value="influence", who=GM)
    ask = await edit(g, post, 1)
    assert g.shows("It was never shown.")
    post = await g.press(ask, "Confirm", who=GM)
    # A contact with the same label cannot take over a removed faction's switch.
    ask = await upload(g, {"FACTION 1": "", "INFL 1": "", "FACTION 11": "Orchard"})
    assert g.shows("Players follow Orchard +3") and g.shows("stops following")
    post = await g.press(ask, "Confirm", who=GM)
    assert "-6" not in channel(g) and "Following" not in channel(g)
    post = await g.press(post.private(), "Choose a step", value="influence", who=GM)
    post = await share(g, post, 10, "Reveal now")
    assert "Orchard contact -6" in channel(g)
    post = await edit(g, post, 0, "Orchard", 3)
    post = await share(g, post, 0, ON)
    moved = {"FACTION 11": "Orchard", "INFL 11": "+3", "CONTACTS 11": "", "INTEL 11": "",
             "INFL 1": "-6", "CONTACTS 1": "[contact] Quill", "INTEL 1": "Raven"}
    ask = await upload(g, moved)
    post = await g.press(ask, "Confirm", who=GM)
    assert "Following" in channel(g) and "Orchard contact -6" in channel(g)
    ask = await upload(g, {**moved, "INFL 11": "+5"})
    assert g.shows("Confirm will announce Orchard +5")
    post = await g.press(ask, "Confirm", who=GM)
    assert "standing with Orchard +5" in channel(g) and "contact +5" not in channel(g)
    post = await g.press(post.private(), "Choose a step", value="influence", who=GM)
    await share(g, post, 10, OFF)
    assert "keep the last value shown for Orchard." in channel(g)


async def older(g):
    await grid(g)
    g.fixture("old_patron", "creation")
    board = await g.cmd("patron")
    assert "Orchard contact +4 · At creation" in channel(g) and "Lost +1" in channel(g)
    post = await g.press(board, "GM view", who=GM)
    post = await g.press(post, "Choose a step", value="influence", who=GM)
    picked = await choose(g, post, PICK, 1, who=GM)
    assert picked.get("Reveal now")[2].disabled
    post = await edit(g, picked, 1, "Orchard", 5, "Quill")
    post = await share(g, post, 1, "Reveal now")
    assert "Orchard +3" in channel(g) and "Orchard contact +5" in channel(g) and "Lost +1" in channel(g)
    post = await share(g, post, 0, ON)
    post = await share(g, post, 1, ON)
    g.fixture("old_patron", "notes")
    board = await g.cmd("patron")
    assert channel(g).count("Following") == 2
    g.fixture("old_patron", "row")
    board = await g.cmd("patron")
    assert "-7" not in channel(g) and channel(g).count("Following") == 1
    post = await g.press(board, "GM view", who=GM)
    assert g.shows("Following paused for Orchard.")
    post = await g.press(board, "GM view", who=GM)
    assert not g.shows("Following paused")
    await g.press(post, "History", who=GM)
    assert g.shows("Following paused")
    post = await g.press(board, "View patron")
    await g.press(post, "History")
    assert not g.shows("Following paused") and not g.shows("-7")


async def overflow(g):
    await grid(g)
    g.fixture("old_patron", "full")
    board = await g.cmd("patron")
    post = await g.press(board, "GM view", who=GM)
    post = await g.press(post, "Choose a step", value="influence", who=GM)
    post = await share(g, post, 0, "Reveal now")
    reader = await g.press(post, "View patron")
    text = str(g.line["messages"])
    assert all(f"Past {i} +2" in text for i in range(11)) and "Orchard +3" in text
    await g.press(reader, "Sheet (PDF)")
    assert g.shows("Outside the eleven Influence boxes · Orchard +3")
    assert not g.shows("Thorns")


async def revoke(g):
    await grid(g)
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
    board = await g.cmd("patron")
    post = await g.press(board, "GM view", who="peer")
    post = await g.press(post, "Choose a step", value="influence", who="peer")
    post = await choose(g, post, PICK, 10, who="peer")
    g.fixture("remove_assistant")
    await g.press(post, "Reveal now", who="peer")
    assert "Thorns contact -6" in channel(g) and g.shows("post was updated")
    await g.press(post, "Reveal now", who="peer")
    private(g)
    assert g.shows("current GM") and not g.shows("Thorns")


async def discoveries(g):
    post = await grid(g)
    for index in ("0", "2"):
        post = await g.press(post.private(), "Choose a step", value="liabilities", who=GM)
        if index == "2":
            post = await g.press(post, "Liabilities", value="Bent Key", who=GM)
            post = await g.press(post.private(), "Choose a step", value="liabilities", who=GM)
        post = await g.press(post, ENTRY, who=GM)
        post = await g.press(post, ENTRY, value=index, who=GM)
        post = await g.press(post, "Reveal", who=GM)
        announcement(g)
        post = await g.press(post.private(), "Back", who=GM)
    post = await g.press(post.private(), "Choose a step", value="influence", who=GM)
    post = await share(g, post, 10, "Reveal now")
    ask = await upload(g, {**PARTY, "LIABILITIES": "Brass Shadow"})
    assert g.shows("Public fields only") and ask.has("Everything")
    post = await g.press(post.private(), "Choose a step", value="liabilities", who=GM)
    ask = await g.press(post, "Remove a choice", value="0", who=GM)
    assert g.shows("still see Brass Shadow")
    await g.press(ask, "Confirm", who=GM)
    assert "Brass Shadow (no longer current)" in channel(g)


async def assistant(g):
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
    board = await g.cmd("patron")
    post = await g.press(board, "GM view", who="peer")
    return await g.press(post, "Choose a step", value="influence", who="peer")


async def retained(g):
    post = await grid(g)
    other = await assistant(g)
    pick = await choose(g, post, PICK, 0, who=GM)
    move = await g.press(pick, MOVE, who=GM)
    form = await choose(g, pick, ROW, 0, who=GM)
    removal = await edit(g, pick, 0)
    direct = await edit(g, post, 0)
    other = await choose(g, other, PICK, 10, who="peer")
    swap = await g.press(other, MOVE, who="peer")
    swapped = await g.press(swap, TARGET, value="0", who="peer")
    revision = g.last("im_patrons", "revision")
    for panel, key, value in ((move, "Back", None), (removal, "Back", None), (direct, "Back", None),
                              (pick, ROW, row_value(pick, ROW, 10)),
                              (post, PICK, row_value(post, PICK, 0)), (pick, MOVE, None),
                              (pick, "Choose a step", "influence"),
                              (removal, "Confirm", None), (move, TARGET, "10"), (pick, ON, None)):
        fresh = await g.press(panel, key, value=value, who=GM)
        private(g)
        assert g.shows("Row 11 · Orchard +3") and g.shows("row changed")
        assert fresh.get("Reveal now")[2].disabled
    await g.fill(form, "Grove", "-3", "", "", who=GM)
    assert g.shows("Row 11 · Orchard +3") and g.shows("row changed") and g.shows("Grove")
    assert g.last("im_patrons", "revision") == revision
    await g.press(fresh, ON, who=GM)
    assert "follow Orchard +3" in public(g)
    current = await choose(g, swapped.private(), ROW, 10, who="peer")
    form = await choose(g, current, ROW, 10, who="peer")
    ask = await g.fill(form, "", "", "", "", who="peer")
    await g.press(ask, "Confirm", who="peer")
    dropped = await g.press(move, "Back", who=GM)
    assert g.shows("row changed") and dropped.get(ON)[2].disabled and dropped.get(MOVE)[2].disabled


async def changed(g):
    first = await change(g, await grid(g), "-4")
    pick = await choose(g, first, PICK, 0, who=GM)
    other = await assistant(g)
    form = await choose(g, other, ROW, 0, who="peer")
    other = await g.fill(form, "Orchard", "5", "", "", who="peer")
    other = await choose(g, other, PICK, 0, who="peer")
    shared = await g.press(other, "Reveal now", who="peer")
    assert "standing with Orchard +5" in public(g)
    revision = g.last("im_patrons", "revision")
    for action in ("Reveal now", ON):
        fresh = await g.press(pick, action, who=GM)
        private(g)
        assert g.shows("row changed") and not g.shows("already knows") and g.shows("Row 1 · Orchard +5")
        assert "Known to the table · Orchard +5" in str(g.line["messages"])
        assert g.last("im_patrons", "revision") == revision
    followed = await g.press(shared.private(), ON, who="peer")
    fresh = await g.press(fresh, ON, who=GM)
    assert fresh.has(OFF) and g.shows("row changed")
    form = await choose(g, followed.private(), ROW, 0, who="peer")
    await g.fill(form, "Grove", "5", "", "", who="peer")
    fresh = await g.press(fresh, OFF, who=GM)
    private(g)
    assert fresh.has(OFF) and g.shows("row changed") and g.shows("Row 1 · Grove +5")


async def notes(g):
    post = await grid(g)
    await assistant(g)
    post = await share(g, post, 0, ON)
    await share(g, post, 10, ON)
    ask = await upload(g, {"CONTACTS 1": "Vesper", "CONTACTS 11": "",
                           "FACTION 3": "Birch", "INFL 3": "-2", "CONTACTS 3": "Ink"}, who="peer")
    assert not g.shows("stops following") and g.shows("Vesper")
    board = await g.press(ask, "Confirm", who="peer")
    assert channel(g).count("Following") == 2 and "Vesper" not in channel(g)
    post = await g.press(board, "GM view", who=GM)
    post = await g.press(post, "Choose a step", value="influence", who=GM)
    post = await share(g, post, 2, "Reveal now")
    assert "standing with Birch -2" in channel(g)
    post = await edit(g, post, 10, "Thorns", -5)
    assert "standing with Thorns contact -5" in channel(g)
    await edit(g, post, 0, "Orchard", 4, "Vesper")
    assert "standing with Orchard +4" in channel(g)


async def draft_kinds(g):
    await start(g, ("hero", "Amber"))
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
    automatic = {**PARTY, "FACTION 1": "", "INFL 1": "", "LIABILITIES": "Brass Shadow\n-"}
    await g.press(await upload(g, automatic), "Confirm", who=GM)
    fields = {"FACTION 1": "Lantern Guild", "INFL 1": "+3", "CONTACTS 1": "Vesper",
              "FACTION 2": "Orchard", "INFL 2": "-2"}
    ask = await upload(g, {**automatic, **fields}, who="peer")
    post = await g.press(ask, "Confirm", who="peer")
    post = await g.press(post.private(), "Done with Boons", who="peer")
    post = await g.press(post, "Resolve the flagged rows before accepting or finishing.", value="keep:0", who="peer")
    post = await g.cmd("patron", who=GM)
    post = await edit(g, post, 2, "Birch", 2, "Quill")
    post = await edit(g, post, 3, "Grove", 1, kind="Contact")
    assert "contact · Grove · 1" in str(g.line["messages"]) and g.shows("To change kind")
    post = await g.press(post, "Accept rows", who=GM)
    ask = await g.press(post, "Finish", who=GM)
    assert all(g.shows(line) for line in ("Faction · Lantern Guild +3", "Faction · Birch +2", "Contact · Grove +1"))
    assert not g.shows("Orchard") and "contact notes" in str(g.line["messages"])
    await g.press(ask, "Confirm", who=GM)
    assert all(x in public(g) for x in ("Lantern Guild +3", "Birch +2", "Grove contact +1"))
    assert "Vesper" not in channel(g)


async def finish_revoked(g):
    await start(g, ("hero", "Amber"))
    post = await g.press(await create(g), "Done with Boons", who=GM)
    for i in (0, 1, 10):
        post = await g.press(post, "Resolve the flagged rows before accepting or finishing.", value=f"keep:{i}", who=GM)
    await g.press(post, "Accept rows", who=GM)
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
    ask = await g.press(await g.cmd("patron", who="peer"), "Finish", who="peer")
    g.fixture("remove_assistant")
    board = await g.press(ask, "Confirm", who="peer")
    assert "finished the patron." in public(g) and "Orchard +3" in public(g) and g.shows("post was updated")
    assert board.has("View patron")
    await g.press(ask, "Confirm", who="peer")
    private(g)
    assert g.shows("current GM")


async def gaps(g):
    await grid(g)
    g.fixture("old_patron", "gaps")
    other = await assistant(g)
    picked = await choose(g, other, PICK, 1, who="peer")
    assert picked.get("Reveal now")[2].disabled and g.shows("Row 2 · Orchard +3")
    board = await g.cmd("patron")
    post = await g.press(board, "GM view", who=GM)
    post = await g.press(post, "Choose a step", value="influence", who=GM)
    picked = await choose(g, post, PICK, 5, who=GM)
    assert picked.get("Reveal now")[2].disabled and g.shows("Row 6 · Orchard contact +4")
    post = await edit(g, picked, 5, "Orchard", 5)
    board = await share(g, post, 5, "Reveal now")
    await g.press(board, "View patron")
    text = str(g.line["messages"])
    assert text.count("Orchard contact") == 1 and "Orchard contact +5" in text
    assert "Orchard +3 · At creation" in text and "Lost +1 · At creation" in text


async def empty(g):
    post = await grid(g)
    revision = g.last("im_patrons", "revision")
    reply = await edit(g, post, 1)
    private(g)
    assert not reply.has("Confirm") and g.shows("already empty") and not g.shows("Your unsaved text")
    assert g.last("im_patrons", "revision") == revision


def register(add):
    add("replacement", replacement)
    for case in (retry_notice, retained, changed, notes, draft_kinds, finish_revoked, gaps, empty):
        add(case.__name__, case)
    for case in (identities, imports, older, overflow, revoke, discoveries):
        add(case.__name__, case)
    add("play", play)
    add("remove_row", remove_control, False)
    add("remove_entry", remove_control, True)
    for name, key in (("move", MOVE), ("target", TARGET), ("pick", PICK), ("now", "Reveal now"), ("on", ON), ("off", OFF), ("entries", ENTRY),
                      ("pick_entry", "entry"), ("publish", "Reveal"), ("day", DAY), ("mission", MISSION),
                      ("link", LINK)):
        add(name, controls, key)
