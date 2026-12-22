"""The bot says so before Luck or a heal is spent for nothing, and refuses nothing.

Ada (Pulp, in Masks at TABLE): Brawl 25 fumbles at 99 and succeeds at 10; First Aid 30 succeeds at 20.
"""
import unittest

from tests import test_keeper_adjust as rs
from tests import test_pulp_discord_play as play
from tests.fakes import HAVE_DISCORD
from tests.test_keeper_adjust import ALICE, GUILD, KEEPER, TABLE
from cocbot.characters.service import InvestigatorService
from cocbot.campaigns.service import CampaignService
from cocbot.pulp.service import PulpService

NO_ROLL = "The bot finds no roll by **Ada**"
NO_HEAL_ROLL = "The bot found no successful First Aid roll"


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class LuckHealingWarningsTests(rs.KeeperAdjustBase):
    pulp_cmd = play.PulpDiscordTests.pulp_cmd

    def check(self, subject, natural):
        play.feed(natural % 10, natural // 10)
        i = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, subject, 0, None, True, False, None))
        from tests.helpers import posted        # a weapon skill asks its weapon first
        posted(self.arun, i, lambda: play.it(ALICE, TABLE))

    def test_ignoring_a_fumble_warns_only_when_there_is_none(self):
        """No roll: the prompt says the Luck buys nothing and still offers Confirm; after a fumble: no warning."""
        call = self.pulp_cmd("shrug_fumble", play.it(ALICE, TABLE))
        self.assertIn(NO_ROLL, play.text_of(call))
        self.assertIn("view", call[2])                              # informs, never refuses
        self.check("Brawl", 99)
        call = self.pulp_cmd("shrug_fumble", play.it(ALICE, TABLE))
        self.assertNotIn("⚠️", play.text_of(call))

    def test_heal_typed_with_no_roll_behind_it_says_so(self):
        """/pulp heal heals in both cases; with no First Aid success in the window its post says no roll was found."""
        self.put(hp=10)
        play.feed(3)
        text = play.text_of(self.pulp_cmd("heal", play.it(ALICE, TABLE), play.choice("first_aid")))
        self.assertIn(NO_HEAL_ROLL, text)
        self.assertEqual(self.values()[0], 13)
        self.check("First Aid", 20)
        play.feed(3)
        self.assertNotIn(NO_HEAL_ROLL, play.text_of(self.pulp_cmd("heal", play.it(ALICE, TABLE), play.choice("first_aid"))))

    def test_keeper_first_aid_without_a_patient_button(self):
        chars = InvestigatorService(self.reader)
        own = chars.create(KEEPER, "Chrome Zed", ruleset="pulp")
        PulpService(self.reader).set_archetype(KEEPER, own.id, "beefcake")
        chars.set_characteristics(KEEPER, own.id, play.FULL)
        chars.finalize(KEEPER, own.id)
        chars.select(KEEPER, own.id, GUILD)
        self.put(hp=12)
        self.kadjust(hp="-16")
        post = play.PulpDiscordTests.check(self, KEEPER, "First Aid", 0, 2, channel=TABLE)
        play.feed(2)
        text = play.text_of(self.pulp_cmd("heal", play.it(ALICE, TABLE), play.choice("first_aid")))
        self.assertEqual(self.values()[0], 2)
        self.assertNotIn("still carries", text)
        self.assertIn("/keeper adjust", post["embed"].description)

    def test_full_party_has_no_remaining_heal_offer(self):
        self.put(hp=23)
        play.feed(1)
        text = play.text_of(self.pulp_cmd("heal", play.it(ALICE, TABLE), play.choice("first_aid")))
        self.assertEqual(self.values()[0], 24)
        self.assertIn(NO_HEAL_ROLL, text)
        self.put(hp=22)
        self.check("First Aid", 20)
        play.feed(2)
        text = play.text_of(self.pulp_cmd("heal", play.it(ALICE, TABLE), play.choice("first_aid")))
        self.assertEqual(self.values()[0], 24)
        self.assertNotIn("still carries", text)
        self.assertNotIn(NO_HEAL_ROLL, text)

    def test_standard_success_cannot_heal_personal_pulp_hero(self):
        CampaignService(self.reader).leave(ALICE, self.cid)
        chars = InvestigatorService(self.reader)
        other = chars.create(ALICE, "Other", ruleset="coc7e")
        chars.set_characteristics(ALICE, other.id, play.FULL)
        chars.finalize(ALICE, other.id)
        chars.select(ALICE, other.id, GUILD)
        play.PulpDiscordTests.check(self, ALICE, "First Aid", 0, 2)
        chars.select(ALICE, self.ada_id, GUILD)
        self.put(hp=12)
        play.feed(2)
        text = play.text_of(self.pulp_cmd("heal", play.it(ALICE), play.choice("first_aid")))
        self.assertNotIn("still carries", text)

    def test_a_concealed_roll_is_never_named_to_the_player(self):
        """A concealed check the Keeper rolled for Ada (a fumble) is left out of her warnings."""
        from cocbot.campaigns.concealed import concealed_check
        from tests.test_keeper_adjust import KEEPER
        play.feed(9, 9)
        with self.conn() as c:
            concealed_check(c, KEEPER, self.cid, self.ada_id, "Spot Hidden")
        text = play.text_of(self.pulp_cmd("shrug_fumble", play.it(ALICE, TABLE)))
        self.assertIn(NO_ROLL, text)
        self.assertNotIn("Spot Hidden", text)


if __name__ == "__main__":
    unittest.main()
