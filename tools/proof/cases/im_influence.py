"""An optional patron request, always separate from the reading."""
import json

from cases._made import notified
from cases.im_controls import five, five_forms
from cases.im_disclosure import grid, edit, assistant, choose, channel, PICK, MOVE, TARGET
from cases.im_patron import GM
from cases.im_patron_sheet import private
from cases.im_tests import ADD, REROLL

ASK = "Ask for patron’s Influence"
OPEN = "GM review"
WITHDRAW = "Withdraw request"
PICK_ROW = "Choose the applicable Influence row"
APPLY = "Apply privately"
REVEAL = "Reveal the adjusted result"
LIST = "Influence requests"
SELECT = "Choose a request"
DECLINE = "Decline"


async def roll(g):
    return await g.cmd("test", sheet=g.number("Amber"), subject="Spark", feed=(8, 6))


async def select(g, post, who=GM, slot=0):
    choice = next(o.value for o in post.get(PICK_ROW)[2].options if o.label.startswith(f"{slot+1} ·"))
    return await g.press(post, PICK_ROW, value=choice, who=who)


async def request(g):
    return await g.press(await roll(g), ASK)


async def preview(g, waiting, slot=0, who=GM):
    return await select(g, await g.press(waiting, OPEN, who=who), who, slot)


async def play(g):
    await grid(g)
    first = await roll(g)
    wait = await g.press(first, ASK)
    notified(g, GM)
    assert "Amber asks" in channel(g)
    await g.press(first, ASK)
    private(g)
    assert g.shows("waiting for a GM")
    again = await g.press(wait, WITHDRAW)
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])
    wait = await g.press(again, ASK)
    notified(g, GM)
    await g.press(wait, OPEN)
    private(g)
    assert g.shows("current GM") and not g.shows("Thorns")
    await g.cmd("help")
    assert g.shows("waiting for a GM")
    await g.cmd("help", who=GM)
    assert g.shows("Influence requests")
    post = await g.restart(wait, OPEN, who=GM)
    post = await select(g, post, slot=10)
    assert g.shows("Thorns") and "Never shown" in str(g.line["messages"]) and g.shows("-12 SL")
    result = await g.press(post, APPLY, who=GM)
    assert "Unadjusted result" in channel(g) and "Thorns" not in channel(g)
    await g.cmd("sheet", sheet=g.number("Amber"))
    assert g.shows("GM answered privately") and not g.shows("Thorns")
    await g.cmd("rolls", number=g.last("tests", "test_id"))
    assert not g.shows("Thorns")
    await g.press(result, "Post again", who=GM)


async def identical(g, conditioned=False):
    post = await grid(g)
    for slot, score in enumerate((0, -2), 1):
        post = await edit(g, post, slot, "Moon" + str(slot), score)
        post = await g.press(await choose(g, post, PICK, slot), "Reveal now", who=GM)
    readings = ((0, "+2"), (1, "-4"), (2, "-8"), (10, "-16"))
    if conditioned:
        await g.cmd("condition add", sheet=g.number("Amber"), name="Breezy")
        # Advantage turns 86 into 68 before the GM considers the four standings.
        readings = ((0, "+4"), (1, "-2"), (2, "-6"), (10, "-14"))
    public = []
    for slot, degree in readings:
        if conditioned:
            first = await g.cmd("test", sheet=g.number("Amber"), subject="Whistling", feed=(8, 6))
            assert "86 → 68" in channel(g)
        else:
            first = await roll(g)
        number = g.last("tests", "test_id")
        sequence = []

        def capture():
            messages = [m for m in g.line["messages"] if not m.get("private")]
            sequence.append(messages)

        capture()
        wait = await g.press(first, ASK)
        notified(g, GM)
        capture()
        review = await g.press(wait, OPEN, who=GM)
        capture()
        view = await select(g, review, slot=slot)
        capture()
        assert g.shows(f"Target 44 · {degree} SL")
        await g.press(view, APPLY, who=GM)
        capture()
        if conditioned:
            for step, prefix in ((0, ""), (1, "Amber asks"), (4, "Unadjusted result")):
                card, = [m for m in sequence[step] if m.get("embeds")]
                text = card["content"]
                assert text.startswith(prefix) and "Breezy" not in text
                assert text.index("Sheet effect · +1 Advantage") < text.index("Check timing and instructions")
        # Compare both public posts, including the GM alert. Only their addresses and roll number vary.
        post = sequence[0][0]["post"]
        notice, = [m for m in sequence[1] if m["kind"] == "channel"]
        assert notice["post"] != post
        full = json.dumps(sequence, sort_keys=True, ensure_ascii=False)
        full = full.replace(f'"post": "{notice["post"]}"', '"post": "notice"')
        public.append(full.replace(f"#{number}", "#test").replace(f'"post": "{post}"', '"post": "card"'))
        assert "Thorns" not in channel(g) and "Unadjusted result" in channel(g)
    assert all(pair == public[0] for pair in public)


async def reveal(g):
    await grid(g)
    picked = await preview(g, await request(g), 10)
    check = await g.press(picked, REVEAL, who=GM)
    private(g)
    assert g.shows("name and value")
    failed = await g.click(check.get("Confirm"), "Confirm", GM, fail_edit=True)
    assert g.shows("Post again") and g.has("im_influence_requests", status="revealed")
    board = await g.cmd("patron")
    assert "Thorns contact -6" in channel(g)
    await g.press(await g.press(board, "View patron"), "History")
    assert g.shows("Thorns contact -6")
    gm = await g.press(board, "GM view", who=GM)
    await g.press(gm, "Choose a step", value="influence", who=GM)
    assert "Known to the table · Thorns contact -6" in str(g.line["messages"])
    await g.press(failed, "Post again", who=GM)
    assert "Thorns -6" in channel(g) and "-16 SL" in channel(g)
    await g.press(check, "Confirm", who=GM)
    private(g)
    assert g.shows("GM shared")


async def race(g):
    await grid(g)
    await assistant(g)
    for reason in ("", "Wrong audience"):
        wait = await request(g)
        kept = await preview(g, wait, 10)
        other = await preview(g, wait, who="peer")
        form = await g.press(other, DECLINE, who="peer")
        await g.fill(form, reason, who="peer")
        assert "help does not apply" in channel(g) and reason in channel(g)
        await g.press(kept, APPLY, who=GM)
        private(g)
        assert g.shows("help does not apply")


async def stale(g):
    board = await grid(g)
    wait = await request(g)
    kept = await preview(g, wait)
    board = await edit(g, board, 0, "Marsh", 1)
    fresh = await g.press(kept, APPLY, who=GM)
    assert g.shows("Nothing was saved") and fresh.get(APPLY)[2].disabled
    kept = await g.press(await select(g, fresh), REVEAL, who=GM)
    move = await g.press(await choose(g, board, PICK, 0), MOVE, who=GM)
    board = await g.press(move, TARGET, value="10", who=GM)
    fresh = await g.press(kept, "Confirm", who=GM)
    assert g.shows("Nothing was saved") and fresh.get(APPLY)[2].disabled
    kept = await select(g, fresh, slot=10)
    await g.press(await edit(g, board, 10), "Confirm", who=GM)
    fresh = await g.press(kept, APPLY, who=GM)
    assert g.shows("Nothing was saved") and fresh.get(APPLY)[2].disabled
    assert g.has("im_influence_requests", status="waiting")


async def fate(g):
    await grid(g)
    wait = await request(g)
    kept = await preview(g, wait)
    rolled = await g.press(wait, REROLL, feed=(7, 4))
    earlier = "The request or GM’s answer was for an earlier reading. You may ask again."
    assert earlier in channel(g) and not rolled.get(ASK)[2].disabled
    await g.cmd("help", who=GM)
    assert not g.shows("A player has asked")
    menu = await g.press(await g.cmd("gm panel", who=GM), LIST, who=GM)
    assert "Waiting for a GM" not in menu.get(SELECT)[2].options[0].description
    await g.press(kept, APPLY, who=GM)
    assert g.shows("earlier reading") and g.has("im_influence_requests", status="changed")
    wait = await g.press(rolled, ASK)
    done = await g.press(await preview(g, wait, 10), APPLY, who=GM)
    await g.press(done, ADD)
    assert earlier in channel(g) and "weighed" not in channel(g)
    await earlier_answer(g, "The GM answered privately.")
    await g.press(done, "Post again", who=GM)
    assert g.shows("reading has changed")
    wait = await request(g)
    kept = await preview(g, wait)
    await g.press(await g.cmd("campaign leave"), "Confirm")
    await g.press(kept, APPLY, who=GM)
    assert g.has("im_influence_requests", status="released")
    await g.cmd("sheet", sheet=g.number("Amber"))
    assert g.shows("request closed")


async def earlier_answer(g, decision):
    sheet = await g.cmd("sheet", sheet=g.number("Amber"))
    expected = decision + " · Earlier reading"
    assert g.shows(expected) and "Thorns" not in str(g.line["messages"]) and not g.shows("-12 SL")
    await g.press(sheet, LIST)
    assert g.shows(expected) and "Thorns" not in str(g.line["messages"]) and not g.shows("-12 SL")


async def decisions(g):
    await grid(g)
    form = await g.press(await preview(g, await request(g)), DECLINE, who=GM)
    done = await g.fill(form, "  Wrong audience  ", who=GM)
    declined = "The patron’s help does not apply to this test. Wrong audience"
    assert declined in channel(g) and g.has("im_influence_requests", reason="Wrong audience")
    await g.press(done, ADD)
    assert "earlier reading" in channel(g) and "Wrong audience" not in channel(g)
    await earlier_answer(g, declined)
    confirm = await g.press(await preview(g, await request(g)), REVEAL, who=GM)
    done = await g.press(confirm, "Confirm", who=GM)
    await g.press(done, REROLL, feed=(7, 4))
    assert "earlier reading" in channel(g) and "Adjusted result" not in channel(g)
    await earlier_answer(g, "The GM shared the adjusted result.")
    assert g.shows(declined)


async def elsewhere(g, place):
    await grid(g)
    board = g.ch
    if place == "thread":
        g.at(931, "public_thread", board)
    else:
        await g.cmd("gm channel", target=g.channel(931), who=GM)
        if place == "unlinked":
            await g.cmd("gm channel", link=False, who=GM)
        g.at(931)
    confirm = await g.press(await preview(g, await request(g), 10), REVEAL, who=GM)
    await g.press(confirm, "Confirm", who=GM)
    public = [m for m in g.line["messages"] if not m.get("private") and "post" in m]
    card, = [m for m in public if m["channel"] == 931]
    assert card["kind"] == "edit" and "Thorns -6" in str(card) and "-16 SL" in str(card)
    if place == "unlinked":
        assert public == [card] and g.shows(f"<#{board}>") and g.shows("/patron")
    else:
        edit, notice = [m for m in public if m is not card]
        assert edit["channel"] == notice["channel"] == board
        assert edit["kind"] == "edit" and "Thorns contact -6" in str(edit["embeds"])
        assert notice["kind"] == "channel" and notice["mentions"] == {"parse": []}
        assert notice["content"] == edit["content"] and "Thorns contact -6" in notice["content"]
        assert "Quill" not in str(public) and "Raven" not in str(public)
    await g.press(confirm, "Confirm", who=GM)
    private(g)


async def off(g):
    await grid(g)
    other = await request(g)
    wait = await request(g)
    g.fixture("influence_rate", None)
    gm = await g.press(wait, OPEN, who=GM)
    assert g.shows("Handle the result by hand") and not gm.has(PICK_ROW) and not gm.has(APPLY)
    await g.fill(await g.press(gm, DECLINE, who=GM), "", who=GM)
    assert "help does not apply" in channel(g)
    await g.press(other, WITHDRAW)
    assert g.shows("was withdrawn")
    post = await roll(g)
    assert g.shows("Influence on tests is off") and not post.has(ASK)
    g.fixture("influence_rate", 2)
    await roll(g)


async def ended(g):
    await grid(g)
    waiting = await request(g)
    ready = await preview(g, waiting, 10)
    await g.press(await g.cmd("gm end", who=GM), "Confirm", who=GM)
    await g.press(ready, APPLY, who=GM)
    private(g)
    assert g.has("im_influence_requests", status="released") and not g.shows("Thorns")
    await g.press(waiting, WITHDRAW)
    assert g.shows("request closed")


async def unlinked(g):
    await grid(g)
    done = await g.press(await preview(g, await request(g)), APPLY, who=GM)
    wait = await request(g)
    await g.cmd("gm channel", link=False, who=GM)
    panel = await g.cmd("gm panel", who=GM)
    menu = await g.press(panel, LIST, who=GM)
    assert menu.has(SELECT) and "<#" not in str(g.line["messages"])
    await g.press(menu, SELECT, who=GM, value=menu.get(SELECT)[2].options[0].value)
    assert g.shows("link the test’s channel")
    for post, key in ((wait, OPEN), (done, "Post again")):
        await g.press(post, key, who=GM)
        private(g)
        assert g.shows("link the test’s channel") and not g.shows("/patron")
    await g.press(wait, WITHDRAW)
    assert g.has("im_influence_requests", status="withdrawn") and g.shows("was withdrawn")
    assert any(m["kind"] == "edit" and not m["private"] and not m["content"] for m in g.line["messages"])
    assert WITHDRAW not in channel(g) and OPEN not in channel(g)


async def contest(g):
    await grid(g)
    first = await g.cmd("test", sheet=g.number("Amber"), subject="Spark", opposed=True, feed=(8, 6))
    await g.cmd("answer", contest=g.last("contests", "contest_id"), subject="Spark", who="peer", feed=(4, 2))
    picked = await preview(g, await g.press(first, ASK))
    private(g)
    assert g.shows("Opponent #") and g.shows("+0 SL") and g.shows("final +4 SL")
    assert g.shows("With Influence") and g.shows("final +2 SL")
    await g.press(await g.press(picked, REVEAL, who=GM), "Confirm", who=GM)
    assert "The contest below is compared as rolled. The GM settles it." in channel(g)


async def decline_edit(g):
    board = await grid(g)
    await assistant(g)
    notes = await g.press(board, "Choose a step", value="notes", who=GM)
    picked = await preview(g, await request(g), who="peer")
    form = await g.press(picked, DECLINE, who="peer")
    await edit(g, board, 0, "Marsh", 1)
    await g.press(notes, "GM notes", who=GM)
    assert g.shows("screen was out of date")
    await g.fill(form, "Wrong audience", who="peer")
    assert "help does not apply to this test. Wrong audience" in channel(g)
    form = await g.press(await preview(g, await request(g)), DECLINE, who=GM)
    await g.fill(form, "   ", who=GM)
    assert g.has("im_influence_requests", status="declined", reason="   ") is False
    assert "help does not apply" in channel(g)


async def exercise(g, key):
    await grid(g)
    value = None

    async def reach(g):
        nonlocal value
        if key == ASK:
            return await roll(g)
        wait = await request(g)
        if key in (WITHDRAW, OPEN):
            return wait
        if key in (LIST, SELECT):
            panel = await g.cmd("gm panel", who=GM)
            if key == LIST:
                return panel
            menu = await g.press(panel, LIST, who=GM)
            value = menu.get(SELECT)[2].options[0].value
            return menu
        gm = await g.press(wait, OPEN, who=GM)
        if key == PICK_ROW:
            value = gm.get(PICK_ROW)[2].options[0].value
            return gm
        chosen = await select(g, gm)
        if key in (APPLY, DECLINE, REVEAL):
            return chosen
        if key in ("Confirm", "Back"):
            return await g.press(chosen, REVEAL, who=GM)
        if key == "form":
            return await g.press(chosen, DECLINE, who=GM)
        done = await g.press(chosen, APPLY, who=GM)
        if key == "Post again":
            return done
        sheet = await g.cmd("sheet", sheet=g.number("Amber"))
        if key == "sheet":
            return sheet
        return await g.press(sheet, LIST)

    if key == "form":
        return await five_forms(g, reach, ("Outside the hall",), owner=GM)
    player = key in (ASK, WITHDRAW, "sheet", "View sheet")
    await five(g, reach, LIST if key == "sheet" else key, owner="hero" if player else GM,
               value=(lambda g: value) if key in (SELECT, PICK_ROW) else None)


def register(add):
    add("decisions", decisions)
    for place in ("thread", "linked", "unlinked"):
        add("elsewhere." + place, elsewhere, place)
    for case in (unlinked, contest, decline_edit, play, identical, reveal, race, stale, fate, off, ended):
        add(case.__name__, case)
    add("conditioned", identical, True)
    for name, key in (("ask", ASK), ("withdraw", WITHDRAW), ("open", OPEN), ("pick", PICK_ROW),
                      ("apply", APPLY), ("share", REVEAL), ("confirm", "Confirm"), ("back", "Back"),
                      ("decline", DECLINE), ("form", "form"), ("retry", "Post again"),
                      ("list", LIST), ("select", SELECT), ("sheet", "sheet"), ("return", "View sheet")):
        add("controls." + name, exercise, key)
