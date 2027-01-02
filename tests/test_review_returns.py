"""A Fix and the way back to Review: a step opened fixing keeps its Review jump even after a settling save.
The jump goes where it says, forms and editor pages come back to their page, a page turn
disarms Finish, and an old Review's Fix checks the draft and its problem first. Mocked interactions against a real
temporary database (the helpers of tests.test_creation_review)."""
import unittest

from tests.fakes import HAVE_DISCORD, fake_interaction, set_input
from tests import test_creation_review as rev     # the module, so its tests are not collected here too
from tests import test_pulp_discord_creation as base
from tests.test_pulp_discord_creation import ALICE


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class ReviewReturnTests(unittest.TestCase):
    # the set-up and helpers of the Review tests, without their tests
    setUp, tearDown, arun, build, sub, ctx, svc, click, step, inv, seven, fix = (
        getattr(rev.CreationReviewTests, name) for name in
        ("setUp", "tearDown", "arun", "build", "sub", "ctx", "svc", "click", "step", "inv", "seven", "fix"))

    def pressed(self, view, callback):
        """A press as discord.py makes it: the view's interaction_check first, then the control's callback."""
        from tests.fakes import as_discord, editor_press, visible_reply
        it = fake_interaction(ALICE)
        editor_press(it, callback, self.db)
        self.assertTrue(self.arun(view.interaction_check(it)))
        self.arun(as_discord(callback, it))
        return visible_reply(it)

    def refreshed_choices(self, overview, button):
        """A different copy wrote since the Fix. The first press explains and refreshes in place."""
        from apps.discord_bot.creation.choices_form import ChoicesFormView
        _, _, kw = self.pressed(overview, button.callback)
        self.assertIn("out of date", kw["content"])
        self.assertIn("Nothing was saved", kw["content"])
        fresh = kw["view"]
        self.assertIsInstance(fresh, ChoicesFormView)
        self.assertEqual(fresh.rev, self.inv(overview.investigator_id).rev)
        self.assertEqual(fresh.ctx.fixing, overview.ctx.fixing)
        review = next(b for b in fresh.children if getattr(b, "label", "") == "Review")
        self.assertEqual(str(review.emoji), "◀️")
        return fresh

    def test_a_fix_keeps_its_way_back_until_its_problem_is_settled(self):
        """A Fix opens its step fixing: Back (◀️) is Review and survives a restart; every save stays on its step
        with its own message, the settling one too; ◀️ Review then shows what turned up meanwhile; an older Review's
        button for the settled problem says it is gone."""
        from apps.discord_bot.creation import places
        from apps.discord_bot.creation.choices_form import ChoicesFormView
        from apps.discord_bot.creation.creation_views import Fixing, render_step
        from apps.discord_bot.creation.review_views import ReviewStepView
        from apps.discord_bot.recovery import screen_recovery
        from cocbot.characters.service import InvestigatorService
        from engine.discord import step_place
        from engine.discord.controls import bare
        iid = self.seven(picks=1, credit=40)
        _, review = self.step(iid, "review")
        _, old = self.step(iid, "review")
        pick = next(f for f in review.fixes if f.button.startswith("Pick 1 more"))
        _, _, kw = self.click(self.fix(review, "Pick 1 more"))
        fixing = kw["view"]
        self.assertIsInstance(fixing, ChoicesFormView)
        self.assertEqual(fixing.ctx.fixing, Fixing(0, pick.key, 0, "choices"))
        icons = {b.label: str(b.emoji) for b in fixing.children if getattr(b, "emoji", None)}
        self.assertEqual(icons.get("Review"), "◀️")
        self.assertNotIn("▶️", icons.values())
        # the way back is in the address: a restart reopens the step, still fixing
        _, at = step_place.parse(bare(fixing.children[0].custom_id), unbound=True)
        self.assertEqual((at.fixing, at.review_page), (True, 0))
        self.assertEqual(places.destination(at), ("choices", {"fix": 0}))
        _, shown = screen_recovery._step(self.ctx(), iid, at, "", "", False)
        self.assertEqual(shown["view"].ctx.fixing, Fixing(0))
        # a save elsewhere that leaves the problem listed keeps the step
        with self.svc() as conn:
            InvestigatorService(conn).update_bio(ALICE, iid, age="44")
        self.assertIsInstance(self.build(lambda: render_step(fixing.ctx, iid, "choices"))[1], ChoicesFormView)
        # meanwhile a new problem turns up; the settling save stays where the step goes, with its own message, and
        # ◀️ Review then shows Review with what turned up, on the page the Fix came from
        from apps.discord_bot.creation.points_views import AllocationStepView
        from engine.text.i18n import render
        with self.svc() as conn:
            InvestigatorService(conn).set_characteristics(ALICE, iid, {"CON": 0})
        fresh = self.refreshed_choices(fixing, fixing.picker_buttons[0])
        _, _, kw = self.pressed(fresh, fresh.picker_buttons[0].callback)
        menu = next(c for c in kw["view"].children if getattr(c, "placeholder", "").startswith("Choose a category"))
        menu._values = ["social"]
        _, _, kw = self.click(menu.callback)
        ticks = next(c for c in kw["view"].children if "charm" in [o.value for o in getattr(c, "options", [])])
        ticks._values = [o.value for o in ticks.options if o.value in ("psychology", "charm")]
        _, _, kw = self.pressed(kw["view"], ticks.callback)    # the group is complete: saved at once
        stayed = kw["view"]
        self.assertIsInstance(stayed, AllocationStepView)     # as without a Fix: on to Skill points
        self.assertEqual(kw["content"], "✅ Saved: Charm, Psychology.\n" + render("choices_done", "en"))
        self.assertEqual(stayed.ctx.fixing.key, pick.key)
        jump = next(b for b in stayed.children if getattr(b, "label", "") == "Review")
        self.assertEqual(str(jump.emoji), "◀️")
        back = self.click(jump.callback)[2]["view"]
        self.assertIsInstance(back, ReviewStepView)
        self.assertEqual((back.page, back.ctx.fixing), (0, None))
        self.assertNotIn(pick.key, [f.key for f in back.fixes])
        self.assertIn("Fix CON", [b.label for b in back.fix_buttons])
        # the older Review's button for it: gone, and Review as it is now
        _, args, kw = self.click(self.fix(old, "Pick 1 more"))
        self.assertIn("This is no longer available.", kw.get("content") or args[0])
        self.assertIsInstance(kw["view"], ReviewStepView)

    def test_nothing_on_a_fixing_step_returns_to_review_by_itself(self):
        """A search, a group opening or a refused stale save draw what was asked, even when the problem was settled
        on another copy; a real save stays on its step too (the automatic return is off)."""
        from apps.discord_bot.creation.choices_views import ChoicesStepView
        from apps.discord_bot.creation.review_views import ReviewStepView
        from cocbot.occupations.service import CreationService
        from tests.fakes import set_input

        def fixing(name, picks):
            iid = self.seven(picks=picks, name=name)
            _, review = self.step(iid, "review")
            start = next(f.button for f in review.fixes if f.go[:2] == ("step", "choices"))
            return iid, self.click(self.fix(review, start))[2]["view"]

        def group(view, category="social"):
            g = self.click(view.picker_buttons[0].callback)[2]["view"]
            menu = next(c for c in g.children if getattr(c, "placeholder", "").startswith("Choose a category"))
            menu._values = [category]
            return self.click(menu.callback)[2]["view"]
        # the reviewer's order: the search form is open, another copy settles the problem, the search is sent;
        # then the group opened afresh: both draw what was asked
        iid, a = fixing("Una", 1)
        opened = self.click(a.picker_buttons[0].callback)[2]["view"]
        search = next(c for c in opened.children if str(getattr(c, "emoji", "")) == "🔎")
        _, (modal,), _ = self.click(search.callback)
        with self.svc() as conn:
            CreationService(conn).set_pick(ALICE, iid, 6, 1, "charm")
        set_input(modal.query_input, "Charm")
        import discord
        from tests.fakes import as_discord, editor_press, visible_reply
        it = fake_interaction(ALICE)
        it.type = discord.InteractionType.modal_submit          # a form's submission, as Discord sends it
        editor_press(it, modal.on_submit, self.db)
        self.arun(as_discord(modal.on_submit, it))
        reply = visible_reply(it)[2]
        self.assertIn("out of date", reply["content"])
        current = reply["view"]
        self.assertIsInstance(current, ChoicesStepView)
        self.assertEqual(current.ctx.fixing, a.ctx.fixing)
        # The old overview already opened the group. Retry it, then reopen from the current screen.
        _, args, kw = self.pressed(a, a.picker_buttons[0].callback)
        self.assertTrue(kw["ephemeral"])
        self.assertIn("Something changed", args[0])
        fresh = self.pressed(current, current.all_button.callback)[2]["view"]
        reopened = self.pressed(fresh, fresh.picker_buttons[0].callback)[2]["view"]
        self.assertIsInstance(reopened, ChoicesStepView)
        self.assertEqual(reopened.ctx.fixing, a.ctx.fixing)
        # the reviewer's occupation search: drawn fixing, its form open, another copy saves, the search is sent
        from dataclasses import replace
        from apps.discord_bot.creation.creation_views import Fixing, render_step
        from apps.discord_bot.creation.occupation_views import OccupationCardView, OccupationStepView
        from cocbot.characters.service import InvestigatorService
        iid = self.seven(name="Xia")
        ctx = replace(self.ctx(), fixing=Fixing(page=0, key="import:occupation:", step="occupation"))
        _, card = self.build(lambda: render_step(ctx, iid, "occupation"))
        _, (form,), _ = self.click(card.search_button.callback)
        with self.svc() as conn:
            InvestigatorService(conn).update_bio(ALICE, iid, age="41")
        set_input(form.query_input, "Antiquarian")
        it = fake_interaction(ALICE)
        it.type = discord.InteractionType.modal_submit
        editor_press(it, form.on_submit, self.db)
        self.arun(as_discord(form.on_submit, it))
        self.assertIsInstance(visible_reply(it)[2]["view"], (OccupationStepView, OccupationCardView))   # its result
        # another copy saves between the draw and this save: refused as stale, no return
        iid, b = fixing("Vik", 1)
        ticks_view = group(b)
        with self.svc() as conn:
            CreationService(conn).set_pick(ALICE, iid, 6, 1, "charm")
        before = self.inv(iid).rev
        ticks = next(c for c in ticks_view.children if "charm" in [o.value for o in getattr(c, "options", [])])
        ticks._values = [o.value for o in ticks.options if o.value in ("psychology", "charm")]
        _, args, kw = self.click(ticks.callback)
        self.assertNotIsInstance(kw.get("view"), ReviewStepView)
        self.assertEqual(self.inv(iid).rev, before)
        # a real save that leaves the problem listed stays on the step
        iid, c = fixing("Wes", 0)
        ticks_view = group(c)
        ticks = next(x for x in ticks_view.children if "charm" in [o.value for o in getattr(x, "options", [])])
        ticks._values = ["charm"]
        ticked = self.click(ticks.callback)[2]["view"]
        save = next(x for x in ticked.children if getattr(x, "label", "") == "Save choices")
        _, _, kw = self.click(save.callback)
        self.assertIsInstance(kw["view"], ChoicesStepView)
        self.assertIn("Saved", kw["content"])

    def test_leaving_a_fix_through_sheet_keeps_the_review_page(self):
        iid = self.seven(picks=0)
        with self.extra(10):
            _, start = self.step(iid, "choices", fix=1, group=0, query="charm")
            start.skill_select._values = ["charm"]
            group = self.pressed(start, start.skill_select.callback)[2]["view"]
            sheet = group.step_menu
            sheet._values = ["sheet"]
            question = self.pressed(group, sheet.callback)[2]["view"]
            _, _, result = self.pressed(question, question.save_button.callback)
            self.assertIn("Saved: Charm", result["content"])
            back = self.click(result["view"].finish_button.callback)[2]["view"]
            self.assertEqual((back.drawn[0], back.page, back.ctx.fixing), ("review", 1, None))

    def test_the_last_choices_form_save_stays_with_its_message(self):
        """The Choices form that completes the picks (the free pick already saved), opened by a Fix, goes on to Skill
        points with its ordinary message, as without a Fix, in each display; ◀️ Review then shows Review."""
        from apps.discord_bot.creation.points_views import AllocationStepView
        from apps.discord_bot.creation.review_views import ReviewStepView
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.service import CreationService
        from engine.text.i18n import label, render
        for lang in ("en", "zh", "both"):
            with self.subTest(lang=lang):
                with self.svc() as conn:
                    iid = InvestigatorService(conn).create(ALICE, f"Ann {lang}", "coc7e").id
                    InvestigatorService(conn).set_characteristics(ALICE, iid, base.FULL)
                    CreationService(conn).set_occupation(ALICE, iid, "antiquarian")
                    CreationService(conn).set_pick(ALICE, iid, 7, 0, "climb")
                _, review = self.step(iid, "review", lang)
                form = self.click(review.fix_buttons[0].callback)[2]["view"]
                _, (modal,), _ = self.click(form.form_buttons[0].callback)
                crafts, name, people = modal.inputs
                crafts._value, people._value = "acting", "charm"
                set_input(name, "French")
                _, _, kw = self.click(modal.on_submit)
                self.assertIsInstance(kw["view"], AllocationStepView)
                self.assertEqual(kw["content"], render("choices_done", lang))
                caption = label("nav_review", lang, 80)
                jump = next(b for b in kw["view"].children if getattr(b, "label", "") == caption)
                self.assertIsInstance(self.click(jump.callback)[2]["view"], ReviewStepView)

    def test_a_points_preview_from_a_fix_says_it_expired(self):
        """After a restart the Save of a points preview opened from a Fix says the preview expired, like any
        other; it reopens Skill points still fixing and saves nothing."""
        from apps.discord_bot.creation import places
        from apps.discord_bot.recovery import screen_recovery
        from engine.discord import step_place
        from engine.discord.controls import bare
        iid = self.seven(credit=40)
        _, review = self.step(iid, "review")
        points = self.click(self.fix(review, "Spend"))[2]["view"]
        _, (modal,), _ = self.click(points.box_buttons["occupation"].callback)
        set_input(modal.box, "Credit Rating: 35")
        preview = self.click(modal.on_submit)[2]["view"]
        save = next(b for b in preview.children if getattr(b, "label", "") == "Save")
        raw = bare(save.custom_id)
        _, at = step_place.parse(raw, unbound=True)
        before = self.inv(iid).rev
        text, shown = screen_recovery._step(self.ctx(), iid, at, "", "", False, preview=places.lost_preview(raw))
        self.assertIn("This screen timed out or the bot restarted. Nothing was saved by this press.\nUnsaved changes were lost.", text)
        self.assertTrue(shown["view"].ctx.fixing)
        self.assertEqual(self.inv(iid).rev, before)

    def test_forms_and_editor_pages_opened_by_a_fix_return_to_their_review_page(self):
        """On Review's second page: the story page carries ◀️ Review through its tabs and back to that page
        (also by its address after a restart), and the gear form saves back to that page."""
        from unittest import mock
        from apps.discord_bot.creation import places
        from cocbot.sheet import review
        from engine.discord import step_place
        from engine.discord.controls import bare
        from engine.discord.sheet_editor import EditorForm
        iid, real = self.seven(credit=40), review.findings

        def more(*a):                      # ten problems ahead of the draft's own, so those are on page two
            f = real(*a)
            f.notes[:0] = [review.Finding(review.NOTE, (review.Words("u5_fix_spend_occ", {"n": n}),),
                                          review.Words("u5_fix_spend_occ", {"n": n}), review.ALLOC, key=f"x{n}")
                           for n in range(1, 11)]
            return f
        with mock.patch.object(review, "findings", more):
            _, page = self.step(iid, "review", page=1)
            self.assertEqual(page.page, 1)
            _, _, kw = self.click(self.fix(page, "Backstory"))
            story = kw["view"]
            _, at = step_place.parse(bare(story.review_button.custom_id), unbound=True)
            self.assertEqual(places.destination(at), ("review", {"page": 1}))
            tab = next(b for b in story.children if getattr(b, "label", "") == "Gear and weapons")
            _, _, kw = self.click(tab.callback)
            self.assertTrue(kw["view"].review_button)
            _, _, kw = self.click(kw["view"].review_button.callback)
            self.assertEqual(kw["view"].page, 1)
            _, (modal,), _ = self.click(self.fix(page, "List your gear"))
            self.assertIsInstance(modal, EditorForm)
            set_input(next(iter(modal.inputs.values())), "Lantern")
            _, _, kw = self.click(modal.on_submit)
            self.assertEqual(kw["view"].page, 1)

    def test_talents_fixed_from_review_go_back_to_review(self):
        """The Talents screen opened by a Fix: ◀️ Review goes back to that Review."""
        from apps.discord_bot.creation.review_views import ReviewStepView
        from cocbot.occupations.service import CreationService
        hero = base.PulpDiscordTests.pulp_hero(self, archetype="adventurer", core="DEX")
        with self.svc() as conn:
            CreationService(conn).set_occupation(ALICE, hero, "pulp_archaeologist")
        _, view = self.step(hero, "review")
        n = next(i for i, f in enumerate(view.fixes) if f.go == ("step", "talents", {}))
        _, _, kw = self.click(view.fix_buttons[n].callback)
        talents = kw["view"]
        self.assertEqual((talents.review_button.label, str(talents.review_button.emoji)), ("Review", "◀️"))
        self.assertFalse(hasattr(talents, "next_button"))
        _, copy = self.step(hero, "review")
        menu = self.click(copy.fix_buttons[n].callback)[2]["view"].step_menu
        menu._values = ["occupation"]
        self.assertTrue(hasattr(self.click(menu.callback)[2]["view"], "search_button"))
        _, _, kw = self.click(talents.review_button.callback)
        self.assertIsInstance(kw["view"], ReviewStepView)
        self.assertIsNone(kw["view"].ctx.fixing)

    def extra(self, n, at=None):
        """review.findings with n more problems, each its own button to Skill points (at: where among the notes)."""
        from unittest import mock
        from cocbot.sheet import review
        real = review.findings

        def more(*a):
            f = real(*a)
            added = [review.Finding(review.NOTE, (review.Words("u5_fix_spend_occ", {"n": k}),),
                                    review.Words("u5_fix_spend_occ", {"n": k}), review.ALLOC, key=f"x{k}")
                     for k in range(1, n + 1)]
            f.notes[at if at is not None else len(f.notes):at if at is not None else len(f.notes)] = added
            return f
        return mock.patch.object(review, "findings", more)

    def test_an_armed_finish_is_quoted_again_after_a_turn_or_a_return(self):
        """Between "Finish" and its confirmation the Keeper changes the rules. A page turn or a Fix and return draws
        Review unarmed, leading with "Values changed" and the totals now: 24 hit points become 12 and back, the last
        warning disappears (Finish is then one press, as on a fresh Review), the 7e count stays the same. The
        redraw attaches what a fresh draw attaches, and the draft is finished once."""
        from types import SimpleNamespace
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        from cocbot.export import sheet_import as si
        from cocbot.occupations.service import CreationService
        from tests.test_character_sheet_import import as_fields
        from cocbot.pulp import data as pulp_data
        from cocbot.pulp.talents import needs_choice
        keeper, said = "900", "Values changed. Check the new totals before confirming."
        two = [k for k in pulp_data.talents() if not needs_choice(k)][:2]        # any two, from the game's data

        def campaign(name, **rules):
            with self.svc() as conn:
                camps = CampaignService(conn)
                cid = camps.create(keeper, name, channel_id=7000 + len(name), guild_id=base.GUILD).id
                camps.set_rules(keeper, cid, **rules)
                conn.commit()
            return cid

        def rules(cid, **changes):
            with self.svc() as conn:
                CampaignService(conn).set_rules(keeper, cid, **changes)
                conn.commit()

        def waiting():
            with self.svc() as conn:
                return conn.execute("SELECT COUNT(*) FROM question_records WHERE kind='sheet.finish'").fetchone()[0]

        def imported(name, cid):
            hero = base.PulpDiscordTests.pulp_hero(self, name=name + "src", archetype="adventurer", core="DEX",
                                                   talents=two)
            with self.svc() as conn:
                CreationService(conn).set_occupation(ALICE, hero, "pulp_archaeologist")
                fields = {**as_fields(conn, self.inv(hero)), "investigator_name": name}
                iid = si.import_sheet(conn, ALICE, si.read_fields(fields)).investigator.id
                conn.execute("UPDATE coc_sheets SET creation_campaign_id=? WHERE investigator_id=?", (cid, iid))
                conn.commit()
            return iid

        def armed(iid):
            _, view = self.step(iid, "review")
            view = self.click(view.finish_btn.callback)[2]["view"]
            self.assertTrue(view.confirm)
            return view

        def finished_once(view, iid):
            before = self.inv(iid).rev
            kw = self.click(view.finish_btn.callback)[2]
            if self.inv(iid).status == "draft":           # warnings or points left: their terms first, then confirm
                self.assertTrue(kw["view"].confirm)
                self.click(kw["view"].finish_btn.callback)
            done = self.inv(iid)
            self.assertEqual(done.status, "ready")
            self.click(view.finish_btn.callback)             # an old copy again: nothing more
            self.assertEqual(self.inv(iid).rev, done.rev)
            self.assertGreater(done.rev, before)
        # 12 hit points quoted; the Keeper turns low hit points off: the warning about them goes, a values turn
        low = campaign("Low", ruleset="pulp", pulp_low_hp=True)
        iid = imported("Ivo", low)
        view = armed(iid)
        quoted = view.finish_btn.label
        rules(low, pulp_low_hp=False)
        asked = waiting()
        kw = self.click(view._manual_page, SimpleNamespace(page=0))[2]
        turned = kw["view"]
        self.assertEqual(kw["content"].split("\n")[0], "⚠️ " + said)
        self.assertIn("24", kw["content"])
        self.assertFalse(turned.confirm)
        self.assertNotEqual(turned.finish_btn.label, quoted)
        added = waiting() - asked
        self.step(iid, "review")                             # what a fresh draw of the same Review attaches
        self.assertEqual(added, waiting() - asked - added)
        finished_once(turned, iid)
        # the last warning goes: with the hit points the only one, Finish is one press again, as on a fresh Review
        from unittest import mock
        from cocbot.sheet import editor as sheet_editor
        real = si.finish_warnings

        def only_hp(conn, inv):
            return [w for w in real(conn, inv) if getattr(w[0], "code", "") == "b16i_w_derived"]
        rules(low, pulp_low_hp=True)
        iid = imported("Ilo", low)
        with mock.patch.object(si, "finish_warnings", only_hp), mock.patch.object(sheet_editor, "finish_warnings", only_hp):
            view = armed(iid)
            self.assertEqual(view.unspent, (1,))
            rules(low, pulp_low_hp=False)
            asked = waiting()
            kw = self.click(view._manual_page, SimpleNamespace(page=0))[2]
            self.assertEqual(kw["content"].split("\n")[0], "⚠️ " + said)
            self.assertEqual((kw["view"].unspent, kw["view"].confirm), ((0,), False))
            added = waiting() - asked
            self.step(iid, "review")
            self.assertEqual((added, waiting() - asked - added), (1, 1))     # a fresh draw at no warnings: one
            finished_once(kw["view"], iid)
        # 24 quoted; the Keeper turns them on again: a Fix and the way back
        iid = imported("Ira", low)
        view = armed(iid)
        rules(low, pulp_low_hp=True)
        fix = next(i for i, f in enumerate(view.fixes) if f.go and f.go[0] in ("step", "imported_alloc"))
        step = self.click(view.fix_buttons[fix].callback)[2]["view"]
        back = next(c for c in step.children if getattr(c, "label", "") == "Review"
                    or [o for o in getattr(c, "options", []) if o.value == "review"])
        if getattr(back, "options", None):
            back._values = ["review"]
        kw = self.click(back.callback)[2]
        self.assertEqual(kw["content"].split("\n")[0], "⚠️ " + said)
        self.assertIn("12", kw["content"])
        self.assertFalse(kw["view"].confirm)
        finished_once(kw["view"], iid)
        # 7e, the same number of points left: the Keeper turns packages off; a Fix-page turn
        plain = campaign("Plain", ruleset="coc7e")
        iid = self.seven(credit=40, name="Jon")
        with self.svc() as conn:
            conn.execute("UPDATE coc_sheets SET creation_campaign_id=? WHERE investigator_id=?", (plain, iid))
            conn.commit()
        with self.extra(11):
            view = armed(iid)
            rules(plain, experience_packages=False)
            later = next(b for b in view.children if getattr(b, "label", "") == "Next")
            kw = self.click(later.callback)[2]
            self.assertEqual(kw["content"].split("\n")[0], "⚠️ " + said)
            self.assertFalse(kw["view"].confirm)
            finished_once(kw["view"], iid)

    def test_a_fix_after_finishing_elsewhere_reopens_the_sheet(self):
        from cocbot.characters.service import InvestigatorService
        iid = self.seven(credit=40)
        _, view = self.step(iid, "review")
        with self.svc() as conn:
            InvestigatorService(conn).finalize(ALICE, iid, confirm_unspent=True,
                                               expect_unspent=tuple(view.unspent))
        before = self.inv(iid)
        kind, args, kw = self.click(self.fix(view, "List your gear"))
        self.assertNotEqual(kind, "send_modal")
        self.assertEqual(kw["view"].viewer.character, iid)
        self.assertNotIn("/character edit", kw["content"])
        self.assertIn("finished", kw["content"])
        self.assertEqual(self.inv(iid).rev, before.rev)

    def test_a_points_fix_still_opens_when_its_amount_crosses_one(self):
        """A quick-fire hero shares 1 of Credit Rating's remainder; another panel makes it 2; the still-open
        Review's Fix opens Skill points (the problem is the same whether its words say 1 point or 2)."""
        from apps.discord_bot.creation.points_views import AllocationStepView
        from cocbot import specializations as specs
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.choices import load_picks
        from cocbot.occupations.rules import occupation_skills, pick_positions
        from cocbot.occupations.service import CreationService
        from cocbot.pulp.service import PulpService
        from tests.test_quick_fire_skills import QUICK
        with self.svc() as conn:
            inv, svc = InvestigatorService(conn), CreationService(conn)
            iid = inv.create(ALICE, "Ann", "pulp").id
            PulpService(conn).set_archetype(ALICE, iid, "adventurer", "DEX")
            inv.set_characteristics(ALICE, iid, QUICK)
            inv.update_bio(ALICE, iid, age=30)
            PulpService(conn).set_creation_talents(ALICE, iid, ["keen_vision", "lucky"])
            svc.set_occupation(ALICE, iid, "pulp_author")
            occ = svc.occupation_of(inv.get(ALICE, iid))
            for s, p in pick_positions(occ):
                opts = svc.pick_options(inv.get(ALICE, iid), s, p)
                pick = next((o for o in opts if not specs.is_family(o) and o != "language_own"), None)
                svc.set_pick(ALICE, iid, s, p, pick or specs.ensure(conn, opts[0], "French"))
            skills = [k for k in occupation_skills(occ, load_picks(conn, iid)) if k != "credit_rating"]
            svc.set_quick_skills(ALICE, iid, dict(zip(skills, (80, 70, 70, 60, 60, 50, 50, 51)), credit_rating=30))
            conn.commit()
        _, view = self.step(iid, "review")
        with self.svc() as conn:
            CreationService(conn).set_quick_skills(ALICE, iid, {skills[-1]: 52})
        _, args, kw = self.click(self.fix(view, "Fix the skill points"))
        self.assertNotIn("no longer available", kw.get("content") or (args[0] if args else ""))
        self.assertIsInstance(kw["view"], AllocationStepView)

    def test_a_stale_fix_on_a_shared_card_answers_privately(self):
        from types import SimpleNamespace
        from engine.discord import delivery
        from engine.storage import builds
        from tests.fakes import as_discord
        iid = self.seven(credit=40)
        with self.extra(1):
            _, view = self.step(iid, "review")
        drawn = []

        async def draw(it, text, v, **fields):
            drawn.append(text)
            return True
        it = fake_interaction(ALICE)
        delivery.record(it).build = SimpleNamespace(draw=draw)
        press = SimpleNamespace(build=SimpleNamespace(owner=str(ALICE), character=iid), request="r", actor=str(ALICE),
                                claimed=True, closed=False, acknowledged=False, saved=False, check=lambda tx: None)
        token = builds.current.set(press)
        try:
            self.arun(as_discord(self.fix(view, "Spend 1 occupation"), it))
        finally:
            builds.current.reset(token)
        self.assertTrue(drawn)
        self.assertFalse(any("no longer available" in (t or "") for t in drawn))
        said = [c for c in it.response.calls + it.followup.calls if "This is no longer available." in str(c)]
        self.assertTrue(said and all("'ephemeral': True" in str(c) for c in said), (it.response.calls, it.followup.calls))

    def test_every_fix_declares_a_key_that_names_its_problem(self):
        """Every kind of finding with a Fix (found in the classifier itself, so a new one cannot be left out) has a
        declared key that does not change when only its numbers or formatted amounts do, that changes with the
        occupation, archetype or package it belongs to, and that two findings share only for the same place; and on
        real 7e, Pulp and imported drafts, the old buttons of an occupation or package switched elsewhere are
        refused while one whose numbers moved still opens."""
        import inspect
        import re
        from types import SimpleNamespace
        from cocbot.characters import experience as xp
        from cocbot.characters.experience import ExperienceService
        from cocbot.characters.service import InvestigatorService
        from cocbot.export import sheet_import as si
        from cocbot.occupations.service import CreationService
        from cocbot.pulp.psychic_points import STOP_CODES
        from cocbot.sheet import review
        def Msg(code, **params):         # a message as the classifier reads it: its code and parameters, unworded
            return SimpleNamespace(code=code, params=params)
        me = other = review.Owner("occ-a", "arch-a", "pkg-a/")
        scoped = {"occupation": review.Owner("occ-b", "arch-a", "pkg-a/"), "archetype": review.Owner("occ-a", "arch-b", "pkg-a/"),
                  "package": review.Owner("occ-a", "arch-a", "pkg-b/v")}
        # (classifier, code, parameters, the same with other numbers, whose it is); the reviewer's cases included:
        # Luck still missing once STR is in, a credit range of another occupation, another budget's parts
        E, W = "error", "warning"
        kinds = [(E, "enter_characteristics", {"stats": "STR, LUCK"}, {"stats": "LUCK"}, None),
                 (E, "sw_p_con_zero", {}, {"x": 1}, None), (E, "sw_p_san_zero", {}, {"x": 1}, None),
                 (E, "archetype_required", {}, {"x": 1}, None),
                 (E, "core_pending", {"stat": "STR", "value": 40}, {"stat": "STR", "value": 55}, "archetype"),
                 (E, "talents_too_few", {"n": 2, "have": 0}, {"n": 4, "have": 1}, None),
                 (E, "u1_talents_too_few_1", {"n": 1, "have": 0}, {"n": 2, "have": 1}, None),
                 (E, "sw_o_talents_over", {"n": 2, "have": 3, "drop": 1}, {"n": 1, "have": 4, "drop": 3}, None),
                 (E, "talent_required_missing", {"key": "Talent A"}, {"key": "Talent A", "n": 2}, None),
                 *((E, c, {"n": 1}, {"n": 3}, None) for c in sorted(STOP_CODES)),
                 (E, "occ_overspent", {"n": 10}, {"n": 25}, "occupation"), (E, "int_overspent", {"n": 10}, {"n": 2}, None),
                 (E, "credit_range", {"value": 0, "min": 30, "max": 70}, {"value": 15, "min": 20, "max": 40}, "occupation"),
                 (E, "arch_overspent", {"n": 5}, {"n": 9}, "archetype"),
                 (E, "arch_points_off_list", {"skill": "climb"}, {"skill": "climb", "n": 4}, "archetype"),
                 (E, "xp_overspent", {"n": 5}, {"n": 50}, "package"),
                 (E, "xp_off_list", {"skill": "climb"}, {"skill": "climb", "n": 2}, "package"),
                 (E, "xp_group_full", {"n": 1, "group": 0, "skills": {"en": "A, B"}}, {"n": 2, "group": 0, "skills": {"en": "A, C"}}, "package"),
                 (E, "xp_points_without", {}, {"x": 1}, None), (E, "xp_campaign_refuses", {}, {"x": 1}, "package"),
                 (E, "xp_age_unset", {"min": 30, "package": "P"}, {"min": 40, "package": "P"}, "package"),
                 (E, "xp_age_low", {"min": 30, "package": "P"}, {"min": 40, "package": "P"}, "package"),
                 *((E, c, {}, {"n": 1}, "occupation") for c in review.POINT_CODES),
                 *((E, c, {"skill": "climb", "values": "40, 50"}, {"skill": "climb", "values": "60"}, "occupation")
                   for c in ("b15c_err_unfit", "b15c_err_other_occ", "over_max")),
                 (W, "warn_occ_unspent", {"n": 260}, {"n": 5}, "occupation"), (W, "warn_int_unspent", {"n": 160}, {"n": 1}, None),
                 (W, "b15c_warn_others", {"n": 2}, {"n": 3}, "occupation"),
                 (W, "fx17a3_move", {"skill": "climb", "value": 40}, {"skill": "climb", "value": 45}, "occupation"),
                 (W, "warn_arch_unspent", {"n": 100}, {"n": 5}, "archetype"), (W, "xp_warn_unspent", {"n": 60}, {"n": 5}, "package"),
                 *((W, c, {"age": 30}, {"age": 44}, None) for c in ("ag_line_pending", "ag_line_unset", "ag_line_stale",
                                                                   "ag_line_applied", "ag_line_skipped"))]
        # every code the classifier compares (and each prefix it accepts) is walked
        compared = set()
        for fn in (review._error_fix, review._warning_fix):
            source = inspect.getsource(fn)
            compared |= set(re.findall(r'code == "([a-z0-9_]+)"', source))
            for group in re.findall(r"code in \(([^)]*)\)", source):
                compared |= set(re.findall(r'"([a-z0-9_]+)"', group))
        walked = {code for _, code, *_ in kinds}
        self.assertEqual(compared - walked - {"picks_missing", "manual_mythos", "manual_value"}, set())
        for prefix in ("b15c_err_", "over_max"):
            self.assertTrue(any(c.startswith(prefix) for c in walked))
        inv = SimpleNamespace(is_pulp=True, experience_package="pkg-a")

        def fix(kind, code, params, who):
            m = Msg(code, **params)
            x = review._error_fix(inv, m, who) if kind == E else review._warning_fix(m, who)
            self.assertTrue(x is not None and x.button is not None and x.key, code)
            return x
        keys = {}
        for kind, code, a, b, scope in kinds:
            with self.subTest(code=code):
                first = fix(kind, code, a, me)
                self.assertEqual(first.key, fix(kind, code, b, other).key)                  # (1) numbers only
                if scope:
                    self.assertNotEqual(first.key, fix(kind, code, a, scoped[scope]).key)   # (2) whose it is
                keys.setdefault(first.key, set()).add(repr(first.go))
        self.assertTrue(all(len(places) == 1 for places in keys.values()), keys)            # (3) one place a key
        self.assertEqual(fix(E, "xp_age_unset", {}, me).key, fix(E, "xp_age_low", {}, me).key)
        # an imported draft's screens, scoped the same way (another budget's parts: one problem)
        warned = [(Msg("b16i_w_over_budget", spent=535, budget=460, parts="300 + 160", n=75), "alloc"),
                  (Msg("credit_range", value=0, min=30, max=70), "credit"), (Msg("fx15i_w_zero", what="STR"), "chars"),
                  *((Msg("b16i_w_any"), go) for go in ("occupation", "archetype", "talents", "weapons", "bio", "story", "package"))]
        moved = [(Msg("b16i_w_over_budget", spent=535, budget=480, parts="320 + 160", n=55), "alloc"), *warned[1:]]
        text = lambda w: w.code
        mine = {repr(x.go): x.key for x in review._import_fixes(inv, warned, text, me)}
        self.assertEqual(mine, {repr(x.go): x.key for x in review._import_fixes(inv, moved, text, me)})
        self.assertEqual(len(set(mine.values())), len(mine))
        for scope in ("occupation", "package"):
            theirs = {repr(x.go): x.key for x in review._import_fixes(inv, warned, text, scoped[scope])}
            self.assertNotEqual(mine, theirs)
        # real drafts: every Review's keys belong to one place each
        def keyed(iid):
            _, view = self.step(iid, "review")
            places = {}
            for f in view.fixes:
                places.setdefault(f.key, set()).add(repr(f.go))
            self.assertTrue(view.fixes and all(len(p) == 1 for p in places.values()), places)
            return view
        seven = self.seven(picks=0, name="Ora")
        hero = base.PulpDiscordTests.pulp_hero(self, archetype="adventurer", core="DEX")
        with self.svc() as conn:
            CreationService(conn).set_occupation(ALICE, hero, "pulp_archaeologist")
            source = self.inv(self.seven(credit=40, name="Ida"))
            from tests.test_character_sheet_import import as_fields
            fields = {**as_fields(conn, source), "investigator_name": "Ines"}
            imported = si.import_sheet(conn, ALICE, si.read_fields(fields)).investigator.id
            conn.commit()
        for iid in (seven, hero, imported):
            keyed(iid)
        # the reviewer's switches: another occupation's credit range, another package's points and story form
        old = keyed(seven)
        with self.svc() as conn:
            CreationService(conn).set_occupation(ALICE, seven, "antiquarian")
        _, args, kw = self.click(self.fix(old, "Set Credit Rating"))
        self.assertIn("This is no longer available.", kw.get("content") or args[0])
        taker = self.seven(credit=40, name="Bea")
        plain = [c for c, p, v in xp.choices() if v is None and not p.mythos and (p.age_min or 0) <= 40 and p.backstory_of]
        with self.svc() as conn:
            InvestigatorService(conn).update_bio(ALICE, taker, age="40")
            ExperienceService(conn).take(ALICE, taker, plain[0])
        before = keyed(taker)
        package = [f.key for f in before.fixes if f.key.startswith("package:")]
        self.assertTrue(package)
        with self.svc() as conn:
            ExperienceService(conn).take(ALICE, taker, plain[1])
        after = [f.key for f in keyed(taker).fixes if f.key.startswith("package:")]
        self.assertFalse(set(package) & set(after))

    def test_age_work_stays_on_age_and_jumps_go_where_they_say(self):
        """The Age Fix stays on Age through its own saves, with their rolls; a jump from a fixing screen goes
        where it says even when its problem was settled elsewhere; a lost occupation draws the occupation step."""
        from apps.discord_bot.creation.age_views import AgeStepView
        from apps.discord_bot.creation.creation_views import render_step
        from apps.discord_bot.creation.occupation_views import OccupationCardView, OccupationStepView
        from apps.discord_bot.creation.points_views import AllocationStepView
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.service import CreationService
        iid = self.seven(picks=1, credit=40)
        with self.svc() as conn:
            InvestigatorService(conn).update_bio(ALICE, iid, age="25")
        _, review = self.step(iid, "review")
        age = self.click(self.fix(review, "Age step"))[2]["view"]
        self.assertIsInstance(age, AgeStepView)
        _, _, kw = self.pressed(age, age.age_buttons["ag_btn_apply"].callback)
        self.assertIsInstance(kw["view"], AgeStepView)
        self.assertIn("rolls are below", kw["content"])
        _, review = self.step(iid, "review")
        fixing = self.click(self.fix(review, "Pick 1 more"))[2]["view"]
        with self.svc() as conn:
            CreationService(conn).set_pick(ALICE, iid, 6, 1, "charm")

        def points(view):
            view.step_menu._values = ["allocation"]
            return view.step_menu

        fresh = self.refreshed_choices(fixing, points(fixing))
        allocation = self.pressed(fresh, points(fresh).callback)[2]["view"]
        self.assertIsInstance(allocation, AllocationStepView)
        self.assertEqual(allocation.ctx.fixing, fixing.ctx.fixing)
        with self.svc() as conn:
            conn.execute("UPDATE coc_sheets SET occupation_id=NULL WHERE investigator_id=?", (iid,))  # a switch elsewhere
            conn.commit()
        _, view = self.build(lambda: render_step(fixing.ctx, iid, "allocation"))
        self.assertIsInstance(view, OccupationStepView)
        self.assertIsNone(view.ctx.fixing)

    def test_returns_keep_their_place(self):
        """Weapons opened from Review's second page come back to it; a Fix for missing Luck keeps ◀️ Review."""
        from dataclasses import replace
        from types import SimpleNamespace
        from apps.discord_bot.creation.creation_views import render_step
        from cocbot.characters.service import InvestigatorService
        iid = self.seven(credit=40)

        def press(callback, message):
            it = fake_interaction(ALICE)
            it.client = SimpleNamespace(db_path=self.db)
            it.channel_id, it.message = 900, SimpleNamespace(id=message)
            self.arun(callback(it))
            return it.response.calls[-1][2]

        def weapons(page, message):
            shown = press(self.fix(page, "Add a weapon"), message)
            return next(b for b in shown["view"].children if getattr(b, "label", None) == "Back")
        ctx = replace(self.ctx(), channel_id=900)
        _, one = self.build(lambda: render_step(ctx, iid, "review"))
        with self.extra(10, at=0):
            _, two = self.build(lambda: render_step(ctx, iid, "review", page=1))
            from_two = weapons(two, 1)
        from_one = weapons(one, 2)                                     # two copies: each its own message
        with self.extra(10, at=0):
            self.assertEqual(press(from_two.callback, 1)["view"].page, 1)
            self.assertEqual(press(from_one.callback, 2)["view"].page, 0)
            self.assertEqual(press(from_two.callback, 1)["view"].page, 0)  # used, or unknown: the first page
        with self.svc() as conn:
            InvestigatorService(conn).set_characteristics(ALICE, iid, {"LUCK": None})
        _, review = self.step(iid, "review")
        editor = self.click(self.fix(review, "Roll characteristics"))[2]["view"]
        self.assertEqual(editor.drawn[0], "characteristics")
        self.assertTrue(editor.review_button)


if __name__ == "__main__":
    unittest.main()
