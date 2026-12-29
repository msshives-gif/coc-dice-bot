from cases._utilities import reports, utilities


async def visibility(g):
    from cases.mosh_table import WARDEN, cast
    n = await cast(g)
    await g.cmd("warden test", sheet=n, subject="Glee", who=WARDEN, feed=[55])
    await g.cmd("test", subject="Hush", feed=[13])
    await reports(g)


async def sealed_report(g):
    import json
    from cases.mosh_table import WARDEN, cast, final_wound, scalar
    n = await cast(g, mate=True)
    post = await final_wound(g, n)
    held = await g.press(post, "Death Save", who=WARDEN, feed=[10])
    test = scalar(g, "SELECT test_id FROM tests WHERE visibility='sealed'")
    await g.cmd("report", "Before release", who=WARDEN, **g.shown(test))
    named, context, body = g.db.execute(
        "SELECT roll_id,context_json,body FROM bug_reports JOIN bug_report_shares USING(report_id)").fetchone()
    assert named is None and not json.loads(context)["rolls"] and "d10 " not in body
    await g.restart(held, "Check vitals · one turn", who="peer")
    await g.cmd("report", "After release", **g.shown(test))
    from engine.text.i18n import render
    effect = render("death_wake")
    named, context, body = g.db.execute(
        "SELECT roll_id,context_json,body FROM bug_reports JOIN bug_report_shares USING(report_id) "
        "ORDER BY report_id DESC").fetchone()
    reading, = json.loads(context)["rolls"]
    assert named == test and reading["dice"] == [{"sides": 10, "faces": [0]}]
    assert reading["verdict"] == effect and f"d10 0 · {effect} · reported roll" in body


def register(add):
    add("sealed", sealed_report)
    add("expressions", utilities)
    add("visibility", visibility)
