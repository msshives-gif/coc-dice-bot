"""A table uses final values and invented faces. All successful rolls require a private review."""
import json


def scalar(g, query):
    return g.db.execute(query).fetchone()[0]


def shown(g):
    return "\n".join(e.get("description") or "" for m in g.line["messages"] for e in m.get("embeds", ()))


def messages(g):
    return str(g.line["messages"])


def private(g):
    assert g.line["messages"] and all(m["private"] for m in g.line["messages"] if m.get("content"))


async def edit(g, page, form, *values, who="hero"):
    editor = await g.press(page, "Edit", who=who)
    return await g.fill(await g.press(editor, form, who=who), *values, who=who)


async def ready(g, who="hero", name="Pip", *, high=False):
    page = await g.cmd("sheet", name=name, who=who)
    page = await edit(g, page, "Details", name, "Moth", "Weaver", "Loom", "Lost spool", who=who)
    page = await edit(g, page, "Characteristics",
                      f"Root: 3\nDrift: 2\nGlimmer: 1\nEcho: 4\nMist: 5\nBloom: {6 if high else 5}", who=who)
    if high:
        page = await g.press(page, "Confirm", who=who)
    page = await edit(g, page, "Wounds and strain", "7", "0", "6", "0", who=who)
    page = await edit(g, page, "Soak and defence", "2", "1", "0", who=who)
    return page


async def enter(g, who="hero", name="Pip"):
    page = await ready(g, who, name)
    return await g.press(await g.press(page, "Finish", who=who), "Confirm", who=who)


async def reopen(g):
    return await g.cmd("sheet", sheet=scalar(g, "SELECT min(character_id) FROM characters"))


async def train(g, index, rank):
    section = await g.press(await reopen(g), "Skills")
    picker = await g.press(section, "Choose skill")
    card = await g.option(picker, g.r.MENU, index)
    section = await g.press(card, "Take")
    selected = await g.option(section, g.r.MENU, index)
    await g.fill(await g.press(selected, "Edit"), str(rank), "1")


async def entry(g):
    """Draft refusal, review, owner checks, thresholds, skill flags, copy and delete."""
    await g.cmd("sheet", name="Bud")
    await g.cmd("test", subject="kite_mending", difficulty="still")
    private(g)
    assert "draft" in messages(g) and not scalar(g, "SELECT count(*) FROM tests")
    await g.press(await g.press(await reopen(g), "Delete"), "Confirm")
    page = await enter(g)
    await g.press(page, "Edit", who="peer")
    private(g)
    assert "opened" in messages(g)
    await edit(g, page, "Characteristics", "Root: 7\nDrift: 2\nGlimmer: 1")
    private(g)
    assert "1 to 6" in messages(g)
    await edit(g, await reopen(g), "Wounds and strain", "7", "15", "6", "7")
    assert "14" in messages(g)
    page = await edit(g, await reopen(g), "Wounds and strain", "7", "8", "6", "7")
    assert "Critical Injury" in messages(g) and "Obligation" in messages(g)
    page = await edit(g, page, "Wounds and strain", "7", "7", "6", "6")
    assert "table decides" in messages(g) and "Obligation" in messages(g)
    await edit(g, page, "Characteristics", "Root: 4\nDrift: 2\nGlimmer: 1")
    assert " = 6" in messages(g)
    await train(g, 0, 2)
    await g.autocomplete("sheet", "sheet", "Pip")
    copy = await g.cmd("sheet", name="Twig", sheet=scalar(g, "SELECT character_id FROM characters"))
    assert scalar(g, "SELECT count(*) FROM eote_skills WHERE rank=2 AND career_skill=1") == 2
    await g.cmd("test", subject="kite_mending", difficulty="still")
    private(g)
    assert "sheet option" in messages(g)
    await g.press(await g.press(copy, "Delete"), "Cancel")
    copy = await g.cmd("sheet", sheet=scalar(g, "SELECT max(character_id) FROM characters"))
    await g.press(await g.press(copy, "Delete"), "Confirm")
    assert scalar(g, "SELECT count(*) FROM characters") == 1
    section = await g.press(await reopen(g), "Skills")
    selected = await g.option(section, g.r.MENU)
    await g.fill(await g.press(selected, "Edit"), "6", "1")
    private(g)
    assert "0 to 5" in messages(g)
    section = await g.press(await reopen(g), "Skills")
    row = await g.option(section, g.r.MENU)
    prompt = await g.press(row, "Remove skill")
    assert "Kite Mending" in messages(g) and "rank 2" in messages(g) and "No experience" in messages(g)
    await g.restart(prompt, "Cancel")
    assert scalar(g, "SELECT rank FROM eote_skills") == 2
    await g.restart(await g.press(row, "Remove skill"), "Confirm")
    assert not scalar(g, "SELECT count(*) FROM eote_skills")
    await g.cmd("sheet")


async def roll(g, subject, feed, **options):
    prompt = await g.cmd("test", subject=subject, **options)
    await g.press(prompt, "Confirm", feed=feed)
    record = json.loads(scalar(g, "SELECT record FROM test_versions ORDER BY test_id DESC LIMIT 1"))
    assert [d["face"] for d in record["dice"]] == feed
    return record


async def checks(g):
    """Both orderings, tied ratings, untrained, every level and excess in both directions."""
    await enter(g)
    await train(g, 0, 2)
    await train(g, 1, 3)
    await train(g, 2, 1)
    await g.autocomplete("test", "subject", "Kite")
    first = await roll(g, "Kite Mending", [1, 3, 3, 1], difficulty="still", adjustments="2 upgrade difficulty")
    assert first["net"]["result"] == 0 and not first["outcome"]["passed"]
    assert first["net"]["triumph"] == first["net"]["despair"] == 1
    second = await roll(g, "star_sewing", [2, 3, 3, 3, 1, 3], difficulty="ripple",
                        adjustments="1 boost 1 setback", reason="Tailwind and spray")
    assert second["outcome"]["passed"] and second["net"]["effects"] == 1
    third = await roll(g, "wind_riding", [1, 1, 2], difficulty="wave")
    assert third["net"]["result"] == 0 and third["net"]["triumph"] == 1 and third["net"]["effects"] == -1
    plain = await roll(g, "cloud_painting", [1] * 7, difficulty="surge")
    assert plain["net"]["result"] == 1
    more = await roll(g, "kite_mending", [3] * 8, difficulty="squall", adjustments="upgrade_ability 3")
    assert [d["kind"] for d in more["dice"]] == ["sun"] * 3 + ["stone"] * 4 + ["sun"]
    await roll(g, "wind_riding", [3] * 6, difficulty="tempest",
               adjustments="reb 2 res 3 2 doa 3 dod upd 1 2 set boo 1")
    assert "ignored" in shown(g)
    await g.cmd("test", subject="wind_riding", difficulty="eclipse", adjustments="1 upd")
    assert all(word in messages(g) for word in ("/campaign create", "Impossible", "by hand"))
    await g.cmd("rolls")


def setup(g, action):
    g.setup.append([action])
    g.game.prepare(g, [[action]])


async def pools(g):
    """Resource counts, bad input, complete cancellation and an unchanged saved reading."""
    for text, part in (("11 Reed 10 Stone", "10 Stone"), ("1 Misty", "Misty")):
        await g.cmd("test", subject="Forecast", pool=text)
        private(g)
        assert part in messages(g)
    assert not scalar(g, "SELECT count(*) FROM tests")
    force = await roll(g, "Dawn", [1, 2], pool="2 Tide")
    assert force["net"]["light"] == 1 and force["net"]["dark"] == 2
    for view in ("post", "recent", "detail"):
        if view == "recent":
            await g.cmd("rolls")
        if view == "detail":
            await g.cmd("rolls", **g.shown(scalar(g, "SELECT test_id FROM tests")))
        assert "1 light" in messages(g) and "2 dark" in messages(g)
        assert "Failed" not in messages(g) and "Passed" not in messages(g)
    await roll(g, "Dusk", [2, 3], pool="1 Tide 1 Reed")
    assert "Failed" in messages(g) and "2 dark" in messages(g)
    cancelled = await roll(g, "Quiet", [4, 4], pool="1 Reed 1 Stone")
    assert not any(cancelled["net"].values())
    bad = await roll(g, "Ebb", [1, 1], pool="1 Reed 1 Moon")
    assert bad["net"]["despair"] == 1 and bad["net"]["result"] == 0
    prompt = await g.cmd("test", subject="Sprout", pool="1 Mint")
    await g.restart(prompt, "Confirm", feed=[1])
    previous = scalar(g, "SELECT max(test_id) FROM tests")
    await g.restart()
    await g.cmd("rolls")
    await g.cmd("rolls", **g.shown(previous))
    old = shown(g)
    assert "Mint" in old
    setup(g, "rename")
    await g.cmd("rolls", **g.shown(previous))
    assert shown(g) == old
    await roll(g, "Growth", [1], pool="1 Sprig")
    assert "Sprig" in shown(g)
    setup(g, "restore")
    await g.cmd("rolls", **g.shown(previous))


async def previews(g):
    """Ambiguous inputs, changed terms and a double press never write an extra reading."""
    await g.cmd("test", subject="Dawn")
    private(g)
    assert "pool option" in messages(g)
    await enter(g)
    number = scalar(g, "SELECT character_id FROM characters")
    for conflict in (dict(sheet=number), dict(difficulty="still"), dict(adjustments="1 boost")):
        await g.cmd("test", subject="Drift", pool="1 Mint", **conflict)
        private(g)
        assert "typed pool" in messages(g)
    await g.cmd("test", subject="kite_mending", sheet=number, difficulty="still", who="peer")
    private(g)
    assert "owner" in messages(g)
    await g.cmd("test", subject="kite_mending", difficulty="still", adjustments="20 boost")
    private(g)
    assert "23" in messages(g)
    pending = await g.cmd("test", subject="kite_mending", difficulty="still")
    await edit(g, await reopen(g), "Characteristics", "Root: 4\nDrift: 2\nGlimmer: 1")
    await g.press(pending, "Confirm")
    assert "changed" in messages(g) and not scalar(g, "SELECT count(*) FROM tests")
    pending = await g.cmd("test", subject="Rain", pool="1 mint")
    setup(g, "rename")
    fresh = await g.press(pending, "Confirm")
    assert "Sprig" in messages(g) and not scalar(g, "SELECT count(*) FROM tests")
    await g.press(fresh, "Confirm", feed=[1])
    await g.again("hero")
    private(g)
    assert scalar(g, "SELECT count(*) FROM tests") == 1
    setup(g, "restore")
    await g.cmd("rolls")


async def startup(g):
    """Refuse the bad reference before opening the guide with the complete fixture."""
    setup(g, "broken")
    page = await g.cmd("help")
    topic = await g.option(page, g.r.MENU, 0)
    await g.press(topic, "Next")
    await g.option(await g.cmd("help"), g.r.MENU, 1)


def register(add):
    from cases._roll_lookup import missing
    add("unavailable", missing)
    for case in (entry, checks, pools, previews, startup):
        add(case.__name__, case)
