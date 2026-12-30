"""Draft and finished purchases, signed changes and competing previews."""
from cases.eote_campaign import GM, cast, confirm, notified, person
from cases.eote_checks import pair
from cases.eote_table import edit, messages, private, ready, reopen, scalar, train


async def funds(g, xp="300", credits="100"):
    return await edit(g, await reopen(g), "Experience and credits", "360", xp, credits)


async def section(g, label="Advancement"):
    return await g.press(await reopen(g), label)


async def purchase(g, label, *args):
    return await g.fill(await g.press(await section(g), label), *args)


async def buy(g, label, *args):
    prompt = await purchase(g, label, *args)
    assert prompt.has("Confirm"), messages(g)
    return await g.press(prompt, "Confirm")


async def training(g, career):
    await ready(g)
    await train(g, 0, 0)
    async def skill():
        return await g.option(await section(g, "Skills"), g.r.MENU, 0)
    if not career:
        await g.fill(await g.press(await skill(), "Edit"), "0", "0")
    await g.press(await skill(), "Train")
    private(g)
    await funds(g)
    stale = await g.press(await skill(), "Train")
    await funds(g, "301")
    await g.press(stale, "Confirm")
    assert not scalar(g, "SELECT rank FROM eote_skills")
    for rank in range(1, 6):
        preview = await g.press(await skill(), "Train")
        if rank == 3:
            assert not preview.has("Confirm")
            await g.press(await g.press(await reopen(g), "Finish"), "Confirm")
            preview = await g.press(await skill(), "Train")
        await g.press(preview, "Confirm")
        assert scalar(g, "SELECT rank FROM eote_skills") == rank, messages(g)
    assert not (await g.press(await skill(), "Train")).has("Confirm")


async def raise_stat(g):
    await ready(g)
    await funds(g)
    async def choose(index):
        return await g.option(await g.press(await section(g), "Raise characteristic"), g.r.MENU, index)
    await g.press(await choose(0), "Confirm")
    assert "Recheck wound and strain thresholds" in messages(g), messages(g)
    assert scalar(g, "SELECT score FROM eote_scores WHERE code='root'") == 4
    assert not (await choose(4)).has("Confirm")
    preview = await g.press(await reopen(g), "Finish")
    assert "Recheck wound and strain thresholds" in messages(g), messages(g)
    await g.press(preview, "Confirm")
    await section(g)


async def trees(g, flag):
    await ready(g)
    await funds(g)
    for name in ("Thread", "Drum"):
        await buy(g, "Buy specialisation", name, flag)
    await purchase(g, "Buy specialisation", "thread", flag)
    await buy(g, "Buy talent", "Shimmer", "Loom", "1")
    await buy(g, "Buy talent", "Float", "Loom", "5")
    await g.press(await purchase(g, "Buy talent", "Shimmer", "Thread", "4"), "Confirm another rank")
    await g.press(await purchase(g, "Buy talent", "Float", "Drum", "3"), "Confirm unranked")
    await purchase(g, "Buy talent", "Lost", "Dust", "2")
    await g.cmd("sheet", sheet=scalar(g, "SELECT character_id FROM characters"), name="Pine")
    assert scalar(g, "SELECT count(*) FROM eote_talents") == 8, messages(g)
    row = await g.option(await section(g, "Talents"), g.r.MENU, 0)
    await g.press(await g.press(row, "Remove talent"), "Confirm")
    assert scalar(g, "SELECT count(*) FROM eote_talents") == 7
    await funds(g, "0")
    await purchase(g, "Buy specialisation", "Glass", flag)
    await edit(g, await reopen(g), "Details", "Pip", "Moth", "Weaver", "X"*99, "Lost")
    await purchase(g, "Buy specialisation", "Wave", flag)


async def awards(g):
    opts = dict(amount=18, reason="Safe return")
    await g.cmd("cast award", who=GM, **opts)
    private(g)
    a, b = await pair(g)
    await g.autocomplete("cast award", "sheet", "Pip", who=GM)
    await confirm(g, "cast award", **opts)
    assert scalar(g, "SELECT sum(earned) FROM eote_sheets") == 36, messages(g)
    await confirm(g, "cast award", sheet=a, **opts)
    notified(g, "hero")
    stale = await g.cmd("cast award", who=GM, **opts)
    await confirm(g, "campaign leave", "peer")
    await g.press(stale, "Confirm", who=GM)
    assert scalar(g, "SELECT sum(earned) FROM eote_sheets") == 54
    await g.cmd("cast award", who=GM, sheet=b, **opts)
    await g.cmd("gm assistant", who=GM, player=person(g, "peer"), enabled=True)
    await confirm(g, "cast award", who="peer", **opts)
    notified(g, "hero")
    for field in ("experience", "credits"):
        for amount in (9, -4):
            await confirm(g, "cast adjust", sheet=a, amount=amount, field=field, reason="Recount")
            notified(g, "hero")
        await g.cmd("cast adjust", sheet=a, amount=-70, field=field, reason="Lost", who=GM)
        private(g)


def register(add):
    add("awards", awards)
    add("raise", raise_stat)
    for flag in ("1", "0"):
        add("training" + flag, training, int(flag))
        add("trees" + flag, trees, flag)
