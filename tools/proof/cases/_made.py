"""Exercise GM reads, the opener guard and the GM's own scoped restart controls."""


def private(g):
    messages = [m for m in g.line["messages"] if m["kind"] != "defer"]
    assert messages and all(m.get("private") for m in messages), messages
    return str(messages)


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
