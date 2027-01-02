"""Race, recovery and composition checks on the same two offline screens."""
import __main__ as kit
import asyncio
from dataclasses import replace
import json
from unittest import TestCase
from unittest.mock import patch

import step_journeys as j
from step_screens import enter, sample_game
import tick_screens as loom

from engine.discord import confirm, picker, pick_controls, replies, sheets, step_place, steps, tick_menu
from engine.storage import questions
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table.steps import Control, Finding, Panel, Pending, Question, Subpage, Target
from engine.table.ticks import Many, checked


async def held(bot, view, item, other):
    """Suspend the real private edit while another press arrives on the same edition."""
    it = kit.on_private_button(kit.interaction(bot), item)
    it.message.id = 123
    started, release = asyncio.Event(), asyncio.Event()
    original = it.response.edit_message

    async def pause(**options):
        started.set()
        await release.wait()
        return await original(**options)

    it.response.edit_message = pause
    assert await view.interaction_check(it)
    task = asyncio.create_task(item.callback(it))
    second = None
    before = kit.saved()
    try:
        await asyncio.wait_for(started.wait(), 3)
        competing = kit.on_private_button(kit.interaction(bot), kit.button(view, other))
        competing.message.id = 123
        if await view.interaction_check(competing):
            second = asyncio.create_task(kit.button(view, other).callback(competing))
            await asyncio.sleep(0)
            assert kit.saved() == before, "competing Save wrote during Discard"
            await asyncio.wait_for(asyncio.shield(second), 2)
        _, rejected = kit.answer(competing)
        assert rejected is None and competing.response.calls[0][0] == "send_message", "overlapping press accepted"
    finally:
        release.set()
        await task
        if second:
            await second
    return kit.answer(it)[1]


def reset_loom(number):
    with get_conn(kit.DB) as tx, tx:
        tx.execute("INSERT INTO tucks(owner,colour) VALUES (?, 'skein:')", (number,))


async def overlap(bot, number):
    reset_loom(number)
    _, first = await loom.opened(bot, number)
    menu = loom.menu(first)
    menu._values = ["e:reel-1"]
    next_view = await held(bot, first, menu, "Next")
    assert loom.ticked(next_view) == ["reel-1"]
    assert (await kit.press(bot, first, "Wind"))[1] is None
    _, second = await kit.press(bot, next_view, "Next")
    _, last = await loom.tick(bot, second, "reel-30")
    assert (await kit.press(bot, last, "Wind"))[0] == "Wound: reel-1, reel-30"


async def undelivered(bot, view, item):
    it = kit.on_private_button(kit.interaction(bot), item)
    assert await view.interaction_check(it)
    with patch.object(replies, "send_parts", return_value=None) as send:
        await item.callback(it)
        assert send.await_count >= 2  # edit and fresh fallback, possibly followed by a delivery note


async def failed_send(bot, number):
    reset_loom(number)
    for retry in ("Next", "Wind", "Cancel", "tick"):
        _, view = await loom.opened(bot, number)
        menu = loom.menu(view)
        menu._values = ["e:reel-1"]
        await undelivered(bot, view, menu)
        if retry == "tick":
            _, again = await loom.tick(bot, view, "reel-1")
            assert loom.ticked(again) == ["reel-1"]
        else:
            text, _ = await kit.press(bot, view, retry)
            assert {"Next": "2/3", "Wind": "Wound: none", "Cancel": "The loom."}[retry] in text, (retry, text)

    _, view = await loom.opened(bot, number)
    reset_loom(number)  # Save must now redraw the current choice without writing
    before = loom.rows(number)
    for label in ("Wind", "Cancel"):
        item = kit.button(view, label)
        await undelivered(bot, view, item)
        with patch.object(replies, "send_parts", side_effect=OSError), TestCase().assertRaises(OSError):
            await kit.press(bot, view, label)
    assert (await kit.press(bot, view, "Cancel"))[0] == "The loom."
    assert (await kit.press(bot, view, "Next"))[1] is None
    assert loom.rows(number) == before


async def copies(bot, number):
    reset_loom(number)
    _, a = await loom.opened(bot, number)
    _, a = await loom.tick(bot, a, "reel-1")
    drafts = []
    for _ in range(5):
        _, b = await loom.opened(bot, number)
        drafts.append((await loom.tick(bot, b, "reel-2"))[1])
    form = await kit.press(bot, drafts[-1], "Search")
    kit.set_input(form.words, "spindle")
    await kit.press(bot, a, "Wind")
    it = kit.interaction(bot)
    await form.on_submit(it)
    for text, view in (await kit.press(bot, drafts[0], "Next"), await loom.tick(bot, drafts[1], "reel-3"),
                       await kit.chosen(bot, drafts[2], "c:silk"), await kit.press(bot, drafts[3], "Clear ticks"),
                       kit.answer(it)):
        assert "Something changed" in text and loom.ticked(view) == ["reel-1"], "draft adopted newer revision"
    assert loom.rows(number)[-1] == ("skein:reel-1",)


async def removed(bot, number):
    reset_loom(number)
    with patch.dict(kit.SHELF, clear=True):
        kit.SHELF.update({str(i): ("x"*59+str(i), "cotton") for i in range(51)})
        _, first = await loom.opened(bot, number)
        _, view = await loom.tick(bot, first, "1")
        _, second = await kit.press(bot, view, "Next")
        del kit.SHELF["1"]
        before = loom.rows(number)
        text, _ = await kit.press(bot, second, "Wind")
        assert "No longer on the list, so not ticked: 1" in text, "removed key was trimmed"
        assert before == loom.rows(number)


async def changed_menu(bot, number):
    with patch.dict(kit.SHELF), patch.dict(loom.LIMITS):
        _, first = await loom.opened(bot, number)
        _, view = await loom.tick(bot, first, "reel-1")
        del kit.SHELF["reel-2"]
        text, current = await loom.tick(bot, view, "reel-2")
        assert "reel-2" in text and loom.ticked(current) == ["reel-1"], "vanished selection replaced valid ticks"
        _, view = await loom.tick(bot, current, "reel-1", "reel-3", "reel-4", "reel-7")
        loom.LIMITS["most"] = 1
        text, current = await loom.tick(bot, view, "reel-5", "reel-6")
        assert "At most 1" in text and loom.ticked(current) == ["reel-1", "reel-3", "reel-4", "reel-7"]
        _, current = await loom.tick(bot, current, "reel-1", "reel-4")
        assert loom.ticked(current) == ["reel-1", "reel-4"]


async def zero(bot, number):
    assert checked(Many(0)).most == 0


async def bounds(bot, number):
    view = sheets.Controls(kit.interaction(bot))
    options = [(str(i), str(i), "") for i in range(26)]
    with TestCase().assertRaisesRegex(ValueError, "25"):
        tick_menu.menu(view, options, Many(2), (), "Rows", None)
    assert checked(Many(0)).most == 0
    with get_conn(kit.DB) as tx, tx:
        tx.execute("INSERT INTO tucks(owner,colour) VALUES (?, 'skein:reel-1')", (number,))
    with patch.dict(loom.LIMITS, most=0):
        _, first = await loom.opened(bot, number)
        assert kit.button(first, "Wind").disabled
        _, empty = await loom.tick(bot, first)
        assert loom.menu(empty).disabled and not kit.button(empty, "Wind").disabled
        assert (await kit.press(bot, empty, "Wind"))[0] == "Wound: none"


async def clean_restart(bot, number):
    _, clean = await loom.opened(bot, number)
    with get_conn(kit.DB) as tx, tx:
        tx.execute("INSERT INTO tucks(owner,colour) VALUES (?, 'skein:reel-4')", (number,))
    text, _ = await loom.restored(bot, kit.button(clean, "Wind").custom_id)
    assert "were cleared" not in text, "a clean picker claimed lost ticks"
    limit = 2**63-1
    with get_conn(kit.DB) as tx, tx:
        tx.execute("INSERT INTO characters(character_id,owner,name,variant) VALUES (?,?, 'Last','tucked')",
                   (limit, str(kit.USER)))
    _, clean = await loom.opened(bot, limit)
    _, dirty = await loom.tick(bot, clean, "reel-1")
    for view in (clean, dirty):
        text, _ = await loom.restored(bot, kit.button(view, "Wind").custom_id)
        assert ("were cleared" in text) == (view is dirty)


async def typed(bot, number):
    before = loom.rows(number)
    added = ()

    async def type_it(it, character, resume):
        await resume(it, added)
    host = replace(picker.HOSTS["loom"], type_it=type_it)
    with patch.dict(picker.HOSTS, loom=host):
        _, view = await loom.opened(bot, number)
        _, view = await loom.tick(bot, view, "reel-2")
        _, again = await kit.press(bot, view, "Type it")
        assert loom.ticked(again) == ["reel-2"]
        added = ("reel-3",)
        _, again = await kit.press(bot, again, "Type it")
        for added in (("unknown",), ("reel-4", "reel-5", "reel-6")):
            text, again = await kit.press(bot, again, "Type it")
            assert ("unknown" in text or "At most 4" in text) and loom.ticked(again) == ["reel-2", "reel-3"]
        assert loom.rows(number) == before
        reset_loom(number)
        added = ("reel-4",)
        text, again = await kit.press(bot, again, "Type it")
        assert "Showing the saved choice (0)" in text and not loom.ticked(again)

    moves = []

    async def moved(it, there):
        moves.append(there)

    view = sheets.Controls(kit.interaction(bot))
    spot = picker.Spot(words="loom")
    _, choices = pick_controls.embedded(view, spot, [("a", "Red", ""), ("b", "Blue", "")], "Colours",
                                 moved, row=1, move=moved, pages=2, labels=("Prev", "More"), turns_row=3,
                                 clear_label="Reset", many=Many(2), ticked=("a",))
    assert choices.options[0].default and kit.button(view, "Prev").disabled
    choices._values = []
    await choices.callback(kit.interaction(bot))
    await kit.button(view, "More").callback(kit.interaction(bot))
    await kit.button(view, "Reset").callback(kit.interaction(bot))
    assert moves == [[], spot._replace(page=1), picker.Spot()]
    page = pick_controls.page_menu(view, [(str(i), str(i), "") for i in range(26)], "Rows", moved, row=0,
                            spot=spot, move=moved, labels=("Prev", "More"), position=lambda p, n: f" {p}/{n}")
    assert page.placeholder == "Rows 1/2"
    page._values = [page.options[-1].value]
    await page.callback(kit.interaction(bot))
    assert moves[-1] == spot._replace(page=1)


def game(panel="step_journeys:proposals", **commands):
    hooks = dict(step_edit_preview="step_journeys:edit_preview", step_editor="step_journeys:editor")
    return sample_game(creation_steps="step_journeys:order", step_view=panel,
                       step_valid="step_journeys:can_preview", make_change="step_journeys:apply",
                       commands=replace(kit.game.commands, **(hooks | commands)))


async def live(bot, number):
    with game():
        _, first = await enter(bot, number)
        it = kit.interaction(bot)
        await steps.present(it, first.place, j.strip(Pending(first.place.revision, "sky"), "sky"))
        view = kit.answer(it)[1]
        leave = await j.path(bot, view, "Back")
        before = j.snapshot()
        await held(bot, leave, kit.button(leave, "Discard"), "Save")
        assert (await kit.press(bot, view, "Save"))[1] is None
        assert j.snapshot() == before


async def failed_live(bot, number):
    with game():
        _, first = await enter(bot, number)
        it = kit.interaction(bot)
        await steps.present(it, first.place, j.strip(Pending(first.place.revision, "fog"), "fog"))
        view = kit.answer(it)[1]
        leave = await j.path(bot, view, "Back")
        await undelivered(bot, leave, kit.button(leave, "Discard"))
        with patch.object(replies, "send_parts", side_effect=OSError), TestCase().assertRaises(OSError):
            await kit.press(bot, view, "Cancel")
        # A refused write can be tried again. A committed write with a lost receipt cannot.
        with patch.object(j, "apply", return_value=kit.Outcome("refused", kit.Msg("tuck_flat"))), \
                patch.object(replies, "private", return_value=None):
            await kit.button(view, "Save").callback(await admitted(bot, view))
        with patch.object(replies, "private", return_value=None):
            await kit.button(view, "Save").callback(await admitted(bot, view))
        assert kit.query(f"SELECT fringe FROM hems WHERE owner={number}") == [("fog",)]
        before = j.snapshot()
        assert "already" in (await kit.press(bot, view, "Save"))[0]
        assert j.snapshot() == before


async def admitted(bot, view):
    it = kit.interaction(bot)
    assert await view.interaction_check(it)
    return it


async def question(bot, number, offset=0):
    with get_conn(kit.DB) as conn, one_tx(conn) as tx:
        revision, = tx.execute("SELECT revision FROM characters WHERE character_id=?", (number,)).fetchone()
        terms = json.dumps(dict(value="rose", revision=revision+offset))
        q = questions.ask(tx, "hem", terms, "owner", user=str(kit.USER), character=number)
    _, first = await enter(bot, number)
    return q, await j.path(bot, first, f"Proposal {q}")


async def press(bot, view, label):
    it = kit.interaction(bot)
    assert await view.interaction_check(it)
    await kit.button(view, label).callback(it)
    return kit.answer(it)


async def stale_question(bot, number):
    with game():
        for route in ((), ("Back",)):
            q, view = await question(bot, number, -1)
            assert kit.button(view, "Save").disabled and kit.button(view, "Edit").disabled
            before = kit.saved()[0]
            text, result = await press(bot, await j.path(bot, view, *route), "Discard" if route else "Cancel")
            assert "Withdrawn" in text and "Stitched" not in text, "stale withdrawal trapped the owner"
            assert not result.place.detail and kit.saved()[0] == before
            assert kit.query(f"SELECT status FROM question_records WHERE question_id={q}") == [("withdrawn",)]


async def closed(bot, number):
    with game():
        q, first = await question(bot, number)
        _, other = await kit.stale(bot, kit.button(first, "Save").custom_id)
        await press(bot, first, "Cancel")
        for label in ("Edit", "Save", "Back"):
            text, _ = await kit.press(bot, other, label)
            assert "already cancelled" in text and "reopened" not in text
        text, _ = await kit.stale(bot, kit.button(other, "Save").custom_id)
        assert "already cancelled" in text and "reopened" not in text


def editor_exit(tx, character, key, detail):
    panel = j.proposals(tx, character, key, detail)
    if isinstance(detail, Question):
        p = panel.preview
        return replace(panel, preview=replace(p, save=replace(p.save, after=Target("editor")),
                                              cancel=replace(p.cancel, detail=None, to=Target("editor"))))
    return panel


async def exit_to_editor(bot, number):
    with game("screen_regressions:editor_exit"):
        for label in ("Cancel", "Save"):
            _, view = await question(bot, number)
            text, editor = await press(bot, view, label)
            assert "Back to card" in [getattr(i, "label", "") for i in editor.children], "editor exit lost"
            assert not (await j.path(bot, editor, "Back to card")).place.detail


async def renew(bot, number):
    with game("step_journeys:panel"):
        _, first = await enter(bot, number)
        card = await j.path(bot, first, "Review", "Next", "11. Edit Edge", "Open", "Show card")
        link = steps.EditorLink(card.place._replace(editor=Target("editor")), kit.CHANNEL)
        with get_conn(kit.DB) as tx, tx:
            tx.execute("UPDATE characters SET revision=revision+1 WHERE character_id=?", (number,))
        view = sheets.Controls(kit.interaction(bot))
        link.renew(card.place.revision+1).attach(view, "Return")
        returned = await j.path(bot, view, "Return")
        assert returned.place.detail == j.CARD and returned.place.review_page == 1
        assert "changed" in (await kit.press(bot, card, "Back"))[0]


async def unavailable(bot, number):
    with game("step_journeys:panel"):
        text, first = await enter(bot, number)
        assert kit.button(first, "Unavailable").disabled and "no longer available" in text, "enabled invalid link"


async def unknown(bot, number):
    with game("step_journeys:panel"):
        _, first = await enter(bot, number)
        for bad in (dict(code=65535), dict(detail=Subpage(9)), dict(window=65535), dict(page=65535)):
            address = step_place.address(first.place._replace(**bad))
            custom = f"screen:jstep:{kit.CHANNEL}:{number}:{address}:abcd"
            text, _ = await kit.stale(bot, custom)
            assert "reopened" not in text and "no longer available" in text, "invalid target claimed reopen"


async def addresses(bot, number):
    at = steps.Place(number, 1, "trim", code=4)
    for bad in (dict(revision=2**63), dict(fixing=True, review_page=-1), dict(code=0, detail=j.CARD),
                dict(page=-1), dict(window=65536), dict(code=0, detail=Question(1)),
                dict(code=None, step="review", detail="old")):
        with TestCase().assertRaises(ValueError):
            step_place.address(at._replace(**bad))
    assert not step_place.parse("screen:jstep:1:2:trim..1.0.0.65536:abcd")


async def jumps(bot, number):
    with TestCase().assertRaisesRegex(ValueError, "Panel.jumps"):
        Panel(jumps=tuple(str(i) for i in range(26)))


async def review_preview(bot, number):
    with game("step_journeys:panel"):
        _, first = await enter(bot, number)
        review = await j.path(bot, first, "Review")
        with TestCase().assertRaisesRegex(ValueError, "Review.*preview"):
            await steps.present(kit.interaction(bot), review.place, j.strip(Pending(first.place.revision, "x"), "x"))


async def finish_menu(bot, number):
    with TestCase().assertRaisesRegex(ValueError, "Panel.finish"):
        Panel(findings=(), finish=Control("close", "Finish", choices=(kit.c.Entry("a", "A"),)))

async def action(it, at, key, pending):
    if key == "bio":
        field = kit.c.FormField("trim", "Leave bare", caption="Edge")
        await it.response.send_modal(steps.Inputs(it, at, Control(key, "Enter edge", fields=(field,))))
    elif key == "convert":
        await steps.change_step(it, at, key, after=Target("trim"))
    else:
        await replies.screen(it, key)


def actions(tx, character, key, detail):
    if key == "review":
        return Panel(findings=(Finding("bio", "Name", action=True), Finding("convert", "Convert", action=True)),
                     finish=Control("confirm", "Complete", host=True))
    return j.panel(tx, character, key, detail)


async def review_write(bot, number):
    terms = {"lengths": [3, 4], "trim": "blue"}
    free = confirm.guarded(terms, "Complete")
    assert free.cancel is None and free.accept.custom_id.startswith(free.quote)
    cost = confirm.guarded(terms, "Cut", cancel="Back")
    assert cost.cancel.label == "Back" and cost.accept.style.name == "danger"
    cost.require(dict(reversed(terms.items())))
    terms["lengths"].reverse()
    for guard in (free, cost):
        with TestCase().assertRaises(confirm.TermsChanged):
            guard.require(terms)
    with sample_game(creation_steps="step_journeys:order", step_view="step_journeys:panel",
                     step_valid="step_journeys:valid"):
        _, first = await enter(bot, number)
        page = await j.path(bot, first, "Review", "Next")
        it = kit.interaction(bot)
        assert await page.interaction_check(it)
        await steps.change_step(it, page.place, "convert", after=Target("trim"))
        target = kit.answer(it)[1]
        assert target.place.fixing and target.place.review_page == 1, "Review write lost its return"


async def fixes(bot, number):
    with sample_game(creation_steps="step_journeys:order", step_view="screen_regressions:actions",
                     step_valid="step_journeys:valid",
                     commands=replace(kit.game.commands, step_action="screen_regressions:action")):
        _, first = await enter(bot, number)
        review = await j.path(bot, first, "Review")
        modal = await kit.press(bot, review, "1. Edit Name")
        assert modal.form_key == "bio"
        assert (await kit.press(bot, review, "Complete"))[0] == "confirm"
        result = await j.path(bot, review, "2. Edit Convert")
        assert result.place.fixing and result.place.step == "trim"
        assert (await j.path(bot, result, "Back")).place.step == "review"
        assert "changed" in (await kit.press(bot, review, "1. Edit Name"))[0]


async def optional(bot, number):
    with game(step_edit_preview=None, step_action="screen_regressions:action", step_host="step_screens:host"):
        _, first = await enter(bot, number)
        panel = j.strip(Pending(first.place.revision, "gold"), "gold")
        with TestCase().assertRaisesRegex(ValueError, "Preview.save"):
            replace(panel.preview, save=Control("browse", "Browse", picker="loom"))
        panel = replace(panel, controls=(Control("other", "Other", host=True),),
                        preview=replace(panel.preview, edit=None, cancel=None, exit="clear"))
        it = kit.interaction(bot)
        await steps.present(it, first.place, panel)
        view = kit.answer(it)[1]
        assert kit.button(view, "Sheet") and (await kit.press(bot, view, "Other"))[0] == "other"
        assert not any(b.label in ("Edit", "Cancel") for b in view.children)
        custom = kit.button(view, "Save").custom_id
        assert "Unsaved changes were lost" in (await kit.stale(bot, custom))[0]
        prompt = await j.path(bot, view, "Back")
        assert kit.button(prompt, "Sheet")
        kept = await j.path(bot, prompt, "Keep editing")
        assert kit.button(kept, "Other")
        assert (await kit.press(bot, await j.path(bot, kept, "Back"), "Discard"))[0] == "clear"


async def missing_hook_loss(bot, number):
    with game():
        _, first = await enter(bot, number)
        it = kit.interaction(bot)
        await steps.present(it, first.place, j.strip(Pending(first.place.revision, "x"), "x"))
        custom = kit.button(kit.answer(it)[1], "Save").custom_id
    with game(step_edit_preview=None):
        assert "Unsaved changes were lost" in (await kit.stale(bot, custom))[0], "live loss not named"


async def hook(bot, number):
    with game(step_edit_preview=None):
        _, first = await enter(bot, number)
        with TestCase().assertRaisesRegex(ValueError, "step_edit_preview"):
            await steps.present(kit.interaction(bot), first.place, j.strip(Pending(first.place.revision, "x"), "x"))


async def lowered(bot, number):
    reset_loom(number)
    with patch.dict(loom.LIMITS):
        _, first = await loom.opened(bot, number)
        _, view = await loom.tick(bot, first, "reel-1", "reel-2", "reel-3", "reel-4")
        loom.LIMITS["most"] = 1
        text, current = await loom.tick(bot, view, "reel-5", "reel-6")
        assert "At most 1" in text and len(loom.ticked(current)) == 4, "lower bound replaced the old ticks"


async def host_buttons(bot, number):
    with game(step_host="step_screens:host"):
        _, first = await enter(bot, number)
        it = kit.interaction(bot)
        await steps.present(it, first.place, j.strip(Pending(first.place.revision, "dry"), "dry"))
        _, view = kit.answer(it)
        assert any(b.label == "Sheet" for b in view.children), "host control missing"
        text, prompt = await kit.press(bot, view, "Sheet")
        assert "before leaving" in text
        assert "Hem" in (await kit.press(bot, prompt, "Discard"))[0]


async def retry(bot, number):
    with game():
        _, first = await enter(bot, number)
        it = kit.interaction(bot)
        await steps.present(it, first.place, j.strip(Pending(first.place.revision, "retry"), "retry"))
        view = kit.answer(it)[1]
        with patch.object(j, "apply", return_value=kit.Outcome("refused", kit.Msg("tuck_flat"))):
            assert "Already flat" in (await kit.press(bot, view, "Save"))[0]
        assert "Stitched" in (await kit.press(bot, view, "Save"))[0]
        assert kit.query(f"SELECT fringe FROM hems WHERE owner={number}") == [("retry",)]


def bad_after(tx, character, key, detail):
    if key == "trim":
        return Panel((Control("sew", "To pin", after=Target("pin1")),))
    return j.panel(tx, character, key, detail)


async def failed_exit(bot, number):
    with sample_game(creation_steps="step_journeys:order", step_view="screen_regressions:bad_after",
                     step_valid="step_journeys:valid"):
        _, first = await enter(bot, number)
        edge = await j.path(bot, first, "Review", "Next", "11. Edit Edge")
        text, result = await kit.press(bot, edge, "To pin")
        assert "no longer available" in text and result.place.step == "review" and result.place.page == 1, text


def linked(tx, character, key, detail):
    if key == "trim":
        return Panel((Control("threads", "Threads", picker="loom"),))
    return j.panel(tx, character, key, detail)


async def link_return(bot, number):
    async def taken(it, character, keys, *, link):
        assert keys == ("reel-1", "reel-30")
        await link.back(it)
    host = replace(picker.HOSTS["loom"], taken=taken)
    with patch.dict(picker.HOSTS, loom=host), sample_game(
            creation_steps="step_journeys:order", step_view="screen_regressions:linked",
            step_valid="step_journeys:valid", pick_list="__main__:shelf", pick_card="__main__:label"):
        _, first = await enter(bot, number)
        edge = await j.path(bot, first, "Review", "Next", "11. Edit Edge")
        ticks = await j.path(bot, edge, "Threads")
        _, ticks = await loom.tick(bot, ticks, "reel-1")
        page = await j.path(bot, ticks, "Next")
        _, page = await loom.tick(bot, page, "reel-30")
        form = await kit.press(bot, page, "Search")
        form.to_dict()
        expired = kit.interaction(bot)
        expired.type = kit.discord.InteractionType.modal_submit
        expired.data = {"custom_id": form.custom_id, "components": [{"components": [
            {"custom_id": form.words.custom_id, "value": "linen"}]}]}
        await steps.restore(expired, kit.bare(form.custom_id))
        text, back = kit.answer(expired)
        assert "Unsaved ticks" in text and back.place == edge.place
        assert text.count("> Words to find (each must match) · linen") == 1, text
        text, restored = await kit.stale(bot, kit.button(page, "Wind").custom_id)
        assert "Unsaved ticks" in text and restored.place == edge.place
        assert (await j.path(bot, page, "Wind")).place == edge.place
        assert (await j.path(bot, edge, "Threads", "Next", "Back")).place == edge.place


PICK = (overlap, failed_send, copies, removed, changed_menu, lowered, zero, bounds, typed, clean_restart)
FRAME = (live, failed_live, stale_question, closed, exit_to_editor, renew, unavailable, unknown, addresses, jumps,
         review_preview, finish_menu, review_write, fixes, optional, hook, missing_hook_loss,
         failed_exit, host_buttons, link_return, retry)
