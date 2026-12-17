"""Lane U: creation-flow UI fixes from the owner's phone play-through (mocked interactions, real database).

U1 /character create opens a Pulp hero on the Archetype step; U2 the sheet editor's buttons fit a phone;
U3 a full group of occupation choices saves itself unless it returns points; U4 Review shows an amber
line, not a green tick, over notes; U5 the notes of a finished creation stay on the sheet.

Expected values are written from the lane brief (and the owner's addition to U2: "Finish unchecked",
last in the last row) and the catalogue texts they name, not read back from the code under test.
"""
import asyncio
import os
import re
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.test_discord_layer import HAVE_DISCORD, as_discord, fake_interaction, set_input
from tests.test_pulp_discord_creation import CJK, check_embed_limits, check_view_limits, screen_texts

ALICE, BOB, KEEPER = 111111111111111111, 222222222222222222, 333333333333333333
GUILD = 900000000000000001
TABLE = 700000000000000001
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 50, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}
LANGS = ("en", "zh", "both")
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

    def test_u1_default_ruleset_pulp_also_opens_the_archetype_step(self):
        from apps.discord_bot.pulp_creation_views import ArchetypeStepView
        with mock.patch.dict(os.environ, {"COC_DEFAULT_RULESET": "pulp"}):
            kw = self.create("Dora")
        self.assertIsInstance(kw["view"], ArchetypeStepView)

    def test_u1_standard_7e_investigator_still_lands_on_the_sheet_editor(self):
        from apps.discord_bot.views import EditorView
        kw = self.create("Bram", "coc7e")
        self.assertIsInstance(kw["view"], EditorView)
        self.assertIn("Rules: **Call of Cthulhu 7e**", kw["content"])

    # --- U2: sheet editor buttons that fit a phone -------------------------------------------
    def test_u2_draft_layouts_put_the_creation_path_first(self):
        """Rows and labels per state, from the brief (and the owner's addition: Finish unchecked last)."""
        seven_fresh = self.seven("S1", chars=False)
        seven_rolled = self.seven("S2", chars=False)
        from cocbot.characters.service import InvestigatorService
        with self.conn() as conn:
            InvestigatorService(conn).roll_characteristics(ALICE, seven_rolled)
        seven_occ = self.seven("S3", occupation="accountant")
        pulp_fresh = self.pulp("P1")
        pulp_rolled = self.pulp("P2", archetype="adventurer", core="DEX", rolled=True)
        hand = ["Bio", "STR-APP", "INT-Luck", "Skill", "HP·MP·SAN"]
        expected = {
            # lane Ha: a draft's Campaign button sits in row 2, before Archive (Finish stays last)
            seven_fresh: {0: ["Roll", "Occupation & skills"], 1: hand,
                          2: ["Make active", "Rules", "Campaign", "Archive", "Finish unchecked"]},
            seven_rolled: {0: ["Roll", "Rearrange", "Occupation & skills"], 1: hand,
                           2: ["Make active", "Rules", "Campaign", "Archive", "Finish unchecked"]},
            seven_occ: {0: ["Roll", "Occupation & skills"], 1: hand,
                        2: ["Make active", "Rules", "Campaign", "Archive", "Review & finish"]},
            pulp_fresh: {0: ["Archetype", "Roll", "Talents", "Occupation & skills"], 1: hand,
                         2: ["Make active", "Pulp options", "Campaign", "Archive", "Finish unchecked"]},
            pulp_rolled: {0: ["Archetype", "Roll", "Rearrange", "Talents", "Occupation & skills"], 1: hand,
                          2: ["Make active", "Pulp options", "Campaign", "Archive", "Finish unchecked"]},
        }
        for inv_id, rows in expected.items():
            _, view = self.panel(inv_id)
            with self.subTest(inv=self.inv(inv_id).name):
                self.assertEqual(self.rows(view), rows)
                self.assertIs(view.children[-1], view.finish_button)       # last in the last row
                check_view_limits(self, view)
        # behaviour kept: disabled states and attribute names
        _, view = self.panel(seven_fresh)
        self.assertTrue(view.finish_button.disabled)                        # characteristics missing
        _, view = self.panel(seven_occ)
        self.assertTrue(view.skill_button.disabled)                         # skills come from points

    def test_u2_finish_unchecked_label_follows_the_language(self):
        inv_id = self.seven("S1")
        _, zh = self.panel(inv_id, "zh")
        self.assertEqual(zh.finish_button.label, "不检查直接完成")
        self.assertIs(zh.children[-1], zh.finish_button)
        _, en = self.panel(inv_id, "en")
        self.assertEqual(en.finish_button.label, "Finish unchecked")
        self.assertIsNone(CJK.search(" ".join(b.label for b in en.children)))

    def test_u2_finished_and_archived_keep_their_buttons(self):
        from cocbot.characters.service import InvestigatorService
        seven = self.seven("S1")
        pulp = self.pulp("P1", archetype="adventurer", core="DEX", rolled=True)
        gone = self.seven("S2")
        with self.conn() as conn:
            svc = InvestigatorService(conn)
            svc.finalize(ALICE, seven)
            svc.finalize(ALICE, pulp)
            svc.archive(ALICE, gone)
        hand = ["Bio", "STR-APP", "INT-Luck", "Skill", "HP·MP·SAN"]
        _, view = self.panel(seven)
        self.assertEqual(self.rows(view), {1: hand, 2: ["Make active", "Archive"]})
        _, view = self.panel(pulp)
        self.assertEqual(self.rows(view), {1: hand, 2: ["Make active", "Pulp options", "Archive"]})
        from apps.discord_bot.views import EditorView
        archived = self.inv(gone)
        self.assertTrue(archived.is_archived)
        view = self.build(lambda: EditorView(self.ctx(), archived))
        self.assertEqual(view.children, [])

    def test_u2_every_label_fits_a_phone_in_every_state_and_language(self):
        """Every label at most 20 characters, in every state and language, confirmations included."""
        from apps.discord_bot.views import EditorView
        from cocbot.characters.service import InvestigatorService
        ids = [self.seven("S1", chars=False), self.seven("S2", occupation="accountant"),
               self.pulp("P1"), self.pulp("P2", archetype="adventurer", core="DEX", rolled=True)]
        done = self.seven("S3")
        with self.conn() as conn:
            InvestigatorService(conn).finalize(ALICE, done)
        ids.append(done)
        for inv_id in ids:
            inv = self.inv(inv_id)
            for lang in LANGS:
                views = self.build(lambda: [EditorView(self.ctx(lang), inv, confirm=c, in_campaign=camp)
                                            for c in (None, "roll", "archive", "finish") for camp in (False, True)])
                for view in views:
                    with self.subTest(inv=inv.name, lang=lang, confirm=view.confirm, camp=view.in_campaign):
                        check_view_limits(self, view)
                        for b in view.children:
                            self.assertLessEqual(len(b.label), 20, b.label)
                        if lang == "en":
                            self.assertIsNone(CJK.search(" ".join(b.label for b in view.children)))
        # the confirmation labels, and the Keeper-managed campaign state, still say what they do
        inv = self.inv(ids[0])
        view = self.build(lambda: EditorView(self.ctx(), inv, confirm="roll"))
        self.assertEqual(view.roll_button.label, "Confirm re-roll")
        view = self.build(lambda: EditorView(self.ctx(), inv, in_campaign=True))
        self.assertTrue(view.resources_button.disabled)
        self.assertEqual(view.resources_button.label, "Keeper-managed")
        pulp = self.inv(ids[3])
        view = self.build(lambda: EditorView(self.ctx(), pulp, confirm="finish"))
        self.assertEqual(view.finish_button.label, "Confirm unchecked")
        self.assertIs(view.children[-1], view.finish_button)
        # a Pulp hero with no archetype: Roll asks first and offers "Roll anyway"
        _, panel = self.panel(ids[2])
        _, _, kw = self.click(panel.roll_button.callback)
        self.assertEqual(kw["view"].roll_button.label, "Roll anyway")
        self.assertEqual(list(self.rows(kw["view"])[0])[:2], ["Archetype", "Roll anyway"])

    def test_u2_messages_name_the_buttons_by_their_new_labels(self):
        """Texts that send the player to an editor button use the label the button now has."""
        from cocbot.i18n import render
        self.assertIn("**Rearrange**", render("arr_hint", "en"))
        self.assertIn("**Rearrange**", render("arr_not_the_rolls", "en"))
        self.assertIn("**Roll**", render("pc_chars_next", "en"))
        self.assertNotIn("Roll characteristics", render("pc_chars_next", "en"))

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

    def test_u3_choices_footer_is_true_and_other_steps_keep_theirs(self):
        inv_id = self.seven(occupation="accountant")
        kw = self.choices(inv_id, "social")
        _, _, kw = self.click(kw["view"].picker_selected_many, ["charm"])          # a draft is pending
        footer = kw["embed"].footer.text
        self.assertNotIn("save immediately", footer)
        self.assertTrue(footer.startswith("A complete group is saved at once"))
        for lang in LANGS:
            embed, view = self.step(inv_id, "choices", lang=lang)
            with self.subTest(lang=lang):
                self.assertNotIn("save immediately", embed.footer.text)
                self.assertNotIn("立即保存", embed.footer.text)
                check_embed_limits(self, embed)
                check_view_limits(self, view)
        embed, _ = self.step(inv_id, "occupation")                                  # control
        self.assertEqual(embed.footer.text, "Changes save immediately · resume any time from the sheet editor")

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

    def test_u5_no_notes_no_field(self):
        """A basic finish keeps nothing; a Pulp hero whose only notes were unspent points keeps nothing."""
        from cocbot.characters.service import InvestigatorService
        basic = self.seven("Basic")
        with self.conn() as conn:
            InvestigatorService(conn).finalize(ALICE, basic)
        embed, _ = self.panel(basic)
        self.assertIsNone(self.notes_field(embed))
        self.assertIsNone(self.inv(basic).creation_notes)
        notes_only_unspent = self._pulp_ready("Ada")
        with self.conn() as conn:
            from cocbot.occupations.service import CreationService
            codes = {w.code for w in CreationService(conn).check_for(self.inv(notes_only_unspent)).warnings}
        self.assertTrue(codes and codes <= {"warn_occ_unspent", "warn_int_unspent", "warn_arch_unspent"}, codes)
        self.finish_from_review(notes_only_unspent)
        self.assertIsNone(self.inv(notes_only_unspent).creation_notes)
        embed, _ = self.panel(notes_only_unspent)
        self.assertIsNone(self.notes_field(embed))

    def _pulp_ready(self, name):
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.service import CreationService
        from cocbot.pulp.service import PulpService
        with self.conn() as conn:
            svc = InvestigatorService(conn)
            inv = svc.create(ALICE, name, "pulp")
            PulpService(conn).set_archetype(ALICE, inv.id, "adventurer", "DEX")
            svc.set_characteristics(ALICE, inv.id, dict(FULL, DEX=80))        # 80: a value the core dice give
            PulpService(conn).set_creation_talents(ALICE, inv.id, ["keen_vision", "resilient"])
            c = CreationService(conn)
            c.set_occupation(ALICE, inv.id, "pulp_archaeologist")
            c.set_pick(ALICE, inv.id, 7, 0, "astronomy")
            c.allocate(ALICE, inv.id, "credit_rating", occupation_points=20)
        return inv.id

    def test_u5_campaign_view_shows_the_notes(self):
        from cocbot.campaigns.service import CampaignService
        inv_id = self.seven(occupation="accountant", picks=((6, 0, "psychology"), (6, 1, "charm")), credit=40)
        self.finish_from_review(inv_id)
        with self.conn() as conn:
            camp = CampaignService(conn)
            cid = camp.create(KEEPER, "Masks", channel_id=TABLE, guild_id=GUILD).id
            camp.invite(KEEPER, cid, ALICE)
            camp.join(ALICE, cid, inv_id)
        for lang, title, note in (("en", "Keeper notes (from creation)", AGE_NOTE_EN),
                                  ("zh", "守秘人备注（来自创建）", AGE_NOTE_ZH)):
            embed, _ = self.panel(inv_id, lang, channel_id=TABLE)
            with self.subTest(lang=lang):
                self.assertTrue(any("Masks" in f.name for f in embed.fields))    # the campaign view
                self.assertEqual(self.notes_field(embed, title), "• " + note)
                check_embed_limits(self, embed)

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

    def test_u5_many_notes_stay_within_one_field(self):
        from cocbot.db import repo_investigators as repo
        from cocbot.i18n import Msg, encode_msgs
        inv_id = self.seven("Many")
        with self.conn() as conn:
            repo.update(conn, inv_id, {"creation_notes": encode_msgs([Msg("warn_age")] * 60)})
            conn.commit()
        for lang in LANGS:
            embed, _ = self.panel(inv_id, lang)
            field = [f for f in embed.fields if f.name in ("Keeper notes (from creation)", "守秘人备注（来自创建）")
                     or f.name.startswith("Keeper notes")][0]
            with self.subTest(lang=lang):
                self.assertLessEqual(len(field.value), 1024)
                check_embed_limits(self, embed)
                lines = field.value.split("\n")
                m = re.search(r"(\d+)", lines[-1])
                bullets = [ln for ln in lines if ln.startswith("•")]
                self.assertIsNotNone(m)
                self.assertFalse(lines[-1].startswith("•"))
                self.assertEqual(len(bullets) + int(m.group(1)), 60)
                if lang == "en":
                    self.assertTrue(lines[-1].startswith("… and ") and lines[-1].endswith("more notes not shown"))


if __name__ == "__main__":
    unittest.main()
