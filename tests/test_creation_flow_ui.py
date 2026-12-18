"""Lane U: creation-flow UI fixes from the owner's phone play-through (mocked interactions, real database).

U1 /character create opens a Pulp hero on the Archetype step; U2 the sheet editor's buttons fit a phone;
U3 a full group of occupation choices saves itself unless it returns points; U4 Review shows an amber
line, not a green tick, over notes; U5 the notes of a finished creation stay on the sheet.

Expected values are written from the lane brief (and the owner's addition to U2: "Finish unchecked",
last in the last row) and the catalogue texts they name, not read back from the code under test.
"""
import asyncio
import os
import tempfile
import unittest
from unittest import mock

from tests.test_discord_layer import HAVE_DISCORD, as_discord, fake_interaction, set_input
from tests.test_pulp_discord_creation import CJK, check_embed_limits, check_view_limits

ALICE, BOB, KEEPER = 111111111111111111, 222222222222222222, 333333333333333333
GUILD = 900000000000000001
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 50, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}
AGE_NOTE_EN = "Age adjustments (rulebook ch. 3) are not applied automatically; check them with your Keeper."
AGE_NOTE_ZH = "年龄调整（规则书第 3 章）不会自动应用，请与守密人确认。"


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class CreationFlowUITests(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"COC_DEFAULT_RULESET": "coc7e"})
        self.env.start()
        from apps.discord_bot.characters_cog import CharacterCog
        from apps.discord_bot.main import CocBot, register_commands
        from cocbot.db.bootstrap import bootstrap
        from cocbot.db.connection import get_conn
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "bot.sqlite3")
        with get_conn(self.db) as conn:
            bootstrap(conn)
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
        from apps.discord_bot.views import Ctx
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
        from apps.discord_bot.views import render_panel
        return self.build(lambda: render_panel(self.ctx(lang, **kw), inv_id))

    def step(self, inv_id, step=None, lang="en", **state):
        from apps.discord_bot.creation_views import render_step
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

    # --- U1: /character create goes into the guided flow ---------------------------------------
    def test_u1_create_pulp_hero_opens_the_archetype_step(self):
        from apps.discord_bot.pulp_creation_views import ArchetypeStepView
        from apps.discord_bot.views import EditorView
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


    def test_u1_standard_7e_investigator_still_lands_on_the_sheet_editor(self):
        from apps.discord_bot.views import EditorView
        kw = self.create("Bram", "coc7e")
        self.assertIsInstance(kw["view"], EditorView)
        self.assertIn("Rules: **Call of Cthulhu 7e**", kw["content"])


    # --- U3: occupation choices save themselves --------------------------------------------------
    def choices(self, inv_id, category):
        _, view = self.step(inv_id, "choices", group=0)
        _, _, kw = self.click(view.picker_navigate, category, "", 0)
        return kw

    def test_u3_full_group_without_refund_saves_at_once(self):
        from apps.discord_bot.creation_views import AllocationStepView
        from cocbot.occupations.service import load_picks
        inv_id = self.seven(occupation="accountant")
        kw = self.choices(inv_id, "social")
        _, _, kw = self.click(kw["view"].picker_selected_many, ["charm", "intimidate"])
        self.assertIn("Saved: Charm, Intimidate", kw["content"])
        self.assertIsInstance(kw["view"], AllocationStepView)           # the only group: moved on
        with self.conn() as conn:
            self.assertEqual(load_picks(conn, inv_id), {(6, 0): "charm", (6, 1): "intimidate"})

    def test_u3_partial_group_and_refunding_change_wait_for_save(self):
        from cocbot.occupations.service import CreationService, load_picks, load_points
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


    # --- U4: no green tick over warnings ---------------------------------------------------------
    def test_u4_review_line_is_amber_with_notes_green_without_and_errors_unchanged(self):
        from cocbot.ui.creation_text import review_text
        inv_id = self.seven(occupation="accountant", picks=((6, 0, "psychology"), (6, 1, "charm")), credit=40)
        embed, view = self.step(inv_id, "review")
        d = embed.description
        # 7e notes here: 260 occupation points and 160 interest points unspent, and the age note: 3
        self.assertIn("🟠 Passes the occupation and skill-point rules checked by the bot. "
                      "Notes for the Keeper: **3** (below).", d)
        self.assertNotIn("✅", d)
        zh, _ = self.step(inv_id, "review", lang="zh")
        self.assertIn("🟠 符合机器人检查的职业与技能点规则。给守秘人的备注：**3** 条（见下）。", zh.description)
        check_embed_limits(self, embed)
        with self.conn() as conn:
            from cocbot.occupations.service import CreationService
            check = CreationService(conn).check_for(self.inv(inv_id))
        check.warnings = []
        self.assertEqual(review_text(check), "✅ Meets the occupation and skill-point rules checked by the bot.")
        check.errors = ["Something to fix."]
        text = review_text(check)
        self.assertIn("❌ Something to fix.", text)
        self.assertNotIn("🟠", text)
        self.assertNotIn("✅", text)

    # --- U5: notes travel with the finished character ---------------------------------------------
    def finish_from_review(self, inv_id):
        _, review = self.step(inv_id, "review")
        _, _, kw = self.click(review._finish)
        if "Click again" in (kw.get("content") or ""):
            _, _, kw = self.click(kw["view"]._finish)
        return kw

    def notes_field(self, embed, title="Keeper notes (from creation)"):
        found = [f for f in embed.fields if f.name == title]
        return found[0].value if found else None

    def test_u5_finished_sheet_shows_the_notes_except_unspent_points(self):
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
        self.assertEqual([n["msg"] for n in json.loads(self.inv(inv_id).creation_notes)], ["warn_age"])


    def test_u5_notes_render_in_any_language_with_their_parameters(self):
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
