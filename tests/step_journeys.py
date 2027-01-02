"""Extended steps on the made-up game's explicit host."""
import __main__ as kit
import asyncio
import discord
from dataclasses import replace
from functools import partial
import json
from unittest import TestCase

from engine.discord import delivery, sheets, step_place, step_preview, steps
from engine.storage import questions
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table.steps import Verdict, checked_ticks
from engine.table.ticks import Many
from engine.table.steps import Control, Finding, Panel, Pending, Preview, Question, Step, Subpage, Target
from engine.text import preferences
from step_screens import enter, sample_game

BOX = Subpage(1, 2)
CARD = Subpage(2, 3, 4)


def order(tx, character):
    trim, = tx.execute("SELECT trim FROM hems WHERE owner=?", (character,)).fetchone()
    return (Step("fringe", "Ends", missing=("Thread",), code=300),
            *(Step(f"pin{i}", f"Pin {i}", available=False, code=i+1) for i in range(9)),
            Step("trim", "Edge", missing=() if trim == "done" else ("Not hemmed",), code=301))


def valid(tx, character, key, detail, page):
    return detail == "" or key in ("trim", "editor") and detail in (BOX, CARD)


def panel(tx, character, key, detail):
    if key == "review":
        return None
    if key == "fringe":
        return Panel((Control("sew", "To edge", after=Target("trim")),
                      Control("no", "Unavailable", to=Target("pin1"))))
    if not detail:
        return Panel((Control("box", "Open", detail=BOX),
                      Control("invalid", "Old card", detail=Subpage(3))))
    if detail == BOX:
        return Panel((Control("card", "Show card", detail=CARD),))
    assert detail == CARD
    field = kit.c.FormField("trim", "Leave bare", caption="Edge")
    options = tuple(replace(field, key=f"pin{i}", caption=f"Pin {i}") for i in range(5))
    return Panel((Control("type", "Type", fields=(*options, field), after=Target("stay")),
                  Control("sew", "Sew"),
                  Control("edit", "To sheet", after=Target("editor")),
                  Control("check", "Check", after=Target("review"))),
                 parent=Target("trim", BOX))


def editor(it, link):
    text, view = sheets.draw(it, link.at.character)
    if link.at.step == "review":
        assert link.target.detail == BOX
    link.attach(view, "Back to card")
    return text, view


async def submit(bot, form, value):
    kit.set_input(form.parts[0][1], value)
    it = kit.interaction(bot)
    assert await form.interaction_check(it)
    await form.on_submit(it)
    return kit.answer(it)


async def path(bot, view, *labels):
    for label in labels:
        _, view = await kit.press(bot, view, label)
    return view


async def check(bot, number):
    limit = 2**63-1
    place = steps.Place(limit, limit, "trim", Subpage(255, 65535, 65535), True, 65535, 65535, 65535, 65534)
    it = kit.interaction(bot)
    view = sheets.Controls(it)
    item = view.add("Test", None)
    step_place.tag(view, it, place)
    assert len(kit.stamped(item.custom_id)) == 100
    channel, parsed = step_place.parse(item.custom_id)
    assert channel == kit.CHANNEL and parsed._replace(step="trim") == place
    for args in ((0,), (256,), ("title",), (1, -1), (1, 1, 65536)):
        with TestCase().assertRaises(ValueError):
            Subpage(*args)
    with sample_game(creation_steps="step_journeys:order", step_view="step_journeys:panel",
                     step_valid="step_journeys:valid", commands=replace(kit.game.commands,
                                                                      step_editor="step_journeys:editor")):
        _, first = await enter(bot, number)
        assert (await path(bot, first, "Unavailable")).place.step == "fringe"
        edge = await path(bot, first, "To edge")
        assert edge.place.step == "trim"
        assert (await path(bot, edge, "Old card")).place.step == "fringe"
        card = await path(bot, edge, "Review", "Next", "11. Edit Edge", "Open", "Show card")
        menu, = [m for m in card.children if getattr(m, "placeholder", "") == "Type"]
        assert menu.max_values == 5 and len(menu.options) == 6
        it = kit.interaction(bot)
        assert await card.interaction_check(it)
        menu._values = ["trim"]
        await menu.callback(it)
        form = kit.answer(it)
        assert [f.key for f, _ in form.parts] == ["trim"]
        _, restored = await kit.stale(bot, form.custom_id, modal=True)
        assert restored.place == card.place
        _, partial = await submit(bot, form, "hidden title")
        assert kit.changes[-1] == (kit.c.Edit("trim", "set", "hidden title"),)
        assert "hidden" not in kit.button(partial, "Back").custom_id
        partial = await path(bot, partial, "Sew")
        assert partial.place.detail == CARD and partial.place.fixing
        text, resume = await kit.press(bot, card, "Back")
        assert "changed" in text and resume.place.step == "fringe" and not resume.place.fixing
        sheet = await path(bot, partial, "To sheet")
        _, restored = await kit.stale(bot, kit.button(sheet, "Back to card").custom_id)
        back = await path(bot, sheet, "Back to card")
        assert restored.place == back.place and back.place.detail == CARD
        parent = await path(bot, back, "Back")
        assert parent.place.detail == BOX and parent.place.fixing
        review = await path(bot, parent, "Back", "Back")
        assert review.place.step == "review" and review.place.page == 1
        review = await path(bot, review, "11. Edit Edge", "Open", "Show card", "Check")
        assert review.place.step == "review" and review.place.page == 1
        assert (await path(bot, review, "Back")).place.step == "trim"
    await previews(bot, number)
    await review_checks(bot, number)
    import screen_regressions
    for case in screen_regressions.FRAME:
        await case(bot, number)


def strip(pending, title, reason=""):
    preview = Preview(Control("apply", "Save", after=Target("stay") if isinstance(pending.value, str) else Target("fringe")),
                      Control("edit", "Edit"), Control("cancel", "Cancel", detail=""),
                      pending=pending, reason=reason, dirty=True)
    return Panel(page=kit.c.Page(title, (), (), "", ()), preview=preview)


def stored(tx, character, question):
    row = tx.execute("SELECT snapshot FROM question_records WHERE character_id=? AND question_id=? "
                     "AND kind='hem' AND status='open' AND user_id=?",
                     (character, question.number, str(kit.USER))).fetchone()
    return json.loads(row[0]) if row else None


def can_preview(tx, character, key, detail, page):
    if isinstance(detail, Question):
        if key != "fringe":
            return False
        if stored(tx, character, detail):
            return True
        row = tx.execute("SELECT status FROM question_records WHERE question_id=? AND character_id=? "
                         "AND user_id=? AND kind='hem'", (detail.number, character, str(kit.USER))).fetchone()
        if row:
            return kit.Msg({"answered": "action_already", "withdrawn": "action_already_cancelled"}.get(
                row[0], "action_expired"))
        return False
    return valid(tx, character, key, detail, page)


def proposals(tx, character, key, detail):
    if isinstance(detail, Question):
        data = stored(tx, character, detail)
        return strip(Pending(data["revision"], detail), data["value"])
    if key != "fringe":
        return None
    rows = tx.execute("SELECT question_id FROM question_records WHERE character_id=? AND kind='hem' "
                      "AND status='open' ORDER BY question_id", (character,))
    return Panel(tuple(Control("look", f"Proposal {n}", detail=Question(n)) for n, in rows))


async def edit_preview(it, at, pending):
    value = pending.value
    if isinstance(value, Question):
        with get_conn(kit.DB) as tx:
            value = stored(tx, at.character, value)["value"]
    await steps.present(it, at._replace(detail=""), strip(Pending(pending.revision, value+"!"), value+"!"))


def apply(call, change):
    data = change.data
    if "question" in data:
        q = data["question"]
        snapshot = stored(call.tx, call.character, Question(q))
        if not snapshot:
            return kit.Outcome("refused", kit.Msg("tuck_flat"))
        assert snapshot["revision"] == data["origin"]
        if data["withdraw"]:
            assert data["control"] == "cancel"
            assert questions.finish(call.tx, q, "withdrawn", call.actor, "cancel")
            return kit.Outcome("done", redraw=("withdrawn",))
        assert questions.finish(call.tx, q, "answered", call.actor, "save")
        value = snapshot["value"]
    else:
        value = data["value"]
    assert data["control"] == "apply" and not data["withdraw"]
    return kit.edit(call, replace(change, fields=(kit.c.Edit("fringe", "set", value),)))


def snapshot():
    with get_conn(kit.DB) as tx:
        return kit.all_rows(tx)


async def previews(bot, number):
    await embedded(bot)
    with sample_game(creation_steps="step_journeys:order", step_view="step_journeys:proposals",
                     step_valid="step_journeys:can_preview", make_change="step_journeys:apply",
                     commands=replace(kit.game.commands, step_edit_preview="step_journeys:edit_preview")):
        _, first = await enter(bot, number)
        at = first.place
        before = snapshot()
        it = kit.interaction(bot)
        await steps.present(it, at, strip(Pending(at.revision, "navy"), "navy", "Too short"))
        text, view = kit.answer(it)
        assert "Too short" in text and kit.button(view, "Save").disabled
        text, leave = await kit.press(bot, view, "Back")
        assert "before leaving" in text and kit.button(leave, "Save").disabled
        text, edited = await kit.press(bot, await path(bot, leave, "Keep editing"), "Edit")
        assert "navy!" in text and not kit.button(edited, "Save").disabled
        custom = kit.button(edited, "Save").custom_id
        assert "navy" not in custom and "Unsaved changes were lost" in (await kit.stale(bot, custom))[0]
        for labels in (("Back", "Discard"), ("Cancel",)):
            result = await path(bot, edited, *labels)
            assert result.place == at and not any(getattr(b, "label", None) == "Save" for b in result.children)
            assert "already cancelled" in (await kit.press(bot, edited, "Save"))[0]
            it = kit.interaction(bot)
            await steps.present(it, at, strip(Pending(at.revision, "navy!"), "navy!"))
            _, edited = kit.answer(it)
        assert before == snapshot()
        current = await path(bot, edited, "Back", "Save")
        assert kit.query(f"SELECT fringe FROM hems WHERE owner={number}") == [("navy!",)]
        assert current.place.revision == at.revision+1
        with get_conn(kit.DB) as conn, one_tx(conn) as tx:
            def ask(value):
                terms = json.dumps(dict(value=value, revision=current.place.revision))
                return questions.ask(tx, "hem", terms, "owner", user=str(kit.USER), character=number)
            original, other, cancel = ask("rose"), ask("linen"), ask("plain")
        before = snapshot()
        _, first = await enter(bot, number)
        stored_view = await path(bot, first, f"Proposal {original}")
        second = await path(bot, first, f"Proposal {other}")
        text, reopened = await kit.stale(bot, kit.button(stored_view, "Save").custom_id)
        assert "rose" in text and "linen" not in text and snapshot() == before
        copy = await path(bot, first, f"Proposal {cancel}")
        await path(bot, copy, "Back", "Discard")
        await kit.press(bot, copy, "Save")
        assert kit.query(f"SELECT fringe FROM hems WHERE owner={number}") == [("navy!",)]
        assert "plain" not in (await kit.stale(bot, kit.button(copy, "Save").custom_id))[0]
        await path(bot, reopened, "Save")
        assert kit.query(f"SELECT fringe FROM hems WHERE owner={number}") == [("rose",)]
        after = snapshot()
        assert "already saved" in (await kit.press(bot, edited, "Save"))[0]
        for stale in (second, stored_view):
            assert "changed" in (await kit.press(bot, stale, "Save"))[0]
        assert after == snapshot()
        assert kit.query("SELECT status FROM question_records WHERE kind='hem' ORDER BY question_id") == [
            ("answered",), ("open",), ("withdrawn",)]


async def embedded(bot):
    """The host can keep its own card and writer without gaining a second exit."""
    before = snapshot()
    claim = step_preview.Claim()
    live = Preview(Control("apply", "Sew"), cancel=Control("cancel", "Cancel"),
                   pending=Pending(0, "blue"), exit="close", back=False)
    card = kit.announcer.View()
    card.private_control = partial(claim.private, lang="en")

    async def cancel(it):
        await kit.replies.private(it, "Left")
        claim.finish(cancelled=True)

    async def save(it):
        raise AssertionError("Cancelled changes reached the writer")

    step_preview.strip(card, live, "en", save=save, cancel=cancel, embedded=True)
    assert [item.label for item in card.children] == ["Sew", "Cancel"]
    assert (await kit.press(bot, card, "Cancel"))[0] == "Left"
    assert "already cancelled" in (await kit.press(bot, card, "Sew"))[0]
    stored = Preview(live.save, pending=Pending(0, Question(1)), dirty=True, reason="Too short")
    ask = kit.announcer.View()
    lines = step_preview.strip(ask, stored, "en", save=save, turn=save, discard=cancel,
                               leaving=True, embedded=True)
    assert kit.button(ask, "Sew").disabled and "before leaving" in lines[-1]
    assert snapshot() == before


def findings(tx, character, key, detail):
    if key != "review":
        current = panel(tx, character, key, detail)
        if detail == CARD:
            field = kit.c.FormField("trim", "Leave bare", caption="Edge")
            submit = Control("type", "Complete edge", fields=(field,), after=Target("review"))
            return replace(current, controls=(*current.controls, submit), jumps=("fringe",))
        return current
    done = tx.execute("SELECT trim FROM hems WHERE owner=?", (character,)).fetchone()[0] == "done"
    repeated = kit.Msg("steps_review")
    entries = [Finding(f"check{i}", f"Thread {i}", Target("fringe")) for i in range(10)]
    entries.append(Finding("ends", repeated, Target("fringe")))
    if not done:
        entries.append(Finding("edge", repeated, Target("trim", CARD)))
    entries.extend((Finding("hint", "Hand sewn", reason=kit.Msg("keep_spool")),
                    Finding("hold", "Silk", Target("trim"), "Wait for dye", disabled=True),
                    Finding("gone", "Retired", Target("absent")),
                    Finding("tab", "Sheet", Target("editor", BOX))))
    extras = tuple(Control(str(i), f"Extra {i}", to=Target("fringe")) for i in range(18))
    return Panel(extras, findings=tuple(entries), finish=Control("close", "Complete", disabled=not done))


async def review_checks(bot, number):
    with sample_game(creation_steps="step_journeys:order", step_view="step_journeys:findings",
                     step_valid="step_journeys:valid", commands=replace(kit.game.commands,
                                                                      step_editor="step_journeys:editor")):
        with get_conn(kit.DB) as tx:
            preferences.set_language(tx, kit.USER, "zh")
        _, first = await enter(bot, number)
        localized = await path(bot, first, "检查", "下一页")
        assert (await path(bot, localized, "12. 修改检查")).place.detail == CARD
        with get_conn(kit.DB) as tx:
            preferences.set_language(tx, kit.USER, "en")
        _, first = await enter(bot, number)
        page = await path(bot, first, "Review")
        assert kit.button(page, "Complete").disabled
        overflow = page
        while not kit.button(overflow, "More choices ›").disabled:
            overflow = await path(bot, overflow, "More choices ›")
        assert kit.button(overflow, "10. Edit Thread 9") and kit.button(overflow, "Extra 17")
        text, later = await kit.press(bot, overflow, "Next")
        assert "Keep this spool." in text and "Wait for dye" in text and "no longer available" in text
        assert not any("Hand sewn" in b.label for b in later.children if isinstance(b, discord.ui.Button))
        assert kit.button(later, "14. Edit Silk").disabled and kit.button(later, "15. Edit Retired").disabled
        assert (await path(bot, later, "11. Edit Review")).place.step == "fringe"
        tab = await path(bot, later, "16. Edit Sheet")
        back = await path(bot, tab, "Back to card")
        assert back.place.page == 1 and back.place.step == "review"
        _, recovered = await kit.stale(bot, kit.button(back, "12. Edit Review").custom_id)
        edge = await path(bot, recovered, "12. Edit Review", "Sew")
        assert edge.place.detail == CARD and edge.place.fixing
        jump, = [item for item in edge.children if isinstance(item, discord.ui.Select) and item.row == 3]
        it = kit.interaction(bot)
        assert await edge.interaction_check(it)
        jump._values = ["fringe"]
        await jump.callback(it)
        _, linked = kit.answer(it)
        assert linked.place.step == "fringe" and linked.place.fixing
        back = await path(bot, linked, "Back")
        assert back.place.step == "review" and back.place.page == 1
        edge = await path(bot, back, "12. Edit Review")
        form = await kit.press(bot, edge, "Complete edge")
        text, fixed = await submit(bot, form, "done")
        assert fixed.place.step == "review" and fixed.place.page == 1
        assert text.count("**Review**") == 1 and not kit.button(fixed, "Complete").disabled
        assert kit.button(fixed, "13. Edit Silk").disabled
        assert (await path(bot, fixed, "Back")).place.step == "trim"
        closed = await path(bot, fixed, "Complete")
        assert closed.place.revision == fixed.place.revision+1


def tick_order(tx, number):
    return (*kit.order(tx, number), *(Step(f"tail{i}", f"Tail {i}") for i in range(25)))


def swatches(tx, number, key, detail):
    if key != "fringe":
        return None
    fringe, trim = tx.execute("SELECT fringe, trim FROM hems WHERE owner=?", (number,)).fetchone()
    options = tuple(kit.c.Entry(str(i), f"Spool {i}") for i in range(29))
    return Panel((Control("first", "Thread", choices=options, many=Many(3, ticked=tuple(fringe.split()))),
                  Control("last", "Trim", choices=options[:3], many=Many(1, ticked=tuple(trim.split()))),
                  Control("leave", "Leave", to=Target("review")),
                  Control("again", "Again", detail="")))


def match(tx, number, key, picks):
    if set(picks["first"]).intersection(picks["last"]):
        return Verdict(blocked="Use different spools")
    return Verdict(("Loose ends",) if picks["last"] else ())


def sew(call, change):
    panel = swatches(call.tx, call.character, "fringe", "")
    picks, issue = checked_ticks(call.tx, panel, change, "tuck_flat")
    if issue:
        return issue
    fields = tuple(kit.c.Edit(field, "set", " ".join(picks[k])) for field, k in
                   (("fringe", "first"), ("trim", "last")))
    return kit.edit(call, replace(change, fields=fields))


async def ticks(bot, number):
    def menus(view):
        return [item for item in view.children if isinstance(item, discord.ui.Select) and item.row < 3]

    async def tick(view, row, *keys):
        select = menus(view)[row]
        it = kit.interaction(bot)
        assert await view.interaction_check(it)
        select._values = ["e:" + key for key in keys]
        await select.callback(it)
        return kit.answer(it)

    async def jump(view, key):
        item, = [c for c in view.children if c.row == 3]
        it = kit.interaction(bot)
        assert await view.interaction_check(it)
        item._values = [key]
        await item.callback(it)
        return kit.answer(it)

    with sample_game(operations=(*kit.game.operations, "step_ticks"), step_commits=("take",),
                     creation_steps="step_journeys:tick_order",
                     step_view="step_journeys:swatches", step_ticks="step_journeys:match",
                     make_change="step_journeys:sew"):
        before = snapshot()
        with get_conn(kit.DB) as tx:
            panel = swatches(tx, number, "fringe", "")
            for groups in ({"first": ["2"]}, {"first": ["2"], "third": []},
                           {"first": ["2", "2"], "last": []}, {"first": ["29"], "last": []},
                           {"first": ["0", "1", "2", "3"], "last": []}, {"first": ["1"], "last": ["1"]}):
                data = dict(control="take", step="fringe", ticks=groups)
                change = kit.c.Change("step", number, (), "", data)
                assert checked_ticks(tx, panel, change, "tuck_flat")[1].status == "refused"
        text, start = await enter(bot, number)
        assert kit.button(start, "Take").disabled
        assert [len(m.options) for m in menus(start)] == [25, 4]
        assert "Spool 28" in text and "Spool 24" in menus(start)[0].placeholder
        _, first = await tick(start, 0, "0", "4")
        _, both = await tick(first, 1, "27")
        _, more = await kit.press(bot, both, "More choices ›")
        text, clash = await tick(more, 0, "0")
        assert "Use different spools" in text and kit.button(clash, "Take").disabled
        text, ok = await tick(clash, 0, "1")
        assert "Loose ends" in text and kit.button(ok, "Take").style == discord.ButtonStyle.success
        text, reset = await tick(ok, 0, "1", "2")
        assert "At most 1" in text and [o.default for o in menus(reset)[0].options] == [False, True, False]
        assert menus(reset)[0].custom_id != menus(ok)[0].custom_id
        _, empty = await tick(reset, 0)
        assert not any(o.default for o in menus(empty)[0].options)
        _, ready = await kit.press(bot, (await tick(empty, 0, "1"))[1], "‹ Earlier choices")
        assert menus(ready)[1].options[2].default and menus(ready)[0].options[4].default
        for item in (menus(start)[0], kit.button(ready, "Take")):
            text, restored = await kit.stale(bot, item.custom_id)
            assert "Screen reopened" in text and kit.button(restored, "Take").disabled
            assert ("Unsaved ticks" in text) == (item is kit.button(ready, "Take"))
        # 7844727a marked both clean and dirty tick steps with b, like the picker.
        prefix, suffix = kit.button(ready, "Take").custom_id.rsplit(":", 1)
        assert suffix.startswith("d")
        text, legacy = await kit.stale(bot, prefix + ":b" + suffix[1:])
        assert "Unsaved ticks" in text and "filters" not in text and kit.button(legacy, "Take").disabled
        _, other = await tick(restored, 0, "3")
        assert snapshot() == before
        _, saved = await kit.press(bot, ready, "Take")
        assert saved.place.step == "fringe" and kit.button(saved, "Take").disabled
        assert kit.query(f"SELECT fringe,trim FROM hems WHERE owner={number}") == [("0 4 27", "1")]
        assert kit.query(f"SELECT count(*) FROM events WHERE character_id={number}") == [(1,)]
        after = snapshot()
        text, fresh = await kit.press(bot, other, "Take")
        assert "The sheet changed" in text and menus(fresh)[0].options[0].default
        assert snapshot() == after

        # Queue both callbacks before either gets the message. The tick wins, even
        # though the sheet revision alone still authorizes the old Next.
        menu, onward = menus(saved)[0], kit.button(saved, "Next: Edge")
        assert not onward.disabled
        menu._values = ["e:2", "e:4"]
        one, two = (kit.on_private_button(kit.interaction(bot), c) for c in (menu, onward))
        async with delivery.edit_lock(kit.DB, kit.CHANNEL, 4243):
            pending = []
            for it, item in ((one, menu), (two, onward)):
                it.message.id = 4243
                delivery.watch(it, control=True)
                assert await saved.interaction_check(it)
                pending.append(asyncio.create_task(item.callback(it)))
            await asyncio.sleep(0)
            assert not any(task.done() for task in pending)
        await asyncio.gather(*pending)
        assert "wasn't applied" in kit.answer(two)[0] and not two.edited
        changed, = one.edited
        assert "unsaved until" in changed["content"]
        _, turned = await jump(changed["view"], "more")
        assert menus(turned)[0].options[2].default and menus(turned)[1].options[2].default
        _, returned = await jump(turned, "back")
        text, edge = await jump(returned, "1")
        assert edge.place.step == "trim" and "Ends · Your saved choices are unchanged." in text
        assert "Thread · Ticked but not taken — Spool 2" in text
        assert "Thread · Unticked but not saved — Spool 0" in text
        assert snapshot() == after
