"""Public expressions never enter history. A report shares only the reporter's view."""


async def utilities(g):
    before = g.db.execute("SELECT count(*) FROM tests").fetchone()[0]
    await g.cmd("roll", "2d6+1", feed=[3, 4])
    assert not g.line["messages"][-1]["private"] and "8" in str(g.line["messages"][-1]["content"])
    for bad in ("d0", "1d8+db"):
        await g.cmd("roll", bad)
        assert g.line["messages"][-1]["private"] and not g.line["dice"]
    assert g.db.execute("SELECT count(*) FROM tests").fetchone()[0] == before
    # Discord rejects an overlong packet before routing. Exercise the desk's own
    # fallback here and the packet refusal in mixed_cases.shared.
    from engine.discord import report
    answer = report.file(g.db, g.uid("hero"), None, None, "en", "x" * 1001)
    assert "1000" in answer.text
    await g.cmd("report", "Keep this draft", busy=True)
    assert "Keep this draft" in str(g.line["messages"])
    assert not g.db.execute("SELECT 1 FROM bug_reports").fetchone()
    await g.cmd("report", "x" * 1000)
    assert g.db.execute("SELECT length(text) FROM bug_reports").fetchone()[0] == 1000


async def reports(g):
    public, = g.db.execute("SELECT test_id FROM tests WHERE visibility='public'").fetchone()
    code, = g.db.execute("SELECT shown_id FROM tests WHERE visibility='concealed'").fetchone()
    await g.cmd("report", "A note outside the file", **g.shown(public))
    await g.cmd("report", "Too soon")
    assert "Too soon" in str(g.line["messages"])
    await g.cmd("report", "Please check this", code=code, who="peer")
    await g.cmd("report", "Review", code=code, who="third")
    rows = g.db.execute("SELECT roll_id,body FROM bug_reports JOIN bug_report_shares USING(report_id) ORDER BY report_id")
    own, other, gm = rows.fetchall()
    assert own[0] == public and "reported roll" in own[1] and "A note outside" not in own[1]
    assert other[0] is None and code not in other[1] and code not in own[1]
    assert gm[0] and code in gm[1] and gm[1].startswith("This file includes")
    assert all(str(g.uid("hero")) not in body for _, body in (own, other, gm))
