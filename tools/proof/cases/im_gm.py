"""A missing or conflicting award target must never start a group award."""
from cases._made import private
from cases.im_campaign import GM, pair


def register(add):
    add("recipients", recipients)


async def recipients(g):
    cid = str(await pair(g))
    n = g.number("Amber")
    for options in ({}, {"everyone": False}, {"sheet": n, "everyone": True}):
        await g.cmd("gm award", amount=7, reason="Journey", who=GM, **options)
        assert "everyone" in private(g) and not any(m.get("controls") for m in g.line["messages"])
    assert not g.has("im_xp_log", character_id=n)
    await g.cmd("gm award", everyone=True, amount=7, reason="Journey")
    assert "Confirm" not in private(g)
    assert not await g.autocomplete("gm pdf", "sheet", "", campaign=cid)
    assert not await g.autocomplete("gm pdf", "campaign", "")
    selected, = await g.autocomplete("gm pdf", "campaign", "Bri", who=GM)
    choice, = await g.autocomplete("gm pdf", "sheet", "Amb", campaign=selected, who=GM)
    g.fixture("character_form", True)
    await g.cmd("gm pdf", sheet=choice, campaign=selected, who=GM)
    assert ".pdf" in private(g)
    g.fixture("character_form", False)
    await g.cmd("gm pdf", sheet=n, campaign=cid)
    assert ".pdf" not in private(g)
