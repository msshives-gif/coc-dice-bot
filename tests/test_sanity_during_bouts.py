"""Sanity and wound decisions (docs/PULP.md "Sanity over a day", "States the bot holds").

Ada (Pulp, in Masks at TABLE): SAN 45 of 99. By hand: Spot Hidden 88 ticked, a d100 of 95 (above it) adds the 1D10 of
5 (93), which passes 90, so 2D6 (3 + 4 = 7) Sanity is rolled; with *Permanently insane* held it is not written. A bout
rolled for Ada today may still be running, so a typed loss of 3 asks first (45 stays 45) and is written (42) once a
Keeper says the bout is over. A hit of 12 from 10 HP leaves Ada dying; CON 55: a d100 of 30 holds on.
"""
import unittest

from tests import test_keeper_adjust as rs
from tests import test_pulp_discord_play as play
from tests.test_roll_followups import Message
from tests.test_keeper_adjust import ALICE, CAROL, KEEPER, TABLE

REFUSED = "holds *Permanently insane*: while that mark stands, no Sanity gain is written"


class SanityDuringBoutsTests(rs.KeeperAdjustBase):
    def setUp(self):
        super().setUp()
        self.put(san=45, luck=50)

    def test_no_sanity_gain_while_permanently_insane(self):
        """A typed gain and the development phase's 2D6 write nothing while the mark stands; lifted, gains work."""
        from apps.discord_bot.play.rolls.improvement_views import development_text
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        from cocbot.rolls.improvement import develop, set_tick
        from tests.helpers import SeqRandom
        self.kadjust(san="0")
        before = self.snapshot()
        for call in (self.kadjust(san="+5"), self.adjust(san="+5"), self.kadjust(san="10")):
            self.assertIn(REFUSED, play.text_of(call))
            self.assertTrue(call[2].get("ephemeral"))
        self.assertEqual(self.snapshot(), before)
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Spot Hidden", 88)
            set_tick(c, ALICE, self.ada_id, "Spot Hidden", True)
            dev = develop(c, ALICE, self.ada_id, SeqRandom([95, 5, 3, 4]), campaign_id=self.cid, channel_id=TABLE)
            self.assertIn("The 7 Sanity for reaching 90 was not written", development_text(c, dev, "en"))
        self.assertEqual(self.values()[2], 0)
        cond = self.q("SELECT condition_id FROM campaign_conditions WHERE investigator_id=? AND bot_key='permanent' "
                      "AND removed_at IS NULL", self.ada_id)[0][0]
        with self.conn() as c:
            CampaignService(c).remove_condition(KEEPER, self.cid, cond)
        self.kadjust(san="+5")
        self.assertEqual(self.values()[2], 5)

    def test_a_typed_loss_during_a_bout_asks_first(self):
        """/keeper adjust's question is private and writes on "over"; a player's /adjust asks in the channel, a
        Keeper answers, and the loss is the player's."""
        from cocbot.campaigns.sanity_bouts import record_bout
        with self.conn() as c:
            record_bout(c, KEEPER, self.cid, self.ada_id, "bout_real_time", "Amnesia")
        last = self.last_event()
        call = self.kadjust(san="-3")
        self.assertIn("no Sanity is lost during a bout", play.text_of(call))
        self.assertTrue(call[2].get("ephemeral"))
        self.assertEqual((self.values()[2], self.events_since(last)), (45, []))
        still = play.it(KEEPER, TABLE)
        self.arun(call[2]["view"].still_button.callback(still))
        self.assertEqual((self.values()[2], self.events_since(last)), (45, []))
        call = self.adjust(san="-3")
        self.assertFalse(call[2].get("ephemeral"))
        mine = play.it(ALICE, TABLE)
        self.arun(call[2]["view"].over_button.callback(mine))
        self.assertIn("Only a Keeper or assistant of this campaign", play.text_of(mine.response.calls[0]))
        over = play.it(CAROL, TABLE)
        self.arun(call[2]["view"].over_button.callback(over))
        self.assertEqual(self.values()[2], 42)
        (args, kw), = over.followup.calls
        self.assertIn("SAN 45 → 42 of 99 (-3)", args[0])
        self.assertFalse(kw.get("ephemeral"))
        self.assertEqual([e[1:3] for e in self.events_since(last)],
                         [(str(CAROL), "sanity_bout_over"), (str(ALICE), "resource")])

    def test_failed_bout_edit_keeps_followup_questions(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        import discord
        from cocbot.campaigns.sanity_bouts import record_bout
        with self.conn() as c:
            record_bout(c, KEEPER, self.cid, self.ada_id, "bout_real_time", "Rage")
        question = self.kadjust(san="-9")[2]["view"]
        over = play.it(KEEPER, TABLE)
        failure = discord.HTTPException(SimpleNamespace(status=404, reason="Not Found"), "Unknown Message")
        with patch.object(over.response, "edit_message", side_effect=failure):
            self.arun(question.over_button.callback(over))
        self.assertEqual(self.values()[2], 36)
        self.assertIn(("int",), self.q("SELECT kind FROM questions WHERE status='open'"))

    def test_still_in_the_bout_enters_the_rest_quietly(self):
        """A quiet `/keeper adjust hp:-3 san:-2` from another channel during a bout: "Still in
        the bout" enters HP 24 -> 21 and not the Sanity loss (45 stays), and nothing of it is posted in public."""
        from cocbot.campaigns.sanity_bouts import record_bout
        with self.conn() as c:
            record_bout(c, KEEPER, self.cid, self.ada_id, "bout_real_time", "Rage")
        call = self.kadjust(channel=play.LOUNGE, campaign=str(self.cid), hp="-3", san="-2", quiet=True)
        self.assertTrue(call[2].get("ephemeral"))
        still = play.it(KEEPER, play.LOUNGE)
        self.arun(call[2]["view"].still_button.callback(still))
        self.assertEqual(self.values()[0::2], (21, 45))
        (args, kw), = still.followup.calls
        self.assertIn("SAN -2 was not entered", args[0])
        self.assertTrue(kw.get("ephemeral"))

    def test_a_late_answer_does_not_change_the_next_investigator(self):
        """Ada's player leaves and joins with Bea before the Keeper answers Ada's question: both
        answers are refused in words and nothing is written to either."""
        from cocbot.campaigns.sanity_bouts import record_bout
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        with self.conn() as c:
            record_bout(c, KEEPER, self.cid, self.ada_id, "bout_real_time", "Rage")
        call = self.adjust(hp="-2", san="-3")
        with self.conn() as c:
            svc, inv = CampaignService(c), InvestigatorService(c)
            svc.leave(ALICE, self.cid)
            bea = inv.create(ALICE, "Bea", ruleset="pulp")
            PulpService(c).set_archetype(ALICE, bea.id, "beefcake")
            inv.set_characteristics(ALICE, bea.id, play.FULL)
            inv.finalize(ALICE, bea.id)
            svc.invite(KEEPER, self.cid, ALICE)
            svc.join(ALICE, self.cid, bea.id)
        before = (self.values(), self.values(bea.id))
        for button in (call[2]["view"].over_button, call[2]["view"].still_button):
            answer = play.it(KEEPER, TABLE)
            self.arun(button.callback(answer))
            self.assertIn("no longer that player's active investigator", play.text_of(answer.response.calls[0]))
        self.assertEqual((self.values(), self.values(bea.id)), before)

    def test_old_pulp_dying_button_after_a_switch_to_7e(self):
        """The old button makes the 7e dying roll (as /check CON is read), and posts the 7e button next."""
        from cocbot.campaigns.service import CampaignService
        self.put(hp=10)
        view = self.pulp_cmd("wound", play.it(ALICE, TABLE), 12)[2]["view"]
        with self.conn() as c:
            CampaignService(c).set_rules(KEEPER, self.cid, ruleset="coc7e", allow_other_ruleset=True)
        play.feed(0, 3)
        i = play.it(ALICE, TABLE, message=Message())
        self.arun(view.con_button.callback(i))
        (args, kw), = i.followup.calls
        self.assertIn("holds on this round", args[0])
        self.assertEqual(type(kw["view"]).__name__, "StdDyingView")


if __name__ == "__main__":
    unittest.main()
