"""Fork additions outside Pulp: hidden rolls (/check hidden:True, /roll hidden:True) and English-only
menus for an English-language user (docs/PULP.md section 7)."""
import asyncio
import random
import re
import unittest

from engine.rolling import dice
from tests.fakes import HAVE_DISCORD
from tests.test_roll_discord import ALICE, BOB, FULL, GUILD, KEEPER, LOUNGE, TABLE, d100, it

if HAVE_DISCORD:
    from engine.discord.bot import GameBot, register_commands

# CJK punctuation, CJK ideographs and full-width forms, built from code points so this file stays ASCII
CJK = re.compile("[%s-%s%s-%s%s-%s]" % tuple(chr(c) for c in (0x3000, 0x303F, 0x4E00, 0x9FFF, 0xFF00, 0xFFEF)))


def _ada(conn):
    from cocbot.characters.service import InvestigatorService
    svc = InvestigatorService(conn)
    ada = svc.create(ALICE, "Ada")
    svc.set_characteristics(ALICE, ada.id, FULL)
    ada_id = svc.finalize(ALICE, ada.id).id
    svc.set_skill(ALICE, ada_id, "Spot Hidden", 60)
    svc.select(ALICE, ada_id, GUILD)
    return ada_id


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class HiddenAndEnglishTests(unittest.TestCase):
    def setUp(self):
        from apps.discord_bot.campaigns.campaign_cog import CampaignCog
        from apps.discord_bot.keeper.keeper_cog import KeeperCog
        from apps.discord_bot.sheet.characters_cog import CharacterCog
        from apps.discord_bot.play.luck.pulp_cog import PulpCog

        from tests.helpers import prepared_db
        self.db, self.ada_id = self.enterContext(prepared_db(_ada, in_memory=True))
        self.loop = asyncio.new_event_loop()
        self.bot = GameBot(db_path=self.db)
        self.character_cog = CharacterCog(self.bot, self.db)
        for cog in (self.character_cog, CampaignCog(self.bot, self.db), KeeperCog(self.bot, self.db),
                    PulpCog(self.bot, self.db)):
            self.arun(self.bot.add_cog(cog))
        register_commands(self.bot)

    def tearDown(self):
        dice.set_rng(random.Random())
        try:
            self.loop.run_until_complete(self.bot.close())
        except Exception:
            pass
        self.loop.close()

    def arun(self, coro):
        return self.loop.run_until_complete(coro)

    def conn(self):
        from engine.storage.connection import get_conn
        return get_conn(self.db)

    def check(self, uid, text, natural, channel=LOUNGE, hidden=False):
        d100(natural)
        interaction = it(uid, channel)
        self.arun(self.bot.tree.get_command("check").callback(interaction, text, 0, None, True, hidden))
        return interaction.response.calls[0][2]

    def test_hidden_tick_never_announces_the_skill(self):
        from types import SimpleNamespace
        view = self.check(ALICE, "Spot Hidden", 21, hidden=True)["view"]
        source = SimpleNamespace(id=408, flags=SimpleNamespace(ephemeral=True))
        tick = it(ALICE, message=source)
        tick.client = self.bot
        self.arun(view.tick_button.callback(tick))
        self.assertEqual(tick.response.calls[0][0], "edit_message")
        self.assertFalse(tick.followup.calls)
        with self.conn() as tx:
            self.assertEqual([row[0] for row in tx.execute("SELECT delivery FROM sheet_outbox WHERE interaction_id=?",
                                                           (str(tick.id),))], ["quiet"])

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
        cmd = self.bot.tree.get_command("roll")
        shown, hidden = it(ALICE), it(ALICE)
        self.arun(cmd.callback(shown, "1d6"))
        self.arun(cmd.callback(hidden, "1d6", True))
        self.assertFalse(shown.response.calls[0][2].get("ephemeral"))
        self.assertTrue(hidden.response.calls[0][2]["ephemeral"])
        self.assertEqual(self.visibility(), [])                   # /roll is never stored

        self.assertFalse(self.check(ALICE, "50", 40).get("ephemeral"))
        self.assertTrue(self.check(ALICE, "50", 40, hidden=True)["ephemeral"])
        self.assertTrue(self.check(KEEPER, "50", 40, hidden=True)["ephemeral"])     # no investigator at all
        self.assertEqual(self.visibility(), ["public", "private", "private"])

    def test_a_public_rolls_tick_names_its_hero_to_anyone_else(self):
        """A stranger and the Keeper pressing Ada's Tick on her public roll are told whose it is; the same press on
        her hidden roll's private buttons names no one."""
        from types import SimpleNamespace
        self.campaign()
        public = self.check(ALICE, "Spot Hidden", 30, channel=TABLE)["view"]
        hidden = self.check(ALICE, "Spot Hidden", 30, hidden=True)["view"]
        for who in (BOB, KEEPER):
            press = it(who, TABLE)
            press.message = SimpleNamespace(flags=SimpleNamespace(ephemeral=False), id=1)
            self.arun(public.tick_button.callback(press))
            self.assertEqual(press.response.calls[0][1][0], "⚠️ Only Ada’s player can use this.")
            press = it(who, LOUNGE)
            press.message = SimpleNamespace(flags=SimpleNamespace(ephemeral=True), id=2)
            self.arun(hidden.tick_button.callback(press))
            self.assertEqual(press.response.calls[0][1][0], "⚠️ Only the person who opened this can use it.")

        # A late manual tick updates only the saved public post, once even on a retry.
        from unittest.mock import patch
        from tests.test_roll_discord import FakeMessage
        from apps.discord_bot.play.rolls.check_post import roll_embed
        from cocbot.rolls.service import RollService
        from engine.table import results
        post = FakeMessage()
        post.id = 8132
        results.note_post(self.db, None, public.roll_id, str(TABLE), str(post.id))
        with patch("cocbot.rolls.improvement.TICK_WINDOW_SECONDS", -1):
            with self.conn() as tx:
                roll = RollService(tx).get(ALICE, public.roll_id)
            post.embeds = [roll_embed(self.db, roll, "Ada", "en")]
            self.assertIn("/character tick", post.embeds[0].description)
            for _ in range(2):
                cmd = it(ALICE, TABLE)
                cmd.channel = SimpleNamespace(id=TABLE, get_partial_message={post.id: post}.__getitem__)
                self.arun(self.character_cog.tick.callback(self.character_cog, cmd, "Spot Hidden"))
        edit, = post.edits
        self.assertNotIn("/character tick", edit["embed"].description)
        self.assertIn("**Spot Hidden** is ticked", edit["embed"].description)
        self.assertFalse(edit["allowed_mentions"].users)

    def test_a_hidden_rolls_buttons_name_no_one_to_someone_else(self):
        """Someone else pressing a hidden roll's own buttons (Heal, Pay the cost) by id: who can use such a control,
        no hero named, and the same words when the roll is missing."""
        from types import SimpleNamespace
        from apps.discord_bot.play.rolls.roll_actions import hero_refusal
        from apps.discord_bot.play.rolls.roll_views import RollActionsView
        from cocbot.pulp.psychic import _not_theirs
        from cocbot.rolls.service import RollService
        from engine.text.i18n import localize
        private = "Only the person who opened this can use it."
        self.check(ALICE, "50", 40, hidden=True)
        with self.conn() as c:
            roll = RollService(c)._get(c.execute("SELECT max(roll_id) FROM rolls").fetchone()[0])
        press = it(BOB, LOUNGE)
        press.message = SimpleNamespace(flags=SimpleNamespace(ephemeral=True), id=1)
        self.assertEqual(localize(hero_refusal(self.db, press, roll), "en"), private)
        self.assertEqual([localize(_not_theirs("not_yours", r), "en") for r in (roll, None)], [private, private])
        view = RollActionsView(self.db, roll, "Ada", "en")
        for which in ("heal", "psychic"):
            pressed = it(BOB, LOUNGE)
            pressed.message = press.message
            self.arun(view._next(which)(pressed))
            self.assertEqual(pressed.response.calls[0][1][0], f"⚠️ {private}")

    def test_hidden_roll_by_a_campaign_player_is_refused(self):
        """A participant's rolls in a campaign's channels are open to the Keeper; hidden is refused there,
        nothing rolled and nothing logged."""
        camp = self.campaign()                                    # public rolls (the default)
        self.assertFalse(self.check(ALICE, "STR", 40, channel=TABLE).get("ephemeral"))
        self.assertEqual(self.roll_events(camp), 0)               # public rolls are not logged, as before
        d100(40)
        interaction = it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(interaction, "STR", 0, None, True, True))
        kind, args, kw = interaction.response.calls[0]
        self.assertEqual((kind, kw), ("send_message", {"ephemeral": True}))
        self.assertEqual(args[0], "⚠️ Nothing rolled. Ask the Keeper to link a private channel for you both to **Masks** with "
                                  "`/keeper channel link:True`. Roll there without `hidden`.")
        self.assertEqual(self.roll_events(camp), 0)
        self.assertEqual(self.visibility(), ["public"])

    def test_hidden_roll_by_the_keeper_or_an_outsider_stays_out_of_the_campaign_history(self):
        camp = self.campaign()
        self.assertTrue(self.check(KEEPER, "60", 40, channel=TABLE, hidden=True)["ephemeral"])
        self.assertTrue(self.check(BOB, "60", 40, channel=TABLE, hidden=True)["ephemeral"])
        self.assertEqual(self.roll_events(camp), 0)
        self.assertEqual(self.visibility(), ["private", "private"])


    def personal_luck(self):
        with self.conn() as c:
            return c.execute("SELECT luck FROM investigators WHERE investigator_id=?", (self.ada_id,)).fetchone()[0]


    def test_skill_lists_follow_the_users_language(self):
        from cocbot.db.repo_skill_defs import search_skills
        from engine.text.preferences import set_language
        with self.conn() as c:
            en = dict(search_skills(c, "spot", 25, "en"))["spot_hidden"]
            zh = dict(search_skills(c, "spot", 25, "zh"))["spot_hidden"]
            both = dict(search_skills(c, "spot", 25))["spot_hidden"]
        self.assertEqual(en, "Spot Hidden")
        self.assertIsNotNone(CJK.search(zh))
        self.assertNotIn("Spot Hidden", zh)
        self.assertEqual(both, f"Spot Hidden / {zh}")

        auto = self.bot.tree.get_command("check")._params["target_or_skill"].autocomplete
        from cocbot.characters.check_target import resolve_check_target, CheckTargetError
        check = self.bot.tree.get_command("check")
        read = check.extras["read_options"]
        self.assertEqual(self.arun(auto(it(KEEPER), "STR"))[0].value, "STR")
        with self.conn() as c:
            def resolve(raw):
                try:
                    return resolve_check_target(c, ALICE, GUILD, raw)
                except CheckTargetError as exc:
                    return str(exc)
            for choice in self.arun(auto(it(ALICE), "")):
                text = read(it(ALICE), choice.name, None, None, None, 0, None)[0]
                with self.subTest(label=choice.name):
                    self.assertEqual(resolve(text), resolve(choice.value))
        weapon = self.arun(check._params["weapon"].autocomplete(it(ALICE), ""))[0]
        self.assertEqual(read(it(ALICE), "50", None, weapon.name, None, 0, None)[2], weapon.value)
        hero = self.arun(self.character_cog.live_autocomplete(it(ALICE), "Ada"))[0]
        self.assertEqual(self.character_cog._investigator(it(ALICE), hero.name), str(self.ada_id))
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


    def test_forms_follow_the_users_language(self):
        """Editor and search forms use the player's language, including fields beyond the first."""
        from types import SimpleNamespace
        from apps.discord_bot.creation.skill_picker_views import SkillSearchModal
        from apps.discord_bot.creation.occupation_views import OccupationSearchModal
        from apps.discord_bot.posts.panels import Ctx
        from apps.discord_bot.sheet.editor import modal as editor_form
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            inv = InvestigatorService(c).get(ALICE, self.ada_id)

        def forms(lang):
            ctx = Ctx(self.db, ALICE, GUILD, lang)
            async def make():
                return [editor_form(ctx, inv, "skill"), SkillSearchModal(SimpleNamespace(ctx=ctx, picker=None)),
                        OccupationSearchModal(SimpleNamespace(ctx=ctx, query=None)),
                        editor_form(ctx, inv, "bio"), editor_form(ctx, inv, "chars2", keys= ("POW", "LUCK")), editor_form(ctx, inv, "resources")]
            return self.arun(make())

        for lang in ("en", "zh", "both"):
            panels = forms(lang)
            from cocbot.characters.check_target import resolve_check_target
            from cocbot.ui.skill_picker import build_search_index, search
            with self.conn() as conn:
                sample = panels[0].children[0].placeholder
                target = resolve_check_target(conn, ALICE, GUILD, sample, pending=[])
                self.assertEqual(target.value, 10)
                query = panels[1].children[0].placeholder
                self.assertIn("survival", search(build_search_index(conn), ["survival"], query))
            for form in panels:
                with self.subTest(lang=lang, form=type(form).__name__):
                    for field in form.children:
                        title = field.to_component_dict()["label"]
                        self.assertLessEqual(len(title), 45)
                        if lang != "both":     # long bilingual labels fall back to English
                            self.assertEqual(bool(CJK.search(title)), lang == "zh", title)
                        if lang == "both" and form in panels[:2] and field is form.children[0]:
                            continue  # one copyable name, exercised above
                        if field.placeholder and any(c.isalpha() for c in field.placeholder):
                            self.assertEqual(bool(CJK.search(field.placeholder)), lang != "en", field.placeholder)

    def test_a_long_number_does_not_break_the_check_list(self):
        auto = self.bot.tree.get_command("check")._params["target_or_skill"].autocomplete
        (choice,) = self.arun(auto(it(ALICE), "9" * 120))
        self.assertLessEqual(len(choice.name), 100)
        self.assertLessEqual(len(choice.value), 100)


if __name__ == "__main__":
    unittest.main()
