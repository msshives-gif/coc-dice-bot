"""Exercise absent references in a fresh table before it has any rolls."""


def reply(g):
    # A fresh Discord post has its own address. Compare everything it carries.
    return [{k: v for k, v in row.items() if k != "post"} for row in g.line["messages"]]


async def missing(g, command="rolls", **kwargs):
    key = "number" if command == "extended edit" else "roll"
    await g.cmd(command, **kwargs, **{key: 1})
    first = reply(g)
    assert first and all(m["private"] for m in first)
    await g.cmd(command, **kwargs, code="ffeeaa")
    assert reply(g) == first
