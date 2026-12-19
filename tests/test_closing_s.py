"""Closing sweep S: Sanity and healing (docs/PULP.md 2.5, 2.15, "Sanity over a day").

By hand: Ada (Pulp, Masks) at SAN 11, Luck 50, loses 2 and then 10 on failed Sanity rolls: 11 -> 9 -> 0, permanently
insane. Halving the first loss afterwards would give back 1 (0 -> 1); halved first, the same losses end at 0, so the late
reduction is refused and nothing is spent. Erin's Medicine on Ada (24 HP, hit to 10) heals 4 (Extreme, 01): 14; a second
Medicine with no hit since is the day's point, +1: 15. Bob (standard 7e, Lamp, 12 HP, hit to 8): Medicine 1D3 rolls 2
(10); a second asks first. A loss of 5 from SAN 5 leaves 0: no INT roll; a loss of 9 from 45 is indefinitely insane.
"""
import unittest

from tests import test_pulp_discord_play as play
from tests.test_discord_layer import HAVE_DISCORD
from tests.test_lane_rs import ALICE, BOB, ERIN, KEEPER, LAMP_CH, TABLE
from tests.test_lane_rs3 import Message
from tests import test_lane_rs as rs
from tests import test_sweep_s as ss


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class ClosingSTests(rs.RsBase):
    loss = ss.SweepSTests.loss

    def setUp(self):
        super().setUp()
        self.put(san=45, luck=50)

    def test_a_late_reduction_cannot_undo_a_later_loss_to_zero(self):
        self.put(san=11, luck=50)
        first = self.loss(80, "2")
        self.loss(80, "10")
        press = play.it(ALICE, TABLE, message=Message())
        self.arun(first.reduce_button.callback(press))
        self.assertIn("A later Sanity loss of **Ada** stands", play.text_of(press.response.calls[0]))
        self.assertEqual(self.values()[2:], (0, 50))

    def medicine(self, uid, channel, target, *dice):
        play.feed(1, 0, *dice)                                  # 01
        i = play.it(uid, channel)
        self.arun(self.bot.tree.get_command("check").callback(i, "Medicine", 0, None, True, False, None))
        opened = play.it(uid, channel, message=Message())
        self.arun(i.response.calls[0][2]["view"].heal_button.callback(opened))
        pick = opened.response.calls[0][2]["view"]
        pick.select._values = [str(target)]
        picked = play.it(uid, channel)
        self.arun(pick._picked(picked))
        return picked

    def test_a_second_medicine_is_the_days_point_in_pulp_and_asks_in_7e(self):
        self.put(hp=20)
        self.kadjust("Ada", hp="-10")
        self.medicine(ERIN, TABLE, self.ada_id)
        again = self.medicine(ERIN, TABLE, self.ada_id)
        self.assertIn("+1, the day's Medicine point", again.followup.calls[0][0][0])
        self.assertEqual(self.values()[0], 15)
        self.put(iid=self.bob_id, hp=12)
        self.kadjust("Bob", channel=LAMP_CH, hp="-4")
        self.medicine(BOB, LAMP_CH, self.bob_id, 2)
        asked = self.medicine(BOB, LAMP_CH, self.bob_id, 2)
        self.assertIn("already had Medicine", play.text_of(asked.response.calls[0]))
        self.assertEqual(self.values(self.bob_id, self.lamp)[0], 10)

    def test_no_int_roll_at_sanity_zero_and_a_failure_does_not_promise_sanity(self):
        call = self.adjust(san="-9")
        self.assertIn("avoid only the temporary insanity of this shock", play.text_of(call))
        self.put(san=5)
        call = self.kadjust(san="-5")
        self.assertIn("no INT roll for a temporary insanity is made", play.text_of(call))
        view = call[2].get("view")
        self.assertIsNone(getattr(getattr(view, "buttons", None), "int_button", None))


if __name__ == "__main__":
    unittest.main()
