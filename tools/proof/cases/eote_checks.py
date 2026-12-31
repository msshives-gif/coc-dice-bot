"""A second sheet supplies opposition or help without making another roll."""
from cases._roll_lookup import reply
from cases.eote_campaign import GM, cast, confirm, notified, person, state
from cases.eote_fix import holds
from cases.eote_table import edit, enter, messages, private, scalar, train


SKILL = "kite_mending"


async def pair(g):
    pip = await cast(g)
    await enter(g, "peer", "Bud")
    bud = scalar(g, "SELECT max(character_id) FROM characters")
    await g.cmd("gm invite", who=GM, player=person(g, "peer"))
    await g.cmd("campaign join", sheet=str(bud), who="peer")
    return pip, bud


async def opposed(g):
    pip, bud = await pair(g)
    await train(g, 0, 2)
    pick, = await g.autocomplete("test", "against", "pip kite", who="peer", subject=SKILL)
    await confirm(g, "test", "peer", subject=SKILL, against=pick, adjustments="1 upd 1 dod", feed=[3]*6)
    notified(g, "hero")
    assert "Pip" in messages(g) and "rank 2" in messages(g) and "Moon" in messages(g)
    await g.cmd("rolls", roll=scalar(g, "SELECT test_id FROM tests"))
    assert "Opposed by" in messages(g)
    await confirm(g, "test", "hero", subject=SKILL, against="2 4", feed=[3]*7)
    assert "NPC opposition" in messages(g) and not scalar(g, "SELECT count(*) FROM contests")
    for options, word in ((dict(difficulty="wave"), "drop difficulty"), (dict(pool="1 sto"), "Drop difficulty"),
                          (dict(pool="1 moo"), "Drop difficulty"), (dict(target=bud), "Drop target")):
        await g.cmd("test", who=GM, subject="Rain", against=pick, **options)
        private(g)
        assert word in messages(g)
    await g.cmd("test", subject=SKILL, against="3 -1")
    assert "two numbers" in messages(g)
    await g.option(await g.cmd("help"), g.r.MENU, 5)
    assert "competitive (com)" in messages(g)


def quiet(g):
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])


def concealed(g, *hidden):
    public = str([m for m in g.line["messages"] if not m["private"]])
    notice = scalar(g, "SELECT lines FROM events WHERE kind='secret_test' ORDER BY event_id DESC LIMIT 1")
    assert "GM rolled" in notice and "GM rolled" in public
    for word in (*hidden, "Failed", "Passed", "rank", "characteristic", "Opposed", "Helper", "Other pairing"):
        assert word not in public and word not in notice, word


async def gm(g):
    pip, bud = await pair(g)
    await confirm(g, "destiny set", light=2, dark=2, reason="Tide")
    await confirm(g, "destiny responders", players="target")
    await confirm(g, "destiny reserve", "peer")
    pick, = await g.autocomplete("gm test", "against", "bud star", who=GM)
    hidden = await confirm(g, "gm test", subject="Fog", pool="1 ree", who=GM, against=pick, feed=[3]*3)
    quiet(g)
    assert len(holds(g)) == 1
    concealed(g, "Fog", "Bud", "Star Sewing")
    code = scalar(g, "SELECT shown_id FROM tests")
    await g.cmd("rolls", code="ffeeaa")
    absent = reply(g)
    await g.cmd("rolls", code=code)
    assert reply(g) == absent
    await g.press(hidden, "Reveal", who=GM)
    notified(g, "peer")
    assert "Bud" in messages(g) and "Star Sewing" in messages(g)
    await g.cmd("rolls", code=code)
    quiet(g)
    assert "Fog" in messages(g) and "Star Sewing" in messages(g)
    await confirm(g, "test", GM, subject="Wind", pool="1 ree", against=pick, destiny=True, feed=[3]*3)
    assert not holds(g)
    notified(g, "peer")
    post = await confirm(g, "gm test", sheet=pip, subject=SKILL, against=pick, target=bud, feed=[3]*5)
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])
    concealed(g, "Bud", "Star Sewing", "Kite")
    await g.restart(post, "Reveal", who=GM)
    both_owners(g)
    await g.cmd("gm test", who=GM, subject=SKILL, against="com", sheet=pip)
    assert "public" in messages(g)
    await g.cmd("gm test", who=GM, subject="Wind", pool="1 ree", against=pick, target=pip)
    assert "Drop target" in messages(g)


def both_owners(g):
    recipients = [m for m in g.line["messages"] if (m.get("mentions") or {}).get("users")]
    assert len(recipients) == 1 and not recipients[0]["private"]
    assert sorted(recipients[0]["mentions"]["users"]) == sorted((g.uid("hero"), g.uid("peer")))


async def assisted(g):
    pip, bud = await pair(g)
    helper, = await g.autocomplete("test", "helper", "Bud", sheet=pip)
    await confirm(g, "test", "hero", subject=SKILL, helper=helper, difficulty="still", feed=[3]*4)
    notified(g, "peer")
    assert "Unskilled" in messages(g)
    await g.cmd("rolls", roll=scalar(g, "SELECT test_id FROM tests"))
    assert "helper’s action" in messages(g)
    await train(g, 0, 2)
    await confirm(g, "test", "peer", subject=SKILL, helper=pip, difficulty="still", feed=[3]*3)
    assert "helper’s rank" in messages(g) and "Sun" in messages(g)
    notified(g, "hero")
    await edit(g, await g.cmd("sheet", sheet=bud, who="peer"), "Characteristics", "Root: 5\nDrift: 2\nGlimmer: 1", who="peer")
    chosen, = await g.autocomplete("gm test", "helper", "Bud", who=GM)
    await confirm(g, "gm test", subject=SKILL, sheet=pip, helper=chosen, difficulty="still", feed=[3]*5)
    assert "helper’s characteristic" in messages(g)
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])
    await g.cmd("test", subject=SKILL, helper=999, difficulty="still")
    assert "cast" in messages(g)
    pick, = await g.autocomplete("test", "against", "bud star")
    await g.cmd("test", subject=SKILL, against=pick, helper=bud)
    assert "different sheets" in messages(g)
    await g.cmd("test", subject=SKILL, helper=bud, difficulty="still", adjustments="rank")
    assert "only when both" in messages(g)
    await edit(g, await g.cmd("sheet", sheet=pip), "Characteristics", "Root: 6\nDrift: 2\nGlimmer: 1")
    for word, expected, count in (("characteristic", "characteristic", 6), ("ran", "rank", 5)):
        await confirm(g, "test", "peer", subject=SKILL, helper=pip, difficulty="still",
                      adjustments=word + " 1 boo", feed=[3]*(count+1))
        assert f"helper’s {expected}" in messages(g) and "Other pairing" in messages(g)


async def secret_help(g):
    pip, bud = await pair(g)
    await train(g, 0, 2)
    await edit(g, await g.cmd("sheet", sheet=pip), "Characteristics", "Root: 6\nDrift: 2\nGlimmer: 1")
    post = await confirm(g, "gm test", subject=SKILL, sheet=bud, helper=pip, against="3 2", feed=[3]*9)
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])
    concealed(g, "NPC", "Kite", "Pip", "helper’s")
    for word in ("NPC opposition", "Other pairing", "helper’s characteristic", "Pip"):
        assert word in messages(g)
    await g.restart(post, "Reveal", who=GM)
    both_owners(g)
    for word in ("NPC opposition", "Other pairing", "helper’s characteristic", "Pip"):
        assert word in messages(g)
    retry = await g.press(post, "Reveal", who=GM)
    quiet(g)
    await g.restart(retry, "Post again", who=GM)
    quiet(g)
    assert "Other pairing" in messages(g)


async def stale_gm(g):
    pip, bud = await pair(g)
    await confirm(g, "destiny set", light=2, dark=2, reason="Tide")
    pick, = await g.autocomplete("gm test", "against", "bud star", who=GM)
    for options in (dict(against=pick), dict(difficulty="fear:crackle")):
        preview = await g.cmd("gm test", who=GM, sheet=pip, subject=SKILL, destiny=True, **options)
        await confirm(g, "gm remove", player=person(g))
        await g.cmd("gm invite", player=person(g), who=GM)
        await g.cmd("campaign join", sheet=str(pip))
        fresh = await g.restart(preview, "Confirm", who=GM)
        private(g)
        assert fresh.has("Confirm") and state(g) == dict(light=2, dark=2)
        await g.press(fresh, "Cancel", who=GM)
    await confirm(g, "gm remove", player=person(g, "peer"))
    await g.cmd("gm assistant", person(g, "peer"), True, who=GM)
    preview = await g.cmd("gm test", who="peer", sheet=pip, subject=SKILL, difficulty="fear:crackle", destiny=True)
    for enabled in (False, True):
        await g.cmd("gm assistant", person(g, "peer"), enabled, who=GM)
    await g.restart(preview, "Confirm", who="peer")
    private(g)
    assert "role changed" in messages(g) and not g.line["dice"]
    assert not scalar(g, "SELECT count(*) FROM tests") and state(g) == dict(light=2, dark=2)


async def refusals(g):
    await enter(g)
    pip = scalar(g, "SELECT character_id FROM characters")
    await enter(g, "peer", "Bud")
    bud = scalar(g, "SELECT max(character_id) FROM characters")
    await g.cmd("sheet", name="Wisp")
    draft = scalar(g, "SELECT max(character_id) FROM characters")
    for helper, word in ((pip, "other than"), (bud, "own"), (draft, "Finish")):
        await g.cmd("test", subject=SKILL, sheet=pip, helper=helper, difficulty="still")
        private(g)
        assert word in messages(g)
    await g.cmd("test", subject="Wind", pool="1 ree", helper=bud)
    assert "drop pool" in messages(g)
    await enter(g, name="Moth")
    helper, = await g.autocomplete("test", "helper", "Moth", sheet=pip)
    await confirm(g, "test", "hero", sheet=pip, subject=SKILL, helper=helper, difficulty="still",
                  adjustments="1 boo", feed=[3]*5)
    assert "Moth" in messages(g)


async def stale(g):
    pip, bud = await pair(g)
    pick, = await g.autocomplete("test", "against", "bud star")
    for score, options in (("4", dict(against=pick)), ("5", dict(helper=bud, difficulty="wave"))):
        preview = await g.cmd("test", subject=SKILL, **options)
        await edit(g, await g.cmd("sheet", sheet=bud, who="peer"), "Characteristics",
                   f"Root: {score}\nDrift: {score}\nGlimmer: 1", who="peer")
        fresh = await g.restart(preview, "Confirm")
        assert fresh.has("Confirm") and not scalar(g, "SELECT count(*) FROM tests")
        await g.press(fresh, "Cancel")
    preview = await g.cmd("test", subject=SKILL, against=pick)
    await confirm(g, "gm remove", player=person(g, "peer"))
    await g.press(preview, "Confirm")
    private(g)
    assert "cast" in messages(g) and not scalar(g, "SELECT count(*) FROM tests")


def register(add):
    for case in (opposed, gm, assisted, secret_help, stale_gm, refusals, stale):
        add(case.__name__, case)
