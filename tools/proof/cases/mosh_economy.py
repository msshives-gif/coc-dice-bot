"""Ship accounts with invented yard prices, equipment and outcome tables."""
from cases._made import notified
from cases.mosh_battle import adjust, confirm, start
from cases.mosh_ships import board, make
from cases.mosh_table import WARDEN, cast, install_death, scalar


def register(add):
    for case in (supplies, awards, signals, workshop, tanks, absent, fitting_limits, safety, vouchers, records,
                 enterprise, additions, unlisted, rearm):
        add(case.__name__, case)


def screen(g):
    return str(g.line["messages"])


async def accept(g, route, *feed, who=WARDEN, choice=None, **data):
    preview = await g.cmd("ship " + route, who=who, **data)
    if choice:
        preview = await g.restart(preview, choice, who=who)
    assert preview.has("Confirm") and not g.line["dice"], g.line
    return await g.restart(preview, "Confirm", who=who, feed=list(feed))


async def install(g, ship, name, **data):
    await accept(g, "fit", ship=ship, move="install", item=name, **data)
    assert "Install " in screen(g), g.line
    return str(scalar(g, "SELECT max(item_id) FROM mosh_ship_items"))


async def remove(g, ship, entry):
    await accept(g, "fit", ship=ship, move="remove", item=entry)


async def supplies(g):
    ship, enemy = await start(g, profile="Moss Sled", thrusters=44, battle=51, systems=41, output="2", armed=True, **{"class": 1})
    weapon = await install(g, ship, "Harp")
    assert scalar(g, "SELECT battle FROM mosh_ships") == 20
    await g.cmd("ship check", ship=ship, subject="battle", feed=[12])
    assert "Pluck the red string" in screen(g) and scalar(g, "SELECT amount FROM mosh_ship_hits") == 2
    for stage in ("short", "empty"):
        await g.cmd("ship engage", ship=ship, move="end", who=WARDEN)
        if stage == "short":
            assert "resupply owed" in screen(g)
        await g.cmd("ship engage", ship=ship, move="open", enemy=enemy, band="near", who=WARDEN)
        assert scalar(g, "SELECT resupply FROM mosh_ship_terms") == stage
        if stage == "short":
            await g.cmd("ship check", ship=ship, subject="battle", feed=[14, 71])
            assert "Weapons not resupplied" in screen(g) and "[−]" in screen(g)
    await g.cmd("ship check", ship=ship, subject="battle")
    assert "fails automatically" in screen(g) and not g.line["dice"]
    for label, feed in (("Automatic success", []), ("Roll normally", [12])):
        await accept(g, "check", *feed, subject="battle", ship=enemy, choice=label)
        assert "Empty target" in screen(g), g.line
    for options in ({}, {"move": "resupply"}):
        assert await g.autocomplete("ship fit", "ship", "Rain", **options)
    assert not await g.autocomplete("ship fit", "ship", move="remove")
    await accept(g, "fit", ship=ship, move="resupply", who="hero")
    assert "71cr" in screen(g) and scalar(g, "SELECT resupply FROM mosh_ship_terms") == "ready"
    await remove(g, ship, weapon)
    assert scalar(g, "SELECT battle FROM mosh_ships") == 12


async def begin(g, mate=False):
    install_death(g)
    await cast(g, mate=mate)
    n = await make(g, "Moss Sled", condition=False, fuel=1)
    await board(g, n)
    return n


async def awards(g):
    ship = await begin(g, True)
    await board(g, ship, "peer")
    assert not await g.autocomplete("ship adjust", "field", "bankruptcy", ship=ship, who=WARDEN)
    await g.cmd("ship check", ship=ship, subject="bankruptcy")
    assert "owner_operator" in screen(g)
    await accept(g, "set", 2, 3, 4, ship=ship, employer="owner_operator")
    assert scalar(g, "SELECT bankruptcy FROM mosh_ship_terms") == 26
    assert await g.autocomplete("ship adjust", "field", "bankruptcy", ship=ship, who=WARDEN)
    assert not await g.autocomplete("ship check", "helper", ship=ship, subject="bankruptcy", who=WARDEN)
    assert not await g.autocomplete("ship check", "skill", ship=ship, subject="bankruptcy")
    for face, label, reading, feed in (
            (13, "Yard voucher", None, []), (13, "Repair voucher", None, []), (11, "Repair voucher", None, [2, 3]),
            (11, "Crew bonus", "One roll for all", [4, 6]),
            (11, "Crew bonus", "Roll separately", [1, 2, 3, 4]),
            (12, "Back wages", None, [2, 3, 4]), (13, "Raise Save", None, [3])):
        post = await g.cmd("ship check", ship=ship, subject="bankruptcy", feed=[face])
        choices = await g.restart(post, "Choose outcome")
        preview = await g.restart(choices, label)
        if reading:
            preview = await g.restart(preview, reading)
        await g.restart(preview, "Confirm", feed=feed)
        if reading:
            assert screen(g).count("/warden pay") >= 2
        await g.press(post, "Choose outcome")
        assert "already chosen" in screen(g), g.line
    assert scalar(g, "SELECT bankruptcy FROM mosh_ship_terms") == 29
    await g.cmd("ship check", ship=ship, subject="bankruptcy", feed=[61, 2, 3])
    assert scalar(g, "SELECT debt FROM mosh_ship_terms") == 3205, g.line
    await g.cmd("ship list", ship=ship)
    assert "Ship debt" in screen(g)
    critical = await g.cmd("ship check", ship=ship, subject="bankruptcy", feed=[99])
    assert "bankrupt" in screen(g)
    await g.restart(critical, "Take my Stress")
    assert not scalar(g, "SELECT count(*) FROM question_records WHERE kind='crew_check'")
    await adjust(g, ship, "debt", -205)
    await adjust(g, ship, "bankruptcy", 5)
    post = await g.cmd("ship check", ship=ship, subject="bankruptcy", feed=[12])
    end = await g.cmd("warden end", who=WARDEN)
    assert "Open Bankruptcy choices closing · 1" in screen(g)
    await g.restart(end, "Confirm", who=WARDEN)
    await g.press(post, "Choose outcome")
    assert "ended" in screen(g).lower()


async def signals(g):
    n = await begin(g, True)
    await g.cmd("ship distress", ship=n, who="peer")
    assert "Crew aboard" in screen(g)
    await accept(g, "distress", 8, 3, ship=n, who="hero")
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])
    await accept(g, "distress", 2, 3, ship=n, who="hero")
    notified(g, "hero")
    sheet = scalar(g, "SELECT character_id FROM mosh_ship_crew")
    assert f"/warden adjust sheet:{sheet} " in screen(g)
    await adjust(g, n, "mdmg", 9)
    await g.cmd("ship distress", ship=n, who="peer")
    assert "Warden" in screen(g) and "move:board" not in screen(g)
    post = await accept(g, "distress", 3, 4, ship=n)
    assert "Distress exposure" in screen(g)
    assert scalar(g, "SELECT count(*) FROM question_records WHERE kind='crew_check'") == 2
    notified(g, "hero")
    form = await g.restart(post, "Glee [+]")
    await g.fill(form, "", "", "", feed=[13])
    assert "Distress exposure" in screen(g)
    await accept(g, "distress", 7, ship=n)
    assert "No response" in screen(g)
    await confirm(g, "ship retire", ship=n, reason="lost")
    assert not (await g.cmd("ship distress", ship=n, who=WARDEN)).has("Confirm")


async def workshop(g):
    ship = await begin(g)
    assert not await g.autocomplete("ship fit", "item", ship=ship, move="install")
    await g.cmd("ship fit", ship=ship, move="install", item="Harp")
    assert "Warden" in screen(g)
    assert await g.autocomplete("ship fit", "item", ship=ship, move="install", kind="weapon", who=WARDEN)
    assert await g.autocomplete("ship fit", "ship", "Rain", move="install", who=WARDEN)
    basket = await install(g, ship, "Basket")
    for name in ("Darts", "Drift", "Ice", "Hearth", "Steps", "Lift", "Creek", "Hooks"):
        await install(g, ship, name, choice="Treat as total" if name in ("Ice", "Hearth") else None)
    await install(g, ship, "Hooks", choice="Apply again")
    assert "factor 4" in screen(g)
    silk = await install(g, ship, "Silk", choice="Raise current Hull too")
    assert tuple(g.db.execute("SELECT hull,max_hull,output,thrusters,max_fuel,hardpoints,class,jump,"
                              "cryopods,crew_capacity FROM mosh_ships").fetchone()) == (4,4,"2d4",67,16,3,2,6,11,13)
    assert await g.autocomplete("ship fit", "item", ship=ship, move="remove", who=WARDEN)
    await g.cmd("ship list", ship=ship)
    await refused(g, ship, "remove", basket, "upgrade slots")
    await refused(g, ship, "install", "Pearl", "No free")
    await remove(g, ship, silk)
    await install(g, ship, "Drift", choice="Name only")
    assert scalar(g, "SELECT thrusters FROM mosh_ships") == 67


async def tanks(g):
    ship, enemy = await start(g)
    await adjust(g, ship, "fuel", -7)
    await confirm(g, "ship move", ship=enemy, course="maintain", fuel=0)
    await accept(g, "fuel", ship=ship, move="siphon", source=enemy, amount=2)
    for message in g.line["messages"]:
        if not message.get("private"):
            assert "Cedar" not in str(message) and "s3" not in str(message) and "8 → 6" not in str(message)
    assert scalar(g, "SELECT status FROM mosh_ship_movements") == "void"
    assert scalar(g, "SELECT fuel FROM mosh_enemy_ships") == 6
    await accept(g, "fuel", ship=ship, move="cores", amount=3, who="hero")
    await accept(g, "fuel", ship=ship, move="add", amount=1, who="hero")
    assert "/ship set" in screen(g)
    await g.cmd("ship set", ship=ship, employer="company")
    assert "Warden" in screen(g)
    assert not await g.autocomplete("ship set", "ship", "Rain", employer="company")
    for employer in ("company", "military", "owner_operator", "freelancer", "none"):
        feed = [3, 2, 1] if employer == "owner_operator" else []
        await accept(g, "set", *feed, ship=ship, employer=employer)
        await accept(g, "fuel", ship=ship, move="cores", amount=1, who="hero")
        assert employer in screen(g) or employer == "none" and "/ship set" in screen(g)
    for data in ({}, dict(source=enemy), dict(source_class=1), dict(source_class=2),
                 dict(source_class=4, amount=8), dict(source=enemy, source_class=3)):
        args = dict({"amount": 1}, **data)
        assert not (await g.cmd("ship fuel", ship=ship, move="siphon", **args)).has("Confirm")
    await g.cmd("ship fuel", ship=ship, move="siphon", source=enemy, amount=8, who=WARDEN)
    assert "Source has only" in screen(g)
    await accept(g, "fuel", ship=ship, move="siphon", source_class=2, amount=2, who="hero")
    await accept(g, "fuel", ship=ship, move="siphon", source_class=4, amount=1, who="hero")
    assert scalar(g, "SELECT fuel FROM mosh_ships") == 7
    await adjust(g, ship, "class", 3)
    await accept(g, "fuel", ship=ship, move="add", amount=1)
    assert "No listed" in screen(g)
    await g.cmd("ship fuel", ship=ship, move="siphon", amount=1, source=ship, who=WARDEN)
    assert "another active card" in screen(g)
    await confirm(g, "ship new", name="Lake", model="Bell Barge", condition=False)
    donor = scalar(g, "SELECT max(character_id) FROM mosh_ships")
    await adjust(g, ship, "class", -3)
    await adjust(g, ship, "fuel", -2)
    await accept(g, "fuel", ship=ship, move="siphon", amount=2, source=donor)
    assert tuple(r[0] for r in g.db.execute("SELECT fuel FROM mosh_ships ORDER BY character_id")) == (8, 6)


async def refused(g, ship, move, item, why, **options):
    post = await g.cmd("ship fit", ship=ship, move=move, item=item, who=WARDEN, **options)
    assert not post.has("Confirm") and why in screen(g), g.line


async def fitting_limits(g):
    n = await begin(g)
    await refused(g, n, "resupply", None, "No weapons")
    await refused(g, n, "install", "Wand", "custom")
    await refused(g, n, "install", "Harp", "listed", bonus=1)
    await refused(g, n, "remove", "missing", "entry")
    await refused(g, n, "install", "More tea", "price")
    await install(g, n, "Harp")
    await refused(g, n, "install", "Harp", "No free")
    await refused(g, n, "resupply", None, "already supplied")
    await adjust(g, n, "resupply", 1)
    await refused(g, n, "resupply", "Harp", "blank")
    await refused(g, n, "resupply", None, "listed", price=100)
    hook = await install(g, n, "Hooks")
    wand = await install(g, n, "Wand", kind="weapon", bonus=7, price=0)
    assert "Paid elsewhere" in screen(g) and "employer" not in screen(g)
    await refused(g, n, "remove", hook, "hardpoints")
    await refused(g, n, "resupply", None, "Wand")
    await accept(g, "fit", ship=n, move="resupply", price=123)
    await remove(g, n, wand)
    await remove(g, n, hook)
    await g.cmd("ship adjust", ship=n, field="resupply", amount=-1, who=WARDEN)
    assert "resupply" in screen(g)
    await adjust(g, n, "class", -1)
    await refused(g, n, "install", "Creek", "price")
    bay = await install(g, n, "Creek", price=901)
    await accept(g, "fuel", ship=n, move="add", amount=8)
    await refused(g, n, "remove", bay, "maximum fuel")
    silk = await install(g, n, "Silk", price=0, choice="Maximum only")
    await adjust(g, n, "hull", 2)
    await refused(g, n, "remove", silk, "maximum Hull")
    await g.cmd("ship set", ship=n, output="15d9", who=WARDEN)
    assert "whole number" in screen(g)
    await accept(g, "set", ship=n, output="3d9")
    await install(g, n, "Darts", price=0)
    assert "/ship set" in screen(g)


async def safety(g):
    ship, enemy = await start(g)
    await install(g, ship, "Snowshoe")
    from cases.mosh_battle import apply, move
    hit = await g.cmd("ship check", ship=enemy, subject="battle", who=WARDEN, feed=[19, 4])
    await g.cmd("ship check", ship=ship, subject="systems", purpose="after_battle", feed=[14])
    assert "Hits still pending" in screen(g)
    await apply(g, hit, "Ignore this hit")
    assert "Hit ignored" in screen(g) and "Aboard at impact" in screen(g)
    from moshbot.upkeep import due
    assert not due(g.db, ship)
    await install(g, ship, "Snowshoe")
    await accept(g, "damage", ship=ship, dice="2d4", choice="Ignore this hit")
    assert not g.line["dice"] and not due(g.db, ship)
    await accept(g, "damage", ship=ship, amount=2)
    assert due(g.db, ship)
    await adjust(g, ship, "upgrade_slots", 6)
    await install(g, ship, "Pearl")
    await install(g, ship, "More tea", price=17)
    await g.cmd("rest", feed=[12, 13])
    assert "3 extra Stress relief" in screen(g) and "Pearl" in screen(g) and "evening brew" in screen(g), g.line
    await g.cmd("rest", disadvantage=True, feed=[13])
    assert "Pearl" in screen(g)
    await g.cmd("ship crew", ship=ship, move="leave")
    await g.cmd("rest", feed=[13])
    assert "Pearl" not in screen(g) and "extra Stress relief" not in screen(g)
    await board(g, ship)
    await install(g, ship, "Drift")
    await install(g, ship, "Creek")
    await accept(g, "fuel", ship=ship, move="spend", reason="travel", amount=1)
    assert "Trim the wick" in screen(g) and "blue pennant" not in screen(g)
    await accept(g, "fuel", ship=ship, move="cores", amount=1)
    await accept(g, "fuel", 4, ship=ship, move="jump")
    assert "Trim the wick" in screen(g)
    await move(g, enemy, "maintain", 0, WARDEN)
    await move(g, ship, "maintain", 0)
    assert "blue pennant" in screen(g) and "Trim the wick" not in screen(g)


async def vouchers(g):
    ship = await begin(g)
    await install(g, ship, "Silk", choice="Maximum only")
    await accept(g, "set", ship=ship, employer="military")
    preview = await g.cmd("ship repair", ship=ship, target="hull", amount=1, who=WARDEN)
    assert "seam work" in screen(g) and "military" in screen(g)
    await g.press(preview, "Confirm", who=WARDEN, feed=[3, 2])
    assert "military" in screen(g)
    await accept(g, "repair", ship=ship, target="hull", amount=1, covered=True)
    assert "No cost roll" in screen(g) and not g.line["dice"]
    await g.cmd("ship repair", ship=ship, target="hull", amount=1, covered=True)
    assert "Warden" in screen(g)


async def records(g):
    from cases.mosh_sheet_forms import file, install as forms, blank
    ship = await begin(g)
    await install(g, ship, "Harp")
    forms(g, "character", "ship")
    pdf = blank("ship", {"Gear": 'Weapons = [["Ink",3]]', "Beacon": True})
    preview = await g.cmd("ship import", ship=ship, who=WARDEN, file=file(g, pdf))
    assert "drops" in screen(g), g.line
    await g.press(preview, "Confirm", who=WARDEN)
    assert not scalar(g, "SELECT count(*) FROM mosh_ship_fittings")
    await remove(g, ship, str(scalar(g, "SELECT item_id FROM mosh_ship_items")))
    assert "Name only" in screen(g)
    assert scalar(g, "SELECT output FROM mosh_ships") == "2"
    step = await install(g, ship, "Darts")
    await accept(g, "set", ship=ship, output="5")
    await refused(g, ship, "remove", step, "Output has changed")
    await accept(g, "set", ship=ship, output="2d4")
    await remove(g, ship, step)
    assert scalar(g, "SELECT output FROM mosh_ships") == "2"


async def enterprise(g):
    from cases.mosh_upkeep import add
    ship = await begin(g)
    await accept(g, "set", 2, 3, 4, ship=ship, employer="owner_operator")
    await adjust(g, ship, "bankruptcy", 69)
    post = await g.cmd("ship check", ship=ship, subject="bankruptcy", feed=[13])
    choices = await g.restart(post, "Choose outcome")
    preview = await g.restart(choices, "Raise Save")
    await g.restart(preview, "Confirm", feed=[6])
    assert "Lost 2" in screen(g) and scalar(g, "SELECT bankruptcy FROM mosh_ship_terms") == 99
    await g.press(post, "Choose outcome")
    assert "already chosen" in screen(g)
    await add(g, ship, 5)
    for label, plus, feed in (("Include penalty", False, [13, 92, 2, 3]),
                              ("Include penalty", True, [13]), ("Separate business roll", False, [13])):
        offer = await g.cmd("ship check", ship=ship, subject="bankruptcy", advantage=plus)
        assert offer.has(label) and not g.line["dice"]
        await g.restart(offer, label, feed=feed)
        assert len(g.line["dice"]) == len(feed) and "ship-wide" in screen(g), g.line
    assert scalar(g, "SELECT debt FROM mosh_ship_terms") == 3205
    await g.cmd("ship fuel", ship=ship, move="cores", amount=1)
    preview = await g.cmd("ship retire", ship=ship, reason="sold", who=WARDEN)
    assert "awards · 2" in screen(g) and "prompts · 1" in screen(g), g.line
    await g.restart(preview, "Confirm", who=WARDEN)
    await g.cmd("warden end", who=WARDEN)
    assert "Open Bankruptcy choices" not in screen(g)


async def additions(g):
    ship = await begin(g)
    await install(g, ship, "Basket")
    first = await install(g, ship, "Ice", choice="Add capacity")
    second = await install(g, ship, "Ice", increase=2)
    assert scalar(g, "SELECT cryopods FROM mosh_ships") == 16
    await refused(g, ship, "remove", first, "first remove")
    await adjust(g, ship, "cryopods", -3)
    await refused(g, ship, "remove", second, "amount:3")
    await adjust(g, ship, "cryopods", 3)
    await remove(g, ship, second)
    await remove(g, ship, first)
    assert scalar(g, "SELECT cryopods FROM mosh_ships") == 3
    for name in ("Steps", "Silk"):
        first = await install(g, ship, name, choice="Raise current Hull too" if name == "Silk" else None)
        second = await install(g, ship, name)
        assert "No numerical gain" in screen(g)
        await refused(g, ship, "remove", first, "first remove")
        await remove(g, ship, second)
        if name == "Silk":
            await adjust(g, ship, "hull", -4)
        await remove(g, ship, first)
    assert "stops at zero" in screen(g)


async def unlisted(g):
    install_death(g)
    await cast(g)
    ship = await make(g, "Oak", thrusters=65, battle=41, systems=51, hull=2, crew=8)
    await board(g, ship)
    await confirm(g, "ship enemy", name="Ash", model="Bell Barge")
    card = scalar(g, "SELECT character_id FROM mosh_enemy_ships")
    for state in ("ready", "short", "empty"):
        await g.cmd("ship engage", ship=ship, move="open", enemy=card, band="near", who=WARDEN)
        if state != "ready":
            assert "move:resupply price:" in screen(g)
        if state == "empty":
            break
        if state == "ready":
            await g.cmd("ship check", ship=ship, subject="battle", feed=[13])
        await g.cmd("ship engage", ship=ship, move="end", who=WARDEN)
        assert "move:resupply price:" in screen(g)
        if state == "short":
            for plus, feed in ((False, [14, 73]), (True, [14])):
                await g.cmd("ship check", ship=ship, subject="battle", advantage=plus, feed=feed)
                assert len(g.line["dice"]) == len(feed) and "move:resupply price:" in screen(g)
    await g.cmd("ship check", ship=ship, subject="battle")
    assert "field:resupply amount:-3" in screen(g)
    await g.cmd("ship fit", ship=ship, move="resupply")
    assert "unlisted armament" in screen(g)
    await g.cmd("ship fit", ship=ship, move="remove", item="1")
    assert f"/ship fit ship:{ship} move:resupply price:<credits>" in screen(g)
    await accept(g, "fit", ship=ship, move="resupply", who="hero", price=857)
    assert scalar(g, "SELECT resupply FROM mosh_ship_terms") == "ready"
    await g.cmd("ship engage", ship=ship, move="range", band="firing", who=WARDEN)
    assert " · firing" in screen(g) and " · near" not in screen(g)
    await g.cmd("ship engage", ship=ship, move="end", who=WARDEN)
    for n, expected in ((ship, {"sold", "lost", "abandoned", "other"}),
                        (card, {"fled", "surrendered", "destroyed", "other"})):
        await g.autocomplete("ship retire", "reason", ship=n, who=WARDEN)
        assert {c.value for c in g.suggestions[g.n]} == expected
    await confirm(g, "ship retire", ship=card, reason="fled")
    await g.cmd("ship list", who=WARDEN)
    assert "Gone · fled" in screen(g)


async def rearm(g):
    ship, enemy = await start(g, profile="Tin Kite", model="Tin Kite")
    await adjust(g, ship, "resupply", 3)
    for label, feed in (("Automatic success", []), ("Roll normally", [13]), ("Roll normally", [92])):
        await accept(g, "check", *feed, subject="battle", ship=enemy, choice=label)
        assert "No Stress added" in screen(g) and "adds no damage" in screen(g), g.line
    await adjust(g, ship, "resupply", -3)
    await remove(g, ship, str(scalar(g, "SELECT item_id FROM mosh_ship_items")))
    for route, data in (("list", {}), ("check", dict(subject="battle"))):
        await g.cmd("ship " + route, ship=ship, who=WARDEN, **data)
        assert "move:install item:" in screen(g)
    await install(g, ship, "Harp")
    assert (await g.cmd("ship check", ship=ship, subject="battle", feed=[13])).has("Apply hit")
    from cases.mosh_sheet_forms import file, install as forms, blank
    forms(g, "character", "ship")
    pdf = blank("ship", {"Gear": 'Weapons = [["Harp",11]]', "Beacon": True})
    preview = await g.cmd("ship import", ship=ship, who=WARDEN, file=file(g, pdf))
    await g.press(preview, "Confirm", who=WARDEN)
    assert not scalar(g, "SELECT count(*) FROM mosh_ship_fittings")
    assert (await g.cmd("ship check", ship=ship, subject="battle", feed=[13])).has("Apply hit")
    # Deliberately drop the optional block to exercise the historical model flag.
    g.setup.append(["without_economy"])
    g.game.prepare(g, g.setup)
    await g.cmd("ship list", ship=ship, who=WARDEN)
    assert "Saved economy data" in screen(g)
    await g.cmd("ship check", ship=ship, subject="battle", feed=[13])
    assert "Defense-only" in screen(g)
    g.setup.append(["restore_content"])
    g.game.prepare(g, g.setup)
    await g.cmd("ship list", ship=ship)


async def absent(g):
    ship = await begin(g)
    # Intentionally omit only economy data to exercise legacy installations.
    g.setup.append(["without_economy"])
    g.game.prepare(g, g.setup)
    for route, data in (("fit", dict(move="install", item="Harp")), ("distress", {}),
                        ("check", dict(subject="bankruptcy")), ("set", dict(employer="military")),
                        ("fuel", dict(move="siphon", source_class=1)), ("fuel", dict(move="cores"))):
        await g.cmd("ship " + route, ship=ship, who=WARDEN, **data)
        assert "No economy data" in screen(g), g.line
    await g.press(await g.cmd("ship fuel", ship=ship, move="add", amount=1), "Confirm")
    assert "Pay for refuelling manually" in screen(g)
    g.setup.append(["restore_content"])
    g.game.prepare(g, g.setup)
    await g.cmd("ship list", ship=ship)
