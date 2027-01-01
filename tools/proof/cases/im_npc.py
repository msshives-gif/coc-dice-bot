"""Rolls from invented cards. Check the actual messages, including edits, after every interaction."""
from functools import partial
import re

from cases._made import check_restore, private, read_card
from cases.im_attacks import attack, settled
from cases.im_campaign import GM, player
from cases.im_conditions import LIMIT, MAX, join, slippery
from cases.im_tests import ADD, BURN, REROLL


async def checked(g, play):
    perform = g.perform

    async def check(*args, **kwargs):
        result = await perform(*args, **kwargs)
        for msg in g.line["messages"]:
            if msg.get("private") is False:
                shown = str([msg.get(key) for key in ("content", "embeds", "controls", "files")])
                assert not re.search(r"(?<!\d)(?:843|624|73|67|76|64|78|53|37)(?!\d)", shown), shown
        return result

    g.perform = check
    await play(g)


async def card(g, name="Lark", who=GM):
    await g.cmd("combatant new", name=name, role="Rook", wounds=843, armour="624", who=who)
    n = g.number(name)
    form = await g.cmd("combatant profile", card=n, who=who)
    await g.fill(form, "Sp 73\nTi 67\nWhistling 76\nWhistling (Lilt) 64", who=who)
    assert g.has("im_card_scores", character_id=n, subject="stat:Sp", score=73), g.line["messages"]
    await g.cmd("combatant weapon", card=n, score=78, name="Paddle", skill="Kiting", damage=37,
                traits="Guarded", who=who)
    blade = g.last("im_weapons", "weapon_id", character_id=n)
    assert blade, g.line["messages"]
    entry = await g.autocomplete("combatant weapon", "entry", "Peash", card=n, who=who)
    await g.cmd("combatant weapon", card=n, score=53, entry=entry[0], who=who)
    gun = g.last("im_weapons", "weapon_id", character_id=n)
    assert gun != blade, g.line["messages"]
    await g.cmd("combatant list", card=n, who=who)
    assert g.shows("Magazine 6/6") and g.shows("624") and g.shows("Paddle")
    return n, blade, gun


async def table(g):
    await g.cmd("campaign create", name="Canopy", who=GM)
    target = g.sheet("Rill", Sp=40)
    g.fixture("armed", "Rill", "brolly")
    await join(g, target)
    return target


async def strike(g, ranged, defence):
    target = await table(g)
    n, blade, gun = await card(g)
    if defence == "Dodge":
        await g.cmd("condition add", sheet=n, name="Breezy", who=GM)
        await g.cmd("condition add", sheet=target, name="Breezy")
    post = await attack(g, n, gun if ranged else blade, target, 2, 2, 4, 5, 1, 1, who=GM)
    assert post.has("Dodge") and not post.has(REROLL), g.line["messages"]
    assert g.shows("Dice 22") and g.shows("SL") and g.shows("Lark"), g.line["messages"]
    if defence == "Dodge":
        assert g.shows("Target · Sheet effect")
    number = g.last("tests", "test_id")
    if defence == "late":
        g.later(1801)
        late = await g.cmd("rolls", number=number, who=GM)
        result = await g.press(late, "No answer", who=GM)
    else:
        result = await g.restart(post, defence, feed=(9, 7))
        assert result.has(REROLL)
    assert result.has("Apply"), g.line["messages"]
    done = await g.press(result, "Apply")
    settled(g, "attack", target, critical=True)
    if not ranged:
        assert done.has(MAX), g.line["messages"]
        await g.press(done, MAX, feed=(9, 7))
        assert g.has("im_conditions", character_id=target, name="Homesick")
    await g.cmd("rolls", number=number)
    await g.cmd("rolls", number=number, who=GM)


async def opponents(g):
    n, blade, _ = await card(g)
    other, _, _ = await card(g, "Wren")
    post = await attack(g, n, blade, other, 2, 8, 4, 5, 1, 1, who=GM)
    result = await g.press(post, "Oppose: Paddle", who=GM, feed=(3, 3))
    assert result.has("Apply the blow back"), g.line["messages"]
    await g.press(result, "Apply the blow back", who=GM)
    settled(g, "attack_back", n, critical=True)
    await g.cmd("test", sheet=n, subject="Whistling", opposed=True, who=GM, feed=(2, 1))
    contest = g.last("contests", "contest_id")
    await g.cmd("answer", sheet=other, contest=contest, subject="Whistling (Lilt)", who=GM, feed=(3, 4))
    assert g.has("contests", contest_id=contest, state="answered"), g.line["messages"]


async def access(g):
    target = await table(g)
    n, blade, gun = await card(g, who="peer")
    await g.cmd("test", sheet=n, subject="Spark", who=GM, feed=(2, 3))
    assert g.has("tests", character_id=n, roller=str(g.uid(GM))), g.line["messages"]
    assert await g.autocomplete("attack", "target", "Rill", sheet=n, who=GM)
    assert await g.autocomplete("attack", "weapon", "Paddle", sheet=n, who=GM)
    assert await g.autocomplete("test", "subject", "Whist", sheet=n, who=GM)
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
    other, _, other_gun = await card(g, "Wren")
    await g.cmd("test", sheet=other, subject="Whistling", opposed=True, who="peer", feed=(1, 4))
    contest = g.last("contests", "contest_id")
    await g.cmd("answer", sheet=target, subject="Spark", contest=contest, feed=(5, 6))
    assert g.has("contests", contest_id=contest, state="answered"), g.line["messages"]
    for who, source, weapon in ((GM, n, blade), ("peer", other, other_gun)):
        post = await attack(g, source, weapon, target, 2, 8, 4, 5, 1, 1, who=who)
        result = await g.press(post, "No defence")
        await g.press(result, "Decline")
    secret = await g.cmd("gm test", sheet=other, subject="Kiting", who="peer", feed=(1, 3))
    assert g.shows("73") and secret.has("Reveal"), g.line["messages"]
    await g.press(secret, "Reveal", who="peer")
    before = g.last("tests", "test_id")
    await g.cmd("test", sheet=n, subject="Spark")
    assert g.shows("maker")
    await g.cmd("attack", sheet=n, weapon=gun, target=target)
    assert g.shows("maker")
    await g.cmd("combatant profile", card=n)
    assert g.shows("maker")
    assert not await g.autocomplete("test", "subject", "", sheet=n)
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=False, who=GM)
    await g.cmd("test", sheet=other, subject="Spark", who="peer")
    assert g.shows("maker") and g.last("tests", "test_id") == before


async def gm_restore(g):
    await table(g)
    cid = g.last("campaign_records", "campaign_id")
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
    await g.cmd("combatant new", name="Wisp", role="Rook", wounds=23)
    n = g.number("Wisp")
    await g.cmd("condition add", sheet=n, name="Breezy")
    await check_restore(g, cid, n, "peer", ("wounds", "conditions"))
    await g.press(await g.cmd("gm end", who=GM), "Confirm", who=GM)
    await check_restore(g, cid, n, "peer", ("wounds", "conditions"))


async def gm_read(g):
    await table(g)
    cid = g.last("campaign_records", "campaign_id")
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
    await g.cmd("combatant new", name="Loom", role="Rook", wounds=17, who=GM)
    await g.cmd("gm channel", target=g.channel(930, "forum"), who=GM)
    g.at(931, "public_thread", 930)
    await g.cmd("sheet", sheet=g.number("Loom"), name="Spindle", who=GM)
    copy = g.number("Spindle")
    g.at(965)
    held = await read_card(g, "gm sheet", cid, copy, GM, "peer", "Spindle")
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=False, who=GM)
    await g.press(held, "Next", who="peer")
    assert "Only a current GM" in private(g) and "Spindle" not in private(g)
    await g.restart(held, "Next", who="peer")
    assert "Spindle" not in private(g)
    await g.cmd("gm assistant", player=player(g, "peer"), enabled=True, who=GM)
    await g.cmd("combatant new", name="Wisp", role="Rook", wounds=23, toughness=4)
    n = g.number("Wisp")
    await g.cmd("condition add", sheet=n, name="Breezy")
    for archived in (False, True):
        if archived:
            await g.press(await g.cmd("gm end", who=GM), "Confirm", who=GM)
            await read_card(g, "gm sheet", cid, copy, GM, "peer", "Spindle")
        for who in (GM, "peer", "975"):
            page = await read_card(g, "gm sheet", cid, n, "hero", who, "Wisp", denied=who == "975")
            if who != "975":
                wounds = await g.press(page, "Next", who=who)
                assert "Breezy" in private(g)
                assert not any(wounds.has(key) for key in ("Edit", "Delete", "Rest", "Full day"))
                rows = await g.press(wounds, "Conditions", who=who)
                assert not rows.has("Add a condition")
                assert "Breezy" in private(g)
                await g.restart(rows, "View sheet", who=who)
                assert "cannot be changed from here" in private(g)
    await g.cmd("campaign create", name="Harbor", who=GM)
    other = g.last("campaign_records", "campaign_id")
    await read_card(g, "gm sheet", other, n, "hero", GM, "Wisp", denied=True)
    await read_card(g, "gm sheet", cid, n, "hero", GM, "Wisp")
    await g.cmd("combatant edit", card=n, wounds=38, who=GM)
    assert g.has("im_combatants", character_id=n, maximum=23)


async def plain(g):
    n, blade, gun = await card(g)
    await g.cmd("condition add", sheet=n, name="Breezy", who=GM)
    post = await g.cmd("test", sheet=n, subject="Whistling", who=GM, feed=(8, 6))
    assert g.shows("Sheet effect") and not any(post.has(k) for k in (ADD, REROLL, BURN))
    number = g.last("tests", "test_id")
    await g.cmd("rolls", number=number, who=GM)
    assert g.shows("76") and g.shows("Breezy")
    await g.cmd("rolls", number=number)
    assert not g.shows("76") and not g.shows("Breezy")
    await g.cmd("test", sheet=n, subject="Spark", who="hero")
    assert g.shows("maker")
    await g.cmd("combatant weapon", card=n, weapon=blade, name="Oops", score=53, who=GM)
    assert g.has("im_card_weapons", weapon_id=blade, score=78), g.line["messages"]
    await g.cmd("combatant disarm", card=n, weapon=blade, who=GM)
    assert not g.has("im_weapons", weapon_id=blade) and g.has("im_weapons", weapon_id=gun)
    hit = await g.cmd("wound damage", sheet=n, amount=843, who=GM)
    await g.press(hit, MAX, who=GM, feed=(9, 7))
    assert g.has("im_conditions", character_id=n, name="Homesick"), g.line["messages"]


async def paid_limit(g):
    post = await g.press(await slippery(g), ADD)
    ask = await g.press(post, LIMIT)
    assert ask.has("Confirm") and g.shows("Spent Fate stays spent.")
    await g.press(ask, "Confirm")
    assert g.shows("-0 SL") and g.has("im_sheets", character_id=g.number("Thread"), fate_now=2)


async def reread(g):
    post = await slippery(g, (4, 2), limit=False)
    assert post.has(REROLL)
    result = await g.press(post, "No defence", who="peer")
    assert result.get(REROLL)[2].disabled
    assert "Read as 24" in str(g.line["messages"])


def register(add):
    add("gm_read", gm_read)
    add("gm_restore", gm_restore)
    for case in (plain, opponents, access):
        add(case.__name__, partial(checked, play=case))
    for ranged in (False, True):
        for defence in ("Dodge", "late", *(("Oppose: Brolly",) if not ranged else ())):
            add(("ranged." if ranged else "melee.") + defence.split(":")[0],
                partial(checked, play=partial(strike, ranged=ranged, defence=defence)))
    add("paid_limit", paid_limit)
    add("reread", reread)
