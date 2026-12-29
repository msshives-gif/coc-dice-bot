"""Invented opposing skills, independent fear modifiers and saved consequences."""
from cases.eote_campaign import GM, cast, confirm, notified, state
from cases.eote_checks import SKILL, pair, quiet
from cases.eote_table import edit, enter, messages, private, reopen, roll, scalar


BASE = "fear:crackle"


async def social(g):
    await pair(g)
    choices = await g.autocomplete("test", "against", "Bud", subject="Kite Mending")
    for pick, label, n in zip(choices[:2], ("Ice Weaving", "River Tuning"), (4, 6), strict=True):
        await confirm(g, "test", "hero", subject=SKILL, against=pick, feed=[3]*n)
        notified(g, "peer")
        assert label in messages(g), messages(g)
        await g.cmd("rolls", roll=scalar(g, "SELECT max(test_id) FROM tests"))
        assert label in messages(g)
    choices = await g.autocomplete("gm test", "against", "Bud", who=GM, subject="cloud_painting")
    await confirm(g, "gm test", who=GM, subject="cloud_painting", against=choices[0],
                  sheet=scalar(g, "SELECT min(character_id) FROM characters"), feed=[3]*10)
    assert "Frost Calling" in messages(g)


def strain(g):
    return scalar(g, "SELECT strain FROM eote_sheets")


async def levels(g):
    await enter(g)
    assert len(await g.autocomplete("test", "difficulty", "fear")) == 20
    chosen, = await g.autocomplete("test", "difficulty", "hum chime")
    normal, prepared = await g.autocomplete("test", "subject", difficulty=chosen)
    await roll(g, prepared, [1, 3, 3, 3], difficulty=chosen)
    assert "Star Sewing" in messages(g) and "Moon" in messages(g) and "Fear resisted" in messages(g)
    await roll(g, normal, [3]*5, difficulty=BASE)
    assert "2 setback" in messages(g) and not strain(g)
    for skill in ("wind_riding", "Unknown"):
        await g.cmd("test", subject=skill, difficulty=BASE)
        private(g)
        assert "Kite Mending" in messages(g) and "Star Sewing" in messages(g)
    await g.cmd("test", subject=SKILL, difficulty=BASE, against="com")
    assert "drop the competition" in messages(g)
    await g.option(await g.cmd("help"), g.r.MENU, 5)
    assert "stagger (sta)" in messages(g)


async def symbols(g):
    await enter(g)
    await roll(g, SKILL, [1, 6, 6, 3, 3], difficulty=BASE)
    assert "2 boost" in messages(g) and "another player" in messages(g)
    await roll(g, SKILL, [1, 3, 3, 1, 3], difficulty=BASE + ":chirp", adjustments="1 upa")
    assert "Spend triumph" in messages(g) and "Raise all" in messages(g), messages(g)
    await roll(g, SKILL, [1, 1, 3, 1, 2], difficulty=BASE + ":chirp")
    assert "Fear resisted" in messages(g) and "Despair on success" in messages(g) and "no strain" in messages(g)
    await roll(g, SKILL, [2, 3, 3, 1, 3], difficulty=BASE)
    assert "2 setback" in messages(g) and "2 boost" in messages(g) and not strain(g)
    await roll(g, SKILL, [1, 3, 3, 4, 4], difficulty=BASE)
    assert "Fear strain +2" in messages(g) and strain(g) == 2
    await roll(g, SKILL, [3, 3, 2, 4, 3], difficulty=BASE)
    assert "2 setback" in messages(g) and strain(g) == 2
    for option in ("stagger", "sta"):
        await roll(g, SKILL, [3, 3, 3, 1, 6, 6], difficulty="fear:echo", adjustments=option)
        assert "Staggered" in messages(g) and strain(g) == 2
    await roll(g, SKILL, [3, 3, 3, 1, 6, 6], difficulty="fear:echo")
    assert "/cast adjust" in messages(g) and "/sheet" in messages(g) and strain(g) == 4


async def consequence(g):
    from engine.table.standing import standing

    number = await cast(g)
    await confirm(g, "destiny set", light=2, dark=2, reason="Tide")
    prompt = await g.cmd("test", subject=SKILL, difficulty="fear:ring", destiny=True)
    await g.restart(prompt, "Confirm", feed=[3, 3, 3, 1, 1, 1, 2])
    assert strain(g) == 6 and "At the entered threshold" in messages(g), messages(g)
    assert state(g) == dict(light=1, dark=3)
    test = scalar(g, "SELECT test_id FROM tests")
    event, = standing(g.db, test, character=number, kinds=("fear_strain",))
    assert event.lines[0]["old"] == 0 and event.lines[0]["new"] == 6
    await g.press(prompt, "Confirm")
    assert strain(g) == 6 and scalar(g, "SELECT count(*) FROM tests") == 1
    await roll(g, SKILL, [3, 3, 3, 4, 3], difficulty=BASE, adjustments="sta")
    assert "Above the entered threshold" in messages(g) and strain(g) == 8
    await g.cmd("rolls", roll=test)
    assert "Fear strain +6" in messages(g) and "At the entered threshold" in messages(g)
    await reopen(g)
    assert "Strain · 8" in messages(g)


async def concealed(g):
    number = await cast(g)
    level, = await g.autocomplete("gm test", "difficulty", "crackle chirp", who=GM)
    skill, = await g.autocomplete("gm test", "subject", "kite", difficulty=level, who=GM)
    post = await confirm(g, "gm test", subject=skill, difficulty=level, sheet=number, feed=[3, 3, 3, 6, 3])
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])
    assert "apply 2 strain" in messages(g) and not strain(g)
    assert all("strain" not in str(m) for m in g.line["messages"] if not m["private"])
    await g.press(post, "Reveal", who=GM)
    notified(g, "hero")
    assert "apply 2 strain" in messages(g) and not strain(g)


async def retry(g, interrupted):
    number = await cast(g)
    post = await confirm(g, "gm test", subject=SKILL, sheet=number, difficulty=BASE, feed=[3]*5)
    button = g.address(*post.get("Reveal"))
    if interrupted:
        await g.perform(GM, dict(stop_before_post=button))
        assert [m["kind"] for m in g.line["messages"]] == ["defer"]
    else:
        retry = await g.perform(GM, dict(press=button, channel_failure="refused", refuse_once="followup"))
        assert retry.has("Post again")
    quiet(g)
    assert not any(m.get("embeds") for m in g.line["messages"] if not m["private"])
    flag = "SELECT json_extract(context, '$.delivered') FROM posts WHERE about_kind='reveal'"
    assert not scalar(g, flag)
    if interrupted:
        await g.restart()
        retry = await g.cmd("rolls", who=GM, **g.shown(scalar(g, "SELECT test_id FROM tests")))
        quiet(g)
    await g.press(retry, "Post again", who=GM)
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])
    assert scalar(g, flag) == 1 and "2 setback" in messages(g)
    await g.restart(retry, "Post again", who=GM)
    quiet(g)
    assert "2 setback" in messages(g)


async def stale(g):
    await enter(g)
    prompt = await g.cmd("test", subject=SKILL, difficulty=BASE)
    await edit(g, await reopen(g), "Wounds and strain", "7", "0", "6", "2")
    fresh = await g.restart(prompt, "Confirm")
    assert fresh.has("Confirm") and strain(g) == 2 and not scalar(g, "SELECT count(*) FROM tests")
    await g.press(fresh, "Cancel")
    await edit(g, await reopen(g), "Wounds and strain", "7", "0", "6", "999999999")
    await g.cmd("test", subject=SKILL, difficulty=BASE)
    assert "sheet limit" in messages(g) and not scalar(g, "SELECT count(*) FROM tests")


async def typed(g):
    pip = await cast(g)
    await roll(g, SKILL, [3]*5, difficulty=" Wave ")
    await confirm(g, "gm test", sheet=pip, subject=SKILL, difficulty="wAvE", feed=[3]*5)
    label = "FEAR · Crackle · BASE 2"
    assert len(await g.autocomplete("test", "subject", difficulty=label)) == 2
    await roll(g, SKILL, [3]*5, difficulty=label)
    assert "2 setback" in messages(g)
    await g.cmd("test", subject="wind_riding", difficulty="FEAR:CRACKLE")
    assert "Kite Mending" in messages(g) and "Star Sewing" in messages(g)
    await g.cmd("test", subject=SKILL, difficulty="missing")
    private(g)
    assert "difficulty list" in messages(g)


def register(add):
    add("retry_refused", retry, False)
    add("retry_interrupted", retry, True)
    for case in (social, levels, symbols, consequence, concealed, stale, typed):
        add(case.__name__, case)
