"""Ship play with invented profiles and every optional table installed."""
from cases._made import private, read_card
from cases.mosh_contractors import OTHER, hire
from cases.mosh_downtime import confirmed
from cases.mosh_table import WARDEN, cast, enter, install_death, person, scalar

ALL = "Warden · accept all outstanding"
TAKE = "Take my Stress"


def register(add):
    add("gm_read", gm_read)
    for case in (shares, voyage, manifest, boundaries, summons, panic_groups, endings):
        add(case.__name__, case)


async def make(g, model="Bell Barge", **values):
    await confirmed(g, "ship new", WARDEN, name="Rain", model=model, **values)
    return scalar(g, "SELECT max(character_id) FROM mosh_ships")


async def gm_read(g):
    install_death(g)
    await cast(g)
    await g.cmd("warden assistant", player=person(g, "peer"), enabled=True, who=WARDEN)
    ship = await make(g)
    await board(g, ship)
    cid = scalar(g, "SELECT campaign_id FROM mosh_ships")
    await g.cmd("horror new", name="Vane", instinct=42, wounds=2, notes="Copper rivet", who="peer")
    horror = scalar(g, "SELECT character_id FROM mosh_horrors")
    for archived in (False, True):
        if archived:
            await confirmed(g, "warden end", WARDEN)
        for n, maker, reader, name in ((ship, WARDEN, "peer", "Rain"), (horror, "peer", WARDEN, "Vane")):
            preview = None
            if not archived:
                preview = (("ship damage", dict(ship=n, amount=1)) if n == ship
                           else ("horror damage", dict(card=n, amount=1)))
            await read_card(g, "warden sheet", cid, n, maker, "hero", name, denied=True, preview=preview)
            page = await read_card(g, "warden sheet", cid, n, maker, reader, name, preview=preview)
            if n == ship:
                assert "Elm" in private(g) and page.has("Ship history")
                assert not page.has("Switch transponder on") and not page.has("Switch transponder off")
            else:
                assert "Copper rivet" in private(g)
            own = await g.cmd("warden sheet", sheet=n, campaign=str(cid), who=maker)
            assert name in private(g) and not own.has("Delete")


async def board(g, ship, who="hero", **options):
    return await g.cmd("ship crew", ship=ship, move="board", who=who, **options)


async def hit(g, ship, amount, *dice):
    preview = await g.cmd("ship damage", ship=ship, amount=amount, who=WARDEN)
    assert not g.line["dice"]
    return await g.restart(preview, "Confirm", who=WARDEN, feed=list(dice))


async def shares(g):
    """One frozen audience, one acceptance per sheet, then its own required Panic."""
    install_death(g)
    n = await cast(g, mate=True, stress="2", other="6")
    await enter(g, name="Fern", who=OTHER)
    await g.cmd("warden invite", player=person(g, OTHER), who=WARDEN)
    await g.cmd("campaign join", sheet=str(n+2), who=OTHER)
    k, _ = await hire(g, occupation="Kite mender")
    ship = await make(g)
    await board(g, ship)
    await board(g, ship, "peer")
    await board(g, ship, card=k)
    assert scalar(g, "SELECT count(*) FROM mosh_ship_crew") == 3, g.line
    post = await g.cmd("ship check", ship=ship, subject="systems", feed=[93])
    assert f"<@{g.uid('hero')}> <@{g.uid('peer')}> · the ship" in str(g.line["messages"]), g.line
    assert list(map(tuple, g.db.execute("SELECT character_id,status FROM mosh_offers ORDER BY character_id"))) == [
        (n, "open"), (n+1, "open")]
    await g.cmd("warden waiting", who=WARDEN)
    assert "Open ship offer" in str(g.line["messages"])
    await g.restart(post, TAKE)
    await g.press(post, TAKE)
    assert [r[0] for r in g.db.execute("SELECT stress FROM mosh_sheets ORDER BY character_id")] == [4, 6, 5]
    loss = await g.press(post, TAKE, who="peer")
    await g.press(loss, "Hush −2", who="peer")
    assert scalar(g, "SELECT count(*) FROM mosh_offers WHERE status='open'") == 0
    critical = await g.cmd("ship check", ship=ship, subject="battle", feed=[99])
    await g.press(critical, ALL, who=WARDEN)
    assert f"Still open · <@{g.uid('peer')}> #{n+1}. Press {TAKE}" in str(g.line["messages"]), g.line
    assert scalar(g, "SELECT count(*) FROM question_records WHERE kind='crew_check'") == 1, g.line
    pick = await g.press(critical, TAKE, who=WARDEN)
    loss = await g.press(pick, f"#{n+1} Ash", who=WARDEN)
    await g.press(loss, "Lilt −2", who=WARDEN)
    assert list(map(tuple, g.db.execute("SELECT character_id,json_extract(snapshot,'$.subject') FROM question_records "
                                       "WHERE kind='crew_check' ORDER BY character_id"))) == [(n, "panic"), (n+1, "panic")]
    await hit(g, ship, 2, 11)
    await g.cmd("ship check", ship=ship, subject="thrusters")
    assert "Navigation is down" in str(g.line["messages"]) and not g.line["dice"]
    await confirmed(g, "contractor dismiss", card=k)
    assert not scalar(g, f"SELECT count(*) FROM mosh_ship_crew WHERE character_id={k}")
    await g.press(await g.cmd("ship list", ship=ship), "Ship history")
    assert "on dismissal" in str(g.line["messages"])


async def panic_groups(g):
    """Proximity is individual. A crew-wide Panic effect supports one Warden press."""
    install_death(g)
    n = await cast(g, mate=True, stress="4")
    await enter(g, name="Fern", who=OTHER)
    await g.cmd("warden invite", player=person(g, OTHER), who=WARDEN)
    await g.cmd("campaign join", sheet=str(n+2), who=OTHER)
    close = await g.cmd("panic", feed=[2])
    await g.press(close, "2 · I am Close", who=WARDEN)
    assert ALL not in str(g.line["messages"])
    group = await g.cmd("panic", feed=[5, 1])
    picker = await g.press(group, "2 · Take crew effect", who=WARDEN)
    await g.restart(picker, ALL, who=WARDEN)
    assert [row[0] for row in g.db.execute(
        "SELECT stress FROM mosh_sheets WHERE character_id!=? ORDER BY character_id", (n,))] == [3, 6]
    assert not scalar(g, "SELECT count(*) FROM mosh_offers WHERE test_id=(SELECT min(test_id) FROM tests) "
                         "AND status!='open'")


async def summons(g):
    install_death(g)
    n = await cast(g, mate=True, stress="2", other="2")
    ship = await make(g)
    await board(g, ship)
    await board(g, ship, "peer")
    post = await g.cmd("ship check", ship=ship, subject="battle", feed=[99])
    await g.press(post, ALL)
    calls = await g.restart(post, ALL, who=WARDEN)
    await g.cmd("warden waiting", who=WARDEN)
    required = await g.restart(calls, "Open my required check")
    await g.press(required, "Panic Check required", feed=[6])
    last = scalar(g, "SELECT max(question_id) FROM question_records WHERE kind='crew_check'")
    await confirmed(g, "warden withdraw", WARDEN, call=last)
    await g.cmd("warden waiting", who=WARDEN)
    assert scalar(g, "SELECT count(*) FROM question_records WHERE kind='crew_check' AND status='open'") == 0
    await g.cmd("sheet", sheet=n)
    await g.cmd("rolls", roll=scalar(g, "SELECT min(test_id) FROM tests"), who=WARDEN)


async def voyage(g):
    install_death(g)
    await cast(g, mate=True)
    ship = await make(g, cores=1)
    await board(g, ship)
    await board(g, ship, "peer")
    await board(g, ship, WARDEN, others=3)
    await hit(g, ship, 1)
    await hit(g, ship, 2)
    await g.cmd("ship fuel", ship=ship, move="spend", amount=8)
    await confirmed(g, "ship fuel", ship=ship, move="spend", amount=2, reason="course")
    assert scalar(g, "SELECT fuel FROM mosh_ships") == 5
    await g.cmd("ship fuel", ship=ship, move="add", amount=5)
    await confirmed(g, "ship fuel", ship=ship, move="add", amount=2)
    jump = await g.cmd("ship fuel", ship=ship, move="jump")
    await g.restart(jump, "Confirm", feed=[4])
    await g.cmd("ship fuel", ship=ship, move="jump")
    await hit(g, ship, 1)
    await g.cmd("ship check", ship=ship, subject="battle")
    assert "automatically" in str(g.line["messages"])
    preview = await g.cmd("ship damage", ship=ship, dice="1d6", disadvantage=True, who=WARDEN)
    await g.restart(preview, "Confirm", who=WARDEN, feed=[5, 1])
    assert all(f"<@{g.uid(who)}> · #" in str(g.line["messages"]) for who in ("hero", "peer")), g.line
    await g.cmd("warden waiting", who=WARDEN)
    assert scalar(g, "SELECT count(*) FROM question_records WHERE kind='crew_check'") == 2
    form = await g.press(await g.cmd("campaign required"), "Hush required")
    await g.fill(form, "", "", "", feed=[8])
    await hit(g, ship, 1)
    assert "people:5" in str(g.line["messages"])
    air = await g.cmd("warden oxygen", move="roll", people=5, amount=4, who=WARDEN)
    await g.press(air, "Confirm", who=WARDEN, feed=[3])
    await g.cmd("ship list", ship=ship)
    await hit(g, ship, 2, 7)
    for command, data in (("fuel", dict(move="jump")), ("crew", dict(move="board")), ("check", dict(subject="systems"))):
        await g.cmd("ship " + command, ship=ship, **data)
        assert "Destroyed" in str(g.line["messages"])
    await g.cmd("ship list", ship=ship, who=WARDEN)
    await confirmed(g, "ship adjust", WARDEN, ship=ship, field="mdmg", amount=-7)
    await g.press(await g.cmd("ship list", ship=ship), "Ship history")


async def manifest(g):
    install_death(g)
    n = await cast(g, mate=True)
    await g.autocomplete("ship new", "model", who=WARDEN)
    ship = await make(g)
    other = await make(g, "Moss Sled")
    typed = await make(g, "Oak", make="Glade", thrusters=65, battle=41, systems=51, hull=2, crew=8)
    await g.cmd("ship check", ship=typed, subject="battle", who=WARDEN, feed=[40])
    assert "target 41" in str(g.line["messages"])
    await hit(g, typed, 5)
    await g.cmd("ship check", ship=typed, subject="battle", who=WARDEN)
    assert "automatically" in str(g.line["messages"]) and not g.line["dice"]
    await g.cmd("ship list")
    await g.cmd("sheet", who=WARDEN, sheet=ship)
    await g.cmd("ship check", ship=ship, subject="systems")
    await board(g, ship)
    await g.cmd("sheet", sheet=n)
    await g.autocomplete("ship list", "ship")
    await g.autocomplete("ship crew", "sheet", ship=ship)
    for who in (WARDEN, "hero", "peer"):
        await g.cmd("ship list", who=who, ship=ship)
    page = await g.cmd("sheet", sheet=n)
    picker = await g.press(await g.press(page, "Skills"), "Choose skill")
    filtered = await g.fill(await g.press(picker, "Search"), "Cloud")
    await g.press(await g.option(filtered, g.r.MENU), "Take")
    await g.cmd("ship check", who=WARDEN, ship=ship, subject="systems", helper=n, skill="unlearned")
    assert not g.line["dice"] and f"/ship check ship:{ship} subject:systems" in str(g.line["messages"])
    await g.cmd("ship check", who=WARDEN, ship=ship, subject="systems", helper=n)
    assert not g.line["dice"] and "without helper, skill or helper_effects" in str(g.line["messages"])
    await g.cmd("ship check", who=WARDEN, ship=ship, subject="systems", feed=[12])
    assert g.line["dice"]
    await g.autocomplete("ship check", "helper", who=WARDEN, ship=ship)
    await g.autocomplete("ship check", "skill", ship=ship)
    await g.cmd("ship check", ship=ship, subject="thrusters", advantage=True, skill="cloud_pleating",
                helper_effects=True, feed=[93, 12])
    await g.cmd("ship check", who=WARDEN, ship=ship, subject="systems", helper=n, skill="cloud_pleating",
                disadvantage=True, helper_effects=False, feed=[24, 15])
    await g.cmd("ship set", ship=ship, transponder=False, captain="Elm", notes="Paint", cargo="Seeds")
    await g.restart(await g.cmd("ship list", ship=ship), "Switch transponder on")
    assert scalar(g, f"SELECT transponder FROM mosh_ships WHERE character_id={ship}") == 1
    await g.cmd("ship set", ship=ship, who=WARDEN, name="Rainbow")
    await board(g, other)
    await g.cmd("ship check", ship=other, subject="battle")
    await g.cmd("ship fuel", ship=other, move="jump")
    await g.cmd("ship crew", ship=other, move="leave")
    await board(g, other, "peer")
    await g.cmd("ship retire", ship=other, reason="sold", who=WARDEN)
    assert scalar(g, f"SELECT status FROM mosh_ships WHERE character_id={other}") == "active"
    await confirmed(g, "ship retire", WARDEN, ship=other, reason="sold")
    await g.cmd("ship list", ship=other)
    await board(g, ship)
    await board(g, ship, "peer")
    await confirmed(g, "campaign leave", "peer")
    assert scalar(g, "SELECT count(*) FROM mosh_ship_crew") == 1
    cid = scalar(g, "SELECT campaign_id FROM mosh_ships")
    await confirmed(g, "warden end", WARDEN)
    assert not scalar(g, "SELECT count(*) FROM mosh_ship_crew")
    await g.cmd("ship list", campaign=cid, who=WARDEN)
    await g.cmd("campaign create", name="Next tide", who=WARDEN)
    await g.cmd("ship list", campaign=cid, ship=ship)
    await g.cmd("warden invite", player=person(g), who=WARDEN)
    await g.cmd("ship list")
    assert "current campaign members" in str(g.line["messages"])
    await g.cmd("campaign join", sheet=str(n))
    await g.cmd("campaign leave")
    assert "Rainbow" not in str(g.line["messages"])
    fresh = await make(g)
    await board(g, fresh)
    await g.cmd("ship list", campaign=cid, ship=ship, who=WARDEN)
    assert "Elm" in str(g.line["messages"]) and "Ash" not in str(g.line["messages"])
    await g.press(await g.cmd("ship list", campaign=cid, ship=ship, who=WARDEN), "Ship history", who=WARDEN)


async def boundaries(g):
    install_death(g)
    await cast(g)
    ship = await make(g, "Tin Kite")
    await hit(g, ship, 1)
    assert scalar(g, "SELECT hull FROM mosh_ships") == 2
    await g.autocomplete("ship adjust", "field", who=WARDEN, ship=ship)
    await g.autocomplete("ship crew", "card", who=WARDEN, ship=ship)
    for command, values in (
            ("test", dict(subject="Lilt")), ("panic", {}), ("rest", {}),
            ("attack", dict(weapon=1, distance="Pond")), ("damage", dict(kind="mist", direct=True)),
            ("recover", {}), ("treat", dict(treatment="Tea")), ("dose", dict(drug="Tea")),
            ("hazard", dict(hazard="Rain")), ("downtime status", {}), ("credits change", dict(amount=3, reason="Gift")),
            ("sheet", dict(name="Twin"))):
        await g.cmd(command, sheet=ship, who=WARDEN, **values)
        assert "/ship" in str(g.line["messages"]), (command, g.line["messages"])
    await g.cmd("contractor list", who=WARDEN, card=ship)
    assert "/ship" in str(g.line["messages"])



async def endings(g):
    """A typed ship without capacity, who a ship asks, what ending closes and the archive for a former player."""
    install_death(g)
    n = await cast(g, mate=True, stress="2", other="6")
    await confirmed(g, "ship new", WARDEN, name="Reed", thrusters=30, battle=20, systems=25)
    text = "\n".join(m["content"] for m in g.line["messages"])
    assert "Reed · custom\n" in text and "capacity not set" in text, text
    ship = scalar(g, "SELECT max(character_id) FROM mosh_ships")
    await board(g, ship)
    await board(g, ship, "peer")
    await g.cmd("ship list", ship=ship)
    text = "\n".join(m["content"] for m in g.line["messages"])
    assert "Aboard 2 · capacity not set" in text and "Above nominal" not in text and "Weapon · 0/0\n" in text, text
    post = await g.cmd("ship check", ship=ship, subject="systems", feed=[99])
    assert f"<@{g.uid('hero')}> <@{g.uid('peer')}> · the ship" in str(g.line["messages"]), g.line
    await g.press(post, ALL, who=WARDEN)
    assert f"<@{g.uid('hero')}> must roll here" in str(g.line["messages"]), g.line
    await g.press(post, ALL, who=WARDEN)
    assert f"Press {TAKE} on the offer" in str(g.line["messages"]), g.line
    cid = scalar(g, "SELECT campaign_id FROM mosh_ships")
    end = await g.cmd("warden end", who=WARDEN)
    assert "Open ship offers · 1 · open called checks · 1." in str(g.line["messages"]), g.line
    assert "required Panic Checks" in str(g.line["messages"])
    await g.press(end, "Confirm", who=WARDEN)
    assert any(not m.get("private") and "Unaccepted ship offers have lapsed" in (m.get("content") or "")
               and "required Panic Checks" in m["content"]
               for m in g.line["messages"])
    assert not scalar(g, "SELECT count(*) FROM mosh_offers WHERE status='open'")
    await g.cmd("ship list", campaign=cid, who="peer")
    assert "No ship records available to you" in str(g.line["messages"]), g.line
    await g.press(post, TAKE, who="peer")
    await g.cmd("sheet", sheet=n)
    text = str(g.line["messages"])
    assert "Panic Check · closed." in text and "must roll here" not in text and "Still open" not in text, text
