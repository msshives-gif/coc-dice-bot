"""Ship combat with invented profiles, burns and damage tables."""
from cases.mosh_ships import board, make
from cases.mosh_table import WARDEN, cast, install_death, scalar

MARKER = "CoralPorch"
SECRET_FUEL = 6789
BID = 6473


def register(add):
    for case in (fight, courses, opposed, leaks, attacks, automatic, boundaries, closing, yard, absent_data,
                 sealed_changes, recovery, loadouts, resume_orders, archived, corrections, end_prompt, earlier_hits):
        add(case.__name__, case)
    for failure in ("accepted_503", "lost_reply", "refused"):
        add("end_notice." + failure, end_notice, failure)


async def confirm(g, command, **data):
    preview = await g.cmd(command, who=WARDEN, **data)
    assert preview.has("Confirm"), g.line
    return await g.restart(preview, "Confirm", who=WARDEN)


async def start(g, *, profile="Bell Barge", band="near", **enemy):
    install_death(g)
    await cast(g)
    if profile == enemy.get("model") == "Tin Kite":
        g.setup.append(["battle_loadouts"])
        g.game.prepare(g, g.setup)
    ship = await make(g, model=profile, condition=False)
    await board(g, ship)
    profile_data = dict(name="Cedar", notes=MARKER, **(enemy or dict(model="Bell Barge")))
    if profile == enemy.get("model") == "Tin Kite":
        await g.press(await g.cmd("ship enemy", who=WARDEN, **profile_data), "Confirm", who=WARDEN)
    else:
        await confirm(g, "ship enemy", **profile_data)
    card = scalar(g, "SELECT character_id FROM mosh_enemy_ships")
    await g.cmd("ship list", who=WARDEN)
    assert "Cedar" in str(g.line["messages"]), g.line
    await g.cmd("ship list", ship=card, who=WARDEN)
    assert MARKER in str(g.line["messages"]), g.line
    await absent(g, card)
    if enemy.get("model") == "Moss Sled":
        for route in ("campaign info", "campaign required", "warden waiting", "sheet"):
            await g.cmd(route)
            assert "Cedar" not in str(g.line["messages"])
    await g.cmd("ship engage", ship=ship, move="open", enemy=card, band=band, who=WARDEN)
    assert scalar(g, "SELECT band FROM mosh_engagements") == band, g.line
    return ship, card


async def absent(g, card):
    await g.cmd("ship list")
    assert "Cedar" not in str(g.line["messages"])
    await g.cmd("ship list", ship=card)
    assert "Cedar" not in str(g.line["messages"])
    for move in ("list", "check", "move", "damage", "adjust", "retire"):
        assert not await g.autocomplete("ship " + move, "ship", "Cedar"), g.line


async def apply(g, post, choice, *feed):
    readings = await g.restart(post, "Apply hit", who=WARDEN)
    confirm = await g.restart(readings, choice, who=WARDEN) if choice else readings
    assert confirm.has("Confirm"), g.line
    return await g.restart(confirm, "Confirm", who=WARDEN, feed=list(feed))


async def fight(g):
    ship, card = await start(g)
    await confirm(g, "ship adjust", ship=card, field="max_fuel", amount=SECRET_FUEL - 8)
    await adjust(g, card, "fuel", BID - 8)
    await confirm(g, "ship move", ship=card, course="pursue", fuel=BID)
    await absent(g, card)
    preview = await g.cmd("ship move", ship=ship, course="evade", fuel=6)
    reveal = await g.restart(preview, "Confirm")
    assert reveal.has("Crew Thrusters"), g.line
    assert "Crew Thrusters here" in str(g.line["messages"])
    await g.restart(reveal, "Crew Thrusters", feed=[31])
    await g.cmd("warden waiting", who=WARDEN)
    assert "Resume movement below" in str(g.line["messages"])
    await g.cmd("ship list", ship=ship)
    assert "via /warden waiting" in str(g.line["messages"])
    await g.restart(reveal, "Enemy Thrusters", who=WARDEN, feed=[73, 25])
    assert scalar(g, "SELECT status FROM mosh_ship_movements") == "settled", g.line
    hit = await g.cmd("ship check", ship=ship, subject="battle", feed=[25, 3])
    await apply(g, hit, None)
    assert scalar(g, "SELECT mdmg FROM mosh_enemy_ships") == 2, g.line
    await g.cmd("ship check", ship=card, subject="morale", who=WARDEN, feed=[1])
    enemy = await g.cmd("ship check", ship=card, subject="battle", who=WARDEN, feed=[26, 2])
    await g.cmd("ship check", ship=ship, subject="battle", feed=[89])
    await apply(g, enemy, "Failure through Hull")
    assert scalar(g, "SELECT mdmg FROM mosh_ships") == 4, g.line
    await confirm(g, "ship engage", ship=ship, move="end")
    assert "after_battle" in str(g.line["messages"]), g.line


async def adjust(g, n, field, amount):
    await confirm(g, "ship adjust", ship=n, field=field, amount=amount)


async def move(g, n, course, fuel, who="hero"):
    preview = await g.cmd("ship move", ship=n, course=course, fuel=fuel, who=who)
    assert preview.has("Confirm"), g.line
    return await g.restart(preview, "Confirm", who=who)


async def courses(g):
    ship, card = await start(g, band="firing", thrusters=42, battle=57, systems=39, hull=4,
                             **{"class": 1}, output="1d6", fuel=80)
    await adjust(g, ship, "max_fuel", 60)
    await adjust(g, ship, "fuel", 60)
    await g.cmd("ship move", ship=ship, course="maintain", fuel=0)
    assert "seal" in str(g.line["messages"]), g.line
    await g.cmd("ship move", ship=card, course="evade", fuel=4, who=WARDEN)
    assert "at least" in str(g.line["messages"])
    await move(g, card, "evade", 5, WARDEN)
    await move(g, card, "maintain", 0, WARDEN)
    assert all(m.get("private") for m in g.line["messages"])
    await move(g, ship, "pursue", 0)
    assert scalar(g, "SELECT band FROM mosh_engagements") == "near"
    await move(g, card, "pursue", 0, WARDEN)
    await move(g, ship, "maintain", 0, WARDEN)
    await move(g, card, "maintain", 0, WARDEN)
    await move(g, ship, "pursue", 0)
    assert "boarding" in str(g.line["messages"]), g.line
    for a, b in (("maintain", "maintain"), ("pursue", "pursue"), ("evade", "evade")):
        await move(g, card, a, 7 if a == "evade" else 0, WARDEN)
        await move(g, ship, b, 7 if b == "evade" else 0)
        assert scalar(g, "SELECT band FROM mosh_engagements") == "contact"
    await move(g, card, "pursue", 3, WARDEN)
    await g.cmd("ship engage", ship=ship, move="range", band="detection", who=WARDEN)
    assert scalar(g, "SELECT status FROM mosh_ship_movements ORDER BY seal_event DESC") == "void"
    for n, user in ((ship, "hero"), (card, WARDEN)):
        await g.cmd("ship check", ship=n, subject="battle", who=user)
        assert "detection" in str(g.line["messages"]) and not g.line["dice"]
    await move(g, card, "evade", 4, WARDEN)
    await move(g, ship, "maintain", 0)
    assert "escape" in str(g.line["messages"])


async def opposed(g):
    ship, card = await start(g, band="firing")
    await adjust(g, ship, "max_fuel", 70)
    await adjust(g, ship, "fuel", 70)
    await adjust(g, card, "max_fuel", 70)
    await adjust(g, card, "fuel", 70)
    for us, them, band in ((22, 23, "detection"), (21, 22, "near"), (92, 99, "detection"),
                           (99, 92, "near"), (23, 23, "firing"), (93, 93, "firing"),
                           (22, 22, "firing"), (99, 99, "firing"), (25, 71, "detection"), (88, 22, "near")):
        await g.cmd("ship engage", ship=ship, move="range", band="firing", who=WARDEN)
        await move(g, card, "pursue", 5, WARDEN)
        post = await move(g, ship, "evade", 5)
        await g.cmd("ship check", subject="thrusters", ship=card, who=WARDEN, feed=[them])
        await g.restart(post, "Crew Thrusters", feed=[us])
        assert scalar(g, "SELECT band FROM mosh_engagements") == band, g.line
        if us == them and us in (22, 99):
            assert "unresolved" in str(g.line["messages"])
    await g.press(post, "Crew Thrusters")
    await g.cmd("ship list", ship=ship)


async def leaks(g):
    ship, card = await start(g, band="firing")
    await adjust(g, ship, "mdmg", 2)
    await move(g, card, "pursue", 5, WARDEN)
    post = await move(g, ship, "evade", 5)
    assert post.has("Include leaks"), g.line
    await g.press(post, "Include leaks")
    chosen = await g.restart(post, "Include leaks", who=WARDEN)
    await g.restart(chosen, "Crew Thrusters", feed=[75, 23])
    await g.restart(chosen, "Enemy Thrusters", who=WARDEN, feed=[23])
    assert scalar(g, "SELECT fuel FROM mosh_ships") == 2
    await adjust(g, card, "mdmg", 2)
    await move(g, card, "pursue", 1, WARDEN)
    await move(g, ship, "maintain", 0)
    assert scalar(g, "SELECT fuel FROM mosh_enemy_ships") == 1
    from cases.mosh_upkeep import add
    await add(g, ship, 6)
    await adjust(g, ship, "fuel", 6)
    for label, left in (("Overlap leaks", 6), ("Add both leaks", 3)):
        await move(g, card, "maintain", 0, WARDEN)
        choice = await g.cmd("ship move", ship=ship, course="pursue", fuel=1)
        preview = await g.restart(choice, label)
        await g.restart(preview, "Confirm")
        assert scalar(g, "SELECT fuel FROM mosh_ships") == left, g.line
    for n, who in ((card, WARDEN), (ship, "hero")):
        await adjust(g, n, "mdmg", -1)
        if n == ship:
            await move(g, card, "maintain", 0, WARDEN)
        await g.cmd("ship move", ship=n, course="pursue", fuel=0, who=who)
        assert "Navigation" in str(g.line["messages"]), g.line
        await g.cmd("ship check", ship=n, subject="thrusters", who=who)
        assert not g.line["dice"]


async def attacks(g):
    ship, card = await start(g, thrusters=58, battle=46, systems=75, **{"class": 1}, output="1d6")
    for n, who in ((ship, "hero"), (card, WARDEN)):
        for face in (23, 22, 73, 99):
            options = dict(disadvantage=True, output_disadvantage=True) if n == ship else {}
            feed = [face, 3] if face < 40 else [face]
            await g.cmd("ship check", ship=n, subject="battle", who=who, feed=feed, **options)
            amount = scalar(g, "SELECT amount FROM mosh_ship_hits ORDER BY test_id DESC")
            assert amount == {23: 3, 22: 12, 73: 3, 99: 5}[face], g.line
    post = await g.cmd("ship check", ship=ship, subject="battle", feed=[79, 25, 2, 5])
    assert scalar(g, "SELECT amount FROM mosh_ship_hits ORDER BY test_id DESC") == 5, g.line
    await g.press(post, "Apply hit")
    from engine.table import shown_ids
    partner = scalar(g, "SELECT max(test_id) FROM mosh_ship_hits WHERE kind='own' AND character_id="
                     "(SELECT character_id FROM mosh_enemy_ships)")
    panel = await g.restart(post, "Apply hit", who=WARDEN)
    selected = await g.restart(panel, f"Combine with #{shown_ids.shown(g.db, partner)}", who=WARDEN)
    preview = await g.restart(selected, "Failure bypasses Hull", who=WARDEN)
    await g.restart(preview, "Confirm", who=WARDEN, feed=[7])
    await g.press(post, "Apply hit", who=WARDEN)
    assert "already applied" in str(g.line["messages"]), g.line
    assert scalar(g, "SELECT test_id FROM mosh_ship_hits WHERE kind='own' AND status='applied'") == partner
    await adjust(g, card, "mdmg", -10)
    await g.cmd("ship check", ship=card, subject="battle", who=WARDEN, feed=[87])
    void = await g.restart(post, "Void mistaken hit", who=WARDEN)
    assert not void.has("Confirm")
    assert "already applied" in str(g.line["messages"])

    await adjust(g, ship, "class", 2)
    await g.cmd("ship check", ship=ship, subject="battle", feed=[24, 3])
    assert "unbeatable" in str(g.line["messages"])


async def automatic(g):
    ship, card = await start(g, profile="Tin Kite", model="Moss Sled")
    await g.cmd("ship check", ship=card, subject="battle", who=WARDEN)
    assert not g.line["dice"]
    post = await g.cmd("ship check", ship=ship, subject="battle")
    assert not g.line["dice"] and post.has("Apply hit"), g.line
    await apply(g, post, "Skip automatic failure")
    assert scalar(g, "SELECT mdmg FROM mosh_enemy_ships") == 3
    await confirm(g, "ship engage", ship=ship, move="end")
    await confirm(g, "ship retire", ship=card, reason="fled")
    await confirm(g, "ship enemy", name="Arrow", model="Bell Barge")
    other = scalar(g, "SELECT max(character_id) FROM mosh_enemy_ships")
    sled = await make(g, model="Moss Sled", condition=False)
    await g.cmd("ship engage", ship=sled, move="open", enemy=other, band="firing", who=WARDEN)
    await g.cmd("ship check", ship=sled, subject="battle", who=WARDEN)
    assert "automatically" in str(g.line["messages"])
    hit = await g.cmd("ship check", ship=other, subject="battle", who=WARDEN, feed=[1, 2])
    await apply(g, hit, "Failure through Hull")
    assert scalar(g, "SELECT max(mdmg) FROM mosh_ships") == 5, g.line


async def boundaries(g):
    from cases.mosh_table import person
    ship, card = await start(g)
    cid = scalar(g, "SELECT campaign_id FROM mosh_ships")
    for command, field, data in (("ship engage", "enemy", dict(move="open")),
                                 ("ship engage", "band", dict(move="range")),
                                 ("ship list", "ship", {}), ("ship adjust", "field", dict(ship=card)),
                                 ("ship enemy", "model", {}), ("ship check", "ship", dict(subject="systems"))):
        await g.autocomplete(command, field, who=WARDEN, **data)
    await g.cmd("ship engage", move="open", ship=ship, enemy=card, band="near", who=WARDEN)
    assert "already engaged" in str(g.line["messages"]), g.line
    await g.cmd("ship engage", move="end", ship=ship)
    await g.cmd("ship enemy", name="Denied", model="Bell Barge")
    await g.cmd("ship check", subject="morale", ship=ship)
    await g.cmd("ship check", subject="morale", ship=card)
    await g.cmd("ship check", subject="battle", ship=card, who=WARDEN, secret=True)
    await g.cmd("ship check", subject="thrusters", ship=ship, secret=True)
    await g.cmd("ship check", subject="systems", ship=card, who=WARDEN, skill="cloud_pleating")
    assert not scalar(g, "SELECT count(*) FROM tests")
    await g.cmd("ship check", subject="systems", ship=card, who=WARDEN, secret=True, feed=[37])
    assert all(m.get("private") for m in g.line["messages"])
    await g.cmd("ship check", subject="systems", ship=card, who=WARDEN, feed=[58])
    test = scalar(g, "SELECT max(test_id) FROM tests")
    await g.cmd("report", "Public ship check", **g.shown(test))
    context, report = g.db.execute("SELECT context_json,body FROM bug_reports JOIN bug_report_shares USING(report_id)").fetchone()
    assert "Cedar" not in context + report and MARKER not in context + report
    await g.cmd("ship pdf", ship=card, who=WARDEN)
    assert "Enemy card" in str(g.line["messages"])
    await confirm(g, "ship damage", ship=card, amount=3)
    await g.cmd("ship check", subject="morale", ship=card, who=WARDEN, feed=[7])
    assert "No ceasefire" in str(g.line["messages"])
    for move, options in (("issue", dict(move="manual")), ("repair", dict(target="hull")),
                          ("fuel", dict(move="jump")), ("crew", dict(move="board")), ("set", dict(notes="No"))):
        await g.cmd("ship " + move, ship=card, who=WARDEN, **options)
        assert "Enemy card" in str(g.line["messages"])
    await g.cmd("warden assistant", player=person(g, "peer"), enabled=True, who=WARDEN)
    preview = await g.cmd("ship enemy", name="Hazel", model="Tin Kite", who="peer")
    await g.restart(preview, "Confirm", who="peer")
    await g.cmd("ship list", who="peer")
    assert "Hazel" in str(g.line["messages"])
    await g.cmd("warden assistant", player=person(g, "peer"), enabled=False, who=WARDEN)
    for who in ("peer", "hero"):
        await g.cmd("sheet", who=who)
        assert "Hazel" not in str(g.line["messages"]) and "Cedar" not in str(g.line["messages"])
    await move_sealed(g, card)
    await g.cmd("ship list", ship=card, who=WARDEN)
    assert "Last seal" in str(g.line["messages"])
    await confirm(g, "warden end")
    await g.cmd("ship engage", ship=ship, move="end", who=WARDEN)
    assert "ended" in str(g.line["messages"]).lower(), g.line
    await g.cmd("ship list", campaign=cid, ship=card)
    assert MARKER not in str(g.line["messages"])
    await g.cmd("ship list", campaign=cid, ship=card, who=WARDEN)
    assert MARKER in str(g.line["messages"])


async def archived(g):
    from cases.mosh_table import person
    ship, card = await start(g)
    cid = scalar(g, "SELECT campaign_id FROM mosh_ships")
    await g.cmd("warden assistant", player=person(g, "peer"), enabled=True, who=WARDEN)
    await g.cmd("ship check", ship=ship, subject="battle", feed=[25, 3])
    await confirm(g, "warden end")
    for n, reason in ((ship, "lost"), (card, "fled")):
        page = await g.cmd("sheet", sheet=n, who=WARDEN)
        assert page.get("Delete")[2].disabled
        assert "undecided" in str(g.line["messages"]), g.line
        await g.cmd("ship retire", ship=n, reason=reason, who=WARDEN)
        assert "/ship list campaign:" in str(g.line["messages"])
    for who in (WARDEN, "peer"):
        await g.cmd("ship list", campaign=cid, who=who)
        assert all(s in str(g.line["messages"]) for s in ("Rain", "Cedar"))


async def move_sealed(g, card):
    await move(g, card, "pursue", 1, WARDEN)


async def closing(g):
    ship, card = await start(g)
    hit = await g.cmd("ship check", ship=card, subject="battle", who=WARDEN, feed=[23, 3])
    await move_sealed(g, card)
    preview = await g.cmd("ship move", ship=ship, course="maintain", fuel=0)
    end = await confirm(g, "ship engage", ship=ship, move="end")
    await g.restart(preview, "Confirm")
    await g.restart(hit, "Apply hit", who=WARDEN)
    assert "ended" in str(g.line["messages"])
    assert scalar(g, "SELECT status FROM mosh_ship_hits") == "pending"
    from engine.table import shown_ids
    test = scalar(g, "SELECT test_id FROM mosh_ship_hits")
    reading = await g.restart(end, f"Apply hit #{shown_ids.shown(g.db, test)}", who=WARDEN)
    action = await g.press(reading, "Void mistaken hit", who=WARDEN)
    await g.restart(action, "Confirm", who=WARDEN)
    assert scalar(g, "SELECT status FROM mosh_ship_hits") == "void"
    await g.press(hit, "Apply hit", who=WARDEN)
    assert "voided" in str(g.line["messages"])


async def yard(g):
    from cases.mosh_upkeep import add
    ship, card = await start(g)
    await add(g, ship, 9)
    await g.cmd("ship list", ship=ship)
    text = str(g.line["messages"])
    assert "No tracker effect" in text and "Smooth sailing" not in text
    shot = await g.cmd("ship check", ship=ship, subject="battle", feed=[72])
    await apply(g, shot, "Failure bypasses Hull · Add after Hull")
    assert scalar(g, "SELECT mdmg FROM mosh_ships") == 5
    await confirm(g, "ship issue", ship=ship, move="dismiss_report")
    assert "waived" in str(g.line["messages"])
    await confirm(g, "ship engage", ship=ship, move="end")
    await adjust(g, ship, "mdmg", 1)
    await g.cmd("ship engage", ship=ship, move="open", enemy=card, band="near", who=WARDEN)
    assert not scalar(g, "SELECT count(*) FROM mosh_engagements WHERE end_event IS NULL")
    assert await g.autocomplete("ship adjust", "ship", "Rain", who=WARDEN)
    await confirm(g, "ship retire", ship=ship, reason="lost")
    for name in ("issue", "repair", "check", "adjust", "engage", "move", "retire", "import", "damage", "fuel", "set", "crew"):
        assert not await g.autocomplete("ship " + name, "ship", "Rain", who=WARDEN), g.line
    for name in ("list", "pdf"):
        assert await g.autocomplete("ship " + name, "ship", "Rain", who=WARDEN)
    await g.cmd("ship engage", ship=ship, move="open", enemy=card, band="near", who=WARDEN)
    assert not scalar(g, "SELECT count(*) FROM mosh_engagements WHERE end_event IS NULL")



async def sealed_changes(g):
    ship, card = await start(g)
    for tracker, bids in ((1, (("maintain", 0), ("pursue", 1))), (2, (("pursue", 8), ("pursue", 5)))):
        transcripts = []
        for course, burn in bids:
            await move(g, card, course, burn, WARDEN)
            await adjust(g, card, "mdmg", tracker)
            assert "cancelled" in str(g.line["messages"])
            assert not await g.autocomplete("ship move", "ship", "Rain")
            denied = await g.cmd("ship move", ship=ship, course="maintain", fuel=0)
            assert not denied.has("Confirm")
            transcripts.append([m["content"] for m in g.line["messages"]])
            await adjust(g, card, "mdmg", -tracker)
        assert transcripts[0] == transcripts[1]
    await move(g, card, "pursue", 8, WARDEN)
    hit = await g.cmd("ship check", ship=ship, subject="battle", feed=[21, 3])
    await apply(g, hit, None)
    assert scalar(g, "SELECT count(*) FROM mosh_ship_movements WHERE status='sealed'") == 0
    await move(g, card, "pursue", 2, WARDEN)
    preview = await g.cmd("ship move", ship=ship, course="maintain", fuel=0)
    await move(g, card, "pursue", 3, WARDEN)
    assert all(m["private"] for m in g.line["messages"])
    assert "preview open" in str(g.line["messages"]), g.line
    await g.restart(preview, "Confirm")
    assert "Enemy · pursue, bid 3" in str(g.line["messages"]), g.line
    assert scalar(g, "SELECT fuel FROM mosh_enemy_ships") == 4


async def recovery(g):
    from engine.table import shown_ids
    ship, card = await start(g)
    hit = await g.cmd("ship check", ship=ship, subject="battle", feed=[21, 3])
    test = scalar(g, "SELECT test_id FROM mosh_ship_hits")
    name = f"Apply hit #{shown_ids.shown(g.db, test)}"
    await adjust(g, ship, "mdmg", 6)
    page = await g.cmd("sheet", sheet=ship, who=WARDEN)
    assert page.get("Delete")[2].disabled
    await g.cmd("ship list", ship=ship, who=WARDEN)
    assert "/warden waiting" in str(g.line["messages"])
    await confirm(g, "ship engage", ship=ship, move="end")
    assert "Unapplied hits" in str(g.line["messages"]), g.line
    for n, title, reason in ((card, "Cedar", "fled"), (ship, "Rain", "lost")):
        assert not await g.autocomplete("ship retire", "ship", title, who=WARDEN)
        assert not (await g.cmd("ship retire", ship=n, reason=reason, who=WARDEN)).has("Confirm")
        assert "/warden waiting" in str(g.line["messages"])
    await adjust(g, ship, "mdmg", -6)
    await g.cmd("ship engage", ship=ship, enemy=card, move="open", band="near", who=WARDEN)
    await g.cmd("warden end", who=WARDEN)
    assert "Unsettled hits" in str(g.line["messages"])
    waiting = await g.cmd("warden waiting", who=WARDEN)
    choose = await g.restart(waiting, name, who=WARDEN)
    preview = await g.restart(choose, "Incoming hit only", who=WARDEN)
    second = await g.restart(choose, "Incoming hit only", who=WARDEN)
    assert not second.has("Confirm")
    await g.restart(preview, "Confirm", who=WARDEN)
    assert scalar(g, "SELECT status FROM mosh_ship_hits") == "applied", g.line
    assert not any("Unapplied hits" in str(m) for m in g.line["messages"])
    await g.press(hit, "Apply hit", who=WARDEN)
    assert "already applied" in str(g.line["messages"])
    shot = await g.cmd("ship check", ship=card, subject="battle", who=WARDEN, feed=[21, 3])
    fail = await g.cmd("ship check", ship=ship, subject="battle", feed=[72])
    pair = await g.restart(shot, "Apply hit", who=WARDEN)
    alone = await g.restart(pair, "Apply first hit alone", who=WARDEN)
    await g.restart(alone, "Confirm", who=WARDEN)
    assert scalar(g, "SELECT kind FROM mosh_ship_hits WHERE status='pending'") == "own"
    void = await g.restart(fail, "Void mistaken hit", who=WARDEN)
    assert "3 MDMG before Hull" in str(g.line["messages"]) and "crew Stress" in str(g.line["messages"])
    await g.restart(void, "Confirm", who=WARDEN)
    await confirm(g, "ship engage", ship=ship, move="end")
    await confirm(g, "ship retire", ship=card, reason="fled")


async def loadouts(g):
    ship, card = await start(g, profile="Tin Kite", model="Tin Kite")
    for n, who in ((ship, "hero"), (card, WARDEN)):
        for face in (23, 92):
            post = await g.cmd("ship check", ship=n, subject="battle", who=who, feed=[face])
            assert g.line["dice"] and not post.has("Apply hit")
            assert "defens" in str(g.line["messages"]).lower()
    assert scalar(g, "SELECT count(*) FROM mosh_ship_hits") == 0
    # Keep the installed loadout fixture through the live press.
    prompt = await g.cmd("ship engage", ship=ship, move="end", who=WARDEN)
    await g.press(prompt, "Confirm", who=WARDEN)
    wide = await make(g, condition=False)
    await board(g, wide)
    await g.cmd("ship engage", ship=wide, enemy=card, move="open", band="near", who=WARDEN)
    post = await g.cmd("ship check", ship=wide, subject="battle", feed=[25, 4])
    assert post.has("Apply hit") and "Full armament" in str(g.line["messages"]), g.line
    g.setup.append(["restore_content"])
    g.game.prepare(g, g.setup)
    await g.cmd("ship list", ship=wide)


async def resume_orders(g):
    from cases.mosh_upkeep import add
    ship, card = await start(g, band="firing")
    parent = []
    for thread in (False, True):
        if thread:
            await g.cmd("warden channel", target=g.channel(930, "forum"), who=WARDEN)
            g.at(931, "public_thread", 930)
        options = []
        for c, k, args in (("ship enemy", "model", {}), ("ship engage", "band", dict(move="range")),
                           ("ship adjust", "field", dict(ship=card))):
            await g.autocomplete(c, k, who=WARDEN, **args)
            options.append(g.line["messages"][0]["choices"])
        assert all(options)
        if thread:
            assert options == parent
        parent = options
    g.at(965)
    assert not await g.autocomplete("ship move", "ship", "Cedar", course="pursue", fuel=9, who=WARDEN)
    await adjust(g, ship, "mdmg", 2)
    await add(g, ship, 5)
    await move(g, card, "pursue", 5, WARDEN)
    await move(g, ship, "evade", 5)
    assert any(m["mentions"].get("users") for m in g.line["messages"] if not m["private"])
    waiting = await g.cmd("warden waiting", who=WARDEN)
    resume = await g.restart(waiting, f"Resume movement · ship #{ship}", who=WARDEN)
    picked = await g.restart(resume, "Include leaks", who=WARDEN)
    await g.press(picked, "Crew Thrusters", feed=[24])
    assert "Chosen signs" not in str(g.line["messages"])
    assert "cancel" in str(g.line["messages"]).lower()
    await adjust(g, card, "mdmg", 1)
    await g.press(picked, "Enemy Thrusters", who=WARDEN)
    assert "move:range" in str(g.line["messages"])
    await g.cmd("ship engage", ship=ship, move="range", band="near", who=WARDEN)
    await g.cmd("ship check", ship=card, subject="morale", who=WARDEN, feed=[8, 6], advantage=True)
    assert "Zero as maximum" in str(g.line["messages"]) and "May offer" in str(g.line["messages"])
    await g.cmd("ship check", ship=card, subject="morale", who=WARDEN, feed=[8, 6], disadvantage=True)
    assert "No ceasefire" in str(g.line["messages"])
    await g.cmd("ship check", ship=card, subject="battle", who=WARDEN, advantage=True,
                output_disadvantage=True, feed=[88, 23, 4, 2])
    assert scalar(g, "SELECT amount FROM mosh_ship_hits") == 2


async def earlier_hits(g):
    from engine.table import shown_ids

    ship, enemy = await start(g)
    await g.cmd("ship check", ship=ship, subject="battle", feed=[74])
    await g.cmd("ship check", ship=enemy, subject="battle", who=WARDEN, feed=[74])
    old = [shown_ids.shown(g.db, n) for n, in g.db.execute("SELECT test_id FROM mosh_ship_hits ORDER BY test_id")]
    await confirm(g, "ship engage", ship=ship, move="end")
    await g.cmd("ship engage", ship=ship, move="open", enemy=enemy, band="near", who=WARDEN)
    ask = await g.cmd("ship engage", ship=ship, move="end", who=WARDEN)
    text = str(g.line["messages"])
    assert text.count("pending hits: 0") == text.count("earlier engagements in this campaign: 1") == 2
    assert "/warden waiting" in text
    waiting = await g.cmd("warden waiting", who=WARDEN)
    void = await g.restart(waiting, f"Void own failure · ship #{ship} · #{old[0]}", who=WARDEN)
    await g.restart(void, "Confirm", who=WARDEN)
    again = await g.restart(ask, "Confirm", who=WARDEN)
    text = str(g.line["messages"])
    assert again.has("Confirm") and text.count("earlier engagements in this campaign") == 1
    assert "earlier engagements in this campaign: 1" in text
    assert scalar(g, "SELECT count(*) FROM mosh_engagements WHERE end_event IS NULL") == 1
    await g.cmd("ship check", ship=ship, subject="battle", feed=[74])
    new = shown_ids.shown(g.db, scalar(g, "SELECT max(test_id) FROM mosh_ship_hits"))
    end = await confirm(g, "ship engage", ship=ship, move="end")
    assert end.has(f"Apply hit #{new}") and not end.has(f"Apply hit #{old[1]}")
    waiting = await g.cmd("warden waiting", who=WARDEN)
    assert waiting.has(f"Apply hit #{old[1]}") and waiting.has(f"Apply hit #{new}")


async def end_notice(g, failure):
    ship, enemy = await start(g)
    await g.cmd("ship check", ship=enemy, subject="battle", who=WARDEN, feed=[74])
    ask = await g.cmd("ship engage", ship=ship, move="end", who=WARDEN)
    await g.perform(WARDEN, dict(press=g.address(*ask.get("Confirm")), channel_failure=failure))
    notices = [m for m in g.line["messages"] if not m.get("private") and "Engagement ended." in (m.get("content") or "")]
    assert len(notices) == 1 and "Apply hit" in str(notices[0]), g.line["messages"]
    assert "check /warden waiting for pending ship hits" in notices[0]["content"]
    private = str([m for m in g.line["messages"] if m.get("private")])
    if failure == "refused":
        assert notices[0]["kind"] == "followup" and "confirm delivery" not in private
    else:
        assert notices[0]["kind"] == "channel" and "Check the channel" in private and "/warden waiting" in private
    await g.restart(ask, "Confirm", who=WARDEN)
    assert "already saved" in str(g.line["messages"]) and all(m.get("private") for m in g.line["messages"])


async def end_prompt(g):
    ship, enemy = await start(g)
    order = await g.cmd("ship move", ship=enemy, course="pursue", fuel=1, who=WARDEN)
    await g.click(order.get("Confirm"), "Confirm", WARDEN, elapsed=1250)
    sealed = scalar(g, "SELECT created_at FROM events WHERE kind='enemy_seal'")
    await g.cmd("warden waiting", who=WARDEN)
    text = str(g.line["messages"])
    assert f"<t:{sealed}:R>" in text and "[Opening post](https://" in text and "pursue" not in text, text
    ask = await g.cmd("ship engage", ship=ship, move="end", who=WARDEN)
    assert "sealed movement lapses" in str(g.line["messages"]) and "pursue" not in str(g.line["messages"])
    await g.restart(ask, "Cancel", who=WARDEN)
    await g.restart(ask, "Confirm", who=WARDEN)
    assert scalar(g, "SELECT status FROM mosh_ship_movements") == "sealed"
    ask = await g.cmd("ship engage", ship=ship, move="end", who=WARDEN)
    await move(g, ship, "evade", 6)
    new = await g.restart(ask, "Confirm", who=WARDEN)
    assert new.has("Confirm") and "fuel stays spent" in str(g.line["messages"])
    assert scalar(g, "SELECT status FROM mosh_ship_movements") == "revealed"
    await g.cmd("ship check", ship=ship, subject="battle", feed=[74])
    await g.cmd("ship check", ship=enemy, subject="battle", who=WARDEN, feed=[74])
    final = await g.press(new, "Confirm", who=WARDEN)
    assert final.has("Confirm") and str(g.line["messages"]).count("pending hits: 1") == 2, g.line
    assert not scalar(g, "SELECT end_event FROM mosh_engagements")
    await g.restart(final, "Confirm", who=WARDEN)
    assert scalar(g, "SELECT status FROM mosh_ship_movements") == "void"
    assert scalar(g, "SELECT count(*) FROM mosh_ship_hits WHERE status='pending'") == 2


async def corrections(g):
    from engine.table import shown_ids
    ship, enemy = await start(g)
    for face in (74, 99):
        await g.cmd("ship check", ship=ship, subject="battle", feed=[face])
    first = shown_ids.shown(g.db, scalar(g, "SELECT min(test_id) FROM mosh_ship_hits"))
    for feed in ([74], [24, 2]):
        await g.cmd("ship check", ship=enemy, subject="battle", who=WARDEN, feed=feed)
    waiting = await g.cmd("warden waiting", who=WARDEN)
    label = f"Void 2 own failures · ship #{ship} · from #{first}"
    preview = await g.restart(waiting, label, who=WARDEN)
    assert "8 MDMG" in str(g.line["messages"])
    await g.cmd("ship check", ship=ship, subject="battle", feed=[71])
    await g.restart(preview, "Confirm", who=WARDEN)
    assert scalar(g, "SELECT count(*) FROM mosh_ship_hits WHERE status='pending'") == 5
    await confirm(g, "ship engage", ship=ship, move="end")
    waiting = await g.cmd("warden waiting", who=WARDEN)
    assert "https://discord.com/channels/" in str(g.line["messages"]) and ":R>" in str(g.line["messages"])
    more = await g.restart(waiting, "Show items 7–8", who=WARDEN)
    assert more.has("Show items 1–6")
    label = f"Void 3 own failures · ship #{ship} · from #{first}"
    prompt = await g.restart(more, label, who=WARDEN)
    await g.restart(prompt, "Confirm", who=WARDEN)
    assert scalar(g, "SELECT count(*) FROM mosh_ship_hits WHERE status='void'") == 3
    assert scalar(g, "SELECT count(*) FROM mosh_ship_hits WHERE status='pending' "
                     "AND (kind='dealt' OR character_id IN (SELECT character_id FROM mosh_enemy_ships))") == 2
    assert scalar(g, "SELECT mdmg FROM mosh_ships") == 0
    await g.press(waiting, label, who=WARDEN)
    assert "voided" in str(g.line["messages"])


async def absent_data(g):
    # A pre-combat installation must still be playable.
    install_death(g)
    await cast(g)
    ship = await make(g, condition=False)
    g.setup.append(["without_battle"])
    g.game.prepare(g, g.setup)
    for name, data in (("enemy", dict(name="Lime", model="Tin Kite")), ("engage", dict(ship=ship, move="end")),
                       ("move", dict(ship=ship, course="pursue", fuel=0))):
        await g.cmd("ship " + name, who=WARDEN, **data)
        assert "/ship damage" in str(g.line["messages"])
    await g.cmd("ship check", ship=ship, who=WARDEN, subject="battle", feed=[23])
    assert not scalar(g, "SELECT count(*) FROM mosh_ship_hits")
    g.setup.append(["restore_content"])
    g.game.prepare(g, g.setup)
    await g.cmd("ship list", who=WARDEN)
