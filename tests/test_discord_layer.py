"""Discord-layer integration tests with mocked interactions.

These exercise the real slash-command callbacks, modals and views against a
real (temporary) database, replacing only the Discord network objects.
They are skipped automatically if discord.py is not installed.
"""
import asyncio
from itertools import count
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from tests.fakes import HAVE_DISCORD, visible_reply, FakeFollowup, FakeResponse, as_discord, fake_interaction, set_input, source_message

if HAVE_DISCORD:
    import discord
    from engine.discord import controls, recovery, sheets
    from engine.discord.bot import GameBot, register_commands

ALICE, BOB = 111111111111111111, 222222222222222222
GUILD = 900000000000000001


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class DiscordLayerTests(unittest.TestCase):
    def setUp(self):
        from apps.discord_bot.sheet.characters_cog import CharacterCog

        from tests.helpers import prepared_db
        self.db, _ = self.enterContext(prepared_db(in_memory=True))
        self.loop = asyncio.new_event_loop()
        self.requests = count(555)
        self.bot = GameBot(db_path=self.db)
        self.cog = CharacterCog(self.bot, self.db)
        self.arun(self.bot.add_cog(self.cog))
        register_commands(self.bot)

    def tearDown(self):
        try:
            self.loop.run_until_complete(self.bot.close())
        except Exception:
            pass  # never logged in; nothing to close
        self.loop.close()

    def arun(self, coro):
        return self.loop.run_until_complete(coro)

    def build(self, factory):
        """discord.ui views/modals need a running event loop at construction."""
        async def _make():
            return factory()
        return self.arun(_make())

    def sub(self, name):
        return self.cog.app_command.get_command(name)

    def create(self, user, name, guild=GUILD):
        from apps.discord_bot.sheet.editor import CreateModal
        it = fake_interaction(user, guild)
        self.arun(self.sub("create").callback(self.cog, it))
        kind, (modal,), _ = it.response.calls[0]
        self.assertEqual(kind, "send_modal")
        self.assertIsInstance(modal, CreateModal)
        set_input(modal.name_input, name)
        for ti in (modal.occupation_input, modal.age_input, modal.residence_input, modal.birthplace_input):
            set_input(ti, "")
        submit = fake_interaction(user, guild)
        self.arun(modal.on_submit(submit))
        kind, _, kwargs = submit.response.calls[0]
        self.assertEqual(kind, "send_message")
        self.assertTrue(kwargs["ephemeral"])
        return kwargs["view"]  # EditorView

    def check(self, user, text, bp=0, guild=GUILD):
        it = fake_interaction(user, guild)
        cmd = self.bot.tree.get_command("check")
        self.arun(cmd.callback(it, text, bp))
        return it.response.calls[0]

    def test_edit_restores_archived_reference_but_prefers_live_name(self):
        archived = self.archived("Hazel")
        for ref in ("hazel", str(archived)):
            it = fake_interaction(ALICE)
            self.arun(self.sub("edit").callback(self.cog, it, ref))
            self.assertIn(f"/character restore investigator:{archived}", str(it.response.calls))
        live = self.create(ALICE, "Hazel")
        it = fake_interaction(ALICE)
        self.arun(self.sub("edit").callback(self.cog, it, "hazel"))
        self.assertEqual(it.response.calls[0][2]["view"].viewer.character, live.viewer.character)

    def finished(self, user, name):
        from cocbot.characters.service import InvestigatorService
        from engine.storage.connection import get_conn
        iid = self._draft_with_characteristics(user, name)
        with get_conn(self.db) as conn:
            InvestigatorService(conn).finalize(user, iid, activate=True, guild_id=GUILD)

    def test_create_edit_and_check_flow(self):
        def open_form(button):
            it = fake_interaction(ALICE)
            self.arun(button.callback(it))
            return it.response.calls[0][1][0]

        panel = self.create(ALICE, "Ada")
        self.assertTrue(panel.select_button.disabled)
        it = fake_interaction(ALICE)
        self.arun(panel.characteristics_button.callback(it))
        menu = visible_reply(it)[2]["view"].edit_select
        menu._values = ["chars1"]
        modal = open_form(menu)
        for k, v in zip(("STR", "CON", "SIZ", "DEX", "APP"), ("60", "55", "65", "70", "50")):
            set_input(modal.inputs[k], v)
        it = fake_interaction(ALICE)
        self.arun(modal.on_submit(it))
        self.assertEqual(it.response.calls[0][0], "edit_message")

        skill = open_form(panel.skill_button)
        set_input(skill.skill_input, "Spot Hidden")
        set_input(skill.value_input, "80")
        it = fake_interaction(ALICE)
        self.arun(skill.on_submit(it))

        from cocbot.characters.service import InvestigatorService
        from engine.storage.connection import get_conn
        with get_conn(self.db) as conn:
            svc = InvestigatorService(conn)
            iid = panel.viewer.character
            svc.set_characteristics(ALICE, iid, dict(INT=80, POW=45, EDU=75, LUCK=50))
            svc.finalize(ALICE, iid, activate=True, guild_id=GUILD)
        kind, _, kwargs = self.check(ALICE, "spot hidden")
        self.assertEqual(kind, "send_message")
        embed = kwargs["embed"]
        self.assertIn("Spot Hidden (trained)", embed.title)
        self.assertIn("`80`", embed.description)
        self.assertIn("Ada", embed.footer.text)

        kind, _, kwargs = self.check(ALICE, "dodge")
        self.assertIn("`35`", kwargs["embed"].description)

    def test_two_users_do_not_interfere(self):
        self.finished(ALICE, "Ada")
        self.finished(BOB, "Bram")
        _, _, a = self.check(ALICE, "listen")
        _, _, b = self.check(BOB, "listen")
        self.assertIn("Ada", a["embed"].footer.text)
        self.assertIn("Bram", b["embed"].footer.text)

    def test_numeric_and_bonus_penalty_checks_still_work(self):
        kind, _, kwargs = self.check(BOB, "60", bp=2)
        self.assertEqual(kind, "send_message")
        self.assertIn("Bonus Dice (2)", kwargs["embed"].description)
        kind, _, kwargs = self.check(BOB, "60", bp=-1)
        self.assertIn("Penalty Dice (1)", kwargs["embed"].description)
        kind, _, kwargs = self.check(BOB, "1000")
        self.assertTrue(kwargs["ephemeral"])

    def test_panel_rejects_other_users(self):
        panel = self.create(ALICE, "Ada")
        it = fake_interaction(BOB)
        allowed = self.arun(panel.interaction_check(it))
        self.assertFalse(allowed)
        self.assertTrue(it.response.calls[0][2]["ephemeral"])

    def list_press(self, actor=ALICE):
        it = fake_interaction(actor)
        it.client, it.channel_id, it.id = self.bot, 444, next(self.requests)
        return it

    def test_list_and_editor_acknowledge_before_waiting_for_the_channel(self):
        from engine.discord import announcer

        self.create(ALICE, "Ada")

        async def queued(it, action, *, while_waiting=None):
            resolve = announcer.channel_scope
            entered = asyncio.Event()
            lock = asyncio.Lock()

            async def lookup(press):
                entered.set()
                async with lock:
                    return await resolve(press)

            with patch.object(announcer, "channel_scope", lookup):
                async with lock:
                    task = asyncio.create_task(action)
                    await asyncio.wait_for(entered.wait(), 2)
                    self.assertEqual(it.response.calls[0][0], "defer")
                    self.assertFalse(task.done())
                    if while_waiting:
                        while_waiting()
                await task

        it = self.list_press()
        self.arun(queued(it, self.sub("list").callback(self.cog, it)))
        listing = it.edited[0]["view"]
        pick = self.component(listing)
        menu = listing.children[0]
        menu._values = [menu.options[0].value]
        self.arun(queued(pick, menu.callback(pick)))
        self.assertIn("Ada", pick.edited[0]["content"])

        card = pick.edited[0]["view"]
        edit = self.component(card, 1)
        self.arun(card.children[1].callback(edit))
        panel = edit.edited[0]["view"]
        opened = self.list_press()
        self.arun(panel.bio_button.callback(opened))
        form = opened.response.calls[0][1][0]
        submit = self.list_press()
        submit.type = discord.InteractionType.modal_submit
        submit.data = {"custom_id": form.custom_id}
        submit.message = pick.message
        set_input(form.name_input, "Fern")
        self.assertTrue(self.arun(form.interaction_check(submit)))
        # Another Submit can refresh the modal while the acknowledgement is in flight.
        self.arun(queued(submit, form.on_submit(submit), while_waiting=lambda: set_input(form.name_input, "Ivy")))
        self.assertIn("Fern", submit.edited[0]["embed"].title)

    def test_reserved_channel_refusal_falls_back_privately(self):
        from unittest.mock import AsyncMock
        from engine.discord import announcer, delivery
        it = self.list_press()
        it.edit_original_response = AsyncMock(side_effect=TimeoutError())
        with patch.object(announcer, "channel_scope", return_value=None):
            self.arun(self.sub("list").callback(self.cog, it))
        it.edit_original_response.assert_awaited_once()
        (args, data), = it.followup.calls
        self.assertTrue(delivery.seen(it) and data["ephemeral"])
        self.assertEqual(args[0], it.edit_original_response.await_args.kwargs["content"])

    def test_select_command_and_list(self):
        self.create(ALICE, "Ada")
        self.finished(ALICE, "Harvey")
        it = fake_interaction(ALICE)
        self.arun(self.sub("select").callback(self.cog, it, "Harvey", False))
        self.assertIn("Harvey", it.response.calls[0][1][0])
        _, _, kwargs = self.check(ALICE, "listen")
        self.assertIn("Harvey", kwargs["embed"].footer.text)

        it = self.list_press()
        self.arun(self.sub("list").callback(self.cog, it, False))
        self.assertEqual(it.response.calls, [("defer", (), {"ephemeral": True, "thinking": True})])
        kwargs, = it.edited
        self.assertFalse(it.followup.calls)
        self.assertIn("⭐ Harvey", kwargs["content"])
        self.assertNotIn("⭐ Ada", kwargs["content"])
        view = kwargs["view"]
        stranger = self.list_press(BOB)
        self.assertFalse(self.arun(view.interaction_check(stranger)))
        self.assertTrue(stranger.response.calls[0][2]["ephemeral"])
        self.assertNotIn("Harvey", str(stranger.response.calls))
        menu = view.children[0]
        menu._values = [next(o.value for o in menu.options if o.label == "⭐ Harvey")]
        it = self.component(view)
        self.arun(menu.callback(it))
        self.assertEqual(it.response.calls, [("defer", (), {})])
        delete = it.edited[0]["view"].children[2]
        self.assertTrue(delete.disabled)
        it = self.list_press()
        self.arun(delete.callback(it))   # even a delivered press cannot open a question for a live sheet
        self.assertTrue(it.response.calls[0][1][0].startswith("⚠️ Only archived investigators"))
        self.assertIn("Archive it first", it.response.calls[0][1][0])
        self.assertTrue(it.response.calls[0][2]["ephemeral"])

        # Bob cannot select Alice's investigator by name
        it = fake_interaction(BOB)
        self.arun(self.sub("select").callback(self.cog, it, "Harvey", False))
        self.assertIn("no investigator named", it.response.calls[0][1][0])

    def component(self, view, index=0):
        it = self.list_press()
        it.type = discord.InteractionType.component
        it.message = SimpleNamespace(id=99, flags=SimpleNamespace(ephemeral=True))
        source_message(it, view, index)
        return it

    def archived(self, name):
        from cocbot.characters.service import InvestigatorService
        from engine.storage.connection import get_conn
        with get_conn(self.db) as conn:
            svc = InvestigatorService(conn)
            number = svc.create(ALICE, name).id
            svc.archive(ALICE, number)
            return number

    async def question(self, number):
        _, card = sheets.draw(self.list_press(), key="list", listing=dict(category="archived", entry=str(number)))
        it = self.component(card, 2)
        await card.children[2].callback(it)
        return it.edited[0]["view"]

    def question_state(self, question):
        from engine.storage.connection import get_conn
        with get_conn(self.db) as conn:
            return tuple(conn.execute(
                "SELECT status, answer FROM question_records WHERE json_extract(snapshot, '$.button')=?",
                (question.button.encode(),)).fetchone())

    def test_delayed_confirm_leaves_the_next_question_intact(self):
        self.arun(self.delayed_confirm())

    def test_late_refused_confirm_leaves_the_next_question_intact(self):
        for reason in ("expired", "unavailable"):
            with self.subTest(reason=reason):
                self.arun(self.delayed_confirm(reason))

    async def delayed_confirm(self, reason=None):
        from cocbot.characters.service import InvestigatorService
        from engine.storage.connection import get_conn
        from engine.table import actions

        suffix = reason or "saved"
        red, blue = self.archived("Red " + suffix), self.archived("Blue " + suffix)
        question = await self.question(red)
        if reason == "unavailable":
            with get_conn(self.db) as conn:
                InvestigatorService(conn).restore(ALICE, red)
        edits = []

        async def press(view, index, value=None, wait=None):
            it = self.component(view, index)
            record = it.response._record

            async def deliver(kind, *args, **data):
                if wait:
                    waiting, release = wait
                    waiting.set()
                    await release.wait()
                if kind == "edit_message":
                    edits.append(data)
                await record(kind, *args, **data)

            it.response._record = deliver
            button = view.children[index]
            if value:
                button._values = [value]
            await button.callback(it)
            edits.extend(it.edited)
            return it

        # Both presses saw the original question. Hold both Discord answers after the runner returns.
        tasks = []
        now = question.button.until + (1 if reason == "expired" else -1)
        with patch.dict(actions.run.__kwdefaults__, clock=lambda: now):
            for _ in range(2):
                wait = asyncio.Event(), asyncio.Event()
                tasks.append((asyncio.create_task(press(question, 0, wait=wait)), wait[1]))
                await asyncio.wait_for(wait[0].wait(), 2)
        (first, send), (second, late) = tasks
        send.set()
        accepted = await first
        expected = "This was already saved."
        if reason:
            self.assertEqual(self.question_state(question), ("stale", reason))
            expected = ("This has expired. Please start again." if reason == "expired"
                        else "This is no longer available.")
            self.assertEqual(edits[-1]["content"].splitlines()[0], expected)
            await press(edits[-1]["view"], 3)  # the returned card's Back button
        await press(edits[-1]["view"], 0, f"e:{blue}")
        await press(edits[-1]["view"], 2)
        next_question = edits[-1]
        self.assertIn("Blue", next_question["content"])
        self.assertEqual([b.label for b in next_question["view"].children], ["Confirm", "Cancel"])
        late.set()
        delayed = await second
        retry = self.component(question)
        retry.id = accepted.id
        retry.message = self.component(next_question["view"]).message  # source already changed on redelivery
        await question.children[0].callback(retry)
        recovered = self.component(question)
        await recovery._decision(recovered, question.button.encode())
        self.assertIs(edits[-1], next_question)
        self.assertEqual(self.question_state(next_question["view"])[0], "open")
        for it in (delayed, retry, recovered):
            (kind, args, data), = it.response.calls
            self.assertEqual((kind, args[0], data["ephemeral"]), ("send_message", expected, True))
            self.assertIsNone(data.get("view"))
        with get_conn(self.db) as conn:
            self.assertEqual(bool(conn.execute("SELECT 1 FROM characters WHERE character_id=?", (red,)).fetchone()),
                             bool(reason))
            self.assertTrue(conn.execute("SELECT 1 FROM characters WHERE character_id=?", (blue,)).fetchone())

    def test_confirm_must_be_on_its_own_message(self):
        red, blue = (self.arun(self.question(self.archived(name))) for name in ("Red", "Blue"))
        for restart in (False, True):
            it = self.component(blue)
            it.data["custom_id"] = red.children[0].custom_id
            if restart:
                self.arun(recovery._decision(it, controls.bare(it.data["custom_id"])))
            else:
                self.arun(red.children[0].callback(it))
            kind, _, data = it.response.calls[0]
            self.assertEqual(kind, "send_message")
            self.assertTrue(data["ephemeral"])
            self.assertIsNone(data.get("view"))
            self.assertEqual([self.question_state(q)[0] for q in (red, blue)], ["open", "open"])

    def test_dismissed_deletion_retires_the_question(self):
        from cocbot.characters.service import InvestigatorService
        from engine.storage.connection import get_conn
        for action in ("restore", "delete"):
            number = self.archived(action)
            q = self.arun(self.question(number))
            with get_conn(self.db) as conn:
                getattr(InvestigatorService(conn), action)(ALICE, number)
            it = self.component(q)
            self.arun(q.children[0].callback(it))
            self.assertIn("This is no longer available.", it.response.calls[0][2]["content"])
            self.assertEqual(self.question_state(q), ("stale", "unavailable"))

    def test_delete_deadline_and_recovered_retry(self):
        from engine.storage.connection import get_conn
        from engine.table import actions
        number = self.archived("Hazel")
        q = self.arun(self.question(number))
        with patch.dict(actions.run.__kwdefaults__, clock=lambda: q.button.until + 1):
            for restart in (False, True):
                it = self.component(q)
                if restart:
                    self.arun(recovery._decision(it, q.button.encode()))
                else:
                    self.arun(q.children[0].callback(it))
                kind, args, data = it.response.calls[0]
                self.assertTrue(kind == "edit_message" or data["ephemeral"])
                self.assertIn("This has expired.", args[0] if args else data["content"])
                self.assertEqual(self.question_state(q), ("stale", "expired"))
                with get_conn(self.db) as conn:
                    self.assertTrue(conn.execute("SELECT 1 FROM characters WHERE character_id=?", (number,)).fetchone())

    def test_only_deletion_reports_a_deletion(self):
        from cocbot.characters.journal import tell
        from engine.table.records import Outcome, Say
        for other in ((1,), Outcome("done", redraw=("sheet:1",)), Outcome("done", say=(Say("Other", "private"),))):
            self.assertEqual(tell(None, other, None, "private"), ())

    def test_list_paginates_many_archived(self):
        from cocbot.characters.service import InvestigatorService
        from engine.storage.connection import get_conn
        with get_conn(self.db) as conn:
            svc = InvestigatorService(conn)
            for n in range(35):
                inv = svc.create(ALICE, f"Inv {n:02d} " + "x" * 50, occupation="y" * 100)
                if n >= 5:
                    svc.archive(ALICE, inv.id)
        it = self.list_press()
        self.arun(self.sub("list").callback(self.cog, it, True))
        seen = []
        while True:
            kwargs, = it.edited
            text = kwargs["content"]
            self.assertLessEqual(len(text), 2000)
            view = kwargs["view"]
            seen.extend(o.label.removeprefix("⭐ ") for o in view.children[0].options)
            nxt = next(c for c in view.children if getattr(c, "label", "") == "Next")
            if nxt.disabled:
                break
            self.assertLess(len(seen), 35)
            it = self.component(view, view.children.index(nxt))
            self.arun(nxt.callback(it))
        self.assertCountEqual(seen, [f"Inv {n:02d} " + "x" * 50 for n in range(35)])

    def test_select_everywhere_reports_server_override_and_unselect(self):
        self.finished(ALICE, "Ada")
        self.finished(ALICE, "Bram")
        it = fake_interaction(ALICE)
        self.arun(self.sub("select").callback(self.cog, it, "Bram", True))
        msg = it.response.calls[0][1][0]
        self.assertIn("is your default: outside campaign channels, your rolls use it in DMs", msg)
        self.assertIn("still applies in this server", msg)
        _, _, kwargs = self.check(ALICE, "listen")
        self.assertIn("Ada", kwargs["embed"].footer.text)

        it = fake_interaction(ALICE)
        self.arun(self.sub("unselect").callback(self.cog, it, False))
        self.assertIn("now uses **Bram**", it.response.calls[0][1][0])
        _, _, kwargs = self.check(ALICE, "listen")
        self.assertIn("Bram", kwargs["embed"].footer.text)

    # --- occupation creation through the Discord UI ------------------

    def _draft_with_characteristics(self, user=ALICE, name="Ada"):
        from cocbot.characters.service import InvestigatorService
        from engine.storage.connection import get_conn
        panel = self.create(user, name)
        with get_conn(self.db) as conn:
            InvestigatorService(conn).set_characteristics(user, panel.viewer.character, {
                "STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50})
        return panel.viewer.character

    def take_by_command(self, inv_id, occupation):
        """/character occupation, then its card's Take; the Take's reply."""
        it = fake_interaction(ALICE)
        self.arun(self.sub("occupation").callback(self.cog, it, occupation, str(inv_id)))
        card = it.response.calls[0][2]["view"]
        it = fake_interaction(ALICE)
        self.arun(card.take(it))
        return visible_reply(it)[2]

    def _occupation_id(self, key):
        from engine.storage.connection import get_conn
        with get_conn(self.db) as conn:
            return conn.execute("SELECT occupation_id FROM occupations WHERE key=?", (key,)).fetchone()[0]

    def test_full_occupation_creation_flow(self):
        from apps.discord_bot.creation.points_views import AllocationStepView
        from apps.discord_bot.creation.choices_views import ChoicesStepView
        from apps.discord_bot.creation.review_views import ReviewStepView
        from apps.discord_bot.creation.creation_views import render_step
        from apps.discord_bot.creation.occupation_views import OccupationStepView
        from apps.discord_bot.posts.panels import Ctx
        from engine.discord.sheet_editor import EditorView
        from apps.discord_bot.sheet.editor import render_panel

        inv_id = self._draft_with_characteristics()
        ctx = Ctx(self.db, ALICE, GUILD)
        panel = self.build(lambda: render_panel(ctx, inv_id)[1])
        it = fake_interaction(ALICE)
        self.arun(panel.creation_button.callback(it))
        kind, _, kw = it.response.calls[0]
        self.assertEqual(kind, "edit_message")
        self.assertIsInstance(kw["view"], OccupationStepView)
        self.assertIn("Occupation", kw["embed"].title)
        self.assertLessEqual(len(kw["embed"]), 6000)

        # occupation: its card, then Take -> choices
        it = fake_interaction(ALICE)
        self.arun(kw["view"].look(it, self._occupation_id("accountant")))
        kw = it.response.calls[0][2]
        it = fake_interaction(ALICE)
        self.arun(kw["view"].take(it))
        kw = visible_reply(it)[2]
        self.assertIn("Accountant", kw["content"])
        it = fake_interaction(ALICE)                   # "any 2 skills" is on its group's own panel
        self.arun(kw["view"].picker_buttons[0].callback(it))
        kw = it.response.calls[0][2]
        self.assertIsInstance(kw["view"], ChoicesStepView)

        # two "any" picks -> allocation
        it = fake_interaction(ALICE)
        self.arun(kw["view"].apply_pick(it, "psychology"))
        kw = visible_reply(it)[2]
        it = fake_interaction(ALICE)
        self.arun(kw["view"].apply_pick(it, "charm"))
        kw = visible_reply(it)[2]
        alloc = kw["view"]
        self.assertIsInstance(alloc, AllocationStepView)

        # occupation points through the one box: a refused line -> a preview that cannot be saved
        kw, modal = self._box(alloc, "occupation", lambda t: t.replace("Accounting: 0", "Accounting: 60")
                              .replace("Law: 0", "Law: 200"))
        self.assertIn("300 left", modal.title)
        self.assertIn("Law would be 205", kw["embed"].description)
        self.assertTrue(kw["view"].save_button.disabled)
        # edited again and saved as one batch, with the changes and the balance listed
        kw, _ = self._box(kw["view"], "occupation", lambda t: t.replace("Law: 200", "Law: 20"), edit=True)
        self.assertIn("Accounting 5 → 65 (+60 occupation)", kw["embed"].description)
        kw = self._press(kw["view"].save_button)
        self.assertIn("**Saved.**", kw["content"])
        self.assertIn("**Occupation** 80 of 300 · 220 left", kw["embed"].description)

        # Credit Rating via the slash command (the same preview), then review and finish
        it = fake_interaction(ALICE)
        self.arun(self.sub("allocate").callback(self.cog, it, "credit_rating", 40, None, str(inv_id)))
        kw = self._press(it.response.calls[0][2]["view"].save_button)
        self.assertIn("Credit Rating 0 → 40 (+40 occupation)", kw["content"])
        embed, review = self.build(lambda: render_step(ctx, inv_id, "review"))
        self.assertIsInstance(review, ReviewStepView)
        # passes, with notes (unspent points, age): amber, not the green tick
        self.assertIn("🟠 **Nothing stops Finish.**", embed.description)
        self.assertNotIn("✅", embed.description)
        # unspent points: first click asks for confirmation, second click finishes
        self.assertIn("unspent", review.finish_btn.label)
        it = fake_interaction(ALICE)
        self.arun(review._finish(it))
        kw = visible_reply(it)[2]
        self.assertIn("Click again", kw["content"])
        self.assertTrue(kw["view"].confirm)
        it = fake_interaction(ALICE)
        self.arun(kw["view"]._finish(it))
        kind, _, kw = visible_reply(it)
        self.assertIn("is created", kw["content"])
        self.assertIsInstance(kw["view"], EditorView)
        self.assertIn("Created (occupation rules checked)", kw["embed"].description)

        # /check uses the allocated value (5 base + 60)
        _, _, kw = self.check(ALICE, "accounting")
        self.assertIn("`65`", kw["embed"].description)

    def test_occupation_command_autocomplete_and_confirmation(self):
        inv_id = self._draft_with_characteristics()
        it = fake_interaction(ALICE)
        choices = self.arun(self.cog.occupation_autocomplete(it, "会计"))
        self.assertTrue(any("Accountant" in c.name for c in choices))
        self.assertLessEqual(len(choices), 25)

        self.take_by_command(inv_id, "accountant")          # the command shows the card; Take sets it
        it = fake_interaction(ALICE)
        self.arun(self.sub("allocate").callback(self.cog, it, "law", 30, None, str(inv_id)))
        self._press(it.response.calls[0][2]["view"].save_button)
        # changing now: the card says what goes back, and its Take button says so too
        it = fake_interaction(ALICE)
        self.arun(self.sub("occupation").callback(self.cog, it, "antiquarian", str(inv_id)))
        kw = it.response.calls[0][2]
        self.assertEqual(kw["view"].take_button.label, "Take Antiquarian and return 30 points")
        returned = [f.value for f in kw["embed"].fields if f.name == "Taking it returns"]
        self.assertIn("30 occupation points spent: Law 30", returned[0])
        from engine.storage.connection import get_conn
        with get_conn(self.db) as conn:
            self.assertEqual(conn.execute("SELECT occupation FROM investigators WHERE investigator_id=?",
                                          (inv_id,)).fetchone()[0], "Accountant")
        # Bob cannot use Alice's investigator
        it = fake_interaction(BOB)
        self.arun(self.sub("occupation").callback(self.cog, it, "antiquarian", str(inv_id)))
        self.assertIn("not found", it.response.calls[0][1][0].lower())

    def _accountant_ready_but_for(self, inv_id):
        from apps.discord_bot.creation.creation_views import creation
        from apps.discord_bot.posts.panels import Ctx
        with creation(Ctx(self.db, ALICE, GUILD)) as (_, svc):
            svc.set_occupation(ALICE, inv_id, "accountant")
            svc.set_pick(ALICE, inv_id, 6, 0, "psychology")
            svc.set_pick(ALICE, inv_id, 6, 1, "charm")
            svc.allocate(ALICE, inv_id, "credit_rating", occupation_points=40)

    def test_skill_command_cannot_bypass_creation_rules(self):
        inv_id = self._draft_with_characteristics()
        self._accountant_ready_but_for(inv_id)
        for skill, value in (("cthulhu_mythos", 30), ("occult", 150), ("listen", 60)):
            it = fake_interaction(ALICE)
            self.arun(self.sub("skill").callback(self.cog, it, skill, value, str(inv_id)))
            kind, args, kw = it.response.calls[0]
            self.assertIn("skill points", args[0])
            self.assertTrue(kw["ephemeral"])
        # the editor routes Finish to Review and disables manual skill entry
        from apps.discord_bot.posts.panels import Ctx
        from apps.discord_bot.sheet.editor import render_panel
        panel = self.build(lambda: render_panel(Ctx(self.db, ALICE, GUILD), inv_id)[1])
        self.assertTrue(panel.skill_button.disabled)
        self.assertEqual(panel.finish_button.label, "Review & finish")

    def test_hand_entered_values_must_be_reconciled_in_review(self):
        from apps.discord_bot.creation.review_views import ReviewStepView
        from apps.discord_bot.creation.creation_views import render_step
        from apps.discord_bot.posts.panels import Ctx
        inv_id = self._draft_with_characteristics()
        # Hand-entered skills from before choosing an occupation
        for skill, value in (("cthulhu_mythos", 30), ("listen", 60)):
            it = fake_interaction(ALICE)
            self.arun(self.sub("skill").callback(self.cog, it, skill, value, str(inv_id)))
        self._accountant_ready_but_for(inv_id)
        ctx = Ctx(self.db, ALICE, GUILD)
        embed, review = self.build(lambda: render_step(ctx, inv_id, "review"))
        self.assertIsInstance(review, ReviewStepView)
        self.assertTrue(review.finish_btn.disabled)
        self.assertTrue(any(f.name == "Hand-entered values to reconcile" for f in embed.fields))
        self.assertIn("Cthulhu Mythos is 30", embed.description)
        values = [o.value for o in review.reconcile_select.options]
        self.assertIn("discard:cthulhu_mythos", values)
        self.assertIn("convert:listen", values)

        it = fake_interaction(ALICE)
        self.arun(review.apply_reconcile(it, "convert:cthulhu_mythos"))          # refused
        self.assertIn("discard", visible_reply(it)[1][0])
        it = fake_interaction(ALICE)
        self.arun(review.apply_reconcile(it, "discard:cthulhu_mythos"))
        review2 = visible_reply(it)[2]["view"]
        it = fake_interaction(ALICE)
        self.arun(review2.apply_reconcile(it, "convert:listen"))
        kw = visible_reply(it)[2]
        self.assertFalse(kw["view"].finish_btn.disabled)
        self.assertFalse(any(f.name == "Hand-entered values to reconcile" for f in kw["embed"].fields))
        it = fake_interaction(ALICE)
        self.arun(kw["view"].finish_btn.callback(it))
        self.arun(visible_reply(it)[2]["view"].finish_btn.callback(fake_interaction(ALICE)))
        # /check now uses the converted value
        _, _, ck = self.check(ALICE, "listen")
        self.assertIn("`60`", ck["embed"].description)

    def test_formula_choice_select(self):
        from apps.discord_bot.creation.points_views import AllocationStepView
        from apps.discord_bot.creation.creation_views import render_step
        from apps.discord_bot.posts.panels import Ctx
        inv_id = self._draft_with_characteristics()
        it = fake_interaction(ALICE)
        self.take_by_command(inv_id, "private_investigator")
        ctx = Ctx(self.db, ALICE, GUILD)
        embed, view = self.build(lambda: render_step(ctx, inv_id, "allocation"))
        self.assertIsInstance(view, AllocationStepView)
        labels = {o.value: o.label for o in view.stat_select.options}
        self.assertEqual(labels["DEX"], "DEX×2 = 140 (suggested)")
        self.assertEqual(labels["STR"], "STR×2 = 120")
        it = fake_interaction(ALICE)
        self.arun(view.choose_stat(it, "STR"))
        kw = it.response.calls[0][2]
        self.assertIn("STR", kw["content"])
        self.assertIn("270", kw["embed"].description)      # EDU 75×2 + STR 60×2


    def _alloc_view(self, inv_id, ctx=None, **state):
        from apps.discord_bot.creation.creation_views import render_step
        from apps.discord_bot.posts.panels import Ctx
        return self.build(lambda: render_step(ctx or Ctx(self.db, ALICE, GUILD), inv_id, "allocation", **state))

    def _box(self, view, pool, change, edit=False):
        """Open a pool's box (from a preview, use Edit again), change its text, submit it: (reply, form)."""
        from apps.discord_bot.creation.points_views import PointsBoxModal
        if edit:
            it = fake_interaction(ALICE)
            self.arun(view.edit_button.callback(it))
            modal = it.response.calls[0][1][0]
        else:
            modal = self.build(lambda: PointsBoxModal(view, pool))
        set_input(modal.box, change(modal.box.default))
        it = fake_interaction(ALICE)
        self.arun(modal.on_submit(it))
        return it.response.calls[0][2], modal

    def _press(self, button):
        it = fake_interaction(ALICE)
        self.arun(button.callback(it))
        return visible_reply(it)[2]

    def _submit(self, modal, values):
        for key, (ti, _) in modal.inputs.items():
            set_input(ti, values.get(key, ""))
        it = fake_interaction(ALICE)
        self.arun(modal.on_submit(it))
        return visible_reply(it)[2]

    def test_points_box_reads_generously_and_saves_nothing_until_asked(self):
        """A box line is a skill and a number in any of the usual spellings, a specialization named in
        full is defined by the save; a line it cannot read is listed, not guessed at; submitting saves nothing."""
        from engine.storage.connection import get_conn
        from cocbot.occupations.choices import load_points
        inv_id = self._draft_with_characteristics()
        self._accountant_ready_but_for(inv_id)
        _, view = self._alloc_view(inv_id)
        typed = "listen=40\n图书馆使用：30\nArt/Craft (Pottery) 20\nLisen 5\n# a note\n\nSpot Hidden +5\nListen: 3.5"
        kw, _ = self._box(view, "interest", lambda t: typed)
        desc = kw["embed"].description
        for line in ("Listen 20 → 60 (+40 interest)", "Library Use 20 → 50 (+30 interest)",
                     "Art/Craft (Pottery) 5 → 25 (+20 interest)", "Line 4 “Lisen 5”: no skill has that name.",
                     "Line 7 “Spot Hidden +5”: write the points", "Line 8 “Listen: 3.5”: it does not end"):
            self.assertIn(line, desc)
        self.assertTrue(kw["view"].save_button.disabled)
        with get_conn(self.db) as conn:
            self.assertEqual(load_points(conn, inv_id), {"credit_rating": (40, 0)})      # nothing saved
            self.assertIsNone(conn.execute("SELECT 1 FROM skill_defs WHERE key = 'art_craft__pottery'").fetchone())
        kw, modal = self._box(kw["view"], "interest", lambda t: t.replace("\nLisen 5", "").split("\nSpot Hidden +5")[0],
                              edit=True)
        self.assertEqual(modal.box.default, typed)                        # Edit again: what was typed
        kw = self._press(kw["view"].save_button)
        self.assertIn("**Personal interest** 90 of 160", kw["embed"].description)
        with get_conn(self.db) as conn:
            self.assertEqual(load_points(conn, inv_id)["art_craft__pottery"], (0, 20))

    def test_points_box_moves_points_when_the_pool_is_spent(self):
        """One box is checked as a whole: with the pool spent, points move from one skill to another."""
        inv_id = self._draft_with_characteristics()
        self._accountant_ready_but_for(inv_id)          # Credit Rating 40 occupation points
        _, view = self._alloc_view(inv_id)
        spend = {"Accounting: 0": "Accounting: 70", "Law: 0": "Law: 70", "Library Use: 0": "Library Use: 70",
                 "Listen: 0": "Listen: 50"}

        def spend_all(text):
            for old, new in spend.items():
                text = text.replace(old, new)
            return text
        kw, _ = self._box(view, "occupation", spend_all)
        kw = self._press(kw["view"].save_button)
        self.assertIn("**Occupation** 300 of 300 · 0 left ✓", kw["embed"].description)
        kw, modal = self._box(kw["view"], "occupation", lambda t: t.replace("Accounting: 70", "Accounting: 40")
                              .replace("Persuade: 0", "persuade=30"))
        self.assertIn("Accounting: 70", modal.box.default)               # the box opens with what is saved
        self.assertIn("0 left", modal.title)
        self.assertIn("Accounting 75 → 45 (-30 occupation)", kw["embed"].description)
        self.assertIn("Persuade 10 → 40 (+30 occupation)", kw["embed"].description)
        kw = self._press(kw["view"].save_button)
        self.assertIn("**Saved.**", kw["content"])
        self.assertIn("**Occupation** 300 of 300 · 0 left ✓", kw["embed"].description)

    def test_choice_picker_categories_search_and_navigation(self):
        """Grouped choices: tick skills across categories and search, then save the group once."""
        from apps.discord_bot.creation.choices_views import ChoicesStepView
        from apps.discord_bot.creation.skill_picker_views import SkillSearchModal
        from apps.discord_bot.creation.creation_views import render_step
        from apps.discord_bot.posts.panels import Ctx
        from engine.storage.connection import get_conn
        from cocbot.occupations.choices import load_picks
        inv_id = self._draft_with_characteristics()
        it = fake_interaction(ALICE)
        view = self.take_by_command(inv_id, "accountant")["view"]
        it = fake_interaction(ALICE)                   # "any 2 skills" is on its group's own panel
        self.arun(view.picker_buttons[0].callback(it))
        view = it.response.calls[0][2]["view"]
        self.assertIsInstance(view, ChoicesStepView)
        # "any 2 skills": too many for one menu -> category select first, no skill menu yet
        self.assertTrue(hasattr(view, "category_select"))
        self.assertFalse(hasattr(view, "skill_select"))
        self.assertLessEqual(len(view.category_select.options), 25)
        self.assertTrue(view.save_button.disabled)                 # nothing to save yet
        # pick a category: a multi-select allowing up to 2
        it = fake_interaction(ALICE)
        self.arun(view.picker_navigate(it, category="social", query="", page=0))
        kw = it.response.calls[0][2]
        view = kw["view"]
        keys = [o.value for o in view.skill_select.options]
        self.assertIn("charm", keys)
        self.assertNotIn("credit_rating", keys)                    # never selectable as a choice
        self.assertEqual(view.skill_select.max_values, 2)
        self.assertIn("Category: **Social**", kw["embed"].description)
        self.assertIn("0/2 choices made · 2 remaining", kw["embed"].description)
        # tick Charm: shown as selected but not saved
        it = fake_interaction(ALICE)
        self.arun(view.picker_selected_many(it, ["charm"]))
        kw = it.response.calls[0][2]
        self.assertIn("Selected (1/2): Charm", kw["embed"].description)
        self.assertIn("Not saved yet", kw["embed"].description)
        with get_conn(self.db) as conn:
            self.assertEqual(load_picks(conn, inv_id), {})
        # search (Chinese) keeps the selection; Charm is shown ticked
        modal = self.build(lambda: SkillSearchModal(kw["view"]))
        set_input(modal.query_input, "魅惑")
        it = fake_interaction(ALICE)
        self.arun(modal.on_submit(it))
        kw = it.response.calls[0][2]
        self.assertEqual([(o.value, o.default) for o in kw["view"].skill_select.options], [("charm", True)])
        modal = self.build(lambda: SkillSearchModal(kw["view"]))
        set_input(modal.query_input, "psych")
        it = fake_interaction(ALICE)
        self.arun(modal.on_submit(it))
        view = it.response.calls[0][2]["view"]
        self.assertEqual([o.value for o in view.skill_select.options][:1], ["psychology"])
        # the second tick fills the group and returns no points: saved at once -> allocation
        it = fake_interaction(ALICE)
        self.arun(view.picker_selected_many(it, ["psychology"]))
        self.assertIn("All occupation skills chosen", visible_reply(it)[2]["content"])
        with get_conn(self.db) as conn:
            self.assertEqual(load_picks(conn, inv_id), {(6, 0): "charm", (6, 1): "psychology"})
        # come back: saved choices are pre-ticked; swap Charm for Dodge
        _, view = self.build(lambda: render_step(Ctx(self.db, ALICE, GUILD), inv_id, "choices", group=0))
        self.assertEqual(view.draft, ("charm", "psychology"))
        it = fake_interaction(ALICE)
        self.arun(view.picker_navigate(it, category="social", query="", page=0))
        social = it.response.calls[0][2]["view"]
        still_ticked = [o.value for o in social.skill_select.options if o.default and o.value != "charm"]
        it2 = fake_interaction(ALICE)
        self.arun(social.picker_selected_many(it2, still_ticked))                  # untick Charm only
        it3 = fake_interaction(ALICE)
        self.arun(it2.response.calls[0][2]["view"].picker_navigate(it3, category="physical", query="", page=0))
        it4 = fake_interaction(ALICE)
        self.arun(it3.response.calls[0][2]["view"].picker_selected_many(it4, ["dodge"]))   # full again: saved
        self.assertIn("Saved: Psychology, Dodge", visible_reply(it4)[2]["content"])
        with get_conn(self.db) as conn:
            self.assertEqual(load_picks(conn, inv_id), {(6, 0): "psychology", (6, 1): "dodge"})

    def test_interest_picker_opens_points_modal(self):
        from apps.discord_bot.creation.points_views import PointsBoxModal
        inv_id = self._draft_with_characteristics()
        self._accountant_ready_but_for(inv_id)
        _, view = self._alloc_view(inv_id)
        it = fake_interaction(ALICE)
        self.arun(view._find("interest")(it))
        picker = it.response.calls[0][2]["view"]
        it = fake_interaction(ALICE)
        self.arun(picker.picker_navigate(it, category="physical", query="", page=0))
        picker = it.response.calls[0][2]["view"]
        self.assertIn("climb", [o.value for o in picker.skill_select.options])
        it = fake_interaction(ALICE)
        self.arun(picker.picker_selected_many(it, ["climb"]))
        kind, (modal,), _ = it.response.calls[0]
        self.assertEqual(kind, "send_modal")
        self.assertIsInstance(modal, PointsBoxModal)
        self.assertIn("Climb: 0", modal.box.default)
        set_input(modal.box, "Climb: 30")
        it = fake_interaction(ALICE)
        self.arun(modal.on_submit(it))
        preview = visible_reply(it)[2]["view"]
        self.assertFalse(preview.save_button.disabled)

    def test_language_command_and_chinese_wizard(self):
        from apps.discord_bot.posts.panels import Ctx
        inv_id = self._draft_with_characteristics()
        cmd = self.bot.tree.get_command("language")
        # The shared command offers the game's languages, and both for a pair.
        self.assertEqual([(c.value, c.name) for c in cmd.parameters[0].choices],
                         [("en", "English"), ("zh", "简体中文"), ("both", "English + 简体中文")])
        it = fake_interaction(ALICE)
        self.arun(cmd.callback(it, None))
        self.assertIn("English", it.response.calls[0][1][0])
        it = fake_interaction(ALICE)
        self.arun(cmd.callback(it, SimpleNamespace(value="zh")))
        # the shared confirmation, then this game's own note
        self.assertEqual(it.response.calls[0][1][0], "显示语言已设为 **简体中文**。搜索仍可使用中文或英文。")
        # the cog now builds a Chinese context for Alice, but not for Bob
        self.assertEqual(self.cog.ctx(fake_interaction(ALICE)).lang, "zh")
        self.assertEqual(self.cog.ctx(fake_interaction(BOB)).lang, "en")
        kw = self.take_by_command(inv_id, "会计师")
        self.assertIn("职业已设为 **会计师**", kw["content"])
        self.assertIn("第 4/6 步 · 技能选择", kw["embed"].title)      # the Age step is step 2
        self.assertEqual(kw["view"].picker_buttons[0].label, "选择：任意 2 项其他技能")
        # Chinese errors
        it = fake_interaction(ALICE)
        self.arun(self.sub("allocate").callback(self.cog, it, "climb", 10, None, str(inv_id)))
        kw = it.response.calls[0][2]                       # the preview, with the refusal
        self.assertIn("职业点数只能分配给本职技能和信誉", kw["embed"].description)
        self.assertTrue(kw["view"].save_button.disabled)
        # bilingual
        it = fake_interaction(ALICE)
        self.arun(cmd.callback(it, SimpleNamespace(value="both")))
        embed, _ = self._alloc_view(inv_id, Ctx(self.db, ALICE, GUILD, "both"))
        self.assertIn("Skill points", embed.title)
        self.assertIn("技能点数", embed.title)


if __name__ == "__main__":
    unittest.main()
