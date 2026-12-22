"""The party readout's roll prompts (apps/discord_bot/keeper/party_prompts.py).

Masks (Pulp) at TABLE with Ada (Alice) and Erin; Erin is marked Dying. Expected values by hand from the dice fed in.
"""
import unittest
from contextlib import nullcontext
from types import SimpleNamespace

from tests import test_keeper_adjust as rs
from tests import test_pulp_discord_play as play
from tests.fakes import HAVE_DISCORD
from tests.test_event_kinds import upgrade_writes
from tests.test_roll_followups import Message
from tests.test_keeper_adjust import ALICE, ERIN, KEEPER, TABLE


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class PartyPromptTests(rs.KeeperAdjustBase):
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
        # Hard with one bonus die, Prompt everyone: Erin (Dying) is left out and named; her press is refused.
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
        # the roll's post fails to send; the loss is written all the same, and a second press rolls nothing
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

    def test_a_sanity_prompt_with_a_creature_counts_toward_getting_used_to_it(self):
        # (Keeper Rulebook p. 169): Ada has lost 4 of at most 4 to a Ghoul through the ordinary form; a
        # prompt with 0/1D4 to "ghoul" then enters a fumble's 4 through the same allowance: SAN stays where it was
        from cocbot.campaigns.sanity_loss import apply_loss
        from cocbot.campaigns.sanity_used import tally_of
        play.feed(9, 9)
        first = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(first, "SAN", 0, None, True))
        with self.conn() as c:
            roll_id = c.execute("SELECT max(roll_id) FROM rolls").fetchone()[0]
            apply_loss(c, KEEPER, roll_id, "0/1D4", creature="Ghoul")
        san = self.q("SELECT san_current FROM investigators WHERE investigator_id=?", self.ada_id)
        view = self.readout("SAN")
        view.picked = [self.ada_id]
        from apps.discord_bot.keeper.party_views import LossModal
        from tests.fakes import set_input
        modal = LossModal(view)
        set_input(modal.loss, "0/1D4")
        set_input(modal.creature, "ghoul")
        self.arun(modal.on_submit(play.it(KEEPER, TABLE)))
        self.assertEqual(view.creature, "Ghoul")
        p = play.it(KEEPER, TABLE)
        self.arun(view._prompt_picked(p))
        post = p.response.calls[0][2]["view"]
        self.assertIn("*Ghoul*", post.text())
        i = self.press(post, ALICE, 9, 9)
        self.assertIn("is used to *Ghoul*", "\n".join(a[0] for a, k in i.followup.calls))
        self.assertEqual(self.q("SELECT san_current FROM investigators WHERE investigator_id=?", self.ada_id), san)
        with self.conn() as c:
            self.assertEqual(tally_of(c, self.cid, self.ada_id, "Ghoul").lost, 4)

    def test_group_luck_01_improves_only_the_roller_once_even_after_revert(self):
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        inv = InvestigatorService(self.reader)
        inv.set_characteristics(ALICE, self.ada_id, {"POW": 99})
        svc = CampaignService(self.reader)
        for writes in (nullcontext(), upgrade_writes(self.reader, "luck_pow_gain")):
            p = play.it(KEEPER, TABLE)
            self.arun(self.readout("Luck")._group(p))
            roll = self.press(p.response.calls[0][2]["view"], ALICE, 1, 0)
            button = roll.response.calls[0][2]["view"].pow_button
            play.feed(96, 6)
            with writes:
                self.arun(button.callback(play.it(KEEPER, TABLE)))
            ada = inv.get(ALICE, self.ada_id)
            self.assertEqual((ada.characteristics["POW"], ada.derived().mp_max), (105, 21))
            back = svc.revert(KEEPER, self.cid, svc.history(KEEPER, self.cid, self.ada_id)[0].id)
            self.assertEqual((back.old_value, back.new_value), ("105", "99"))
            self.arun(button.callback(play.it(ALICE, TABLE)))
            ada = inv.get(ALICE, self.ada_id)
            self.assertEqual((ada.characteristics["POW"], ada.derived().mp_max), (99, 19))

    def test_a_group_luck_roll_is_made_by_whoever_has_the_lowest_luck_at_the_press(self):
        # (Keeper Rulebook p. 90): Erin is left out (Dying), so Ada alone is the group at the post; once
        # Erin is no longer Dying and Ada's Luck is above Erin's 40, Ada's press is refused naming Erin, and Erin's rolls
        from cocbot.pulp import states
        from cocbot.campaigns.service import CampaignService
        view = self.readout("Luck")
        p = play.it(KEEPER, TABLE)
        self.arun(view._group(p))
        post = p.response.calls[0][2]["view"]
        self.assertEqual(list(post.prompted), [str(ALICE)])
        with self.conn() as c:
            c.execute("UPDATE investigators SET luck = 80 WHERE investigator_id=?", (self.ada_id,))
            c.execute("UPDATE investigators SET luck = 40 WHERE investigator_id=?", (self.erin_id,))
            c.commit()
            c.execute("BEGIN IMMEDIATE")
            dying = states.held(c, self.cid, self.erin_id)[states.DYING]
            states._remove(CampaignService(c), self.cid, self.erin_id, dying, KEEPER, ("Erin", str(ERIN)))
            c.commit()
        refused = self.press(post, ALICE, 3, 6)
        self.assertIn("rolls for the group instead of **Ada**", play.text_of(refused.response.calls[0]))
        self.assertEqual(self.q("SELECT roll_id FROM rolls"), [])
        self.press(post, ERIN, 3, 6)
        self.assertEqual(self.q("SELECT investigator_id, subject_key, target FROM rolls"), [(self.erin_id, "LUCK", 40)])

    def test_a_weapon_prompt_counts_the_roll_made_at_the_weapon_answer(self):
        # Ada's press asks the weapon; a second press while it is open opens no second question; the answer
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
