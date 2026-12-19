"""Lane Np: a psychic power's magic-point cost, paid from the check's "Pay the cost" button.

Ada (Pulp, in Masks at TABLE, Psychic Power, Divination 50): MP at most 9 (POW 45 / 5). By hand: Divination costs 1D6;
a 4 takes MP 9 to 5, once.
"""
import unittest

from tests import test_lane_rs as rs
from tests import test_pulp_discord_play as play
from tests.test_discord_layer import HAVE_DISCORD
from tests.test_lane_nb import Message
from tests.test_lane_rs import ALICE, KEEPER, TABLE


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class LaneNpTests(rs.RsBase):
    def setUp(self):
        super().setUp()
        self.reader.execute("INSERT INTO investigator_talents (investigator_id, talent_key, kind, source) "
                            "VALUES (?, 'psychic_power', 'pulp', 'award')", (self.ada_id,))
        self.reader.commit()
        self.skill("Divination", 50)
        self.put(mp=9)

    def skill(self, name, value):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, name, value)

    def check(self, subject, natural, channel=TABLE):
        play.feed(natural % 10, natural // 10)
        i = play.it(ALICE, channel)
        self.arun(self.bot.tree.get_command("check").callback(i, subject, 0, None, True, False, None))
        (call,) = i.response.calls
        return call[2].get("view")

    def press(self, button, message=None, channel=TABLE):
        i = play.it(ALICE, channel, message=message or Message())
        self.arun(button.callback(i))
        return i

    def test_pay_the_cost_lowers_magic_points_once(self):
        view = self.check("Divination", 30)
        self.assertIn("1D6", view.psychic_button.label)
        play.feed(4)
        msg = Message()
        call = self.press(view.psychic_button, msg).response.calls[0]
        self.assertFalse(call[2].get("ephemeral"))
        self.assertIn("MP 9 → 5", play.text_of(call))
        self.assertEqual(self.values()[1], 5)
        self.assertIsNone(getattr(msg.edits[-1]["view"], "psychic_button", None))     # the button is gone
        again = self.press(view.psychic_button).response.calls[0]    # the old button: the stored payment only
        self.assertIn("paid already", play.text_of(again))
        self.assertEqual(self.values()[1], 5)

    # lane Ps (p. 83): a cost above the magic points left. By hand: Divination 1D6 rolls 6 with MP 2: nothing is
    # taken until CON (55) is rolled; a 10 passes: MP 2 -> 0 and the other 4 off HP 24 -> 20, both in the history
    # under the roller; a 90 fails: MP 2 -> 0, HP kept, Ada marked Unconscious.
    def short_cost_then_con(self, con_natural):
        from apps.discord_bot.pulp_psychic import PsychicConView
        self.put(mp=2, hp=24)
        view = self.check("Divination", 30)
        play.feed(6)
        pay = self.press(view.psychic_button)
        con_view = pay.response.calls[0][2]["view"]
        self.assertIsInstance(con_view, PsychicConView)
        self.assertEqual(self.values()[:2], (24, 2))             # nothing taken yet
        play.feed(con_natural % 10, con_natural // 10)
        press = self.press(con_view.con_button)
        (posted,) = press.followup.calls
        return posted[0][0]

    def test_con_success_splits_the_cost_between_mp_and_hp(self):
        text = self.short_cost_then_con(10)
        self.assertIn("MP 2 → 0; 4 from hit points: HP 24 → 20.", text)
        self.assertEqual(self.values()[:2], (20, 0))
        changes = self.q("SELECT field, old_value, new_value FROM campaign_events WHERE kind='resource' "
                         "AND campaign_id=? ORDER BY event_id", self.cid)
        self.assertEqual([tuple(map(str, c)) for c in changes], [("hp", "24", "20"), ("mp", "2", "0")])

    def test_con_failure_marks_unconscious_and_keeps_hp(self):
        text = self.short_cost_then_con(90)
        self.assertIn("falls unconscious and the power does not work. MP 2 → 0; no hit points lost.", text)
        self.assertEqual(self.values()[:2], (24, 0))
        self.assertEqual(self.q("SELECT state_key FROM campaign_conditions WHERE removed_at IS NULL"),
                         [("unconscious_con",)])


if __name__ == "__main__":
    unittest.main()
