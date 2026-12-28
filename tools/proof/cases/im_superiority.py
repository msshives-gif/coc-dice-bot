"""Campaign decisions and the roller's choice. All values are invented."""
from cases.im_attacks import armed, seated
from cases.im_card_rolls import GM, attack, ready, remove, table
from cases.im_conditions import MAX, join
from cases.im_corruption import APPLY
from cases.im_influence import APPLY as PRIVATE, ASK, REVEAL, grid, preview, request
from cases.im_npc import card as make_card
from cases.im_standing import add as add_row
from cases.im_tests import ADD, REROLL

USE = "~Use Superiority"


async def gm(g, action, amount=None, who=GM):
    return await g.cmd("gm superiority", action=action, who=who, **({} if amount is None else dict(amount=amount)))


async def pool(g):
    hero = await table(g)
    await gm(g, "prepare", 4)
    assert g.has("im_superiority", total=4), g.line["messages"]
    await g.press(await g.cmd("help"), g.r.MENU, value="superiority")
    assert g.shows("Use Superiority") and g.shows("/combatant profile")
    await g.cmd("campaign info")
    await g.cmd("gm panel", who=GM)
    await gm(g, "gain")
    await gm(g, "raise", 1)
    await gm(g, "surprise")
    await gm(g, "gain")
    await gm(g, "loss")
    await gm(g, "lower", 1)
    await gm(g, "surprised")
    await gm(g, "set", 4)
    await gm(g, "raise", 1, "hero")
    await g.cmd("gm panel", who=GM)
    post = await g.cmd("test", sheet=hero, subject="Spark", feed=(8, 6))
    assert post.has(USE), g.line["messages"]
    await g.press(post, USE)
    assert g.shows("Superiority +4 SL") and g.shows("+0 SL ·")
    await g.again("hero", same=True)
    await g.press(post, USE)
    assert g.last("test_versions", "version", test_id=g.last("tests", "test_id")) == 2
    assert g.has("im_superiority", revision=g.last("im_superiority", "revision"), total=4)


async def race(g):
    hero = await table(g)
    await gm(g, "set", 2)
    await gm(g, "fight")
    post = await g.cmd("test", sheet=hero, subject="Spark", feed=(8, 6))
    number = g.last("tests", "test_id")
    await g.press(post, USE, who=GM)
    assert g.shows("Only the player who rolled")
    assert g.last("test_versions", "version", test_id=number) == 1
    await g.restart(post, USE)
    assert g.shows("Superiority +2 SL")
    await g.dead(post, USE, "hero", True)
    assert g.last("test_versions", "version", test_id=number) == 2
    paid = await g.press(await g.cmd("rolls", number=number), ADD)
    assert g.shows("bought +1") and g.shows("Superiority +2 SL")
    await g.press(paid, REROLL, feed=(5, 2))
    assert g.shows("Dice 52") and g.shows("Superiority +2 SL") and g.shows("bought +1")
    await gm(g, "set", 5)
    await g.restart()
    await g.cmd("rolls", number=number)
    assert g.shows("Superiority +2 SL") and g.shows("+2 SL ·")


async def refusals(g):
    hero = g.number("Amber")
    post = await g.cmd("test", sheet=hero, subject="Spark", feed=(3, 4))
    assert not post.has(USE) and not g.shows("Superiority")
    hero = await table(g)
    await gm(g, "set", 1)
    await gm(g, "fight")
    post = await g.cmd("test", sheet=hero, subject="Spark", feed=(8, 6))
    await gm(g, "lower", 8)
    await g.press(post, USE)
    assert g.shows("This is out of date.") and g.shows("no Superiority"), g.line["messages"]
    current = await g.cmd("rolls", number=g.last("tests", "test_id"))
    assert current.get(USE)[2].disabled
    await gm(g, "gain")
    hidden = await g.cmd("gm test", sheet=hero, subject="Spark", who=GM, feed=(4, 1))
    assert not hidden.has(USE) and g.shows("secret GM test")
    await g.cmd("gm channel", link=False, who=GM)
    await g.press(post, USE)
    assert g.shows("linked campaign channel") and all(m["private"] for m in g.line["messages"])


async def standalone(g):
    async def check(post, who="hero"):
        assert not post.has(USE) and not g.shows("Superiority")
        copy = await g.cmd("rolls", number=g.last("tests", "test_id"), who=who)
        assert g.shows("Dice") and not copy.has(USE) and not g.shows("Superiority")

    hero, blade = armed(g, "Iris", "hero", "brolly")
    target, _ = await seated(g, "Elm", "peer")
    await check(await g.cmd("test", sheet=hero, subject="Spark", feed=(3, 4)))
    await check(await attack(g, hero, blade, target, 3, 2, 4, 5, 1, 1))
    card, _, _ = await make_card(g)
    await g.fill(await g.cmd("combatant profile", card=card, who=GM), "Sp 73\nResolve 2", who=GM)
    await check(await g.cmd("test", sheet=card, subject="Spark", who=GM, feed=(4, 1)), GM)


async def opposed(g):
    hero = await table(g)
    await gm(g, "set", 4)
    await gm(g, "fight")
    await g.cmd("test", sheet=hero, subject="Spark", opposed=True, feed=(6, 1))
    n = g.last("tests", "test_id")
    await g.cmd("answer", contest=g.last("contests", "contest_id"), subject="Spark", who="peer", feed=(3, 2))
    post = await g.cmd("rolls", number=n)
    await g.press(post, USE)
    assert g.shows("Superiority +4 SL") and g.shows("wins by higher SL · final +1 SL")


async def strike(g):
    hero, blade, n, _ = await ready(g)
    await gm(g, "prepare", 4)
    await gm(g, "fight")
    await g.fill(await g.cmd("combatant profile", card=n, who=GM), "Sp 78\nResolve 3", who=GM)
    assert g.has("im_card_scores", character_id=n, subject="meta:Resolve", score=3)
    opening = await attack(g, hero, blade, n, 3, 3, 4, 5, 1, 1)
    assert not g.shows("Resolve 3") and g.shows("ally’s once-per-encounter Resolve reduction")
    first = g.last("tests", "test_id")
    await g.cmd("rolls", number=first, who=GM)
    assert g.shows("Resolve 3") and g.shows("Desperate"), g.line["messages"]
    await g.press(opening, "No defence", who=GM)
    post = await g.cmd("rolls", number=first)
    await g.press(post, USE)
    assert g.shows("Superiority +4 SL"), g.line["messages"]
    current = await g.cmd("rolls", number=first, who=GM)
    await g.press(current, "Apply", who=GM)
    assert "record Gain with /gm superiority" in str(g.line["messages"])
    assert g.has("im_critical_wounds", character_id=n) and g.has("im_sheets", character_id=n, wounds=12)
    await g.cmd("rolls", number=first)
    assert not g.shows("Resolve 3") and g.shows("Superiority +4 SL")
    await gm(g, "gain")
    await g.cmd("test", sheet=n, subject="Spark", who=GM)
    assert g.shows("already defeated")


async def copy(g):
    _, _, n, _ = await ready(g)
    await g.fill(await g.cmd("combatant profile", card=n, who=GM), "Resolve 0", who=GM)
    await g.cmd("sheet", sheet=n, name="Cloud", who=GM)
    other = g.number("Cloud")
    page = await g.cmd("sheet", sheet=other, who=GM)
    assert not page.has("Influence")
    assert not (await g.press(page, "Next", who=GM)).has("Influence")
    assert not await g.autocomplete("test", "influence", "", sheet=other, who=GM)
    assert not g.has("im_standing", character_id=other)
    weapon = g.last("im_weapons", "weapon_id", character_id=other)
    assert g.has("im_card_weapons", character_id=other, weapon_id=weapon, score=74)
    await remove(g, n, GM)
    assert not g.has("im_card_scores", character_id=n)
    assert g.has("im_card_scores", character_id=other, score=0, subject="meta:Resolve")


async def influence(g):
    await grid(g)
    await gm(g, "set", 2)
    await gm(g, "fight")
    wait = await request(g)
    await g.press(wait, USE)
    assert g.shows("earlier reading") and g.shows("Superiority +2 SL")
    now = await g.cmd("rolls", number=g.last("tests", "test_id"))
    assert g.shows("Superiority +2 SL")


async def contacts(g):
    await grid(g)
    hero = g.number("Amber")
    page = await add_row(g, await g.section(hero, "Influence"), "Hill", 2)
    await add_row(g, page, "Hill", 1, "Kite")
    personal, proxy = await g.autocomplete("test", "influence", "Kite", sheet=hero)
    await gm(g, "prepare", 2)
    await gm(g, "fight")

    async def roll(choice):
        return await g.cmd("test", sheet=hero, subject="Spark", influence=choice, feed=(8, 6))

    own = await g.press(await roll(personal), USE)
    assert own.get(ASK)[2].disabled and g.shows("Influence +6") and g.shows("**+4 SL")
    contact = await roll(proxy)
    number = g.last("tests", "test_id")
    assert g.shows("Influence +2") and g.shows("**-2 SL")
    waiting = await g.press(contact, ASK)
    assert not waiting.has("Restore personal faction")
    changed = await g.press(waiting, USE)
    assert g.has("im_influence_requests", test_id=number, status="changed")
    assert g.shows("earlier reading") and g.shows("**+0 SL") and g.shows("Superiority +2 SL")
    view = await preview(g, await g.press(changed, ASK))
    assert g.shows("Target 44 · +6 SL")
    await g.press(view, PRIVATE, who=GM)
    assert g.has("im_influence_requests", test_id=number, status="private", version=2)
    await g.cmd("rolls", number=number)
    assert g.shows("**+0 SL") and not g.shows("Thorns")

    boosted = await g.press(await g.press(await roll(proxy), ASK), USE)
    restored = await g.restart(boosted, "Restore personal faction")
    assert restored.get(ASK)[2].disabled and not restored.has("Restore personal faction")
    assert g.shows("Influence +6") and g.shows("**+4 SL") and g.shows("Superiority +2 SL")
    corrected = await g.fill(await g.press(restored, "Set added SL"), "1")
    assert g.shows("typed +1") and g.shows("**+5 SL")
    await g.press(corrected, ADD)
    assert g.shows("bought +1") and g.shows("**+6 SL") and g.shows("Influence +6")


async def condition(g):
    hero = await table(g)
    await gm(g, "set", 2)
    await gm(g, "fight")
    await g.cmd("condition add", sheet=hero, name="Breezy")
    post = await g.cmd("test", sheet=hero, subject="Whistling", feed=(8, 2))
    bonus = await g.press(post, USE)
    await g.press(bonus, "+1 Disadvantage · effect 2")
    assert g.shows("Superiority +2 SL") and g.shows("Breezy")


async def corruption(g):
    hero, _, card, _ = await ready(g)
    for key in ("Bl", "Fl"):
        g.fixture("score", "Rill", key, 23)
    await gm(g, "fight")
    offer = await g.cmd("wound corruption", sheet=hero, amount=9)
    post = await g.press(offer, "Resist · Kiting", feed=(3, 2))
    number = g.last("tests", "test_id")
    revision = g.last("characters", "revision", character_id=hero)
    await gm(g, "set", 2)
    await g.fill(await g.cmd("combatant profile", card=card, who=GM), "Sp 72\nResolve 4", who=GM)
    assert g.has("im_card_scores", character_id=card, subject="meta:Resolve", score=4)
    await g.cmd("wound corruption", sheet=card, amount=2, who=GM)
    assert not g.has("im_corruption", character_id=card)
    assert g.has("characters", character_id=hero, revision=revision)
    boosted = await g.press(await g.cmd("rolls", number=number), USE)
    assert g.shows("Superiority +2 SL")
    await g.press(post, APPLY)
    assert g.has("im_corruption", character_id=hero, test_id=number, total=0)
    bought = await g.press(boosted, ADD)
    due = await g.press(bought, APPLY)
    assert g.has("im_corruption", character_id=hero, total=5, due=1)
    threshold = await g.press(due, "Test · Kiting", feed=(6, 3))
    latest = g.last("tests", "test_id")
    await g.restart(threshold, USE)
    await g.press(await g.cmd("wound corruption", sheet=hero), APPLY)
    assert g.has("im_corruption", character_id=hero, total=5, due=0, pending="{}")
    assert g.last("test_versions", "version", test_id=latest) == 2
    # A still unused bonus on a fresh test cannot change the decision after Apply.
    opening = await g.cmd("wound corruption", sheet=hero, amount=1)
    late = await g.press(opening, "Resist · Kiting", feed=(1, 2))
    closed = g.last("tests", "test_id")
    await g.press(late, APPLY)
    await g.press(late, USE)
    assert g.shows("This roll can’t be changed.")
    assert g.last("test_versions", "version", test_id=closed) == 1
    assert g.has("im_corruption", character_id=hero, total=5, due=0)


async def corruption_copy(g):
    hero = g.sheet("Shade", Sp=44, Bl=23, Fl=23)
    page = await add_row(g, await g.section(hero, "Influence"), "Hill", 2)
    await add_row(g, page, "Hill", -1, "Kite", "4")
    for kind, name in (("Mutation", "Moss"), ("Malignancy", "Clay")):
        page = await g.section(hero, "Mutations & Malignancies")
        await g.fill(await g.press(page, "Add by hand"), kind, name, "Leave footprints.")
    await g.cmd("wound corruption", sheet=hero, amount=3, correction=True)
    offer = await g.cmd("wound corruption", sheet=hero, amount=7)
    post = await g.press(offer, "Resist · Kiting", feed=(3, 2))
    roll = g.last("tests", "test_id")
    await g.cmd("sheet", sheet=hero, name="Dune")
    assert not g.has("characters", name="Dune") and g.shows("Finish the Corruption exposure test")
    assert g.has("im_corruption", character_id=hero, test_id=roll)
    await g.press(post, APPLY)
    await g.cmd("sheet", sheet=hero, name="Dune")
    other = g.number("Dune")
    assert g.has("im_standing_seed", character_id=other)
    assert g.has("im_standing", character_id=other, faction="Hill", contact="", rating=2)
    assert g.has("im_standing", character_id=other, contact="Kite", rating=-1, temporary=4)
    for name in ("Moss", "Clay"):
        assert g.has("im_afflictions", character_id=other, name=name, summary="Leave footprints.")
    assert g.has("im_corruption", character_id=other, total=9, due=1)
    assert g.last("im_corruption", "test_id", character_id=other) is None
    await g.cmd("wound corruption", sheet=other, amount=1, correction=True)
    assert g.has("im_corruption", character_id=other, total=10)
    assert g.has("im_corruption", character_id=hero, total=9, due=1)


async def phases(g):
    hero, blade, card, _ = await ready(g)
    await gm(g, "prepare", 3)
    await g.fill(await g.cmd("combatant profile", card=card, who=GM), "Resolve 2", who=GM)
    before = await g.cmd("test", sheet=hero, subject="Spark", feed=(8, 6))
    number = g.last("tests", "test_id")
    assert not before.has(USE) and g.shows("choose Start combat") and g.shows("-4 SL")
    await attack(g, hero, blade, card, 6, 6, 4, 5, 1, 1)
    await g.cmd("rolls", number=g.last("tests", "test_id"), who=GM)
    assert g.shows("Resolve 2") and not g.shows("Desperate")
    await gm(g, "fight")
    old = await g.cmd("rolls", number=number)
    assert not old.has(USE) and g.shows("made outside combat")
    active = await g.cmd("test", sheet=hero, subject="Spark", feed=(8, 6))
    assert active.has(USE)
    await g.press(await gm(g, "end"), "Confirm", who=GM)
    assert g.shows("End combat") and g.shows("Superiority 0") and g.shows("preparation")
    await g.press(active, USE)
    assert g.shows("earlier encounter")
    after = await g.cmd("test", sheet=hero, subject="Spark", feed=(8, 6))
    assert not after.has(USE) and g.shows("choose Start combat")
    await gm(g, "fight")
    await gm(g, "set", 3)
    await g.restart(active, USE)
    assert g.shows("earlier encounter")


async def encounter(g):
    hero, blade, card, _ = await ready(g)
    await gm(g, "prepare", 1)
    await gm(g, "fight")
    await g.fill(await g.cmd("combatant profile", card=card, who=GM), "Resolve 2", who=GM)
    post = await attack(g, hero, blade, card, 6, 6, 4, 5, 1, 1)
    first = g.last("tests", "test_id")
    await g.press(post, "No defence", who=GM)
    old = await g.cmd("rolls", number=first)
    assert g.shows("-2 SL") and g.shows("Fumble") and old.has("Use Superiority · +1 SL")
    await g.press(await gm(g, "prepare", 3), "Confirm", who=GM)
    await g.press(old, USE)
    assert g.shows("earlier encounter")
    await gm(g, "fight")
    await g.restart(old, USE)
    assert g.shows("earlier encounter") and not g.has("test_versions", test_id=first, version=2)
    for who in ("hero", GM):
        post = await g.cmd("rolls", number=first, who=who)
        assert not post.has(USE) and g.shows("earlier encounter") and not g.shows("Desperate")
        assert g.shows("Fumble") and not post.has("Apply")


async def instant(g):
    hero = await table(g)
    await gm(g, "prepare", 3)
    await gm(g, "fight")
    post = await g.press(await g.cmd("wound damage", sheet=hero, amount=19), MAX, feed=(6, 3))
    assert g.has("im_conditions", character_id=hero, name="Homesick")
    for public in (True, False):
        if not public:
            post = await g.cmd("rolls", number=g.last("tests", "test_id"))
        assert g.shows("settled at once") and not g.shows("Superiority 3")
        assert not any(post.has(key) for key in (USE, REROLL, ADD))
    await g.cmd("condition add", sheet=hero, name="Breezy")
    check = await g.press(await g.wounds_page(hero), "Roll Whistling · Breezy", feed=(1, 3))
    assert not check.has(USE) and g.shows("settled at once") and not g.shows("Superiority 3")


async def stale(g):
    hero = await table(g)
    await gm(g, "prepare", 3)
    await gm(g, "fight")
    post = await g.cmd("test", sheet=hero, subject="Spark", feed=(8, 6))
    number = g.last("tests", "test_id")
    assert post.has("Use Superiority · +3 SL")
    await gm(g, "loss")
    latest = await g.press(post, USE)
    assert g.shows("This is out of date.") and latest.has("Use Superiority · +1 SL")
    assert not g.has("test_versions", test_id=number, version=2)
    copy = await g.cmd("rolls", number=number)
    await gm(g, "raise", 1)
    changed = await g.restart(copy, USE)
    assert g.shows("This is out of date.") and changed.has("Use Superiority · +2 SL")
    await g.press(changed, USE)
    assert g.shows("Superiority +2 SL") and g.shows("**-2 SL")


async def capped(g):
    await grid(g)
    hero = g.number("Amber")
    g.fixture("score", "Amber", "Sp", 80)
    g.fixture("score", "Amber", "Bl", 30)
    await gm(g, "prepare", 3)
    await gm(g, "fight")
    await g.cmd("condition add", sheet=hero, name="Tangled")
    post = await g.cmd("test", sheet=hero, subject="Whistling", feed=(2, 1))
    number = g.last("tests", "test_id")
    wait = await g.press(post, ASK)
    assert g.shows("**+3 SL") and wait.get(USE)[2].disabled and g.shows("cannot change this reading")
    assert g.has("im_influence_requests", test_id=number, status="waiting")
    assert not g.has("test_versions", test_id=number, version=2)
    limited = await g.cmd("test", sheet=hero, subject="Spark", feed=(2, 1))
    assert g.shows("**-0 SL") and limited.get(USE)[2].disabled and g.shows("cannot change this reading")
    reread = await g.fill(await g.press(wait, "Set added SL"), "-5")
    assert not reread.get(USE)[2].disabled


async def injuries(g):
    hero, _, card, cane = await ready(g)
    await gm(g, "prepare", 3)
    await gm(g, "fight")
    for first in (True, False):
        post = await attack(g, card, cane, hero, 3, 3, 4, 5, 1, 1, who=GM)
        await g.press(await g.press(post, "No defence"), "Apply")
        messages = str(g.line["messages"])
        assert "Critical Wound #" in messages
        assert ("record Loss with /gm superiority" in messages) == first
        assert g.last("im_superiority", "revision") == 2


async def quiet(g):
    hero = await table(g)
    for key in ("Bl", "Fl"):
        g.fixture("score", "Rill", key, 23)
    await gm(g, "prepare", 3)
    offer = await g.cmd("wound corruption", sheet=hero, amount=9)
    post = await g.press(offer, "Resist · Kiting", feed=(3, 2))
    assert not post.has(USE) and g.shows("choose Start combat")
    due = await g.press(post, APPLY)
    threshold = await g.press(due, "Test · Kiting", feed=(6, 3))
    assert not threshold.has(USE) and g.shows("choose Start combat")
    await gm(g, "fight")
    old = await g.cmd("rolls", number=g.last("tests", "test_id"))
    assert not old.has(USE) and g.shows("made outside combat")


async def late_defence(g):
    hero, _, card, cane = await ready(g)
    await gm(g, "prepare", 3)
    await gm(g, "fight")
    post = await attack(g, card, cane, hero, 3, 3, 4, 5, 1, 1, who=GM)
    await g.press(await gm(g, "prepare", 3), "Confirm", who=GM)
    await gm(g, "fight")
    answer = await g.press(post, "Dodge", feed=(6, 2))
    assert not answer.has(USE) and g.shows("earlier encounter")


async def outside_opener(g, weapon=False):
    if weapon:
        card, blade, _ = await make_card(g, "EarlyCard")
    hero = await table(g)
    await gm(g, "prepare", 3)
    await gm(g, "fight")
    if weapon:
        await g.cmd("test", sheet=hero, subject="Spark", feed=(5, 2))
        post = await attack(g, card, blade, hero, 2, 2, 4, 5, 1, 1, who=GM)
        answer = await g.press(post, "Dodge", feed=(6, 2))
    else:
        await g.cmd("test", subject="Spark", value=50, opposed=True, who=GM, feed=(4, 3))
        answer = await g.cmd("answer", contest=g.last("contests", "contest_id"), sheet=hero,
                             subject="Spark", feed=(6, 2))
    assert answer.has(USE) and not g.shows("earlier encounter")
    await g.restart(answer, USE)
    assert g.shows("Superiority +3 SL")


async def standalone_card(g, strike):
    await table(g)
    await gm(g, "prepare", 3)
    await gm(g, "fight")
    card, _, _ = await make_card(g, "Finch")
    await g.fill(await g.cmd("combatant profile", card=card, who=GM), "Sp 73\nResolve 2", who=GM)
    hero, blade = armed(g, "Iris", "peer", "brolly")
    if strike:
        await attack(g, hero, blade, card, 3, 2, 4, 5, 1, 1, who="peer")
    else:
        await g.cmd("test", sheet=hero, subject="Spark", opposed=True, who="peer", feed=(4, 3))
        await g.cmd("answer", contest=g.last("contests", "contest_id"), sheet=card,
                    subject="Spark", who=GM, feed=(6, 2))
    for message in g.line["messages"]:
        if not message["private"]:
            assert "Resolve 2" not in str(message), message
    number = g.last("tests", "test_id")
    await g.cmd("rolls", number=number, who=GM)
    assert g.shows("Finch · Resolve 2 · This roll has no recorded encounter."), g.line["messages"]


async def before_start(g):
    hero = await table(g)
    peer = g.sheet("Fern", "peer", Sp=45)
    await join(g, peer, "peer")
    await gm(g, "prepare", 3)
    await g.cmd("test", sheet=hero, subject="Spark", opposed=True, feed=(6, 1))
    await gm(g, "fight")
    answer = await g.cmd("answer", contest=g.last("contests", "contest_id"), sheet=peer,
                         subject="Spark", who="peer", feed=(3, 2))
    assert not answer.has(USE) and not g.shows("earlier encounter")
    assert g.shows("opening roll was made outside combat") and g.shows("new opposed")


async def elsewhere(g):
    await table(g)
    cid = str(g.last("campaign_records", "campaign_id"))
    g.at(966)
    choices = await g.autocomplete("gm superiority", "campaign", "Canopy", who=GM)
    await g.cmd("gm superiority", action="prepare", amount=2, campaign=cid, who=GM)
    assert choices and not g.shows("owner")
    assert any(m["private"] and "posted in <#965>" in m["content"] for m in g.line["messages"])
    assert any(m["channel"] == 965 and not m["private"] and "New foe" in m["content"] for m in g.line["messages"])
    g.at(965)
    await g.cmd("gm channel", link=False, who=GM)
    g.at(966)
    await g.cmd("gm superiority", action="fight", campaign=cid, who=GM)
    assert g.shows("No place is linked") and not g.shows("owner") and all(m["private"] for m in g.line["messages"])


async def closed(g):
    hero, blade, card, _ = await ready(g)
    await gm(g, "fight")
    offer = await g.cmd("wound corruption", sheet=hero, amount=1)
    post = await g.press(offer, "Resist · Kiting", feed=(1, 2))
    assert g.shows("after a gain")
    await g.press(post, APPLY)
    await g.cmd("rolls", number=g.last("tests", "test_id"))
    assert not g.shows("after a gain")
    for fumble in (True, False):
        face = 9 if fumble else 3
        post = await attack(g, hero, blade, card, face, face, 4, 5, 1, 1)
        pending = await g.press(post, "No defence", who=GM)
        if fumble:
            await g.press(pending, "Roll the Fumble", feed=(5,))
        else:
            await g.press(pending, "Apply", who=GM)
        await g.cmd("rolls", number=g.last("tests", "test_id"))
        assert not g.shows("after a gain")


async def card_check(g):
    _, _, card, _ = await ready(g)
    await gm(g, "prepare", 3)
    await gm(g, "fight")
    await g.fill(await g.cmd("combatant profile", card=card, who=GM), "Whistling 50\nResolve 2", who=GM)
    await g.cmd("condition add", sheet=card, name="Breezy", who=GM)
    await g.press(await g.wounds_page(card, GM), "Roll Whistling · Breezy", who=GM, feed=(1, 3))
    assert not g.shows("Resolve 2")
    await g.cmd("rolls", number=g.last("tests", "test_id"), who=GM)
    assert g.shows("Lark · Resolve 2 · Superiority 3 · combat") and g.shows("settled at once")


async def quiet_checks(g):
    solo = g.sheet("Solo", Sp=40)
    await g.press(await g.cmd("wound damage", sheet=solo, amount=19), MAX, feed=(6, 3))
    assert not g.shows("settled at once")
    hero = await table(g)
    await gm(g, "prepare", 3)
    await g.press(await g.cmd("wound damage", sheet=hero, amount=19), MAX, feed=(6, 3))
    assert not g.shows("settled at once")


async def patron_prompt(g, reveal):
    choice = await preview(g, await request(g))
    if reveal:
        shared = await g.press(await g.press(choice, REVEAL, who=GM), "Confirm", who=GM)
        assert g.shows("+2 SL · Bronze")
    else:
        await g.press(choice, PRIVATE, who=GM)
    n = g.last("tests", "test_id")
    roll = shared if reveal else await g.cmd("rolls", number=n)
    prompt = await g.press(roll, USE)
    assert prompt.private().has("Confirm") and g.shows("ask again") and not g.shows("Thorns")
    return prompt


async def patron_answer(g, reveal=True):
    await grid(g)
    await gm(g, "set", 2)
    await gm(g, "fight")
    prompt = await patron_prompt(g, reveal)
    n = g.last("tests", "test_id")
    await g.press(prompt, "Cancel")
    assert g.last("test_versions", "version", test_id=n) == 1
    assert g.has("im_influence_requests", test_id=n, status="revealed" if reveal else "private")
    prompt = await g.press(await g.cmd("rolls", number=n), USE)
    await g.restart(prompt, "Confirm")
    assert g.shows("earlier reading") and g.shows("Superiority +2 SL")


async def boundary(g, action="end"):
    hero = await table(g)
    await gm(g, "prepare", 3)
    await gm(g, "fight")
    active = await g.cmd("test", sheet=hero, subject="Spark", feed=(8, 6))
    amount = 2 if action == "prepare" else None
    prompt = await gm(g, action, amount)
    assert prompt.has("Confirm") and g.shows("permanently")
    await g.press(prompt, "Cancel", who=GM)
    assert g.last("im_superiority", "revision") == 2
    await g.restart(await gm(g, action, amount), "Confirm", who=GM)
    assert g.last("im_superiority", "revision") == 3
    await gm(g, "fight")
    await gm(g, "set", 3)
    await g.press(active, USE)
    assert g.shows("earlier encounter")


async def unused(g):
    hero = await table(g)
    await g.cmd("test", sheet=hero, subject="Spark", feed=(8, 6))
    assert not g.shows("Superiority")
    await gm(g, "prepare", 3)
    await g.cmd("test", sheet=hero, subject="Spark", feed=(8, 6))
    assert g.shows("rolls made after") and g.shows("Start combat")


def register(add):
    for case in (pool, race, refusals, opposed, strike, copy, influence, contacts, condition, corruption, corruption_copy,
                 phases, encounter, instant, stale, capped, injuries, quiet, late_defence, outside_opener, before_start,
                 elsewhere, closed, card_check, quiet_checks, patron_answer, boundary, unused, standalone):
        add(case.__name__, case)
    add("standalone_attack", outside_opener, True)
    add("standalone_target", standalone_card, True)
    add("standalone_answer", standalone_card, False)
    add("private_answer", patron_answer, False)
    add("new_foe", boundary, "prepare")
