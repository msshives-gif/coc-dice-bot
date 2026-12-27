"""End-to-end cases for the typed sheet and the roll post."""


async def enter(g, stress="5", minimum="2", career="Pond Singer", saves=("36", "29")):
    """Enter the required values and finish the sheet."""
    page = await g.cmd("sheet", name="Elm")
    for label, values in (("Details", ("Elm", career, "Night watch")),
                          ("Stats", ("42", "38")), ("Saves", saves),
                          ("Health and Wounds", ("11", "14", "0", "3")), ("Stress", (stress, minimum))):
        editor = await g.press(page, "Edit")
        page = await g.fill(await g.press(editor, label), *values)
    page = await g.press(page, "Finish")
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


async def panic(g):
    """Standalone Panic above Stress, equality, extra draws, a timer, a crew reminder and a loss."""
    await enter(g)
    await g.cmd("panic", advantage=True, feed=[1, 6])
    post = await g.cmd("panic", feed=[4, 1, 5])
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
    await g.cmd("panic", feed=[4, 2, 2])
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
    post = await g.cmd("panic", feed=[4, 2, 1])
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
    post = await g.cmd("panic", feed=[4, 5, 1])
    text = shown(g)
    assert text.index("every roll") < text.index("Relief pending")
    await g.restart(post, "Relief [−]", feed=[4, 2, 6, 2, 3])
    assert g.db.execute("SELECT stress FROM mosh_sheets").fetchone()[0] == 4


async def scope_later(g):
    await enter(g, "6")
    post = await g.cmd("panic", feed=[4, 1, 5])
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
    await g.press(post, "4 · Twin peaks", feed=[2, 3])
    assert "Draw order · 4 → 2 → 3" in shown(g)


async def cutoff(g):
    """Same tallies, different places for the last two draws."""
    await enter(g, "4", "4")
    for faces, order in (([4, 3, 4, 3, 4], "DDFFF"), ([4, 4, 3, 4, 3], "DFFDF")):
        await g.cmd("panic", feed=faces)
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
    post = await g.cmd("panic", feed=[4, 1, 1])
    post = await g.press(post, "Relief [−]", feed=[4, 2])
    assert "kept 2" in shown(g) and "relief 2 of 2" in shown(g)
    assert g.db.execute("SELECT stress FROM mosh_sheets").fetchone()[0] == 6
    await g.restart(post, "Relief", feed=[1, 2, 3, 3, 2])
    assert g.db.execute("SELECT stress FROM mosh_sheets").fetchone()[0] == 3


def register(add):
    for case in (entry, critical, overflow, recovery, panic, both, startup, order, relief, earlier, modifiers,
                 controls, private_panic, skills, scope, scope_later, timers, marked, cutoff, duplicate, underlying,
                 two_reliefs):
        add(case.__name__, case)
