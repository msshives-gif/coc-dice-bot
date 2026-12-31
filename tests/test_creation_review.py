"""Review lists what stops Finish with a button to the screen that fixes each, and Occupation & skills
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

    inv = base.PulpDiscordTests.inv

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

    def test_editor_occupation_link_skips_the_separate_talent_step(self):
        from apps.discord_bot.sheet.editor import render_panel
        from cocbot.occupations.service import CreationService
        from cocbot.pulp.service import PulpService
        iid = base.PulpDiscordTests.pulp_hero(self, archetype="adventurer", core="DEX")
        with self.svc() as conn:
            PulpService(conn).set_creation_talents(ALICE, iid, ["strong_willed"], allowed=2)

        def opening(lang):
            _, editor = self.build(lambda: render_panel(self.ctx(lang), iid))
            return self.click(editor.creation_button.callback)[2]

        self.assertIn("Occupation", opening("en")["embed"].title)
        with self.svc() as conn:
            CreationService(conn).set_occupation(ALICE, iid, "pulp_dilettante")
        for lang, title in (("en", "Skill choices"), ("zh", "技能选择"), ("both", "技能选择")):
            with self.subTest(lang=lang):
                result = opening(lang)
                self.assertIn(title, result["embed"].title)
                self.assertIn("Talents" if lang == "en" else "天赋", result["content"])
                self.assertEqual(result["view"].drawn[0], "choices")

    def test_standard_editor_requires_characteristics_and_luck_for_occupation(self):
        from apps.discord_bot.sheet.editor import render_panel
        from cocbot.characters.service import InvestigatorService
        with self.svc() as conn:
            seven = InvestigatorService(conn).create(ALICE, "Alma", "coc7e").id
        for lang in ("en", "zh", "both"):
            embed, editor = self.build(lambda: render_panel(self.ctx(lang), seven))
            self.assertTrue(editor.creation_button.disabled)
            if lang != "zh":
                self.assertIn("Enter or roll all characteristics and Luck first", embed.description)
            if lang != "en":
                self.assertIn("请先填写或掷出所有属性和幸运", embed.description)
        with self.svc() as conn:
            InvestigatorService(conn).set_characteristics(ALICE, seven, {k: v for k, v in FULL.items() if k != "LUCK"})
        _, editor = self.build(lambda: render_panel(self.ctx(), seven))
        self.assertTrue(editor.creation_button.disabled)
        # Even a callback from an older, enabled copy cannot open the occupation picker.
        _, args, answer = self.click(editor.creation_button.callback)
        self.assertTrue(answer["view"].creation_button.disabled)
        self.assertEqual(((answer.get("content") or "") + answer["embed"].description).count("Luck first"), 1)
        self.assertIsNone(self.inv(seven).occupation_id)
        with self.svc() as conn:
            InvestigatorService(conn).set_characteristics(ALICE, seven, {"LUCK": 50})
        _, editor = self.build(lambda: render_panel(self.ctx(), seven))
        self.assertFalse(editor.creation_button.disabled)

    def test_pulp_editor_opens_occupation_before_characteristics(self):
        from apps.discord_bot.sheet.editor import render_panel
        new = base.PulpDiscordTests.pulp_hero(self, "Chris", chars=False)
        pulp = base.PulpDiscordTests.pulp_hero(self, chars=False, archetype="adventurer", core="DEX")
        for iid in (new, pulp):
            _, editor = self.build(lambda: render_panel(self.ctx(), iid))
            self.assertFalse(editor.creation_button.disabled)
            result = self.click(editor.creation_button.callback)[2]
            self.assertIn("Occupation", result["embed"].title)
            if iid == new:
                self.assertIn("Still to do:** Archetype", result["content"])
            else:
                self.assertIn("characteristics and Luck", result["embed"].description)
            from cocbot.occupations.service import CreationService
            with self.svc() as conn:
                CreationService(conn).set_occupation(ALICE, iid, "accountant")
            _, view = self.step(iid, "allocation")
            self.assertFalse(view.review_focus)
            self.assertTrue(self.build(view.redraw)[1].roll_button)

    def test_age_next_names_its_actual_destination(self):
        seven = self.seven(picks=0)
        pulp = base.PulpDiscordTests.pulp_hero(self, archetype="adventurer", core="DEX")
        for iid, en, zh in ((seven, "Skill choices", "技能选择"), (pulp, "Occupation", "职业")):
            for lang in ("en", "zh", "both"):
                with self.subTest(iid=iid, lang=lang):
                    _, view = self.step(iid, "age" if iid == seven else "talents", lang)
                    button = view.age_buttons["ag_btn_next"] if iid == seven else view.next_button
                    _, _, result = self.click(button.callback)
                    for word in ([en, zh] if lang == "both" else [zh] if lang == "zh" else [en]):
                        self.assertIn(word, result["embed"].title)
                        self.assertIn(word.lower(), button.label.lower())

    def test_full_points_row_keeps_age_and_direct_neighbours(self):
        iid = self.seven(picks=0)
        for lang in ("en", "zh", "both"):
            embed, view = self.step(iid, "allocation", lang)
            check_view_limits(self, view)
            check_embed_limits(self, embed)
            self.assertLess(view.age_nav.row, 3)
            _, _, age = self.click(view.age_nav.callback)
            self.assertIn("年龄" if lang == "zh" else "Age", age["embed"].title)
            if lang == "both":
                self.assertEqual(age["embed"].title, "Alma · Step 2 of 6 · Age / 第 2/6 步 · 年龄")
            back, forward = [i for i in view.children if i.row == 4 and str(i.emoji) in ("◀️", "▶️")]
            for button, number in ((back, 4), (forward, 6)):
                _, _, target = self.click(button.callback)
                self.assertIn(f"第 {number}/6" if lang == "zh" else f"Step {number} of 6", target["embed"].title)

    def test_restart_rechecks_a_stale_group_and_round_trips_the_largest_card(self):
        from apps.discord_bot.creation import places
        from apps.discord_bot.recovery import screen_recovery
        from cocbot.characters.service import InvestigatorService
        from engine.discord import step_place
        from engine.discord.controls import bare
        from engine.discord.screen_tags import fits
        iid = self.seven(picks=0)
        _, group = self.step(iid, "choices", group=0, category="social")
        raw = bare(group.children[0].custom_id)
        _, at = step_place.parse(raw, unbound=True)
        with self.svc() as conn:
            InvestigatorService(conn).update_bio(ALICE, iid, age=37)
        before = self.inv(iid).rev
        it = fake_interaction(ALICE)
        line, options = self.build(lambda: screen_recovery.recover(self.db, it, raw.split(":"), "en", at=at))
        self.assertIn("This draft changed", line)
        self.assertIn("Accountant", options["embed"].description)
        self.assertIn("Choose: any 2 other skills", [getattr(b, "label", "") for b in options["view"].children])
        self.assertEqual(before, self.inv(iid).rev)
        maximum = 2**63 - 1
        card = places.location(maximum, maximum, "occupation", {"card": maximum})
        code = step_place.address(card)
        self.assertTrue(fits("jstep", 2**64-1, maximum, code))
        _, at = step_place.parse(f"screen:jstep:{2**64-1}:{maximum}:{code}:123456789abcd")
        self.assertEqual(places.destination(at), ("occupation", {"card": maximum}))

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
        # Occupation & skills once answered nothing (an IndexError) for a draft whose first stop is fixed in the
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
                self.arun(self.sub("edit").callback(self.cog, it, name))
                panel = it.response.calls[0][2]["view"]
                it = fake_interaction(ALICE)
                self.arun(panel.creation_button.callback(it))
                kw = it.response.calls[0][2]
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


    def test_old_typed_occupation_reopens_the_card_or_browse_without_taking(self):
        from apps.discord_bot.recovery.screen_recovery import recover
        iid = self.seven()
        for detail, expected in (("Antiquarian", "Take Antiquarian"), ("Unknown trade", "Search")):
            parts = f"screen:occupation:0:{iid}:{detail}:abc".split(":")
            text, page = self.build(lambda: recover(self.db, fake_interaction(ALICE), parts, "en"))
            self.assertIn("This press saved nothing", text)
            self.assertTrue(any((getattr(item, "label", "") or "").startswith(expected)
                                for item in page["view"].children))
            self.assertEqual(self.inv(iid).occupation_id, 1)

    def test_restart_rechecks_campaign_permissions_for_waiting_choices(self):
        from apps.discord_bot.recovery.question_recovery import recover
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.service import CreationService
        from engine.discord.controls import bare
        with self.svc() as conn:
            camp = CampaignService(conn).create(base.BOB, "Masks", guild_id=base.GUILD)
            CampaignService(conn).set_rules(base.BOB, camp.id, ruleset="pulp", allow_other_ruleset=True)
            svc = InvestigatorService(conn)
            a = svc.create(ALICE, "Morgan", "coc7e", creation_campaign_id=camp.id, age=45)
            p = svc.create(ALICE, "Rita", "pulp", creation_campaign_id=camp.id, age=35)
            from cocbot.pulp.service import PulpService
            PulpService(conn).set_archetype(ALICE, p.id, "beefcake")
            for draft in (a, p):
                svc.set_characteristics(ALICE, draft.id, FULL)
            CreationService(conn).set_occupation(ALICE, p.id, "accountant")
        _, age = self.step(a.id, "age", ag_split=(("STR", 2), ("CON", 2), ("DEX", 1)))
        _, package = self.step(p.id, "allocation", screen="package")
        with self.svc() as conn:
            CampaignService(conn).set_rules(base.BOB, camp.id, age_modifiers=False, experience_packages=False)
        from apps.discord_bot.recovery import screen_recovery
        from engine.discord import step_place

        def reopen(item):
            raw = bare(item.custom_id)
            _, at = step_place.parse(raw, unbound=True)
            return self.build(lambda: screen_recovery.recover(self.db, fake_interaction(ALICE), raw.split(":"), "en", at=at))

        for item, reason in ((age.age_buttons["ag_btn_save"], "switched age modifiers off"),
                             (package.pick, "does not allow experience packages")):
            with self.subTest(reason=reason):
                if item is package.pick:
                    text, page = reopen(item)
                    self.assertIn(reason, page["embed"].description)
                    self.assertTrue(page["view"].pick.disabled)
                    self.assertIn("This press saved nothing", text)
                    continue
                view, text = self.build(lambda: recover(self.db, ALICE, None, "en", custom=bare(item.custom_id)))
                self.assertIn(reason, view.card.description)
                self.assertIn("no longer available", text)
                self.assertNotIn("Pending decision", text)
                self.assertNotIn("ag_btn_save", view.age_buttons)

        # A prior record can still be undone or dropped after the same rule change.
        from cocbot.characters.experience import ExperienceService
        with self.svc() as conn:
            CampaignService(conn).set_rules(base.BOB, camp.id, age_modifiers=True, experience_packages=True)
            InvestigatorService(conn).skip_age(ALICE, a.id)
            ExperienceService(conn).take(ALICE, p.id, "medical")
        _, recorded = self.step(a.id, "age", ag_undo=True)
        _, held = self.step(p.id, "allocation", screen="package")
        with self.svc() as conn:
            CampaignService(conn).set_rules(base.BOB, camp.id, age_modifiers=False, experience_packages=False)
        undo = bare(recorded.age_buttons["ag_btn_undo_confirm"].custom_id)
        age, _ = self.build(lambda: recover(self.db, ALICE, None, "en", custom=undo))
        package = reopen(held.pick)[1]["view"]
        self.assertEqual([o.label for o in package.pick.options], ["No package"])
        self.assertEqual(package.pick.placeholder, "Change or drop the package…")
        self.assertFalse(package.pick.disabled)
        self.click(age.age_buttons["ag_btn_undo_confirm"].callback)
        self.click(package.choose, "none")
        self.assertIsNone(self.inv(a.id).age_band)
        self.assertIsNone(self.inv(p.id).experience_package)

    def test_restart_explains_a_stale_split_before_the_resume_command(self):
        from apps.discord_bot.recovery.question_recovery import recover
        from cocbot.characters.service import InvestigatorService
        from engine.discord.controls import bare
        iid = self.seven()
        with self.svc() as conn:
            InvestigatorService(conn).update_bio(ALICE, iid, age=45)
        _, age = self.step(iid, "age", ag_split=(("STR", 2), ("CON", 2), ("DEX", 1)))
        with self.svc() as conn:
            InvestigatorService(conn).update_bio(ALICE, iid, name="Rita")
        raw = bare(age.age_buttons["ag_btn_save"].custom_id)
        view, text = self.build(lambda: recover(self.db, ALICE, None, "en", custom=raw))
        self.assertIsNone(view)
        self.assertLess(text.index("This press saved nothing"), text.index("Resume the draft"))

    def test_restart_quotes_current_unspent_points_on_the_original_finish(self):
        from apps.discord_bot.recovery.question_recovery import recover
        from cocbot.occupations.service import CreationService
        from engine.discord.controls import bare

        iid = self.seven(credit=40)
        _, original = self.step(iid, "review", confirm=True)
        raw = bare(original.finish_btn.custom_id)
        with self.svc() as conn:
            CreationService(conn).allocate(ALICE, iid, "credit_rating", occupation_points=50)
        fresh, prompt = self.build(lambda: recover(self.db, ALICE, None, "en", custom=raw))
        self.assertIn("Pending decision · Review", prompt)
        self.assertIn("This draft changed. Use the latest screen below.", prompt)
        self.assertIn("Alma", fresh.card.title)
        self.assertNotEqual(fresh.finish_btn.label, original.finish_btn.label)
        self.assertEqual(bare(fresh.finish_btn.custom_id).rsplit(":", 1)[0], raw.rsplit(":", 1)[0])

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


    def test_review_pages_its_fixes_and_hand_entered_values_and_rechecks_a_fix(self):
        """Ten Fix buttons a page and eleven hand-entered values a page: the 15th fix (past the 14 buttons that
        fitted with the values' menu) and the 13th value are reached and pressed; a later page survives restart; a
        Fix whose problem was settled meanwhile says so and shows Review as it is now."""
        from unittest import mock
        from apps.discord_bot.creation import places
        from apps.discord_bot.creation.points_views import AllocationStepView
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.service import CreationService
        from cocbot.sheet import review
        from engine.discord import step_place
        from engine.discord.controls import bare
        from engine.errors import CharacterError
        from cocbot.characters.skill_bases import skill_bases
        skills = []
        with self.svc() as conn:
            inv = InvestigatorService(conn).create(ALICE, "Hana", "coc7e")
            InvestigatorService(conn).set_characteristics(ALICE, inv.id, FULL)
            for k in sorted(skill_bases(conn, inv)):          # thirteen of the game's skills, typed by hand
                if len(skills) < 13 and k not in ("credit_rating", "cthulhu_mythos"):
                    try:
                        InvestigatorService(conn).set_skill(ALICE, inv.id, k, 71)
                        skills.append(k)
                    except (CharacterError, ValueError):
                        pass
            CreationService(conn).set_occupation(ALICE, inv.id, "accountant")
        iid, gone, real = inv.id, set(), review.findings

        def more(*a):                      # 21 problems more, each with its own button to Skill points
            f = real(*a)
            f.notes += [review.Finding(review.NOTE, (review.Words("u5_fix_spend_occ", {"n": n}),),
                                       review.Words("u5_fix_spend_occ", {"n": n}), review.ALLOC, key=f"x{n}")
                        for n in range(1, 22) if f"x{n}" not in gone]
            return f
        with mock.patch.object(review, "findings", more):
            _, first = self.step(iid, "review")
            self.assertEqual(len(first.manual_names), 13)
            self.assertEqual((len(first.fixes), first.page), (10, 0))
            later = [b for b in first.children if getattr(b, "label", None) in ("Previous", "Next")]
            self.assertEqual([(b.label, b.disabled) for b in later], [("Previous", True), ("Next", False)])
            menu = first.reconcile_select
            self.assertEqual(len(menu.options), 23)
            self.assertEqual(menu.options[-1].value, ">")
            _, _, two = self.click(later[1].callback)
            second = two["view"]
            self.assertEqual(second.page, 1)
            # the 15th: past the 14 buttons that fitted beside the values' menu before pages
            fifteenth = second.fix_buttons[4]
            self.assertNotIn(second.fixes[4].key, [f.key for f in first.fixes])
            _, _, shown = self.click(fifteenth.callback)
            self.assertIsInstance(shown["view"], AllocationStepView)
            _, _, three = self.click(next(b for b in second.children if getattr(b, "label", None) == "Next").callback)
            third = three["view"]
            total = len(first.fixes) + len(second.fixes) + len(third.fixes)
            self.assertEqual(third.page, 2)
            self.assertGreater(total, 21)                # the draft's own problems and the 21 added
            self.assertEqual([(b.label, b.disabled) for b in third.children if getattr(b, "label", None) in
                              ("Previous", "Next")], [("Previous", False), ("Next", True)])
            # a later page reopens after a restart
            _, at = step_place.parse(bare(third.fix_buttons[0].custom_id), unbound=True)
            self.assertEqual(places.destination(at), ("review", {"page": 2}))
            # the 13th value is on the menu's second page, and converts or discards like the others
            menu._values = [">"]
            _, _, kw = self.click(menu.callback)
            values = [o.value for o in kw["view"].reconcile_select.options]
            self.assertIn(f"discard:{sorted(skills)[-1]}", values)
            self.assertEqual(kw["view"].mpage, 1)
            # a step opened from there keeps both pages for its way back
            step = self.click(self.fix(kw["view"], "Pick 2 more"))[2]["view"]
            self.assertEqual((step.ctx.fixing.page, step.ctx.fixing.mpage), (0, 1))
            back = next(b for b in step.children if getattr(b, "label", "") == "Review")
            self.assertEqual(self.click(back.callback)[2]["view"].mpage, 1)
            kw["view"].reconcile_select._values = [f"discard:{sorted(skills)[-1]}"]
            _, _, kw = self.click(kw["view"].reconcile_select.callback)
            self.assertEqual(len(kw["view"].manual_names), 12)
            self.assertEqual((kw["view"].mpage, len(kw["view"].reconcile_select.options)), (0, 24))
            # settled meanwhile: the old first page's fix says so and shows Review as it is now
            gone.add(first.fixes[-1].key)
            before = self.inv(iid).rev
            kind, args, kw = self.click(first.fix_buttons[-1].callback)
            self.assertIn("This is no longer available.", kw.get("content") or args[0])
            self.assertNotIn(first.fixes[-1].key, [f.key for f in kw["view"].fixes])
            self.assertEqual(self.inv(iid).rev, before)

    def test_imported_credit_rating_converts_once(self):
        """The imported Credit Rating Fix converts the typed value to points, then opens Skill points; pressed
        again, on the same or another copy, it writes nothing more."""
        from cocbot.export import sheet_import as si
        from tests.test_character_sheet_import import as_fields
        with self.svc() as conn:
            source = self.inv(self.seven(credit=40, name="Ida"))
            fields = as_fields(conn, source)
            credit = next(k for k, v in fields.items() if "credit" in k.lower() and str(v) == "40")
            fields.update({"investigator_name": "Ines", credit: "20"})
            iid = si.import_sheet(conn, ALICE, si.read_fields(fields)).investigator.id
            conn.commit()
        _, one = self.step(iid, "review")
        _, two = self.step(iid, "review")
        start = next(f.button for f in one.fixes if f.go == ("imported_alloc", "credit_rating"))
        before = self.inv(iid).rev
        _, _, kw = self.click(self.fix(one, start))
        after = self.inv(iid).rev
        self.assertGreater(after, before)
        self.assertIn("Credit Rating", kw.get("content") or "")
        for view in (one, two):
            self.click(self.fix(view, start))
            self.assertEqual(self.inv(iid).rev, after)


    def check_quote(self, view):
        from apps.discord_bot.creation.creation_views import creation, step_context
        from apps.discord_bot.creation.review_views import _read
        from engine.discord.confirm import digest
        with creation(view.ctx) as (sheets, svc):
            draft = sheets.get(ALICE, view.investigator_id, include_archived=False)
            locked = _read(step_context(view.ctx, svc, draft))[2]
            self.assertEqual(view.guard.quote, digest(locked))

    def test_each_return_quotes_its_own_finish(self):
        """One remaining import warning disappears before a redraw. Change the rule again before accepting."""
        from dataclasses import replace
        from types import SimpleNamespace
        from unittest.mock import patch, AsyncMock
        from apps.discord_bot.creation.creation_views import render_step
        from apps.discord_bot.recovery.question_recovery import recover
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        from cocbot.export import sheet_import as si, sheet_pdf as pdf
        from cocbot.occupations.service import CreationService
        from cocbot.pulp import data
        from cocbot.pulp.talents import needs_choice
        from cocbot.sheet import editor
        from engine.discord.controls import bare
        from engine.discord.open_build import Card
        from engine.storage import builds
        from engine.storage.one_tx import one_tx
        from tests.test_character_sheet_import import as_fields
        from tests.test_review_returns import ReviewReturnTests

        keeper = 900
        two = [k for k in data.talents() if not needs_choice(k)][:2]
        src = base.PulpDiscordTests.pulp_hero(self, "Source", archetype="adventurer", core="DEX", talents=two)
        ctx = replace(self.ctx(), channel_id=900)
        with self.svc() as conn:
            camps = CampaignService(conn)
            cid = camps.create(keeper, "Night", channel_id=900, guild_id=base.GUILD).id
            camps.set_rules(keeper, cid, ruleset="pulp", pulp_low_hp=True)
            CreationService(conn).set_occupation(ALICE, src, "pulp_archaeologist")
            fields = {**as_fields(conn, self.inv(src)), "investigator_name": "Lou"}
            kind = pdf.sheet_values(conn, self.inv(src), []).kind
            for k in sorted(pdf.FIXED[kind])[:18]:
                fields[f"skill_{k}"] = "71"
            iid = si.import_sheet(conn, ALICE, si.read_fields(fields)).investigator.id
            conn.execute("UPDATE coc_sheets SET creation_campaign_id=? WHERE investigator_id=?", (cid, iid))
            conn.commit()

        def rule(low):
            with self.svc() as conn:
                CampaignService(conn).set_rules(keeper, cid, pulp_low_hp=low)

        def draw():
            return self.build(lambda: render_step(ctx, iid, "review"))

        def press(callback, *args):
            from tests.fakes import as_discord, editor_press, visible_reply
            it = fake_interaction(ALICE)
            it.client, it.channel_id, it.message = self.bot, 900, SimpleNamespace(id=40)
            self.arun(as_discord(callback, editor_press(it, callback, self.db), *args))
            return visible_reply(it)

        def go(callback):
            return press(callback)[2]["view"]

        def button(v, name):
            return next(b.callback for b in v.children if getattr(b, "label", None) == name)

        def route(name, v):
            if name == "fresh":
                return draw()
            if name == "restart":
                raw = bare(v.finish_btn.custom_id)
                restored, _ = self.build(lambda: recover(self.db, ALICE, 900, "en", custom=raw))
                return restored.card, restored
            if name == "fix page":
                cb = button(v, "Next")
            elif name in ("values", "stale values"):
                menu = v.reconcile_select
                menu._values = [">" if name == "values" else "discard:accounting"]
                self.assertIn(menu._values[0], [opt.value for opt in menu.options])
                cb = menu.callback
            elif name in ("form", "stale form"):
                modal, = press(self.fix(v, "List your gear"))[1]
                set_input(next(iter(modal.inputs.values())), "Lantern")
                cb = modal.on_submit
            elif name == "weapons":
                cb = button(go(self.fix(v, "Add a weapon")), "Back")
            elif name.startswith("editor"):
                story = go(self.fix(v, "Write a backstory"))
                cb = (go(button(story, "Sheet")).finish_button.callback if name == "editor link"
                      else go(button(story, "Story, gear, weapons")).review_button.callback)
            else:
                step = go(self.fix(v, "Take an experience package"))
                step.pulp_nav._values = ["sheet" if name == "step sheet" else "review"]
                cb = step.pulp_nav.callback
                if name == "step sheet":
                    cb = go(cb).finish_button.callback
            if name.startswith("stale"):
                with self.svc() as conn:
                    InvestigatorService(conn).update_bio(ALICE, iid, residence=name)
            kw = press(cb)[2]
            if name.startswith("stale"):
                self.assertIn("Nothing was saved", kw["content"])
            return kw["embed"], kw["view"]

        real = si.finish_warnings
        def only_hp(conn, inv):
            return [w for w in real(conn, inv) if w[0].code == "b16i_w_derived"
                    and w[0].params["what"].code == "b16i_d_hp_max"]

        with patch.object(si, "finish_warnings", only_hp), patch.object(editor, "finish_warnings", only_hp):
            for name in ("fresh", "fix page", "values", "step", "step sheet", "editor tab", "editor link",
                         "weapons", "restart", "stale form", "stale values", "form"):
                with self.subTest(route=name), ReviewReturnTests.extra(self, 7 if name == "fix page" else 0):
                    rule(True)
                    old = go(draw()[1].finish_btn.callback)
                    rule(False)
                    embed, v = route(name, old)
                    self.assertIn("HP 24/24", embed.description)
                    self.assertEqual(v.finish_btn.label, "Finish creation")
                    self.check_quote(v)
                    rule(True)
                    reply = press(v.finish_btn.callback)[2]
                    self.assertIn("Values changed", reply["content"])
                    self.assertIn("HP 12/12", reply["embed"].description)
                    self.assertIn("Finish anyway", reply["view"].finish_btn.label)
                    self.assertEqual(self.inv(iid).status, "draft")
            for low in (False, True):  # green and unarmed offers can both become blocked
                rule(low)
                before = draw()[1]
                with self.svc() as conn:
                    CampaignService(conn).set_rules(keeper, cid, pulp_talents=3, pulp_low_hp=not low)
                blocked = press(before.finish_btn.callback)[2]
                self.assertTrue(blocked["view"].finish_btn.disabled)
                self.assertIn("Values changed", blocked["content"])
                text = blocked["content"] + blocked["embed"].description
                self.assertEqual(text.count("HP 24/24" if low else "HP 12/12"), 1)
                with self.svc() as conn:
                    CampaignService(conn).set_rules(keeper, cid, pulp_talents=2, pulp_low_hp=True)
            # Another copy reopens the very same question. The old digest cannot authorize its new terms.
            other = go(draw()[1].finish_btn.callback)
            rule(False)
            _, second = route("restart", other)
            self.assertIn("Values changed", press(other.finish_btn.callback)[2]["content"])
            self.assertEqual(self.inv(iid).status, "draft")
            self.assertEqual(second.finish_btn.label, "Finish creation")
            # The public card uses the same quote, with real host admission and attribution.
            with self.svc() as conn, one_tx(conn) as tx:
                builds.start(tx, iid, ALICE, base.GUILD, 900, "begin")
                tx.execute("UPDATE open_builds SET message='40' WHERE character_id=?", (iid,))
                build = builds.read(tx, iid)
            message = SimpleNamespace(id=40, edit=AsyncMock())
            message.edit.return_value = message
            rule(False)
            embed, view = draw()
            self.assertIn("HP 24/24", embed.description)
            Card(build, "en", message=message).bind(view)
            for actor, low in ((base.BOB, True), (keeper, False), (keeper, False)):
                rule(low)
                it = fake_interaction(actor)
                it.client, it.channel_id, it.message = self.bot, 900, message
                it.data = dict(custom_id=view.finish_btn.custom_id)
                self.arun(view.finish_btn.callback(it))
                sent = message.edit.call_args.kwargs
                self.assertIn(f"<@{actor}>", sent["content"])
                view = sent["view"]
                if view:
                    self.assertIn("Values changed", sent["content"])
                    self.assertIn("HP 12/12" if low else "HP 24/24", sent["embed"].description)
                    self.assertEqual(self.inv(iid).status, "draft")
            self.assertIsNone(view)
            self.assertEqual((self.inv(iid).status, self.inv(iid).hp), ("ready", 24))
            with self.svc() as conn:
                self.assertIsNone(builds.read(conn, iid))


if __name__ == "__main__":
    unittest.main()
