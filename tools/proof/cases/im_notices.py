"""Public requests for a decision."""
from cases._made import assistant_changes, notified, standing_elsewhere
from cases.im_campaign import GM, player


async def deleted_request(g):
    """Replacing a deleted sheet alerts the GM once."""
    await g.cmd("campaign create", name="Lantern", who=GM)
    await g.cmd("sheet", sheet=g.number("Amber"), name="Jasper")
    for name in ("Amber", "Jasper"):
        await g.cmd("campaign join", sheet=str(g.number(name)))
        notified(g, GM)
        if name == "Amber":
            prompt = await g.press(await g.cmd("sheet", sheet=g.number(name)), "Delete")
            await g.press(prompt, "Confirm")
    await g.cmd("campaign join", sheet=str(g.number("Jasper")))
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])

    review = await g.cmd("gm panel", player=player(g), who=GM)
    await g.press(await g.press(review, "Deny", who=GM), "Confirm", who=GM)
    notified(g, "hero")
    for source in ("panel", "invite"):
        await g.cmd("campaign join", sheet=str(g.number("Jasper")))
        result = await g.cmd("gm " + source, player=player(g), who=GM)
        if source == "panel":
            await g.press(result, "Approve", who=GM)
        notified(g, "hero")
        prompt = await g.cmd("gm remove", player=player(g), who=GM)
        await g.press(prompt, "Confirm", who=GM)
        notified(g, "hero")


async def assistants(g):
    await g.cmd("campaign create", name="Lantern", who=GM)
    await assistant_changes(g, "gm", GM, "peer", player(g, "peer"))


async def elsewhere(g):
    await g.cmd("campaign create", name="Lantern", who=GM)
    cid = str(g.last("campaign_records", "campaign_id"))
    await standing_elsewhere(g, "gm", GM, cid, str(g.number("Amber")), side=934, menu="Review a request")


def register(add):
    add("elsewhere", elsewhere)
    add("assistants", assistants)
    add("deleted_request", deleted_request)
