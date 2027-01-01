"""A Sanity award through the party prompt, magic points above the maximum, Mythos Hardened.

Masks (Pulp) at TABLE with Ada (Alice) and Erin (tests.test_keeper_adjust). Expected values by hand from the dice fed in.
"""
import unittest

from tests.rules_screen import options
from tests import test_keeper_adjust as rs
from tests import test_pulp_discord_play as play
from tests.fakes import HAVE_DISCORD
from tests.test_roll_followups import Message
from tests.test_keeper_adjust import ALICE, KEEPER, TABLE
from engine.discord.controls import bare


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class PartyAwardsTests(rs.KeeperAdjustBase):
    def test_recovered_award_waits_for_the_keepers_choice_in_the_original_channel(self):
        from apps.discord_bot.recovery.question_recovery import recover
        from cocbot.campaigns.service import CampaignService
        CampaignService(self.reader).link_channel(KEEPER, self.cid, rs.LOUNGE, rs.GUILD)
        panel = self.keeper_cmd("party", play.it(KEEPER, TABLE), "Luck")[2]["view"]
        panel.award = "3"
        prompt = play.it(KEEPER, TABLE)
        self.arun(panel.all_button.callback(prompt))
        custom = bare(prompt.response.calls[0][2]["view"].roll_button.custom_id)

        async def press():
            self.assertIsNone(recover(self.db, KEEPER, rs.LOUNGE, "en", custom=custom)[0])
            view, _ = recover(self.db, KEEPER, TABLE, "en", custom=custom)
            it = play.it(KEEPER, TABLE, message=Message())
            await view.roll_button.callback(it)
            pick = it.response.calls[0][2]["view"].select
            self.assertEqual({o.label for o in pick.options}, {"Ada", "Erin"})
            pick._values = [str(rs.ERIN)]
            await pick.callback(play.it(KEEPER, TABLE))
            self.assertNotIn("Everyone", view.text())
            await view.roll_button.callback(play.it(ALICE, TABLE, message=Message()))
            self.assertIn("Everyone", view.text())
        self.arun(press())
        self.assertEqual(self.q("SELECT investigator_id, actor_user_id FROM campaign_events WHERE field='luck' "
                                "ORDER BY event_id"), [(self.erin_id, str(KEEPER)), (self.ada_id, str(ALICE))])

    def _ada_rolls_then_keeper_picks_erin(self, post, ada_dice, erin_dice):
        play.feed(*ada_dice)
        self.arun(post.roll_button.callback(play.it(ALICE, TABLE, message=Message())))
        keeper = play.it(KEEPER, TABLE, message=Message())
        self.arun(post.roll_button.callback(keeper))
        pick = keeper.response.calls[0][2]["view"].select
        pick._values = [str(rs.ERIN)]
        play.feed(*erin_dice)
        self.arun(pick.callback(play.it(KEEPER, TABLE)))

    def test_luck_awards_stop_at_99_and_a_keeper_can_claim_for_an_absent_player(self):
        self.put(luck=97)
        panel = self.keeper_cmd("party", play.it(KEEPER, TABLE), "Luck")[2]["view"]
        from tests.fakes import set_input
        click = play.it(KEEPER, TABLE)
        self.arun(panel.award_button.callback(click))
        modal = click.response.calls[0][1][0]
        set_input(modal.award, "1D6")
        self.arun(modal.on_submit(play.it(KEEPER, TABLE)))
        prompt = play.it(KEEPER, TABLE)
        self.arun(panel.all_button.callback(prompt))
        post = prompt.response.calls[0][2]["view"]
        self._ada_rolls_then_keeper_picks_erin(post, (5,), (3,))
        self.assertEqual(self.q("SELECT actor_user_id, new_value FROM campaign_events WHERE field='luck' "
                                "ORDER BY event_id"), [(str(ALICE), "99"), (str(KEEPER), "53")])

    def test_confirming_a_luck_check_cannot_post_a_new_award(self):
        self.put(hp=10)
        self.adjust(hp="-12")
        panel = self.keeper_cmd("party", play.it(KEEPER, TABLE), "Luck")[2]["view"]
        panel.picked = [self.ada_id]
        ask = play.it(KEEPER, TABLE)
        self.arun(panel.picked_button.callback(ask))
        panel.award = "4"
        confirm = play.it(KEEPER, TABLE)
        self.arun(ask.response.calls[0][2]["view"].confirm_button.callback(confirm))
        self.assertIn("changed", play.text_of(confirm.response.calls[0]))
        self.assertFalse(confirm.followup.calls)

    def test_insane_constitution_resists_the_hit_and_the_shortfall_separately(self):
        from cocbot.pulp.service import PulpService
        PulpService(self.reader).add_talent(ALICE, self.ada_id, "insane_constitution", "insane", "insanity")
        pay = self.adjust(hp="-7", mp="-12")[2]["view"].pay
        ask = play.it(ALICE, TABLE)
        self.arun(pay.callback(ask))
        self.assertEqual(self.values()[:2], (24, 9))
        play.feed(1, 8, 2, 5, 1)  # CON 81 leaves 7 intact, CON 15 halves the 3-point shortfall to 1
        self.arun(ask.response.calls[0][2]["view"].resist.callback(play.it(KEEPER, TABLE)))
        self.assertEqual(self.values()[:2], (16, 0))
        self.assertEqual(self.q("SELECT natural FROM rolls ORDER BY roll_id"), [(81,), (15,)])

    def test_small_magic_shortfall_keeps_the_first_hits_con_roll(self):
        question = self.adjust(hp="-12", mp="-10")[2]["view"]
        paid = play.it(ALICE, TABLE)
        self.arun(question.pay.callback(paid))
        self.assertIn("Roll CON", [b.label for b in paid.response.calls[0][2]["view"].children])
        play.feed(0, 8)
        self.arun(self.bot.tree.get_command("check").callback(play.it(ALICE, TABLE), "CON"))
        self.assertEqual(self.q("SELECT state_key FROM campaign_conditions WHERE removed_at IS NULL"),
                         [("unconscious_con",)])

    def test_mp_shortfall_is_one_revertible_wound(self):
        from cocbot.campaigns.service import CampaignService
        self.put(iid=self.bob_id, mp=2)
        view = self.adjust(rs.BOB, rs.LAMP_CH, mp="-8")[2]["view"]
        self.assertEqual(self.values(self.bob_id)[:2], (12, 2))
        press = play.it(rs.BOB, rs.LAMP_CH, message=Message())
        self.arun(view.pay.callback(press))
        self.assertIn("Major Wound", play.text_of(press.response.calls[0]))
        self.assertEqual(self.values(self.bob_id)[:2], (6, 0))
        (event,) = self.q("SELECT event_id FROM campaign_events WHERE campaign_id=? AND kind='resource'", self.lamp)
        CampaignService(self.reader).revert(KEEPER, self.lamp, event[0])
        self.assertEqual(self.values(self.bob_id)[:2], (12, 2))

    def san(self, iid):
        return self.q("SELECT san_current FROM investigators WHERE investigator_id=?", iid)[0][0]

    def test_an_award_is_each_heros_own_roll_capped_at_their_maximum(self):
        # 2D10 to both: Ada (SAN 97 of 99) rolls 9 + 8 = 17 and gains 2; the Keeper's press for Erin (SAN 50) rolls 3 + 4
        # = 7. No Sanity roll is stored; each gain is one History line with the presser as actor
        self.put(san=97)
        self.put(iid=self.erin_id, san=50)
        i = play.it(KEEPER, TABLE)
        self.arun(self.keeper_cog.app_command.get_command("party").callback(self.keeper_cog, i, "SAN"))
        view = i.response.calls[0][2]["view"]
        view.award = "2D10"
        p = play.it(KEEPER, TABLE)
        self.arun(view._prompt_all(p))
        post = p.response.calls[0][2]["view"]
        self._ada_rolls_then_keeper_picks_erin(post, (9, 8), (3, 4))
        self.assertEqual((self.san(self.ada_id), self.san(self.erin_id)), (99, 57))
        self.assertIn("**2** gained", post.text())
        self.assertEqual(self.q("SELECT count(*) FROM rolls"), [(0,)])
        self.assertEqual(self.q("SELECT actor_user_id, old_value, new_value FROM campaign_events WHERE field='san' "
                                "ORDER BY event_id"), [(str(ALICE), "97", "99"), (str(KEEPER), "50", "57")])

    def test_an_award_panel_cannot_follow_the_channel_into_another_campaign(self):
        from cocbot.campaigns.service import CampaignService
        i = play.it(KEEPER, TABLE)
        self.keeper_cmd("party", i, "SAN")
        panel = i.response.calls[0][2]["view"]
        panel.award = "1D6"
        svc = CampaignService(self.reader)
        svc.unlink_channel(KEEPER, self.cid, TABLE)
        svc.link_channel(KEEPER, self.lamp, TABLE, rs.GUILD)
        press = play.it(KEEPER, TABLE)
        self.arun(panel.all_button.callback(press))
        self.assertTrue(press.response.calls[0][2]["ephemeral"])
        self.assertIn("no longer linked to **Masks**", play.text_of(press.response.calls[0]))

    def test_a_keepers_magic_points_above_the_maximum_are_spent_and_kept_by_a_revert(self):
        # MP 9 of 9: the Keeper's +3 gives 12; the player's +1 stops there, -2 gives 10; reverting the -2 gives 12 back
        from cocbot.campaigns.service import CampaignService
        self.put(mp=9)
        self.kadjust(mp="+3")
        self.adjust(mp="+1")
        self.adjust(mp="-2")
        self.assertEqual(self.values()[1], 10)
        with self.conn() as c:
            ev = c.execute("SELECT max(event_id) FROM campaign_events WHERE field='mp'").fetchone()[0]
            CampaignService(c).revert(KEEPER, self.cid, ev)
        self.assertEqual(self.values()[1], 12)

    def test_mythos_knowledge_hardens_before_the_next_loss(self):
        from cocbot.campaigns.hardened import halved_loss
        from cocbot.campaigns.service import CampaignService
        svc = CampaignService(self.reader)
        svc.set_rules(KEEPER, self.cid, mythos_hardened=True)
        self.put(san=8)
        self.keeper_cmd("change", play.it(KEEPER, TABLE), "Ada", "talent Mythos Knowledge", "add")
        self.assertEqual(halved_loss(self.reader, self.cid, self.ada_id, 4), (2, True))
        event = self.q("SELECT event_id FROM keeper_talent_changes WHERE talent_key='mythos_knowledge'")[0][0]
        svc.revert(KEEPER, self.cid, event)
        self.assertEqual(halved_loss(self.reader, self.cid, self.ada_id, 4), (4, False))
        self.pulp_cmd("talent_add", play.it(ALICE, TABLE), "mythos_knowledge", play.choice("pulp"))
        self.assertEqual(halved_loss(self.reader, self.cid, self.ada_id, 4), (2, True))

    def test_reverting_only_the_loss_that_hardened_the_hero_removes_the_mark(self):
        from cocbot.campaigns.hardened import halved_loss
        from cocbot.campaigns.service import CampaignService
        svc = CampaignService(self.reader)
        svc.set_rules(KEEPER, self.cid, mythos_hardened=True)
        self.put(san=42)
        self.keeper_cmd("change", play.it(KEEPER, TABLE), "Ada", "Cthulhu Mythos", "40")
        self.kadjust(san="-3")
        cause = self.last_event()
        self.kadjust(san="-1")
        svc.revert(KEEPER, self.cid, self.last_event())
        self.assertEqual(halved_loss(self.reader, self.cid, self.ada_id, 6), (3, True))
        svc.revert(KEEPER, self.cid, cause)
        self.assertEqual(halved_loss(self.reader, self.cid, self.ada_id, 6), (6, False))

    def test_mythos_hardened_halves_every_loss_after_the_one_that_sets_it(self):
        # option on; Erin SAN 42, Cthulhu Mythos 40. The Console's Adjust (the campaign's own writer, which
        # once skipped the mark) takes 3 to 39 in full and marks her; a failed roll's 1D6 = 6 is halved to 3 (36), and
        # Luck is not offered to halve it again (Erin has no Resilient); a loss the bot rolled elsewhere (a table result,
        # a Psychoanalysis fumble: quick_adjust's rolled) of 5 is halved to 2 (34)
        from cocbot.campaigns.quick_adjust import keeper_adjust
        from cocbot.campaigns.sanity_loss import apply_loss, offers_reduce
        from cocbot.campaigns.service import CampaignService
        i = play.it(KEEPER, TABLE)
        options(self, i, mythos_hardened=True)
        self.put(iid=self.erin_id, san=42)
        self.keeper_cmd("change", play.it(KEEPER, TABLE), "Erin", "Cthulhu Mythos", "40")
        with self.conn() as c:
            svc = CampaignService(c)
            svc.adjust(KEEPER, self.cid, self.erin_id, {"san": 39}, confirmed=True)
            self.assertTrue(svc.last_adjust_hardened)
        play.feed(8, 8)
        self.arun(self.bot.tree.get_command("check").callback(play.it(rs.ERIN, TABLE), "SAN", 0, None, True))
        rid = self.q("SELECT max(roll_id) FROM rolls")[0][0]
        play.feed(6)
        with self.conn() as c:
            rec = apply_loss(c, KEEPER, rid, "1/1D6")
            self.assertEqual((rec.old, rec.new, rec.halved_from, rec.hardened_set), (39, 36, 6, False))
            self.assertFalse(offers_reduce(c, rec))
            res = keeper_adjust(c, KEEPER, self.cid, self.erin_id, {"san": "-5"}, rolled=True)
        self.assertEqual((res.halved, self.san(self.erin_id)), ((5, 2), 34))


if __name__ == "__main__":
    unittest.main()
