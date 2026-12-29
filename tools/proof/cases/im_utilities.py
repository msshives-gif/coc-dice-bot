from cases._utilities import reports, utilities


async def visibility(g):
    from cases.im_conditions import GM, join, windy
    n = await windy(g)
    await g.cmd("campaign create", name="Cloud", who=GM)
    await join(g, n)
    await g.cmd("gm test", who=GM, sheet=n, subject="Whistling", feed=[8, 3])
    await g.cmd("test", sheet=n, subject="Whistling", feed=[1, 8])
    await reports(g)


async def pending_attack(g):
    import json
    from cases.im_attacks import armed, attack, seated

    mint, weapon = armed(g, "Mint", "hero", "brolly")
    fern, _ = await seated(g, "Fern", "peer", "brolly")
    await attack(g, mint, weapon, fern, 3, 3, 5, 7, 9, 4)
    number = g.last("tests", "test_id")
    assert "Dice 33" in str(g.line["messages"])
    for who in ("peer", "third"):
        await g.cmd("rolls", number=number, who=who)
        assert "Dice 33" in str(g.line["messages"])
        await g.cmd("report", "Pending defence", who=who)
        context, body = g.db.execute(
            "SELECT context_json,body FROM bug_reports JOIN bug_report_shares USING(report_id) "
            "WHERE reporter_id=?", (str(g.uid(who)),)).fetchone()
        current = json.loads(context)["rolls"][0]
        assert current["test_id"] == number and current["dice"] == [{"sides": 100, "faces": [33]}]
        assert "d100 33" in body and "d10 " not in body


def register(add):
    add("pending_attack", pending_attack)
    add("expressions", utilities)
    add("visibility", visibility)
