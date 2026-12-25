"""Grouped occupation choices and personal-interest skill management."""
import asyncio
import os
import tempfile
import unittest

from cocbot.characters.service import InvestigatorService
from engine.errors import StaleScreen, ValidationError
from cocbot.occupations.service import CreationService
from cocbot.occupations.choices import load_picks, load_points
from tests.helpers import fresh_db
from tests.fakes import HAVE_DISCORD, visible_reply, fake_interaction, set_input

ALICE = "111111111111111111"
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}
# Film Actor: fixed Acting, Disguise, Drive Auto, Psychology; slot 3 = two of Charm/Fast Talk/Intimidate/Persuade;
# slot 5 = any two other skills.


class GroupPickServiceTests(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()
        self.svc = CreationService(self.conn)
        inv = self.svc.investigators.create(ALICE, "Ada")
        self.svc.investigators.set_characteristics(ALICE, inv.id, FULL)
        self.inv_id = inv.id
        self.svc.set_occupation(ALICE, inv.id, "actor_film_actor")

    def inv(self):
        return self.svc.investigators.get(ALICE, self.inv_id)

    def test_group_saved_atomically(self):
        self.svc.set_slot_picks(ALICE, self.inv_id, 3, ["charm", "persuade"])
        self.assertEqual(load_picks(self.conn, self.inv_id), {(3, 0): "charm", (3, 1): "persuade"})
        self.assertEqual(self.inv().creation_step, "choices")          # slot 5 still open
        self.svc.set_slot_picks(ALICE, self.inv_id, 5, ["dodge", "stealth"])
        self.assertEqual(self.inv().creation_step, "allocation")

    def test_slot_constraints_still_apply(self):
        bad = [(3, ["charm", "dodge"]),                  # Dodge is not one of slot 3's options
               (3, ["charm", "fast_talk", "persuade"]),  # three in a two-skill group
               (3, ["charm", "charm"]),                  # duplicate
               (5, ["psychology"]),                      # already a fixed occupation skill
               (0, ["acting"])]                          # fixed slot
        for slot, keys in bad:
            with self.subTest(slot=slot, keys=keys), self.assertRaises(ValidationError):
                self.svc.set_slot_picks(ALICE, self.inv_id, slot, keys)
        self.svc.set_slot_picks(ALICE, self.inv_id, 3, ["charm"])
        with self.assertRaises(ValidationError):                       # used by the other group
            self.svc.set_slot_picks(ALICE, self.inv_id, 5, ["charm"])
        self.assertEqual(load_picks(self.conn, self.inv_id), {(3, 0): "charm"})   # failed saves changed nothing

    def test_replacing_a_pick_refunds_its_occupation_points(self):
        self.svc.set_slot_picks(ALICE, self.inv_id, 3, ["charm", "persuade"])
        self.svc.set_slot_picks(ALICE, self.inv_id, 5, ["dodge", "stealth"])
        self.svc.allocate_batch(ALICE, self.inv_id, {"charm": (30, 10), "dodge": (20, None)})
        _, refunds = self.svc.preview_slot_picks(self.inv(), 3, ["intimidate", "persuade"])
        self.assertEqual(refunds, [("charm", 30)])
        before = self.svc.check_for(self.inv()).occupation_remaining
        self.svc.set_slot_picks(ALICE, self.inv_id, 3, ["intimidate", "persuade"])
        points = load_points(self.conn, self.inv_id)
        self.assertEqual(points["charm"], (0, 10))                     # interest points stay
        self.assertEqual(self.svc.check_for(self.inv()).occupation_remaining, before + 30)

    def test_partial_group_and_clearing(self):
        self.svc.set_slot_picks(ALICE, self.inv_id, 5, ["dodge"])
        self.assertEqual(load_picks(self.conn, self.inv_id), {(5, 0): "dodge"})
        self.svc.set_slot_picks(ALICE, self.inv_id, 5, [])
        self.assertEqual(load_picks(self.conn, self.inv_id), {})

    def test_selection_persists_across_restart(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "bot.sqlite3")
            conn = fresh_db(path)
            svc = CreationService(conn)
            inv = svc.investigators.create(ALICE, "Ada")
            svc.investigators.set_characteristics(ALICE, inv.id, FULL)
            svc.set_occupation(ALICE, inv.id, "actor_film_actor")
            svc.set_slot_picks(ALICE, inv.id, 3, ["charm", "fast_talk"])
            conn.close()
            conn2 = fresh_db(path)
            self.assertEqual(load_picks(conn2, inv.id), {(3, 0): "charm", (3, 1): "fast_talk"})
            self.assertEqual(CreationService(conn2).next_step(InvestigatorService(conn2).get(ALICE, inv.id)),
                             "choices")
            conn2.close()


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class CreationUXDiscordTests(unittest.TestCase):
    def setUp(self):
        from apps.discord_bot.posts.panels import Ctx
        from engine.storage.connection import get_conn
        from tests.helpers import prepared_db
        self.db, _ = self.enterContext(prepared_db(in_memory=True))
        with get_conn(self.db) as conn:
            svc = CreationService(conn)
            inv = svc.investigators.create(int(ALICE), "Ada")
            svc.investigators.set_characteristics(int(ALICE), inv.id, FULL)
            svc.set_occupation(int(ALICE), inv.id, "actor_film_actor")
            self.inv_id = inv.id
        self.loop = asyncio.new_event_loop()
        self.ctx = Ctx(self.db, int(ALICE), 1)

    def tearDown(self):
        self.loop.close()

    def arun(self, coro):
        return self.loop.run_until_complete(coro)

    def build(self, factory):
        async def _make():
            return factory()
        return self.arun(_make())

    def step(self, step, ctx=None, **state):
        from apps.discord_bot.creation.creation_views import render_step
        return self.build(lambda: render_step(ctx or self.ctx, self.inv_id, step, **state))

    def press(self, coro_factory):
        it = fake_interaction(int(ALICE))
        self.arun(coro_factory(it))
        return visible_reply(it)

    def conn(self):
        from engine.storage.connection import get_conn
        return get_conn(self.db)

    def finish_choices(self):
        with self.conn() as conn:
            svc = CreationService(conn)
            svc.set_slot_picks(int(ALICE), self.inv_id, 3, ["charm", "persuade"])
            svc.set_slot_picks(int(ALICE), self.inv_id, 5, ["dodge", "stealth"])

    # --- grouped choices -------------------------------------------------------------------
    def test_short_list_group_in_one_panel(self):
        from apps.discord_bot.creation.choices_form import ChoicesFormView
        embed, view = self.step("choices", group=0)           # the panel of a group ("One group at a time")
        self.assertFalse(hasattr(view, "category_select"))    # four options: shown directly
        self.assertEqual([o.value for o in view.skill_select.options],
                         ["charm", "fast_talk", "intimidate", "persuade"])
        self.assertEqual(view.skill_select.max_values, 2)
        self.assertIn("Group 1/2", embed.description)
        # two ticks fill the group and return no points: saved at once
        _, _, kw = self.press(lambda it: view.picker_selected_many(it, ["charm", "intimidate"]))
        self.assertIn("Saved: Charm, Intimidate", kw["content"])
        self.assertIsInstance(kw["view"], ChoicesFormView)    # back to every group
        with self.conn() as conn:
            self.assertEqual(load_picks(conn, self.inv_id), {(3, 0): "charm", (3, 1): "intimidate"})

    def test_too_many_ticks_are_refused_without_losing_the_selection(self):
        _, view = self.step("choices", group=1)
        _, _, kw = self.press(lambda it: view.picker_navigate(it, category="physical", query="", page=0))
        _, _, kw = self.press(lambda it: kw["view"].picker_selected_many(it, ["climb"]))   # partly filled: a draft
        view = kw["view"]
        _, _, kw2 = self.press(lambda it: view.picker_navigate(it, category="knowledge", query="", page=0))
        kind, args, _ = self.press(lambda it: kw2["view"].picker_selected_many(it, ["history", "law"]))
        self.assertEqual(kind, "send_message")
        self.assertIn("allows 2 skills", args[0])
        self.assertEqual(kw2["view"].draft, ("climb",))
        menu = kw2["view"].skill_select
        menu._values = [o.value for o in menu.options[:3]]
        self.assertIn("allows 2 skills", self.press(menu.callback)[1][0])
        menu._values = []
        self.assertEqual(self.press(menu.callback)[2]["view"].draft, ("climb",))

    def test_unsaved_ticks_are_not_stored_and_switching_group_discards_them(self):
        _, view = self.step("choices", group=0)
        view.skill_select._values = ["charm"]
        _, _, kw = self.press(view.skill_select.callback)
        _, _, kw = self.press(lambda it: kw["view"]._goto_group(1)(it))
        categories = kw["view"].category_select
        categories._values = ["physical"]
        _, _, kw = self.press(categories.callback)
        clear = next(b for b in kw["view"].children if getattr(b, "label", "") == "All categories")
        _, _, kw = self.press(clear.callback)
        self.assertFalse(hasattr(kw["view"], "skill_select"))
        with self.conn() as conn:
            self.assertEqual(load_picks(conn, self.inv_id), {})
        previous = next(b for b in kw["view"].children if getattr(b, "label", "") == "◀ Group")
        _, _, kw = self.press(previous.callback)
        self.assertEqual(kw["view"].draft, ())

    def test_refund_preview_before_saving(self):
        self.finish_choices()
        with self.conn() as conn:
            CreationService(conn).allocate_batch(int(ALICE), self.inv_id, {"charm": (25, None)})
        _, view = self.step("choices", group=0)
        self.assertEqual(view.draft, ("charm", "persuade"))
        _, _, kw = self.press(lambda it: view.picker_selected_many(it, ["fast_talk", "persuade"]))
        self.assertIn("returns 25 occupation points from Charm", kw["embed"].description)
        _, _, kw = self.press(lambda it: kw["view"].save_button.callback(it))
        with self.conn() as conn:
            self.assertNotIn("charm", load_points(conn, self.inv_id))

    def test_clear_then_save_empties_the_group(self):
        self.finish_choices()
        _, view = self.step("choices", group=1)
        _, _, kw = self.press(lambda it: view.clear_button.callback(it))
        self.assertEqual(kw["view"].draft, ())
        self.press(lambda it: kw["view"].save_button.callback(it))
        with self.conn() as conn:
            self.assertEqual(load_picks(conn, self.inv_id), {(3, 0): "charm", (3, 1): "persuade"})

    # --- personal interest management --------------------------------------------------------
    def interest_screen(self, **state):
        from apps.discord_bot.creation.allocation_views import InterestScreenView
        embed, view = self.step("allocation", screen="interest", **state)
        self.assertIsInstance(view, InterestScreenView)
        return embed, view

    def give_interest(self, values):
        with self.conn() as conn:
            CreationService(conn).allocate_batch(int(ALICE), self.inv_id, {k: (None, v) for k, v in values.items()})

    def test_interest_screen_lists_selects_edits_and_returns(self):
        from apps.discord_bot.creation.allocation_views import InterestPointsModal, InterestScreenView
        self.finish_choices()
        self.give_interest({"climb": 20, "occult": 15})
        embed, view = self.interest_screen()
        self.assertIn("Climb: 20 interest", embed.fields[0].value)
        self.assertIn("Occult: 15 interest", embed.fields[0].value)
        self.assertTrue(view.edit_button.disabled)
        _, _, kw = self.press(lambda it: (setattr(view.skill_select, "_values", ["occult"]),
                                          view.skill_select.callback(it))[1])
        view = kw["view"]
        self.assertEqual(view.selected, "occult")
        kind, (modal,), _ = self.press(lambda it: view.edit_button.callback(it))
        self.assertIsInstance(modal, InterestPointsModal)
        set_input(modal.points_input, "25")
        _, _, kw = self.press(lambda it: modal.on_submit(it))
        self.assertIn("Occult: Personal interest 15 → 25 (+10)", kw["content"])
        self.assertIsInstance(kw["view"], InterestScreenView)            # same context, not page 1
        self.assertEqual(kw["view"].selected, "occult")
        # pick another skill, then "edit previous" goes back to Occult
        _, _, kw = self.press(lambda it: (setattr(kw["view"].skill_select, "_values", ["climb"]),
                                          kw["view"].skill_select.callback(it))[1])
        self.assertIn("Occult", kw["view"].previous_button.label)
        kind, (modal,), _ = self.press(lambda it: kw["view"].previous_button.callback(it))
        self.assertEqual(modal.key, "occult")

    def test_more_interest_skills_than_one_menu_holds_page_instead_of_dropping(self):
        from cocbot.occupations.allocation import BatchRejected
        from cocbot.occupations.choices import all_skill_keys
        self.finish_choices()
        given = 0
        with self.conn() as conn:
            keys = all_skill_keys(conn)
        for key in keys:                       # a family or a modern-only skill takes no points: skipped
            try:
                self.give_interest({key: 1})
                given += 1
            except BatchRejected:
                continue
            if given == 27:
                break
        embed, view = self.interest_screen()
        first = [o.value for o in view.skill_select.options]
        self.assertEqual(len(first), 25)
        self.assertTrue(view.skill_select.placeholder.endswith("(page 1/2)"))
        nxt = next(b for b in view.children if getattr(b, "label", None) == "Page ▶")
        _, _, kw = self.press(lambda it: nxt.callback(it))
        rest = [o.value for o in kw["view"].skill_select.options]
        self.assertEqual(len(first + rest), 27)                         # every skill on a page, none twice
        self.assertEqual(len(set(first + rest)), 27)
        self.assertEqual(len(kw["embed"].fields[0].value.splitlines()), 2)   # the list shows that page too
        # choosing a skill on the second page keeps that page
        _, _, kw = self.press(lambda it: (setattr(kw["view"].skill_select, "_values", [rest[0]]),
                                          kw["view"].skill_select.callback(it))[1])
        self.assertEqual([o.value for o in kw["view"].skill_select.options], rest)

        # Edit one also offers occupation skills with no interest points. Reach its 26th row
        # and save through the actual form, then submit the older copy against changed points.
        _, overview = self.step("allocation")
        turn = overview.edit_select
        self.assertIn("page 1/2", turn.placeholder)
        turn._values = [next(o.value for o in turn.options if o.label == "Page ▶")]
        _, _, kw = self.press(turn.callback)
        second = kw["view"].edit_select
        self.assertIn("page 2/2", second.placeholder)
        key = second.options[2].value
        self.assertIn(key, first + rest)
        self.assertFalse(any(o.value == key for o in turn.options))
        second._values = [key]
        _, (edit,), _ = self.press(second.callback)
        self.assertIsNone(edit.occ_input)
        set_input(edit.int_input, "2")
        _, _, returned = self.press(edit.on_submit)
        menu = returned["view"].edit_select
        self.assertIn("page 2/2", menu.placeholder)
        self.assertIn(key, [o.value for o in menu.options])
        with self.assertRaises(StaleScreen):
            self.press(edit.on_submit)
        with self.conn() as conn:
            self.assertEqual(load_points(conn, self.inv_id)[key], (0, 2))

        from apps.discord_bot.posts.panels import Ctx
        for amount, lang in enumerate(("zh", "both"), 3):
            ctx = Ctx(self.db, int(ALICE), 1, lang)
            _, translated = self.step("allocation", ctx=ctx, page=1)
            menu = translated.edit_select
            chosen = menu.options[2].value
            menu._values = [chosen]
            _, (edit,), _ = self.press(menu.callback)
            set_input(edit.int_input, str(amount))
            _, _, kw = self.press(edit.on_submit)
            translated = kw["view"]
            self.assertIn(chosen, [o.value for o in translated.edit_select.options])
            self.assertIn("第 2/2 页", translated.edit_select.placeholder)
            self.assertLessEqual(len(translated.edit_select.placeholder), 150)
            embed, translated = self.step("allocation", ctx=ctx, screen="interest", selected=key)
            self.assertLessEqual(len(embed.fields[0].value), 1024)
            self.assertIn(key, [o.value for o in translated.skill_select.options if o.default])

        # Leave 26 editable rows, then remove the last one by setting its interest to zero.
        remaining = [o.value for o in second.options if o.value != "<"]
        self.give_interest(dict.fromkeys(remaining[3:], 0))
        _, short = self.step("allocation", page=1)
        short.edit_select._values = [key]
        _, (edit,), _ = self.press(short.edit_select.callback)
        set_input(edit.int_input, "0")
        _, _, kw = self.press(edit.on_submit)
        menu = kw["view"].edit_select
        self.assertEqual(menu.placeholder, "Edit one skill…")
        self.assertNotIn(key, [o.value for o in menu.options])

    def test_picker_competing_press_and_open_search(self):
        from unittest.mock import patch
        from engine.discord import replies

        async def race(view):
            entered, resume = asyncio.Event(), asyncio.Event()
            first = fake_interaction(int(ALICE))
            edit = first.response.edit_message

            async def held(**kw):
                entered.set()
                await resume.wait()
                return await edit(**kw)

            first.response.edit_message = held
            view.category_select._values = ["knowledge"]
            task = asyncio.create_task(view.category_select.callback(first))
            try:
                await asyncio.wait_for(entered.wait(), 3)
                second = fake_interaction(int(ALICE))
                view.skill_select._values = ["climb"]
                await view.skill_select.callback(second)
                return visible_reply(second)
            finally:
                resume.set()
                await task

        _, view = self.step("choices", group=1, category="physical")
        with self.subTest("held category edit"):
            self.assertTrue(self.arun(race(view))[2].get("ephemeral"))
        _, view = self.step("choices", group=1, category="physical")
        search = next(x for x in view.children if getattr(x, "label", "") == "Search")
        _, (modal,), _ = self.press(search.callback)
        set_input(modal.query_input, "History")
        view.skill_select._values = ["climb"]
        with patch.object(replies, "edit_private", return_value=None):
            self.arun(view.skill_select.callback(fake_interaction(int(ALICE))))
        _, _, kw = self.press(view.skill_select.callback)
        self.assertEqual(kw["view"].draft, ("climb",))
        self.assertTrue(self.press(modal.on_submit)[2].get("ephemeral"))
        self.press(lambda it: kw["view"].save_button.callback(it))
        with self.conn() as conn:
            self.assertEqual(load_picks(conn, self.inv_id), {(5, 0): "climb"})

    def test_remove_needs_confirmation_and_refunds(self):
        self.finish_choices()
        self.give_interest({"climb": 20})
        _, view = self.interest_screen(selected="climb")
        _, _, kw = self.press(lambda it: view.remove_button.callback(it))
        self.assertIn("Confirm remove", kw["view"].remove_button.label)
        self.assertIn("go back to your budget", kw["embed"].fields[1].value)
        with self.conn() as conn:
            self.assertEqual(load_points(conn, self.inv_id)["climb"], (0, 20))     # not yet
            left_before = CreationService(conn).check_for(InvestigatorService(conn).get(int(ALICE),
                                                                                       self.inv_id)).interest_remaining
        confirm = kw["view"].remove_button.callback
        _, _, kw = self.press(confirm)
        self.assertIn("Climb: Personal interest 20 → 0", kw["content"])
        with self.assertRaises(StaleScreen):
            self.press(confirm)
        self.assertIsNone(kw["view"].selected)
        with self.conn() as conn:
            self.assertNotIn("climb", load_points(conn, self.inv_id))
            left_after = CreationService(conn).check_for(InvestigatorService(conn).get(int(ALICE),
                                                                                      self.inv_id)).interest_remaining
        self.assertEqual(left_after, left_before + 20)

    def test_method_edit_returns_corrections_when_another_copy_already_decided(self):
        from apps.discord_bot.creation.characteristic_methods import MethodModal
        from cocbot.mechanics.methods import POINT_BUY, QUICK_FIRE

        def draft():
            with self.conn() as conn:
                return InvestigatorService(conn).get(ALICE, self.inv_id)

        for method, numbers in ((POINT_BUY, "60 55 65 50 40 70 50 70"), (QUICK_FIRE, "80 70 60 60 50 50 50 40")):
            for action in ("discard", "save", "unchanged"):
                inv = draft()
                form = self.build(lambda: MethodModal(self.ctx, inv, method))
                set_input(form.box, numbers)
                view = self.press(form.on_submit)[2]["view"]
                edit = self.press(view.edit_button.callback)[1][0]
                set_input(edit.box, "**55** 60 65 50 40 70 50 70")
                if action == "discard":
                    leave = self.press(view.back_button.callback)[2]["view"]
                    self.press(leave.discard_button.callback)
                else:
                    self.press(view.save_button.callback)
                after = draft()
                if action == "unchanged":
                    self.assertEqual(after.rev, inv.rev)
                _, (notice,), fields = self.press(edit.on_submit)
                self.assertTrue(fields["ephemeral"])
                self.assertIn("already cancelled" if action == "discard" else "earlier preview was saved", notice)
                self.assertIn("saved nothing", notice)
                self.assertIn(r"\*\*55\*\* 60 65 50 40 70 50 70", notice)
                self.assertEqual(draft().rev, after.rev)
                with self.conn() as conn:
                    self.assertIsNone(conn.execute(
                        "SELECT 1 FROM questions WHERE kind='sheet.method' AND status='open'").fetchone())

    def test_helper_gets_the_card_location_and_the_unsaved_entries(self):
        from dataclasses import replace
        from types import SimpleNamespace
        from apps.discord_bot.creation.characteristic_methods import MethodModal
        from apps.discord_bot.creation.points_views import preview_screen
        from cocbot.mechanics.methods import POINT_BUY
        from engine.discord.open_build import expired
        from engine.storage import builds
        from engine.storage.one_tx import one_tx

        with self.conn() as conn:
            inv = InvestigatorService(conn).get(ALICE, self.inv_id)
        form = self.build(lambda: MethodModal(self.ctx, inv, POINT_BUY))
        set_input(form.box, "60 55 65 50 40 70 50 70")
        method = self.press(form.on_submit)[2]["view"]
        _, points = self.build(lambda: preview_screen(self.ctx, inv.id, "interest", text="Climb: 10"))
        with self.conn() as conn, one_tx(conn) as tx:
            active = builds.start(tx, inv.id, ALICE, 1, 12, "new")
        for view in (method, points):
            edit = self.press(view.edit_button.callback)[1][0]
            set_input(edit.box, "**23**")
            for old, why in ((replace(active, revision=inv.rev - 1), "changed from another screen"),
                             (replace(active, run="old"), "Sharing is set to <#12>")):
                it = fake_interaction(222)
                it.client, it.channel_id = SimpleNamespace(db_path=self.db), 12
                self.arun(expired(it, build=old, refused_form=edit.refused_submission))
                _, (text,), fields = visible_reply(it)
                self.assertTrue(fields["ephemeral"])
                self.assertIn(why, text)
                self.assertIn(f"/character edit investigator:{inv.id}", text)
                self.assertTrue(text.endswith("This press saved nothing.\nYour unsaved entries\n" + r"\*\*23\*\*"))

    def test_discard_after_edit_cannot_leave_the_first_proposal_saveable(self):
        from unittest.mock import patch
        from apps.discord_bot.creation.characteristic_methods import MethodModal
        from cocbot.mechanics.methods import POINT_BUY
        from engine.storage import questions

        with self.conn() as conn:
            inv = InvestigatorService(conn).get(ALICE, self.inv_id)
        form = self.build(lambda: MethodModal(self.ctx, inv, POINT_BUY))
        set_input(form.box, "60 55 65 50 40 70 50 70")
        first = self.press(form.on_submit)[2]["view"]
        edit = self.press(first.edit_button.callback)[1][0]
        set_input(edit.box, "55 60 65 50 40 70 50 70")
        with patch.object(questions, "finish", side_effect=RuntimeError("cannot close")):
            with self.assertRaisesRegex(RuntimeError, "cannot close"):
                self.press(edit.on_submit)
        with self.conn() as conn:
            self.assertEqual([tuple(r) for r in conn.execute(
                "SELECT status, answer FROM questions WHERE kind='sheet.method'")], [("open", None)])
        fresh = self.press(edit.on_submit)[2]["view"]
        leave = self.press(fresh.back_button.callback)[2]["view"]
        self.press(leave.discard_button.callback)
        for action in (first.save_button.callback, first.back_button.callback, edit.on_submit):
            _, (text,), fields = self.press(action)
            self.assertTrue(fields["ephemeral"])
            self.assertIn("replaced by a newer one", text)
        self.assertIn("55 60", text)
        with self.conn() as conn:
            self.assertEqual(InvestigatorService(conn).get(ALICE, self.inv_id).rev, inv.rev)

    def test_keep_restores_the_recovery_instructions_in_the_readers_language(self):
        from dataclasses import replace
        from apps.discord_bot.creation.characteristic_methods import MethodModal
        from apps.discord_bot.recovery.question_recovery import recover
        from cocbot.mechanics.methods import POINT_BUY
        from engine.discord.controls import bare
        with self.conn() as conn:
            inv = InvestigatorService(conn).get(ALICE, self.inv_id)
        form = self.build(lambda: MethodModal(replace(self.ctx, channel_id=900), inv, POINT_BUY))
        set_input(form.box, "10 10")
        custom = bare(self.press(form.on_submit)[2]["view"].back_button.custom_id)
        for lang in ("en", "zh", "both"):
            restored, notice = self.build(lambda: recover(self.db, ALICE, 900, lang, custom=custom))
            self.assertIn("/character edit", notice)
            self.assertIn("10 10", notice)
            leave = self.press(restored.back_button.callback)[2]["view"]
            kept = self.press(leave.keep_button.callback)[2]
            self.assertEqual(kept["content"], notice)
            self.assertTrue(kept["view"].save_button.disabled)

    def test_bilingual_interest_preview_at_the_split_boundary(self):
        from dataclasses import replace
        from apps.discord_bot.creation.points_views import preview_screen
        with self.conn() as conn:
            svc = CreationService(conn)
            inv = svc.investigators.create(ALICE, "P0", "coc7e")
            svc.investigators.set_characteristics(ALICE, inv.id, FULL)
            svc.set_occupation(ALICE, inv.id, "accountant")
            svc.set_slot_picks(ALICE, inv.id, 6, ["psychology", "charm"])
        text = "\n".join(f"Language (Dialect{'s' if i < 26 else ''} No {i:03d}): 1" for i in range(72))
        ctx = replace(self.ctx, lang="both")
        card, box = self.build(lambda: preview_screen(ctx, inv.id, "interest", text=text))
        self.assertIn("Too much to show at once", card.description)
        self.assertTrue(box.save_button.disabled)
        self.assertIn("\n保存前仅预览", card.footer.text)

    def test_points_edit_after_save_returns_the_whole_box_privately(self):
        from apps.discord_bot.creation.points_views import preview_screen
        self.finish_choices()
        _, old = self.build(lambda: preview_screen(self.ctx, self.inv_id, "interest", text="Climb: 10"))
        change = self.press(old.edit_button.callback)[1][0]
        set_input(change.box, "Climb: 15")
        box = self.press(change.on_submit)[2]["view"]
        _, (notice,), fields = self.press(old.save_button.callback)
        self.assertTrue(fields["ephemeral"])
        self.assertIn("replaced by a newer one", notice)
        edit = self.press(box.edit_button.callback)[1][0]
        text = "Climb: 23\n" + "notes\n" * 410 + "last entry"
        set_input(edit.box, text)
        self.press(box.save_button.callback)
        it = fake_interaction(int(ALICE))
        self.arun(edit.on_submit(it))
        parts = [visible_reply(it)[1:], *it.followup.calls]
        self.assertTrue(all(fields["ephemeral"] and not fields.get("view") for _, fields in parts))
        reply = "\n".join(args[0] for args, _ in parts)
        self.assertIn("earlier preview was saved", reply)
        self.assertIn("saved nothing", reply)
        self.assertIn(text, reply)
        with self.conn() as conn:
            self.assertEqual(load_points(conn, self.inv_id), {"climb": (0, 15)})

    def test_cancel_retires_the_box_and_its_form_but_the_command_exits(self):
        from apps.discord_bot.creation.points_views import command_preview, preview_screen
        self.finish_choices()
        _, box = self.build(lambda: preview_screen(self.ctx, self.inv_id, "interest", text="Climb: 15"))
        _, (edit,), _ = self.press(box.edit_button.callback)
        set_input(edit.box, "Climb: 20")
        self.assertIn("Skill points", self.press(box.cancel_button.callback)[2]["embed"].title)
        for action in (edit.on_submit, box.save_button.callback):
            _, args, fields = self.press(action)
            self.assertTrue(fields["ephemeral"])
            self.assertIn("already cancelled", args[0])
            if action == edit.on_submit:
                self.assertIn("saved nothing", args[0])
                self.assertIn("Climb: 20", args[0])
        it = fake_interaction(int(ALICE))
        it.channel_id = None
        self.arun(command_preview(it, self.ctx, self.inv_id, "Charm", 10, 5))
        command = visible_reply(it)[2]["view"]
        self.assertEqual([item.label for item in command.children], ["Save", "Cancel"])
        self.assertFalse(command.save_button.disabled)
        closed = self.press(command.cancel_button.callback)[2]
        self.assertIsNone(closed["view"])
        self.assertIn("already cancelled", self.press(command.save_button.callback)[1][0])
        with self.conn() as conn:
            self.assertEqual(load_points(conn, self.inv_id), {})

    def test_add_skill_from_interest_screen_and_back(self):
        from apps.discord_bot.creation.allocation_views import InterestPickerView, InterestScreenView
        self.finish_choices()
        _, view = self.interest_screen()
        self.assertIn("No personal interest points yet", self.interest_screen()[0].fields[0].value)
        _, _, kw = self.press(lambda it: view.add_button.callback(it))
        picker = kw["view"]
        self.assertIsInstance(picker, InterestPickerView)
        _, _, kw = self.press(lambda it: picker._back(it))
        self.assertIsInstance(kw["view"], InterestScreenView)           # back to where it was opened
        _, _, kw = self.press(lambda it: view.add_button.callback(it))
        added = kw["view"]
        added.category_select._values = ["knowledge"]
        _, _, kw = self.press(added.category_select.callback)
        menu = kw["view"].skill_select
        menu._values = ["history"]
        _, (old,), _ = self.press(menu.callback)
        set_input(old.points_input, "20")
        _, (modal,), _ = self.press(menu.callback)
        set_input(modal.points_input, "10")
        _, _, kw = self.press(lambda it: modal.on_submit(it))
        self.assertIsInstance(kw["view"], InterestScreenView)
        self.assertEqual((kw["view"].selected, kw["view"].keys), ("history", ["history"]))
        self.assertTrue(self.press(old.on_submit)[2].get("ephemeral"))
        with self.conn() as conn:
            self.assertEqual(load_points(conn, self.inv_id)["history"], (0, 10))

    def test_overview_button_and_bad_input(self):
        from apps.discord_bot.creation.points_views import AllocationStepView
        self.finish_choices()
        self.give_interest({"climb": 20})
        _, view = self.interest_screen(selected="climb")
        kind, (modal,), _ = self.press(lambda it: view.edit_button.callback(it))
        set_input(modal.points_input, "abc")
        _, _, kw = self.press(lambda it: modal.on_submit(it))
        self.assertIn("Nothing was saved", kw["content"])
        _, _, kw = self.press(lambda it: kw["view"].overview_button.callback(it))
        self.assertIsInstance(kw["view"], AllocationStepView)

    # --- one-skill edits from the overview -----------------------------------------------------
    def test_edit_one_skill_from_overview(self):
        from apps.discord_bot.creation.points_views import AllocationStepView
        from apps.discord_bot.creation.point_forms import SkillEditModal
        self.finish_choices()
        self.give_interest({"occult": 15})
        _, view = self.step("allocation")
        values = [o.value for o in view.edit_select.options]
        self.assertIn("acting", values)                                 # occupation skills
        self.assertIn("occult", values)                                 # interest skills
        self.assertLess(values.index("acting"), values.index("occult"))
        view.edit_select._values = ["acting"]
        kind, (modal,), _ = self.press(lambda it: view.edit_select.callback(it))
        self.assertIsInstance(modal, SkillEditModal)
        other = fake_interaction(int(ALICE) + 1)
        self.assertFalse(self.arun(modal.interaction_check(other)))
        self.assertTrue(other.response.calls[-1][2]["ephemeral"])
        self.assertIsNotNone(modal.occ_input)
        set_input(modal.occ_input, "40")
        set_input(modal.int_input, "5")
        _, _, kw = self.press(lambda it: modal.on_submit(it))
        self.assertIn("Acting: Occupation 0 → 40 (+40)", kw["content"])
        self.assertIsInstance(kw["view"], AllocationStepView)
        view = kw["view"]
        view.edit_select._values = ["occult"]
        kind, (modal,), _ = self.press(lambda it: view.edit_select.callback(it))
        self.assertIsNone(modal.occ_input)                              # not an occupation skill
        with self.conn() as conn:
            self.assertEqual(load_points(conn, self.inv_id)["acting"], (40, 5))

    def test_edit_one_skill_is_atomic(self):
        self.finish_choices()
        _, view = self.step("allocation")
        view.edit_select._values = ["acting"]
        kind, (modal,), _ = self.press(lambda it: view.edit_select.callback(it))
        set_input(modal.occ_input, "40")
        set_input(modal.int_input, "999")
        _, _, kw = self.press(lambda it: modal.on_submit(it))
        self.assertIn("Nothing was saved", kw["content"])
        with self.conn() as conn:
            self.assertNotIn("acting", load_points(conn, self.inv_id))

    def test_edit_one_overflow_with_every_pool_and_unknown_base(self):
        from apps.discord_bot.creation.points_views import AllocationStepView
        pools = ("occupation", "interest", "archetype", "package")
        names = {str(i): f"Entry {i}" for i in range(26)}
        view = self.build(lambda: AllocationStepView(
            self.ctx, self.inv_id, names, {"25": (None, 1, 2)}, pools, [("DEX", "Dexterity", True)],
            [(k, True) for k in names], pulp=True, switch=True, archetype_points={"25": 3},
            package_points={"25": 4}, unknown={"25"}, page=1))
        self.assertEqual(tuple(view.box_buttons), pools)
        last = next(o for o in view.edit_select.options if o.label == "Entry 25")
        self.assertEqual(last.description, "occ 1 · int 2 · arch 3 · package 4 · total ?")
        self.assertEqual(view.edit_select.row, 3)
        self.assertEqual(view.stat_select.row, 2)

    # --- languages -----------------------------------------------------------------------------
    def test_chinese_and_bilingual(self):
        from apps.discord_bot.posts.panels import Ctx
        self.finish_choices()
        self.give_interest({"climb": 20})
        zh = Ctx(self.db, int(ALICE), 1, "zh")
        embed, view = self.step("choices", ctx=zh, group=0)
        self.assertIn("第 1/2 组", embed.description)
        self.assertEqual(view.save_button.label, "保存选择")
        embed, view = self.step("allocation", ctx=zh, screen="interest", selected="climb")
        self.assertIn("你的兴趣技能", embed.fields[0].name)
        self.assertIn("攀爬", embed.fields[0].value)
        self.assertEqual(view.remove_button.label, "移除")
        both = Ctx(self.db, int(ALICE), 1, "both")
        _, view = self.step("allocation", ctx=both)
        self.assertIn("Edit one skill", view.edit_select.placeholder)
        self.assertIn("编辑单项技能", view.edit_select.placeholder)
        for item in view.children:
            if getattr(item, "label", None):
                self.assertLessEqual(len(item.label), 80)


if __name__ == "__main__":
    unittest.main()
