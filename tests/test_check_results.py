"""Five places where a check gave the wrong answer (fumble range, improvement check, dice on SAN/Luck,
the headline of a missed required level, and four small ones)."""
import unittest
from types import SimpleNamespace

from cocbot.campaigns.checks import plan_check
from cocbot.characters.check_target import CheckTargetError
from engine.rolling import dice
from cocbot.mechanics.checks import SuccessLevel
from cocbot.rolls.improvement import unheld
from cocbot.ui.roll_text import detail_fields, recent_line, result_lines
from tests.helpers import SeqRandom
import tests.test_keeper_discord as kd
import tests.test_rolls as tr
from tests.fakes import HAVE_DISCORD
from tests.test_rolls import ALICE, BOB, GUILD, KEEPER, LOUNGE, TABLE, d100


def improvement_line(roll):
    return dict(detail_fields(roll, [], None, "en", None))["📈"]


class CheckResultsTests(tr.Base):
    def test_hard_check_on_70_rolling_96_is_a_fumble(self):
        roll = self.check(ALICE, "DEX", 96, difficulty="hard")             # DEX 70: Hard needs 35
        self.assertEqual(roll.natural_level, SuccessLevel.FUMBLE)
        self.assertEqual(self.rolls.luck_status(ALICE, roll.id).reason, "luck_not_on_fumble")
        self.assertEqual(self.check(ALICE, "DEX", 96).natural_level, SuccessLevel.FAIL)      # Regular: 70 >= 50
        camp = self.campaign()
        self.camps.set_rules(KEEPER, camp.id, fumble="only_100")
        self.assertEqual(self.check(ALICE, "DEX", 96, channel=TABLE, difficulty="hard").natural_level,
                         SuccessLevel.FAIL)                                 # the campaign's 100-only rule holds

    def test_bonus_die_and_two_skills_earn_no_improvement_check(self):
        dice.set_rng(SeqRandom([0, 2, 5]))                                  # units 0; tens 2, 5: 20 with a bonus die
        plan = plan_check(self.conn, ALICE, GUILD, LOUNGE, "Spot Hidden")
        roll = self.rolls.roll_check(plan, ALICE, guild_id=GUILD, channel_id=LOUNGE, bonus_penalty=1)
        self.assertEqual(roll.natural_level, SuccessLevel.SUCCESS)                     # 20 vs 25
        self.assertFalse(roll.improvement_eligible)
        self.assertIn("bonus die", improvement_line(roll))
        for skill in ("Credit Rating", "Cthulhu Mythos"):
            r = self.check(ALICE, skill, 1)
            self.assertFalse(r.improvement_eligible, skill)
            self.assertIn("never earns one", improvement_line(r))
        self.assertTrue(self.check(ALICE, "Spot Hidden", 10).improvement_eligible)            # control
        self.inv.select(ALICE, self.inv.create(ALICE, "Lark").id, GUILD)
        draft = self.check(ALICE, "Spot Hidden", 10)
        why, = [str(reason) for _, reason in unheld(self.conn, draft)]
        history = dict(detail_fields(draft, [], None, "en", None, conn=self.conn))["📈"]
        self.assertTrue(all("Lark" in line and "draft" in line for line in (why, history)))
        family = self.check(ALICE, "Art/Craft", 1)
        reason, = [str(why) for _, why in unheld(self.conn, family)]
        history = dict(detail_fields(family, [], None, "en", None, conn=self.conn))["📈"]
        self.assertTrue(all("specialization" in line and "draft" not in line for line in (reason, history)))

    def test_typed_dice_refused_before_sanity_and_luck(self):
        from engine.errors import InvalidState
        dice.set_rng(SeqRandom([]))
        plan = plan_check(self.conn, ALICE, GUILD, LOUNGE, "Sanity")
        with self.assertRaisesRegex(InvalidState, "154.*self-help"):
            self.rolls.roll_check(plan, ALICE, bonus_penalty=-1)
        plan = plan_check(self.conn, ALICE, GUILD, LOUNGE, "Luck")
        with self.assertRaisesRegex(InvalidState, "220"):
            self.rolls.roll_check(plan, ALICE, bonus_penalty=1)
        self.assertEqual(result_lines(self.check(ALICE, "SAN", 10), "en"), [])                  # no dice asked

    def test_missed_required_level_is_headed_as_a_failure(self):
        roll = self.check(ALICE, "Spot Hidden", 20, difficulty="hard")       # 25: Regular success, Hard needs 12
        self.assertEqual((roll.effective_level, roll.headline), (SuccessLevel.SUCCESS, SuccessLevel.FAIL))
        self.assertIn("Rolled: **Regular success**", result_lines(roll, "en"))
        self.assertIn("Failure (Regular success) ❌", recent_line(roll, "en"))

    def test_skill_typed_with_its_group(self):
        for text, key in (("Firearms (Handgun)", "handgun"), ("Fighting (Brawl)", "brawl")):
            self.assertEqual(plan_check(self.conn, ALICE, GUILD, LOUNGE, text).target.key, key)
        with self.assertRaises(CheckTargetError):
            plan_check(self.conn, ALICE, GUILD, LOUNGE, "Fighting (Handgun)")

    def test_no_investigator_is_told_a_number_works_for_a_skill(self):
        with self.assertRaises(CheckTargetError) as e:
            plan_check(self.conn, BOB, GUILD, LOUNGE, "Dodge")
        self.assertIn("/check <number>", str(e.exception))


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class CheckResultsDiscordTests(unittest.TestCase):
    setUp = kd.KeeperDiscordTests.setUp
    tearDown = kd.KeeperDiscordTests.tearDown
    arun = kd.KeeperDiscordTests.arun
    call = kd.KeeperDiscordTests.call
    conn = kd.KeeperDiscordTests.conn
    setup_campaign = kd.KeeperDiscordTests.setup_campaign

    def roll(self, text, natural, difficulty=None):
        self.addCleanup(dice.set_rng, dice.current_rng())     # the borrowed tearDown leaves the dice alone
        d100(natural)
        interaction = kd.it(kd.ALICE)
        choice = SimpleNamespace(value=difficulty) if difficulty else None
        self.arun(self.bot.tree.get_command("check").callback(interaction, text, 0, choice))
        return interaction.response.calls[0][2]["embed"]

    def test_headline_and_luck_footer(self):
        from cocbot.campaigns.service import CampaignService
        cid = self.setup_campaign()
        with self.conn() as conn:
            CampaignService(conn).set_rules(kd.KEEPER, cid, luck_spending=True)
        embed = self.roll("Spot Hidden", 20, "hard")
        self.assertIn("FAILURE", embed.title)
        self.assertNotIn("SUCCESS", embed.title)
        self.assertIn("Rolled: **Regular success**", embed.description)
        self.assertIn("Luck spending on", embed.footer.text)               # a skill roll can take Luck
        self.assertNotIn("Luck spending on", self.roll("SAN", 20).footer.text)

    def test_leave_confirmation_asks(self):
        self.setup_campaign()
        _, args, kw = self.call(self.campaign_cog, "leave", kd.it(kd.ALICE))
        text = args[0] if args else kw.get("content") or ""
        self.assertIn("Leave **Masks**?", text)
        self.assertNotIn("You left", text)


if __name__ == "__main__":
    unittest.main()
