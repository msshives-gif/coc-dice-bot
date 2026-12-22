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
import tempfile
import unittest
from unittest import mock

from tests.fakes import HAVE_DISCORD, as_discord, fake_interaction, set_input
from tests.test_pulp_discord_creation import CJK, check_embed_limits, check_view_limits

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
        from apps.discord_bot.sheet.characters_cog import CharacterCog
        from apps.discord_bot.main import CocBot, register_commands
        from cocbot.bootstrap import bootstrap
        from cocbot.db.connection import get_conn
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "bot.sqlite3")
        from tests.helpers import fresh_db
        fresh_db(self.db).close()          # a copy of the suite's one bootstrapped database, not a rebuild
        self.loop = asyncio.new_event_loop()
        self.bot = CocBot(db_path=self.db)
        self.cog = CharacterCog(self.bot, self.db)
        self.arun(self.bot.add_cog(self.cog))
        register_commands(self.bot)

    def tearDown(self):
        try:
            self.loop.run_until_complete(self.bot.close())
        except Exception:
            pass
        self.loop.close()
        self.tmp.cleanup()
        self.env.stop()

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
        from cocbot.db.connection import get_conn
        return get_conn(self.db)

    def inv(self, inv_id):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as conn:
            return InvestigatorService(conn).get(ALICE, inv_id)

    def click(self, callback, *args):
        it = fake_interaction(ALICE)
        self.arun(as_discord(callback, it, *args))
        return it.response.calls[0]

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
        from apps.discord_bot.sheet.editor_views import render_panel
        return self.build(lambda: render_panel(self.ctx(lang, **kw), inv_id))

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
        from apps.discord_bot.sheet.editor_views import EditorView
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
        self.assertEqual(kw["view"].inv.name, "Ada")


    def test_standard_7e_investigator_still_lands_on_the_sheet_editor(self):
        from apps.discord_bot.sheet.editor_views import EditorView
        kw = self.create("Bram", "coc7e")
        self.assertIsInstance(kw["view"], EditorView)
        self.assertIn("Rules: **Call of Cthulhu 7e**", kw["content"])

    def test_taking_an_occupation_early_shows_the_save_and_the_missing_step(self):
        from apps.discord_bot.sheet.editor_views import EditorView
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
        self.assertIn("Step 2 of 6: Age", taken["embed"].title)
        self.assertNotIn("check and finish", taken["content"])
        _, occupations = self.step(iid, "occupation")
        _, _, kept = self.click(occupations.keep_button.callback)
        self.assertIn("Step 2 of 6: Age", kept["embed"].title)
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
        from apps.discord_bot.sheet.editor_views import EditorView
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.service import CreationService
        from cocbot.preferences import set_language

        def follow(text, iid, step):
            match = re.search(r"/character (\w+) investigator:(\d+)", text)
            self.assertIsNotNone(match, text)
            cmd, ref = match.groups()
            it = fake_interaction(ALICE)
            self.arun(self.cog.app_command.get_command(cmd).callback(self.cog, it, ref))
            view = it.response.calls[0][2]["view"]
            if step == "characteristics":
                self.assertIsInstance(view, EditorView)
                self.assertEqual(view.inv.id, iid)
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
            self.assertEqual(reply["view"].confirm, "roll")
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
        ask(hero, self.panel(hero)[1])
        _, points = self.step(hero, "allocation")
        review_button = next(b for b in points.children if getattr(b, "label", "") == "Review")
        review = self.click(review_button.callback)[2]["view"]
        ask(hero, self.click(review.fix_buttons[0].callback)[2]["view"])
        points.pulp_nav._values = ["archetype"]
        confirm = ask(hero, self.click(points.pulp_nav.callback)[2]["view"])
        self.click(confirm.roll_button.callback)
        self.assertIsNotNone(self.inv(hero).luck)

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
        self.arun(self.cog.app_command.get_command("view").callback(self.cog, it, str(inv_id)))
        self.assertEqual(self.notes_field(it.response.calls[0][2]["embed"]), "• " + AGE_NOTE_EN)
        # stored as message codes, not as English text
        import json
        self.assertEqual([n["msg"] for n in json.loads(self.inv(inv_id).creation_notes)], ["ag_line_unset"])


    def test_notes_render_in_any_language_with_their_parameters(self):
        """Stored code and parameters (a skill key, a nested message, a number) render in each language."""
        from cocbot.i18n import Msg, decode_msgs, encode_msgs, localize, localized_names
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
