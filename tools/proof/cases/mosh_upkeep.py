"""An invented shipyard and its crew. All tables installed except the explicit compatibility case."""
from cases._made import private
from cases.mosh_downtime import confirmed
from cases.mosh_sheet_forms import file, install, vessel
from cases.mosh_ships import board, hit
from cases.mosh_table import WARDEN, cast, install_death, person, scalar


def register(add):
    for case in (yard, inspections, disputed, journeys, hand_work, refusals, reminders, earlier, corrections):
        add(case.__name__, case)


async def sign(g, command, ship=None, *, who=WARDEN, dice=(), **options):
    if ship:
        options["ship"] = ship
    preview = await g.cmd("ship " + command, who=who, **options)
    assert not g.line["dice"] and preview.has("Confirm"), g.line["messages"]
    return await g.restart(preview, "Confirm", who=who, feed=list(dice))


async def add(g, ship, face, *dice):
    return await sign(g, "issue", ship, move="add", face=face, dice=dice)


async def begin(g, **options):
    install_death(g)
    await cast(g, mate=True)
    await sign(g, "new", name="Gourd", model="Bell Barge", condition=False, **options)
    ship = scalar(g, "SELECT character_id FROM mosh_ships")
    await board(g, ship)
    return ship


def opened(g):
    return scalar(g, "SELECT count(*) FROM mosh_ship_repairs WHERE status='open'")


async def yard(g):
    install_death(g)
    await cast(g)
    await sign(g, "new", name="Loam", model="Bell Barge", dice=[1, 1])
    ship = scalar(g, "SELECT character_id FROM mosh_ships")
    assert opened(g) == 1
    await board(g, ship)
    post = await g.cmd("ship check", ship=ship, subject="systems", purpose="maintenance", feed=[93, 2, 4])
    assert post.has("Take my Stress") and opened(g) == 2, g.line["messages"]
    await g.cmd("ship check", ship=ship, subject="systems", feed=[56])
    assert "target 55" in str(g.line["messages"])
    await sign(g, "repair", ship, target="issue", entry=2, dice=[3])
    assert "9 mcr" in str(g.line["messages"])
    await g.cmd("ship check", ship=ship, subject="systems", feed=[56])
    assert "target 59" in str(g.line["messages"])
    await hit(g, ship, 3)
    await sign(g, "repair", ship, target="megadamage", amount=2, dice=[3, 4])
    assert scalar(g, "SELECT mdmg FROM mosh_ships") == 0 and "21 mcr" in str(g.line["messages"])
    assert len(g.line["dice"]) == 2
    await g.cmd("ship check", ship=ship, subject="battle", purpose="maintenance")
    assert "subject:systems purpose:maintenance" in private(g) and not g.line["dice"]


async def inspections(g):
    ship = await begin(g)
    await add(g, ship, 4)
    for purpose in ("maintenance", "after_battle"):
        for face, extra in ((14, []), (93, [1]), (99, [12, 12])):
            if purpose == "after_battle" and face == 14:
                await hit(g, ship, 3)
                await g.cmd("ship list", ship=ship)
                assert "report due" in private(g)
            count = opened(g)
            post = await g.cmd("ship check", ship=ship, subject="systems", purpose=purpose,
                               advantage=True, feed=[face, *extra])
            assert opened(g) == count + len(extra), g.line["messages"]
            if face == 99:
                assert post.has("Take my Stress")
                quote = await g.restart(post, f"Warden · Same issue #{opened(g)}", who=WARDEN)
                await g.restart(quote, "Confirm", who=WARDEN)
                assert opened(g) == count + 1
        if purpose == "maintenance":
            await add(g, ship, 5)
            await g.cmd("ship check", ship=ship, subject="systems", purpose=purpose, feed=[7, 12])
            assert len(g.line["dice"]) == 2
    await g.cmd("ship list", ship=ship)
    assert "report due" not in private(g)


async def choose(g, ship, command, choice, **options):
    post = await g.cmd("ship " + command, who=WARDEN, ship=ship, **options)
    assert post.has(choice) and not g.line["dice"], g.line["messages"]
    quote = await g.restart(post, choice, who=WARDEN)
    assert quote.has("Confirm"), g.line["messages"]
    await g.restart(post, choice, who=WARDEN)
    assert "already chosen" in private(g), g.line["messages"]
    await g.restart(quote, "Confirm", who=WARDEN, feed=[8])
    if choice == "Add after Hull":
        assert "2 MDMG taken" in str(g.line["messages"]) and "0 MDMG taken" not in str(g.line["messages"])
    await g.restart(post, choice, who=WARDEN)
    assert "work was saved" in private(g), g.line["messages"]


async def disputed(g):
    ship = await begin(g)
    await add(g, ship, 6)
    await sign(g, "fuel", ship, move="spend", amount=1, who="hero")
    assert scalar(g, "SELECT fuel FROM mosh_ships") == 6
    await hit(g, ship, 3)
    for label, left in (("Overlap leaks", 4), ("Add both leaks", 1)):
        await choose(g, ship, "fuel", label, move="spend", amount=1)
        assert scalar(g, "SELECT fuel FROM mosh_ships") == left
    await sign(g, "repair", ship, target="megadamage", amount=2)
    await sign(g, "repair", ship, target="hull", amount=1)
    await sign(g, "adjust", ship, field="max_hull", amount=3)
    await sign(g, "adjust", ship, field="hull", amount=3)
    await add(g, ship, 9)
    await g.cmd("ship damage", ship=ship, amount=1, advantage=True, who=WARDEN)
    assert "Signs need dice" in private(g)
    prompt = await g.cmd("ship damage", ship=ship, amount=1, who=WARDEN)
    await g.press(prompt, "Cancel", who=WARDEN)
    await g.restart(prompt, "Add after Hull", who=WARDEN)
    assert "cancel" in private(g).lower()
    await choose(g, ship, "damage", "Add before Hull", amount=1)
    assert scalar(g, "SELECT mdmg FROM mosh_ships") == 0
    await choose(g, ship, "damage", "Add after Hull", amount=1)
    assert scalar(g, "SELECT mdmg FROM mosh_ships") == 2
    await sign(g, "adjust", ship, field="mdmg", amount=-2)
    await sign(g, "issue", ship, move="dismiss_report")
    await g.cmd("ship list", ship=ship, who=WARDEN)
    assert "report due" not in private(g)


async def journeys(g):
    ship = await begin(g, cores=2)
    await add(g, ship, 7)
    await add(g, ship, 8)
    await add(g, ship, 5)
    quote = await g.cmd("ship fuel", ship=ship, move="jump")
    assert "ship checks only" in private(g)
    await sign(g, "fuel", ship, move="jump", dice=[5])
    assert scalar(g, "SELECT cores FROM mosh_ships") == 2 and len(g.line["dice"]) == 1
    assert "ship checks only" in str(g.line["messages"])
    await g.press(await g.cmd("ship list", ship=ship), "Ship history")
    assert "No jump or core spent" in private(g) and "field:cores" not in private(g)
    await sign(g, "fuel", ship, move="jump", dice=[75, 13, 6])
    assert "moons" in str(g.line["messages"]) and scalar(g, "SELECT cores FROM mosh_ships") == 1
    await sign(g, "adjust", ship, field="crew_capacity", amount=1)
    await add(g, ship, 10)
    await add(g, ship, 11)
    assert "field:minimum" in str(g.line["messages"])
    await add(g, ship, 3)
    await g.cmd("ship list", ship=ship)
    assert "Hull 0/0" in private(g) and "Upgrade · 1/1" in private(g)
    await hit(g, ship, 5)
    assert all(f"amount:{n} people:1" in str(g.line["messages"]) for n in (2, 3))
    await sign(g, "repair", ship, target="issue", entry=5)
    assert "amount:-2" in str(g.line["messages"])
    quote = await g.cmd("ship repair", who=WARDEN, ship=ship, target="megadamage", amount=1)
    assert "On impact only" in private(g) and "Call for Hush" in private(g)
    await g.restart(quote, "Confirm", who=WARDEN)
    assert "No new hit rolls or calls" in str(g.line["messages"])
    await add(g, ship, 1)
    await sign(g, "repair", ship, target="issue", entry=7)
    assert "ship checks only" in str(g.line["messages"])


async def hand_work(g):
    ship = await begin(g)
    await g.cmd("ship list", ship=ship, who=WARDEN)
    assert "move:start" in private(g)
    await sign(g, "issue", ship, move="start", dice=[2, 1, 1])
    repeat = await add(g, ship, 1)
    await g.press(repeat, "Warden · Same issue #3")
    quote = await g.restart(repeat, "Warden · Same issue #3", who=WARDEN)
    await g.restart(quote, "Confirm", who=WARDEN)
    await g.cmd("ship issue", ship=ship, move="start", who=WARDEN)
    assert not g.line["dice"] and "already rolled" in private(g)
    await sign(g, "issue", ship, move="add", kind="minor", name="Check /ship details")
    await sign(g, "issue", ship, move="worsen", entry=4)
    await g.autocomplete("ship issue", "entry", ship=ship, who=WARDEN)
    await g.autocomplete("ship repair", "entry", ship=ship)
    assert [c["value"] for c in g.line["messages"][0]["choices"]] == [1, 2]
    install(g, "character", "ship")
    await g.cmd("ship pdf", ship=ship)
    assert ".pdf" in private(g)
    from moshbot import manifest, ships
    _, boxes, _ = manifest.values(g.db, ships.card(g.db, ship), str(g.uid("hero")))
    assert "#1 Sour chime" in boxes["Clouds"] and "#4 Check /ship details" in boxes["Gear"]
    assert "#3 " not in boxes["Clouds"]
    await g.cmd("ship import", who=WARDEN, file=file(g, vessel(Clouds="Dust", Gear="Major repairs = Bells")))
    assert "move:add" in private(g) and "fresh losses" in private(g)
    for options in (dict(Battle_Base="39"), dict(Upgrade_Slots="0", Gear='Upgrades = [["Ink",0]]')):
        refused = await g.cmd("ship import", who=WARDEN, file=file(g, vessel(Clouds="Dust", **options)))
        assert not refused.has("Confirm") and "Restore stored bases" in private(g), g.line["messages"]
    stale = await g.cmd("ship repair", target="issue", entry=1, ship=ship, who=WARDEN)
    await sign(g, "repair", ship, who="hero", target="issue", entry=1, dice=[5])
    await g.restart(stale, "Confirm", who=WARDEN)
    assert "fixed" in private(g), g.line["messages"]
    await sign(g, "issue", ship, move="strike", entry=2)
    await g.press(await g.cmd("ship list", ship=ship), "Ship history")
    assert "Check /ship details" in private(g)
    await sign(g, "new", name="Plum", systems=63, thrusters=34, battle=26, dice=[1, 3])
    typed = scalar(g, "SELECT max(character_id) FROM mosh_ships")
    await sign(g, "repair", typed, target="issue", entry=1)
    assert "Class 0" in str(g.line["messages"])


async def refusals(g):
    ship = await begin(g)
    await add(g, ship, 1)
    await add(g, ship, 2, 3)
    for who, target, options in (("peer", "issue", dict(entry=1)), ("hero", "issue", dict(entry=2)),
                                 ("hero", "hull", dict(amount=1)), (WARDEN, "hull", dict(amount=1)),
                                 (WARDEN, "megadamage", dict(amount=1)), (WARDEN, "issue", dict(entry=55))):
        result = await g.cmd("ship repair", ship=ship, target=target, who=who, **options)
        assert not result.has("Confirm") and private(g)
    for move, opts in (("start", {}), ("add", dict(face=2)), ("worsen", dict(entry=1)), ("strike", dict(entry=1))):
        denied = await g.cmd("ship issue", ship=ship, move=move, **opts)
        assert private(g) and not denied.has("Confirm")
    for move, opts in (("add", dict(face=19)), ("worsen", dict(entry=2)), ("strike", dict(entry=19))):
        denied = await g.cmd("ship issue", who=WARDEN, ship=ship, move=move, **opts)
        assert private(g) and not denied.has("Confirm")
    pending = await g.cmd("ship repair", ship=ship, target="issue", entry=1)
    for state in ("Destroyed", "Retired", "Campaign ended"):
        if state == "Destroyed":
            await hit(g, ship, 7, 4)
            for who in (WARDEN, "hero"):
                await g.cmd("ship list", ship=ship, who=who)
                assert "Destroyed" in private(g) and "report due" not in private(g)
        elif state == "Retired":
            await confirmed(g, "ship retire", WARDEN, ship=ship, reason="sold")
        else:
            await confirmed(g, "warden end", WARDEN)
            await g.restart(pending, "Confirm")
        for command, opts in (("issue", dict(move="start")), ("repair", dict(target="issue", entry=1))):
            await g.cmd("ship " + command, ship=ship, who=WARDEN, **opts)
            assert state in private(g), g.line["messages"]


async def reminders(g):
    ship = await begin(g)
    await sign(g, "issue", ship, move="manual")
    await g.cmd("ship issue", ship=ship, move="start", who=WARDEN)
    assert "set by hand" in private(g) and not g.line["dice"]
    await add(g, ship, 4)
    await add(g, ship, 10)
    await add(g, ship, 11)
    await add(g, ship, 2, 4)
    install(g, "character", "ship")
    await g.cmd("ship pdf", ship=ship)
    assert "base 59" in private(g) and "1d6" in private(g), g.line["messages"]
    await g.cmd("campaign info", who=WARDEN)
    assert "flakes" in private(g)
    quote = await g.cmd("warden oxygen", move="set", amount=5, people=3, who=WARDEN)
    assert "move:adjust" in private(g)
    post = await g.restart(quote, "Confirm", who=WARDEN)
    assert "flakes" in str(g.line["messages"])
    quote = await g.press(post, "Subtract interval", who=WARDEN)
    assert "flakes" in private(g)
    await g.restart(quote, "Confirm", who=WARDEN)
    assert "flakes" in str(g.line["messages"]) and "Oxygen 2 " in str(g.line["messages"])
    offer = await g.cmd("hazard", hazard="ice")
    assert "three bells" in str(g.line["messages"])
    await g.restart(offer, "Record reminder")
    assert "three bells" in scalar(g, "SELECT note FROM mosh_conditions WHERE code='cryo'")
    await g.cmd("ship crew", ship=ship, move="leave")
    assert "amount:-2" in str(g.line["messages"])
    await board(g, ship)
    assert "amount:2" in str(g.line["messages"]) and "/hazard" in str(g.line["messages"])
    await sign(g, "new", name="Rain", model="Bell Barge", condition=False)
    other = scalar(g, "SELECT max(character_id) FROM mosh_ships")
    await add(g, other, 11)
    await add(g, other, 4)
    await g.cmd("warden oxygen", move="use", who=WARDEN)
    assert private(g).count("flakes") == 2
    await board(g, other)
    transfer = str(g.line["messages"])
    assert "amount:-2" in transfer and "amount:2" in transfer
    await confirmed(g, "ship retire", WARDEN, ship=other, reason="sold")
    assert "Reverse only" in str(g.line["messages"])
    await board(g, ship)
    await confirmed(g, "warden remove", WARDEN, player=person(g))
    assert "Reverse only" in str(g.line["messages"]), g.line["messages"]


async def earlier(g):
    # An S1 installation deliberately lacks the optional upkeep table.
    install_death(g)
    await cast(g)
    g.setup.append(["without_upkeep"])
    g.game.prepare(g, g.setup)
    await confirmed(g, "ship new", WARDEN, name="Tide", model="Tin Kite")
    assert "manual" in str(g.line["messages"]) and not g.line["dice"]
    ship = scalar(g, "SELECT character_id FROM mosh_ships")
    for cmd, opts in (("issue", dict(move="start")), ("repair", dict(target="hull", amount=1)),
                      ("check", dict(subject="systems", purpose="maintenance"))):
        await g.cmd("ship " + cmd, ship=ship, who=WARDEN, **opts)
        assert "No upkeep" in private(g)
    await confirmed(g, "ship damage", WARDEN, ship=ship, amount=3)
    assert "issues by hand" in str(g.line["messages"])
    await g.cmd("ship list", ship=ship, who=WARDEN)
    assert "report due" not in private(g)
    g.setup.append(["restore_content"])
    g.game.prepare(g, g.setup)
    await g.cmd("ship list", ship=ship, who=WARDEN)


async def corrections(g):
    ship = await begin(g)
    await add(g, ship, 0)
    await add(g, ship, 10)
    await add(g, ship, 11)
    for move, options in (("set", dict(amount=5, people=2)), ("roll", dict(amount=3, people=2)),
                          ("use", {}), ("adjust", dict(amount=-1))):
        quote = await g.cmd("warden oxygen", move=move, who=WARDEN, **options)
        before = private(g)
        await g.restart(quote, "Confirm", who=WARDEN, feed=[3] if move == "roll" else [])
        for text in (before, str(g.line["messages"])):
            assert "Muddy steps" in text and "Tiny benches" in text
            assert "three bells" not in text and "low-air loss" not in text
    await g.cmd("ship list", ship=ship)
    assert "Megadamage tracker only" in private(g) and "Shade the lanterns" in private(g)
    await g.cmd("ship check", ship=ship, subject="systems", feed=[22])
    check = str(g.line["messages"])
    await hit(g, ship, 3)
    for text in (check, str(g.line["messages"])):
        assert all(note not in text for note in ("three bells", "Shade the lanterns", "/hazard"))
    await g.cmd("ship issue", ship=ship, who=WARDEN, move="dismiss_report")
    assert "Damage stays" in private(g) and "/ship adjust" in private(g)
    for who, options in (("hero", ["issue"]), ("peer", []), (WARDEN, ["issue", "hull", "megadamage"])):
        await g.autocomplete("ship repair", "target", ship=ship, who=who)
        assert [c["value"] for c in g.line["messages"][0]["choices"]] == options, g.line["messages"]
    denied = await g.cmd("ship repair", who=WARDEN, ship=ship, target="typo", amount=1)
    assert not denied.has("Confirm") and "Choose issue" in private(g)
    await g.autocomplete("ship damage", "ship", who=WARDEN)
    assert len(g.line["messages"][0]["choices"]) == 1
    await confirmed(g, "ship retire", WARDEN, ship=ship, reason="sold")
    await g.autocomplete("ship damage", "ship", who=WARDEN)
    assert not g.line["messages"][0]["choices"]
