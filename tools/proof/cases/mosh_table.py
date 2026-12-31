"""End-to-end cases for the typed sheet and the roll post."""


import json
from pathlib import Path
from types import SimpleNamespace


async def enter(g, stress="5", minimum="2", career="Pond Singer", saves=("36", "29"), who="hero", name="Elm", page=None):
    """Enter the required values and finish the sheet."""
    if page is None:
        page = await g.cmd("sheet", name=name, who=who)
    for label, values in (("Details", (name, career, "Night watch")),
                          ("Stats and Saves", (f"Lilt: 42\nGlint: 38\nGlee: {saves[0]}\nHush: {saves[1]}",)),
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
    await g.fill(await g.press(await g.press(page, "Edit"), "Stats and Saves"), "Glee: 36\nHush: 27")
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
                 protection, readiness, interruptions, costs, overlapping, limits, paired, instant, rounds, daily, patients,
                 courses, stimulant, exposure, supply, separate_dice, one_hit, alternatives, one_course, direct_loss,
                 air_previews, partial_treatment, recovery_routes, reissued, revised_injury, sealed, solo_death,
                 last_choice, fatal, terminal, horrors, fragile, ceiling, carry, empty_crew, waiting, later, save_routes,
                 death_lists):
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
    await g.cmd("rolls", **g.shown(test))
    assert "55" not in shown(g)
    await g.cmd("sheet", sheet=n)
    await g.cmd("warden assistant", player=person(g, "peer"), enabled=False, who=WARDEN)
    await g.press(secret, "Reveal", who="peer")
    await g.cmd("rolls", who=WARDEN)
    copy = await g.cmd("rolls", **g.shown(test), who=WARDEN)
    await g.restart(copy, "Reveal", who=WARDEN)
    await g.cmd("rolls", **g.shown(test))
    assert "55" in shown(g)
    await g.cmd("sheet", sheet=n)
    assert "/rolls code:" in str(g.line["messages"])
    await g.cmd("test", subject="Hush", feed=[13])
    await g.cmd("rolls", who=WARDEN)


async def details(g, page, career, note="Night watch"):
    form = await g.press(await g.press(page, "Edit"), "Details")
    return await g.fill(form, "Elm", career, note)


async def reissued(g):
    """Only a change after Finish needs reconciliation. Open calls keep their original options."""
    page = await details(g, await g.cmd("sheet", name="Elm"), "Lantern Tender")
    await enter(g, page=page, career="Pond Singer")
    n = number(g)
    assert "Class changed." not in str(g.line["messages"])
    await g.cmd("sheet", sheet=n, name="Hazel")
    assert not scalar(g, "SELECT sum(class_changed) FROM mosh_origins")
    await g.cmd("campaign create", name="Tin Harbor", who=WARDEN)
    await g.cmd("warden invite", player=person(g), who=WARDEN)
    await g.cmd("campaign join", sheet=str(n))
    await g.press(await g.cmd("warden session", who=WARDEN), "Confirm", who=WARDEN)
    await g.press(await g.cmd("warden panic", sheet=n, who=WARDEN), "Confirm", who=WARDEN)
    await details(g, await g.cmd("sheet", sheet=n), "Wind Dancer")
    assert "Class changed." in str(g.line["messages"]) and "/warden withdraw" in str(g.line["messages"])
    await g.cmd("warden sheet", sheet=n, who=WARDEN)
    assert "/warden panic" in str(g.line["messages"])
    old = await g.cmd("campaign required")
    assert old.has("Panic Check required") and not old.has("Class [+]")
    await g.cmd("panic", sheet=n, session_edge=True)
    assert not g.line["dice"] and "/campaign required" in str(g.line["messages"])
    call = scalar(g, "SELECT question_id FROM question_records WHERE kind='crew_check'")
    await g.press(await g.cmd("warden withdraw", who=WARDEN, call=call), "Confirm", who=WARDEN)
    await g.press(await g.cmd("warden panic", sheet=n, who=WARDEN), "Confirm", who=WARDEN)
    fresh = await g.cmd("campaign required")
    assert fresh.has("Class [+] and [−]")
    await g.press(fresh, "Class [+]", feed=[1, 6])
    await g.cmd("sheet", sheet=n)
    assert "/warden session" in str(g.line["messages"])
    await g.press(await g.cmd("warden session", who=WARDEN), "Confirm", who=WARDEN)
    await g.cmd("sheet", sheet=n)
    assert "Class use ready" in str(g.line["messages"])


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


async def empty_crew(g):
    await cast(g)
    post = await g.cmd("panic", feed=[2])
    assert post.get("1 · I am Close")[2].disabled
    assert "No other crew member" in shown(g) and "pick a member" not in shown(g)
    await history(g)
    assert "No other crew member" in str(g.line["messages"])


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
    prompt = await g.press(await g.option(choices, g.r.MENU, 2, who="peer"), "Take", who="peer")
    assert "Cloud Pleating" in str(g.line["messages"])
    await g.press(prompt, "Confirm", who="peer")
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
    await hit(g, 33, 1, 10)
    assert tuple(g.db.execute("SELECT health,wounds FROM mosh_sheets").fetchone()) == (15, 2)
    assert "Death Save" in str(g.line["messages"])
    await panel(g, "Armour & Bleeding")
    await g.press(await g.cmd("damage", kind="mist", direct=True), "Confirm", feed=[10])
    assert "Beyond maximum" in str(g.line["messages"])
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


async def revised_injury(g):
    """Both payment receipts expire on edit. The current sheet still pays each cost once."""
    n = await cast(g, stress="6")
    ask = await g.cmd("warden damage", who=WARDEN, sheet=n, kind="mist+", direct=True)
    hit = await g.press(ask, "Confirm", who=WARDEN, feed=[10, 4])
    assert not hit.has("Effect")
    keep = await g.press(await panel(g, "Armour & Bleeding"), "Keep row 4")
    effect = await g.press(keep, "Confirm")
    assert effect.has("Effect")
    await details(g, await g.cmd("sheet", sheet=n), "Rain Caller")
    assert "/sheet → Armour & Bleeding" in str(g.line["messages"])
    await g.press(effect, "Effect")
    assert not g.line["dice"] and "Reopen the sheet" in str(g.line["messages"])
    ask = await g.press(await panel(g, "Armour & Bleeding"), "Effect")
    excess = await g.press(ask, "Confirm", feed=[4])
    assert excess.has("Lilt −4")
    await details(g, await g.cmd("sheet", sheet=n), "Rain Caller", "Morning watch")
    assert "/sheet → Armour & Bleeding" in str(g.line["messages"])
    await g.press(excess, "Lilt −4")
    assert "Reopen the sheet" in str(g.line["messages"])
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='lilt'") == 42
    await pay(g, "Lilt −4")
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='lilt'") == 38
    assert not scalar(g, "SELECT pending FROM mosh_defence")


async def instant(g):
    """The post has a fresh sign for each cost. A stale choice cannot pay a different one."""
    await enter(g, "2")
    ask = await g.cmd("damage", kind="mist", direct=True)
    post = await g.press(ask, "Confirm", feed=[4])
    await g.press(post, "Effect", feed=[1])
    ask = await g.cmd("damage", kind="mist", direct=True)
    post = await g.press(ask, "Confirm", feed=[2])
    await g.press(post, "Effect", feed=[3])
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='glint'") == 35
    ask = await g.cmd("damage", kind="mist&chime", direct=True)
    assert "before rolled Stress" in str(g.line["messages"])
    post = await g.press(ask, "Confirm", feed=[4, 6])
    old = await g.press(await panel(g, "Armour & Bleeding"), "Effect [+]")
    await g.press(post, "Effect", who="peer")
    next_cost = await g.restart(post, "Effect", feed=[2])
    await g.press(old, "Confirm")
    assert scalar(g, "SELECT stress FROM mosh_sheets") == 5
    await g.press(next_cost, "Effect [+]", feed=[4, 3, 1, 1])
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='glee'") == 34
    post = await extra(g)
    assert "Twin peaks" in shown(g) and "remaining: 2" in shown(g)
    post = await g.press(post, "Extra draw", feed=[2])
    assert "remaining: 1" in shown(g)
    await g.press(post, "Extra draw", feed=[1])
    await g.press(await history(g), "Relief", feed=[3, 1, 2])


async def rounds(g):
    n = await cast(g)
    await g.press(await g.cmd("damage", kind="mist", direct=True), "Confirm", feed=[1])
    first = await g.press(await panel(g, "Armour & Bleeding"), "Bleed one round")
    second = await g.cmd("warden gear", sheet=n, move="bleed", who=WARDEN)
    await g.press(second, "Confirm", who=WARDEN)
    fresh = await g.restart(first, "Confirm")
    assert "already took a hit" in str(g.line["messages"])
    await g.press(fresh, "Cancel")
    assert scalar(g, "SELECT health FROM mosh_sheets") == 9
    post = await g.press(await g.cmd("damage", kind="mist", direct=True), "Confirm", feed=[4])
    assert (await panel(g, "Armour & Bleeding")).get("Bleed one round")[2].disabled
    await g.press(post, "Effect", feed=[1], who=WARDEN)
    assert scalar(g, "SELECT stress FROM mosh_sheets") == 5
    offer = await g.cmd("treat", treatment="stitch")
    await g.press(offer, "Apply care")
    assert not scalar(g, "SELECT bleeding FROM mosh_defence")


async def daily(g):
    await enter(g)
    await g.press(await g.cmd("help"), g.r.MENU, value="care")
    await g.cmd("recover", feed=[60])
    assert scalar(g, "SELECT health FROM mosh_sheets") == 11
    post = await g.cmd("recover", advantage=True, feed=[68, 12])
    await g.press(post, "Restore Health", who="peer")
    await hit(g, 1)
    assert scalar(g, "SELECT health FROM mosh_sheets") == 10
    await g.restart(post, "Restore Health")
    assert scalar(g, "SELECT health FROM mosh_sheets") == 14
    await g.dead(post, "Restore Health", "hero", True)
    await history(g)
    assert "offer closed" in shown(g)


async def patients(g):
    n = await cast(g, mate=True)
    await enter(g, who=WARDEN, name="Outsider")
    await g.cmd("treat", treatment="reed", patient=n+2, injury="Wing")
    assert not scalar(g, "SELECT count(*) FROM mosh_care")
    card = await g.press(await panel(g, "Skills"), "Choose skill")
    await g.press(await g.option(card, g.r.MENU, 0), "Take")
    await g.cmd("treat", treatment="reed", patient=n+1, injury="Wing", subject="lilt", feed=[68])
    assert not scalar(g, "SELECT count(*) FROM mosh_care")
    offer = await g.cmd("treat", treatment="sap", target="glee", maximum=39, patient=n+1, subject="lilt",
                        skill="cloud_pleating", advantage=True, feed=[45, 66])
    await g.press(offer, "Apply care")
    risk = await g.restart(offer, "Apply care [+]", who="peer", feed=[1, 4])
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='glee' ORDER BY character_id LIMIT 1 OFFSET 1") == 39
    loss = await g.press(risk, "Side effect", who=WARDEN, feed=[1, 3])
    await g.press(loss, "Score loss [−]", who="peer", feed=[1, 4])
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='glint' ORDER BY character_id LIMIT 1 OFFSET 1") == 34
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='glint'") == 38
    await g.cmd("warden sheet", sheet=n+1, who=WARDEN)
    plan = await g.cmd("treat", treatment="reed", patient=n+1, injury="Wing")
    await g.restart(plan, "Apply care", who=WARDEN)
    assert str(g.uid(WARDEN)) in str(g.line["messages"])
    assert scalar(g, "SELECT count(*) FROM mosh_conditions") == 2


async def courses(g):
    n = await cast(g, mate=True)
    await g.press(await g.cmd("hazard", hazard="ice", who="peer"), "Record reminder", who="peer")
    key = scalar(g, "SELECT condition_id FROM mosh_conditions")
    assert await g.autocomplete("treat", "condition", patient=n+1)
    assert not await g.autocomplete("treat", "condition", patient=n+1, who=WARDEN)
    plan = await g.cmd("treat", treatment="pond", patient=n+1, condition=key)
    risk = await g.press(plan, "Apply care", who="peer")
    await g.press(risk, "Side effect [+]", who="peer", feed=[2, 90])
    assert "No side effect" in str(g.line["messages"])
    assert not scalar(g, "SELECT count(*) FROM mosh_conditions WHERE code='cryo'")
    plan = await g.cmd("treat", treatment="dew", patient=n+1, target="minimum")
    await g.press(await g.cmd("campaign leave", who="peer"), "Confirm", who="peer")
    await g.dead(plan, "Apply care", "peer", True)
    assert scalar(g, "SELECT minimum FROM mosh_sheets ORDER BY character_id DESC") == 2


async def stimulant(g):
    await enter(g)
    await g.press(await g.cmd("hazard", hazard="ice"), "Record reminder")
    offer = await g.cmd("dose", drug="plum", doses=3)
    post = await g.press(offer, "Take dose", feed=[2, 3, 1])
    assert tuple(g.db.execute("SELECT health,stress FROM mosh_sheets").fetchone()) == (13, 3)
    assert not scalar(g, "SELECT count(*) FROM mosh_conditions WHERE code='cryo'")
    await g.restart(post, "Overdose [−]", feed=[6, 2])
    assert "Death Save" in str(g.line["messages"])
    await g.dead(post, "Overdose", "hero", True)
    await panel(g, "Conditions")
    offer = await g.cmd("dose", drug="lime", wound="mist", level=5)
    post = await g.press(offer, "Take dose [+]", feed=[3, 1, 4])
    assert "Radiation 5 → 3" in str(g.line["messages"])
    await g.press(await g.press(post, "Review damage"), "Confirm")
    assert scalar(g, "SELECT health FROM mosh_sheets") == 12


async def exposure(g):
    await enter(g, "2")
    offer = await g.cmd("hazard", hazard="fog", wound="mist", feed=[12])
    post = await g.press(offer, "Roll damage", feed=[4])
    await g.restart(await g.press(post, "Review damage"), "Confirm")
    assert scalar(g, "SELECT health FROM mosh_sheets") == 9
    await g.press(await g.cmd("hazard", hazard="drain"), "Reduce scores")
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='lilt'") == 40
    post = await g.cmd("hazard", hazard="tired", feed=[70])
    await g.press(await g.press(post, "Review damage"), "Confirm")
    assert tuple(g.db.execute("SELECT health,stress FROM mosh_sheets").fetchone()) == (7, 3)
    await g.press(await g.cmd("hazard", hazard="flare", feed=[71, 5]), "Record reminder")
    await g.press(await g.cmd("hazard", hazard="heat", feed=[73]), "Record reminder")
    await panel(g, "Conditions")


async def supply(g):
    await cast(g)
    post = await g.press(await g.cmd("warden oxygen", move="roll", amount=2, people=2, who=WARDEN),
                         "Confirm", who=WARDEN, feed=[3])
    assert "Below 6" not in str(g.line["messages"])
    await g.press(post, "Subtract interval")
    preview = await g.press(post, "Subtract interval", who=WARDEN)
    other = await g.cmd("warden oxygen", move="use", who=WARDEN)
    await g.restart(preview, "Confirm", who=WARDEN)
    assert "Below 6" in str(g.line["messages"])
    await g.dead(post, "Subtract interval", WARDEN, True)
    stale(g)
    await g.press(other, "Confirm", who=WARDEN)
    stale(g)
    await g.cmd("test", subject="Lilt", feed=[12])
    assert "Oxygen 4" in shown(g)
    await g.press(await g.cmd("warden oxygen", move="effort", amount=1, who=WARDEN), "Confirm", who=WARDEN)
    assert "Below 2" in str(g.line["messages"])
    await g.cmd("campaign info")
    assert "Oxygen 1" in str(g.line["messages"])
    await g.press(await g.cmd("warden oxygen", move="adjust", amount=-1, who=WARDEN), "Confirm", who=WARDEN)
    assert "exhausted" in str(g.line["messages"])
    await g.press(await g.cmd("warden oxygen", move="set", amount=8, who=WARDEN), "Confirm", who=WARDEN)
    await g.cmd("test", subject="Lilt", feed=[12])
    assert "Oxygen" not in shown(g)


async def separate_dice(g):
    """A benefit of 3 and a seven-day mishap. The loss cannot use the benefit die."""
    n = await cast(g, mate=True)
    adjust = await g.cmd("warden adjust", sheet=n+1, field="glint", amount=2, who=WARDEN)
    await g.press(adjust, "Confirm", who=WARDEN)
    plan = await g.cmd("treat", treatment="sap", patient=n+1, target="glee", maximum=50, injury="Wing")
    text = str(g.line["messages"])
    assert "1d10" in text and "Glint loss d5" in text
    risk = await g.press(plan, "Apply care", who="peer", feed=[3])
    loss = await g.restart(risk, "Side effect", who=WARDEN, feed=[1, 7])
    assert "1d5" in str(g.line["messages"])
    await g.press(loss, "Score loss", who="peer", feed=[5])
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='glint' ORDER BY character_id DESC") == 35
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='glee' ORDER BY character_id DESC") == 39
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='glint' ORDER BY character_id") == 38
    await g.cmd("test", who="peer", subject="Lilt", feed=[13])
    assert "Wing" in shown(g) and "7 days" in shown(g)
    plan = await g.cmd("treat", treatment="sap", patient=n+1, target="glee", maximum=50)
    risk = await g.press(plan, "Apply care", who="peer", feed=[9])
    await g.press(risk, "Side effect", who="peer", feed=[99])
    await g.cmd("test", who="peer", subject="Glee", feed=[15])
    assert "Wing" in shown(g) and "7 days" in shown(g) and "Side effect" not in shown(g)


async def one_hit(g):
    """No column on a failed Save. Two reviewers, one Wound and no second debit."""
    n = await cast(g, stress="2")
    page = await g.cmd("sheet", sheet=n)
    form = await g.press(await g.press(page, "Edit"), "Health and Wounds")
    await g.fill(form, "5", "15", "1", "3")
    page = await g.cmd("sheet", sheet=n)
    await g.fill(await g.press(await g.press(page, "Edit"), "Stats and Saves"), "Glee: 40\nHush: 29")
    offer = await g.cmd("hazard", hazard="fog", feed=[50])
    post = await g.press(offer, "Roll damage", feed=[5])
    choices = await g.press(post, "Review damage")
    first = await g.press(choices, "Mist")
    again = await g.press(await history(g), "Review damage", who="hero")
    second = await g.press(again, "Mist [+]")
    await g.restart(first, "Confirm", feed=[10])
    await g.press(second, "Confirm")
    stale(g)
    await g.dead(post, "Review damage", WARDEN, True)
    assert "Already applied" in str(g.line["messages"])
    await history(g)
    assert "offer closed" in shown(g) and "Current step" not in shown(g)
    assert tuple(g.db.execute("SELECT health,wounds FROM mosh_sheets").fetchone()) == (15, 2)


async def alternatives(g):
    """Odd halves are mutually exclusive, including a signed preview after restart."""
    n = await cast(g, mate=True)
    offer = await g.cmd("hazard", hazard="fog", feed=[12])
    post = await g.press(offer, "Roll damage", feed=[5])
    low = await g.press(post, "Review damage · 2")
    high = await g.press(post, "Review damage · 3", who=WARDEN)
    await g.restart(high, "Confirm", who=WARDEN)
    await g.press(low, "Confirm")
    stale(g)
    assert scalar(g, "SELECT health FROM mosh_sheets ORDER BY character_id") == 8
    await g.cmd("dose", drug="Rose mist")
    assert "/recover" in str(g.line["messages"])
    offer = await g.cmd("dose", drug="plum", doses=1, patient=n+1)
    await g.press(offer, "Take dose")
    await g.restart(offer, "Take dose", who="peer", feed=[2, 3, 1])
    assert scalar(g, "SELECT health FROM mosh_sheets ORDER BY character_id DESC") == 13


async def one_course(g):
    n = await cast(g, mate=True)
    preview = await g.cmd("warden adjust", sheet=n+1, field="wounds", amount=2, who=WARDEN)
    await g.press(preview, "Confirm", who=WARDEN)
    first = await g.cmd("treat", treatment="sap", target="wounds", patient=n+1)
    other = await g.cmd("treat", treatment="sap", target="wounds", patient=n+1)
    risk = await g.press(first, "Apply care", who="peer")
    await g.dead(other, "Apply care", WARDEN, True)
    stale(g)
    await g.dead(first, "Apply care", WARDEN, True)
    assert "Already applied" in str(g.line["messages"])
    assert scalar(g, "SELECT wounds FROM mosh_sheets ORDER BY character_id DESC") == 1
    await g.press(risk, "Side effect", who="peer", feed=[99])
    assert not scalar(g, "SELECT count(*) FROM mosh_conditions")
    await g.press(await g.cmd("hazard", hazard="ice", who="peer"), "Record reminder", who="peer")
    key = scalar(g, "SELECT condition_id FROM mosh_conditions")
    offer = await g.cmd("treat", treatment="pond", patient=n+1, condition=key)
    await g.press(await g.cmd("warden condition", sheet=n+1, remove=key, who=WARDEN), "Confirm", who=WARDEN)
    risk = await g.press(offer, "Apply care", who="peer")
    assert "cleared on the signed Warden" in str(g.line["messages"])
    await g.press(risk, "Side effect", who="peer", feed=[99])
    await hit(g, 11, 1)
    offer = await g.cmd("treat", treatment="stitch")
    await g.fill(await g.press(await panel(g, "Armour & Bleeding"), "Set Bleeding"), "0")
    await g.fill(await g.press(await panel(g, "Armour & Bleeding"), "Set Bleeding"), "2")
    await g.press(offer, "Apply care")
    assert "cleared on the patient" in str(g.line["messages"])
    assert scalar(g, "SELECT bleeding FROM mosh_defence") == 2
    assert scalar(g, "SELECT note FROM mosh_conditions ORDER BY condition_id DESC").endswith("Check knots next bell.")


async def direct_loss(g):
    n = await cast(g, stress="5")
    post = await g.press(await g.cmd("damage", kind="mist", direct=True), "Confirm", feed=[4])
    loss = await g.press(post, "Effect", feed=[3])
    sheet = await g.press(await panel(g, "Armour & Bleeding"), "Glee −2")
    signed = await g.cmd("warden gear", sheet=n, move="reduce", score="glee", who=WARDEN)
    await g.restart(loss, "Glee −2")
    await g.press(signed, "Confirm", who=WARDEN)
    assert "Already applied" in str(g.line["messages"])
    await g.press(sheet, "Confirm")
    await g.dead(loss, "Glint −2", WARDEN, True)
    assert "Reopen the sheet" in str(g.line["messages"])
    assert "Already applied" not in str(g.line["messages"])
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='glee'") == 34
    assert scalar(g, "SELECT score FROM mosh_scores WHERE code='glint'") == 38


def stale(g):
    message = str(g.line["messages"])
    assert "out of date" in message and "already applied" not in message.lower()


async def air_previews(g):
    """An operation name cannot identify a group. Either preview can win."""
    await cast(g)

    async def preview(move, count):
        values = {"amount": count} if move == "effort" else {"people": count}
        return await g.cmd("warden oxygen", move=move, who=WARDEN, **values)

    def total():
        return scalar(g, "SELECT json_extract(settings,'$.oxygen.total') FROM campaign_settings ORDER BY version DESC")

    for move, first, second, after, final in (("effort", 1, 3, 17, 8), ("effort", 3, 1, 11, 8),
                                             ("use", 1, 3, 19, 16), ("use", 3, 1, 17, 16)):
        setup = await g.cmd("warden oxygen", move="set", amount=20, people=4, who=WARDEN)
        await g.press(setup, "Confirm", who=WARDEN)
        a, b = await preview(move, 1), await preview(move, 3)
        winner, other = (a, b) if first == 1 else (b, a)
        await g.press(winner, "Confirm", who=WARDEN)
        assert total() == after
        await g.restart(other, "Confirm", who=WARDEN)
        stale(g)
        assert total() == after
        await g.press(await preview(move, second), "Confirm", who=WARDEN)
        assert total() == final


async def partial_treatment(g):
    """Clearing one target still leaves recovery and the single risk roll."""
    n = await cast(g, mate=True)
    await g.press(await g.cmd("hazard", hazard="ice", who="peer"), "Record reminder", who="peer")
    key = scalar(g, "SELECT condition_id FROM mosh_conditions")
    plan = await g.cmd("treat", treatment="pond", patient=n+1, condition=key)
    page = await g.cmd("sheet", sheet=n+1, who="peer")
    notes = await g.press(page, "Conditions", who="peer")
    await g.press(await g.option(notes, g.r.MENU, who="peer"), "Remove", who="peer")
    assert not scalar(g, "SELECT count(*) FROM mosh_conditions")
    risk = await g.restart(plan, "Apply care", who="peer")
    assert "cleared on the patient" in str(g.line["messages"])
    await g.dead(plan, "Apply care", WARDEN, True)
    assert "Already applied" in str(g.line["messages"])
    await g.press(risk, "Side effect", who=WARDEN, feed=[1])
    assert "Forget a song" in str(g.line["messages"])
    await g.dead(risk, "Side effect", "peer", True)
    assert "Already applied" in str(g.line["messages"])
    await g.cmd("test", subject="Glee", who="peer", feed=[12])
    assert "Float for three bells" in shown(g)
    assert scalar(g, "SELECT count(*) FROM mosh_conditions") == 1
    await g.press(await g.cmd("hazard", hazard="ice", who="peer"), "Record reminder", who="peer")
    another = scalar(g, "SELECT condition_id FROM mosh_conditions WHERE code='cryo'")
    plan = await g.cmd("treat", treatment="pond", patient=n+1, condition=another)
    dose = await g.cmd("dose", drug="plum", patient=n+1, doses=1)
    await g.press(dose, "Take dose", who="peer", feed=[1, 2, 3])
    risk = await g.press(plan, "Apply care", who=WARDEN)
    assert "cleared on the patient’s care post" in str(g.line["messages"])
    await g.press(risk, "Side effect", who="peer", feed=[99])
    assert "No side effect" in str(g.line["messages"])


async def recovery_routes(g):
    """One success, including an earlier hand fill, is consumed only once."""
    n = await cast(g)

    async def full():
        page = await g.cmd("sheet", sheet=n)
        form = await g.press(await g.press(page, "Edit"), "Health and Wounds")
        await g.fill(form, "14", "14", "0", "3")

    def health():
        return scalar(g, "SELECT health FROM mosh_sheets")

    await full()
    post = await g.cmd("recover", feed=[6])
    await hit(g, 3)
    await full()
    await hit(g, 5)
    hand = await g.press(post, "Restore Health")
    assert health() == 9 and "11 → 14" in str(g.line["messages"])
    other = await g.press(post, "Restore Health", who=WARDEN)
    await g.restart(hand, "Count earlier heal")
    assert health() == 9
    await g.press(other, "Restore now", who=WARDEN)
    assert "Already applied on the patient" in str(g.line["messages"]) and health() == 9
    await g.dead(post, "Restore Health", "hero", True)
    assert "Already applied" in str(g.line["messages"])

    post = await g.cmd("recover", feed=[5])
    private = await history(g)
    await hit(g, 1)
    await g.press(post, "Restore Health", who=WARDEN)
    assert health() == 14
    await hit(g, 3)
    await g.dead(private, "Restore Health", "hero", True)
    assert "Already applied" in str(g.line["messages"]) and health() == 11

    post = await g.cmd("recover", feed=[6])
    adjust = await g.cmd("warden adjust", sheet=n, field="health", amount=3, who=WARDEN)
    await g.press(adjust, "Confirm", who=WARDEN)
    await hit(g, 5)
    hand = await g.press(post, "Restore Health")
    assert "signed Warden" in str(g.line["messages"]) and health() == 9
    await full()
    await hit(g, 1)
    await g.press(hand, "Restore now")
    stale(g)
    assert health() == 13
    fresh = await g.press(post, "Restore Health")
    await g.press(fresh, "Restore now")
    assert health() == 14
    await hit(g, 2)
    await g.dead(post, "Restore Health", WARDEN, True)
    assert "Already applied" in str(g.line["messages"]) and health() == 12


def install_death(g):
    table = json.loads((Path(__file__).resolve().parents[3] / "tests/mosh_death_fixture.json").read_text("utf-8"))
    g.setup.append(["death_table", table])
    g.game.prepare(g, g.setup)


async def waiting(g):
    n = await cast(g)
    held = await g.press(await final_wound(g, n), "Death Save", feed=[4])
    assert "/vitals sheet:" in str(g.line["messages"])
    await g.cmd("warden waiting", who=WARDEN)
    text = str(g.line["messages"])
    assert "Elm" in text and "/vitals sheet:" in text and "Coma" not in text and "d10" not in text
    assert not await g.autocomplete("vitals", "sheet", who="peer")
    assert await g.autocomplete("vitals", "sheet", "Elm", who=WARDEN)
    await g.restart(held, "Check vitals · one turn", who=WARDEN)
    assert "Coma" in shown(g)
    await g.cmd("warden waiting", who=WARDEN)
    assert "/vitals" not in str(g.line["messages"])
    assert not await g.autocomplete("vitals", "sheet")


async def later(g):
    n = await cast(g)
    install_death(g)
    await g.press(await g.cmd("damage", sheet=n, kind="mist", direct=True), "Confirm", feed=[10])
    assert "Delayed Death Save" in str(g.line["messages"])
    assert not scalar(g, "SELECT count(*) FROM mosh_deaths")
    page = await g.cmd("warden sheet", sheet=n, who=WARDEN)
    preview = await g.press(page, "Delayed Death Save", who=WARDEN)
    held = await g.press(preview, "Confirm", who=WARDEN, feed=[4])
    assert "/vitals sheet:" in str(g.line["messages"]) and "Coma" not in shown(g)
    await g.press(await g.cmd("sheet", sheet=n), "Delayed Death Save")
    assert scalar(g, "SELECT count(*) FROM tests") == 1
    await g.press(held, "Check vitals · one turn")
    assert "Coma" in shown(g)
    await g.cmd("rolls")
    assert "Elm" in str(g.line["messages"])


async def death_lists(g):
    """Choose lists on a finished, seated sheet with the Death Save table, then one opened outside play."""
    install_death(g)
    await cast(g)
    await take(g, armour=True)
    await take(g)
    skills = await g.press(await panel(g, "Skills"), "Choose skill")
    await g.press(await g.option(skills, g.r.MENU), "Take")
    assert scalar(g, "SELECT count(*) FROM mosh_weapons") == 1
    assert scalar(g, "SELECT count(*) FROM mosh_skills") == 1
    g.at(939)
    await g.press(await panel(g, "Armour & Bleeding"), "Choose armour")


async def save_routes(g):
    n = await cast(g)
    install_death(g)
    home = g.ch
    g.at(939)
    for command, who in (("sheet", "hero"), ("warden sheet", WARDEN)):
        page = await g.cmd(command, sheet=n, who=who)
        assert page.get("Delayed Death Save")[2].disabled
        assert "play channel" in str(g.line["messages"])
    g.at(home)
    page = await g.cmd("sheet", sheet=n)
    await g.press(await g.press(page, "Delayed Death Save"), "Confirm", feed=[4])
    wound = await final_wound(g, n)
    assert "Delayed Death Save" not in str(g.line["messages"])
    await g.press(wound, "Death Save")
    assert f"/vitals sheet:{n}" in str(g.line["messages"])
    await g.cmd("warden waiting", who=WARDEN)
    assert str(g.line["messages"]).count("/vitals") == 1
    held = await g.cmd("vitals", sheet=n)
    await g.press(held, "Check vitals · one turn")
    assert "Coma" in shown(g)
    assert (await g.cmd("vitals", sheet=n)).has("Death Save")

    await enter(g, name="Ash")
    solo = scalar(g, "SELECT character_id FROM characters WHERE name='Ash'")
    await final_wound(g, solo)
    g.at(939)
    await g.press(await g.cmd("sheet", sheet=solo), "Delayed Death Save")
    assert f"/vitals sheet:{solo} in <#{home}>" in str(g.line["messages"])
    g.at(home)
    assert (await g.cmd("vitals", sheet=solo)).has("Death Save")


async def final_wound(g, n, kind="mist", feed=(10,), *, damage=None):
    install_death(g)
    page = await g.cmd("sheet", sheet=n)
    form = await g.press(await g.press(page, "Edit"), "Health and Wounds")
    await g.fill(form, "7", "14", "2", "3")
    options = dict(direct=True) if damage is None else dict(amount=damage)
    return await g.press(await g.cmd("damage", sheet=n, kind=kind, **options), "Confirm", feed=list(feed))


async def sealed(g):
    """A Warden rolls. Only the other crew member opens it, after restart."""
    n = await cast(g, mate=True)
    post = await final_wound(g, n)
    await g.press(post, "Death Save", who="peer")
    assert not g.db.execute("SELECT 1 FROM tests").fetchone()
    held = await g.press(post, "Death Save", who=WARDEN, feed=[10])
    test = scalar(g, "SELECT test_id FROM tests WHERE visibility='sealed'")
    await g.press(post, "Death Save")
    assert scalar(g, "SELECT count(*) FROM tests") == 1
    for command, options in (("warden panel", {}), ("warden sheet", dict(sheet=n)),
                             ("rolls", {}), ("rolls", g.shown(test)), ("vitals", dict(sheet=n))):
        await g.cmd(command, who=WARDEN, **options)
        assert not any(part in str(g.line["messages"]) for part in ("d10 ·", "Unconscious", "Lose Max Health"))
        if command == "rolls":
            assert not shown(g) and "Death Save" not in str(g.line["messages"])
    await g.cmd("rolls", **g.shown(test))
    assert not shown(g)
    await g.press(held, "Check vitals · one turn", who=987654321)
    assert not g.db.execute("SELECT 1 FROM posts WHERE about_kind='reveal'").fetchone()
    await g.restart(held, "Check vitals · one turn", who="peer")
    assert "d10 · 0" in shown(g)
    await g.dead(held, "Check vitals · one turn", WARDEN, True)
    assert "Already revealed" in str(g.line["messages"])
    follow = await g.cmd("vitals", sheet=n)
    await g.press(follow, "Lose Max Health [+]", feed=[5, 2])
    await g.press(follow, "Lose Max Health", who=WARDEN)
    assert scalar(g, f"SELECT max_health FROM mosh_sheets WHERE character_id={n}") == 12
    await g.press(follow, "Roll duration", who=WARDEN, feed=[2, 7])
    await g.cmd("rolls", **g.shown(test), who=WARDEN)
    assert "9 minutes" in shown(g)


async def solo_death(g):
    await enter(g)
    n = number(g)
    held = await g.press(await final_wound(g, n), "Death Save", feed=[2])
    await g.press(held, "Check vitals · one turn", who="peer")
    assert not shown(g)
    reveal = await g.press(held, "Check vitals · one turn")
    assert "d10 · 2" in shown(g)
    await g.press(reveal, "Roll duration", feed=[4])
    assert "4 rounds" in str(g.line["messages"])


async def last_choice(g):
    n = await cast(g)
    await final_wound(g, n, "mist+&chime", [9, 5, 10])
    assert not g.db.execute("SELECT 1 FROM mosh_deaths").fetchone()
    post = await g.press(await g.press(await panel(g, "Armour & Bleeding"), "Keep row 5"), "Confirm")
    held = await g.press(post, "Death Save", feed=[4])
    await g.press(held, "Check vitals · one turn", who=WARDEN)
    assert "Coma" in shown(g)
    await g.cmd("vitals", sheet=n)
    assert "No available" in str(g.line["messages"])


async def fatal(g):
    await enter(g)
    await final_wound(g, number(g), feed=[9])
    assert not g.db.execute("SELECT 1 FROM mosh_deaths").fetchone()
    assert "Fatal result" in str(g.line["messages"])


async def terminal(g):
    await enter(g)
    held = await g.press(await final_wound(g, number(g)), "Death Save", feed=[1])
    await g.press(held, "Check vitals · one turn")
    assert "Dead." in shown(g)


async def horrors(g):
    """Typed campaign card. No numbers or private reminders on the player's side."""
    n = await cast(g)
    values = dict(name="Tin Kite", instinct=73, combat=82, wounds=3, health=9, ap=4, notes="Find the hinge")
    await g.cmd("horror new", **values)
    assert not g.db.execute("SELECT 1 FROM mosh_horrors").fetchone()
    await g.cmd("horror new", who=WARDEN, **values)
    card = scalar(g, "SELECT character_id FROM mosh_horrors")
    assert "Find the hinge" in str(g.line["messages"])
    await g.cmd("warden assistant", player=person(g, "peer"), enabled=True, who=WARDEN)
    await g.autocomplete("horror weapon", "card", "Tin", who="peer")
    await g.cmd("horror weapon", card=card, name="Shards", damage="2d6+1", special="Rings twice", who="peer")
    attack = scalar(g, "SELECT attack_id FROM mosh_attacks")
    await g.cmd("horror list", card=card)
    assert "Tin Kite" not in str(g.line["messages"])
    await g.cmd("horror list", card=card, who=WARDEN)
    assert "Rings twice" in str(g.line["messages"])
    await g.cmd("horror attack", card=card, attack=attack)
    assert not g.db.execute("SELECT 1 FROM tests").fetchone()
    await g.cmd("horror attack", card=card, attack=attack, who="peer", feed=[42, 2, 4])
    assert "total 7" in shown(g) and "target" not in shown(g) and "Tin Kite" not in shown(g)
    assert scalar(g, "SELECT health FROM mosh_sheets") == 11
    await g.cmd("rolls", roll=scalar(g, "SELECT test_id FROM tests"))
    assert "target" not in shown(g) and "Rings twice" not in shown(g)
    await g.cmd("rolls")
    assert "target 82" not in str(g.line["messages"]) and "Tin Kite" not in str(g.line["messages"])
    await hit(g, 7)
    assert scalar(g, "SELECT health FROM mosh_sheets") == 4
    secret = await g.cmd("horror attack", card=card, attack=attack, secret=True, who=WARDEN, feed=[17, 5, 3])
    assert "target 82" in shown(g) and "total 9" in shown(g)
    assert all(m["private"] for m in g.line["messages"] if m.get("embeds"))
    test = scalar(g, "SELECT max(test_id) FROM tests")
    await g.cmd("rolls", **g.shown(test))
    assert not shown(g)
    await g.press(secret, "Reveal", who="peer")
    assert "total 9" in shown(g) and "target" not in shown(g) and "Rings twice" not in shown(g)
    await g.cmd("horror instinct", card=card, who="peer", secret=True, feed=[74])
    assert "target 73" in shown(g)
    ask = await g.cmd("horror damage", card=card, amount=15, who="peer")
    assert scalar(g, "SELECT ap FROM mosh_horrors") == 4
    await g.press(ask, "Confirm", who="peer")
    assert all(m["private"] for m in g.line["messages"] if m.get("content"))
    await g.dead(ask, "Confirm", "peer", True)
    assert tuple(g.db.execute("SELECT ap,wounds,health FROM mosh_horrors").fetchone()) == (0, 1, 7)
    await g.cmd("warden assistant", player=person(g, "peer"), enabled=False, who=WARDEN)
    await g.cmd("rolls", **g.shown(test), who="peer")
    assert "target 82" not in shown(g) and "Tin Kite" not in shown(g)
    await g.cmd("horror damage", card=card, amount=9, who="peer")
    assert "Tin Kite" not in str(g.line["messages"])
    await g.restart(await g.cmd("warden end", who=WARDEN), "Confirm", who=WARDEN)
    await g.cmd("horror list", card=card, who=WARDEN)
    assert "Find the hinge" not in str(g.line["messages"])
    await g.cmd("horror instinct", card=card, who=WARDEN)
    assert scalar(g, "SELECT count(*) FROM tests") == 3


async def fragile(g):
    await g.cmd("campaign create", name="Mist", who=WARDEN)
    await g.cmd("horror new", name="Chalk", instinct=36, wounds=1, who=WARDEN)
    n = scalar(g, "SELECT character_id FROM mosh_horrors")
    await g.cmd("horror weapon", card=n, name="Dust", damage="6", who=WARDEN)
    key = scalar(g, "SELECT attack_id FROM mosh_attacks")
    await g.cmd("horror attack", card=n, attack=key, who=WARDEN, feed=[35])
    assert "total 6" in shown(g)
    await g.press(await g.cmd("horror damage", card=n, amount=1, who=WARDEN), "Confirm", who=WARDEN)
    assert "dead" in str(g.line["messages"])
    await g.cmd("horror instinct", card=n, who=WARDEN)
    assert scalar(g, "SELECT count(*) FROM tests") == 1


async def covered(g, face):
    """Include the private views and the departure warnings while nobody knows the result."""
    n = await cast(g, mate=True)
    held = await g.press(await final_wound(g, n, damage=7), "Death Save", who=WARDEN, feed=[face])
    number = scalar(g, "SELECT test_id FROM tests WHERE visibility='sealed'")
    for who in ("hero", "peer", WARDEN, 987654321):
        await g.cmd("rolls", who=who)
        await g.cmd("rolls", who=who, **g.shown(number))
        assert ("/vitals sheet:" in str(g.line["messages"])) == (who != 987654321)
        await g.cmd("vitals", who=who, sheet=n)
        await g.cmd("sheet", who=who, sheet=n)
        await g.cmd("warden panel", who=who)
        await g.cmd("warden sheet", who=who, sheet=n)
    await g.press(held, "Check vitals · one turn", who=987654321)
    for cmd, who, opts in (("campaign leave", "hero", {}), ("warden remove", WARDEN, dict(player=person(g))),
                           ("warden end", WARDEN, {})):
        await g.cmd(cmd, who=who, **opts)
        assert "Check vitals first" in str(g.line["messages"])
    return held


async def ceiling(g):
    held = await covered(g, 10)
    post = await g.press(held, "Check vitals · one turn", who="peer")
    await g.press(post, "Lose Max Health", feed=[3])
    await g.press(post, "Lose Max Health", who=WARDEN)
    assert tuple(g.db.execute("SELECT health,max_health FROM mosh_sheets WHERE character_id=?",
                              (number(g),)).fetchone()) == (11, 11)
    await g.cmd("warden end", who=WARDEN)
    assert "Check vitals first" not in str(g.line["messages"])


async def carry(g):
    """One application of armour, a partial refill, then two pools to death."""
    await g.cmd("campaign create", name="Mist", who=WARDEN)
    await g.cmd("horror new", name="Husk", combat=35, instinct=65, wounds=4, health=10, ap=3, who=WARDEN)
    n = scalar(g, "SELECT character_id FROM mosh_horrors")
    await g.cmd("horror instinct", card=n, combat=True, secret=True, who=WARDEN, feed=[51])
    assert "target 35" in shown(g)
    await g.cmd("horror instinct", card=n, secret=True, who=WARDEN, feed=[51])
    assert "target 65" in shown(g)
    await g.press(await g.cmd("horror damage", card=n, amount=28, who=WARDEN), "Confirm", who=WARDEN)
    assert tuple(g.db.execute("SELECT ap,wounds,health FROM mosh_horrors").fetchone()) == (0, 2, 5)
    ask = await g.cmd("horror damage", card=n, amount=15, who=WARDEN)
    assert "dead" in str(g.line["messages"]) and scalar(g, "SELECT wounds FROM mosh_horrors") == 2
    await g.press(ask, "Confirm", who=WARDEN)
    await g.cmd("horror instinct", card=n, who=WARDEN)
    assert "dead" in str(g.line["messages"]) and scalar(g, "SELECT wounds FROM mosh_horrors") == 4
