"""Sanity reductions, one Mythos gain per horror, and the bout every insanity begins with.

Ada (Pulp, in Masks at TABLE): SAN 45 of 99, Luck 50. Bob (standard 7e, in Lamp at LAMP_CH): SAN 45. By hand: a
failed SAN roll (80) with "0/1D10" and an 8 loses 8 (45 -> 37); the Keeper gives back 3 (40); halving the 8 costs
16 Luck and gives back the 4 it removes (40 -> 44, never above 99). A second loss of 4 (44 -> 40) halved gives back 2
(-> 42). A loss of 9 at once from 45 reaches a fifth of 45 (9): indefinitely insane, and an INT roll is due.
"""
import unittest

from tests import test_keeper_adjust as rs
from tests import test_pulp_discord_play as play
from tests.test_discord_layer import HAVE_DISCORD, set_input
from tests.test_keeper_adjust import ALICE, BOB, KEEPER, LAMP_CH, TABLE
from tests.test_sanity_loss_buttons import Message


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class SanityLossReductionsTests(rs.KeeperAdjustBase):
    def setUp(self):
        super().setUp()
        self.put(san=45, luck=50)

    def loss(self, natural, typed, *dice):
        play.feed(natural % 10, natural // 10)
        i = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, "SAN", 0, None, True, False, None))
        view = i.response.calls[0][2]["view"]
        press = play.it(KEEPER, TABLE, message=Message())
        self.arun(view.sanity_button.callback(press))
        modal = press.response.calls[0][1][0]
        set_input(modal.loss, typed)
        play.feed(*dice)
        submit = play.it(KEEPER, TABLE)
        self.arun(modal.on_submit(submit))
        return submit.response.calls[0][2].get("view")

    def halve(self, view):
        press = play.it(ALICE, TABLE, message=Message())
        self.arun(view.reduce_button.callback(press))
        confirm = press.response.calls[0][2]["view"]
        self.arun(confirm.confirm_button.callback(play.it(ALICE, TABLE)))

    def test_a_reduction_gives_back_what_it_took_whatever_changed_since(self):
        first = self.loss(80, "0/1D10", 8)
        self.assertEqual(self.values()[2], 37)
        self.kadjust(san="+3")
        self.halve(first)
        self.assertEqual(self.values()[2:], (44, 34))
        second = self.loss(80, "0/1D10", 4)
        self.halve(second)
        self.assertEqual(self.values()[2:], (42, 26))

    def test_no_halving_after_a_successful_sanity_roll(self):
        from cocbot.campaigns import sanity_loss as SL
        from cocbot.characters.service import InvalidState
        view = self.loss(20, "1/1D6")
        self.assertFalse(getattr(view, "reduce_button", None))        # no Reduce with Luck on the post
        roll_id = self.q("SELECT MAX(roll_id) FROM rolls")[0][0]
        with self.conn() as c, self.assertRaises(InvalidState):
            SL.preview_reduce(c, ALICE, roll_id, play.GUILD, TABLE)
        self.assertEqual(self.values()[2:], (44, 50))

    def test_one_horror_gives_one_mythos_gain(self):
        call = self.adjust(san="-9")
        buttons = call[2]["view"].buttons
        play.feed(2, 4, 8)                                    # INT 42: a success; 8 hours
        i = play.it(ALICE, TABLE, message=Message())
        self.arun(buttons.int_button.callback(i))
        temporary = i.followup.calls[-1][1]["view"].buttons
        self.arun(buttons.mythos_button.callback(play.it(KEEPER, TABLE, message=Message())))
        again = play.it(KEEPER, TABLE, message=Message())
        self.arun(temporary.mythos_button.callback(again))
        self.assertIn("one horror brings one gain", play.text_of(again.response.calls[0]))
        self.assertEqual(self.q("SELECT value FROM investigator_skills WHERE investigator_id=? AND "
                                "skill_key='cthulhu_mythos'", self.ada_id), [(5,)])

    def test_every_insanity_begins_with_a_bout_in_either_ruleset(self):
        for a in (4, 4):
            self.adjust(san=f"-{a}")
        call = self.adjust(san="-1")                          # 9 today: indefinitely insane
        buttons = call[2]["view"].buttons
        self.assertEqual(len(buttons.bout_buttons), 2)
        self.assertIn("begins with a bout of madness", play.text_of(call))
        bob = self.adjust(BOB, LAMP_CH, san="-5")[2]["view"].buttons     # standard 7e: INT due
        play.feed(1, 1, 8)
        i = play.it(BOB, LAMP_CH, message=Message())
        self.arun(bob.int_button.callback(i))
        bout = i.followup.calls[-1][1]["view"].buttons.bout_buttons[0]
        play.feed(6, 4)
        press = play.it(KEEPER, LAMP_CH, message=Message())
        self.arun(bout.callback(press))
        self.assertIn("Bout of Madness (7e): Real Time", play.text_of(press.response.calls[0]))
        self.assertIn("Faint", play.text_of(press.response.calls[0]))


if __name__ == "__main__":
    unittest.main()
