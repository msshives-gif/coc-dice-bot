"""Batch 16 R: combined rolls (cocbot/rolls/combined.py; docs/ROLLS.md section 15).

Ada (Pulp, Masks at TABLE): Spot Hidden 60, Psychology 30, Luck 50. By hand: a 45 is a Regular success against 60 and
a failure against 30; both needed, the roll fails, and Luck is priced against 30 (45 - 30 = 15). Bob (standard 7e,
Lamp, Luck spending on), the same skills: a 20 is Hard against 60 and Regular against 30, so both earn a tick, and Luck
to Hard (30 // 2 = 15) costs 5 and, in standard 7e as in Pulp, takes both ticks back (a roll Luck changed earns none).
"""
import unittest

from tests import test_lane_rs as rs
from tests import test_pulp_discord_play as play
from tests.test_discord_layer import HAVE_DISCORD, set_input
from tests.test_lane_rs import ALICE, BOB, KEEPER, LAMP_CH, TABLE
from tests.test_roll_discord import FakeMessage, d100


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class CombinedRollTests(rs.RsBase):
    def setUp(self):
        super().setUp()
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            s = InvestigatorService(c)
            for uid, iid in ((ALICE, self.ada_id), (BOB, self.bob_id)):
                s.set_skill(uid, iid, "Spot Hidden", 60)
                s.set_skill(uid, iid, "Psychology", 30)
            CampaignService(c).set_rules(KEEPER, self.lamp, luck_spending=True)

    def roll(self, uid, channel, natural, first="Spot Hidden", **kw):
        d100(natural)
        i = play.it(uid, channel)
        self.arun(self.bot.tree.get_command("check").callback(i, first, 0, None, True, **kw))
        return i.response.calls[0][2]

    def test_verdict_luck_and_push_follow_both_values(self):
        kw = self.roll(ALICE, TABLE, 45, also="Psychology")
        self.assertIn("FAILURE", kw["embed"].title)
        self.assertIn("Psychology did not succeed", kw["embed"].description)
        view = kw["view"]
        self.assertIsNotNone(view.push_button)
        msg = FakeMessage()
        click = play.it(ALICE, TABLE, message=msg)
        self.arun(view.luck_button.callback(click))
        confirm = click.response.calls[0][2]["view"]
        self.assertTrue(confirm.option_buttons[0].label.startswith("Regular:"))
        self.assertTrue(confirm.option_buttons[0].label.endswith("15 Luck"))
        self.arun(confirm.option_buttons[0].callback(play.it(ALICE, TABLE)))
        self.assertIn("SUCCESS", msg.edits[-1]["embed"].title)
        self.assertEqual(self.q("SELECT luck FROM investigators WHERE investigator_id=?", self.ada_id), [(35,)])
        # a second failed combined roll, pushed: the pushed roll is one roll against both again (Psychology first)
        kw = self.roll(ALICE, TABLE, 45, first="Psychology", also="Spot Hidden")
        press = play.it(ALICE, TABLE, message=FakeMessage())
        self.arun(kw["view"].push_button.callback(press))
        modal = press.response.calls[0][1][0]
        set_input(modal.line, "She looks again")
        d100(25)
        sub = play.it(ALICE, TABLE)
        self.arun(modal.on_submit(sub))
        desc = sub.response.calls[0][2]["embed"].description
        self.assertIn("against Psychology 30: Regular success", desc)
        self.assertIn("against Spot Hidden 60: Hard success", desc)
        self.assertIn("both succeed", desc)
        self.assertEqual(self.q("SELECT roll_id, subject_key, mode FROM roll_combined"),
                         [(1, "psychology", "both"), (2, "spot_hidden", "both")])

    def test_each_skill_earns_its_own_tick_and_luck_takes_both_back(self):
        from cocbot.rolls.service import RollService
        kw = self.roll(BOB, LAMP_CH, 20, also="Psychology")
        self.assertEqual(kw["view"].tick_button.label, "Tick Spot Hidden + Psychology")
        self.arun(kw["view"].tick_button.callback(play.it(BOB, LAMP_CH, message=FakeMessage())))
        ticks = "SELECT skill_key FROM investigator_ticks WHERE roll_id=1 ORDER BY skill_key"
        self.assertEqual(self.q(ticks), [("psychology",), ("spot_hidden",)])
        with self.conn() as c:
            out = RollService(c).spend_luck(BOB, 1, "hard")
        # a roll that Luck changed earns no tick (batch 16 P1-7): both ticks this roll set are withdrawn
        self.assertEqual((out.luck_before - out.luck_after, out.tick_withdrawn), (5, "psychology+spot_hidden"))
        self.assertEqual(self.q(ticks), [])


    def test_an_offer_of_one_skill_reads_that_skill_and_the_verdict(self):
        """Fix FX16 B-1: Heal follows First Aid's own result and the verdict, in either position, at the lower level."""
        from apps.discord_bot.pulp_next import heal_roll
        from cocbot.characters.service import InvestigatorService
        from cocbot.mechanics.checks import SuccessLevel
        from cocbot.rolls.service import RollService
        self.put(self.erin_id, hp=6)
        with self.conn() as c:
            for skill, value in (("First Aid", 30), ("Spot Hidden", 60)):
                InvestigatorService(c).set_skill(ALICE, self.ada_id, skill, value)
        for first, second in (("First Aid", "Spot Hidden"), ("Spot Hidden", "First Aid")):
            kw = self.roll(ALICE, TABLE, 41, first, also=second, need=play.choice("either"))
            self.assertIn("SUCCESS", kw["embed"].title)
            self.assertIsNone(kw["view"].heal_button)      # First Aid 30 failed at 41: Spot Hidden heals nobody
        with self.conn() as c:
            for skill, value in (("First Aid", 60), ("Psychology", 30)):
                InvestigatorService(c).set_skill(ALICE, self.ada_id, skill, value)
        for n, (first, second) in enumerate((("First Aid", "Psychology"), ("Psychology", "First Aid")), start=3):
            kw = self.roll(ALICE, TABLE, 10, first, also=second)
            self.assertIsNotNone(kw["view"].heal_button)
            with self.conn() as c:      # Extreme against 60, Hard against 30: both needed, the heal reads Hard
                self.assertEqual(heal_roll(RollService(c)._get(n)).effective_level, SuccessLevel.HARD)
        with self.conn() as c:          # fix FX16 B-1b: a fumble's harm follows the skill that fumbled, second too
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Psychoanalysis", 30)
        kw = self.roll(ALICE, TABLE, 97, "Spot Hidden", also="Psychoanalysis")
        self.assertIsNotNone(kw["view"].psy_fumble_button)


if __name__ == "__main__":
    unittest.main()
