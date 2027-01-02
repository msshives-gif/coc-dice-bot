"""A host with its own entry and completion, using the same step controls."""
import __main__ as kit
import asyncio
from dataclasses import replace
from functools import partial
import json
from types import SimpleNamespace
from unittest.mock import patch

import discord

from engine import launch
from engine.discord import delivery, open_build, sheets, step_layout, step_place, steps
from engine.discord.controls import bare
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table import steps as flow
from engine.text import preferences


def wrap(user):
    with get_conn(kit.DB) as conn, one_tx(conn) as tx:
        number = tx.execute("INSERT INTO characters(owner,name,variant) VALUES (?, 'Wrap', 'tucked')",
                            (str(user),)).lastrowid
        tx.execute("INSERT INTO hems(owner,fringe,trim,sewn) VALUES (?, '', '', 0)", (number,))
        return number


async def enter(bot, number, **kwargs):
    it = kit.interaction(bot, **kwargs)
    await steps.show(it, number)
    return kit.answer(it)


async def check():
    bot = await kit.boot()
    try:
        number = wrap(kit.USER)
        text, page = sheets.draw(kit.interaction(bot), number)
        assert "Hem 1" in text and not kit.game.forget_sheet
        assert not any(getattr(item, "label", None) == "Delete" for item in page.children)
        _, listing = sheets.draw(kit.interaction(bot), key="list")
        assert not any(bare(b.custom_id).startswith("screen:jbegin:") for b in listing.children)

        async with delivery.edit_lock(kit.DB, kit.CHANNEL, None):
            text, first = await asyncio.wait_for(enter(bot, number), 3)
        assert "Step 1 of 11" in text
        assert not any(getattr(item, "label", None) == "Delete" for item in first.children)
        # A host can still offer cleanup elsewhere without enabling draft Delete in steps.
        with patch.object(launch, "_game", replace(kit.game, forget_sheet="__main__:forget")):
            assert kit.button(sheets.draw(kit.interaction(bot), number)[1], "Delete")
            _, frame = await enter(bot, number)
            _, review = await kit.press(bot, frame, "Review")
            assert not any(getattr(item, "label", None) == "Delete" for v in (frame, review) for item in v.children)
        await private_entry(bot, number, page)
        await private_entry(bot, number, first, restore=True)
        await composed(bot, number)
        before = kit.saved()
        assert "Only" in (await kit.press(bot, first, "Review", user=412))[0]
        assert kit.saved() == before
        _, review = await kit.press(bot, first, "Review")
        assert kit.button(review, "1. Edit Ends")
        assert not {"Delete", "Finish"}.intersection(getattr(b, "label", None) for b in review.children)
        _, first = await kit.stale(bot, kit.button(review, "Back").custom_id)
        _, fix = await kit.press(bot, first, "1. Edit Ends")
        _, updated = await kit.press(bot, fix, "Sew")
        assert kit.button(updated, "1. Edit Ends")
        assert "Step 11" in (await enter(bot, number))[0]
        assert "changed" in (await kit.press(bot, fix, "Sew"))[0]
        await shared(bot, number)
        import step_journeys
        await step_journeys.check(bot, number)
        await step_journeys.ticks(bot, wrap(kit.USER))
    finally:
        await bot.close()


async def private_entry(bot, number, page, restore=False):
    button = kit.button(page, "Review" if restore else "Next")
    it = kit.on_private_button(kit.interaction(bot), button)
    it.message.id = 4242
    delivery.watch(it, control=True)
    async with delivery.edit_lock(kit.DB, kit.CHANNEL, it.message.id):
        task = kit.recovery._recover(it, steps.restore, bare(button.custom_id)) if restore else steps.show(it, number)
        queued = asyncio.create_task(task)
        await asyncio.sleep(0)
        waiting = not queued.done() and not it.edited and it.response.calls[0][0] == "defer"
    await queued
    assert waiting and "Step 1" in it.edited[0]["content"]


def sample_game(**changes):
    return patch.object(launch, "_game", replace(kit.game, **changes))


def display(tx, character):
    return (flow.Step("fringe", "Ends", missing=("Fringe",), position=2),
            flow.Step("pin", "Pin", available=False), flow.Step("trim", "Edge", position=1))


def crowded(tx, character, key, detail):
    if key == "review":
        return None
    page = kit.c.Page("Wrap", ((kit.Msg("steps_review"), "長"*2400),), ("Last line",), "", ())
    actions = tuple(flow.Control(str(n), f"Stitch {n}", detail="") for n in range(18))
    return flow.Panel(actions, page, jumps=("trim", "pin", "fringe"), hint=kit.Msg("wrap_return"))


def host(it, view, panel, lang):
    view.add("角色卡" if lang == "zh" else "Sheet", partial(sheets.show, character=view.place.character))


def parts(it):
    sent = [it.response.calls[0][1:], *it.followup.calls]
    assert all(options.get("ephemeral") and len(args[0]) <= 2000 for args, options in sent)
    assert not any(options.get("view") for _, options in sent[:-1])
    return "".join(args[0] for args, _ in sent), sent[-1][1]["view"]


async def hosted(it, channel, place):
    assert channel == it.channel_id
    view = sheets.Controls(it)
    order = ("pin", "trim", "fringe")
    links = [(key, key, partial(kit.replies.private, text=key), None) for key in order]
    step_layout.jumps(view, "trim", links, order=order)
    _, line = step_layout.pending(view, "Trim", "en", terms=f"{place.character} · {place.revision}")
    await kit.replies.private(it, line, view=view)


async def composed(bot, number):
    game = replace(kit.game, operations=(), commands=replace(kit.game.commands, step_restore="step_screens:hosted"))
    it = kit.interaction(bot)
    view = discord.ui.View()
    view.add_item(discord.ui.Button(label="Open"))
    step_place.tag(view, it, step_place.Place(number, 8, code=2))
    it.type = discord.InteractionType.component
    it.data = {"custom_id": bare(view.children[0].custom_id)}
    with patch.object(kit.recovery, "GAME", game):
        assert kit.recovery.catch(bot, it)
        await asyncio.gather(*kit.recovery._TASKS)
    text, view = kit.answer(it)
    assert text == f"Pending decision · Trim\n{number} · 8"
    back, current, forward = view.children
    assert current.disabled and str(back.emoji) == "◀️" and str(forward.emoji) == "▶️"
    it = kit.interaction(bot)
    await forward.callback(it)
    assert kit.answer(it)[0] == "fringe"

    with sample_game(creation_steps="step_screens:display", step_view="step_screens:crowded",
                     commands=replace(kit.game.commands, step_host="step_screens:host")):
        for lang, hint, heading in (("zh", "选择“角色卡”返回。", "检查"), ("en", "Use Sheet to return.", "Review")):
            with get_conn(kit.DB) as tx:
                preferences.set_language(tx, kit.USER, lang)
            it = kit.interaction(bot)
            await steps.show(it, number)
            text, view = parts(it)
            assert heading + " · " in text and text.count("長") == 2400 and text.endswith(hint)
            assert [len(r["components"]) for r in view.to_components()] == [5, 5, 5, 1, 5]
        assert "Step 3 of 3" in text and view.place.step == "fringe"
        jump, = [c for c in view.children if isinstance(c, discord.ui.Select)]
        assert [o.value for o in jump.options] == ["trim", "fringe"]
        invalid = kit.interaction(bot)
        assert await view.interaction_check(invalid)
        jump._values = ["pin"]
        await jump.callback(invalid)
        assert kit.answer(invalid) == ("⚠️ " + kit.replies.refusal("gone", "en"), None)
        it = kit.interaction(bot)
        assert await view.interaction_check(it)
        jump._values = ["trim"]
        await jump.callback(it)
        text, view = parts(it)
        assert "Step 2 of 3" in text and view.place.step == "trim"
        it = kit.interaction(bot)
        assert await view.interaction_check(it)
        await kit.button(view, "More choices ›").callback(it)
        _, last = parts(it)
        assert kit.button(last, "Stitch 15") and "Hem 1" in (await kit.press(bot, last, "Sheet"))[0]


async def independent_replies(bot, number, other):
    async def submission(user, sheet):
        _, page = await enter(bot, sheet, user=user)
        form = await kit.press(bot, page, "Type", user=user)
        it = kit.interaction(bot, user=user)
        it.type = discord.InteractionType.modal_submit
        it.data = {"custom_id": bare(form.custom_id)}
        return it

    one = await submission(kit.USER, number)
    two = await submission(412, other)
    started, release = asyncio.Event(), asyncio.Event()
    send = one.followup.send

    async def hold(*args, **kwargs):
        started.set()
        await release.wait()
        return await send(*args, **kwargs)

    one.followup.send = hold
    first = asyncio.create_task(kit.recovery._recover(one, steps.restore, one.data["custom_id"]))
    try:
        await asyncio.wait_for(started.wait(), 3)
        await asyncio.wait_for(kit.recovery._recover(two, steps.restore, two.data["custom_id"]), 3)
        text, view = kit.answer(two)
        assert "Nothing was saved" in text and "Step 1 of 11" in text and view.place.character == other
        assert not first.done()
    finally:
        release.set()
        await first
    assert kit.answer(one)[1].place.character == number


def open_draft(tx, character, user, revision):
    return tx.execute("""SELECT 1 FROM characters c JOIN hems h ON h.owner=c.character_id
                          WHERE c.character_id=? AND c.owner=? AND NOT h.sewn
                            AND (? IS NULL OR c.revision=?)""",
                      (character, str(user), revision, revision)).fetchone()


def build_text(key, lang, **values):
    return key + (" " + str(values["actor"]) if "actor" in values else "")


class Post:
    """Only Discord's network calls are fake. Use the actual binding, dispatcher and writer."""
    flags = SimpleNamespace(ephemeral=False)
    fail = False

    async def publish(self, bot, number, other, *, reopen=False):
        it = kit.interaction(bot)
        self.bot, self.id = bot, it.id + 10000
        self.channel = it.channel
        self.channel.send = self.send
        view = sheets.Controls(it)
        view.add("Create", partial(steps.show, character=number))
        view.add("Other", partial(steps.show, character=other))
        if launch.current().creation_state:
            view.add("Box", partial(sheets.edit, character=number, form_key="pleat"))
        with get_conn(kit.DB) as conn, one_tx(conn) as tx:
            build = open_build.reserve(tx, it, number, reopen=reopen)
        await open_build.publish(it, build, view, text="Wrap")
        assert kit.answer(it)[0] == "build_posted"

    async def send(self, content, **options):
        self.text = content
        if "view" in options:
            self.view = options["view"]
            self.view.to_components()
        return self

    async def edit(self, **options):
        assert delivery.edit_lock(kit.DB, kit.CHANNEL, self.id).locked()
        if self.fail:
            raise OSError("offline")
        return await self.send(**options)

    async def press(self, label, *, form=None, request=None, user=412, retry=None):
        it = kit.interaction(self.bot, user=user, request=request)
        view = form or retry or self.view
        item = form or kit.button(view, label)
        it.message = None if form else self
        if retry:
            it.message = SimpleNamespace(id=719, flags=SimpleNamespace(ephemeral=True))
        it.data = dict(custom_id=item.custom_id, component_type=2)
        it.type = discord.InteractionType.modal_submit if form else discord.InteractionType.component
        if form:
            field = form.box.input if getattr(form, "box", None) else form.parts[0][1]
            kit.set_input(field, label)
            original = it.response.defer

            async def defer(**kwargs):
                kit.set_input(field, "later submission")
                await original(**kwargs)
            it.response.defer = defer
        lock = delivery.edit_lock(kit.DB, kit.CHANNEL, self.id)
        locked = lock.locked()
        assert await view.interaction_check(it)
        await asyncio.wait_for((form.on_submit if form else item.callback)(it), 3)
        assert lock.locked() == locked
        assert delivery.record(it).sheet is None
        return it


async def shared(bot, number):
    other = wrap(412)
    await independent_replies(bot, number, other)
    post = Post()
    await post.publish(bot, number, other)
    with get_conn(kit.DB) as conn, one_tx(conn) as tx:
        tx.execute("UPDATE characters SET revision=revision+1 WHERE character_id=?", (number,))
    assert kit.answer(await post.press("Create"))[0] == "build_changed"
    await post.publish(bot, number, other, reopen=True)
    before = kit.saved()
    assert kit.answer(await post.press("Other"))[0] == "build_elsewhere"
    await post.press("Create")
    assert "Step 11" in post.text and post.view.place.character == number
    await post.press("Review")
    assert "build_banner 412" in post.text and kit.button(post.view, "1. Edit Ends")
    await post.press("Back")
    assert "Step 11" in post.text and kit.saved() == before
    form = kit.answer(await post.press("Type"))
    # Only the opaque address remains after restart, for both the button and its modal.
    with patch.object(open_build.builds, "read", side_effect=AssertionError("opaque lookup")):
        lead = "This screen timed out or the bot restarted. Nothing was saved by this press."
        assert (await kit.stale(bot, kit.button(post.view, "Type").custom_id))[0] == lead + "\nbuild_expired"
        text, view = await kit.stale(bot, form.custom_id, modal=True)
        assert view is None and text.startswith(lead + "\nEnter it again.") and "Reopen" in text, text
    form.at = form.at._replace(character=other)
    returned = kit.answer(await post.press("wrong", form=form))[0]
    assert "build_elsewhere" in returned and "> Fringe · wrong" in returned
    form = kit.answer(await post.press("Type"))
    form.at = form.at._replace(revision=form.at.revision + 1)
    returned = kit.answer(await post.press("wrong", form=form))[0]
    assert "build_elsewhere" in returned and "> Fringe · wrong" in returned
    old = kit.answer(await post.press("Type"))
    await post.press("Review")
    returned = kit.answer(await post.press("late", form=old))[0]
    assert "build_elsewhere" in returned and "> Fringe · late" in returned
    assert kit.saved() == before
    await post.press("Back")
    form = kit.answer(await post.press("Type"))
    it = await post.press("blue", form=form)
    assert kit.query("SELECT owner,fringe FROM hems ORDER BY owner") == [(number, "blue"), (other, "")]
    assert kit.query(f"SELECT presser FROM build_presses WHERE request='{it.id}'") == [("412",)]
    outcome, = kit.query(f"SELECT outcome FROM receipts WHERE request='{it.id}'")
    assert json.loads(outcome[0])["presser"] == "412"
    saved = kit.saved()
    assert kit.answer(await post.press("Sew", request=it.id))[0] == "build_elsewhere"

    post.fail = True
    assert kit.answer(await post.press("Review"))[0] == "build_failed"
    assert kit.saved() == saved and kit.query("SELECT message FROM open_builds") == [(None,)]
    post.fail = False
    await post.publish(bot, number, other, reopen=True)
    await post.press("Create", user=kit.USER)
    assert "Step 11" in post.text and post.view.place.character == number
    form = kit.answer(await post.press("Type"))
    post.fail = True
    text, _ = kit.answer(await post.press("gold", form=form))
    assert "Stitched" in text and "build_failed" in text
    assert kit.query("SELECT message FROM open_builds") == [(None,)]
    assert kit.query("SELECT owner,fringe FROM hems ORDER BY owner") == [(number, "gold"), (other, "")]

    with sample_game(creation_state="__main__:state", sheet_forms="step_screens:boxes",
                     read_values="step_screens:numbers"):
        draft = wrap(kit.USER)
        await post.publish(bot, draft, other)
        early = kit.answer(await post.press("Box", user=kit.USER))
        later = kit.answer(await post.press("Box"))
        original = post.text, post.view
        async with delivery.edit_lock(kit.DB, kit.CHANNEL, post.id):
            busy, retry = kit.answer(await post.press("trim: 8", form=later))
            assert "trim: 8" in busy and "Nothing was saved" in busy and retry
        assert kit.answer(await post.press("Edit again", retry=retry)).box.input.default == "trim: 8"
        blocked, retry = kit.answer(await post.press("fringe: 8\ntrim: ?", form=later))
        assert "fringe: 8" in blocked and "trim: ?" in blocked and "Nothing" in blocked and retry
        assert (post.text, post.view) == original and "fringe: 8" not in post.text
        denial, controls = kit.answer(await post.press("Edit again", retry=retry, user=kit.USER))
        assert "fringe" not in denial and not controls and "yours" in denial, denial
        fixed = kit.answer(await post.press("Edit again", retry=retry))
        assert fixed.box.input.default == "fringe: 8\ntrim: ?"
        await post.press("fringe: 1\ntrim: 7", form=fixed)
        assert kit.changes[-1] == (kit.c.Edit("trim", "set", "7"),)
        stale = await post.press("fringe: 9\ntrim: 2", form=early, user=kit.USER)
        assert "fringe: 9" in kit.answer(stale)[0] and "Nothing was saved" in kit.answer(stale)[0]
        stale_retry = kit.answer(await post.press("Edit again", retry=retry))[0]
        assert "fringe: 8" in stale_retry and "Nothing was saved" in stale_retry
        assert "already saved" in kit.answer(await post.press("trim: ?", form=fixed))[0]
        assert kit.query(f"SELECT fringe,trim FROM hems WHERE owner={draft}") == [("", "7")]


def boxes():
    return (kit.c.Form("pleat", "always", (), box=("fringe", "trim")),)


def numbers(tx, character, keys, viewer, place, purpose):
    values = kit.values(tx, character, keys, viewer, place, purpose)
    items = tuple(replace(v, stored=int(v.stored or i), ops={"set": kit.c.Bounds(0, 9)})
                  for i, v in enumerate(values.items[:2], 1))
    return replace(values, items=items)
