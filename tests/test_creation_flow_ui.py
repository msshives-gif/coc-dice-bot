"""Character creation on a phone (mocked interactions, real database).

/character create opens a Pulp hero on the Archetype step; the sheet editor's buttons fit a phone;
a full group of occupation choices saves itself unless it returns points; Review shows an amber
line, not a green tick, over notes; the notes of a finished creation stay on the sheet.

Expected values come from the screen layout ("Finish unchecked",
last in the last row) and catalogue texts, not from the code under test.
"""
import asyncio
import os
import re
import unittest
from unittest import mock

from tests.fakes import HAVE_DISCORD, visible_reply, as_discord, fake_interaction, set_input
from tests.test_pulp_discord_creation import CJK, check_embed_limits, check_view_limits

if HAVE_DISCORD:
    from engine.discord.bot import GameBot, register_commands

ALICE, BOB, KEEPER = 111111111111111111, 222222222222222222, 333333333333333333
GUILD = 900000000000000001
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 50, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}
AGE_NOTE_EN = "No age set: age modifiers not applied"      # the age line (no age given here)
AGE_NOTE_ZH = "未填写年龄：未应用年龄调整"


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class CreationFlowUITests(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"COC_DEFAULT_RULESET": "coc7e"})
        self.env.start()
        self.addCleanup(self.env.stop)     # also when set-up fails after this line
        from apps.discord_bot.sheet.characters_cog import CharacterCog
        from tests.helpers import prepared_db
        self.db, _ = self.enterContext(prepared_db(in_memory=True))
        self.loop = asyncio.new_event_loop()
        self.bot = GameBot(db_path=self.db)
        self.cog = CharacterCog(self.bot, self.db)
        self.arun(self.bot.add_cog(self.cog))
        register_commands(self.bot)

    def tearDown(self):
        try:
            self.loop.run_until_complete(self.bot.close())
        except Exception:
            pass
        self.loop.close()

    # --- helpers --------------------------------------------------------------------------------
    def arun(self, coro):
        return self.loop.run_until_complete(coro)

    def build(self, factory):
        async def _make():
            return factory()
        return self.arun(_make())

    def ctx(self, lang="en", channel_id=None):
        from apps.discord_bot.posts.panels import Ctx
        return Ctx(self.db, ALICE, GUILD, lang, channel_id=channel_id)

    def conn(self):
        from engine.storage.connection import get_conn
        return get_conn(self.db)

    def inv(self, inv_id):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as conn:
            return InvestigatorService(conn).get(ALICE, inv_id)

    def click(self, callback, *args):
        it = fake_interaction(ALICE)
        from tests.fakes import editor_press
        editor_press(it, callback, self.db)
        self.arun(as_discord(callback, it, *args))
        return visible_reply(it)

    def create(self, name, ruleset=None):
        from discord import app_commands
        it = fake_interaction(ALICE)
        choice = None if ruleset is None else app_commands.Choice(name=ruleset, value=ruleset)
        self.arun(self.cog.app_command.get_command("create").callback(self.cog, it, choice))
        _, (modal,), _ = it.response.calls[0]
        set_input(modal.name_input, name)
        for ti in (modal.occupation_input, modal.age_input, modal.residence_input, modal.birthplace_input):
            set_input(ti, "")
        submit = fake_interaction(ALICE)
        self.arun(modal.on_submit(submit))
        kind, _, kw = submit.response.calls[0]
        self.assertEqual(kind, "send_message")
        self.assertTrue(kw["ephemeral"])
        return kw

    def panel(self, inv_id, lang="en", **kw):
        from apps.discord_bot.sheet.editor import render_panel
        return self.build(lambda: render_panel(self.ctx(lang, **kw), inv_id))

    def test_shared_form_keeps_first_submit_during_defer(self):
        from engine.discord import announcer

        async def submit_twice():
            form = announcer.Modal(title="Name")
            field = form.add_text("Name")
            form.build_card = object()
            seen = []

            async def accept(interaction):
                await asyncio.sleep(0)  # the other delivery reaches discord.py before we read the field
                seen.append(field.value)

            form.on_submit = accept
            first, second = fake_interaction(BOB), fake_interaction(KEEPER)
            await asyncio.gather(*(form._scheduled_task(it, [dict(type=4, custom_id=field.custom_id, value=value)], {})
                                   for it, value in ((first, "June"), (second, "May"))))
            self.assertEqual(seen, ["June"])
            self.assertTrue(second.response.calls[0][2]["ephemeral"])

        self.arun(submit_twice())

    def test_open_press_requires_displayed_message_and_never_queues(self):
        from types import SimpleNamespace
        from engine.discord import delivery, open_build
        from engine.storage import builds
        from engine.storage.one_tx import one_tx

        iid = self.seven()
        with self.conn() as db, one_tx(db) as tx:
            builds.start(tx, iid, ALICE, GUILD, 12, "original")
            tx.execute("UPDATE open_builds SET message='40'")
            card = open_build.Card(builds.read(tx, iid), "en")
        _, view = self.panel(iid)
        card.bind(view)
        button = view.bio_button
        accepted = []

        async def press(message):
            it = fake_interaction(BOB)
            it.client, it.channel_id = self.bot, 12
            it.message = SimpleNamespace(id=message)
            it.data = dict(custom_id=button.custom_id)
            async def accept():
                accepted.append(builds.owner(BOB, iid))
            await open_build.dispatch(it, view, accept, (), {})
            if it.response.calls:
                self.assertTrue(it.response.calls[0][2]["ephemeral"])

        async def run():
            await press(41)
            async with delivery.edit_lock(self.db, 12, 40):
                await press(40)
            await press(40)

        self.arun(run())
        self.assertEqual(accepted, [ALICE])

    def test_creator_keeps_own_input_and_can_revoke_after_channel_refuses(self):
        import discord
        from types import SimpleNamespace
        from apps.discord_bot.sheet.editor import CreateModal
        from engine.discord import interactions

        async def run():
            form = CreateModal(self.ctx(channel_id=12), "coc7e", open_build=True)
            alice, bob = fake_interaction(ALICE, GUILD), fake_interaction(BOB, GUILD)
            for it in (alice, bob):
                it.client, it.channel_id, it.message = self.bot, 12, None
                it.channel = SimpleNamespace(id=12, type=discord.ChannelType.text)
                it.type = discord.InteractionType.modal_submit
                it.data = {"custom_id": form.custom_id}

            async def submit(it, name):
                await form._scheduled_task(it, [dict(type=4, custom_id=form.name_input.custom_id, value=name)], {})

            defer = alice.response.defer
            async def overlap(*args, **kwargs):
                await submit(bob, "May")
                await defer(*args, **kwargs)

            alice.response.defer = overlap
            with mock.patch.object(interactions, "send_public", side_effect=PermissionError) as post:
                await submit(alice, "June")
                with self.conn() as db:
                    self.assertEqual(db.execute("SELECT name FROM investigators").fetchone()[0], "June")
                stop = alice.edited[-1]["view"].children[0]
                revoke = fake_interaction(ALICE, GUILD)
                revoke.client, revoke.channel_id = self.bot, 13
                await stop.callback(revoke)
                post.assert_awaited_once()
            with self.conn() as db:
                self.assertIsNone(db.execute("SELECT 1 FROM open_builds").fetchone())
                self.assertIsNone(db.execute("SELECT 1 FROM build_presses").fetchone())

        self.arun(run())

    def test_open_lifecycle(self):
        from cocbot.characters.service import InvestigatorService
        from engine.storage import builds
        from engine.storage.one_tx import one_tx

        iid = self.seven()
        with self.conn() as db:
            svc = InvestigatorService(db)
            with one_tx(db) as tx:
                first = builds.start(tx, iid, ALICE, GUILD, 12, "first")
            for owner, channel in ((BOB, 12), (ALICE, 13), (ALICE, None)):
                with self.assertRaises(builds.Expired), one_tx(db) as tx:
                    builds.start(tx, iid, owner, GUILD, channel, "second", reopen=True)
            with one_tx(db) as tx:
                new = builds.start(tx, iid, ALICE, GUILD, 12, "second", reopen=True)

            def attempt(build, fail=False):
                press = builds.Press(build, "save", str(BOB), lambda tx, channel: None)
                token = builds.current.set(press)
                try:
                    with one_tx(db) as tx:
                        InvestigatorService(tx).select(ALICE, iid, GUILD)
                        if fail:
                            raise ValueError("abandon this save")
                finally:
                    builds.current.reset(token)

            with self.assertRaises(builds.Expired):
                attempt(first)
            with self.assertRaises(ValueError):
                attempt(new, fail=True)
            self.assertIsNone(svc.active(BOB, GUILD))
            attempt(new)
            with self.assertRaises(builds.Expired):
                attempt(builds.read(db, iid))
            self.assertEqual(svc.active(ALICE, GUILD).id, iid)
            self.assertIsNone(svc.active(BOB, GUILD))
            self.assertEqual(db.execute("SELECT presser FROM build_presses WHERE request='save'").fetchone()[0],
                             str(BOB))
            copy = svc.copy(ALICE, iid, "Other")
            self.assertIsNone(builds.read(db, copy.id))
            self.assertIsNone(db.execute("SELECT 1 FROM build_presses WHERE run='first'").fetchone())
            svc.archive(ALICE, iid)
            self.assertIsNone(db.execute("SELECT 1 FROM build_presses").fetchone())
            svc.restore(ALICE, iid)
            self.assertIsNone(builds.read(db, iid))

    def step(self, inv_id, step=None, lang="en", **state):
        from apps.discord_bot.creation.creation_views import render_step
        return self.build(lambda: render_step(self.ctx(lang), inv_id, step, **state))

    def seven(self, name="Bram", chars=True, occupation=None, picks=(), credit=None):
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.service import CreationService
        with self.conn() as conn:
            svc = InvestigatorService(conn)
            inv = svc.create(ALICE, name, "coc7e")
            if chars:
                svc.set_characteristics(ALICE, inv.id, FULL)
            if occupation:
                CreationService(conn).set_occupation(ALICE, inv.id, occupation)
            for slot, pick, key in picks:
                CreationService(conn).set_pick(ALICE, inv.id, slot, pick, key)
            if credit is not None:
                CreationService(conn).allocate(ALICE, inv.id, "credit_rating", occupation_points=credit)
        return inv.id

    def pulp(self, name="Ada", archetype=None, core=None, rolled=False):
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        with self.conn() as conn:
            svc = InvestigatorService(conn)
            inv = svc.create(ALICE, name, "pulp")
            if archetype:
                PulpService(conn).set_archetype(ALICE, inv.id, archetype, core)
            if rolled:
                svc.roll_characteristics(ALICE, inv.id)
        return inv.id

    @staticmethod
    def rows(view):
        """Button labels by row, in the order Discord shows them."""
        out = {}
        for item in view.children:
            out.setdefault(item.row, []).append(item.label)
        return out

    # --- /character create goes into the guided flow ---------------------------------------
    def test_create_pulp_hero_opens_the_archetype_step(self):
        from apps.discord_bot.creation.pulp_creation_views import ArchetypeStepView
        from engine.discord.sheet_editor import EditorView
        kw = self.create("Ada", "pulp")
        view, embed = kw["view"], kw["embed"]
        self.assertIsInstance(view, ArchetypeStepView)                   # not the sheet editor
        self.assertIn("Archetype", embed.title)
        self.assertIn("Rules: **Pulp Cthulhu**", kw["content"])         # still says which rules
        self.assertNotIn("Archetype** button", kw["content"])          # no pointer to an editor button
        self.assertLessEqual(len(kw["content"]), 2000)
        check_embed_limits(self, embed)
        check_view_limits(self, view)
        # the sheet stays reachable from the step menu
        options = {o.value: o.label for o in view.pulp_nav.options}
        self.assertEqual(options["sheet"], "Sheet")
        view.pulp_nav._values = ["sheet"]
        _, _, kw = self.click(view.pulp_nav.callback)
        self.assertIsInstance(kw["view"], EditorView)
        self.assertEqual(self.inv(kw["view"].viewer.character).name, "Ada")


    def test_standard_7e_investigator_still_lands_on_the_sheet_editor(self):
        from engine.discord.sheet_editor import EditorView
        kw = self.create("Bram", "coc7e")
        self.assertIsInstance(kw["view"], EditorView)
        self.assertIn("Rules: **Call of Cthulhu 7e**", kw["content"])

    def test_taking_an_occupation_early_shows_the_save_and_the_missing_step(self):
        from engine.discord.sheet_editor import EditorView
        from cocbot.characters.service import InvestigatorService

        iid = self.seven(chars=False)
        with self.conn() as conn:
            InvestigatorService(conn).update_bio(ALICE, iid, age=35)
        _, card = self.step(iid, "occupation", card="archaeologist")
        _, _, taken = self.click(card.take_button.callback)
        self.assertIn("Occupation set to **Archaeologist**", taken["content"])
        self.assertNotIn("check and finish", taken["content"])
        self.assertIsInstance(taken["view"], EditorView)
        with self.conn() as conn:
            InvestigatorService(conn).set_characteristics(ALICE, iid, FULL)
        _, card = self.step(iid, "occupation", card="accountant")
        _, _, taken = self.click(card.take_button.callback)
        self.assertIn("Step 2 of 6 · Age", taken["embed"].title)
        self.assertNotIn("check and finish", taken["content"])
        _, occupations = self.step(iid, "occupation")
        _, _, kept = self.click(occupations.keep_button.callback)
        self.assertIn("Step 2 of 6 · Age", kept["embed"].title)
        self.assertNotIn("check and finish", kept["content"])

    def test_keep_and_take_on_an_old_screen_show_the_changed_draft(self):
        from cocbot.occupations.service import CreationService

        iid = self.seven(chars=False, occupation="archaeologist")
        _, occupations = self.step(iid, "occupation")
        _, card = self.step(iid, "occupation", card="doctor")
        with self.conn() as conn:
            CreationService(conn).set_occupation(ALICE, iid, "accountant")
        for button in (occupations.keep_button, card.take_button):
            _, _, reply = self.click(button.callback)
            self.assertIn("This screen was out of date", reply["content"])
            self.assertEqual(reply["view"].rev, self.inv(iid).rev)
        self.assertEqual(self.inv(iid).occupation, "Accountant")

    def test_resume_commands_reopen_the_named_drafts_first_unfinished_step(self):
        from apps.discord_bot.creation.points_views import preview_screen
        from engine.discord.sheet_editor import EditorView
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.service import CreationService
        from engine.text.preferences import set_language

        def follow(text, iid, step):
            match = re.search(r"/character (\w+) investigator:(\d+)", text)
            self.assertIsNotNone(match, text)
            cmd, ref = match.groups()
            it = fake_interaction(ALICE)
            self.arun(self.cog.app_command.get_command(cmd).callback(self.cog, it, ref))
            view = it.response.calls[0][2]["view"]
            if step == "characteristics":
                self.assertIsInstance(view, EditorView)
                self.assertEqual(view.viewer.character, iid)
                self.assertIn(view.chars2_button, view.children)  # includes Luck
            else:
                self.assertEqual((view.investigator_id, view.drawn[0]), (iid, step))

        self.create("Active", "coc7e")  # bare commands would open this one
        for lang in ("en", "zh"):
            with self.conn() as conn:
                set_language(conn, ALICE, lang)
            created = self.create("Ada " + lang, "pulp")
            hero = created["view"].investigator_id
            follow(created["content"], hero, "archetype")
            follow(created["embed"].footer.text, hero, "archetype")
            _, _, taken = self.click(created["view"].take, "adventurer", "DEX")
            follow(taken["embed"].footer.text, hero, "characteristics")
            with self.conn() as conn:
                InvestigatorService(conn).set_characteristics(ALICE, hero, FULL)
            follow(self.step(hero, "talents", lang)[0].footer.text, hero, "talents")

            seven = self.seven("Bram " + lang)
            for iid, occ, first in ((seven, "archaeologist", "choices"), (hero, "pulp_archaeologist", "talents")):
                with self.conn() as conn:
                    CreationService(conn).set_occupation(ALICE, iid, occ)
                for screen, state in (("occupation", {}), ("choices", {}), ("choices", {"group": 0}),
                                      ("allocation", {}), ("review", {})):
                    follow(self.step(iid, screen, lang, **state)[0].footer.text, iid, first)
                embed, _ = self.build(lambda: preview_screen(self.ctx(lang), iid, "interest", text="Listen: 5"))
                follow(embed.footer.text, iid, first)
            with self.conn() as conn:
                InvestigatorService(conn).set_characteristics(ALICE, seven, {"LUCK": None})
            follow(self.step(seven, "review", lang)[0].footer.text, seven, "characteristics")


    def test_full_roll_preserves_partial_sheets_until_confirmed(self):
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.service import CreationService
        from tests.test_quick_fire_skills import QUICK

        def ask(iid, view):
            before = self.inv(iid)
            _, _, reply = self.click(view.roll_button.callback)
            after = self.inv(iid)
            self.assertEqual((after.characteristics, after.luck), (before.characteristics, before.luck))
            self.assertEqual(reply["view"].asks["what"], "roll")
            return reply["view"]

        seven = self.seven(chars=False, occupation="accountant")
        hero = self.pulp(archetype="adventurer", core="DEX")
        with self.conn() as conn:
            svc = InvestigatorService(conn)
            svc.set_characteristics(ALICE, seven, {"LUCK": 0})
            svc.set_characteristics(ALICE, hero, dict(QUICK, LUCK=None))
            CreationService(conn).set_occupation(ALICE, hero, "pulp_archaeologist")

        # Standard Review opens the editor. Pulp Review and the step menu both offer a roll.
        _, review = self.step(seven, "review")
        ask(seven, self.click(review.fix_buttons[0].callback)[2]["view"])
        original = self.inv(hero)
        cancel = ask(hero, self.panel(hero)[1])
        self.assertIn("Cancelled", self.click(cancel.children[1].callback)[2]["content"])
        self.assertEqual(self.inv(hero).characteristics, original.characteristics)
        self.assertIsNone(self.inv(hero).luck)
        _, points = self.step(hero, "allocation")
        review_button = next(b for b in points.children if getattr(b, "label", "") == "Review")
        review = self.click(review_button.callback)[2]["view"]
        ask(hero, self.click(review.fix_buttons[0].callback)[2]["view"])
        points.pulp_nav._values = ["archetype"]
        confirm = ask(hero, self.click(points.pulp_nav.callback)[2]["view"])
        self.click(confirm.children[0].callback)
        self.assertIsNotNone(self.inv(hero).luck)

    def test_core_preview_survives_stale_take_without_overwriting_the_new_core(self):
        iid = self.pulp()
        _, first = self.step(iid, "archetype", preview="adventurer")
        _, other = self.step(iid, "archetype", preview="adventurer")
        self.click(other.core_buttons[0].callback)
        stale = self.click(first.core_buttons[1].callback)[2]
        self.assertIn("Nothing was saved", stale["content"])
        self.assertEqual(self.inv(iid).core_characteristic, "DEX")
        self.assertIn("Adventurer with core APP", [b.label for b in stale["view"].core_buttons])

    def test_quick_fire_back_keeps_bad_core_for_correction_and_saves_only_on_request(self):
        hero = self.pulp(archetype="adventurer", core="DEX")
        form = self.click(self.panel(hero)[1].quick_fire_button.callback)[1][0]
        set_input(form.box, "90 70 60 80 60 50 50 40")
        invalid = self.click(form.on_submit)[2]
        self.assertIn("DEX takes 90", invalid["embed"].description)
        ask = self.click(invalid["view"].children[2].callback)[2]["view"]
        self.assertTrue(ask.save_button.disabled)
        self.assertIsNone(self.inv(hero).characteristics["DEX"])
        again = self.click(ask.keep_button.callback)[2]["view"]
        form = self.click(again.children[1].callback)[1][0]
        self.assertIn("90 70 60 80", form.box.default)
        set_input(form.box, "80 70 60 90 60 50 50 40")
        valid = self.click(form.on_submit)[2]["view"]
        ask = self.click(valid.children[2].callback)[2]
        self.assertIn("DEX 90", ask["content"])
        self.click(ask["view"].save_button.callback)
        self.assertEqual(self.inv(hero).characteristics["DEX"], 90)

    def test_old_editor_and_recovered_method_cannot_bypass_finish_or_rules_switch(self):
        from apps.discord_bot.creation.characteristic_methods import MethodModal
        from apps.discord_bot.recovery.question_recovery import recover
        from engine.discord.controls import bare

        def check(iid, method, numbers, old_button):
            with self.subTest(button=method):
                kind, _, reply = self.click(old_button.callback)
                self.assertEqual(kind, "edit_message")
                self.assertIn("out of date", reply["content"])
            # A question made by an older bot could have the new revision already.
            with self.subTest(recovered=method):
                before = self.inv(iid)
                form = self.build(lambda: MethodModal(self.ctx(channel_id=900), before, method))
                set_input(form.box, numbers)
                preview = self.click(form.on_submit)[2]["view"]
                custom = bare(preview.save_button.custom_id)
                restored, _ = self.build(lambda: recover(self.db, ALICE, 900, "en", custom=custom))
                leave = self.click(restored.children[2].callback)[2]["view"]
                kind, _, reply = self.click(leave.save_button.callback)
                self.assertEqual(kind, "send_message")
                self.assertTrue(reply["ephemeral"])
                self.assertEqual(self.inv(iid).rev, before.rev)
                self.assertEqual(self.inv(iid).characteristics, before.characteristics)

        iid = self.seven(chars=False)
        old = self.panel(iid, channel_id=900)[1]
        ask = self.click(self.panel(iid, channel_id=900)[1].rules_button.callback)[2]["view"]
        self.click(ask.confirm_button.callback)
        self.assertTrue(self.inv(iid).is_pulp)
        check(iid, "point_buy", "60 60 60 60 50 50 50 70", old.point_buy_button)

        iid = self.seven("Sue", occupation="accountant", picks=((6, 0, "psychology"), (6, 1, "charm")), credit=40)
        old = self.panel(iid, channel_id=900)[1]
        self.finish_from_review(iid)
        self.assertEqual(self.inv(iid).status, "ready")
        check(iid, "quick_fire", "80 70 60 60 50 50 50 40", old.quick_fire_button)

    def test_pulp_draft_sheet_and_review_name_core_and_dice(self):
        from cocbot.occupations.service import CreationService
        iid = self.pulp(archetype="adventurer", core="DEX", rolled=True)
        with self.conn() as conn:
            CreationService(conn).set_occupation(ALICE, iid, "pulp_archaeologist")
        for lang, label in (("en", "Core characteristic: DEX"), ("zh", "核心属性：DEX")):
            sheet = self.panel(iid, lang)[0]
            review = self.step(iid, "review", lang)[0]
            for text in (next(f.value for f in sheet.fields if f.name == "Characteristics"), review.description):
                with self.subTest(lang=lang, screen=text[:20]):
                    self.assertTrue(any(label in line and "(1D6+13)×5" in line for line in text.splitlines()), text)

    def test_expired_characteristic_forms_report_no_save(self):
        import discord
        from apps.discord_bot.recovery import dead_buttons
        from engine.discord import sheet_open
        from engine.discord.controls import bare
        iid = self.seven(chars=False)
        panel = self.panel(iid, channel_id=900)[1]
        for button in (panel.chars2_button, panel.quick_fire_button):
            modal = self.click(button.callback)[1][0]
            it = fake_interaction(ALICE)
            it.client, it.channel_id, it.message = self.bot, 900, None
            it.type = discord.InteractionType.modal_submit
            raw = bare(modal.custom_id)
            it.data = {"custom_id": raw}
            self.arun(sheet_open.restore(it, raw) if raw.startswith("screen:jform:") else dead_buttons.reply(self.bot, it))
            self.assertIn("Nothing was saved", it.response.calls[0][1][0])
        self.assertIsNone(self.inv(iid).characteristics["EDU"])

    def test_point_buy_discard_closes_recovered_copies_and_stale_save_keeps_the_numbers(self):
        from apps.discord_bot.recovery.question_recovery import recover
        from engine.discord.controls import bare
        iid = self.seven(chars=False)

        def preview(numbers="60 60 60 60 50 50 50 70"):
            form = self.click(self.panel(iid, channel_id=900)[1].point_buy_button.callback)[1][0]
            set_input(form.box, numbers)
            return self.click(form.on_submit)[2]["view"]

        view = preview()
        custom = bare(view.save_button.custom_id)
        restored, text = self.build(lambda: recover(self.db, ALICE, 900, "en", custom=custom))
        self.assertIn("saved nothing", text)
        self.assertIn("EDU 70", text)
        edit = self.click(restored.children[1].callback)[1][0]
        leave = self.click(restored.children[2].callback)[2]["view"]
        self.assertLessEqual(leave.timeout, restored.timeout, "Keep editing must not outlive its preview")
        self.click(leave.discard_button.callback)
        for callback in (view.save_button.callback, edit.on_submit, leave.keep_button.callback):
            _, args, reply = self.click(callback)
            self.assertTrue(reply["ephemeral"])
            self.assertIn("already cancelled", args[0])
        closed, text = self.build(lambda: recover(self.db, ALICE, 900, "en", custom=custom))
        self.assertIsNone(closed)
        self.assertLess(text.index("saved nothing"), text.index("/character edit"))
        self.assertIsNone(self.inv(iid).characteristics["EDU"])

        custom = bare(preview("60 60 60 60 50 50 50 90").children[2].custom_id)
        restored, text = self.build(lambda: recover(self.db, ALICE, 900, "en", custom=custom))
        self.assertTrue(restored.save_button.disabled)
        self.assertIn("20 over", text)
        self.assertNotIn("before saving", text)
        self.assertEqual(self.click(restored.children[1].callback)[1][0].box.default, "60 60 60 60 50 50 50 90")

        view = preview()
        old = self.click(self.panel(iid)[1].chars2_button.callback)[1][0]
        entry = self.click(self.panel(iid)[1].chars2_button.callback)[1][0]
        set_input(entry.EDU_input, "65")
        self.click(entry.on_submit)
        set_input(old.EDU_input, "80")
        for cb, value in ((old.on_submit, "EDU 80"), (view.save_button.callback, "EDU 70")):
            reply = self.click(cb)[2]
            self.assertIn("Nothing was saved", reply["content"])
            self.assertIn(value, reply["content"])
            self.assertEqual(self.inv(iid).characteristics["EDU"], 65)

    # --- occupation choices save themselves --------------------------------------------------
    def choices(self, inv_id, category):
        _, view = self.step(inv_id, "choices", group=0)
        _, _, kw = self.click(view.picker_navigate, category, "", 0)
        return kw

    def test_full_group_without_refund_saves_at_once(self):
        from apps.discord_bot.creation.points_views import AllocationStepView
        from cocbot.occupations.choices import load_picks
        inv_id = self.seven(occupation="accountant")
        kw = self.choices(inv_id, "social")
        _, _, kw = self.click(kw["view"].picker_selected_many, ["charm", "intimidate"])
        self.assertIn("Saved: Charm, Intimidate", kw["content"])
        self.assertIsInstance(kw["view"], AllocationStepView)           # the only group: moved on
        with self.conn() as conn:
            self.assertEqual(load_picks(conn, inv_id), {(6, 0): "charm", (6, 1): "intimidate"})

    def test_partial_group_and_refunding_change_wait_for_save(self):
        from cocbot.occupations.service import CreationService
        from cocbot.occupations.choices import load_picks, load_points
        inv_id = self.seven(occupation="accountant")
        kw = self.choices(inv_id, "social")
        _, _, kw = self.click(kw["view"].picker_selected_many, ["charm"])          # 1 of 2: a draft
        self.assertIn("Not saved yet", kw["embed"].description)
        self.assertFalse(kw["view"].save_button.disabled)
        with self.conn() as conn:
            self.assertEqual(load_picks(conn, inv_id), {})
        # Save choices still saves a partial group
        _, _, kw = self.click(kw["view"].save_button.callback)
        self.assertIn("Saved: Charm", kw["content"])
        with self.conn() as conn:
            self.assertEqual(load_picks(conn, inv_id), {(6, 0): "charm"})
            CreationService(conn).set_slot_picks(ALICE, inv_id, 6, ["charm", "intimidate"])
            CreationService(conn).allocate(ALICE, inv_id, "charm", occupation_points=25)
        # swap Charm (25 occupation points) for Dodge: full, but it returns points -> shown, not saved
        kw = self.choices(inv_id, "social")
        _, _, kw = self.click(kw["view"].picker_selected_many, ["intimidate"])     # untick Charm
        _, _, kw = self.click(kw["view"].picker_navigate, "physical", "", 0)
        _, _, kw = self.click(kw["view"].picker_selected_many, ["dodge"])
        self.assertIn("returns 25 occupation points from Charm", kw["embed"].description)
        self.assertIn("Not saved yet", kw["embed"].description)
        with self.conn() as conn:
            self.assertEqual(load_picks(conn, inv_id), {(6, 0): "charm", (6, 1): "intimidate"})
        _, _, kw = self.click(kw["view"].save_button.callback)
        self.assertIn("Saved: Intimidate, Dodge", kw["content"])
        with self.conn() as conn:
            self.assertEqual(load_picks(conn, inv_id), {(6, 0): "intimidate", (6, 1): "dodge"})
            self.assertNotIn("charm", load_points(conn, inv_id))


    # --- no green tick over warnings ---------------------------------------------------------
    def test_review_line_is_amber_with_notes_and_lists_what_stops_finish(self):
        inv_id = self.seven(occupation="accountant", picks=((6, 0, "psychology"), (6, 1, "charm")), credit=40)
        embed, view = self.step(inv_id, "review")
        d = embed.description
        # 7e notes here: 260 occupation points and 160 interest points unspent, and the age note
        self.assertIn("🟠 **Nothing stops Finish.** Notes for the Keeper below.", d)
        self.assertNotIn("✅", d)
        zh, _ = self.step(inv_id, "review", lang="zh")
        self.assertIn("🟠 **没有阻止完成的问题。**", zh.description)
        check_embed_limits(self, embed)
        stopped = self.seven(name="Bea", occupation="accountant", picks=((6, 0, "psychology"),), credit=40)
        embed, view = self.step(stopped, "review")
        self.assertIn("**1 thing stops Finish:**", embed.description)
        self.assertNotIn("🟠", embed.description)
        self.assertTrue(view.finish_btn.disabled)

    # --- notes travel with the finished character ---------------------------------------------
    def finish_from_review(self, inv_id):
        _, review = self.step(inv_id, "review")
        _, _, kw = self.click(review._finish)
        if "Click again" in (kw.get("content") or ""):
            _, _, kw = self.click(kw["view"]._finish)
        return kw

    def notes_field(self, embed, title="Keeper notes (from creation)"):
        found = [f for f in embed.fields if f.name == title]
        return found[0].value if found else None

    def test_finished_sheet_shows_the_notes_except_unspent_points(self):
        inv_id = self.seven(occupation="accountant", picks=((6, 0, "psychology"), (6, 1, "charm")), credit=40)
        kw = self.finish_from_review(inv_id)
        self.assertIn("is created", kw["content"])
        value = self.notes_field(kw["embed"])
        self.assertEqual(value, "• " + AGE_NOTE_EN)                      # unspent-point notes are not kept
        check_embed_limits(self, kw["embed"])
        # reopened later, in either language
        embed, _ = self.panel(inv_id)
        self.assertEqual(self.notes_field(embed), "• " + AGE_NOTE_EN)
        embed, _ = self.panel(inv_id, "zh")
        self.assertEqual(self.notes_field(embed, "守秘人备注（来自创建）"), "• " + AGE_NOTE_ZH)
        it = fake_interaction(ALICE)
        it.client = self.bot
        self.arun(self.cog.app_command.get_command("view").callback(self.cog, it, str(inv_id)))
        self.assertEqual(self.notes_field(it.response.calls[0][2]["embed"]), "• " + AGE_NOTE_EN)
        # stored as message codes, not as English text
        import json
        self.assertEqual([n["msg"] for n in json.loads(self.inv(inv_id).creation_notes)], ["ag_line_unset"])


    def test_notes_render_in_any_language_with_their_parameters(self):
        """Stored code and parameters (a skill key, a nested message, a number) render in each language."""
        from engine.text.i18n import Msg, decode_msgs, encode_msgs, localize, localized_names
        stored = encode_msgs([Msg("not_occ_skill_has_points", skill="charm"),
                              Msg("not_finished", errors=[Msg("picks_missing", n=2)]),
                              Msg("warn_psychic_many", n=3, allowed=1)])
        with self.conn() as conn:
            names = localized_names(conn)
        back = decode_msgs(stored)
        self.assertEqual([m.code for m in back], ["not_occ_skill_has_points", "not_finished", "warn_psychic_many"])
        zh = [localize(m, "zh", names) for m in back]
        self.assertIn("魅惑", zh[0])                                     # Charm in Chinese
        self.assertTrue(CJK.search(zh[1]) and "2" in zh[1])
        self.assertTrue("3" in zh[2] and "1" in zh[2])
        self.assertIn("Charm", localize(back[0], "en", names))
        self.assertEqual(decode_msgs(None), [])
        self.assertIsNone(encode_msgs([]))


if __name__ == "__main__":
    unittest.main()
