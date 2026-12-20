"""Another bout while insane (Keeper Rulebook pp. 156-158) and getting used to a horror (p. 169).

Ada (Pulp, in Masks at TABLE), SAN 45. Values by hand. The cap: "1/1D8" against "Deep ones" caps at 8. A failed roll
(d100 80) with a 6 on the die loses 6 (6 of 8); a 5 next is cut to 2 (8 of 8); the Keeper reverts that 2 (6 of 8); a
development phase lowers the tally to 5; a 4 then is cut to 3 (8 of 8 again), and a 1 after that loses nothing.
The bout: Ada temporarily insane, a loss of 2 offers the two bout buttons once; the same loss read again offers none.
"""
import unittest

from tests import test_keeper_adjust as rs
from tests import test_pulp_discord_play as play
from tests.test_discord_layer import HAVE_DISCORD, set_input
from tests.test_keeper_adjust import ALICE, KEEPER, TABLE
from tests.test_sanity_loss_buttons import Message


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class RepeatedHorrorsTests(rs.KeeperAdjustBase):
    def setUp(self):
        super().setUp()
        self.put(san=45, luck=50)

    def loss(self, typed, creature, die):
        play.feed(0, 8)                                          # d100 80: a failure
        i = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, "SAN", 0, None, True, False, None))
        view = i.response.calls[0][2]["view"]
        press = play.it(KEEPER, TABLE, message=Message())
        self.arun(view.sanity_button.callback(press))
        modal = press.response.calls[0][1][0]
        set_input(modal.loss, typed)
        set_input(modal.creature, creature)
        play.feed(die)
        submit = play.it(KEEPER, TABLE)
        self.arun(modal.on_submit(submit))
        return play.text_of(submit.response.calls[0])

    def tally(self):
        from cocbot.campaigns.sanity_used import tallies
        with self.conn() as c:
            return [(t.name, t.lost, t.cap) for t in tallies(c, self.cid, self.ada_id)]

    def test_the_cap_across_a_revert_and_a_development_phase(self):
        from cocbot.campaigns.service import CampaignService
        self.loss("1/1D8", "Deep ones", 6)
        text = self.loss("1/1D8", " deep ONES", 5)
        self.assertIn("**Ada** has lost 6 of 8 to *Deep ones*: this loss of 5 becomes 2", text)
        self.assertEqual(self.values()[2], 37)
        ev = self.q("SELECT MAX(event_id) FROM campaign_events WHERE kind='resource'")[0][0]
        with self.conn() as c:
            CampaignService(c).revert(KEEPER, self.cid, ev)
        self.assertEqual(self.tally(), [("Deep ones", 6, 8)])
        i = play.it(KEEPER, TABLE)
        self.keeper_cmd("development", i)
        self.assertIn("each tally fell by 1.\n• Ada: Deep ones 6 → 5/8", play.text_of(i.response.calls[0]))
        text = self.loss("1/1D8", "Deep ones", 4)
        self.assertIn("has lost 5 of 8 to *Deep ones*: this loss of 4 becomes 3", text)
        text = self.loss("1/1D8", "Deep ones", 1)
        self.assertIn("**Ada** is used to *Deep ones* (8 of 8", text)
        self.assertEqual((self.values()[2], self.tally()), (36, [("Deep ones", 8, 8)]))

    def test_a_loss_while_insane_offers_the_bout_once(self):
        from apps.discord_bot.sanity_day_views import buttons_for
        from cocbot.campaigns import sanity_day as SD
        call = self.adjust(san="-6")
        play.feed(3, 2, 7)                                       # INT 23 of 80: temporarily insane for 7 hours
        self.arun(call[2]["view"].buttons.int_button.callback(play.it(ALICE, TABLE, message=Message())))
        call = self.kadjust(san="-2")
        self.assertIn("**Ada** is already insane (*Temporarily insane (7 hours)*): this loss brings another bout",
                      play.text_of(call))
        self.assertEqual(len(call[2]["view"].buttons.bout_buttons), 2)
        with self.conn() as c:
            news = SD.assess(c, KEEPER, self.cid, self.ada_id, SD.latest_san_event(c, self.cid, self.ada_id), "en")
        self.assertIsNone(buttons_for(self.db, news, "en"))


if __name__ == "__main__":
    unittest.main()
