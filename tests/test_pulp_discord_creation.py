"""Pulp hero creation in Discord (lane C1): mocked interactions against a real temporary database.

Expected values come from docs/PULP.md (cited per test) and the data files under data/pulp/;
Discord's limits are the API's published limits (25 options, 5 rows, 5 inputs, 100-character
option text, 80-character button labels, 45-character input labels, 1024-character fields,
6000-character embeds, 2000-character messages).
"""
import asyncio
import os
import re
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.helpers import SeqRandom
from tests.test_discord_layer import HAVE_DISCORD, as_discord, fake_interaction, set_input

ALICE, BOB = 111111111111111111, 222222222222222222
GUILD = 900000000000000001
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 50, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}
LANGS = ("en", "zh", "both")
CJK = re.compile(r"[一-鿿]")


def check_view_limits(tc, view):
    """Discord component limits for one view."""
    rows = {}
    for item in view.children:
        rows.setdefault(item.row, []).append(item)
        if isinstance(item, __import__("discord").ui.Select):
            tc.assertLessEqual(len(item.options), 25)
            tc.assertLessEqual(len(item.placeholder or ""), 150)
            for o in item.options:
                tc.assertLessEqual(len(o.label), 100)
                tc.assertLessEqual(len(o.description or ""), 100)
        else:
            tc.assertLessEqual(len(item.label or ""), 80)
    tc.assertLessEqual(len(rows), 5)
    for row, items in rows.items():
        tc.assertIsNotNone(row)
        tc.assertLess(row, 5)
        selects = [i for i in items if isinstance(i, __import__("discord").ui.Select)]
        tc.assertLessEqual(len(items), 1 if selects else 5, f"row {row}")


def screen_texts(embed, view):
    """Every piece of text one screen shows: the embed and each component's label, placeholder and options."""
    out = [embed.title, embed.description, getattr(embed.footer, "text", None)]
    for f in embed.fields:
        out += [f.name, f.value]
    for item in view.children:
        out += [getattr(item, "label", None), getattr(item, "placeholder", None)]
        for o in getattr(item, "options", []):
            out += [o.label, o.description]
    return [t for t in out if t]


def check_embed_limits(tc, embed):
    tc.assertLessEqual(len(embed), 6000)
    tc.assertLessEqual(len(embed.title or ""), 256)
    tc.assertLessEqual(len(embed.description or ""), 4096)
    tc.assertLessEqual(len(embed.fields), 25)
    for f in embed.fields:
        tc.assertLessEqual(len(f.name), 256)
        tc.assertLessEqual(len(f.value), 1024)
        tc.assertTrue(f.value)


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class PulpDiscordTests(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"COC_DEFAULT_RULESET": "coc7e"})
        self.env.start()
        from apps.discord_bot.main import CocBot, register_commands
        from apps.discord_bot.characters_cog import CharacterCog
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

    def arun(self, coro):
        return self.loop.run_until_complete(coro)

    def build(self, factory):
        async def _make():
            return factory()
        return self.arun(_make())

    def sub(self, name):
        return self.cog.app_command.get_command(name)

    def ctx(self, lang="en", user=ALICE):
        from apps.discord_bot.views import Ctx
        return Ctx(self.db, user, GUILD, lang)

    def create(self, name, ruleset=None, user=ALICE):
        from discord import app_commands
        from apps.discord_bot.views import BioModal
        it = fake_interaction(user)
        choice = None if ruleset is None else app_commands.Choice(name=ruleset, value=ruleset)
        self.arun(self.sub("create").callback(self.cog, it, choice))
        kind, (modal,), _ = it.response.calls[0]
        self.assertEqual(kind, "send_modal")
        self.assertIsInstance(modal, BioModal)
        set_input(modal.name_input, name)
        for ti in (modal.occupation_input, modal.age_input, modal.residence_input, modal.birthplace_input):
            set_input(ti, "")
        submit = fake_interaction(user)
        self.arun(modal.on_submit(submit))
        _, _, kw = submit.response.calls[0]
        return kw

    def svc(self):
        from cocbot.db.connection import get_conn
        return get_conn(self.db)

    def inv(self, inv_id, user=ALICE):
        from cocbot.characters.service import InvestigatorService
        with self.svc() as conn:
            return InvestigatorService(conn).get(user, inv_id)

    def click(self, callback, *args):
        it = fake_interaction(ALICE)
        self.arun(as_discord(callback, it, *args))
        return it.response.calls[0]

    def step(self, inv_id, step=None, lang="en", **state):
        from apps.discord_bot.creation_views import render_step
        return self.build(lambda: render_step(self.ctx(lang), inv_id, step, **state))

    def pulp_hero(self, name="Ada", chars=True, archetype=None, core=None, talents=()):
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        with self.svc() as conn:
            svc = InvestigatorService(conn)
            inv = svc.create(ALICE, name, "pulp")
            if archetype:
                PulpService(conn).set_archetype(ALICE, inv.id, archetype, core)
            if chars:
                svc.set_characteristics(ALICE, inv.id, FULL)
            if talents:
                PulpService(conn).set_creation_talents(ALICE, inv.id, list(talents), allowed=len(talents))
        return inv.id

    # --- item 1: /character create ruleset ------------------------------------------------------
    def test_create_with_ruleset_says_which_rules(self):
        """Item 1: the ruleset option, the default when omitted, and the created message. Since lane U
        (item U1) a Pulp hero opens on the Archetype step, a 7e investigator on the sheet editor."""
        from apps.discord_bot.pulp_creation_views import ArchetypeStepView
        kw = self.create("Ada", "pulp")
        self.assertIsInstance(kw["view"], ArchetypeStepView)
        self.assertTrue(self.inv(kw["view"].investigator_id).is_pulp)
        self.assertIn("Rules: **Pulp Cthulhu**", kw["content"])
        self.assertIn("Archetype", kw["content"])
        kw = self.create("Bram", "coc7e")
        self.assertFalse(kw["view"].inv.is_pulp)
        self.assertIn("Rules: **Call of Cthulhu 7e**", kw["content"])
        kw = self.create("Cleo")                                   # omitted: default_ruleset() (coc7e here)
        self.assertEqual(kw["view"].inv.ruleset, "coc7e")
        with mock.patch.dict(os.environ, {"COC_DEFAULT_RULESET": "pulp"}):
            kw = self.create("Dora")
        self.assertEqual(self.inv(kw["view"].investigator_id).ruleset, "pulp")

    # --- full Pulp creation through the views ---------------------------------------------------
    def test_full_pulp_creation_through_the_views(self):
        """Create -> archetype -> roll -> talents -> occupation -> choices -> three budgets -> review -> sheet.
        Expected values: docs/PULP.md 1.1-1.3, 1.5, 1.7, 1.8, 1.11, 1.13; archetypes.json (Adventurer:
        DEX or APP, 100 points); talents.json; occupations.json (Pulp Archaeologist: EDU x 4, Credit 10-40)."""
        from apps.discord_bot import pulp_creation_views as P
        from apps.discord_bot.creation_views import (
            AllocationStepView, ChoicesStepView, ChoiceSpecView, OccupationStepView, ReviewStepView,
        )
        from apps.discord_bot.views import EditorView, render_panel
        kw = self.create("Ada", "pulp")
        self.assertIsInstance(kw["view"], P.ArchetypeStepView)      # lane U, U1: created on the Archetype step
        inv_id = kw["view"].investigator_id
        panel = self.build(lambda: render_panel(self.ctx(), inv_id)[1])
        # editor: Pulp controls, no 7e ruleset button
        children = set(panel.children)
        for b in (panel.archetype_button, panel.talents_button, panel.pulp_options_button):
            self.assertIn(b, children)
        self.assertNotIn(panel.rules_button, children)
        # Roll before an archetype: explained, not rolled (1.3)
        kind, _, kw = self.click(panel.roll_button.callback)
        self.assertIn("core characteristic", kw["content"])
        self.assertIn("(1D6+13)×5", kw["content"])
        self.assertEqual(kw["view"].roll_button.label, "Roll anyway")
        self.assertIsNone(self.inv(inv_id).characteristics.get("DEX"))
        # Archetype button -> archetype step
        _, _, kw = self.click(panel.archetype_button.callback)
        view = kw["view"]
        self.assertIsInstance(view, P.ArchetypeStepView)
        self.assertEqual(len(view.arch_select.options), 22)
        adv = [o for o in view.arch_select.options if o.value == "adventurer"][0]
        self.assertEqual(adv.description, "Core characteristic: DEX or APP")
        # preview Adventurer: skills, talent rule, suggested occupations; two core buttons
        _, _, kw = self.click(view.show, "archetype", None, )
        _, _, kw = self.click(lambda it: view.show(it, "archetype", preview="adventurer"))
        names = [f.name for f in kw["embed"].fields]
        self.assertIn("Archetype skills (100 bonus points)", names)
        self.assertIn("Suggested occupations", names)
        self.assertIn("Fighting (any)", kw["embed"].fields[1].value)
        self.assertEqual([b.label for b in kw["view"].core_buttons],
                         ["Adventurer with core DEX", "Adventurer with core APP"])
        self.assertIsNone(self.inv(inv_id).archetype_key)          # a preview saves nothing
        _, _, kw = self.click(kw["view"].take, "adventurer", "DEX")
        self.assertIn("Archetype set: **Adventurer**, core characteristic **DEX**", kw["content"])
        self.assertIsNotNone(kw["view"].roll_button)               # characteristics still missing
        # roll from the archetype step: DEX is the core (70-95), Luck (2D6+6)x5 (40-90)
        _, _, kw = self.click(kw["view"]._roll)
        inv = self.inv(inv_id)
        self.assertTrue(70 <= inv.characteristics["DEX"] <= 95)
        self.assertTrue(40 <= inv.luck <= 90)
        self.assertIn("(1D6+13)×5 (core)", kw["content"])
        self.assertIn("**Luck** {} = (2D6+6)×5".format(inv.luck), kw["content"])
        tal = kw["view"]
        self.assertIsInstance(tal, P.TalentsStepView)
        self.assertIn("Chosen: **0 of 2**", kw["embed"].description)
        self.assertIn("0 of 2 pulp talents chosen", kw["embed"].description)
        # talents from two tables (1.8)
        _, _, kw = self.click(tal.save_table, "physical", ["keen_vision"])
        self.assertIn("Talents saved: Keen Vision", kw["content"])
        _, _, kw = self.click(kw["view"].save_table, "mental", ["resilient"])
        self.assertIn("Chosen: **2 of 2**", kw["embed"].description)
        self.assertNotIn("pulp talents chosen", kw["embed"].description)
        # resume: the next step is the occupation; Pulp occupations come first (1.11)
        _, _, kw = self.click(kw["view"].next_button.callback)
        occ_view = kw["view"]
        self.assertIsInstance(occ_view, OccupationStepView)
        self.assertIn("[Pulp]", occ_view.sel.options[0].label)
        self.assertTrue(hasattr(occ_view, "pulp_nav"))
        occ_id = self._occupation_id("pulp_archaeologist")
        _, _, kw = self.click(occ_view.choose, occ_id, False)
        # lane S: the occupation's Language (Other) is the first choice group, named (saved at once)
        self.assertIsInstance(kw["view"], ChoiceSpecView)
        _, _, kw = self.click(kw["view"].named, "Latin")
        self.assertIsInstance(kw["view"], ChoicesStepView)
        _, _, kw = self.click(kw["view"].apply_pick, "astronomy")
        alloc = kw["view"]
        self.assertIsInstance(alloc, AllocationStepView)
        desc = kw["embed"].description
        self.assertIn("**Archetype:** 0/100 used · **100 left**", desc)
        self.assertIn("for Adventurer's skills only", desc)
        self.assertIn(f"EDU×4 = {inv.characteristics['EDU'] * 4}", desc)        # occupations.json: EDU x 4
        # archetype points: only the archetype's skills, three budgets apart (1.13)
        arch_btn = [c for c in alloc.children if getattr(c, "label", "") == "Archetype points"][0]
        _, _, kw = self.click(arch_btn.callback)
        ap = kw["view"]
        self.assertIsInstance(ap, P.ArchetypePointsView)
        self.assertEqual(ap.keys, ["climb", "diving", "drive_auto", "first_aid", "axe"])
        modal = self.build(lambda: P.ArchetypePointsModal(ap))
        self.assertIn("100 left", modal.title)
        set_input(modal.inputs["climb"][0], "60")
        set_input(modal.inputs["first_aid"][0], "40")
        for k in ("diving", "drive_auto", "axe"):
            set_input(modal.inputs[k][0], "")
        it = fake_interaction(ALICE)
        self.arun(modal.on_submit(it))
        kw = it.response.calls[0][2]
        self.assertIn("Climb: archetype 0 → 60 (skill now 80)", kw["content"])    # base 20 + 60
        self.assertIn("Archetype points left: 0.", kw["content"])
        self.assertIn("**Archetype:** 100/100 used · **0 left**", kw["embed"].description)
        # Credit Rating, then review: three budgets, warnings, two-click finish with unspent points
        it = fake_interaction(ALICE)
        self.arun(self.sub("allocate").callback(self.cog, it, "credit_rating", 20, None, str(inv_id)))
        self.assertIn("**Archetype:** 100/100 used", it.response.calls[0][1][0])
        embed, review = self.step(inv_id, "review")
        self.assertIsInstance(review, ReviewStepView)
        self.assertTrue(any(f.name == "Pulp hero" and "Adventurer (DEX)" in f.value and "Keen Vision" in f.value
                            for f in embed.fields))
        self.assertIn("Passes the occupation and skill-point rules", embed.description)   # notes: amber (U4)
        _, _, kw = self.click(review._finish)
        self.assertIn("Click again", kw["content"])
        _, _, kw = self.click(kw["view"]._finish)
        self.assertIsInstance(kw["view"], EditorView)
        self.assertIn("is created", kw["content"])
        sheet = kw["embed"]
        check_embed_limits(self, sheet)
        self.assertIn("Pulp hero", sheet.description)
        self.assertIn("archetype **Adventurer** (core characteristic DEX)", sheet.description)
        fields = {f.name: f.value for f in sheet.fields}
        con, siz = FULL["CON"], FULL["SIZ"]
        self.assertIn("Talents (2)", fields)
        self.assertIn("**Keen Vision** 🤖: Bonus die on Spot Hidden rolls.", fields["Talents (2)"])   # lane T1 marks
        inv = self.inv(inv_id)
        self.assertIn(f"HP rule: double hit points (Pulp): (CON {inv.characteristics['CON']} + SIZ "
                      f"{inv.characteristics['SIZ']}) ÷ 5 = **{(inv.characteristics['CON'] + inv.characteristics['SIZ']) // 5}**",
                      fields["Status"])
        self.assertIn(f"**Luck** {inv.luck}", fields["Status"])
        self.assertEqual(sheet.footer.text, f"Hero #{inv_id} · Pulp Cthulhu")
        # finished hero: no Archetype/Talents/ruleset buttons; Pulp options stay
        children = set(kw["view"].children)
        self.assertIn(kw["view"].pulp_options_button, children)
        self.assertNotIn(kw["view"].archetype_button, children)
        self.assertNotIn(kw["view"].rules_button, children)

    def _occupation_id(self, key):
        with self.svc() as conn:
            return conn.execute("SELECT occupation_id FROM occupations WHERE key=?", (key,)).fetchone()[0]

    # --- standard 7e unchanged -----------------------------------------------------------------
    def test_standard_7e_creation_shows_no_pulp_controls(self):
        """Item 2 and 'existing behaviour unchanged': a 7e draft gets only the ruleset switch; the
        creation steps, budgets, tables and sheet carry nothing Pulp."""
        from apps.discord_bot.creation_views import AllocationStepView
        from cocbot.characters.service import CharacterError
        kw = self.create("Ada", "coc7e")
        panel, inv_id = kw["view"], kw["view"].inv.id
        children = set(panel.children)
        self.assertIn(panel.rules_button, children)
        self.assertEqual(panel.rules_button.label, "Rules")              # short for a phone (lane U, U2)
        for b in (panel.archetype_button, panel.talents_button, panel.pulp_options_button):
            self.assertNotIn(b, children)
        _, _, kw = self.click(panel.roll_button.callback)           # no archetype question
        self.assertIn("standard method", kw["content"])
        inv = self.inv(inv_id)
        for k in ("STR", "CON", "DEX", "APP", "POW"):
            self.assertTrue(15 <= inv.characteristics[k] <= 90)
        embed, view = self.step(inv_id, "occupation")
        self.assertFalse(hasattr(view, "pulp_nav"))
        self.assertEqual(len([c for c in view.children if c.row == 4]), 5)
        self.assertFalse(any("[Pulp]" in o.label for o in view.sel.options))
        with self.svc() as conn:
            from cocbot.occupations.service import CreationService
            svc = CreationService(conn)
            svc.set_occupation(ALICE, inv_id, "accountant")
            svc.set_pick(ALICE, inv_id, 6, 0, "psychology")
            svc.set_pick(ALICE, inv_id, 6, 1, "charm")
        embed, alloc = self.step(inv_id, "allocation")
        self.assertIsInstance(alloc, AllocationStepView)
        self.assertNotIn("Archetype", embed.description)
        self.assertFalse(any(getattr(c, "label", "") == "Archetype points" for c in alloc.children))
        self.assertNotIn("Arc", embed.fields[0].value)
        for step in ("archetype", "talents"):
            with self.assertRaises(CharacterError):
                self.step(inv_id, step)
        embed, review = self.step(inv_id, "review")
        self.assertFalse(any(f.name == "Pulp hero" for f in embed.fields))
        from apps.discord_bot.views import render_panel
        sheet, _ = self.build(lambda: render_panel(self.ctx(), inv_id))
        self.assertNotIn("Pulp", sheet.description)
        self.assertEqual(sheet.footer.text, f"Investigator #{inv_id} · CoC 7e")
        self.assertFalse(any(f.name.startswith("Talents") for f in sheet.fields))

    # --- ruleset switch and Pulp options -------------------------------------------------------
    def test_ruleset_switch_confirmation_says_what_changes(self):
        """Item 1, updated by the integration pass for fix round FX2: the switch (service switch_ruleset)
        clears everything that depends on the ruleset, so the confirmation names the rule changes
        (HP ÷ 5 against ÷ 10, docs/PULP.md 1.7; Luck dice 3D6x5 / (2D6+6)x5, 1.5) and what the switch
        clears for this hero (preview_switch_ruleset), and the result lists what was cleared. Before FX2 it showed this hero's HP 12 → 24 and kept
        the characteristics; those values are now cleared, so no HP number is promised."""
        from apps.discord_bot.pulp_creation_views import RulesetView
        kw = self.create("Ada", "coc7e")
        inv_id = kw["view"].inv.id
        with self.svc() as conn:
            from cocbot.characters.service import InvestigatorService
            InvestigatorService(conn).set_characteristics(ALICE, inv_id, FULL)
        from apps.discord_bot.views import render_panel
        panel = self.build(lambda: render_panel(self.ctx(), inv_id)[1])
        _, _, kw = self.click(panel.rules_button.callback)
        view = kw["view"]
        self.assertIsInstance(view, RulesetView)
        desc = kw["embed"].description
        self.assertIn("Hit points are doubled: (CON + SIZ) ÷ 5 instead of ÷ 10", desc)
        self.assertIn("Luck is rolled (2D6+6)×5 instead of 3D6×5", desc)
        self.assertIn("archetype", desc)
        self.assertIn("talents", desc)
        self.assertIn("**The switch clears:** characteristics, Luck", desc)       # this hero's, from the preview
        self.assertNotIn("its choices and skill points", desc)                     # no occupation to lose
        _, _, kw = self.click(view._cancel)                          # cancel changes nothing
        self.assertEqual(self.inv(inv_id).ruleset, "coc7e")
        self.assertEqual(self.inv(inv_id).characteristics["STR"], 60)
        _, _, kw = self.click(view._confirm)
        self.assertIn("Rules are now **Pulp Cthulhu**", kw["content"])
        self.assertIn("Cleared: characteristics, Luck", kw["content"])
        inv = self.inv(inv_id)
        self.assertEqual((inv.ruleset, inv.characteristics["STR"], inv.luck), ("pulp", None, None))
        self.assertIn(kw["view"].archetype_button, set(kw["view"].children))
        # back to 7e from the Pulp options screen: nothing held any more, so nothing is listed as cleared
        _, _, kw = self.click(kw["view"].pulp_options_button.callback)
        _, _, kw = self.click(kw["view"].switch_button.callback)
        self.assertIn("Hit points: (CON + SIZ) ÷ 10", kw["embed"].description)
        self.assertIn("Archetypes, talents and the psychic skills are not used; Lore needs the Keeper's agreement",
                      kw["embed"].description)                   # lane S: Lore is a standard skill
        self.assertIn("The switch clears nothing", kw["embed"].description)
        _, _, kw = self.click(kw["view"]._confirm)
        self.assertEqual(self.inv(inv_id).ruleset, "coc7e")
        self.assertNotIn("Cleared", kw["content"])

    def test_low_pulp_switch_shows_the_rule_and_its_arithmetic(self):
        """Item 2: docs/PULP.md 1.7 (double: (55+65)/5 = 24) and 1.19 (low pulp: (55+65)/10 = 12)."""
        from apps.discord_bot.pulp_creation_views import PulpOptionsView, render_options
        inv_id = self.pulp_hero(archetype="beefcake")
        embed, view = self.build(lambda: render_options(self.ctx(), inv_id))
        self.assertIsInstance(view, PulpOptionsView)
        self.assertIn("(CON 55 + SIZ 65) ÷ 5 = **24**", embed.description)
        self.assertEqual(view.low_button.label, "Use low-pulp hit points")
        _, _, kw = self.click(view._toggle_low)
        self.assertIn("HP max 24 → 12", kw["content"])
        self.assertIn("(CON 55 + SIZ 65) ÷ 10 = **12**", kw["embed"].description)
        self.assertTrue(self.inv(inv_id).low_pulp_hp)
        self.assertEqual(kw["view"].low_button.label, "Use double hit points")
        # a finished hero: the switch is the Keeper's (fix round FX8: drafts only)
        with self.svc() as conn:
            from cocbot.characters.service import InvestigatorService
            InvestigatorService(conn).finalize(ALICE, inv_id)
        embed, view = self.build(lambda: render_options(self.ctx(), inv_id, in_campaign=True))
        self.assertTrue(view.low_button.disabled)

    # --- characteristics ----------------------------------------------------------------------
    def test_characteristic_forms_show_the_pulp_dice_and_quick_fire_hint(self):
        """Items 2 and 7: docs/PULP.md 1.3 (core (1D6+13)x5), 1.5 (Luck (2D6+6)x5), 1.18 (90; 80 70 60 60 50 50 40).
        A 7e form keeps its labels."""
        from apps.discord_bot.views import CharacteristicsModal
        inv_id = self.pulp_hero(chars=False, archetype="beefcake")     # core STR
        inv = self.inv(inv_id)
        m = self.build(lambda: CharacteristicsModal(self.ctx(), inv, ("STR", "CON", "SIZ", "DEX", "APP")))
        self.assertEqual(m.inputs["STR"].label, "STR core (roll: (1D6+13)×5)")
        self.assertEqual(m.inputs["STR"].placeholder, "0-99 · quick-fire value: 90")
        self.assertEqual(m.inputs["CON"].label, "CON (Pulp roll: 3D6×5)")
        self.assertEqual(m.inputs["CON"].placeholder, "0-99 · quick-fire values: 80, 70, 60, 60, 50, 50, 40")
        m = self.build(lambda: CharacteristicsModal(self.ctx(), inv, ("INT", "POW", "EDU", "LUCK")))
        self.assertEqual(m.inputs["LUCK"].label, "Luck (Pulp roll: (2D6+6)×5)")
        self.assertEqual(m.inputs["EDU"].label, "EDU (Pulp roll: (2D6+6)×5)")
        for lang in LANGS:
            mm = self.build(lambda: CharacteristicsModal(self.ctx(lang), inv, ("INT", "POW", "EDU", "LUCK")))
            for ti in mm.inputs.values():
                self.assertLessEqual(len(ti.label), 45)
                self.assertLessEqual(len(ti.placeholder or ""), 100)
        kw = self.create("Bram", "coc7e")
        seven = kw["view"].inv
        m = self.build(lambda: CharacteristicsModal(self.ctx(), seven, ("INT", "POW", "EDU", "LUCK")))
        self.assertEqual(m.inputs["LUCK"].label, "Luck (RAW roll: 3D6×5)")
        self.assertEqual(m.inputs["LUCK"].placeholder, "0-99")

    def test_archetype_after_rolling_offers_to_reroll_just_the_core(self):
        """Item 8 (lane B2 F3): characteristics filled first; choosing the archetype says so and re-rolls
        only the core: die 4 gives (4+13)x5 = 85 (docs/PULP.md 1.3)."""
        from apps.discord_bot import pulp_creation_views as P
        inv_id = self.pulp_hero()                                   # DEX 50, no archetype
        embed, view = self.step(inv_id)                             # resumes at the archetype step
        self.assertIsInstance(view, P.ArchetypeStepView)
        _, _, kw = self.click(view.take, "adventurer", "DEX")
        self.assertIn("**DEX** (50) was not rolled as the core characteristic", kw["embed"].description)
        view = kw["view"]
        self.assertEqual(view.reroll_button.label, "Re-roll DEX only")
        self.assertEqual(view.keep_button.label, "Keep DEX 50")
        before = self.inv(inv_id).characteristics
        with mock.patch.object(P, "make_rng", lambda: SeqRandom([4])):
            _, _, kw = self.click(view._reroll)
        after = self.inv(inv_id).characteristics
        self.assertEqual(after["DEX"], 85)
        self.assertIn("50 → **85**", kw["content"])
        self.assertEqual({k: v for k, v in after.items() if k != "DEX"}, {k: v for k, v in before.items() if k != "DEX"})
        self.assertIsInstance(kw["view"], P.TalentsStepView)

    # --- talents --------------------------------------------------------------------------------
    def test_talent_screen_tables_required_talent_and_random_roll(self):
        """Item 2: four tables of ten (docs/PULP.md 1.8), Cold Blooded must take Hardened (1.9), random
        roll D4 then D10: (1,1) Keen Vision, (2,2) Resilient (talents.json), with a confirmation."""
        from apps.discord_bot import pulp_creation_views as P
        inv_id = self.pulp_hero(archetype="cold_blooded")
        embed, view = self.step(inv_id, "talents")
        self.assertEqual(list(view.table_selects), ["physical", "mental", "combat", "miscellaneous"])
        for sel in view.table_selects.values():
            self.assertEqual(len(sel.options), 10)
        self.assertIn("Must include: Hardened.", embed.description)
        self.assertIn("This archetype requires the Hardened talent.", embed.description)
        # problems the service reports are shown: three talents when two are allowed
        _, _, kw = self.click(view.save_table, "physical", ["keen_vision", "night_vision"])
        self.assertIn("Chosen: **2 of 2**", kw["embed"].description)
        self.assertIn("This archetype requires the Hardened talent.", kw["embed"].description)
        it = fake_interaction(ALICE)
        self.arun(kw["view"].save_table(it, "combat", ["hardened"]))
        self.assertIn("At most 2 talents may be chosen", it.response.calls[0][1][0])
        with self.svc() as conn:
            self.assertEqual(P.creation_talents(conn, inv_id), ["keen_vision", "night_vision"])   # nothing saved
        # random roll fills only the open places (fix round FX9): none open here, so clear first
        view = kw["view"]
        self.assertTrue(view.random_button.disabled)
        _, _, kw = self.click(view.save, [])
        self.assertEqual(kw["view"].random_button.label, "Roll randomly (2 left)")
        with mock.patch.object(P, "make_rng", lambda: SeqRandom([1, 1, 2, 2])):
            _, _, kw = self.click(kw["view"]._random)
        self.assertIn("D4 1 (Physical), D10 1 → **Keen Vision**", kw["content"])
        self.assertIn("D4 2 (Mental), D10 2 → **Resilient**", kw["content"])
        with self.svc() as conn:
            self.assertEqual(P.creation_talents(conn, inv_id), ["keen_vision", "resilient"])
        self.assertIn("This archetype requires the Hardened talent.", kw["embed"].description)

    # --- review problems ----------------------------------------------------------------------
    def test_review_lists_every_pulp_problem(self):
        """Item 3: missing archetype, talent count and Lore without its talent (docs/PULP.md 1.2, 1.8, 1.17)."""
        from cocbot.occupations.service import CreationService
        inv_id = self.pulp_hero()
        with self.svc() as conn:
            svc = CreationService(conn)
            svc.set_occupation(ALICE, inv_id, "pulp_archaeologist")
            svc.set_pick(ALICE, inv_id, 7, 0, "astronomy")
            from cocbot.specializations import ensure       # lane S: the points go on a Lore specialization
            svc.allocate(ALICE, inv_id, ensure(conn, "lore", "Dream"), interest_points=20)
        embed, review = self.step(inv_id, "review")
        d = embed.description
        self.assertIn("Choose an archetype and its core characteristic.", d)
        self.assertIn("0 of 2 pulp talents chosen.", d)
        self.assertIn("Lore (Dream) has points but needs the Lore talent", d)
        self.assertTrue(review.finish_btn.disabled)
        self.assertIn("**Archetype:** —", d)
        zh, _ = self.step(inv_id, "review", lang="zh")
        self.assertIn("请选择原型及其核心属性", zh.description)

    # --- Pulp-only skills ---------------------------------------------------------------------
    def test_pulp_only_skills_offered_to_pulp_heroes_only(self):
        """Item 5: Lore and the psychic skills (docs/PULP.md 1.16) in /character skill and the pickers."""
        from cocbot.occupations.service import CreationService
        pulp_id = self.pulp_hero()
        it = fake_interaction(ALICE)
        it.namespace = SimpleNamespace(investigator=str(pulp_id))
        keys = [c.value for c in self.arun(self.cog.skill_autocomplete(it, "lore"))]
        self.assertIn("lore", keys)
        keys = [c.value for c in self.arun(self.cog.skill_autocomplete(it, "tele"))]
        self.assertIn("telekinesis", keys)
        kw = self.create("Bram", "coc7e")
        seven_id = kw["view"].inv.id
        it = fake_interaction(ALICE)
        it.namespace = SimpleNamespace(investigator=str(seven_id))
        # lane S: Lore is an uncommon standard skill (migration 104), offered to everyone
        self.assertIn("lore", [c.value for c in self.arun(self.cog.skill_autocomplete(it, "lore"))])
        self.assertNotIn("telekinesis", [c.value for c in self.arun(self.cog.skill_autocomplete(it, "tele"))])
        with self.svc() as conn:
            from cocbot.characters.service import InvestigatorService
            InvestigatorService(conn).set_characteristics(ALICE, seven_id, FULL)
            CreationService(conn).set_occupation(ALICE, seven_id, "accountant")
            CreationService(conn).set_occupation(ALICE, pulp_id, "pulp_archaeologist")
        for inv_id, expected in ((seven_id, False), (pulp_id, True)):
            _, view = self.step(inv_id, "allocation", picking=True, query="tele")
            offered = [o.value for o in getattr(view, "skill_select", SimpleNamespace(options=[])).options]
            self.assertEqual("telekinesis" in offered, expected, inv_id)

    # --- resume ---------------------------------------------------------------------------------
    def test_resume_follows_the_book_order(self):
        """Item 3: archetype, characteristics, talents, occupation (docs/PULP.md 1.1)."""
        from apps.discord_bot import pulp_creation_views as P
        from apps.discord_bot.creation_views import OccupationStepView, open_creation
        inv_id = self.pulp_hero(chars=False)
        self.assertIsInstance(self.step(inv_id)[1], P.ArchetypeStepView)
        with self.svc() as conn:
            from cocbot.pulp.service import PulpService
            PulpService(conn).set_archetype(ALICE, inv_id, "beefcake")
        it = fake_interaction(ALICE)
        self.arun(open_creation(it, self.ctx(), inv_id))
        self.assertIn("**Roll**", it.response.calls[0][1][0])            # the editor's Roll button (lane U, U2)
        with self.svc() as conn:
            from cocbot.characters.service import InvestigatorService
            InvestigatorService(conn).set_characteristics(ALICE, inv_id, FULL)
        self.assertIsInstance(self.step(inv_id)[1], P.TalentsStepView)
        with self.svc() as conn:
            from cocbot.pulp.service import PulpService
            PulpService(conn).set_creation_talents(ALICE, inv_id, ["keen_vision", "resilient"])
        self.assertIsInstance(self.step(inv_id)[1], OccupationStepView)

    # --- ownership ----------------------------------------------------------------------------
    def test_every_new_view_and_modal_refuses_other_users(self):
        from apps.discord_bot import pulp_creation_views as P
        from apps.discord_bot.views import BioModal
        from cocbot.occupations.service import CreationService
        inv_id = self.pulp_hero(archetype="adventurer", core="DEX", talents=("keen_vision", "resilient"))
        with self.svc() as conn:
            CreationService(conn).set_occupation(ALICE, inv_id, "pulp_archaeologist")
        views = [self.step(inv_id, "archetype")[1], self.step(inv_id, "talents")[1],
                 self.step(inv_id, "allocation", screen="archetype")[1],
                 self.build(lambda: P.render_options(self.ctx(), inv_id))[1],
                 self.build(lambda: P.render_ruleset(self.ctx(), inv_id))[1]]
        ap = views[2]
        modals = [self.build(lambda: P.ArchetypePointsModal(ap)),
                  self.build(lambda: BioModal(self.ctx(), None, from_panel=False, ruleset="pulp"))]
        for v in views:
            with self.subTest(view=type(v).__name__):
                it = fake_interaction(BOB)
                self.assertFalse(self.arun(v.interaction_check(it)))
                self.assertTrue(it.response.calls[0][2]["ephemeral"])
                self.assertTrue(self.arun(v.interaction_check(fake_interaction(ALICE))))
        for m in modals:
            with self.subTest(modal=type(m).__name__):
                self.assertFalse(self.arun(m.interaction_check(fake_interaction(BOB))))
                self.assertTrue(self.arun(m.interaction_check(fake_interaction(ALICE))))
        # the services refuse another user's hero too
        from apps.discord_bot.views import Ctx
        bob_view = self.build(lambda: P.TalentsStepView(Ctx(self.db, BOB, GUILD), inv_id, [], 2))
        it = fake_interaction(BOB)
        self.arun(bob_view.save(it, ["keen_vision"]))
        self.assertIn("not found", it.response.calls[0][1][0].lower())

    # --- limits and both languages ------------------------------------------------------------
    def test_every_new_screen_within_limits_in_every_language(self):
        """Items 2-4 and 6: Discord limits for every archetype preview, the talent, archetype-point,
        options and ruleset screens, in English, Chinese and both; Chinese text present in zh."""
        from apps.discord_bot import pulp_creation_views as P
        from cocbot.occupations.service import CreationService
        from cocbot.pulp import data
        inv_id = self.pulp_hero(archetype="adventurer", core="DEX", talents=("keen_vision", "resilient"))
        with self.svc() as conn:
            CreationService(conn).set_occupation(ALICE, inv_id, "pulp_archaeologist")
        for lang in LANGS:
            screens = [self.step(inv_id, "archetype", lang=lang, preview=k) for k in data.archetypes()]
            screens += [self.step(inv_id, "archetype", lang=lang, reroll=("DEX",)),
                        self.step(inv_id, "archetype", lang=lang, reroll=("DEX", "APP"), previous_core="APP"),
                        self.step(inv_id, "talents", lang=lang),
                        self.step(inv_id, "occupation", lang=lang),
                        self.step(inv_id, "choices", lang=lang),
                        self.step(inv_id, "allocation", lang=lang),
                        self.step(inv_id, "allocation", lang=lang, picking=True),
                        self.step(inv_id, "allocation", lang=lang, screen="interest"),
                        self.step(inv_id, "review", lang=lang)]
            screens += [self.step(inv_id, "allocation", lang=lang, screen="archetype", apage=p) for p in range(6)]
            screens += [self.build(lambda: P.render_options(self.ctx(lang), inv_id)),
                        self.build(lambda: P.render_ruleset(self.ctx(lang), inv_id))]
            for embed, view in screens:
                with self.subTest(lang=lang, view=type(view).__name__, title=embed.title):
                    check_embed_limits(self, embed)
                    check_view_limits(self, view)
                    if lang == "zh":
                        self.assertTrue(CJK.search(embed.description or ""), embed.title)
                    if lang == "en":           # an English-language user sees no Chinese on any screen
                        for text in screen_texts(embed, view):
                            self.assertIsNone(CJK.search(text), text)
            ap = screens[-3][1]
            modal = self.build(lambda: P.ArchetypePointsModal(ap))
            self.assertLessEqual(len(modal.children), 5)
            self.assertLessEqual(len(modal.title), 45)
            for ti in modal.children:
                self.assertLessEqual(len(ti.label), 45)
        # the archetype-point pages cover the archetype's 27 skills (archetypes.json, groups expanded) but for
        # Language, Pilot and Survival, which since lane S are named first: 24 rows on 5 pages, 3 add buttons
        _, ap = self.step(inv_id, "allocation", screen="archetype", apage=5)
        self.assertEqual(ap.keys, ["mechanical_repair", "ride", "stealth", "swim"])
        self.assertEqual(len(ap.add_buttons), 3)

    def test_sheet_with_four_talents_an_insane_talent_and_many_skills_fits(self):
        """Item 4: a hero holding four talents (docs/PULP.md 1.20 high pulp), an insane talent (3.3) and
        many skills stays inside the embed limits in every language."""
        from apps.discord_bot.views import render_panel
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        inv_id = self.pulp_hero(archetype="adventurer", core="DEX",
                                talents=("keen_vision", "resilient", "hardened", "lucky"))
        with self.svc() as conn:
            # seeded directly: since CX6 a draft gets no talent outside the Talents step, but the sheet must still fit
            from cocbot.db import repo_investigators as repo
            repo.add_talent(conn, inv_id, "insane_strength", "insane", "insanity")
            conn.commit()
            svc = InvestigatorService(conn)
            from cocbot.specializations import is_family       # lane F (F3): a family's own skill takes no value
            for key in [r[0] for r in conn.execute("SELECT key FROM skill_defs ORDER BY key") if not is_family(r[0])][:70]:
                svc.set_skill(ALICE, inv_id, key, 55)
        for lang in LANGS:
            embed, view = self.build(lambda: render_panel(self.ctx(lang), inv_id))
            with self.subTest(lang=lang):
                check_embed_limits(self, embed)
                check_view_limits(self, view)
                talents = [f for f in embed.fields if f.name.startswith(("Talents", "天赋"))][0]
                for name in ("Keen Vision", "Resilient", "Hardened", "Lucky", "Insane strength"):
                    self.assertEqual(talents.value.count(f"**{name}**"), 1, name)
                self.assertIn("🌀", talents.value)
                self.assertIn("5", talents.name)

    def test_cx15_talents_step_shows_a_required_talent_only_when_one_is_allowed(self):
        """CX15: the screen and the creation check use one rule (rules.required_talents). Cold Blooded
        (Hardened required, docs/PULP.md 1.9) with 0 allowed shows no requirement; planted: set to 0 after
        holding 2; control: 1 allowed shows it."""
        from cocbot.characters.service import InvestigatorService
        inv_id = self.pulp_hero(archetype="cold_blooded", talents=("hardened", "keen_vision"))
        for n, shown in ((0, False), (1, True)):
            with self.svc() as conn:
                InvestigatorService(conn).set_talents_allowed(ALICE, inv_id, n)
            for lang in LANGS:
                embed, _ = self.step(inv_id, "talents", lang=lang)
                with self.subTest(n=n, lang=lang):
                    from cocbot.i18n import render
                    self.assertEqual(render("pc_talent_required", lang, list="Hardened") in embed.description, shown)

    def test_catalogue_calls_pass_the_hero_ruleset(self):
        """Item 8 (lane B2 F4): occupation autocomplete and /character occupation see Pulp occupations
        for a Pulp hero only (docs/PULP.md 1.11)."""
        pulp_id = self.pulp_hero()
        it = fake_interaction(ALICE)
        it.namespace = SimpleNamespace(investigator=str(pulp_id))
        found = [c.name for c in self.arun(self.cog.occupation_autocomplete(it, "archaeologist"))]
        self.assertTrue(any("[Pulp]" in n for n in found), found)
        kw = self.create("Bram", "coc7e")
        it = fake_interaction(ALICE)
        it.namespace = SimpleNamespace(investigator=str(kw["view"].inv.id))
        found = [c.name for c in self.arun(self.cog.occupation_autocomplete(it, "archaeologist"))]
        self.assertFalse(any("[Pulp]" in n for n in found), found)
        it = fake_interaction(ALICE)
        self.arun(self.sub("occupation").callback(self.cog, it, "pulp_archaeologist", str(pulp_id)))
        self.assertIn("Occupation set to", it.response.calls[0][2]["content"])


class CatalogueKeyTests(unittest.TestCase):
    def test_every_new_key_renders_in_both_languages(self):
        """Item 6: every lane C1 catalogue key has English and Chinese text with the same placeholders,
        and renders in en, zh and both (the rule tests/test_m2_ux.py applies to the whole catalogue)."""
        import string
        from cocbot.i18n import CATALOG, render
        keys = [k for k in CATALOG if k.startswith("pc_")]
        self.assertGreaterEqual(len(keys), 100)
        for code in keys:
            en, zh = CATALOG[code]
            with self.subTest(code=code):
                fe = {f for _, f, _, _ in string.Formatter().parse(en) if f}
                fz = {f for _, f, _, _ in string.Formatter().parse(zh) if f}
                self.assertEqual(fe, fz)
                for lang in LANGS:
                    self.assertTrue(render(code, lang, **{f: "X" for f in fe}))

    def test_every_key_used_by_the_new_code_exists(self):
        import pathlib
        from cocbot.i18n import CATALOG
        root = pathlib.Path(__file__).resolve().parents[1]
        used = set()
        for rel in ("apps/discord_bot/pulp_creation_views.py", "apps/discord_bot/views.py",
                    "cocbot/ui/sheet_text.py", "cocbot/ui/creation_text.py"):
            used |= set(re.findall(r'"(pc_[a-z0-9_]+)"', (root / rel).read_text(encoding="utf-8")))
        dynamic = {f"pc_table_{t}" for t in ("physical", "mental", "combat", "miscellaneous")} | {
            f"pc_group_{g}" for g in ("combat", "shooting", "craft", "science", "psychic")}
        missing = sorted((used | dynamic) - set(CATALOG))
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
