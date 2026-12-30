"""Concurrent post controls, payer roles, expiration and shared critical payments."""
from cases.eote_campaign import GM, cast, confirm, notified, person
from cases.eote_checks import pair
from cases.eote_encounters import lookup
from cases.eote_fights import SHOT, card, equip
from cases.eote_table import messages, private, scalar, setup, train

GOOD, BAD = "Spend advantage", "Spend threat"


async def choose(g, post, index=0, count=None, who="hero", side=GOOD):
    menu = await g.press(post, side, who=who)
    step = await g.option(menu, g.r.MENU, index, who=who)
    return await g.fill(step, str(count), who=who) if count else step


async def skill(g, feed, who="hero", **kwargs):
    return await confirm(g, "test", who, subject="kite_mending", difficulty="still",
                         feed=[*feed, *([3]*12)], **kwargs)


async def strain(g):
    await cast(g)
    assert not (await skill(g, [4, 4, 4])).has(GOOD)
    post = await g.cmd("cast encounter", who=GM)
    await g.press(post, "Second manoeuvre")
    roll = await skill(g, [4, 4, 4])
    await choose(g, roll, count=9)
    private(g)
    stale = await choose(g, roll, count=1)
    ask = await choose(g, roll, count=1)
    await g.press(ask, "Confirm")
    assert scalar(g, "SELECT strain FROM eote_sheets") == 2, messages(g)
    await g.press(stale, "Confirm")
    assert scalar(g, "SELECT strain FROM eote_sheets") == 2
    refused = await choose(g, roll, count=3)
    assert not refused.has("Confirm") and "at most 2" in messages(g)
    assert scalar(g, "SELECT sum(ordinary) FROM eote_spends") == 1
    ask = await choose(g, roll, count=2)
    await g.press(ask, "Confirm")
    await g.press(roll, GOOD)
    assert not scalar(g, "SELECT strain FROM eote_sheets")
    await lookup(g)


async def complication(g):
    await cast(g)
    await g.cmd("gm assistant", who=GM, player=person(g, "peer"), enabled=True)
    await g.cmd("cast encounter", who=GM)
    roll = await skill(g, [3, 3, 3, 4], adjustments="1 set")
    await g.press(roll, BAD)
    private(g)
    ask = await choose(g, roll, count=2, side=BAD, who="peer")
    await g.press(ask, "Confirm", who="peer")
    notified(g, "hero")
    assert scalar(g, "SELECT strain FROM eote_sheets") == 2
    await lookup(g)


async def opponent(g, kind):
    await cast(g)
    n = await card(g, kind)
    await g.cmd("cast encounter", who=GM)
    roll = await skill(g, [4, 3, 3], GM, sheet=n)
    menu = await g.press(roll, GOOD, who=GM)
    form = await g.press(menu, "Other agreed spend", who=GM)
    ask = await g.fill(form, "Silence the bell", "1", "0", who=GM)
    await g.press(ask, "Confirm", who=GM)
    await lookup(g, GM)
    roll = await skill(g, [3, 3, 3, 4], GM, sheet=n, adjustments="1 set")
    ask = await choose(g, roll, count=1, side=BAD, who=GM)
    await g.press(ask, "Confirm", who=GM)
    field = "strain" if kind == "nemesis" else "wounds"
    assert scalar(g, f"SELECT {field} FROM eote_sheets WHERE character_id={n}") == 1, messages(g)
    await lookup(g, GM)


async def attack(g):
    a, b = await pair(g)
    weapon = await equip(g, a)
    await confirm(g, "cast adjust", sheet=a, field="strain", amount=2, reason="Hike")
    return await confirm(g, "attack", "hero", weapon=weapon, target=b, feed=[4, 6, 4]+[3]*8)


async def expired_redraw(g):
    roll = await attack(g)
    assert not roll.get(GOOD)[2].disabled
    fresh = await g.click(roll.get("Decline hit"), "Decline hit", "peer", elapsed=901)
    assert fresh.get(GOOD)[2].disabled and "15-minute window closed" in messages(g)


async def split(g, first):
    roll = await attack(g)
    if first:
        await g.fill(await g.press(roll, "Buy critical (1–2)"), "1", feed=[13])
    await g.press(await choose(g, roll, count=2), "Confirm")
    if not first:
        new = await g.cmd("rolls", roll=scalar(g, "SELECT test_id FROM tests"))
        await g.fill(await g.press(new, "Buy critical (1–1)"), "1", feed=[13])
    assert scalar(g, "SELECT count(*) FROM eote_spends") == 1
    assert scalar(g, "SELECT count(*) FROM test_versions") == 2
    await lookup(g)


async def options(g):
    roll = await attack(g)
    await g.press(await choose(g, roll, index=1), "Confirm")
    await lookup(g)
    await g.cmd("cast encounter", who=GM)
    reminder = await skill(g, [4, 4, 3])
    await g.press(await choose(g, reminder, index=1), "Confirm")
    await lookup(g)
    await train(g, 0, 1)
    triumph = await skill(g, [1, 4, 3])
    ask = await choose(g, triumph, index=1, count=1)
    resume = await g.restart(ask, "Confirm")
    if resume.has("Resume"):
        fresh = await g.press(resume, "Resume")
        await g.press(fresh, "Confirm")
    assert scalar(g, "SELECT sum(special) FROM eote_spends") == 1, messages(g)
    await lookup(g)
    await g.click(triumph.get(GOOD), GOOD, "hero", elapsed=901)


async def special(g):
    await cast(g)
    await g.cmd("cast encounter", who=GM)
    roll = await skill(g, [3, 3, 3, 1], adjustments="2 upd")
    await g.press(await choose(g, roll, 2, who=GM, side=BAD), "Confirm", who=GM)
    await lookup(g)


async def legacy(g):

    roll = await attack(g)
    form = await g.press(roll, "Buy critical (1–2)")
    setup(g, "legacy_payment")
    await g.fill(form, "1", feed=[13])
    await g.press(roll, GOOD)
    assert "settle spends" in messages(g).lower(), messages(g)
    await lookup(g)


async def keep(g, transfer):
    from cases import _housekeeping
    from cases.eote_advancement import buy, funds
    from cases.eote_gear import add

    n = await cast(g)
    await funds(g)
    await buy(g, "Buy talent", "Float", "Loom", "1")
    await add(g, 2)
    await equip(g, n, ("Flute", "kit", "+4 2 nes 1", "", ""))
    await g.cmd("cast encounter", who=GM)
    roll = await skill(g, [4, 4, 4])
    if transfer:
        setup(g, "move_progress")
    else:
        await confirm(g, "campaign leave", "hero")
        await g.press(await _housekeeping.card(g, n), "Archive")
        await g.press(await _housekeeping.card(g, n), "Restore")
    await g.cmd("sheet", sheet=n, who="peer" if transfer else "hero")
    assert tuple(g.db.execute("SELECT earned, experience, credits FROM eote_sheets").fetchone()) == (360, 298, 100)
    assert scalar(g, "SELECT count(*) FROM eote_talents") == scalar(g, "SELECT count(*) FROM eote_gear") == 1
    await g.press(roll, GOOD)
    assert not scalar(g, "SELECT count(*) FROM eote_spends")
    private(g)


async def conditions(g):
    a, b = await pair(g)
    await g.cmd("cast encounter", who=GM)
    roll = await skill(g, [4, 4, 4])
    menu = await g.press(roll, GOOD)
    assert menu.get("Recover strain here")[2].disabled
    assert "Fray a ribbon" not in messages(g) and "Brighten a friend" in messages(g)
    assert "Unfasten a cloak" in messages(g)
    for damage, face, hit, penetrated in ((8, 6, False, False), (0, 4, True, False), (8, 4, True, True)):
        weapon = await equip(g, a, ("Stick", "kit", f"{damage} 2 nes", "fla", ""))
        roll = await confirm(g, "attack", "hero", weapon=weapon, target=b, feed=[face, 6, 3, 3])
        assert roll.has("Apply hit") == penetrated
        await g.press(roll, GOOD)
        assert ("Fray a ribbon" in messages(g)) == penetrated, messages(g)
        assert ("Flare" in messages(g)) == hit
        assert "Snag a sleeve" in messages(g)
    for fields, distance in ((SHOT, {"distance": "bank"}), (("Twig", "kit", "1 2 nes", "", ""), {})):
        weapon = await equip(g, a, fields)
        roll = await confirm(g, "attack", "hero", weapon=weapon, target=b, feed=[3, 3, 3, 4] if not distance else [3, 3, 4],
                             **distance)
        await g.press(roll, BAD, who=GM)
        assert ("Raise a mist" in messages(g)) == bool(distance), messages(g)


async def activation(g):
    post = await attack(g)
    quote = await choose(g, post, index=1)
    setup(g, "reprice")
    await g.press(quote, "Confirm")
    assert not scalar(g, "SELECT count(*) FROM eote_spends")
    await g.press(post, GOOD)
    assert "original terms" in messages(g) and "Flare" not in messages(g)
    setup(g, "unusual")
    weapon = scalar(g, "SELECT weapon_id FROM eote_weapons")
    target = scalar(g, "SELECT max(character_id) FROM characters")
    for face in (4, 6):
        roll = await confirm(g, "attack", "hero", weapon=weapon, target=target, feed=[face, 6, 3, 3])
        await g.press(roll, GOOD)
        assert "miss only" in messages(g)
        assert "Flare" not in str([m.get("controls") for m in g.line["messages"]])
    setup(g, "restore")
    setup(g, "earlier_attack")
    old = await confirm(g, "attack", "hero", weapon=weapon, target=target, feed=[4, 6, 3, 3])
    assert not old.has(GOOD) and "Remaining" not in messages(g)
    history = await g.cmd("rolls", roll=scalar(g, "SELECT max(test_id) FROM tests"))
    assert not history.has(GOOD) and "Remaining" not in messages(g)


def register(add):
    add("conditions", conditions)
    add("activation", activation)
    add("legacy", legacy)
    add("archive", keep, False)
    add("host", keep, True)
    for case in (strain, complication, options, special, expired_redraw):
        add(case.__name__, case)
    for kind in ("minion", "rival", "nemesis"):
        add(kind, opponent, kind)
    add("buy_first", split, True)
    add("buy_last", split, False)
