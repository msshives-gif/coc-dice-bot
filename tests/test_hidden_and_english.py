"""Fork additions outside Pulp: hidden rolls (/check hidden:True, /roll hidden:True) and English-only
menus for an English-language user (docs/PULP.md section 7)."""
import asyncio
import glob
import os
import random
import re
import tempfile
import unittest

from tests.test_discord_layer import HAVE_DISCORD
from tests.test_roll_discord import ALICE, BOB, FULL, GUILD, KEEPER, LOUNGE, TABLE, FakeMessage, d100, it

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# CJK punctuation, CJK ideographs and full-width forms, built from code points so this file stays ASCII
CJK = re.compile("[%s-%s%s-%s%s-%s]" % tuple(chr(c) for c in (0x3000, 0x303F, 0x4E00, 0x9FFF, 0xFF00, 0xFFEF)))


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class HiddenAndEnglishTests(unittest.TestCase):
    def setUp(self):
        from apps.discord_bot.campaign_cog import CampaignCog, KeeperCog
        from apps.discord_bot.characters_cog import CharacterCog
        from apps.discord_bot.main import CocBot, register_commands
        from apps.discord_bot.pulp_cog import PulpCog
        from cocbot.characters.service import InvestigatorService
        from cocbot.db.bootstrap import bootstrap
        from cocbot.db.connection import get_conn

        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "bot.sqlite3")
        with get_conn(self.db) as conn:
            bootstrap(conn)
            svc = InvestigatorService(conn)
            ada = svc.create(ALICE, "Ada")
            svc.set_characteristics(ALICE, ada.id, FULL)
            self.ada_id = svc.finalize(ALICE, ada.id).id
            svc.set_skill(ALICE, self.ada_id, "Spot Hidden", 60)
            svc.select(ALICE, self.ada_id, GUILD)
        self.loop = asyncio.new_event_loop()
        self.bot = CocBot(db_path=self.db)
        self.character_cog = CharacterCog(self.bot, self.db)
        for cog in (self.character_cog, CampaignCog(self.bot, self.db), KeeperCog(self.bot, self.db),
                    PulpCog(self.bot, self.db)):
            self.arun(self.bot.add_cog(cog))
        register_commands(self.bot)

    def tearDown(self):
        from cocbot.mechanics import dice
        dice.set_rng(random.Random())
        try:
            self.loop.run_until_complete(self.bot.close())
        except Exception:
            pass
        self.loop.close()
        self.tmp.cleanup()

    def arun(self, coro):
        return self.loop.run_until_complete(coro)

    def conn(self):
        from cocbot.db.connection import get_conn
        return get_conn(self.db)

    def check(self, uid, text, natural, channel=LOUNGE, hidden=False):
        d100(natural)
        interaction = it(uid, channel)
        self.arun(self.bot.tree.get_command("check").callback(interaction, text, 0, None, True, hidden))
        return interaction.response.calls[0][2]

    def visibility(self):
        with self.conn() as c:
            return [r[0] for r in c.execute("SELECT visibility FROM rolls ORDER BY roll_id")]

    def campaign(self):
        from cocbot.campaigns.service import CampaignService
        with self.conn() as c:
            svc = CampaignService(c)
            camp = svc.create(KEEPER, "Masks", channel_id=TABLE, guild_id=GUILD)
            svc.invite(KEEPER, camp.id, ALICE)
            svc.join(ALICE, camp.id, self.ada_id)
        return camp

    def roll_events(self, camp):
        from cocbot.campaigns.service import CampaignService
        with self.conn() as c:
            return [e.kind for e in CampaignService(c).history(KEEPER, camp.id)].count("roll")

    # --- hidden rolls ------------------------------------------------------------------------------
    def test_check_is_public_unless_hidden(self):
        self.assertFalse(self.check(ALICE, "50", 40).get("ephemeral"))
        self.assertTrue(self.check(ALICE, "50", 40, hidden=True)["ephemeral"])
        self.assertTrue(self.check(KEEPER, "50", 40, hidden=True)["ephemeral"])     # no investigator at all
        self.assertEqual(self.visibility(), ["public", "private", "private"])

    def test_hidden_roll_by_a_campaign_player_is_refused(self):
        """Lane Kv: a participant's rolls in a campaign's channels are open to the Keeper; hidden is refused there,
        nothing rolled and nothing logged."""
        camp = self.campaign()                                    # public rolls (the default)
        self.assertFalse(self.check(ALICE, "STR", 40, channel=TABLE).get("ephemeral"))
        self.assertEqual(self.roll_events(camp), 0)               # public rolls are not logged, as before
        d100(40)
        interaction = it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(interaction, "STR", 0, None, True, True))
        kind, args, kw = interaction.response.calls[0]
        self.assertEqual((kind, kw), ("send_message", {"ephemeral": True}))
        self.assertEqual(args[0], "⚠️ Rolls in **Masks**'s channels are open to the Keeper, so nothing was rolled. "
                                  "Roll again without `hidden`; for a roll the table should not see, use your private "
                                  "channel with the Keeper.")
        self.assertEqual(self.roll_events(camp), 0)
        self.assertEqual(self.visibility(), ["public"])

    def test_hidden_roll_by_the_keeper_or_an_outsider_stays_out_of_the_campaign_history(self):
        camp = self.campaign()
        self.assertTrue(self.check(KEEPER, "60", 40, channel=TABLE, hidden=True)["ephemeral"])
        self.assertTrue(self.check(BOB, "60", 40, channel=TABLE, hidden=True)["ephemeral"])
        self.assertEqual(self.roll_events(camp), 0)
        self.assertEqual(self.visibility(), ["private", "private"])

    def test_the_keeper_log_names_the_hidden_roll(self):
        """An old row (lane Kv): a participant's hidden roll stored before, made without a command."""
        from cocbot.campaigns.service import CampaignService
        from tests.helpers import old_private_roll
        camp = self.campaign()
        d100(40)
        with self.conn() as c:
            old_private_roll(c, ALICE, GUILD, TABLE, "STR")
        with self.conn() as c:
            event = next(e for e in CampaignService(c).history(KEEPER, camp.id) if e.kind == "roll")
            roll_id = c.execute("SELECT roll_id FROM rolls").fetchone()[0]
        self.assertIn(f"#{roll_id} STR 60", str(event.new_value) + str(event.reason))

    def luck_flow_stays_private(self, channel, kw=None):
        """Open the Luck prompt, cancel, open again and spend: every step edits the hidden message (``kw``: the
        message of a roll made otherwise than by the command)."""
        from apps.discord_bot.roll_views import LuckButtonView
        kw = kw or self.check(ALICE, "STR", 62, channel=channel, hidden=True)     # STR 60: two Luck short
        self.assertTrue(kw["ephemeral"])
        steps, view = [], kw["view"]
        for last in (False, True):
            click = it(ALICE, channel, message=FakeMessage())
            self.arun(view.luck_button.callback(click))
            kind, _, prompt = click.response.calls[0]
            self.assertEqual(kind, "edit_message")                # the hidden message itself becomes the prompt
            press = it(ALICE, channel, message=FakeMessage())
            button = prompt["view"].option_buttons[0] if last else prompt["view"].cancel_button
            self.arun(button.callback(press))
            kind, _, shown = press.response.calls[0]
            self.assertEqual(kind, "edit_message")                # and so does the outcome: nothing is posted
            steps += [click, press]
            if not last:
                self.assertIsInstance(shown["view"], LuckButtonView)
                view = shown["view"]
        self.assertIn("62 → **60**", shown["embed"].description)
        for step in steps:
            self.assertEqual(len(step.response.calls), 1)
            self.assertEqual(step.followup.calls, [])
            self.assertEqual(step.message.edits, [])              # no public message is touched

    def personal_luck(self):
        with self.conn() as c:
            return c.execute("SELECT luck FROM investigators WHERE investigator_id=?", (self.ada_id,)).fetchone()[0]

    def test_luck_spent_on_a_hidden_roll_stays_private(self):
        self.luck_flow_stays_private(LOUNGE)
        self.assertEqual(self.personal_luck(), 48)

    def test_luck_spent_on_a_hidden_campaign_roll_stays_private(self):
        """An old row (lane Kv): a participant's hidden roll stored before keeps its private Luck flow."""
        from cocbot.campaigns.service import CampaignService
        from tests.helpers import old_private_roll, roll_message
        camp = self.campaign()
        interaction = it(KEEPER, TABLE)
        rules = self.bot.get_cog("KeeperCog").app_command.get_command("rules")
        self.arun(rules.callback(self.bot.get_cog("KeeperCog"), interaction, None, None, None, True))
        d100(62)
        with self.conn() as c:
            roll = old_private_roll(c, ALICE, GUILD, TABLE, "STR").roll
        self.luck_flow_stays_private(TABLE, roll_message(self.db, roll))   # rolls are public here; this one was hidden
        with self.conn() as c:
            self.assertEqual(CampaignService(c).participant_luck(camp.id, self.ada_id, ALICE), 48)
        self.assertEqual(self.personal_luck(), 50)

    def test_roll_is_public_unless_hidden(self):
        cmd = self.bot.tree.get_command("roll")
        shown, hidden = it(ALICE), it(ALICE)
        self.arun(cmd.callback(shown, "1d6"))
        self.arun(cmd.callback(hidden, "1d6", True))
        self.assertFalse(shown.response.calls[0][2].get("ephemeral"))
        self.assertTrue(hidden.response.calls[0][2]["ephemeral"])
        self.assertEqual(self.visibility(), [])                   # /roll is never stored

    # --- English-only menus ------------------------------------------------------------------------
    def test_no_chinese_in_the_discord_layer_source(self):
        """Command descriptions, option choices, form labels and placeholders are fixed text that cannot
        follow /language, so they are English."""
        files = sorted(glob.glob(os.path.join(ROOT, "apps", "discord_bot", "*.py")))
        self.assertGreater(len(files), 8)
        for path in files:
            with open(path, encoding="utf-8") as fh:
                for n, line in enumerate(fh, 1):
                    self.assertIsNone(CJK.search(line), f"{os.path.basename(path)}:{n}")

    def test_no_chinese_in_any_registered_command(self):
        texts = []
        for cmd in self.bot.tree.walk_commands():
            texts += [cmd.name, cmd.description]
            for p in getattr(cmd, "parameters", []):
                texts += [p.name, p.description] + [c.name for c in p.choices]
        self.assertGreater(len(texts), 150)
        for text in texts:
            self.assertIsNone(CJK.search(str(text)), text)

    def test_english_strings_carry_no_chinese(self):
        from cocbot.i18n import CATALOG
        for code, (en, _zh) in CATALOG.items():
            self.assertIsNone(CJK.search(en), code)

    def test_skill_lists_follow_the_users_language(self):
        from cocbot.db.repo_skill_defs import search_skills
        from cocbot.preferences import set_language
        with self.conn() as c:
            en = dict(search_skills(c, "spot", 25, "en"))["spot_hidden"]
            zh = dict(search_skills(c, "spot", 25, "zh"))["spot_hidden"]
            both = dict(search_skills(c, "spot", 25))["spot_hidden"]
        self.assertEqual(en, "Spot Hidden")
        self.assertIsNotNone(CJK.search(zh))
        self.assertNotIn("Spot Hidden", zh)
        self.assertEqual(both, f"Spot Hidden / {zh}")

        auto = self.bot.tree.get_command("check")._params["target_or_skill"].autocomplete
        for user in (ALICE, KEEPER):                              # with and without an investigator
            for typed in ("", "s", "luck"):
                names = [c.name for c in self.arun(auto(it(user), typed))]
                self.assertTrue(names or user == KEEPER, typed)
                for name in names:
                    self.assertIsNone(CJK.search(name), name)
        for typed in ("", "spot"):
            for choice in self.arun(self.character_cog.skill_autocomplete(it(ALICE), typed)):
                self.assertIsNone(CJK.search(choice.name), choice.name)
        self.assertIn("Luck 50", [c.name for c in self.arun(auto(it(ALICE), "luck"))])
        self.assertIn("Spot Hidden 60 (Ada)", [c.name for c in self.arun(auto(it(ALICE), "spot"))])
        self.assertIn("Spot Hidden 60 (Ada)", [c.name for c in self.arun(auto(it(ALICE), zh))])   # Chinese input

        with self.conn() as c:                                    # a Chinese-language user gets Chinese
            set_language(c, ALICE, "zh")
        for typed in ("spot", zh):
            names = [c.name for c in self.arun(auto(it(ALICE), typed))]
            self.assertIn(f"{zh} 60 (Ada)", names)                # the trained skill, with its value
            self.assertFalse(any("Spot Hidden" in n for n in names), names)
        self.assertTrue(all(CJK.search(c.name) for c in self.arun(auto(it(ALICE), "luck"))))

        with self.conn() as c:                                    # /language still switches the lists
            set_language(c, ALICE, "both")
        names = [c.name for c in self.arun(auto(it(ALICE), "luck"))]
        self.assertTrue(any(n.startswith("Luck / ") and CJK.search(n) for n in names), names)
        self.assertIn(f"Spot Hidden / {zh} 60 (Ada)", [c.name for c in self.arun(auto(it(ALICE), "spot"))])
        self.assertTrue(any(CJK.search(c.name)
                            for c in self.arun(self.character_cog.skill_autocomplete(it(ALICE), "spot"))))

    def test_occupation_lists_follow_the_users_language(self):
        from cocbot.i18n import skill_names
        from cocbot.occupations import catalogue
        from cocbot.preferences import set_language
        from cocbot.ui.creation_text import occupation_detail, occupation_label
        with self.conn() as c:
            occs = {o.key: o for rs in ("coc7e", "pulp") for o in catalogue.search(c, ALICE, "", limit=1000, ruleset=rs)}
            names = skill_names(c, "en")
            doctor_zh = c.execute("SELECT name_zh FROM occupations WHERE key='doctor'").fetchone()[0]
        self.assertGreater(len(occs), 150)
        self.assertTrue(CJK.search(doctor_zh))
        noted = 0
        for occ in occs.values():
            with self.subTest(occ=occ.key):
                self.assertIsNone(CJK.search(occupation_label(occ, "en")))
                for field, value in occupation_detail(occ, names, "en"):
                    # the import notes ("⚠ approximation: ...") quote Chinese source terms: docs/PULP.md section 7
                    kept = [line for line in value.split("\n") if not line.startswith("⚠ ")]
                    self.assertIsNone(CJK.search(field + "\n".join(kept)), field)
                noted += bool(occ.keeper_note_zh)
                for lang in ("zh", "both") if occ.keeper_note_zh else ():
                    self.assertTrue(any(occ.keeper_note_zh in v for _, v in occupation_detail(occ, names, lang)))
        self.assertGreater(noted, 0)

        auto = self.character_cog.occupation_autocomplete
        for typed in ("", "doc", doctor_zh):                      # a Chinese name is still accepted as input
            found = [c.name for c in self.arun(auto(it(ALICE), typed))]
            self.assertTrue(found, typed)
            for name in found:
                self.assertIsNone(CJK.search(name), name)
        with self.conn() as c:
            set_language(c, ALICE, "both")
        self.assertTrue(any(doctor_zh in c.name and "Doctor" in c.name for c in self.arun(auto(it(ALICE), "doc"))))

    def test_forms_follow_the_users_language(self):
        """The three forms that ask for a skill or occupation name: label and example in the user's language."""
        from types import SimpleNamespace
        from apps.discord_bot.creation_views import OccupationSearchModal, SkillSearchModal
        from apps.discord_bot.views import Ctx, SkillModal
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            inv = InvestigatorService(c).get(ALICE, self.ada_id)

        def forms(lang):
            ctx = Ctx(self.db, ALICE, GUILD, lang)
            async def make():
                return [SkillModal(ctx, inv), SkillSearchModal(SimpleNamespace(ctx=ctx, picker=None)),
                        OccupationSearchModal(SimpleNamespace(ctx=ctx, query=None))]
            return self.arun(make())

        def field(form):
            return getattr(form, "skill_input", None) or form.query_input

        self.assertEqual([field(f).placeholder for f in forms("en")], ["Spot Hidden", "Spot Hidden", "doctor"])
        for form in forms("en"):
            self.assertIsNone(CJK.search(field(form).label + field(form).placeholder))
        for lang in ("zh", "both"):
            for form in forms(lang):
                with self.subTest(lang=lang, form=type(form).__name__):
                    if lang == "zh":           # a bilingual label too long for the field falls back to English
                        self.assertTrue(CJK.search(field(form).label))
                    self.assertTrue(CJK.search(field(form).placeholder))

    def test_a_long_number_does_not_break_the_check_list(self):
        auto = self.bot.tree.get_command("check")._params["target_or_skill"].autocomplete
        (choice,) = self.arun(auto(it(ALICE), "9" * 120))
        self.assertLessEqual(len(choice.name), 100)
        self.assertLessEqual(len(choice.value), 100)


if __name__ == "__main__":
    unittest.main()
