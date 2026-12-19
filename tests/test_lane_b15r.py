"""Batch 15 R: the party readout's roll prompts (apps/discord_bot/party_views.py).

Masks (Pulp) at TABLE with Ada (Alice) and Erin; Erin is marked Dying. Expected values by hand from the dice fed in.
"""
import unittest
from types import SimpleNamespace

from tests import test_lane_rs as rs
from tests import test_pulp_discord_play as play
from tests.test_discord_layer import HAVE_DISCORD
from tests.test_lane_nb import Message
from tests.test_lane_rs import ALICE, ERIN, KEEPER, TABLE


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class PartyPromptTests(rs.RsBase):
    def setUp(self):
        super().setUp()
        from cocbot.campaigns.service import CampaignService
        from cocbot.pulp import states
        with self.conn() as c:
            c.execute("BEGIN IMMEDIATE")
            states._add(CampaignService(c), self.cid, self.erin_id, states.DYING, KEEPER, None, ("Erin", str(ERIN)))
            c.commit()

    def readout(self, what):
        i = play.it(KEEPER, TABLE)
        self.arun(self.keeper_cog.app_command.get_command("party").callback(self.keeper_cog, i, what))
        return i.response.calls[0][2]["view"]

    def press(self, post, uid, *dice):
        play.feed(*dice)
        i = play.it(uid, TABLE, message=Message())
        self.arun(post.roll_button.callback(i))
        return i

    def test_everyone_leaves_out_the_dying_and_a_press_is_the_players_own_check_once(self):
        # Hard with one bonus die, Prompt everyone: Erin (Dying) is left out and named; her press is refused. Batch 15 J-4:
        # the Keeper's press makes Ada's own roll (a roll row by Alice, Spot Hidden, Hard, +1) in the open, naming the
        # Keeper; it is Ada's one roll, so her press rolls nothing
        view = self.readout("Spot Hidden")
        view.difficulty, view.bp = "hard", 1
        p = play.it(KEEPER, TABLE)
        self.arun(view._prompt_all(p))
        kind, args, kw = p.response.calls[0]
        self.assertNotIn("ephemeral", kw)
        self.assertIn("**Erin** (Dying)", args[0])
        self.assertEqual([u.id for u in kw["allowed_mentions"].users], [ALICE])
        post = kw["view"]
        self.assertIn("not for you", play.text_of(self.press(post, ERIN).response.calls[0]))
        kept = self.press(post, KEEPER, 3, 1, 2)
        kind, args, kw = kept.response.calls[0]
        self.assertNotIn("ephemeral", kw)
        self.assertIn("rolled this check for **Ada** from the party prompt", kw["embed"].description)
        self.assertEqual(self.q("SELECT user_id, investigator_id, subject_key, difficulty, bonus_penalty FROM rolls"),
                         [(str(ALICE), self.ada_id, "spot_hidden", "hard", 1)])
        self.assertIn("already", play.text_of(self.press(post, ALICE).response.calls[0]))
        self.assertEqual(len(self.q("SELECT roll_id FROM rolls")), 1)

    def test_a_sanity_prompt_enters_its_loss_for_the_roll_with_the_keeper_as_actor(self):
        # loss 1/1D6; Ada rolls 99 against SAN 45: a fumble (below 50, 96-100), so the failure side's maximum, 6, is lost
        # without rolling (Keeper Rulebook p. 154): SAN 45 -> 39, the line logged under the Keeper who set the loss.
        # Fix FX15P: the roll's post fails to send; the loss is written all the same, and a second press rolls nothing
        import discord
        view = self.readout("SAN")
        view.loss, view.picked = "1/1D6", [self.ada_id]
        p = play.it(KEEPER, TABLE)
        self.arun(view._prompt_picked(p))
        post = p.response.calls[0][2]["view"]
        play.feed(9, 9)
        i = play.it(ALICE, TABLE, message=Message())

        async def fails(*a, **k):
            raise discord.HTTPException(SimpleNamespace(status=500, reason="Server Error"), "send failed")
        i.response.send_message = fails
        with self.assertRaises(discord.HTTPException):
            self.arun(post.roll_button.callback(i))
        self.assertEqual(self.q("SELECT san_current FROM investigators WHERE investigator_id=?", self.ada_id), [(39,)])
        self.assertEqual(self.q("SELECT actor_user_id FROM campaign_events WHERE field='san' ORDER BY event_id DESC LIMIT 1"),
                         [(str(KEEPER),)])
        self.assertIn("already", play.text_of(self.press(post, ALICE, 9, 9).response.calls[0]))
        self.assertEqual(self.q("SELECT count(*) FROM rolls"), [(1,)])
        self.assertEqual(self.q("SELECT san_current FROM investigators WHERE investigator_id=?", self.ada_id), [(39,)])

    def test_a_weapon_prompt_counts_the_roll_made_at_the_weapon_answer(self):
        # fix FX15P: Ada's press asks the weapon; a second press while it is open opens no second question; the answer
        # rolls and counts as her one roll, so her next press and the Keeper's (Erin, Dying, is left out) roll nothing
        from tests.helpers import posted
        view = self.readout("Fighting (Brawl)")
        p = play.it(KEEPER, TABLE)
        self.arun(view._prompt_all(p))
        post = p.response.calls[0][2]["view"]
        first = self.press(post, ALICE)
        self.assertIn("open", play.text_of(self.press(post, ALICE).response.calls[0]))
        play.feed(5, 5)
        posted(self.arun, first, lambda: play.it(ALICE, TABLE), "none")
        self.assertEqual(self.q("SELECT user_id, investigator_id FROM rolls"), [(str(ALICE), self.ada_id)])
        self.assertIn("already", play.text_of(self.press(post, ALICE).response.calls[0]))
        self.assertIn("has rolled already", play.text_of(self.press(post, KEEPER).response.calls[0]))
        self.assertEqual(len(self.q("SELECT roll_id FROM rolls")), 1)


if __name__ == "__main__":
    unittest.main()
