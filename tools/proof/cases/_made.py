"""Shared checks for addressed public posts, private GM reads and restart controls."""


def notified(g, who):
    """Exactly one new public message addresses the expected recipient."""
    sent = [m for m in g.line["messages"] if (m.get("mentions") or {}).get("users")]
    assert len(sent) == 1 and sent[0]["mentions"]["users"] == [g.uid(who)], g.line["messages"]
    assert f"<@{g.uid(who)}>" in sent[0]["content"], sent
    assert sent[0]["private"] is False and sent[0]["kind"] != "edit", sent


def private(g):
    messages = [m for m in g.line["messages"] if m["kind"] != "defer"]
    assert messages and all(m.get("private") for m in messages), messages
    return str(messages)


async def assistant_changes(g, role, gm, who, target):
    """Post exactly once per change and keep repeats private."""
    for enabled in (True, False):
        await g.cmd(role + " assistant", target, enabled, who=gm)
        notified(g, who)
        private_reply, public = g.line["messages"]
        assert private_reply["private"] and private_reply["content"] == public["content"]
        await g.restart()
        await g.cmd(role + " assistant", target, enabled, who=gm)
        private(g)
        assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])


async def standing_elsewhere(g, role, gm, campaign, sheet, *, side, menu, confirm="Confirm", revoked="revoked"):
    """The GM works outside the linked room. Only the affected player gets a ping there."""
    room = g.ch
    assert side != room
    player = {"user": g.uid("hero")}

    def check(word):
        notified(g, "hero")
        reply, post = g.line["messages"]
        assert reply["private"] and reply["channel"] == side and reply["to"] == g.line["actor"]
        assert post["kind"] == "channel" and post["channel"] == room and post["to"] == "everyone"
        assert post["mentions"] == {"parse": [], "users": [player["user"]]}
        assert word in reply["content"] and word in post["content"], g.line["messages"]

    async def command(name, *args):
        g.at(side)
        return await g.cmd(role + " " + name, *args, campaign=campaign, who=gm)

    async def apply():
        g.at(room)
        await g.cmd("campaign join", sheet)
        notified(g, gm)

    async def remove(word):
        await g.press(await command("remove", player), confirm, who=gm)
        check(word)

    for enabled, word in ((True, "now an assistant"), (False, "no longer an assistant")):
        await command("assistant", player, enabled)
        check(word)
    await command("invite", player)
    check("invited")
    await remove(revoked)
    await apply()
    await remove("closed")
    for deny in (True, False):
        await apply()
        review = await g.option(await command("panel"), menu, who=gm)
        if deny:
            await g.press(await g.press(review, 1, who=gm), 0, who=gm)
            check("denied")
        else:
            await g.press(review, 0, who=gm)
            check("approved")
    await remove("removed")
    await apply()
    await command("invite", player)
    check("approved")


async def check_restore(g, campaign, number, viewer, section):
    from engine.table import audience

    await g.restart()
    args = g.db, g.uid(viewer), number, campaign
    assert audience.sheet_access(*args) is None
    assert audience.sheet_access(*args, gm_page=True) == audience.Access(audience.VIEW, campaign)
    ids = g.reader.ids
    before = tuple(g.db.iterdump())
    for kind in ("edit", "form", "rows"):
        prompt = dict(kind=kind, sheet=ids.get("sheet", number), campaign=ids.get("campaign", campaign))
        if kind == "rows":
            prompt["section"] = list(section)
        await g.perform(viewer, dict(legacy_prompt=prompt))
        assert "Only this character’s player can use this." in private(g)
        assert tuple(g.db.iterdump()) == before


async def read_card(g, command, campaign, number, maker, viewer, name, *, denied=False, preview=None):
    revision = "SELECT revision FROM characters WHERE character_id=?"
    before, = g.db.execute(revision, (number,)).fetchone()
    if preview:
        # Active records protected from deletion have another writer's confirmation.
        action, options = preview
        owner = await g.cmd(action, who=maker, **options)
        await g.press(owner, "Confirm", who=viewer)
    else:
        owner = await g.cmd("sheet", sheet=number, who=maker)
        await g.press(owner, "Delete", who=viewer)
    assert "Only the person who opened this" in private(g), g.line["messages"]
    assert tuple(g.db.execute(revision, (number,)).fetchone()) == (before,)
    page = await g.cmd(command, sheet=number, campaign=str(campaign), who=viewer)
    text = private(g)
    assert (name in text) == (not denied), text
    assert ("cannot be changed from here" in text) == (not denied), text
    assert not any(page.has(key) for key in ("Edit", "Delete", "Finish", "Confirm"))
    return page
