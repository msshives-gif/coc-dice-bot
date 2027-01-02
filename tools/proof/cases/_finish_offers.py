"""Check the campaign actually joined from a private Finish, including a restarted receipt."""
from types import SimpleNamespace


async def join(g, enter, role, name, fresh, duplicate=None):
    await g.cmd("campaign create", name=name, who="third")
    await g.cmd(role + " invite", player=SimpleNamespace(id=g.uid("hero"), bot=False), who="third")
    campaign, = g.db.execute("SELECT campaign_id FROM campaign_records").fetchone()
    if duplicate:
        await g.cmd(role + " channel", link=False, who="third")
        await g.cmd("campaign create", name=name, who="peer")
        if duplicate == "request":
            campaign, = g.db.execute("SELECT campaign_id FROM campaign_records WHERE campaign_id<>?",
                                     (campaign,)).fetchone()
    page = await enter(g)
    label = "Join " + name + (f" #{campaign}" if duplicate else "")
    number, = g.db.execute("SELECT character_id FROM characters").fetchone()

    expected = "requested" if duplicate == "request" else "active"

    def decisions():
        return [tuple(row) for row in g.db.execute(
            "SELECT campaign_id,character_id,status FROM campaign_cast WHERE status='active' "
            "UNION ALL SELECT campaign_id,pending_character_id,status FROM campaign_people WHERE status='requested'")]

    assert not decisions()
    if not fresh:
        await g.press(page, label, who="peer")
        assert not decisions() and all(m["private"] for m in g.line["messages"])
        await g.press(page, label)
        assert decisions() == [(campaign, number, expected)]
        events = g.db.execute("SELECT count(*) FROM events").fetchone()[0]
        await g.press(page, label)
        assert decisions() == [(campaign, number, expected)]
        assert g.db.execute("SELECT count(*) FROM events").fetchone()[0] == events
    # A one-step Finish has no earlier Confirm to populate the source message's rows.
    await g.restart(page, label, components=True)
    assert decisions() == [(campaign, number, expected)]
    if not fresh:
        assert g.line["messages"] and all(m["private"] for m in g.line["messages"])
        assert g.db.execute("SELECT count(*) FROM events").fetchone()[0] == events
