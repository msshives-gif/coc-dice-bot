"""The states a wound leaves on a Pulp hero in a campaign (cocbot.pulp.states; docs/PULP.md "States the bot
holds"). Ada (Pulp, in Masks at TABLE): HP at most 24. By hand: a hit of 12 from 10 is at least half the maximum and
reaches 0, so Dying and Unconscious; a hit of 30 from 10 is at least the maximum, so Dead.
"""
import unittest

from tests import test_keeper_adjust as rs
from tests import test_pulp_discord_play as play
from tests.test_roll_followups import Message
from tests.test_keeper_adjust import ALICE, ERIN, KEEPER, TABLE


class PulpWoundStatesTests(rs.KeeperAdjustBase):
    def active(self):
        return self.q("SELECT state_key FROM campaign_conditions WHERE investigator_id=? AND removed_at IS NULL "
                      "AND state_key IS NOT NULL ORDER BY condition_id", self.ada_id)

    def test_dying_is_held_until_first_aid_stabilises(self):
        self.put(hp=10, luck=50)
        call = self.pulp_cmd("wound", play.it(ALICE, TABLE), 12)
        self.assertEqual(self.active(), [("dying",), ("unconscious_zero",)])
        self.assertIn("Condition — → Dying, Condition — → Unconscious", play.text_of(call))
        view = call[2]["view"]
        self.assertEqual([b.label for b in view.children], ["Roll CON (dying)", "Avoid death (all Luck)"])
        for who in (ERIN, KEEPER):          # Avoid death is the player's alone: a Keeper is refused too, and told so
            i = play.it(who, TABLE, message=Message())
            self.arun(view.avoid_button.callback(i))
            self.assertEqual(play.text_of(i.response.calls[0]), "⚠️ Only Ada’s player can use this.")
        play.feed(0, 3)                                         # CON 55: 30 holds on
        i = play.it(ALICE, TABLE, message=Message())
        self.arun(view.con_button.callback(i))
        (args, kw), = i.followup.calls
        self.assertIn("holds on this round", args[0])
        self.assertEqual(self.active(), [("dying",), ("unconscious_zero",)])
        # Erin's First Aid: the chooser lists the dying Ada first, marked; healing her stabilises her
        with self.conn() as c:
            from cocbot.characters.service import InvestigatorService
            InvestigatorService(c).set_skill(ERIN, self.erin_id, "First Aid", 60)
        self.put(iid=self.erin_id, hp=20)
        play.feed(0, 3)
        roll = play.it(ERIN, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(roll, "First Aid", 0, None, True, False, None))
        press = play.it(ERIN, TABLE, message=Message())
        self.arun(roll.response.calls[0][2]["view"].heal_button.callback(press))
        chooser = press.response.calls[0][2]["view"]
        self.assertEqual(chooser.select.options[0].label, "🩸 DYING · Ada (HP 0/24)")
        chooser.select._values = [str(self.ada_id)]
        play.feed(3)
        pick = play.it(ERIN, TABLE)
        self.arun(chooser.select.callback(pick))
        self.assertIn("**Ada** is stabilised", pick.followup.calls[0][0][0])
        self.assertEqual(self.active(), [])

    def test_typed_dying_roll_offers_the_next_round_then_a_last_choice(self):
        self.put(hp=12, luck=50)
        self.pulp_cmd("wound", play.it(ALICE, TABLE), 12)
        check = self.bot.tree.get_command("check")
        i = play.it(ALICE, TABLE)
        play.feed(0, 3)
        self.arun(check.callback(i, "CON"))
        self.assertIn("Roll CON (dying)", [b.label for b in i.followup.calls[0][1]["view"].children])
        i = play.it(ALICE, TABLE)
        play.feed(9, 8)
        self.arun(check.callback(i, "CON"))
        args, kw = i.followup.calls[0]
        self.assertIn("Blaze of Glory", args[0])
        self.assertIn("Avoid death (all Luck)", [b.label for b in kw["view"].children])

    def test_dead_stays_through_a_gain_and_goes_with_the_hit(self):
        from cocbot.campaigns.service import CampaignService
        self.put(hp=10)
        self.kadjust(hp="-30")
        self.assertEqual(self.active(), [("dead",)])
        hit = self.q("SELECT MAX(event_id) FROM campaign_events WHERE kind='resource' AND field='hp'")[0][0]
        self.assertIn("still marked **Dead**", play.text_of(self.adjust(hp="+5")))
        self.assertEqual(self.active(), [("dead",)])
        gain = self.q("SELECT MAX(event_id) FROM campaign_events WHERE kind='resource' AND field='hp'")[0][0]
        with self.conn() as c:
            svc = CampaignService(c)
            svc.revert(KEEPER, self.cid, gain)                  # 5 -> 0: a revert that lowers HP sets nothing
            self.assertEqual(self.active(), [("dead",)])
            svc.revert(KEEPER, self.cid, hit)                   # 0 -> 10: the hit is undone, and Dead with it
        self.assertEqual(self.active(), [])


    def test_a_killing_hit_on_a_hero_at_0_marks_dead_and_its_revert_takes_it_away(self):
        """A hit on a hero already at 0 writes no hit points but is judged, publicly; its own history line.
        Reverting it puts back the Dying it replaced (the hero is at 0 as before)."""
        self.put(hp=10, luck=50)
        self.adjust(hp="-12")
        self.assertEqual(self.active(), [("dying",), ("unconscious_zero",)])
        call = self.kadjust(hp="-30")
        self.assertFalse(call[2].get("ephemeral"))
        self.assertIn("Condition — → Dead", play.text_of(call))
        self.assertEqual(self.active(), [("unconscious_zero",), ("dead",)])         # Dead in place of Dying
        self.assertEqual([b.label for b in call[2]["view"].children], ["Avoid death (all Luck)"])
        (hit, value), = self.q("SELECT event_id, new_value FROM campaign_events WHERE kind='hp_hit'")
        self.assertEqual(value, "30")
        from cocbot.campaigns.service import CampaignService
        CampaignService(self.reader).revert(KEEPER, self.cid, hit)
        self.assertEqual(self.active(), [("dying",), ("unconscious_zero",)])
        self.assertEqual(self.values()[0], 0)

    def test_an_old_wound_button_after_a_second_hit_is_refused_and_never_the_dying_roll(self):
        """The first hit's Roll CON, pressed once a second hit has taken the hero to 0 (Dying), rolls
        nothing; the dying roll is still read from a plain CON check."""
        view = self.adjust(hp="-12")[2]["view"]                                 # 24 -> 12: Roll CON
        self.adjust(hp="-12")                                                   # 12 -> 0: Dying
        rolls = self.q("SELECT COUNT(*) FROM rolls")
        play.feed(9, 9)
        i = play.it(ALICE, TABLE, message=Message())
        self.arun(view.con_button.callback(i))
        self.assertIn("no longer applies", play.text_of(i.response.calls[0]))
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls"), rolls)
        self.assertEqual(self.active(), [("dying",), ("unconscious_zero",)])

    def test_a_wound_button_pressed_after_its_hit_was_reverted_changes_nothing(self):
        """The press reads the state now; nothing is rolled and no state is set."""
        call = self.pulp_cmd("wound", play.it(ALICE, TABLE), 12)              # 24 -> 12: Roll CON to stay conscious
        view = call[2]["view"]
        hit = self.q("SELECT MAX(event_id) FROM campaign_events WHERE kind='resource' AND field='hp'")[0][0]
        from cocbot.campaigns.service import CampaignService
        CampaignService(self.reader).revert(KEEPER, self.cid, hit)
        rolls = self.q("SELECT COUNT(*) FROM rolls")
        play.feed(9, 9)
        i = play.it(ALICE, TABLE, message=Message())
        self.arun(view.con_button.callback(i))
        self.assertIn("was reverted", play.text_of(i.response.calls[0]))
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls"), rolls)
        self.assertEqual(self.active(), [])
        self.assertFalse(view.used)

    def test_a_dying_mark_that_no_longer_fits_never_kills(self):
        """A Dying mark held at 12 hit points (here written behind the bot's back) made a failed
        /check CON kill. The check now removes Dying and the Unconscious from 0, says so, and judges nothing."""
        self.put(hp=10, luck=50)
        view = self.pulp_cmd("wound", play.it(ALICE, TABLE), 12)[2]["view"]
        self.put(hp=12)
        play.feed(9, 9)                                         # 99: a failure
        roll = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(roll, "CON", 0, None, True, False, None))
        self.assertIn("**Ada** has 12 hit points: the **Dying** mark no longer fits", play.text_of(roll.response.calls[0]))
        self.assertEqual(self.active(), [])
        rolls = self.q("SELECT COUNT(*) FROM rolls")
        i = play.it(ALICE, TABLE, message=Message())
        self.arun(view.con_button.callback(i))                  # the old button: not dying now, nothing rolled
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls"), rolls)


if __name__ == "__main__":
    unittest.main()
