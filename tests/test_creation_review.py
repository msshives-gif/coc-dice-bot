"""Review lists what stops Finish with a button to the screen that fixes each, and /character creation
opens where the player has something to do. Mocked interactions against a real temporary database (the helpers of
tests.test_pulp_discord_creation)."""
import unittest

from tests.fakes import HAVE_DISCORD, fake_interaction, set_input
from tests import test_pulp_discord_creation as base     # the module, so its tests are not collected here too
from tests.test_pulp_discord_creation import ALICE, FULL, check_embed_limits, check_view_limits


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class CreationReviewTests(unittest.TestCase):
    # the set-up and helpers of the Pulp creation tests, without their tests
    setUp, tearDown, arun, build, sub, ctx, svc, click, step = (
        base.PulpDiscordTests.setUp, base.PulpDiscordTests.tearDown, base.PulpDiscordTests.arun, base.PulpDiscordTests.build,
        base.PulpDiscordTests.sub, base.PulpDiscordTests.ctx, base.PulpDiscordTests.svc, base.PulpDiscordTests.click, base.PulpDiscordTests.step)

    def seven(self, credit=None, picks=2, name="Alma"):
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.service import CreationService
        with self.svc() as conn:
            inv = InvestigatorService(conn).create(ALICE, name, "coc7e")
            InvestigatorService(conn).set_characteristics(ALICE, inv.id, FULL)
            svc = CreationService(conn)
            svc.set_occupation(ALICE, inv.id, "accountant")
            for n, k in enumerate(("psychology", "charm")[:picks]):
                svc.set_pick(ALICE, inv.id, 6, n, k)
            if credit is not None:
                svc.allocate(ALICE, inv.id, "credit_rating", occupation_points=credit)
        return inv.id

    def fix(self, view, start):
        n = next(i for i, f in enumerate(view.fixes) if f.button.startswith(start))
        return view.fix_buttons[n].callback

    def test_each_problem_has_a_button_to_its_screen_and_a_form_comes_back(self):
        from types import SimpleNamespace
        from apps.discord_bot.creation.choices_form import ChoicesFormView
        from apps.discord_bot.creation.points_views import AllocationStepView
        from engine.discord.sheet_editor import EditorForm
        from cocbot.characters.experience import ExperienceService
        from cocbot.characters.service import InvestigatorService
        inv_id = self.seven(picks=1)
        for lang in ("en", "zh", "both"):
            embed, view = self.step(inv_id, "review", lang)
            check_embed_limits(self, embed)
            check_view_limits(self, view)
        embed, view = self.step(inv_id, "review")
        self.assertIn("**2 things stop Finish:**", embed.description)
        self.assertTrue(view.finish_btn.disabled)
        _, _, kw = self.click(self.fix(view, "Pick 1 more skills of your choice"))
        self.assertIsInstance(kw["view"], ChoicesFormView)
        _, _, kw = self.click(self.fix(view, "Set Credit Rating to 30–70"))
        self.assertIsInstance(kw["view"], AllocationStepView)
        # a package's age: the Edit basics form opens from Review and Review is drawn again when it is saved
        inv_id = self.seven(credit=40, name="Bea")
        with self.svc() as conn:
            InvestigatorService(conn).update_bio(ALICE, inv_id, age="35")
            ExperienceService(conn).take(ALICE, inv_id, "medical")
            InvestigatorService(conn).update_bio(ALICE, inv_id, age="20")
        _, view = self.step(inv_id, "review")
        kind, (modal,), _ = self.click(self.fix(view, "Enter an age of 30 or more (Medical experience)"))
        self.assertIsInstance(modal, EditorForm)
        for ti, value in ((modal.name_input, "Bea"), (modal.occupation_input, ""), (modal.age_input, "40"),
                          (modal.residence_input, ""), (modal.birthplace_input, "")):
            set_input(ti, value)
        _, _, kw = self.click(modal.on_submit)
        self.assertIn("Nothing stops Finish", kw["embed"].description)
        self.assertFalse(kw["view"].finish_btn.disabled)
        retry = fake_interaction(ALICE)
        retry.client = SimpleNamespace(db_path=self.db)
        retry.channel_id = 900
        self.arun(modal.on_submit(retry))
        _, (notice,), page = retry.response.calls[0]
        self.assertEqual(notice, "Saved.")
        self.assertIn("Nothing stops Finish", page["embed"].description)
        self.assertFalse(page["view"].finish_btn.disabled)

    def test_review_weapons_back_keeps_finish_and_fixes(self):
        iid = self.seven(credit=40)
        from apps.discord_bot.creation.creation_views import render_step
        from dataclasses import replace
        from types import SimpleNamespace
        _, review = self.build(lambda: render_step(replace(self.ctx(), channel_id=900), iid, "review"))

        def press(callback):
            it = fake_interaction(ALICE)
            it.client = SimpleNamespace(db_path=self.db)
            it.channel_id = 900
            self.arun(callback(it))
            return it.response.calls[-1][2]

        shown = press(self.fix(review, "Add a weapon"))
        back = next(b for b in shown["view"].children if getattr(b, "label", None) == "Back")
        reply = press(back.callback)
        self.assertFalse(reply["view"].finish_btn.disabled)
        self.assertTrue(reply["view"].fix_buttons)

    def test_creation_answers_when_the_first_stop_is_on_the_editor_and_choices_are_open(self):
        # /character creation once answered nothing (an IndexError) for a draft whose first stop is fixed in the
        # sheet editor while a choice group is still open: CON 0, POW 0 (starting Sanity 0, no package), and an
        # imported sheet with CON 0. Each now opens the Choices step, saying why.
        from apps.discord_bot.creation.choices_form import ChoicesFormView
        from cocbot.characters.service import InvestigatorService
        from cocbot.export import sheet_import as si
        from engine.text.i18n import render
        from tests.test_character_sheet_import import as_fields
        shapes = {}
        for name, stat in (("Cora", "CON"), ("Pia", "POW")):
            shapes[name] = self.seven(picks=0, name=name)
            with self.svc() as conn:
                InvestigatorService(conn).set_characteristics(ALICE, shapes[name], {stat: 0})
        with self.svc() as conn:
            source = InvestigatorService(conn).get(ALICE, self.seven(picks=0, name="Ida"))
            fields = {**as_fields(conn, source), "investigator_name": "Ines", "characteristic_con": "0"}
            imported = si.import_sheet(conn, ALICE, si.read_fields(fields)).investigator
            conn.commit()
        shapes["Ines"] = imported.id
        self.assertTrue(imported.imported_sheet)
        for name, inv_id in shapes.items():
            with self.subTest(name):
                it = fake_interaction(ALICE)
                self.arun(self.sub("creation").callback(self.cog, it, name))
                kind, _, kw = it.response.calls[0]
                self.assertEqual(kind, "send_message")
                self.assertIsInstance(kw["view"], ChoicesFormView)
                self.assertEqual(kw["content"], render("u5_why_choices", "en"))

    def test_creation_opens_on_review_when_only_optional_things_are_left(self):
        from apps.discord_bot.creation.points_views import AllocationStepView
        from apps.discord_bot.creation.review_views import ReviewStepView
        from apps.discord_bot.creation.creation_views import open_creation
        inv_id = self.seven()
        it = fake_interaction(ALICE)
        self.arun(open_creation(it, self.ctx(), inv_id, edit=False))
        kw = it.response.calls[0][2]
        self.assertIsInstance(kw["view"], AllocationStepView)          # the first thing that stops Finish
        self.assertEqual(kw["content"], "➡️ Next: Set Credit Rating to 30–70")
        with self.svc() as conn:
            from cocbot.occupations.service import CreationService
            CreationService(conn).allocate(ALICE, inv_id, "credit_rating", occupation_points=40)
        it = fake_interaction(ALICE)
        self.arun(open_creation(it, self.ctx(), inv_id, edit=False))
        kw = it.response.calls[0][2]
        self.assertIsInstance(kw["view"], ReviewStepView)               # unspent points are optional
        self.assertIn("Nothing stops Finish", kw["content"])


    def test_a_long_box_shows_every_change_or_cannot_be_saved(self):
        """Save writes every change of a box, so the preview shows every one, or Save is off and the
        preview says to split the box."""
        from apps.discord_bot.creation.points_views import preview_screen
        inv_id = self.seven(credit=40)
        for n, lang in ((30, "both"), (120, "en")):
            names = [f"Language (Ancient Dialect No {i:03d})" for i in range(n)]
            text = "\n".join(f"{name}: 1" for name in names)
            embed, view = self.build(lambda: preview_screen(self.ctx(lang), inv_id, "interest", text=text))
            check_embed_limits(self, embed)
            check_view_limits(self, view)
            self.assertEqual(len(view.outcome.changes), n)
            shown = "\n".join([embed.description, *(f.value for f in embed.fields)])
            if view.save_button.disabled:
                self.assertIn("Too much to show at once", shown)
            else:
                self.assertTrue(all(name in shown for name in names), lang)
            self.assertEqual(view.save_button.disabled, n == 120)

    def test_review_does_not_offer_finish_that_finish_would_refuse(self):
        """Luck left blank, everything else done: Review lists it as stopping Finish, Finish is off."""
        from cocbot.characters.service import InvestigatorService
        inv_id = self.seven(credit=40)
        with self.svc() as conn:
            InvestigatorService(conn).set_characteristics(ALICE, inv_id, {"LUCK": None})
            self.assertIsNone(InvestigatorService(conn).get(ALICE, inv_id).luck)
        embed, view = self.step(inv_id, "review")
        self.assertNotIn("Nothing stops Finish", embed.description)
        self.assertIn("LUCK", embed.description)
        self.assertTrue(view.finish_btn.disabled)


if __name__ == "__main__":
    unittest.main()
