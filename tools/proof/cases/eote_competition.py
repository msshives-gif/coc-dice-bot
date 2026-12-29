"""Both invitations, the competing previews and all the comparison steps."""
from cases.eote_campaign import GM, confirm, notified, person, state
from cases.eote_checks import SKILL, pair
from cases.eote_fix import holds
from cases.eote_table import edit, enter, messages, private, scalar


ANSWER = "Answer competition"


def number(g):
    return scalar(g, "SELECT max(contest_id) FROM contests")


async def opening(g, linked=False):
    if linked:
        await pair(g)
    else:
        await enter(g)
        await enter(g, "peer", "Bud")
    return await confirm(g, "test", "hero", subject=SKILL, against="com", difficulty="still", feed=[1, 3, 3])


async def comparison(g):
    await enter(g)
    await enter(g, "peer", "Bud")
    for first, second, expected in (
        ([1, 1, 3, 3], [1, 3, 3, 3], "Opener wins on Success"),
        ([1, 3, 3, 3], [1, 3, 3, 3], "Opener wins on Triumph"),
        ([1, 3, 3, 3], [1, 2, 3, 3], "Responder wins on Advantage"),
        ([1, 3, 3, 3], [1, 3, 3, 3], "GM decides"),
        ([3, 3, 3, 3], [3, 3, 3, 3], "Both checks failed"),
        ([1, 1, 3, 1], [1, 2, 3, 3], "readings disagree"),
        ([1, 2, 3, 2], [1, 3, 3, 3], "readings disagree"),
    ):
        adj = "1 upa" if "Triumph" in expected else None
        await confirm(g, "test", "hero", subject=SKILL, difficulty="ripple", against="competitive",
                      adjustments=adj, feed=first)
        await confirm(g, "answer", "peer", contest=number(g), subject=SKILL, feed=second)
        assert expected.casefold() in messages(g).casefold(), messages(g)
    # Three face successes lost to failures versus one surviving success.
    await confirm(g, "test", "hero", subject=SKILL, difficulty="squall", against="com", feed=[1]*7)
    await confirm(g, "answer", "peer", contest=number(g), subject=SKILL, feed=[1]+[3]*6)
    for word in ("Responder wins on success", "Opener wins on success", "readings disagree", "Failed", "Passed"):
        assert word in messages(g), messages(g)
    await g.cmd("rolls")
    for roll in ("min", "max"):
        await g.cmd("rolls", roll=scalar(g, f"SELECT {roll}(test_id) FROM tests"))
        assert "Competition" in messages(g)


async def named(g):
    pip, bud = await pair(g)
    await confirm(g, "destiny set", light=4, dark=4, reason="Tide")
    await confirm(g, "destiny reserve", sheet=bud)
    named, = await g.autocomplete("test", "against", "com Bud")
    post = await confirm(g, "test", "hero", subject=SKILL, difficulty="ripple", against=named, destiny=True,
                         feed=[3]*4)
    notified(g, "peer")
    assert len(holds(g)) == 1 and state(g) == dict(light=3, dark=5)
    await g.press(post, ANSWER, who=GM)
    private(g)
    assert "Bud" in messages(g)
    await g.cmd("answer", contest=number(g), subject=SKILL, who=GM)
    assert "Bud" in messages(g)
    assert not await g.autocomplete("answer", "contest", who=GM)
    contest, = await g.autocomplete("answer", "contest", who="peer")
    subject, = await g.autocomplete("answer", "subject", "kite", who="peer")
    sheet, = await g.autocomplete("answer", "sheet", "Bud", who="peer")
    helper, = await g.autocomplete("answer", "helper", "Pip", who="peer", sheet=bud)
    preview = await g.cmd("answer", contest=contest, who="peer", subject=subject, sheet=sheet,
                          adjustments="1 boo", reason="Tide", destiny=True, helper=helper)
    await g.restart(preview, "Confirm", who="peer", feed=[3]*6)
    assert not holds(g) and state(g) == dict(light=3, dark=5), messages(g)
    assert "Moon" in messages(g)
    await g.cmd("answer", contest=number(g), subject=SKILL, who="peer")
    assert scalar(g, "SELECT count(*) FROM tests") == 2


async def lost_seat(g):
    pip, bud = await pair(g)
    invited, = await g.autocomplete("test", "against", "com Bud")
    post = await confirm(g, "test", "hero", subject=SKILL, difficulty="still", against=invited, feed=[1]*3)
    roll = scalar(g, "SELECT test_id FROM tests")
    for who in (GM, "hero", "peer"):
        copy = await g.cmd("rolls", roll=roll, who=who)
        assert bool(copy.has(ANSWER)) == (who == "peer")
    form = await g.press(post, ANSWER, who="peer")
    await confirm(g, "gm remove", player=person(g, "peer"))
    await g.fill(form, g.stored("sheet", bud), SKILL, who="peer")
    private(g)
    assert "active cast" in messages(g)
    for deleted in (False, True):
        if deleted:
            page = await g.cmd("sheet", sheet=bud, who="peer")
            await g.press(await g.press(page, "Delete", who="peer"), "Confirm", who="peer")
            assert scalar(g, "SELECT count(*) FROM characters") == 1
        assert not await g.autocomplete("answer", "contest", who="peer")
        copy = await g.cmd("rolls", roll=roll, who=GM)
        assert not copy.has(ANSWER)
        await g.restart(post, ANSWER, who="peer")
        private(g)
        assert "active cast" in messages(g)
        await g.cmd("answer", contest=number(g), subject=SKILL, who="peer")
        private(g)
        assert "active cast" in messages(g) and "/test" in messages(g)
    assert scalar(g, "SELECT count(*) FROM tests") == 1


async def large(g):
    pip, bud = await pair(g)
    for who, sheet, name in (("hero", pip, "P_"), ("peer", bud, "B_")):
        page = await g.cmd("sheet", sheet=sheet, who=who)
        await edit(g, page, "Details", name*35, "Moth", "Weaver", "Loom", "Lost spool", who=who)
    await confirm(g, "destiny set", light=5, dark=5, reason="Tide")
    for sheet in (pip, bud):
        await confirm(g, "destiny reserve", sheet=sheet)
    named, = await g.autocomplete("test", "against", "com B_")
    adjustments = " boo 7 set 2 reb 1 res 4 upa 6 upd 2 doa 3 dod"
    start = [4, 4, 6]+[4]*3+[6]*5
    await confirm(g, "test", "hero", subject=SKILL, against=named, difficulty="Surge", reason="_"*60,
                  destiny=True, adjustments="7"+adjustments, feed=start+[3]*6+[6]*3)
    await confirm(g, "answer", "peer", contest=number(g), subject=SKILL, helper=pip, reason="_"*60,
                  destiny=True, adjustments="6"+adjustments, feed=start+[2]*6+[6]*3)
    for lookup in (None, "min", "max"):
        if lookup:
            await g.cmd("rolls", roll=scalar(g, f"SELECT {lookup}(test_id) FROM tests"))
        copies = [e for m in g.line["messages"] for e in m.get("embeds", ())]
        assert copies
        for embed in copies:
            text = str(embed)
            assert "readings disagree" in text and "…" not in text, text
            assert text.count("Moon · 1 failure + 1 threat · Destiny") == 2
            assert text.count("Obstacle") == 14 and text.count("Roller spends") == 2
            assert "2 failure · 4 advantage" in embed["description"] and "4 success · 4 advantage" in embed["description"]


async def button_answer(g):
    pip, bud = await pair(g)
    invited, = await g.autocomplete("test", "against", "com Bud")
    post = await confirm(g, "test", "hero", subject=SKILL, difficulty="still",
                         against=invited, feed=[1]*3)
    form = await g.restart(post, ANSWER, who="peer")
    await g.fill(form, g.stored("sheet", pip), SKILL, who="peer")
    assert "invited sheet" in messages(g)
    form = await g.press(post, ANSWER, who="peer")
    preview = await g.fill(form, g.stored("sheet", bud), SKILL, who="peer")
    await g.press(preview, "Confirm", who="peer", feed=[1]*3)
    notified(g, "hero")
    assert scalar(g, "SELECT count(*) FROM tests") == 2


async def late(g):
    post = await opening(g)
    n = number(g)
    await g.cmd("answer", who="hero", contest=n, subject=SKILL)
    private(g)
    g.at(987)
    await g.cmd("answer", who="peer", contest=n, subject=SKILL)
    private(g)
    g.at(965)
    preview = await g.cmd("answer", who="peer", contest=n, subject=SKILL)
    await g.click(post.get(ANSWER), ANSWER, "peer", elapsed=901)
    assert "expired" in messages(g)
    await g.press(preview, "Confirm", who="peer")
    await g.cmd("answer", who="peer", contest=n, subject=SKILL)
    assert scalar(g, "SELECT count(*) FROM tests") == 1


async def race(g):
    await opening(g)
    await enter(g, GM, "Finch")
    previews = [await g.cmd("answer", who=who, contest=number(g), subject=SKILL) for who in ("peer", GM)]
    await g.press(previews[1], "Confirm", who=GM, feed=[1]*3)
    notified(g, "hero")
    await g.press(previews[0], "Confirm", who="peer")
    assert scalar(g, "SELECT count(*) FROM tests") == 2


async def ended(g):
    await opening(g, True)
    preview = await g.cmd("answer", who="peer", contest=number(g), subject=SKILL)
    await confirm(g, "gm end")
    await g.restart(preview, "Confirm", who="peer")
    assert "ended" in messages(g) and scalar(g, "SELECT count(*) FROM tests") == 1, messages(g)


async def control(g, kind, linked, fresh):
    post = await opening(g, linked)
    if kind.split()[-1] in ("Confirm", "Cancel"):
        if kind.startswith("private "):
            kind = kind.split()[-1]
            post = await g.cmd("rolls", roll=scalar(g, "SELECT test_id FROM tests"), who="peer")
            form = await g.press(post, ANSWER, who="peer")
            sheet = g.stored("sheet", scalar(g, "SELECT max(character_id) FROM characters"))
            prompt = await g.fill(form, sheet, SKILL, who="peer")
        else:
            prompt = await g.cmd("answer", who="peer", contest=number(g), subject=SKILL)
        if not fresh:
            await g.press(prompt, kind)
            await g.press(prompt, kind, who="peer", feed=[1]*3 if kind == "Confirm" else [])
            await g.press(prompt, kind, who="peer")
        await g.restart(prompt, kind, who="peer", feed=[1]*3 if fresh and kind == "Confirm" else [])
    elif kind in ("form", "private_form"):
        if kind == "private_form":
            post = await g.cmd("rolls", roll=scalar(g, "SELECT test_id FROM tests"), who="peer")
        form = await g.press(post, ANSWER, who="peer")
        sheet = g.stored("sheet", scalar(g, "SELECT max(character_id) FROM characters"))
        if not fresh:
            for who in ("hero", "peer", "peer"):
                await g.fill(form, sheet, SKILL, who=who)
        await g.restart(form, "form", who="peer", fields={"#0": sheet, "#1": SKILL})
    else:
        if kind == "private":
            post = await g.cmd("rolls", roll=scalar(g, "SELECT test_id FROM tests"), who="peer")
        if not fresh:
            for who in ("hero", "peer", "peer"):
                await g.press(post, ANSWER, who=who)
        await g.restart(post, ANSWER, who="peer")


def register(add):
    for case in (comparison, named, button_answer, lost_seat, large, late, race, ended):
        add(case.__name__, case)
    for kind in ("Confirm", "Cancel", "private Confirm", "private Cancel", "button", "form", "private", "private_form"):
        for linked in ((False, True) if kind.split()[-1] in ("Confirm", "Cancel") else (False,)):
            for fresh in (False, True):
                add(f"{kind.replace(' ', '_')}.{linked}.{fresh}", control, kind, linked, fresh)
