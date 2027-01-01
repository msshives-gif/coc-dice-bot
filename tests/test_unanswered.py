"""No press without an answer, and no answer that claims more than the bot knows.

The net: engine/discord/delivery.py records what a press showed; replies.settle sends the one private note when it
showed nothing. These tests press through discord.py's own dispatch (View._scheduled_task and
Modal._scheduled_task), so a view's interaction_check and on_error run as in Discord. tools/unanswered.py is a lower
bound on top of that: it names the paths where the generic note would stand in for words the code could give.
"""
import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from tests import early
from tests.fakes import FakeFollowup, FakeResponse, fake_interaction
from tools import unanswered

ROOT = Path(__file__).resolve().parents[1]
OWNER, OTHER = 7001, 7002
NOTE = "Discord refused the bot's reply here"   # reply_refused, the net's one note in the first game
GUESSES = ("This button has been used already.", "I couldn’t process this control")


def refused(status=404):
    return discord.NotFound(SimpleNamespace(status=status, reason="gone"), "Unknown Message")


def texts(it):
    """Everything the presser was sent, response first."""
    out = [str((args or [""])[0]) for kind, args, _ in it.response.calls if kind == "send_message"]
    return out + [str((args or [""])[0]) for args, _ in it.followup.calls]


class Typed(FakeResponse):
    """The fake response with discord.py's response type, which the net reads."""
    type = None
    KINDS = {"send_message": discord.InteractionResponseType.channel_message,
             "edit_message": discord.InteractionResponseType.message_update,
             "send_modal": discord.InteractionResponseType.modal,
             "defer": discord.InteractionResponseType.deferred_message_update}

    async def _record(self, kind, *args, **kwargs):
        await super()._record(kind, *args, **kwargs)
        self.type = self.KINDS[kind]


class Once:
    """A transport method that Discord refuses the first time and then accepts."""

    def __init__(self, method):
        self.method, self.failed = method, False

    async def __call__(self, *a, **k):
        if not self.failed:
            self.failed = True
            raise refused(400)
        return await self.method(*a, **k)


BROKEN = '''
import discord
import discord.ui as dui
from discord import ui
from discord.ui import View as Raw, button as tagged
from functools import partial
from engine.discord import announcer, delivery, replies


@announcer.command(defer_private=True)
async def reserved(it):
    if it.user.bot:
        return
    await it.edit_original_response(content="ok")


class Outside(ui.View):
    pass

class Aliased(Raw):
    pass

class Dotted(dui.View):
    pass

class Layout(discord.ui.LayoutView):
    pass

class Dyn(discord.ui.DynamicItem[discord.ui.Button], template="x"):
    async def callback(self, interaction):
        return

async def bound(n, it):
    return

async def mixed(it):
    if it.user.bot:
        return
    await it.response.send_message("ok")

def factory(cb):
    b = ui.Button()
    b.callback = cb
    return b

class Card(announcer.View):
    def __init__(self):
        super().__init__()
        a = ui.Button()
        a.callback = self.early
        s = ui.Select()
        s.callback = partial(bound, 1)
        factory(cb=self.by_keyword)
        c = ui.Button()
        c.callback = self.made()

    async def interaction_check(self, it):
        return it.user.id == 1

    async def early(self, it):
        if self.used:
            return
        await it.response.send_message("ok")

    async def by_keyword(self, it):
        return

    @ui.button()
    async def slow(self, it, button):
        await it.message.edit(view=None)
        await it.response.send_message("late")

    @ui.button()
    async def ignored_sender(self, it, button):
        await self.ignore(replies.sender(it))

    @ui.button()
    async def called_alias(self, it, button):
        send = replies.sender(it)
        await send("ok")

    def made(self):
        async def cb(it):
            return
        return cb

    @ui.button()
    async def swallow(self, it, b):
        try:
            await it.response.edit_message(content="x")
            await self.refresh(it)
        except Exception:
            pass

    @ui.button()
    async def only(self, it, b):
        await it.response.defer()

    @ui.button()
    async def no_edit(self, it, b):
        async with delivery.card_edit(it, None, None) as edit:
            return

    @ui.button()
    async def previous_press(self, it, b):
        async with delivery.card_edit(self.original, None, None) as edit:
            await edit(view=self)

    @ui.button()
    async def no_await(self, it, b):
        it.response.send_message("never sent")

    @ui.button()
    async def short_circuit(self, it, b):
        return it.user.bot and await it.response.send_message("ok")

    @ui.button()
    async def one_silent_exit(self, it, b):
        await mixed(it)

    @tagged()
    async def aliased_decorator(self, it, b):
        return

def copied(message):
    view = discord.ui.View.from_message(message)
    extra = discord.ui.View()
    return view, extra

def screen():
    class Inner(announcer.View):
        @ui.button()
        async def inner(self, it, b):
            return
    return Inner
'''


def _scan_this_checkout(env):
    """The whole-tree scan, in a child started ahead (tests/early.py): it reads only the source files."""
    code = ("import json, sys; sys.path.insert(0, sys.argv[1]); from tools import unanswered; "
            "problems, scan = unanswered.check(sys.argv[1]); print(json.dumps([problems, len(scan.callbacks)]))")
    result = early.run([sys.executable, "-I", "-B", "-X", "utf8", "-c", code, str(ROOT)], cwd=ROOT, env=env,
                       encoding="utf8", timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(result.stdout.splitlines()[-1])


def _start_scan():
    return early.start(("unanswered scan",), _scan_this_checkout, early.environ())


class Scan(unittest.TestCase):
    @early.ahead(_start_scan)
    def test_scan_finds_no_path_the_code_leaves_to_the_generic_note(self):
        problems, callbacks = _start_scan().result()
        self.assertEqual(problems, [])
        self.assertGreater(callbacks, 300)

    def test_finds_each_kind_of_silent_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp, "apps", "discord_bot")
            folder.mkdir(parents=True)
            (folder / "silent.py").write_text(BROKEN, "utf8")
            problems, _ = unanswered.check(tmp)
        found = "\n".join(problems)
        self.assertIn("slow awaits it.message.edit before answering", found)
        self.assertIn("ignored_sender falls off the end without answering", found)
        self.assertNotIn("called_alias", found)
        for what in ("reserved returns after only a defer", "Outside bypasses", "Aliased bypasses", "Dotted bypasses",
                     "Layout bypasses", "Dyn bypasses",
                     "Dyn.callback returns without", "bound returns without", "Card.early returns without",
                     "Card.by_keyword returns without", "cb returns without", "Card.swallow swallows the error",
                     "Card.only falls off the end after only a defer", "Card.no_await falls off the end without",
                     "Card.no_edit returns without", "Card.previous_press falls off the end without",
                     "Card.short_circuit returns without", "Card.one_silent_exit falls off the end without",
                     "Card.aliased_decorator returns without", "Inner.inner returns without",
                     "interaction_check may refuse without answering", "copied builds a plain library view"):
            self.assertIn(what, found)


class Net(unittest.TestCase):
    """Presses on small shared-base views, through discord.py's dispatch."""

    def setUp(self):
        from tests.helpers import fresh_db
        handle, self.path = tempfile.mkstemp(suffix=".sqlite3")
        os.close(handle)
        self.addCleanup(os.remove, self.path)
        fresh_db(self.path).close()

    def press(self, user=OWNER, **extra):
        it = fake_interaction(user)
        it.client, it.response = SimpleNamespace(db_path=self.path), Typed()
        it.locale, it.data, it.channel_id, it.channel, it.message = None, {}, None, None, None
        it.id = 41
        for key, value in extra.items():
            setattr(it, key, value)
        return it

    def dispatch(self, view, it, item=None):
        asyncio.run(view._scheduled_task(item or view.children[0], it))
        return texts(it)

    def card(self, body):
        from engine.discord import announcer

        class Card(announcer.View):
            def __init__(self):
                super().__init__()
                self.used = False
                button = discord.ui.Button(label="go")
                button.callback = self.go
                self.add_item(button)

            async def go(self, it):
                await body(self, it)
        return Card()

    def test_private_updates_answer_before_the_host_lock(self):
        from engine.discord import confirm, delivery, replies

        async def run():
            for number, update in enumerate((replies.in_place, confirm.deliver)):
                with self.subTest(update=update):
                    message = SimpleNamespace(id=91 + number, flags=SimpleNamespace(ephemeral=True))
                    it = self.press(type=discord.InteractionType.component, message=message)
                    delivery.watch(it, control=True)
                    lock = delivery.edit_lock(self.path, None, message.id)
                    acquire = lock.acquire
                    entered = asyncio.Event()

                    async def waiting():
                        acknowledged.append(it.response.is_done())
                        entered.set()
                        return await acquire()

                    async with lock:
                        acknowledged = []
                        lock.acquire = waiting
                        task = asyncio.create_task(update(it, "done"))
                        await asyncio.wait_for(entered.wait(), 2)
                    await task
                    self.assertEqual(acknowledged, [True])
                    self.assertEqual(it.edited[0]["content"], "done")

        asyncio.run(run())

    def test_a_saved_change_whose_receipt_was_refused_gets_the_note_not_a_guess(self):
        from engine.discord import replies

        async def body(view, it):
            view.used = True                            # a view that marks itself before it answers
            await replies.private(it, "Saved: Luck 50 → 45")
        it = self.press()
        it.response.send_message = Once(it.response.send_message)
        said = self.dispatch(self.card(body), it)
        self.assertEqual(len(said), 1)
        self.assertIn(NOTE, said[0])
        self.assertIn("it may already be saved", said[0])
        self.assertFalse(any(g in said[0] for g in GUESSES))

    def test_a_defer_that_loses_its_answer_gets_the_note(self):
        from engine.discord import replies

        async def body(view, it):
            await it.response.defer()
            await replies.private(it, "the menu")      # the followup Discord refuses
        it = self.press()
        it.followup.send = Once(it.followup.send)
        said = self.dispatch(self.card(body), it)
        self.assertEqual(len(said), 1)
        self.assertIn(NOTE, said[0])

    def test_one_note_per_press_and_none_after_something_was_shown(self):
        async def deferred_error(view, it):
            await it.response.defer()
            raise PermissionError("an ordinary file error, not Discord")

        async def deferred_refusal(view, it):
            await it.response.defer()
            await it.edit_original_response(content="result")

        async def shown_then_refused(view, it):
            await it.response.defer()
            await it.followup.send("the result", ephemeral=True)
            await it.edit_original_response(content="cleanup")

        it = self.press()
        said = self.dispatch(self.card(deferred_error), it)
        self.assertEqual(said, ["⚠️ Something went wrong. Please try again."])
        it = self.press(edit_original_response=AsyncMock(side_effect=refused()))
        said = self.dispatch(self.card(deferred_refusal), it)
        self.assertEqual(len(said), 1)
        self.assertIn(NOTE, said[0])
        it = self.press(edit_original_response=AsyncMock(side_effect=refused()))
        self.assertEqual(self.dispatch(self.card(shown_then_refused), it), ["the result"])

    def test_a_slash_command_is_recorded_but_not_settled(self):
        from engine.discord import announcer

        async def command(it):
            await it.response.defer()
            await it.edit_original_response(content="result")
        it = self.press(edit_original_response=AsyncMock(side_effect=refused()))
        with self.assertRaises(discord.NotFound):
            asyncio.run(announcer.run(it, command, it))
        self.assertEqual(texts(it), [])

    def test_checks_answer_once_from_the_outermost_check(self):
        from engine.discord import announcer
        from engine.discord.post_views import JoinedView

        class Mix:
            async def interaction_check(self, it):
                return False

        class Mixed(Mix, announcer.View):
            pass

        class Deny(announcer.View):
            async def interaction_check(self, it):
                return False

        class Allow(Deny):
            async def interaction_check(self, it):
                return (await super().interaction_check(it)) or True

        ran = []

        async def body(view, it):
            ran.append(it)
            await it.response.send_message("ok")
        for cls in (Mixed, Deny, Allow):
            view = cls()
            button = discord.ui.Button(label="go")
            button.callback = lambda it: body(view, it)
            view.add_item(button)
            said = self.dispatch(view, self.press(OTHER))
            self.assertEqual(said, ["ok"] if cls is Allow else ["⚠️ This isn’t yours to use."])
        self.assertEqual(len(ran), 1)
        part = Deny()
        part.add_item(discord.ui.Button(label="part"))
        joined = JoinedView([part])
        said = self.dispatch(joined, self.press(OTHER), joined.children[0])
        self.assertEqual(said, ["⚠️ This isn’t yours to use."])

    def test_a_check_that_hits_a_refusal_gets_the_note_and_checks_must_be_instance_methods(self):
        from engine.discord import announcer

        class Lost(announcer.View):
            async def interaction_check(self, it):
                raise refused()
        view = Lost()
        view.add_item(discord.ui.Button(label="go"))
        said = self.dispatch(view, self.press(type=discord.InteractionType.component))
        self.assertEqual(len(said), 1)
        self.assertIn(NOTE, said[0])
        with self.assertRaises(TypeError):
            class Odd(announcer.View):
                @classmethod
                async def interaction_check(cls, it):
                    return False

    def test_the_record_is_kept_and_installed_once(self):
        from engine.discord import delivery
        from engine.discord.response_watch import watch_response

        class Slotted:
            __slots__ = ("__weakref__",)
        bare = Slotted()
        self.assertIs(delivery.record(bare), delivery.record(bare))   # kept beside it, not lost
        it = self.press(edit_original_response=AsyncMock())
        it.created_at = discord.utils.utcnow()
        delivery.watch(it)
        watch_response(it)
        delivery.watch(it)
        it.response.send_message = AsyncMock(side_effect=refused(400))
        with self.assertRaises(discord.NotFound):
            asyncio.run(it.response.send_message("x"))
        self.assertEqual(len(delivery.record(it).refused), 1)        # one recorder, not two
        asyncio.run(it.edit_original_response(content="x"))
        self.assertEqual(it.edit_original_response.await_count, 1)     # the fake still reads through

    def test_inherited_form_submit_and_classmethod_check_are_covered(self):
        from engine.discord import announcer

        class Submit:
            async def on_submit(self, it):
                return None                          # answers nothing

        class Form(Submit, announcer.Modal):
            pass
        it = self.press()
        asyncio.run(Form(title="x")._scheduled_task(it, [], {}))
        said = texts(it)
        self.assertEqual(len(said), 1)
        self.assertIn(NOTE, said[0])

        class Odd:
            @classmethod
            async def interaction_check(cls, it):
                return False
        with self.assertRaises(TypeError):
            class Mixed(Odd, announcer.View):
                pass

    def test_after_a_restart_an_error_and_a_silent_handler_are_answered(self):
        from apps.discord_bot.recovery import dead_buttons
        from engine.discord import recovery

        async def dead():
            it = self.press(message=None, type=discord.InteractionType.component,
                            data={"custom_id": "question:9:go", "component_type": 2})
            with patch("apps.discord_bot.recovery.dead_buttons._why", side_effect=RuntimeError("busy")):
                dead_buttons.catch(it.client, it)
                await asyncio.gather(*dead_buttons._TASKS)
            return texts(it)

        async def silent(it):
            return None

        self.assertEqual(asyncio.run(dead()), ["⚠️ Something went wrong. Please try again."])
        it = self.press()
        asyncio.run(recovery._recover(it, silent))
        said = texts(it)
        self.assertEqual(len(said), 1)
        self.assertIn(NOTE, said[0])

    def test_a_public_post_after_a_failed_defer_is_not_called_a_failure(self):
        from engine.discord import interactions

        class Channel:
            id, sent = 5, []

            async def send(self, *a, **k):
                self.sent.append(a)
                return SimpleNamespace(id=9)

        async def body(view, it):
            await interactions.send_public(it, "the opposed result", from_private=True)
        channel = Channel()
        it = self.press(channel=channel, channel_id=5, message=SimpleNamespace(flags=SimpleNamespace(ephemeral=True)))
        it.response.defer = AsyncMock(side_effect=discord.HTTPException(SimpleNamespace(status=502, reason="x"), "x"))
        self.assertEqual(self.dispatch(self.card(body), it), [])
        self.assertEqual(channel.sent, [("the opposed result",)])

    def test_a_screen_turned_in_place_and_one_whose_edit_was_refused(self):
        from engine.discord import replies

        async def body(view, it):
            await replies.screen(it, "Page 2 of 3")
        on_screen = dict(type=discord.InteractionType.component, message=SimpleNamespace(
            flags=SimpleNamespace(ephemeral=True)))
        it = self.press(**on_screen)
        self.assertEqual((self.dispatch(self.card(body), it), it.response.calls[0][0]), ([], "edit_message"))
        # Discord refuses the edit (the screen dismissed or too old): the screen comes anew, not the note.
        it = self.press(**on_screen)
        it.response.edit_message = Once(it.response.edit_message)
        self.assertEqual(self.dispatch(self.card(body), it), ["Page 2 of 3"])


class Sites(unittest.TestCase):
    """The first game's real views, through discord.py's dispatch."""

    setUp = Net.setUp

    def test_a_form_submitted_by_someone_else_is_refused_in_words(self):
        from apps.discord_bot.keeper.keeper_views import KeeperModal
        from apps.discord_bot.posts.panels import Ctx, OwnedModal
        from engine.storage.connection import get_conn
        from engine.text.preferences import set_language
        path = self.path
        ctx = Ctx(db_path=path, owner_id=OWNER, guild_id=None)
        with get_conn(path) as conn, conn:
            set_language(conn, OTHER, "zh")
        for form in (OwnedModal(ctx, "Skill"), KeeperModal(ctx, "Adjust")):
            it = fake_interaction(OTHER)
            it.client, it.locale, it.data = SimpleNamespace(db_path=path), None, {}
            asyncio.run(form._scheduled_task(it, [], {}))
            self.assertEqual(texts(it), ["⚠️ 只有打开此项的人可以使用。"])  # a private control, in the presser's language

    def test_a_private_form_answers_a_stranger_before_its_question_is_read(self):
        """Someone else's psychic cost or Push form: the same private words whether its question exists or not
        (the check reads nothing)."""
        from apps.discord_bot.play.rolls.psychic_costs import PsychicAmountModal
        from engine.discord.action_groups import Line
        for cls in (PsychicAmountModal, Line):
            form = cls.__new__(cls)
            form.opener, form.parent = str(OWNER), SimpleNamespace(db_path=self.path)
            it = fake_interaction(OTHER)
            it.client, it.locale = SimpleNamespace(db_path=self.path), None
            self.assertFalse(asyncio.run(form.interaction_check(it)))
            self.assertEqual(texts(it), ["⚠️ Only the person who opened this can use it."], cls.__name__)

    def test_the_resilient_form_says_its_range(self):
        """A value outside the range gets the range (it once raised and said only that something went wrong)."""
        from apps.discord_bot.play.sanity.sanity_reduce_views import ResilientModal
        from engine.text.i18n import render
        from tests.fakes import set_input
        form = ResilientModal(SimpleNamespace(db_path=self.path), SimpleNamespace(roll_id=1, event_id=1, loss=4), "en",
                              None, halve_allowed=False)
        set_input(form.points, "99")
        it = fake_interaction(OWNER)
        it.client, it.locale = SimpleNamespace(db_path=self.path), None
        asyncio.run(form.on_submit(it))
        self.assertEqual(texts(it), ["⚠️ " + render("rs3_resilient_invalid", "en", max=4)])

    def test_resume_on_a_question_gone_since_it_was_drawn_answers_gone(self):
        from apps.discord_bot.posts.questions import restoring_question
        from apps.discord_bot.recovery.question_recovery import resume
        from cocbot.campaigns import questions
        from engine.storage.connection import get_conn
        with get_conn(self.path) as conn, conn:
            key = questions.ask(conn, "spend", {"data": {}}, "opener", user=OWNER, channel=1)
            q = questions.get(conn, key)
        token = restoring_question.set(q)
        try:
            view = resume(self.path, q, "en", AsyncMock())
        finally:
            restoring_question.reset(token)
        with get_conn(self.path) as conn, conn:
            conn.execute("DELETE FROM question_records WHERE question_id=?", (key,))
        it = fake_interaction(OWNER)
        it.client, it.locale, it.channel_id = SimpleNamespace(db_path=self.path), None, 1
        asyncio.run(view.children[0].callback(it))
        self.assertEqual(texts(it), ["⚠️ I couldn’t process this control. Reopen it with the original command."])

    def test_repeated_patient_choice_and_a_stranger(self):
        from apps.discord_bot.play.wounds.fatal_first_aid import FatalPickView
        view = FatalPickView(SimpleNamespace(db_path=self.path), SimpleNamespace(id=1, guild_id=None, channel_id=None,
                             campaign_id=1), {}, "en", OWNER, None, "first_aid", False, reopened=True)
        view.used = True
        for user, said in ((OWNER, "⚠️ This button has been used already."),
                           (OTHER, "⚠️ This belongs to someone else.")):
            it = fake_interaction(user)
            it.client, it.locale = SimpleNamespace(db_path=self.path), None
            it.data = {"values": ["5"], "component_type": 3}
            asyncio.run(view._scheduled_task(view.select, it))
            self.assertEqual(texts(it), [said])


class GameSites(unittest.TestCase):
    """Confirmations, the concealed check and the Keeper's pick, on the repository's fixtures."""

    def concealed_fixture(self):
        from tests.test_keeper_concealed_checks import KeeperConcealedChecksTests
        t = KeeperConcealedChecksTests()
        self.addCleanup(t.doCleanups)   # the borrowed fixture's own cleanups, after its tearDown
        t.setUp()
        self.addCleanup(t.tearDown)
        return t

    def keeper_press(self, t, channel, **extra):
        from tests.test_keeper_concealed_checks import KEEPER, it as concealed_press
        press = concealed_press(KEEPER, channel)
        press.data, press.client = {}, t.bot
        press.channel = SimpleNamespace(id=channel, type=discord.ChannelType.text)
        for key, value in extra.items():
            setattr(press, key, value)
        return press

    def test_post_it_says_it_was_posted_when_only_the_card_could_not_be_updated(self):
        from tests.test_keeper_concealed_checks import TABLE
        t = self.concealed_fixture()
        view = t.concealed()[2]["view"]
        press = self.keeper_press(t, TABLE, edit_original_response=AsyncMock(side_effect=refused()))
        t.arun(view._scheduled_task(view.children[0], press))
        said = texts(press)
        self.assertIn("Posted in the campaign's channel.", said)
        self.assertFalse(any(NOTE in s for s in said))
        with t.conn() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM campaign_events WHERE kind='concealed_post'").fetchone()[0], 1)

    def test_ending_a_campaign_whose_prompt_is_gone_still_confirms_privately_and_announces_once(self):
        from engine.discord.campaign_confirmations import confirm_end
        from tests.fakes import on_private_button
        from apps.discord_bot.posts.panels import Ctx
        from tests.test_keeper_concealed_checks import GUILD, KEEPER, LOUNGE, TABLE
        t = self.concealed_fixture()
        ask = self.keeper_press(t, LOUNGE)
        t.arun(confirm_end(ask, Ctx(t.db, KEEPER, GUILD, channel_id=LOUNGE), t.camp, ["Ada"]))
        view = ask.response.calls[0][2]["view"]
        target = SimpleNamespace(id=TABLE, send=AsyncMock())
        press = on_private_button(self.keeper_press(t, LOUNGE), view.confirm_button)
        press.client = SimpleNamespace(db_path=t.db, get_channel=lambda n: target)
        press.response.edit_message = AsyncMock(side_effect=refused())
        t.arun(view._scheduled_task(view.confirm_button, press))
        said = texts(press)
        self.assertEqual(len(said), 1)
        self.assertIn("Masks", said[0])
        self.assertFalse(any(g in said[0] for g in GUESSES))
        self.assertEqual(target.send.await_count, 1)
        with t.conn() as c:
            self.assertEqual(c.execute("SELECT status FROM campaigns WHERE campaign_id=?", (t.camp.id,)).fetchone()[0],
                             "archived")

    def test_buttons_a_recovered_control_puts_back_answer_through_the_net(self):
        from discord.components import ActionRow
        from apps.discord_bot.recovery import talent_recovery
        from engine.discord import controls
        t = self.concealed_fixture()
        stamp = controls.active.stamp
        row = ActionRow({"type": 1, "components": [{"type": 2, "style": 2, "custom_id": stamp + "san.talent:1:0",
                                                     "label": "Add"},
                                                    {"type": 2, "style": 2, "custom_id": stamp + "mythos:1",
                                                     "label": "Mythos"}]})
        message = SimpleNamespace(components=[row], id=5)
        pressed = SimpleNamespace(custom_id=stamp + "san.talent:1:0")
        view = t.arun(talent_recovery.spent_controls(message, pressed))["view"]
        sibling = next(item for item in view.children if not item.disabled)
        press = self.keeper_press(t, 1, message=None, type=discord.InteractionType.component,
                                  data={"custom_id": "mythos:1", "component_type": 2})
        with patch("apps.discord_bot.recovery.dead_buttons._why", side_effect=RuntimeError("busy")):
            t.arun(view._scheduled_task(sibling, press))
        self.assertEqual(texts(press), ["⚠️ Something went wrong. Please try again."])

    def test_taking_dead_buttons_off_is_not_the_answer(self):
        from apps.discord_bot.recovery import dead_buttons
        from tests.test_keeper_concealed_checks import TABLE
        t = self.concealed_fixture()
        post = SimpleNamespace(components=[], flags=SimpleNamespace(ephemeral=False), id=6,
                               created_at=discord.utils.utcnow(), edited_at=None, embeds=[], content="")
        press = self.keeper_press(t, TABLE, message=post, type=discord.InteractionType.component,
                                  data={"custom_id": "anything", "component_type": 2}, locale=None)
        press.followup.send = Once(press.followup.send)                 # the reply after the clearing edit
        async def dead():
            dead_buttons.catch(t.bot, press)
            await asyncio.gather(*dead_buttons._TASKS)
        t.arun(dead())
        self.assertEqual(press.response.calls[0][0], "edit_message")   # the buttons went
        said = texts(press)
        self.assertEqual(len(said), 1)
        self.assertIn(NOTE, said[0])

    def test_own_sheet_change_is_delivered_before_deciding_on_a_refusal(self):
        from engine.discord import announcer
        from engine.storage.connection import get_conn
        from tests.test_keeper_concealed_checks import ALICE, TABLE
        t = self.concealed_fixture()

        class Card(announcer.View):
            @discord.ui.button(label="go")
            async def go(self, it, button):
                with get_conn(t.db) as db, db:
                    db.execute("UPDATE coc_sheets SET luck=luck-1 WHERE investigator_id=?", (t.ada_id,))
                raise refused()                       # its own answer refused after the change was saved
        view = Card()
        press = self.keeper_press(t, TABLE, user=SimpleNamespace(id=ALICE, display_name="Ada"), locale=None)
        t.arun(view._scheduled_task(view.children[0], press))
        said = texts(press)
        self.assertEqual(len(said), 1)                 # the change itself, no note before it
        self.assertIn("Luck", said[0])
        self.assertNotIn(NOTE, said[0])

    def test_a_campaign_line_posted_publicly_answers_the_press(self):
        from engine.discord import announcer, replies
        from engine.discord.post_views import announce
        from tests.test_keeper_concealed_checks import LOUNGE, TABLE
        t = self.concealed_fixture()
        target = SimpleNamespace(id=TABLE, send=AsyncMock())

        class Card(announcer.View):
            @discord.ui.button(label="go")
            async def go(self, it, button):
                await replies.private(it, "done")    # refused
                await announce(it, t.db, t.camp.id, "the public line", "en")
        view = Card()
        press = self.keeper_press(t, LOUNGE, type=discord.InteractionType.component, data={"component_type": 2},
                                  message=SimpleNamespace(flags=SimpleNamespace(ephemeral=True)))
        press.client = SimpleNamespace(db_path=t.db, get_channel=lambda n: target)
        press.response.send_message = Once(press.response.send_message)   # the note would get through
        t.arun(view._scheduled_task(view.children[0], press))
        self.assertEqual(target.send.await_count, 1)
        self.assertFalse(any(NOTE in s for s in texts(press)))

    def test_a_second_private_copy_shows_the_saved_pick(self):
        from tests.test_keeper_talent_choices import KEEPER, TABLE, KeeperPickTests, _it, bare, recover
        t = KeeperPickTests()
        self.addCleanup(t.doCleanups)   # the borrowed fixture's own cleanups, after its tearDown
        t.setUp()
        self.addCleanup(t.tearDown)
        t.table()
        _, _, request = t.request()
        custom = bare(request.pick_buttons["bonus_die"].custom_id)
        outcomes = []
        for view in [recover(t.db, KEEPER, TABLE, "en", custom=custom)[0] for _ in range(2)]:
            press = _it(KEEPER, TABLE)
            press.data, press.client = {}, t.bot
            press.message = SimpleNamespace(flags=SimpleNamespace(ephemeral=True))
            t.arun(view._scheduled_task(view.pick_buttons["bonus_die"], press))
            outcomes.append((len(press.followup.calls), len(press.edits)))
        self.assertEqual([followups for followups, _ in outcomes], [1, 0])   # the pick is posted once
        self.assertEqual(outcomes[1][1], 1)                                  # the second copy shows it

    def test_the_talent_choices_menu_refused_gets_the_note(self):
        from apps.discord_bot.creation.creation_views import render_step
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        from apps.discord_bot.posts.panels import Ctx
        from tests.test_keeper_talent_choices import ALICE, GUILD, TABLE, KeeperPickTests, _it
        t = KeeperPickTests()
        self.addCleanup(t.doCleanups)   # the borrowed fixture's own cleanups, after its tearDown
        t.setUp()
        self.addCleanup(t.tearDown)
        with t.conn() as conn:
            draft = InvestigatorService(conn).create(ALICE, "Bud", "pulp")
            PulpService(conn).set_creation_talents(ALICE, draft.id, ["fast_load"])
        _, view = render_step(Ctx(t.db, ALICE, GUILD), draft.id, "talents")
        choices = next(item for item in view.children if getattr(item, "label", None) == "Talent choices…")
        press = _it(ALICE, TABLE)
        press.data, press.client = {}, t.bot
        press.followup.send = Once(press.followup.send)
        t.arun(view._scheduled_task(choices, press))
        said = texts(press)
        self.assertEqual(len(said), 1)
        self.assertIn(NOTE, said[0])


if __name__ == "__main__":
    unittest.main()
