"""A seated player, the GM, a repeated press and both sides of a restart."""
from cases._made import private


def counts(g):
    return tuple(g.db.execute("SELECT (SELECT count(*) FROM events), (SELECT count(*) FROM campaign_settings), "
                              "(SELECT count(*) FROM tests)").fetchone())


async def exercise(g, page, key, owner, fresh, *, value=None, fields=None, saved=False,
                   verify=None, recovered="Back", entry="Rules", leave=()):
    def unchanged(before):
        assert counts(g) == before and not g.line["dice"], g.line

    async def press(who):
        if fields:
            return await g.submit(page, who=who, **fields)
        return await g.press(page, key, who=who, value=value)

    before = counts(g)
    if not fresh:
        await press("hero")
        unchanged(before)
        private(g)
        result = await press(owner)
        if verify:
            verify(result, str(g.line["messages"]))
        if saved:
            assert counts(g)[1] == before[1] + 1, g.line
            assert any("→" in str(m) for m in g.line["messages"] if not m["private"]), g.line
        else:
            unchanged(before)
        if leave:
            panel = await g.press(result, recovered, who=owner)
            assert panel.has(entry)
            text = str(g.line["messages"])
            assert all(line in text for line in leave), text
            unchanged(before)
        before = counts(g)
        await press(owner)
        unchanged(before)
    await g.restart()
    restored = await g.dead(page, key, owner, True, value=value, fields=fields)
    unchanged(before)
    if fields:
        private(g)
        assert next(iter(fields.values())).replace("\n", "\n> ") in "\n".join(m.get("content") or "" for m in g.line["messages"])
    assert restored.has(recovered), g.line
    panel = await g.press(restored, recovered, who=owner)
    assert panel.has(entry), g.line
    unchanged(before)
