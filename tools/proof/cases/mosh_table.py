"""End-to-end cases for the typed sheet and the roll post."""


from types import SimpleNamespace


async def enter(g, stress="5", minimum="2", career="Pond Singer", saves=("36", "29"), who="hero", name="Elm"):
    """Enter the required values and finish the sheet."""
    page = await g.cmd("sheet", name=name, who=who)
    for label, values in (("Details", (name, career, "Night watch")),
                          ("Stats", ("42", "38")), ("Saves", saves),
                          ("Health and Wounds", ("11", "14", "0", "3")), ("Stress", (stress, minimum))):
        editor = await g.press(page, "Edit", who=who)
        page = await g.fill(await g.press(editor, label, who=who), *values, who=who)
    page = await g.press(page, "Finish", who=who)
    return page


def number(g):
    return g.db.execute("SELECT character_id FROM characters WHERE name='Elm'").fetchone()[0]


async def entry(g):
    """Add a skill, refuse a stranger, use the learned bonus and recover history."""
    page = await enter(g)
    await g.press(page, "Edit", who="peer")
    await g.cmd("sheet", sheet=number(g), who="peer")
    section = await g.press(page, "Skills")
    options = await g.press(section, "Choose skill")
    card = await g.option(options, g.r.MENU, 0)
    await g.press(card, "Take")
    await g.autocomplete("test", "skill", "Cloud")
    await g.autocomplete("test", "subject", "Li")
    await g.cmd("test", subject="Lilt", skill="cloud_pleating", advantage=True, disadvantage=True, feed=[47])
    await g.cmd("rolls")
    await g.cmd("rolls", roll=g.db.execute("SELECT test_id FROM tests").fetchone()[0])
    await g.cmd("sheet", sheet=number(g))
    copy = await g.cmd("sheet", sheet=number(g), name="Birchbell")
    await g.press(await g.press(copy, "Delete"), "Cancel")
    copy = await g.cmd("sheet", sheet=g.db.execute("SELECT max(character_id) FROM characters").fetchone()[0])
    await g.press(await g.press(copy, "Delete"), "Confirm")
    sheets = await g.cmd("sheet")
    await g.press(sheets, f"#{number(g)} Elm")


async def critical(g):
    """Restart between critical failure and Panic, try a stranger first and press twice."""
    await enter(g)
    post = await g.cmd("test", subject="Glee", disadvantage=True, feed=[41, 55])
    await g.cmd("panic")
    await g.press(post, "Panic required", who="peer")
    await g.restart(post, "Panic required", feed=[3])
    await g.dead(post, "Panic required", "hero", True, feed=[2])
    section = await g.press(await g.cmd("sheet", sheet=number(g)), "Conditions")
    await g.press(await g.option(section, g.r.MENU, 0), "Remove")
    assert not g.db.execute("SELECT 1 FROM mosh_conditions").fetchone()


async def overflow(g):
    """A second failure at the cap has a required choice."""
    await enter(g)
    await g.cmd("test", subject="Lilt", feed=[42])
    post = await g.cmd("test", subject="Glee", feed=[52])
    await g.press(post, "Choose loss · 1", who="peer")
    private = await history(g)
    choices = await g.press(private, "Choose loss · 1")
    await g.press(choices, "Hush −1", who="peer")
    await g.press(choices, "Hush −1")
    await g.dead(choices, "Hush −1", "hero", True)
    await g.dead(private, "Choose loss · 1", "hero", True)
    await g.cmd("sheet", sheet=number(g))
    saved = await history(g)
    await g.press(saved, "Undo Stress", who="peer")
    await g.press(saved, "Undo Stress")
    await g.dead(saved, "Undo Stress", "hero", True)
    await g.cmd("sheet", sheet=number(g))
    assert g.db.execute("SELECT score FROM mosh_scores WHERE code='hush'").fetchone()[0] == 29


async def history(g):
    return await g.cmd("rolls", roll=g.db.execute("SELECT max(test_id) FROM tests").fetchone()[0])


async def recovery(g):
    """Failure Stress, undo, two successes, the floor, and Rest failure."""
    await enter(g)
    post = await g.cmd("test", subject="Glee", feed=[36])
    await g.press(post, "Undo Stress")
    await g.cmd("rest", advantage=True, feed=[12, 19])
    await g.cmd("rest", disadvantage=True, feed=[24, 29])
    await g.cmd("sheet", sheet=number(g))


async def extra(g, *faces):
    post = await g.cmd("panic", feed=[4])
    for face in faces:
        post = await g.press(post, "Extra draw", feed=[face])
    return post


async def panic(g):
    """Standalone Panic above Stress, equality, extra draws, a timer, a crew reminder and a loss."""
    await enter(g)
    await g.cmd("panic", advantage=True, feed=[1, 6])
    post = await extra(g, 1, 5)
    await g.press(post, "Relief", feed=[4, 1, 2, 3])
    await g.cmd("panic", feed=[2, 2])
    await g.cmd("panic", feed=[2, 2])
    await g.cmd("panic", feed=[6, 6])
    pair = await g.cmd("panic", advantage=True, feed=[1])
    await g.restart(pair, "Relief [+]", feed=[3, 4, 1, 1])
    await g.cmd("sheet", sheet=number(g))


async def order(g):
    """Both gains fit before the parent changes the floor. No loss is due."""
    await enter(g, "4", "4")
    await extra(g, 2, 2)
    assert tuple(g.db.execute("SELECT stress, minimum FROM mosh_sheets").fetchone()) == (6, 5)
    await g.cmd("rest", feed=[12, 13])
    await g.cmd("sheet", sheet=number(g))


async def relief(g):
    """A standing penalty can affect relief independently. The die choice survives a restart."""
    await enter(g, "6")
    post = await g.cmd("panic", disadvantage=True, feed=[1, 1])
    await g.restart(post, "Relief [−]", feed=[4, 2, 2, 3])
    assert g.db.execute("SELECT stress FROM mosh_sheets").fetchone()[0] == 4
    await g.cmd("sheet", sheet=number(g))


async def earlier(g):
    """Relief cannot erase an earlier overflow."""
    await enter(g, "6")
    post = await extra(g, 2, 1)
    post = await g.press(post, "Relief", feed=[2, 2, 3])
    await g.press(await g.press(post, "Choose loss · 1"), "Hush −1")
    await g.cmd("sheet", sheet=number(g))


async def modifiers(g):
    """A specific fixed bonus needs attribution. A saved condition turns Rest into a failure."""
    await enter(g)
    await g.cmd("rest", bonus=4)
    for reason in ("[chime](https://example.org)", "@everyone <@123>", "chime) · < 99"):
        await g.cmd("test", subject="Lilt", bonus=4, reason=reason)
    await g.cmd("rest", bonus=4, reason="  Copper chime  ", feed=[31])
    await g.cmd("panic", feed=[3])
    await g.cmd("panic", feed=[3])
    post = await g.cmd("rest", feed=[22])
    assert shown(g).count("because of Bell fog") == 1
    await g.press(post, "Panic required", feed=[2])
    await g.cmd("rest", feed=[12, 14])
    await g.cmd("sheet", sheet=number(g))


async def controls(g):
    """Ordinary public and private Panic controls and an old choice after selection."""
    await enter(g, "3")
    post = await g.cmd("test", subject="Lilt", feed=[55])
    await g.press(post, "Panic Check [+]", feed=[2, 6])
    post = await g.cmd("test", subject="Glee", feed=[44])
    pair = await g.press(post, "Panic Check [−]", feed=[1, 3])
    await g.press(pair, "1 · Rainbows", who="peer")
    await g.press(pair, "3 · Bell fog", who="peer")
    await g.press(pair, "3 · Bell fog")
    await g.dead(pair, "3 · Bell fog", "hero", True)
    await g.cmd("rest", feed=[99])
    await g.press(await history(g), "Panic Check [+]", feed=[2, 2])
    await g.press(await g.press(await history(g), "Choose loss · 1"), "Glint −1")
    await g.cmd("sheet", sheet=number(g))


async def private_panic(g):
    await enter(g)
    await g.cmd("test", subject="Glee", feed=[55])
    await g.press(await history(g), "Panic required", feed=[3])
    await g.cmd("panic", advantage=True, feed=[1, 2])
    pair = await history(g)
    await g.press(pair, "1 · Rainbows", feed=[])
    await g.dead(pair, "2 · Ripple", "hero", True)
    await g.press(await history(g), "Relief", feed=[3, 2, 1])


async def skills(g):
    """Search, bind a missing bonus, then remove the condition and finally the skill."""
    page = await enter(g, "6")
    picker = await g.press(await g.press(page, "Skills"), "Choose skill")
    filtered = await g.fill(await g.press(picker, "Search"), "Cloud")
    await g.press(await g.option(filtered, g.r.MENU), "Take")
    await g.cmd("panic", feed=[6])
    await g.cmd("test", subject="Lilt", skill="cloud_pleating")

    async def select(section):
        listing = await g.press(await g.cmd("sheet", sheet=number(g)), section)
        return await g.option(listing, g.r.MENU)

    await g.press(await select("Skills"), "Suspend bonus")
    await g.cmd("test", subject="Lilt", skill="cloud_pleating", feed=[21])
    await g.press(await select("Conditions"), "Remove")
    await g.cmd("test", subject="Lilt", skill="cloud_pleating", feed=[47])
    await g.press(await select("Skills"), "Remove")
    assert not g.db.execute("SELECT 1 FROM mosh_skills").fetchone()
    notes = await g.press(await g.cmd("sheet", sheet=number(g)), "Conditions")
    await g.fill(await g.press(notes, "Add reminder"), "Check the lantern at dusk.")
    assert any("lantern at dusk" in str(tuple(row)) for row in g.db.execute("SELECT * FROM mosh_conditions"))
    await g.cmd("sheet", sheet=number(g))


async def both(g):
    """Overflow must be settled before required Panic. A second overflow can follow it."""
    await enter(g)
    await g.cmd("test", subject="Glint", feed=[100])
    await g.cmd("test", subject="Glint", feed=[45])
    post = await g.cmd("rest", feed=[99])
    choices = await g.restart(post, "Choose loss · 1")
    await g.press(choices, "Lilt −1")
    post = await g.cmd("rolls", roll=g.db.execute("SELECT max(test_id) FROM tests").fetchone()[0])
    post = await g.press(post, "Panic Check [−]", feed=[1, 2])
    post = await g.press(post, "2 · Ripple")
    await g.press(await g.press(post, "Choose loss · 1"), "Glee −1")
    await g.cmd("sheet", sheet=number(g))


async def startup(g):
    """Reject malformed installed data, then open help on the valid fixture."""
    g.game.check_invalid(g.r)
    g.setup.append(["invalid_content"])
    await g.option(await g.cmd("help"), g.r.MENU)


def shown(g):
    return "\n".join(e.get("description") or "" for m in g.line["messages"] for e in m.get("embeds", ()))


async def scope(g):
    """A broad penalty before relief, then the opposite order on a new sheet in scope_later."""
    await enter(g, "6")
    post = await extra(g, 5, 1)
    text = shown(g)
    assert text.index("every roll") < text.index("Relief pending")
    await g.restart(post, "Relief [−]", feed=[4, 2, 6, 2, 3])
    assert g.db.execute("SELECT stress FROM mosh_sheets").fetchone()[0] == 4


async def scope_later(g):
    await enter(g, "6")
    post = await extra(g, 1, 5)
    text = shown(g)
    assert text.index("Relief pending") < text.index("every roll")
    await g.press(post, "Relief", feed=[4, 2, 3, 6])


async def timers(g):
    """One crew charge, two unrelated tests, then a sign imposed by a condition."""
    await enter(g, "6")
    await g.cmd("panic", feed=[5, 6])
    assert shown(g).count("each other singer") == 1
    for _ in range(2):
        await g.cmd("test", subject="Lilt", feed=[7])
        assert "every roll" in shown(g) and "each other singer" not in shown(g)
    await g.cmd("panic", feed=[5, 5, 2])
    assert "Duration dice · 2" in shown(g) and "Decide separately" in shown(g)


async def marked(g):
    await enter(g, "6")
    await g.cmd("panic", disadvantage=True, feed=[5, 5, 2])
    assert "Duration dice · 2" in shown(g) and "Decide separately" in shown(g)
    post = await g.cmd("panic", feed=[4, 3])
    post = await g.press(post, "4 · Twin peaks")
    pair = await g.restart(post, "Extra draw [+]", feed=[2, 3])
    await g.press(pair, "2 · Ripple", who="peer")
    post = await g.press(pair, "2 · Ripple")
    assert scalar(g, "SELECT stress FROM mosh_sheets") == 6
    await g.press(post, "Extra draw [−]", feed=[3, 3])
    assert "Draw order · 4 → 2 → 3" in shown(g)


async def cutoff(g):
    """Same tallies, different places for the last two draws."""
    await enter(g, "4", "4")
    for faces, order in (([4, 3, 4, 3, 4], "DDFFF"), ([4, 4, 3, 4, 3], "DFFDF")):
        await extra(g, *faces[1:])
        steps = shown(g).split("draws left) · ")[1].splitlines()[0].split(" → ")
        assert "".join("D" if s.startswith("Draw") else "F" for s in steps) == order


async def duplicate(g):
    page = await enter(g, "6")
    picker = await g.press(await g.press(page, "Skills"), "Choose skill")
    await g.press(await g.option(picker, g.r.MENU), "Take")
    for instance in (1, 2):
        await g.cmd("panic", feed=[6])
        if instance == 2:
            assert "ask the Warden" in shown(g)
            await g.cmd("test", subject="Lilt", skill="cloud_pleating", feed=[21])
            assert "Cloud Pleating 0" in shown(g)
        listing = await g.press(await g.cmd("sheet", sheet=number(g)), "Skills")
        await g.press(await g.option(listing, g.r.MENU), "Suspend bonus")
    await g.cmd("test", subject="Lilt", skill="cloud_pleating", feed=[21])
    assert shown(g).count("because of Lost shoes") == 1
    assert g.db.execute("SELECT count(*) FROM mosh_conditions WHERE code='mute:cloud_pleating'").fetchone()[0] == 2


async def underlying(g):
    await enter(g, career="Lantern Tender", saves=("20", "35"))
    await g.cmd("rest", feed=[31])
    assert "Glee class response" in shown(g)
    page = await g.cmd("sheet", sheet=number(g))
    await g.fill(await g.press(await g.press(page, "Edit"), "Saves"), "36", "27")
    await g.cmd("rest", feed=[17])
    assert "nearby Hush response" in shown(g)


async def two_reliefs(g):
    await enter(g, "6")
    post = await extra(g, 1, 1)
    post = await g.press(post, "Relief [−]", feed=[4, 2])
    assert "kept 2" in shown(g) and "relief 2 of 2" in shown(g)
    assert g.db.execute("SELECT stress FROM mosh_sheets").fetchone()[0] == 6
    await g.restart(post, "Relief", feed=[1, 2, 3, 3, 2])
    assert g.db.execute("SELECT stress FROM mosh_sheets").fetchone()[0] == 3


def register(add):
    for case in (entry, critical, overflow, recovery, panic, both, startup, order, relief, earlier, modifiers,
                 controls, private_panic, skills, scope, scope_later, timers, marked, cutoff, duplicate, underlying,
                 two_reliefs, roster, signed, concealed, summons, crew, cascade, departed, permissions, required_skill, withdrawals,
                 places, repeated_holder, session_links, firing, equipment, impact, trauma, signed_hits,
                 protection, readiness, interruptions, costs, overlapping, limits, paired):
        add(case.__name__, case)


WARDEN = "third"


def person(g, who="hero"):
    return SimpleNamespace(id=g.uid(who), bot=False)


def scalar(g, query):
    return g.db.execute(query).fetchone()[0]


async def cast(g, *, mate=False, career="Pond Singer", stress="4", other="2"):
    await enter(g, career=career, stress=stress)
    n = number(g)
    await g.cmd("campaign create", name="Tin Harbor", who=WARDEN)
    await g.cmd("warden invite", player=person(g), who=WARDEN)
    await g.cmd("campaign join", sheet=str(n))
    assert scalar(g, "SELECT count(*) FROM campaign_cast WHERE status='active'") == 1
    if mate:
        await enter(g, who="peer", name="Ash", stress=other, career="Rain Caller")
        await g.cmd("warden invite", player=person(g, "peer"), who=WARDEN)
        await g.cmd("campaign join", sheet=str(n+1), who="peer")
        assert scalar(g, "SELECT count(*) FROM campaign_cast WHERE status='active'") == 2
    return n


async def roster(g):
    await enter(g)
    n = number(g)
    await g.cmd("campaign create", name="Tin Harbor", who=WARDEN)
    await g.cmd("campaign join", sheet=str(n))
    await g.cmd("warden panel", who="peer")
    await g.cmd("warden assistant", player=person(g, "peer"), enabled=True, who=WARDEN)
    panel = await g.cmd("warden panel", who=WARDEN)
    panel = await g.restart(panel, g.r.MENU, who=WARDEN, value=str(g.uid("hero")))
    review = await g.option(panel, g.r.MENU, who=WARDEN)
    await g.press(review, "Approve", who="peer")
    assert not scalar(g, "SELECT count(*) FROM campaign_cast")
    fresh = await g.restart(review, "Approve", who=WARDEN)
    await g.press(fresh, "Approve", who=WARDEN)
    await g.cmd("campaign info")
    await g.cmd("warden sheet", sheet=n, who="peer")
    assert "Night watch" not in str(g.line["messages"])
    await g.cmd("warden end", who="peer")
    await g.restart(await g.cmd("campaign leave"), "Confirm")
    await g.cmd("campaign join", sheet=str(n))
    card = await g.cmd("warden panel", player=person(g), who="peer")
    deny = await g.press(card, "Deny", who="peer")
    resume = await g.restart(deny, "Confirm", who="peer")
    deny = await g.restart(resume, "Resume", who="peer")
    await g.press(deny, "Confirm", who="peer")
    await g.cmd("warden channel", link=False, who=WARDEN)
    await g.cmd("warden channel", who=WARDEN)
    await g.cmd("warden assistant", player=person(g, "peer"), enabled=False, who=WARDEN)
    await g.restart(await g.cmd("warden end", who=WARDEN), "Confirm", who=WARDEN)
    assert scalar(g, "SELECT status FROM campaign_records") == "archived"


async def signed(g):
    n = await cast(g)
    for field, amount in (("stress", 1), ("stress", -3), ("minimum", 1), ("health", -2),
                          ("max_health", 2), ("wounds", 1), ("max_wounds", -1), ("Glee", 5)):
        preview = await g.cmd("warden adjust", who=WARDEN, sheet=n, field=field, amount=amount)
        if field == "health":
            await g.restart(preview, "Confirm", who=WARDEN)
        else:
            await g.press(preview, "Confirm", who=WARDEN)
    assert tuple(g.db.execute("SELECT stress,minimum,health,max_health,wounds,max_wounds FROM mosh_sheets").fetchone()) == (3,3,9,16,1,2)
    await g.restart(await g.cmd("warden condition", sheet=n, note="Blue glow", who=WARDEN), "Confirm", who=WARDEN)
    await g.cmd("warden sheet", sheet=n, who=WARDEN)
    k = scalar(g, "SELECT condition_id FROM mosh_conditions")
    await g.restart(await g.cmd("warden condition", sheet=n, remove=k, who=WARDEN), "Confirm", who=WARDEN)
    await g.press(await g.cmd("sheet", sheet=n), "Warden changes")
    assert not scalar(g, "SELECT count(*) FROM mosh_conditions")


async def concealed(g):
    n = await cast(g)
    await g.cmd("warden test", sheet=n, subject="Glee", who="peer")
    await g.cmd("warden assistant", player=person(g, "peer"), enabled=True, who=WARDEN)
    secret = await g.cmd("warden test", sheet=n, subject="Glee", who="peer", feed=[55])
    test = scalar(g, "SELECT test_id FROM tests")
    assert scalar(g, "SELECT stress FROM mosh_sheets") == 4
    assert not any(not m["private"] and "55" in str(m["embeds"]) for m in g.line["messages"])
    await g.cmd("rolls", roll=test)
    assert "55" not in shown(g)
    await g.cmd("sheet", sheet=n)
    await g.cmd("warden assistant", player=person(g, "peer"), enabled=False, who=WARDEN)
    await g.press(secret, "Reveal", who="peer")
    await g.cmd("rolls", who=WARDEN)
    copy = await g.cmd("rolls", roll=test, who=WARDEN)
    await g.restart(copy, "Reveal", who=WARDEN)
    await g.cmd("rolls", roll=test)
    assert "55" in shown(g)
    await g.cmd("sheet", sheet=n)
    assert "/rolls roll:" in str(g.line["messages"])
    await g.cmd("test", subject="Hush", feed=[13])
    await g.cmd("rolls", who=WARDEN)


async def summons(g):
    n = await cast(g, career="Wind Dancer")
    await g.restart(await g.cmd("warden session", who=WARDEN), "Confirm", who=WARDEN)
    post = await g.press(await g.cmd("warden panic", sheet=n, who=WARDEN), "Confirm", who=WARDEN)
    await g.press(post, "Panic Check required", who="peer")
    await g.cmd("warden waiting", who=WARDEN)
    assert "Elm" in str(g.line["messages"])
    await g.cmd("test", subject="Glee")
    await g.cmd("campaign required")
    await g.restart(post, "Class [+]", feed=[1,6])
    await g.cmd("warden waiting", who=WARDEN)
    assert "Elm" not in str(g.line["messages"])
    await g.cmd("panic", session_edge=True)
    assert scalar(g, "SELECT count(*) FROM tests") == 1
    await g.press(await g.cmd("warden session", who=WARDEN), "Confirm", who=WARDEN)
    await g.cmd("panic", session_edge=True, feed=[2,6])
    assert scalar(g, "SELECT count(*) FROM events WHERE kind='session_edge'") == 2


async def crew(g):
    n = await cast(g, mate=True)
    post = await g.cmd("panic", feed=[2])
    assert (await history(g)).get("2 · I am Close")[2].disabled
    await g.press(post, "2 · I am Close", who=74123)
    await g.press(post, "2 · I am Close")
    await g.restart(post, "2 · I am Close", who="peer")
    await g.dead(post, "2 · I am Close", "peer", True)
    assert scalar(g, "SELECT stress FROM mosh_sheets ORDER BY character_id DESC") == 3
    pick = await g.dead(post, "1 · I am Close", WARDEN, True)
    preview = await g.restart(pick, f"#{n+1} Ash", who=WARDEN)
    called = await g.restart(preview, "Confirm", who=WARDEN)
    await g.press(called, "Glee required", who=WARDEN)
    form = await g.restart(called, "Glee [−]", who="peer")
    await g.fill(form, "", "", "", who="peer", feed=[10,51])
    assert scalar(g, "SELECT stress FROM mosh_sheets ORDER BY character_id DESC") == 4
    assert scalar(g, "SELECT count(*) FROM mosh_offers WHERE status='taken'") == 2
    roll = scalar(g, "SELECT max(test_id) FROM tests")
    await g.press(await g.cmd("rolls", roll=roll, who="peer"), "Undo Stress", who="peer")
    assert "verdict still stands" in shown(g)
    await g.cmd("rolls", who="peer")
    await g.cmd("sheet", sheet=n+1, who="peer")


async def cascade(g):
    await cast(g, mate=True, career="Lantern Tender", stress="2", other="5")
    post = await g.cmd("test", subject="Glee", feed=[51])
    menu = await g.press(post, "1 · I am Close", who="peer")
    await g.restart(menu, "Hush −1", who="peer")
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='hush' ORDER BY character_id DESC") == 28
    await g.cmd("panic", feed=[1,2])
    await g.press(await history(g), "Relief", feed=[2,1,1])
    post = await g.cmd("test", subject="Hush", who="peer", feed=[45])
    await g.press(post, "1 · I am Close")
    assert scalar(g, "SELECT stress FROM mosh_sheets ORDER BY character_id") == 4
    loss = await g.press(post, "Choose loss · 1", who="peer")
    await g.press(loss, "Hush −1", who="peer")
    await g.press(await g.cmd("warden adjust", sheet=number(g)+1, field="stress", amount=-2, who=WARDEN),
                  "Confirm", who=WARDEN)
    rest = await g.cmd("rest", who="peer", feed=[45])
    await g.press(rest, "1 · I am Close")
    assert scalar(g, "SELECT stress FROM mosh_sheets ORDER BY character_id") == 6


async def departed(g):
    n = await cast(g, mate=True, stress="5")
    post = await g.cmd("panic", feed=[5,1])
    await g.press(post, "2 · Take crew effect", who="peer")
    assert scalar(g, "SELECT stress FROM mosh_sheets ORDER BY character_id DESC") == 3
    call = await g.press(await g.cmd("warden panic", sheet=n+1, who=WARDEN), "Confirm", who=WARDEN)
    removal = await g.cmd("warden remove", player=person(g, "peer"), who=WARDEN)
    await g.restart(removal, "Confirm", who=WARDEN)
    await g.dead(call, "Panic Check required", "peer", True)
    await g.dead(post, "1 · I am Close", "peer", True)
    assert not scalar(g, "SELECT count(*) FROM question_records WHERE kind='crew_check' AND status='open'")
    await g.cmd("warden invite", player=person(g, "peer"), who=WARDEN)
    await g.cmd("campaign join", sheet=str(n+1), who="peer")
    await g.dead(post, "1 · I am Close", "peer", True)
    assert not scalar(g, "SELECT count(*) FROM question_records WHERE kind='crew_check' AND status='open'")
    offer = await g.cmd("panic", feed=[2,2])
    await g.restart(await g.cmd("warden end", who=WARDEN), "Confirm", who=WARDEN)
    await g.dead(offer, "2 · I am Close", "peer", True)
    assert scalar(g, "SELECT stress FROM mosh_sheets ORDER BY character_id DESC") == 3
    assert not scalar(g, "SELECT count(*) FROM mosh_offers WHERE status='open'")


async def permissions(g):
    n = await cast(g, career="Wind Dancer", stress="5")
    await g.press(await g.cmd("help", who=WARDEN), g.r.MENU, who=WARDEN, value="warden")
    await g.press(await g.cmd("help"), g.r.MENU, value="campaign")
    await g.cmd("warden rename", name="Blue Harbor", who=WARDEN)
    home = g.ch
    g.at(939)
    await g.cmd("campaign create", name="Firefly", who="peer")
    await g.cmd("warden adjust", who="peer", sheet=n, field="stress", amount=-1)
    g.at(home)
    await g.cmd("warden test", who="peer", sheet=n, subject="Hush")
    assert not scalar(g, "SELECT count(*) FROM tests")
    await g.cmd("warden assistant", player=person(g, "peer"), enabled=True, who=WARDEN)
    approval = await g.cmd("warden adjust", who="peer", sheet=n, field="stress", amount=-1)
    await g.cmd("warden assistant", player=person(g, "peer"), enabled=False, who=WARDEN)
    await g.restart(approval, "Confirm", who="peer")
    assert scalar(g, "SELECT stress FROM mosh_sheets") == 5
    g.at(943)
    await g.cmd("warden panic", who=WARDEN, sheet=n)
    await g.cmd("warden adjust", who=WARDEN, sheet=n, field="stress", amount=2)
    preview = await g.cmd("warden adjust", who=WARDEN, sheet=n, field="stress", amount=2, loss="glee")
    await g.press(preview, "Confirm", who=WARDEN)
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='glee'") == 35
    g.at(home)
    await g.press(await g.cmd("warden adjust", sheet=n, field="stress", amount=-3, who=WARDEN),
                  "Confirm", who=WARDEN)
    await g.press(await g.cmd("warden session", who=WARDEN), "Confirm", who=WARDEN)
    critical = await g.cmd("test", subject="Hush", feed=[55])
    await g.restart(critical, "Class [+]", feed=[1,6])
    assert scalar(g, "SELECT count(*) FROM events WHERE kind='session_edge'") == 1


async def required_skill(g):
    """The same 33 must beat 30 with a learned +10 on an open or requested Save."""
    n = await cast(g, mate=True, other="5")
    await g.press(await g.cmd("warden adjust", sheet=n+1, field="Glee", amount=-6, who=WARDEN),
                  "Confirm", who=WARDEN)
    page = await g.cmd("sheet", sheet=n+1, who="peer")
    skills = await g.press(page, "Skills", who="peer")
    choices = await g.press(skills, "Choose skill", who="peer")
    await g.press(await g.option(choices, g.r.MENU, 2, who="peer"), "Take", who="peer")
    assert await g.autocomplete("warden test", "skill", "Tea", sheet=n+1, who=WARDEN)
    assert not await g.autocomplete("warden test", "skill", "Tea", sheet=n+1)
    await g.cmd("test", subject="Glee", skill="tea_dowsing", who="peer", feed=[33])
    assert "Critical success" in shown(g) and "< 40" in shown(g)
    post = await g.cmd("panic", feed=[1])
    await g.press(await history(g), "Relief", feed=[2,1,1])
    assert scalar(g, "SELECT count(*) FROM mosh_conditions WHERE code='echo:1'") == 1
    called = await g.press(post, "1 · I am Close", who="peer")
    form = await g.press(called, "Glee required", who="peer")
    await g.fill(form, "Unknown", "", "", who="peer")
    assert scalar(g, "SELECT count(*) FROM question_records WHERE kind='crew_check' AND status='open'") == 1
    prompt = await g.cmd("campaign required", who="peer")
    assert "Tea Dowsing" in str(g.line["messages"])
    form = await g.restart(prompt, "Glee required", who="peer")
    await g.fill(form, "Tea Dowsing", "", "", who="peer", feed=[33])
    assert "Critical success" in shown(g) and "< 40" in shown(g)
    assert scalar(g, "SELECT stress FROM mosh_sheets ORDER BY character_id DESC") == 5
    assert not scalar(g, "SELECT count(*) FROM mosh_offers WHERE condition_id IS NOT NULL")
    assert "Panic required" not in str(g.line["messages"])
    await g.cmd("test", subject="Lilt", who="peer", feed=[13])
    assert "Success" in shown(g)
    post = await g.cmd("panic", feed=[2])
    pick = await g.press(post, "1 · I am Close", who=WARDEN)
    confirm = await g.press(pick, f"#{n+1} Ash", who=WARDEN)
    called = await g.press(confirm, "Confirm", who=WARDEN)
    form = await g.press(called, "Glee required", who="peer")
    await g.fill(form, "tea_dowsing", "2", "Silver kite", who="peer", feed=[33])
    assert "Critical success" in shown(g) and "< 42" in shown(g) and "Silver kite" in shown(g)


async def withdrawals(g):
    n = await cast(g, mate=True)
    offer = await g.cmd("panic", feed=[2])
    called = await g.press(offer, "1 · I am Close", who="peer")
    form = await g.press(called, "Glee required", who="peer")
    first = scalar(g, "SELECT question_id FROM question_records WHERE kind='crew_check'")
    panic = await g.press(await g.cmd("warden panic", sheet=n+1, who=WARDEN), "Confirm", who=WARDEN)
    last = scalar(g, "SELECT max(question_id) FROM question_records WHERE kind='crew_check'")
    await g.cmd("warden waiting", who=WARDEN)
    await g.cmd("warden withdraw", call=first, who="peer")
    await g.restart(await g.cmd("warden withdraw", call=first, who=WARDEN), "Confirm", who=WARDEN)
    await g.fill(form, "", "", "", who="peer")
    await g.cmd("warden waiting", who=WARDEN)
    assert "Panic Check" in str(g.line["messages"]) and "Glee" not in str(g.line["messages"])
    await g.cmd("test", subject="Hush", who="peer")
    await g.press(await g.cmd("warden withdraw", call=last, who=WARDEN), "Confirm", who=WARDEN)
    await g.dead(panic, "Panic Check required", "peer", True)
    assert scalar(g, "SELECT count(*) FROM question_records WHERE status='withdrawn' AND kind='crew_check'") == 2
    assert scalar(g, "SELECT count(*) FROM mosh_offers WHERE status='open'") == 1
    assert scalar(g, "SELECT stress FROM mosh_sheets ORDER BY character_id DESC") == 2
    await g.cmd("test", subject="Hush", who="peer", feed=[13])
    assert "Success" in shown(g)
    sheet = await g.cmd("sheet", sheet=n+1, who="peer")
    await g.press(sheet, "Your crew actions", who="peer")
    await g.press(await g.cmd("sheet", sheet=n+1, who="peer"), "Warden changes", who="peer")
    assert "withdrawn" in shown(g)


async def places(g):
    n = await cast(g)
    await g.cmd("warden channel", target=g.channel(930, "forum"), who=WARDEN)
    g.at(939)
    assert not await g.autocomplete("warden panic", "sheet", who=WARDEN)
    assert not await g.autocomplete("warden test", "sheet", who=WARDEN)
    assert await g.autocomplete("warden adjust", "sheet", who=WARDEN)
    await g.cmd("campaign create", name="Firefly", who=WARDEN)
    g.at(940)
    await g.cmd("warden panic", sheet=n, who=WARDEN)
    assert "linked" in str(g.line["messages"])
    g.at(931, "public_thread", 930)
    for command in ("adjust", "panic", "test"):
        assert await g.autocomplete("warden " + command, "sheet", "Elm", who=WARDEN)
    page = await g.cmd("sheet", sheet=n)
    await g.fill(await g.press(await g.press(page, "Conditions"), "Add reminder"), "Private sunset")
    for text in ("Blue glow", "Green fog"):
        await g.press(await g.cmd("warden condition", sheet=n, note=text, who=WARDEN), "Confirm", who=WARDEN)
    await g.press(await g.cmd("warden sheet", sheet=n, who=WARDEN), "Conditions", who=WARDEN)
    assert "Private sunset" not in str(g.line["messages"])
    k = scalar(g, "SELECT condition_id FROM mosh_conditions WHERE note='Green fog'")
    assert f"#{k} Green fog" in g.line["messages"][0]["content"]
    await g.press(await g.cmd("warden condition", sheet=n, remove=k, who=WARDEN), "Confirm", who=WARDEN)
    assert [row[0] for row in g.db.execute("SELECT note FROM mosh_conditions ORDER BY condition_id")] == [
        "Private sunset", "Blue glow"]


async def repeated_holder(g):
    await cast(g, mate=True, career="Lantern Tender")
    for _ in range(2):
        await g.cmd("panic", feed=[1])
        assert "Pond Singer" not in shown(g)
        await g.press(await history(g), "Relief", feed=[1,1,1])
    post = await g.cmd("test", subject="Hush", who="peer", feed=[45])
    await g.press(await g.cmd("warden condition", sheet=number(g), who=WARDEN,
                              remove=scalar(g, "SELECT min(condition_id) FROM mosh_conditions WHERE code='echo:1'")),
                  "Confirm", who=WARDEN)
    await g.restart(post, "1 · I am Close")
    assert scalar(g, "SELECT stress FROM mosh_sheets ORDER BY character_id") == 4
    post = await extra(g, 5, 1)
    assert "before later relief" in shown(g)
    await g.press(post, "Relief", feed=[2,1,1,1])


async def session_links(g):
    await cast(g, career="Wind Dancer")
    await g.press(await g.cmd("warden session", who=WARDEN), "Confirm", who=WARDEN)
    await g.cmd("test", subject="Hush", feed=[55])
    await g.cmd("warden channel", link=False, who=WARDEN)
    assert (await history(g)).get("Class [+]")[2].disabled
    await g.cmd("warden channel", who=WARDEN)
    assert not (await history(g)).get("Class [+]")[2].disabled
    await g.press(await g.cmd("campaign leave"), "Confirm")
    assert (await history(g)).get("Class [+]")[2].disabled
    await g.press(await g.cmd("warden end", who=WARDEN), "Confirm", who=WARDEN)
    assert (await history(g)).get("Class [+] and [−]")[2].disabled


async def panel(g, label="Weapons"):
    return await g.press(await g.cmd("sheet", sheet=number(g)), label)


async def take(g, index=0, armour=False):
    section = await panel(g, "Armour & Bleeding" if armour else "Weapons")
    cards = await g.press(section, "Choose armour" if armour else "Choose weapon")
    return await g.press(await g.option(cards, g.r.MENU, index), "Take")


async def firing(g):
    page = await enter(g)
    skills = await g.press(await g.press(page, "Skills"), "Choose skill")
    await g.press(await g.option(skills, g.r.MENU), "Take")
    await take(g)
    wid = scalar(g, "SELECT weapon_id FROM mosh_weapons")
    assert await g.autocomplete("attack", "weapon", sheet=number(g))
    assert not await g.autocomplete("attack", "weapon", who="peer", sheet=number(g))
    await g.autocomplete("attack", "distance")
    await g.autocomplete("attack", "cover")
    await g.cmd("attack", sheet=number(g), who="peer", weapon=wid, distance="Pond")
    await g.cmd("attack", weapon=wid, distance="Hill", skill="kite_bells")
    assert scalar(g, "SELECT shots FROM mosh_weapons") == 2
    await g.cmd("attack", weapon=wid, distance="Hill", cover="Trellis", skill="cloud_pleating",
                advantage=True, disadvantage=True, damage_plus=True, feed=[47, 3, 1])
    assert "1d4" in shown(g) and "**3**" in shown(g) and "instead of" in shown(g)
    post = await g.cmd("attack", weapon=wid, distance="Pond", feed=[55])
    assert scalar(g, "SELECT stress FROM mosh_sheets") == 6
    await g.restart(post, "Panic required", feed=[3])
    await g.cmd("attack", weapon=wid, distance="Pond")
    assert "Reload" in str(g.line["messages"])
    assert not scalar(g, "SELECT count(*) FROM contests")
    selected = await g.option(await panel(g), g.r.MENU)
    await g.press(selected, "Count by hand")
    await g.cmd("attack", weapon=wid, distance="Pond", feed=[12, 6, 1])
    assert "**8**" in shown(g)
    await g.press(await g.option(await panel(g), g.r.MENU), "Resume counting")
    assert scalar(g, "SELECT shots FROM mosh_weapons") == 0
    await g.press(await g.option(await panel(g), g.r.MENU), "Reload")
    selected = await g.option(await panel(g), g.r.MENU)
    assert selected.get("Reload")[2].disabled
    assert scalar(g, "SELECT shots FROM mosh_weapons") == 2
    await g.cmd("rolls", roll=scalar(g, "SELECT min(test_id) FROM tests"))
    assert "1/2 shots" in shown(g)


async def equipment(g):
    await enter(g)
    form = await g.press(await panel(g), "Type weapon")
    await g.fill(form, "Starlight", "Pond", "2d6 AA", "mist+", "7")
    selected = await g.option(await panel(g), g.r.MENU)
    await g.fill(await g.press(selected, "Edit"), "4")
    selected = await g.option(await panel(g), g.r.MENU)
    await g.fill(await g.press(selected, "Edit special"), "Silver sparks")
    wid = scalar(g, "SELECT weapon_id FROM mosh_weapons")
    await g.cmd("attack", weapon=wid, distance="Lap", damage_minus=True, feed=[11, 6, 1, 1, 4])
    assert "**5**" in shown(g) and "Silver sparks" in shown(g) and "Anti-armour" in shown(g)
    await take(g, 1)
    wid = scalar(g, "SELECT max(weapon_id) FROM mosh_weapons")
    await g.cmd("attack", weapon=wid, distance="Pond", feed=[5, 50])
    assert "Count by hand" in shown(g) and "default" in shown(g)
    assert scalar(g, "SELECT sum(shots) FROM mosh_weapons") == 6
    armour = await panel(g, "Armour & Bleeding")
    await g.fill(await g.press(armour, "Type armour"), "Bark", "7", "2", "Keep it dry")
    await g.cmd("sheet", sheet=number(g), name="Rye")
    assert scalar(g, "SELECT sum(ap) FROM mosh_defence") == 14
    assert scalar(g, "SELECT sum(shots) FROM mosh_weapons") == 12
    await g.press(await g.option(await panel(g), g.r.MENU), "Remove")
    assert scalar(g, "SELECT sum(shots) FROM mosh_weapons") == 9


async def hit(g, amount, *dice, kind="mist", **options):
    ask = await g.cmd("damage", amount=amount, kind=kind, **options)
    await g.press(ask, "Confirm", feed=list(dice))


async def impact(g):
    await enter(g)
    await take(g, armour=True)
    await g.autocomplete("damage", "kind")
    await hit(g, 4)
    assert scalar(g, "SELECT ap FROM mosh_defence") == 4
    await hit(g, 5)
    assert scalar(g, "SELECT ap FROM mosh_defence") == 0
    assert scalar(g, "SELECT health FROM mosh_sheets") == 11
    ask = await g.cmd("damage", kind="mist", amount=15)
    await g.press(ask, "Confirm", who="peer")
    assert scalar(g, "SELECT wounds FROM mosh_sheets") == 0
    await g.restart(ask, "Confirm", feed=[1])
    await g.dead(ask, "Confirm", "hero", True)
    assert tuple(g.db.execute("SELECT health,wounds FROM mosh_sheets").fetchone()) == (11, 1)
    await hit(g, 12, 3)
    assert scalar(g, "SELECT bleeding FROM mosh_defence") == 3
    ask = await g.press(await panel(g, "Armour & Bleeding"), "Bleed one round")
    await g.restart(ask, "Confirm")
    assert scalar(g, "SELECT health FROM mosh_sheets") == 11
    await hit(g, 12, 2)
    assert "Death Save" in str(g.line["messages"])
    await pay(g, "Effect", 4)
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='glint'") == 34
    assert scalar(g, "SELECT wounds FROM mosh_sheets") == 3


async def trauma(g):
    await enter(g)
    await hit(g, 20, 1, 2, kind="mist+")
    assert scalar(g, "SELECT bleeding FROM mosh_defence") == 0
    await g.cmd("damage", amount=1, kind="mist")
    page = await panel(g, "Armour & Bleeding")
    await g.press(page, "Keep row 1", who="peer")
    await g.restart(await g.press(page, "Keep row 1"), "Confirm")
    assert scalar(g, "SELECT bleeding FROM mosh_defence") == 2
    await hit(g, 3)
    page = await panel(g, "Armour & Bleeding")
    await g.press(await g.press(page, "Bleed · Mist"), "Confirm", feed=[10])
    assert scalar(g, "SELECT health FROM mosh_sheets") == 14
    page = await panel(g, "Armour & Bleeding")
    await g.fill(await g.press(page, "Set Bleeding"), "0")
    assert scalar(g, "SELECT bleeding FROM mosh_defence") == 0
    await hit(g, 31, 9)
    assert "Fatal" in str(g.line["messages"])
    assert "3 excess" in str(g.line["messages"])


async def signed_hits(g):
    n = await cast(g)

    async def sign(move, **values):
        preview = await g.cmd("warden gear", sheet=n, who=WARDEN, move=move, **values)
        await g.press(preview, "Confirm", who=WARDEN)

    await sign("take weapon", item="Dawn gong")
    wid = scalar(g, "SELECT weapon_id FROM mosh_weapons")
    await sign("resume", weapon=wid)
    await sign("counts", weapon=wid, count=1)
    await sign("reload", weapon=wid)
    await sign("wear armour", item="Willow hoop")
    await sign("points", ap=3)
    await g.cmd("warden damage", who="peer", sheet=n, amount=15, kind="mist")
    ask = await g.cmd("warden damage", who=WARDEN, sheet=n, amount=15, kind="mist-", aa=True)
    await g.restart(ask, "Confirm", who=WARDEN, feed=[2, 1])
    assert str(g.uid(WARDEN)) in str(g.line["messages"])
    await sign("keep", count=1)
    await sign("bleed", wound="mist")
    await sign("bleeding", count=0)
    assert tuple(g.db.execute("SELECT ap,dr,bleeding FROM mosh_defence").fetchone()) == (0, 1, 0)
    assert scalar(g, "SELECT health FROM mosh_sheets") == 9
    await g.cmd("warden sheet", who=WARDEN, sheet=n)
    await g.press(await g.cmd("sheet", sheet=n), "Warden changes")
    await g.cmd("warden assistant", player=person(g, "peer"), enabled=True, who=WARDEN)
    ask = await g.cmd("warden damage", who="peer", sheet=n, amount=5, kind="mist")
    await g.cmd("warden assistant", player=person(g, "peer"), enabled=False, who=WARDEN)
    await g.restart(ask, "Confirm", who="peer")
    assert scalar(g, "SELECT health FROM mosh_sheets") == 9


async def protection(g):
    await enter(g)
    await take(g, armour=True)
    await g.cmd("damage", amount=9, kind="mist", cover="Trellis")
    assert "breaks" in str(g.line["messages"])
    await hit(g, 9, cover="Trellis", breaks="cover")
    assert scalar(g, "SELECT health FROM mosh_sheets") == 9
    assert scalar(g, "SELECT ap FROM mosh_defence") == 4
    await hit(g, 1, aa=True)
    assert scalar(g, "SELECT ap FROM mosh_defence") == 0
    await hit(g, 17, kind="mist&chime", cover="Sunshade")
    assert scalar(g, "SELECT health FROM mosh_sheets") == 1
    ask = await g.cmd("damage", kind="mist&chime", direct=True)
    await g.restart(ask, "Confirm", feed=[1, 1])
    assert tuple(g.db.execute("SELECT health,wounds,minimum FROM mosh_sheets").fetchone()) == (1, 1, 3)


async def readiness(g):
    page = await enter(g, career="Rain Caller")
    await g.cmd("panic", feed=[2])
    assert "gained" not in shown(g)
    page = await g.cmd("sheet", sheet=number(g))
    skills = await g.press(await g.press(page, "Skills"), "Choose skill")
    await g.press(await g.option(skills, g.r.MENU, 1), "Take")
    await g.cmd("panic", feed=[2])
    assert "gained" in shown(g)
    await g.cmd("campaign create", who="peer", name="Dawn")
    await g.cmd("warden panic", sheet=number(g), who=WARDEN)
    assert "linked" in str(g.line["messages"])


async def interruptions(g):
    """Stale preview, a Wound payment, correction before confirm and a first-aid pause."""
    await enter(g)
    await g.press(await g.cmd("help"), g.r.MENU, value="fight")
    preview = await g.cmd("damage", amount=11, kind="mist")
    await take(g, armour=True)
    fresh = await g.restart(preview, "Confirm")
    assert scalar(g, "SELECT health FROM mosh_sheets") == 11
    await g.press(fresh, "Cancel")
    assert scalar(g, "SELECT ap FROM mosh_defence") == 4
    await hit(g, 16, 4)
    await pay(g, "Effect", 3)
    assert scalar(g, "SELECT stress FROM mosh_sheets") == 6
    panel_ = await panel(g, "Armour & Bleeding")
    await g.restart(await g.press(panel_, "Glee −2"), "Confirm")
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='glee'") == 34
    await take(g, 3)
    wid = scalar(g, "SELECT weapon_id FROM mosh_weapons")
    await g.cmd("attack", weapon=wid, distance="Lap", feed=[9])
    assert "rounding" in shown(g)
    await g.cmd("attack", weapon=wid, distance="Lap", feed=[52])
    await g.press(await history(g), "Undo Stress")
    assert "withdraw" not in shown(g)
    await g.press(await g.press(await panel(g, "Armour & Bleeding"), "Remove armour"), "Confirm")
    assert scalar(g, "SELECT dr FROM mosh_defence") == 0
    await take(g)
    wid = scalar(g, "SELECT max(weapon_id) FROM mosh_weapons")
    await g.cmd("attack", weapon=wid, distance="Pond", feed=[52])
    await g.press(await history(g), "Undo Stress")
    assert "shot spent" in shown(g)
    assert scalar(g, "SELECT shots FROM mosh_weapons ORDER BY weapon_id DESC") == 1


async def pay(g, label, *dice):
    preview = await g.press(await panel(g, "Armour & Bleeding"), label)
    await g.restart(preview, "Confirm", feed=list(dice))


async def costs(g):
    """One point below the cap. Equal Wound faces still require a separate sign on the cost."""
    await enter(g, "5")
    await hit(g, 11, 7, 7, kind="chime+")
    assert scalar(g, "SELECT stress FROM mosh_sheets") == 5
    await g.cmd("damage", amount=1, kind="mist")
    assert "Effect" in str(g.line["messages"])
    choice = await panel(g, "Armour & Bleeding")
    await g.press(choice, "Effect [+]", who="peer")
    await pay(g, "Effect [+]", 5, 1)
    assert scalar(g, "SELECT stress FROM mosh_sheets") == 6
    assert not scalar(g, "SELECT pending FROM mosh_defence")
    await hit(g, 14, 6, 6, kind="chime-")
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='glee'") == 36
    await pay(g, "Effect [+]", 8, 8, 1, 1)
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='glee'") == 34
    await hit(g, 1)
    assert scalar(g, "SELECT health FROM mosh_sheets") == 13


async def overlapping(g):
    n = await cast(g)
    player = await g.cmd("damage", amount=5, kind="mist")
    gm = await g.cmd("warden damage", sheet=n, who=WARDEN, amount=5, kind="mist")
    await g.press(player, "Confirm")
    fresh = await g.restart(gm, "Confirm", who=WARDEN)
    assert "already took a hit" in str(g.line["messages"])
    await g.press(fresh, "Cancel", who=WARDEN)
    assert scalar(g, "SELECT health FROM mosh_sheets") == 6
    player = await g.cmd("damage", amount=1, kind="mist")
    gm = await g.cmd("warden damage", sheet=n, who=WARDEN, amount=1, kind="mist")
    await g.press(gm, "Confirm", who=WARDEN)
    fresh = await g.press(player, "Confirm")
    assert "already took a hit" in str(g.line["messages"])
    await g.press(fresh, "Cancel")
    gm = await g.cmd("warden damage", sheet=n, who=WARDEN, amount=5, kind="chime")
    await g.press(gm, "Confirm", who=WARDEN, feed=[6])
    preview = await g.cmd("warden gear", sheet=n, move="effect_minus", who=WARDEN)
    await g.restart(preview, "Confirm", who=WARDEN, feed=[1, 1, 8, 8])
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='glee'") == 20
    assert str(g.uid(WARDEN)) in str(g.line["messages"])


async def limits(g):
    page = await enter(g)
    form = await g.press(await g.press(page, "Edit"), "Health and Wounds")
    await g.fill(form, "5", "15", "0", "2")
    await g.fill(await g.press(await panel(g, "Armour & Bleeding"), "Type armour"), "Spruce", "10", "3", "")
    await hit(g, 33, 1)
    assert "maximum Wounds" in str(g.line["messages"]) and "0 excess" in str(g.line["messages"])
    page = await panel(g, "Armour & Bleeding")
    assert page.get("Bleed one round")[2].disabled and "Health is zero" in str(g.line["messages"])
    await g.press(await g.cmd("damage", kind="mist", direct=True), "Confirm", feed=[10])
    assert "Death Save" in str(g.line["messages"])
    page = await g.cmd("sheet", sheet=number(g))
    form = await g.press(await g.press(page, "Edit"), "Health and Wounds")
    await g.fill(form, "14", "14", "3", "3")
    await g.press(await g.press(await panel(g, "Armour & Bleeding"), "Remove armour"), "Confirm")
    await hit(g, 2, kind="chime")
    assert "Death Save" not in str(g.line["messages"])
    await g.press(await g.press(await panel(g, "Armour & Bleeding"), "Bleed one round"), "Confirm")
    assert "Death Save" not in str(g.line["messages"])
    await hit(g, 10, 1)
    assert "Beyond maximum" in str(g.line["messages"])
    assert scalar(g, "SELECT wounds FROM mosh_sheets") == 4


async def paired(g):
    await enter(g)
    await hit(g, 11, 1, 2, 6, 7, kind="mist+&chime-")
    await g.cmd("sheet", sheet=number(g), name="Rye")
    assert not scalar(g, "SELECT pending FROM mosh_defence ORDER BY character_id DESC")
    await g.press(await g.press(await panel(g, "Armour & Bleeding"), "Keep row 1"), "Confirm")
    await g.press(await g.press(await panel(g, "Armour & Bleeding"), "Keep row 6"), "Confirm")
    await pay(g, "Effect", 2, 3)
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='glee' ORDER BY character_id") == 31
    await g.cmd("sheet", sheet=number(g), name="Pip")
    assert scalar(g, "SELECT sum(bleeding) FROM mosh_defence") == 2
    await g.press(await g.cmd("damage", sheet=number(g), kind="mist", amount=12), "Confirm")
    form = await g.press(await panel(g, "Armour & Bleeding"), "Bleed with sign")
    ask = await g.fill(form, "mist+")
    await g.press(ask, "Confirm", feed=[2, 2])
    await pay(g, "Effect [−]", 3, 5)
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='glint' ORDER BY character_id") == 33
