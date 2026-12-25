"""Pulp hero creation in Discord: mocked interactions against a real temporary database.

Expected values come from docs/PULP.md (cited per test) and the data files under data/pulp/;
Discord's limits are the API's published limits (25 options, 5 rows, 5 inputs, 100-character
option text, 80-character button labels, 45-character input labels, 1024-character fields,
6000-character embeds, 2000-character messages).
"""
import asyncio
import json
import os
import re
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.helpers import SeqRandom
from tests.fakes import HAVE_DISCORD, visible_reply, as_discord, fake_interaction, set_input

if HAVE_DISCORD:
    from engine.discord.bot import GameBot, register_commands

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

    def arun(self, coro):
        return self.loop.run_until_complete(coro)

    def build(self, factory):
        async def _make():
            return factory()
        return self.arun(_make())

    def sub(self, name):
        return self.cog.app_command.get_command(name)

    def ctx(self, lang="en", user=ALICE):
        from apps.discord_bot.posts.panels import Ctx
        return Ctx(self.db, user, GUILD, lang)

    def create(self, name, ruleset=None, user=ALICE):
        from discord import app_commands
        from apps.discord_bot.sheet.editor import CreateModal
        it = fake_interaction(user)
        choice = None if ruleset is None else app_commands.Choice(name=ruleset, value=ruleset)
        self.arun(self.sub("create").callback(self.cog, it, choice))
        kind, (modal,), _ = it.response.calls[0]
        self.assertEqual(kind, "send_modal")
        self.assertIsInstance(modal, CreateModal)
        set_input(modal.name_input, name)
        for ti in (modal.occupation_input, modal.age_input, modal.residence_input, modal.birthplace_input):
            set_input(ti, "")
        submit = fake_interaction(user)
        self.arun(modal.on_submit(submit))
        _, _, kw = submit.response.calls[0]
        return kw

    def svc(self):
        from engine.storage.connection import get_conn
        return get_conn(self.db)

    def inv(self, inv_id, user=ALICE):
        from cocbot.characters.service import InvestigatorService
        with self.svc() as conn:
            return InvestigatorService(conn).get(user, inv_id)

    def click(self, callback, *args):
        it = fake_interaction(ALICE)
        from tests.fakes import editor_press
        editor_press(it, callback, self.db)
        self.arun(as_discord(callback, it, *args))
        return visible_reply(it)

    def step(self, inv_id, step=None, lang="en", **state):
        from apps.discord_bot.creation.creation_views import render_step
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

    # --- /character create ruleset ------------------------------------------------------
    def test_create_with_ruleset_says_which_rules(self):
        """The ruleset option, the default when omitted, and the created message.
        A Pulp hero opens on the Archetype step, a 7e investigator on the sheet editor."""
        from apps.discord_bot.creation.pulp_creation_views import ArchetypeStepView
        kw = self.create("Ada", "pulp")
        self.assertIsInstance(kw["view"], ArchetypeStepView)
        self.assertTrue(self.inv(kw["view"].investigator_id).is_pulp)
        self.assertIn("Rules: **Pulp Cthulhu**", kw["content"])
        self.assertIn("Choose an archetype", kw["content"])
        kw = self.create("Bram", "coc7e")
        self.assertFalse(self.inv(kw["view"].viewer.character).is_pulp)
        self.assertIn("Rules: **Call of Cthulhu 7e**", kw["content"])
        kw = self.create("Cleo")                                   # omitted: default_ruleset() (coc7e here)
        self.assertEqual(self.inv(kw["view"].viewer.character).ruleset, "coc7e")
        with mock.patch.dict(os.environ, {"COC_DEFAULT_RULESET": "pulp"}):
            kw = self.create("Dora")
        self.assertEqual(self.inv(kw["view"].investigator_id).ruleset, "pulp")

    # --- full Pulp creation through the views ---------------------------------------------------
    def test_step_menu_explains_why_it_stayed_on_occupation(self):
        iid = self.pulp_hero()
        for lang, target, words in (("en", "review", "Choose an occupation first."),
                                    ("zh", "allocation", "请先选择职业。")):
            with self.subTest(target=target):
                menu = self.step(iid, "occupation", lang)[1].pulp_nav
                menu._values = [target]
                result = self.click(menu.callback)[2]
                self.assertEqual(result["view"].drawn[0], "occupation")
                self.assertEqual(result["content"], words)

    def test_full_pulp_creation_through_the_views(self):
        """Create -> archetype -> roll -> talents -> occupation -> choices -> three budgets -> review -> sheet.
        Expected values: docs/PULP.md 1.1-1.3, 1.5, 1.7, 1.8, 1.11, 1.13; archetypes.json (Adventurer:
        DEX or APP, 100 points); talents.json; occupations.json (Pulp Archaeologist: EDU x 4, Credit 10-40)."""
        from apps.discord_bot.creation import pulp_creation_views as P
        from apps.discord_bot.creation.archetype_points_views import ArchetypePointsModal, ArchetypePointsView
        from apps.discord_bot.creation.points_views import AllocationStepView
        from apps.discord_bot.creation.review_views import ReviewStepView
        from apps.discord_bot.creation.occupation_views import OccupationCardView, OccupationStepView
        from engine.discord.sheet_editor import EditorView
        from apps.discord_bot.sheet.editor import render_panel
        kw = self.create("Ada", "pulp")
        self.assertIsInstance(kw["view"], P.ArchetypeStepView)      # created on the Archetype step
        inv_id = kw["view"].investigator_id
        panel = self.build(lambda: render_panel(self.ctx(), inv_id)[1])
        # editor: Pulp controls, no 7e ruleset button
        children = set(panel.children)
        for b in (panel.archetype_button, panel.talents_button, panel.pulp_options_button):
            self.assertIn(b, children)
        self.assertFalse(hasattr(panel, "rules_button"))
        # Roll before an archetype: explained, not rolled (1.3)
        kind, _, kw = self.click(panel.roll_button.callback)
        self.assertIn("core characteristic", kw["content"])
        self.assertIn("(1D6+13)×5", kw["content"])
        self.assertEqual(kw["view"].children[0].label, "Confirm")
        self.assertIsNone(self.inv(inv_id).characteristics.get("DEX"))
        # Archetype button -> archetype step
        _, _, kw = self.click(panel.archetype_button.callback)
        view = kw["view"]
        self.assertIsInstance(view, P.ArchetypeStepView)
        adv = [o for o in view.arch_select.options if o.value == "adventurer"][0]
        self.assertEqual(adv.description, "Core characteristic: DEX or APP")
        # preview Adventurer: skills, talent rule, suggested occupations; two core buttons
        _, _, kw = self.click(view.show, "archetype", None, )
        _, _, kw = self.click(lambda it: view.show(it, "archetype", preview="adventurer"))
        names = [f.name for f in kw["embed"].fields]
        self.assertIn("Archetype skills (100 bonus points)", names)
        self.assertIn("Suggested occupations", names)
        self.assertIn("Fighting (any)", kw["embed"].fields[1].value)
        self.assertIn("choosing the core characteristic", kw["embed"].fields[0].value)
        self.assertEqual([b.label for b in kw["view"].core_buttons],
                         ["Adventurer with core DEX", "Adventurer with core APP"])
        self.assertIsNone(self.inv(inv_id).archetype_key)          # a preview saves nothing
        _, _, kw = self.click(kw["view"].take, "adventurer", "DEX")
        self.assertIn("Archetype set: **Adventurer**, core characteristic **DEX**", kw["content"])
        self.assertIn("Pending decision · Archetype", kw["embed"].description)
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
        # resume: the next step is the occupation, opening on the archetype's suggestions
        _, _, kw = self.click(kw["view"].next_button.callback)
        occ_view = kw["view"]
        self.assertIsInstance(occ_view, OccupationStepView)
        self.assertEqual(occ_view.way, "suggested")
        self.assertIn("Archaeologist [Pulp]", [o.label for o in occ_view.sel.options])
        self.assertTrue(hasattr(occ_view, "pulp_nav"))
        occ_id = self._occupation_id("pulp_archaeologist")
        _, _, kw = self.click(occ_view.look, occ_id)              # the card first: nothing is set
        self.assertIsInstance(kw["view"], OccupationCardView)
        self.assertIsNone(self.inv(inv_id).occupation_id)
        _, _, kw = self.click(kw["view"].take)
        # both groups in one form, the Language (Other) a text box, the science list a menu
        _, (form,), _ = self.click(kw["view"].form_buttons[0].callback)
        name, science = form.inputs
        set_input(name, "Latin")
        science._values = ["astronomy"]
        _, _, kw = self.click(form.on_submit)
        alloc = kw["view"]
        self.assertIsInstance(alloc, AllocationStepView)
        desc = kw["embed"].description
        self.assertIn("**Archetype** 0 of 100 · 100 left", desc)
        self.assertIn("for Adventurer's skills only", desc)
        self.assertIn(f"EDU×4 = {inv.characteristics['EDU'] * 4}", desc)        # occupations.json: EDU x 4
        # The box must offer Survival before a kind is held. Add a line for it alone.
        _, (box,), _ = self.click(alloc.box_buttons["archetype"].callback)
        self.assertIn("Survival", box.box.default)
        set_input(box.box, box.box.default + "\nSurvival (Desert): 15")
        _, _, preview = self.click(box.on_submit)
        self.assertFalse(preview["view"].save_button.disabled)
        self.assertEqual([c.key for c in preview["view"].outcome.changes], ["survival__desert"])
        # archetype points: only the archetype's skills, three budgets apart (1.13)
        arch_btn = [c for c in alloc.children if getattr(c, "label", "") == "Archetype points"][0]
        _, _, kw = self.click(arch_btn.callback)
        ap = kw["view"]
        self.assertIsInstance(ap, ArchetypePointsView)
        self.assertEqual(ap.keys, ["climb", "diving", "drive_auto", "first_aid", "axe"])
        modal = self.build(lambda: ArchetypePointsModal(ap))
        self.assertIn("100 left", modal.title)
        set_input(modal.inputs["climb"][0], "60")
        set_input(modal.inputs["first_aid"][0], "40")
        for k in ("diving", "drive_auto", "axe"):
            set_input(modal.inputs[k][0], "")
        it = fake_interaction(ALICE)
        self.arun(modal.on_submit(it))
        kw = visible_reply(it)[2]
        self.assertIn("Climb: archetype 0 → 60 (skill now 80)", kw["content"])    # base 20 + 60
        self.assertIn("Archetype points left: 0.", kw["content"])
        self.assertIn("**Archetype** 100 of 100 · 0 left ✓", kw["embed"].description)
        # Credit Rating, then review: three budgets, warnings, two-click finish with unspent points
        it = fake_interaction(ALICE)
        self.arun(self.sub("allocate").callback(self.cog, it, "credit_rating", 20, None, str(inv_id)))
        _, _, kw = self.click(it.response.calls[0][2]["view"].save_button.callback)     # the preview
        self.assertIn("**Archetype** 100 of 100", kw["content"])
        _, points = self.step(inv_id, "allocation")
        button = next(b for b in points.children if getattr(b, "label", None) == "Review")
        _, _, opened = self.click(button.callback)
        embed, review = opened["embed"], opened["view"]
        self.assertIsInstance(review, ReviewStepView)
        self.assertIn("Archetype: Adventurer", embed.description)
        self.assertIn("Core characteristic: DEX", embed.description)
        self.assertIn("Keen Vision", embed.description.split("\n")[1])
        self.assertIn("🟠 **Nothing stops Finish.**", embed.description)                 # notes: amber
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
        self.assertIn("**Keen Vision** 🤖: Bonus die on Spot Hidden rolls.", fields["Talents (2)"])   # talent tags
        inv = self.inv(inv_id)
        self.assertIn(f"HP rule: double hit points (Pulp): (CON {inv.characteristics['CON']} + SIZ "
                      f"{inv.characteristics['SIZ']}) ÷ 5 = **{(inv.characteristics['CON'] + inv.characteristics['SIZ']) // 5}**",
                      fields["Status"])
        self.assertIn(f"**Luck** {inv.luck}", fields["Status"])
        self.assertEqual(sheet.footer.text, f"Hero #{inv_id} · Pulp Cthulhu")
        # finished hero: no Archetype/Talents/ruleset buttons; Pulp options stay
        children = set(kw["view"].children)
        self.assertIn(kw["view"].pulp_options_button, children)
        self.assertFalse(hasattr(kw["view"], "archetype_button"))
        self.assertFalse(hasattr(kw["view"], "rules_button"))

    def test_points_boxes_round_trip_and_an_interest_edit_uses_the_pool_number(self):
        from cocbot.characters.experience import ExperienceService
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.service import CreationService
        from tests.test_quick_fire_skills import QUICK

        for quick in (False, True):
            iid = self.pulp_hero("Bea" if quick else "Ada", archetype="adventurer", core="DEX")
            with self.svc() as conn:
                inv = InvestigatorService(conn)
                svc = CreationService(conn)
                if quick:
                    inv.set_characteristics(ALICE, iid, QUICK)
                inv.update_bio(ALICE, iid, age=31)
                svc.set_occupation(ALICE, iid, "pulp_archaeologist")
                xp = ExperienceService(conn)
                xp.take(ALICE, iid, "police")
                xp.allocate(ALICE, iid, {"law": 15})
                svc.allocate_archetype(ALICE, iid, {"climb": 10})
                svc.allocate_batch(ALICE, iid, {"listen": (None, 20)})
                if quick:
                    svc.set_quick_skills(ALICE, iid, {"spot_hidden": 50})
                else:
                    svc.allocate_batch(ALICE, iid, {"spot_hidden": (25, None)})

            _, view = self.step(iid, "allocation")
            for pool in ("quick" if quick else "occupation", "archetype", "package", "interest"):
                _, (modal,), _ = self.click(view.box_buttons[pool].callback)
                set_input(modal.box, modal.box.default)
                preview = self.click(modal.on_submit)[2]["view"]
                self.assertFalse(preview.reading.unread or preview.outcome.errors or preview.outcome.changes, pool)
                self.assertTrue(preview.save_button.disabled)
            # Interest can add to both of these, but quick-fire excludes occupation skills.
            text = modal.box.default
            self.assertIn("Climb: 0  # total 30", text)
            self.assertIn("Law: 0  # total 20", text)
            if quick:
                self.assertNotIn("Spot Hidden:", text)
                continue
            self.assertIn("Spot Hidden: 0  # total 50", text)
            _, (edit,), _ = self.click(preview.edit_button.callback)
            set_input(edit.box, text.replace("Spot Hidden: 0", "Spot Hidden: 40"))
            result = self.click(edit.on_submit)[2]
            self.assertIn("Spot Hidden 50 → 90 (+40 interest)", result["embed"].description)
            self.click(result["view"].save_button.callback)
            self.assertEqual(self.inv(iid).skills["spot_hidden"], 90)

        # An old placement below base can stay, but re-submitting it as a new edit is refused.
        iid = self.pulp_hero("Prof", archetype="scholar")
        with self.svc() as conn:
            InvestigatorService(conn).set_characteristics(ALICE, iid, dict(QUICK, EDU="90", DEX="40"))
            CreationService(conn).set_occupation(ALICE, iid, "pulp_professor")
            conn.execute("INSERT INTO investigator_quick_values VALUES (?, 'language_own', 60)", (iid,))
            conn.commit()
        _, view = self.step(iid, "allocation")
        _, (modal,), _ = self.click(view.box_buttons["quick"].callback)
        self.assertIn("Language(Own): 60  # total 90", modal.box.default)
        set_input(modal.box, modal.box.default)
        preview = self.click(modal.on_submit)[2]["view"]
        self.assertFalse(preview.reading.unread or preview.outcome.errors or preview.outcome.changes)
        self.assertTrue(preview.save_button.disabled)

    def test_total_suffix_preserves_specialization_names(self):
        from cocbot import specializations as sp
        from cocbot.occupations.service import CreationService

        iid = self.pulp_hero(archetype="adventurer", core="DEX")
        with self.svc() as conn:
            svc = CreationService(conn)
            svc.set_occupation(ALICE, iid, "pulp_archaeologist")
            spot = sp.ensure(conn, sp.CUSTOM, "Spot Hidden 40＃B")
            science = sp.ensure(conn, "science", "C＃ 8")
            listen = sp.ensure(conn, sp.CUSTOM, "Listen=20 total")
            conn.commit()
            svc.allocate_batch(ALICE, iid, {k: (None, 5) for k in (spot, science, listen)})
        _, view = self.step(iid, "allocation")
        _, (modal,), _ = self.click(view.box_buttons["interest"].callback)
        set_input(modal.box, modal.box.default.replace("Listen=20 total: 5  # total 6", "Listen=20 total 30"))
        preview = self.click(modal.on_submit)[2]["view"]
        self.assertFalse(preview.save_button.disabled)
        self.assertEqual(preview.outcome.proposals, {listen: (None, 30)})
        self.click(preview.save_button.callback)
        skills = self.inv(iid).skills
        self.assertEqual((skills[spot], skills[science], skills[listen]), (6, 6, 31))
        self.assertNotIn("spot_hidden", skills)
        self.assertNotIn("listen", skills)

    def test_total_edit_survives_another_edit_and_conflicting_numbers_block_save(self):
        from apps.discord_bot.creation.points_views import preview_screen
        from cocbot.occupations.service import CreationService
        from cocbot.occupations.choices import load_points

        iid = self.pulp_hero(archetype="adventurer", core="DEX")
        with self.svc() as conn:
            svc = CreationService(conn)
            svc.set_occupation(ALICE, iid, "pulp_archaeologist")
            svc.allocate_batch(ALICE, iid, {"spot_hidden": (25, None)})

        def submit(text):
            return self.build(lambda: preview_screen(self.ctx(), iid, "interest", text=text))

        _, conflict = submit("Spot Hidden: 10  # total 70\nClimb: 10")
        self.assertTrue(conflict.save_button.disabled)
        self.assertEqual([n for n, _, _ in conflict.reading.unread], [1])
        embed, preview = submit("侦查：０ ＃合计 ７０\nClimb: 10")
        self.assertIn("Spot Hidden 50 → 70 (+20 interest)", embed.description)
        self.click(preview.save_button.callback)
        with self.svc() as conn:
            self.assertEqual(load_points(conn, iid)["spot_hidden"], (25, 20))
        self.assertEqual(self.inv(iid).skills["climb"], 30)
        _, both = submit("Spot Hidden: 30  # total 80 ")      # a stray space after the total, as a phone keyboard leaves
        self.assertFalse(both.save_button.disabled)
        self.click(both.save_button.callback)
        self.assertEqual(self.inv(iid).skills["spot_hidden"], 80)

    def test_occultist_preview_and_receipt_include_package_mythos(self):
        from cocbot.characters.experience import ExperienceService
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.rules import pick_positions
        from cocbot.occupations.service import CreationService

        with self.svc() as conn:
            inv = InvestigatorService(conn)
            iid = inv.create(ALICE, "Ada", "coc7e").id
            inv.set_characteristics(ALICE, iid, FULL)
            inv.update_bio(ALICE, iid, age=30)
            svc = CreationService(conn)
            svc.set_occupation(ALICE, iid, "occultist")
            occ = svc.occupation_of(inv.get(ALICE, iid))
            j, p = next((j, p) for j, p in pick_positions(occ) if occ.slots[j].mythos_max)
            svc.set_pick(ALICE, iid, j, p, "cthulhu_mythos")
            svc.allocate(ALICE, iid, "cthulhu_mythos", 10)
            ExperienceService(conn).take_mythos(ALICE, iid, "15", False)
        _, view = self.step(iid, "allocation")
        _, (modal,), _ = self.click(view.box_buttons["occupation"].callback)
        self.assertIn("Cthulhu Mythos: 10  # total 25", modal.box.default)
        set_input(modal.box, modal.box.default.replace("Mythos: 10", "Mythos: 5"))
        result = self.click(modal.on_submit)[2]
        self.assertIn("Cthulhu Mythos 25 → 20", result["embed"].description)
        saved = self.click(result["view"].save_button.callback)[2]
        self.assertIn("Cthulhu Mythos 25 → 20", saved["content"])
        self.assertEqual(self.inv(iid).skills["cthulhu_mythos"], 20)

    def _occupation_id(self, key):
        with self.svc() as conn:
            return conn.execute("SELECT occupation_id FROM occupations WHERE key=?", (key,)).fetchone()[0]

    # --- standard 7e unchanged -----------------------------------------------------------------
    def test_standard_7e_creation_shows_no_pulp_controls(self):
        """A 7e draft gets only the ruleset switch; the
        creation steps, budgets, tables and sheet carry nothing Pulp."""
        from apps.discord_bot.creation.points_views import AllocationStepView
        from engine.errors import CharacterError
        kw = self.create("Ada", "coc7e")
        panel, inv_id = kw["view"], kw["view"].viewer.character
        children = set(panel.children)
        self.assertIn(panel.rules_button, children)
        self.assertEqual(panel.rules_button.label, "Rules")              # short for a phone
        for name in ("archetype_button", "talents_button", "pulp_options_button"):
            self.assertFalse(hasattr(panel, name))
        _, _, kw = self.click(panel.roll_button.callback)           # no archetype question
        self.assertIn("standard method", kw["content"])
        inv = self.inv(inv_id)
        for k in ("STR", "CON", "DEX", "APP", "POW"):
            self.assertTrue(15 <= inv.characteristics[k] <= 90)
        embed, view = self.step(inv_id, "occupation")
        self.assertFalse(hasattr(view, "pulp_nav"))
        self.assertEqual(len([c for c in view.children if c.row == 4]), 5)
        for rng in view.browse_select.options:          # every letter range: within a menu, no Pulp entry
            _, _, kw = self.click(lambda it, rng=rng: view.show(it, "occupation", way="browse", browse=rng.value[2:]))
            check_view_limits(self, kw["view"])
            check_embed_limits(self, kw["embed"])
            self.assertFalse(any("[Pulp]" in o.label for o in kw["view"].sel.options))
            # seen in a real client: a closed menu alone read as "nothing happened", so the message lists them too
            self.assertTrue(kw["embed"].description.startswith("🔤"))
            for o in kw["view"].sel.options:
                self.assertIn(o.label, kw["embed"].description)
        _, _, kw = self.click(lambda it: view.search(it, "builder"))       # no match: said first, not under the intro
        self.assertTrue(kw["embed"].description.startswith("🔎 **No occupation matches `builder`"))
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
        self.assertNotIn("Archetype:", embed.description)
        from apps.discord_bot.sheet.editor import render_panel
        sheet, _ = self.build(lambda: render_panel(self.ctx(), inv_id))
        self.assertNotIn("Pulp", sheet.description)
        self.assertEqual(sheet.footer.text, f"Investigator #{inv_id} · CoC 7e")
        self.assertFalse(any(f.name.startswith("Talents") for f in sheet.fields))

    # --- ruleset switch and Pulp options -------------------------------------------------------
    def test_ruleset_switch_confirmation_says_what_changes(self):
        """The switch (service switch_ruleset)
        clears everything that depends on the ruleset, so the confirmation names the rule changes
        (HP ÷ 5 against ÷ 10, docs/PULP.md 1.7; Luck dice 3D6x5 / (2D6+6)x5, 1.5) and what the switch
        clears for this hero (preview_switch_ruleset), and the result lists what was cleared. It once showed this hero's HP 12 → 24 and kept
        the characteristics; those values are now cleared, so no HP number is promised."""
        from apps.discord_bot.recovery.question_recovery import recover
        from engine.discord.controls import bare
        kw = self.create("Ada", "coc7e")
        inv_id = kw["view"].viewer.character
        with self.svc() as conn:
            from cocbot.characters.service import InvestigatorService
            InvestigatorService(conn).set_characteristics(ALICE, inv_id, FULL)
        from apps.discord_bot.sheet.editor import render_panel
        panel = self.build(lambda: render_panel(self.ctx(), inv_id)[1])
        _, _, kw = self.click(panel.rules_button.callback)
        view = kw["view"]
        desc = kw["embed"].description
        self.assertIn("Hit points are doubled: (CON + SIZ) ÷ 5 instead of ÷ 10", desc)
        self.assertIn("Luck is rolled (2D6+6)×5 instead of 3D6×5", desc)
        self.assertIn("archetype", desc)
        self.assertIn("talents", desc)
        self.assertIn("**The switch clears:** characteristics, Luck", desc)       # this hero's, from the preview
        self.assertNotIn("its choices and skill points", desc)                     # no occupation to lose
        raw = bare(view.confirm_button.custom_id)
        def reopen():
            return self.build(lambda: recover(self.db, ALICE, 900, "en", custom=raw))

        second, _ = reopen()
        self.assertIn("**The switch clears:** characteristics, Luck", second.card.description)
        _, _, kw = self.click(view.cancel_button.callback)
        self.assertIn("Cancelled.", kw["content"])
        _, (answer,), late = self.click(second.confirm_button.callback)
        self.assertIn("already cancelled", answer)
        self.assertTrue(late["ephemeral"])
        closed, receipt = reopen()
        self.assertIsNone(closed)
        self.assertIn("already cancelled", receipt)
        self.assertEqual(self.inv(inv_id).ruleset, "coc7e")
        self.assertEqual(self.inv(inv_id).characteristics["STR"], 60)
        _, _, kw = self.click(kw["view"].rules_button.callback)
        _, _, kw = self.click(kw["view"].confirm_button.callback)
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
                      kw["embed"].description)                   # Lore is a standard skill
        self.assertIn("The switch clears nothing", kw["embed"].description)
        _, _, kw = self.click(kw["view"]._confirm)
        self.assertEqual(self.inv(inv_id).ruleset, "coc7e")
        self.assertNotIn("Cleared", kw["content"])


    def test_switch_requotes_one_question_until_the_sheet_itself_changes(self):
        from dataclasses import replace
        from apps.discord_bot.creation.pulp_options import render_ruleset
        from apps.discord_bot.recovery.question_recovery import recover
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        from engine.discord.controls import bare

        ctx = replace(self.ctx(), channel_id=900)
        with self.svc() as conn:
            campaigns = CampaignService(conn)
            cid = campaigns.create(BOB, "Night").id
            campaigns.set_rules(BOB, cid, ruleset="pulp", allow_other_ruleset=True,
                                pulp_low_hp=True, pulp_talents=0)
            heroes = InvestigatorService(conn)
            iid = heroes.create(ALICE, "Morgan", "coc7e", creation_campaign_id=cid).id
            heroes.set_characteristics(ALICE, iid, {"CON": 35})

        def warning():
            return self.build(lambda: render_ruleset(ctx, iid)[1])

        def rows():
            with self.svc() as conn:
                return [tuple(row) for row in conn.execute(
                    "SELECT question_id,status,answer FROM questions WHERE kind='sheet.ruleset' ORDER BY question_id")]

        raw = bare(warning().confirm_button.custom_id)
        def reopen():
            return self.build(lambda: recover(self.db, ALICE, 900, "en", custom=raw))

        a, _ = reopen()
        with self.svc() as conn:
            CampaignService(conn).set_rules(BOB, cid, pulp_low_hp=False, pulp_talents=3)
        b, _ = reopen()
        _, _, fresh = self.click(a.confirm_button.callback)
        self.assertIn("campaign’s rules changed", fresh["content"])
        self.assertIn("**3**", fresh["embed"].description)
        self.click(fresh["view"].cancel_button.callback)
        _, (answer,), flags = self.click(b.confirm_button.callback)
        self.assertTrue(flags["ephemeral"])
        self.assertIn("already cancelled", answer)
        closed, receipt = reopen()
        self.assertIsNone(closed)
        self.assertIn("already cancelled", receipt)
        self.assertEqual(rows(), [(int(raw.split(":")[1]), "withdrawn", "cancel")])
        self.assertEqual(self.inv(iid).characteristics["CON"], 35)

        old = warning()
        with self.svc() as conn:
            InvestigatorService(conn).update_bio(ALICE, iid, name="Renamed")
        _, _, current = self.click(old.confirm_button.callback)
        self.assertIn("another panel", current["content"])
        self.assertIn("Renamed", current["embed"].title)
        before, after = rows()[1:]
        self.assertEqual(before[1:], ("answered", f"next:{after[0]}"))
        self.assertEqual(after[1], "open")
        self.assertEqual(self.inv(iid).characteristics["CON"], 35)
        second = warning()
        self.click(current["view"].confirm_button.callback)
        saved = self.inv(iid)
        self.assertEqual(saved.ruleset, "pulp")
        _, (answer,), flags = self.click(second.confirm_button.callback)
        self.assertIn("used already", answer)
        self.assertTrue(flags["ephemeral"])
        self.assertEqual(self.inv(iid), saved)

    def test_archetype_after_rolling_offers_to_reroll_just_the_core(self):
        """Characteristics filled first; choosing the archetype says so and re-rolls
        only the core: die 4 gives (4+13)x5 = 85 (docs/PULP.md 1.3)."""
        from apps.discord_bot.creation import pulp_creation_views as P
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

    def test_archetype_preview_addresses_survive_catalogue_insertions_and_reordering(self):
        from dataclasses import replace
        from apps.discord_bot.creation import places
        from cocbot.pulp import data
        # Published preview addresses. Keep retired codes reserved.
        expected = {
            "adventurer": 1,
            "beefcake": 2,
            "bon_vivant": 3,
            "cold_blooded": 4,
            "dreamer": 5,
            "egghead": 6,
            "explorer": 7,
            "femme_fatale": 8,
            "grease_monkey": 9,
            "hard_boiled": 10,
            "harlequin": 11,
            "hunter": 12,
            "mystic": 13,
            "outsider": 14,
            "rogue": 15,
            "scholar": 16,
            "seeker": 17,
            "sidekick": 18,
            "steadfast": 19,
            "swashbuckler": 20,
            "thrill_seeker": 21,
            "two_fisted": 22,
        }
        original = data.archetypes()
        reserved = set(expected.values()) | {a.code for a in original.values()}
        unused = next(n for n in range(255, 0, -1) if n not in reserved)
        custom = replace(next(iter(original.values())), key="custom", code=unused)
        changed = {custom.key: custom, **dict(reversed(original.items()))}
        with mock.patch.object(data, "archetypes", return_value=changed):
            for key, code in expected.items():
                at = places.location(1, 2, "archetype", {"preview": key})
                self.assertEqual(at.detail.key, code)
                self.assertEqual(places.destination(at), ("archetype", {"preview": key}))
            added = places.location(1, 2, "archetype", {"preview": "custom"})
            self.assertEqual(places.destination(added), ("archetype", {"preview": "custom"}))
        with self.assertRaises(ValueError):
            places.destination(added)

    def test_more_archetypes_than_one_menu_holds_page_instead_of_dropping(self):
        from dataclasses import replace
        from apps.discord_bot.creation import pulp_creation_views as P
        from cocbot.pulp import data as pulp_data
        first = next(iter(pulp_data.archetypes().values()))
        many = {f"a{n:02}": replace(first, key=f"a{n:02}", code=100+n, name=f"Archetype {n:02}") for n in range(27)}
        inv_id = self.pulp_hero()
        with mock.patch.object(pulp_data, "archetypes", lambda: many):
            _, view = self.step(inv_id)
            self.assertEqual(len(view.arch_select.options), 25)
            nxt = next(b for b in view.children if getattr(b, "label", None) == "Page ▶")
            _, _, kw = self.click(nxt.callback)
        self.assertEqual([o.value for o in kw["view"].arch_select.options], ["a25", "a26"])

    def test_the_archetype_page_shown_is_not_stored_with_its_question(self):
        """An older release's archetype step takes no page: a stored question must not carry one."""
        from dataclasses import replace
        from apps.discord_bot.recovery.question_recovery import recover
        from engine.discord.controls import bare
        from cocbot.pulp import data as pulp_data
        real = pulp_data.archetypes()
        many = {**real, **{f"z{n}": replace(real["adventurer"], key=f"z{n}", code=100+n, name=f"Zz {n}") for n in range(4)}}
        inv_id = self.pulp_hero(chars=False, archetype="adventurer", core="DEX")   # Roll waits: a stored question
        with mock.patch.object(pulp_data, "archetypes", lambda: many):
            _, view = self.step(inv_id, "archetype")
            nxt = next(b for b in view.children if getattr(b, "label", None) == "Page ▶")
            _, _, kw = self.click(nxt.callback)
            raw = bare(kw["view"].roll_button.custom_id)
            again, _ = self.build(lambda: recover(self.db, ALICE, 900, "en", custom=raw))
        self.assertIn("Adventurer", again.card.description)
        self.assertIn("**DEX**", again.card.description)
        self.assertTrue(bare(again.roll_button.custom_id).startswith(raw.rsplit(":", 1)[0] + ":"))
        with self.svc() as conn:
            snapshot, = conn.execute("SELECT snapshot FROM questions WHERE question_id=?",
                                     (raw.split(":")[1],)).fetchone()
        self.assertNotIn("page", json.loads(snapshot)["data"]["state"])

    def test_turning_the_archetype_menu_changes_nothing_the_next_reroll_writes(self):
        """Page ▶ is display only: after Adventurer (DEX) then Beefcake (STR) the re-roll still rolls both."""
        from dataclasses import replace
        from apps.discord_bot.creation import pulp_creation_views as P
        from cocbot.pulp import data as pulp_data
        real = pulp_data.archetypes()
        many = {**real, **{f"z{n}": replace(real["adventurer"], key=f"z{n}", code=100+n, name=f"Zz {n}") for n in range(4)}}
        inv_id = self.pulp_hero()
        with mock.patch.object(pulp_data, "archetypes", lambda: many):
            _, view = self.step(inv_id)
            _, _, kw = self.click(view.take, "adventurer", "DEX")
            _, _, kw = self.click(kw["view"].take, "beefcake", "STR")
            before = kw["view"].reroll_button.label
            nxt = next(b for b in kw["view"].children if getattr(b, "label", None) == "Page ▶")
            _, _, kw = self.click(nxt.callback)
            self.assertEqual(kw["view"].reroll_button.label, before)
            with mock.patch.object(P, "make_rng", lambda: SeqRandom([4, 1, 1, 1])):
                self.click(kw["view"]._reroll)
        after = self.inv(inv_id).characteristics
        self.assertEqual((after["STR"], after["DEX"]), (85, 15))

    def test_more_occupation_ranges_than_one_menu_holds_page(self):
        from apps.discord_bot.creation import occupation_views as O
        real = O.letter_ranges
        inv_id = self.pulp_hero()

        def thirty(occs):
            some = real(occs)[0][1]
            return [(f"R{n:02}", some) for n in range(30)]
        with mock.patch.object(O, "letter_ranges", thirty):
            _, view = self.step(inv_id, "occupation", way="browse", browse="R00")
            labels = [o.label for o in view.browse_select.options]
            self.assertEqual((labels[:2], labels[-1], len(labels)), (["Occupations R00", "Occupations R01"], "Page ▶", 24))
            pick = view.browse_select
            turn = [o.value for o in pick.options if o.label == "Page ▶"]
            _, _, kw = self.click(lambda it: (setattr(pick, "_values", turn), pick.callback(it))[1])
        options = kw["view"].browse_select.options      # the next page of ranges, browsing its first range
        self.assertEqual([o.label for o in options], [f"Occupations R{n:02}" for n in range(23, 30)] + ["◀ Page"])
        self.assertEqual([o.label for o in options if o.default], ["Occupations R23"])

    # --- talents --------------------------------------------------------------------------------
    def test_talent_screen_tables_required_talent_and_random_roll(self):
        """Four tables of ten (docs/PULP.md 1.8), Cold Blooded must take Hardened (1.9), random
        roll D4 then D10: (1,1) Keen Vision, (2,2) Resilient (talents.json), with a confirmation."""
        from apps.discord_bot.creation import pulp_creation_views as P
        from cocbot.pulp.hero_creation import creation_talents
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
        self.assertIn("At most 2 talents may be chosen", visible_reply(it)[1][0])
        with self.svc() as conn:
            self.assertEqual(creation_talents(conn, inv_id), ["keen_vision", "night_vision"])   # nothing saved
        # random roll fills only the open places: none open here, so clear first
        view = kw["view"]
        self.assertTrue(view.random_button.disabled)
        _, _, kw = self.click(view.save, [])
        self.assertEqual(kw["view"].random_button.label, "Roll randomly (2 left)")
        with mock.patch.object(P, "make_rng", lambda: SeqRandom([1, 1, 2, 2])):
            _, _, kw = self.click(kw["view"]._random)
        self.assertIn("D4 1 (Physical), D10 1 → **Keen Vision**", kw["content"])
        self.assertIn("D4 2 (Mental), D10 2 → **Resilient**", kw["content"])
        with self.svc() as conn:
            self.assertEqual(creation_talents(conn, inv_id), ["keen_vision", "resilient"])
        self.assertIn("This archetype requires the Hardened talent.", kw["embed"].description)

    # --- review problems ----------------------------------------------------------------------
    def test_review_lists_every_pulp_problem(self):
        """Missing archetype, talent count and Lore without its talent (docs/PULP.md 1.2, 1.8, 1.17)."""
        from cocbot.occupations.service import CreationService
        inv_id = self.pulp_hero()
        with self.svc() as conn:
            svc = CreationService(conn)
            svc.set_occupation(ALICE, inv_id, "pulp_archaeologist")
            svc.set_pick(ALICE, inv_id, 7, 0, "astronomy")
            from cocbot.specializations import ensure       # the points go on a Lore specialization
            with conn:
                svc.allocate(ALICE, inv_id, ensure(conn, "lore", "Dream"), interest_points=20)
        embed, review = self.step(inv_id, "review")
        d = embed.description
        self.assertIn("Choose an archetype and its core characteristic.", d)
        self.assertIn("0 of 2 pulp talents chosen.", d)
        self.assertIn("Lore (Dream) has points but needs the Lore talent", d)
        self.assertTrue(review.finish_btn.disabled)
        self.assertIn("**Archetype** —", d)
        zh, _ = self.step(inv_id, "review", lang="zh")
        self.assertIn("请选择原型及其核心属性", zh.description)

    # --- Pulp-only skills ---------------------------------------------------------------------
    def test_pulp_only_skills_offered_to_pulp_heroes_only(self):
        """Lore and the psychic skills (docs/PULP.md 1.16) in /character skill and the pickers."""
        from cocbot.occupations.service import CreationService
        pulp_id = self.pulp_hero()
        it = fake_interaction(ALICE)
        it.namespace = SimpleNamespace(investigator=str(pulp_id))
        keys = [c.value for c in self.arun(self.cog.skill_autocomplete(it, "lore"))]
        self.assertIn("lore", keys)
        keys = [c.value for c in self.arun(self.cog.skill_autocomplete(it, "tele"))]
        self.assertIn("telekinesis", keys)
        kw = self.create("Bram", "coc7e")
        seven_id = kw["view"].viewer.character
        it = fake_interaction(ALICE)
        it.namespace = SimpleNamespace(investigator=str(seven_id))
        # Lore is an uncommon standard skill (migration 104), offered to everyone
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


    def test_sheet_with_four_talents_an_insane_talent_and_many_skills_fits(self):
        """A hero holding four talents (docs/PULP.md 1.20 high pulp), an insane talent (3.3) and
        many skills stays inside the embed limits in every language."""
        from apps.discord_bot.sheet.editor import render_panel
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        inv_id = self.pulp_hero(archetype="adventurer", core="DEX",
                                talents=("keen_vision", "resilient", "hardened", "lucky"))
        with self.svc() as conn:
            # seeded directly: a draft gets no talent outside the Talents step, but the sheet must still fit
            from cocbot.db import repo_investigators as repo
            repo.add_talent(conn, inv_id, "insane_strength", "insane", "insanity")
            conn.commit()
            svc = InvestigatorService(conn)
            from cocbot.specializations import is_family       # a family's own skill takes no value
            from cocbot.occupations.choices import gate_refusal    # not the skills a draft is refused
            hero = svc.get(ALICE, inv_id)
            for key in [r[0] for r in conn.execute("SELECT key FROM skill_defs ORDER BY key") if not is_family(r[0])
                        and gate_refusal(conn, hero, r[0]) is None][:70]:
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

    def test_talents_step_shows_a_required_talent_only_when_one_is_allowed(self):
        """The screen and the creation check use one rule (rules.required_talents). Cold Blooded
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
                    from engine.text.i18n import render
                    from engine.text.post_text import data_lang      # talent names: said once, in English, in both
                    line = render("pc_talent_required", data_lang(lang), list="Hardened")
                    self.assertEqual(line in embed.description, shown)


if __name__ == "__main__":
    unittest.main()
