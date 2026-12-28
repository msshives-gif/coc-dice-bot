"""Public requests for a decision."""
from cases.im_campaign import GM


async def deleted_request(g):
    """Replacing a deleted sheet alerts the GM once."""
    await g.cmd("campaign create", name="Lantern", who=GM)
    await g.cmd("sheet", sheet=g.number("Amber"), name="Jasper")
    for name in ("Amber", "Jasper"):
        await g.cmd("campaign join", sheet=str(g.number(name)))
        assert [m["mentions"]["users"] for m in g.line["messages"]
                if (m.get("mentions") or {}).get("users")] == [[g.uid(GM)]], g.line["messages"]
        if name == "Amber":
            prompt = await g.press(await g.cmd("sheet", sheet=g.number(name)), "Delete")
            await g.press(prompt, "Confirm")
    await g.cmd("campaign join", sheet=str(g.number("Jasper")))
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])


def register(add):
    add("deleted_request", deleted_request)
