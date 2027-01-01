"""Sanity over a game day (docs/PULP.md "Sanity over a day"; Keeper Rulebook pp. 155-156, 164).

Ada (Pulp, in Masks at TABLE) starts the day at SAN 45: a fifth of it is 9. By hand: losses of 6 and 3 make 9, the
second one is the one that makes her indefinitely insane, once (A later loss that day does not repeat it); a loss the
Keeper reverted and a gain do not count; /keeper day starts the total again from SAN now. Roll INT on a loss of 5 or
more: INT 80, a d100 of 23 succeeds, the 1D10 hours die gives 7: "Temporarily insane (7 hours)". The Mythos: +5 Cthulhu
Mythos the first time (Maximum Sanity 99 -> 94), +1 the next (94 -> 93).
"""
import unittest
from types import SimpleNamespace

from engine.storage.requests import request
from tests.rules_screen import options
from tests import test_keeper_adjust as rs
from tests import test_pulp_discord_play as play
from tests.fakes import HAVE_DISCORD
from tests.test_roll_followups import Message
from tests.test_keeper_adjust import ALICE, ERIN, KEEPER, TABLE
from engine.discord.controls import bare


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class DailySanityTests(rs.KeeperAdjustBase):
    def setUp(self):
        super().setUp()
        self.put(san=45)

    def conditions(self):
        return self.q("SELECT label, bot_key FROM campaign_conditions WHERE investigator_id=? AND removed_at IS NULL "
                      "ORDER BY condition_id", self.ada_id)

    def lost_today(self):
        from cocbot.campaigns.sanity_day import day_state
        with self.conn() as c:
            st = day_state(c, self.cid, self.ada_id)
        return st.lost, st.threshold

    def press(self, button, uid):
        i = play.it(uid, TABLE, message=Message())
        self.arun(button.callback(i))
        return i

    def test_one_set_of_rulings_for_both_insanities(self):
        from cocbot.campaigns.waiting import keeper_waiting
        from cocbot.campaigns.service import CampaignService

        def rulings():
            return sorted(q.kind for q in keeper_waiting(self.reader, self.cid, keeper=KEEPER)
                          if q.kind in ("mythos", "san.bout"))

        original = self.adjust(san="-9")[2]["view"].buttons
        play.feed(0, 2, 4)
        second = self.press(original.int_button, ALICE).followup.calls[-1][1]["view"].buttons
        self.assertEqual(rulings(), ["mythos", "san.bout"])
        self.press(second.mythos_button, KEEPER)
        self.assertEqual(rulings(), ["san.bout"])
        play.feed(9, 5)
        self.press(second.bout_buttons[0], KEEPER)
        self.assertFalse(rulings())
        CampaignService(self.reader).revert(KEEPER, self.cid, original.loss_event)
        self.assertFalse(rulings())

    def test_daily_rest_only_for_latest_unrested_day(self):
        from apps.discord_bot.posts.questions import posted
        from cocbot.campaigns.waiting import keeper_waiting
        earlier = self.keeper_cmd("day", self.it(KEEPER, TABLE))[2]["view"]
        latest = self.keeper_cmd("day", self.it(KEEPER, TABLE))[2]["view"]
        posted(earlier, SimpleNamespace(id=91, flags=SimpleNamespace(ephemeral=False)))
        posted(latest, SimpleNamespace(id=92, flags=SimpleNamespace(ephemeral=False)))
        self.assertEqual([(q.kind, q.message_id) for q in keeper_waiting(self.reader, self.cid, keeper=KEEPER)], [("rest", "92")])
        refusal = self.press(earlier.rest_button, KEEPER).response.calls[0]
        self.assertIn("A newer game day has begun", play.text_of(refusal))
        play.feed(1, 0)
        self.arun(self.bot.tree.get_command("check").callback(play.it(ALICE, TABLE), "SAN"))
        self.assertEqual([q.kind for q in keeper_waiting(self.reader, self.cid, keeper=KEEPER)], ["loss", "rest"])
        self.keeper_cmd("rest", self.it(KEEPER, TABLE))
        self.assertEqual([q.kind for q in keeper_waiting(self.reader, self.cid, keeper=KEEPER)], ["loss"])

    def test_development_copies_share_one_place_in_the_phase(self):
        from unittest.mock import patch
        from apps.discord_bot.posts.questions import posted
        from cocbot.campaigns.waiting import keeper_waiting
        from cocbot.rolls.improvement import set_tick, ticks

        def due():
            return sorted(q.kind for q in keeper_waiting(self.reader, self.cid, self.ada_id, keeper=KEEPER))

        set_tick(self.reader, ALICE, self.ada_id, "Listen", True)
        first = self.keeper_cmd("development", self.it(KEEPER, TABLE))[2]["view"]
        repeat = self.it(KEEPER, TABLE)
        second = self.keeper_cmd("development", repeat)[2]["view"]
        helper = next(kw["view"] for _, kw in repeat.followup.calls if kw["view"].investigator_id == self.ada_id)
        posted(first, SimpleNamespace(id=101, flags=SimpleNamespace(ephemeral=False)))
        posted(second, SimpleNamespace(id=102, flags=SimpleNamespace(ephemeral=False)))
        posted(helper, SimpleNamespace(id=103, flags=SimpleNamespace(ephemeral=False)))
        self.assertEqual([(q.kind, q.message_id) for q in keeper_waiting(self.reader, self.cid, self.ada_id, keeper=KEEPER)],
                         [("self_help", "103"), ("develop", "102")])
        play.feed(90, 4)
        result = self.press(first.buttons[self.ada_id], ALICE)
        posted(result.response.calls[0][2]["view"], SimpleNamespace(id=104, flags=SimpleNamespace(ephemeral=False)))
        self.assertFalse(ticks(self.reader, self.ada_id))
        self.assertEqual([(q.kind, q.message_id) for q in keeper_waiting(self.reader, self.cid, self.ada_id, keeper=KEEPER)],
                         [("self_help", "104")])
        self.press(helper.children[2], ALICE)
        self.assertFalse(due())
        self.keeper_cmd("development", self.it(KEEPER, TABLE))
        self.assertFalse(due())
        set_tick(self.reader, ALICE, self.ada_id, "Spot Hidden", True)
        self.assertEqual(due(), ["develop"])
        play.feed(90, 3)
        self.press(second.buttons[self.ada_id], ALICE)
        self.assertFalse(ticks(self.reader, self.ada_id))
        self.assertFalse(due())

        # A hand mark after a gain survives another copy, without buying a second roll.
        self.assertEqual(self.inv(self.ada_id).skills["listen"], 24)
        set_tick(self.reader, ALICE, self.ada_id, "Listen", True)
        again = self.keeper_cmd("development", self.it(KEEPER, TABLE))[2]["view"]
        self.assertFalse(due())
        play.feed()
        self.press(again.buttons[self.ada_id], ALICE)
        self.assertEqual(self.inv(self.ada_id).skills["listen"], 24)
        self.assertEqual(ticks(self.reader, self.ada_id), {"listen": None})
        with patch("cocbot.campaigns.sanity_used.PHASE_WINDOW_SECONDS", 0):
            fresh = self.keeper_cmd("development", self.it(KEEPER, TABLE))[2]["view"]
        play.feed(90, 4)
        self.press(fresh.buttons[self.ada_id], KEEPER)
        self.assertEqual(self.inv(self.ada_id).skills["listen"], 28)
        self.assertFalse(ticks(self.reader, self.ada_id))

    def test_returning_player_can_use_an_earlier_phases_improvement_offer(self):
        from unittest.mock import patch
        from apps.discord_bot.recovery.question_recovery import recover
        from cocbot.campaigns.waiting import keeper_waiting
        from cocbot.campaigns.service import CampaignService
        from cocbot.rolls.improvement import set_tick

        set_tick(self.reader, ERIN, self.erin_id, "Listen", True)
        first = self.keeper_cmd("development", self.it(KEEPER, TABLE))[2]["view"]
        svc = CampaignService(self.reader)
        svc.leave(ERIN, self.cid)
        with patch("cocbot.campaigns.sanity_used.PHASE_WINDOW_SECONDS", 0):
            self.keeper_cmd("development", self.it(KEEPER, TABLE))
        svc.invite(KEEPER, self.cid, ERIN)
        svc.join(ERIN, self.cid, self.erin_id)
        due = keeper_waiting(self.reader, self.cid, self.erin_id, keeper=KEEPER)
        self.assertEqual([q.kind for q in due], ["develop"])
        button = first.buttons[self.erin_id]
        recovered, _ = recover(self.db, ERIN, TABLE, "en", custom=bare(button.custom_id))
        play.feed(90, 4)
        self.press(recovered.children[0], ERIN)
        self.assertEqual(self.inv(self.erin_id).skills["listen"], 24)

    def test_the_days_total_and_indefinite_insanity_once(self):
        from cocbot.campaigns.sanity_day import latest_san_event
        from cocbot.campaigns.service import CampaignService
        self.kadjust(san="-6")
        self.assertEqual(self.lost_today(), (6, 9))
        self.assertEqual(self.conditions(), [])
        self.kadjust(san="+2")                                   # a gain does not lower it
        self.kadjust(san="-1")
        with self.conn() as c:                                   # a reverted loss does not count
            CampaignService(c).revert(KEEPER, self.cid, latest_san_event(c, self.cid, self.ada_id))
        self.assertEqual(self.lost_today(), (6, 9))
        text = play.text_of(self.kadjust(san="-3"))
        self.assertIn("Sanity lost today 9 · indefinite insanity at 9 (a fifth of 45)", text)
        self.assertIn("**Ada is indefinitely insane**", text)
        self.assertEqual(self.conditions(), [("Indefinitely insane", "indefinite")])
        text = play.text_of(self.kadjust(san="-2"))              # once a day
        self.assertNotIn("indefinitely insane", text)
        self.assertEqual(self.lost_today(), (11, 9))
        self.assertEqual(self.conditions(), [("Indefinitely insane", "indefinite")])
        self.keeper_cmd("day", play.it(KEEPER, TABLE))           # SAN now 36: a fifth is 8 (36 / 5 = 7.2)
        self.assertEqual(self.lost_today(), (0, 8))
        self.assertEqual(self.conditions(), [("Indefinitely insane", "indefinite")])    # the Keeper removes it

    def test_talent_cap_and_its_revert_keep_each_days_start(self):
        from cocbot.campaigns.service import CampaignService
        self.put(san=99)
        self.keeper_cmd("change", self.it(KEEPER, TABLE), "Ada", "talent Mythos Knowledge", "add")
        award = self.last_event()
        self.assertEqual(self.lost_today(), (0, 20))
        self.keeper_cmd("day", self.it(KEEPER, TABLE))
        CampaignService(self.reader).revert(KEEPER, self.cid, award)
        self.assertEqual(self.lost_today(), (0, 18))
        self.keeper_cmd("day", self.it(KEEPER, TABLE))
        self.pulp_cmd("talent_add", self.it(ALICE, TABLE), "mythos_knowledge", play.choice("pulp"))
        self.adjust(san="-18")
        self.assertEqual((self.values()[2], self.conditions()), (71, []))

    def test_recovery_restores_the_right_three_hour_mark_only_while_its_loss_stands(self):
        from cocbot.campaigns.service import CampaignService
        from engine.errors import InvalidState
        self.put(san=70)
        for _ in range(2):
            buttons = self.adjust(san="-5")[2]["view"].buttons
            loss = buttons.loss_event
            play.feed(0, 4, 3)
            self.press(buttons.int_button, ALICE)
        svc = CampaignService(self.reader)
        original = svc.conditions(self.cid, self.ada_id)
        rest = self.it(KEEPER, TABLE)
        self.keeper_cmd("rest", rest)
        self.press(rest.followup.calls[-1][1]["view"].children[-1], KEEPER)
        svc.revert(KEEPER, self.cid, self.last_event())
        self.assertEqual(svc.conditions(self.cid, self.ada_id), original)
        svc.remove_condition(KEEPER, self.cid, original[1].id)
        removal = self.last_event()
        svc.revert(KEEPER, self.cid, loss)
        with self.assertRaisesRegex(InvalidState, "no longer warrants"):
            svc.revert(KEEPER, self.cid, removal)
        self.assertEqual(svc.conditions(self.cid, self.ada_id), original[:1])

    def test_rest_offers_recovery_and_history_can_restore_the_mark(self):
        from cocbot.campaigns.service import CampaignService
        buttons = self.adjust(san="-5")[2]["view"].buttons
        play.feed(0, 4, 3)
        self.press(buttons.int_button, ALICE)
        day = play.it(KEEPER, TABLE)
        self.keeper_cmd("day", day)
        rest = play.it(KEEPER, TABLE)
        self.keeper_cmd("rest", rest)
        args, kw = day.followup.calls[-1]
        self.assertIn("3 hours", args[0])
        button = kw["view"].children[0]
        self.press(button, ALICE)
        self.assertTrue(self.conditions())
        self.press(button, KEEPER)
        line = self.last_event()
        self.assertNotIn("another bout", play.text_of(self.kadjust(san="-1")))
        CampaignService(self.reader).revert(KEEPER, self.cid, line)
        self.press(button, KEEPER)   # a second copy of the old offer cannot undo a deliberate revert
        self.assertEqual(self.conditions(), [("Temporarily insane (3 hours)", "temporary")])

    def test_ending_one_insanity_names_the_other_and_permanent_blocks_recovery(self):
        buttons = self.adjust(san="-6")[2]["view"].buttons
        play.feed(3, 2, 3)
        self.press(buttons.int_button, ALICE)
        self.kadjust(san="-4")
        day = play.it(KEEPER, TABLE)
        self.keeper_cmd("day", day)
        end = day.followup.calls[-1][1]["view"].children[0]
        post = play.text_of(self.press(end, KEEPER).response.calls[0])
        self.assertIn("Temporarily insane", post)
        self.assertIn("Indefinitely insane", post)
        self.assertNotIn("recovered", post)
        phase = play.it(KEEPER, TABLE)
        self.keeper_cmd("development", phase)
        old = phase.followup.calls[-1][1]["view"].children[0]
        self.kadjust(san="0")
        self.press(old, KEEPER)
        self.assertIn(("Indefinitely insane", "indefinite"), self.conditions())
        phase = play.it(KEEPER, TABLE)
        self.keeper_cmd("development", phase)
        self.assertFalse(any("Indefinitely insane" in args[0] for args, _ in phase.followup.calls))

    def test_only_pulp_offers_a_last_act_at_zero_sanity(self):
        self.put(san=1)
        self.assertIn("Blaze of Glory", play.text_of(self.kadjust(san="-1")))
        self.assertNotIn("Blaze of Glory", play.text_of(self.kadjust("Bob", channel=rs.LAMP_CH, san="0")))

    def test_roll_int_once_then_the_mythos(self):
        call = self.adjust(san="-6")
        buttons = call[2]["view"].buttons
        self.assertIn("Only the player of Ada", play.text_of(self.press(buttons.int_button, ERIN).response.calls[0]))
        play.feed(3, 2, 7)                                       # INT roll 23 of 80; 1D10 hours: 7
        i = self.press(buttons.int_button, ALICE)
        args, kw = i.followup.calls[-1]
        self.assertIn("**Ada is temporarily insane** for 7 hours", args[0])
        self.assertEqual(self.conditions(), [("Temporarily insane (7 hours)", "temporary")])
        self.assertIn("used already", play.text_of(self.press(buttons.int_button, ALICE).response.calls[0]))
        nxt = kw["view"].buttons
        self.assertEqual(len(nxt.bout_buttons), 2)               # a Pulp campaign: the bout of madness
        self.assertIn("Only a Keeper", play.text_of(self.press(nxt.mythos_button, ALICE).response.calls[0]))
        self.assertIn("Cthulhu Mythos — → 5", play.text_of(self.press(nxt.mythos_button, KEEPER).response.calls[0]))
        self.assertEqual((self.inv().skills.get("cthulhu_mythos"), self.inv().derived().san_max), (5, 94))
        call = self.kadjust(san="-3")                            # 9 lost today: indefinitely insane, a second insanity
        mythos = call[2]["view"].buttons.mythos_button
        self.assertIn("Cthulhu Mythos 5 → 6", play.text_of(self.press(mythos, KEEPER).response.calls[0]))
        self.assertEqual(self.inv().derived().san_max, 93)

    def test_a_reverted_first_mythos_gain_leaves_the_trained_skills(self):
        """The loss behind the first award reverted: Cthulhu Mythos goes back to 0. A stored 0 from before the award
        (here from an allocation) keeps its row and source; the change line says 5 → 0; and Mythos at its base of 0
        is no trained skill, so the sheet does not list it."""
        from cocbot.campaigns.service import CampaignService
        from cocbot.db import repo_investigators as repo
        from cocbot.ui.sheet_text import build_sheet_text
        with self.conn() as c:
            repo.set_skill(c, self.ada_id, "cthulhu_mythos", 0, source="allocation")
            c.commit()
        buttons = self.adjust(san="-6")[2]["view"].buttons
        play.feed(3, 2, 7)
        onset = self.press(buttons.int_button, ALICE).followup.calls[-1][1]["view"].buttons
        self.press(onset.mythos_button, KEEPER)
        self.assertEqual(self.inv().skills.get("cthulhu_mythos"), 5)
        CampaignService(self.reader).revert(KEEPER, self.cid, buttons.loss_event)
        self.assertEqual(self.q("SELECT value, source FROM investigator_skills WHERE investigator_id=? "
                                "AND skill_key='cthulhu_mythos'", self.ada_id), [(0, "allocation")])
        self.assertEqual(self.q("SELECT old_value, new_value FROM sheet_outbox WHERE field='skill' "
                                "AND detail='cthulhu_mythos' ORDER BY id DESC LIMIT 1"), [(5, 0)])
        self.assertEqual(self.inv().derived().san_max, 99)
        trained = [v for name, v, _ in build_sheet_text(self.inv(), {"cthulhu_mythos": "Cthulhu Mythos"}).fields
                   if name.startswith("Trained skills")]
        self.assertFalse(any("Cthulhu Mythos" in v for v in trained), trained)

    def test_belief_uses_mythos_before_a_later_talent(self):
        self.keeper_cmd("change", self.it(KEEPER, TABLE), "Ada", "Believer", "no")
        belief = self.adjust(san="-2")[2]["view"].buttons.belief_button
        self.keeper_cmd("change", self.it(KEEPER, TABLE), "Ada", "talent Mythos Knowledge", "add")
        self.press(belief, KEEPER)
        self.assertEqual((self.inv().believer, self.values()[2], self.conditions()), (True, 43, []))

    def test_hardening_from_the_award_cannot_halve_this_encounters_belief(self):
        options(self, self.it(KEEPER, TABLE), mythos_hardened=True)
        self.keeper_cmd("change", self.it(KEEPER, TABLE), "Ada", "Believer", "no")
        self.keeper_cmd("change", self.it(KEEPER, TABLE), "Ada", "Cthulhu Mythos", "35")
        buttons = self.adjust(san="-6")[2]["view"].buttons
        play.feed(3, 2, 7)
        onset = self.press(buttons.int_button, ALICE).followup.calls[-1][1]["view"].buttons
        self.press(onset.mythos_button, KEEPER)
        self.assertIn(("Mythos Hardened", "mythos_hardened"), self.conditions())
        self.press(buttons.belief_button, KEEPER)
        self.assertEqual(self.values()[2], 4)

    def test_belief_cost_precedes_the_award_for_the_same_shock(self):
        self.put(san=60)
        self.keeper_cmd("change", self.it(KEEPER, TABLE), "Ada", "Believer", "no")
        self.keeper_cmd("change", self.it(KEEPER, TABLE), "Ada", "Cthulhu Mythos", "4")
        buttons = self.adjust(san="-6")[2]["view"].buttons
        play.feed(3, 2, 7)
        onset = self.press(buttons.int_button, ALICE).followup.calls[-1][1]["view"].buttons
        self.press(onset.mythos_button, KEEPER)
        play.feed(6, 5)
        self.press(onset.bout_buttons[0], KEEPER)
        self.press(buttons.belief_button, KEEPER)
        self.assertEqual((self.inv().skills["cthulhu_mythos"], self.values()[2], self.lost_today()), (9, 50, (10, 12)))

    def test_reverting_only_belief_leaves_five_points_and_one_int_decision(self):
        from cocbot.campaigns.service import CampaignService
        self.keeper_cmd("change", self.it(KEEPER, TABLE), "Ada", "Believer", "no")
        self.keeper_cmd("change", self.it(KEEPER, TABLE), "Ada", "Cthulhu Mythos", "3")
        first = self.adjust(san="-5")[2]["view"].buttons
        combined = self.press(first.belief_button, KEEPER).response.calls[0][2]["view"].buttons
        deduction = self.last_event()
        play.feed(5, 2, 3)
        self.press(combined.int_button, ALICE)
        CampaignService(self.reader).revert(KEEPER, self.cid, deduction)
        self.assertEqual(self.conditions(), [("Temporarily insane (3 hours)", "temporary")])
        play.feed(5, 9)
        self.press(first.int_button, ALICE)
        self.assertEqual(self.q("SELECT natural FROM rolls"), [(25,)])

    def test_voluntary_belief_waits_for_the_keeper_during_a_bout(self):
        from apps.discord_bot.play.sanity.belief_views import choose
        from apps.discord_bot.posts.panels import Ctx
        from cocbot.campaigns.sanity_bouts import record_bout
        self.keeper_cmd("change", self.it(KEEPER, TABLE), "Ada", "Believer", "no")
        self.keeper_cmd("change", self.it(KEEPER, TABLE), "Ada", "Cthulhu Mythos", "6")
        record_bout(self.reader, KEEPER, self.cid, self.ada_id, "bout_real_time", "Amnesia")
        i = self.it(ALICE, TABLE)
        ctx = Ctx(db_path=self.db, owner_id=ALICE, guild_id=i.guild_id, channel_id=TABLE, lang="en")
        self.arun(choose(i, ctx, self.ada_id))
        asked = self.press(i.response.calls[0][2]["view"].confirm_button, ALICE)
        self.assertFalse(self.inv().believer)
        self.press(asked.response.calls[0][2]["view"].still_button, KEEPER)
        self.assertEqual((self.inv().believer, self.values()[2]), (False, 45))

    def test_belief_restores_the_int_duration_and_source_revert_removes_both(self):
        from cocbot.campaigns.service import CampaignService
        self.keeper_cmd("change", self.it(KEEPER, TABLE), "Ada", "Believer", "no")
        self.keeper_cmd("change", self.it(KEEPER, TABLE), "Ada", "Cthulhu Mythos", "4")
        button = self.adjust(san="-2")[2]["view"].buttons.belief_button
        source = self.last_event()
        combined = self.press(button, KEEPER).response.calls[0][2]["view"].buttons
        cost = self.last_event()
        play.feed(3, 2, 7)
        self.press(combined.int_button, ALICE)
        svc = CampaignService(self.reader)
        svc.revert(KEEPER, self.cid, cost)
        self.assertEqual(self.conditions(), [])
        from apps.discord_bot.play.sanity.sanity_day_views import reopened_belief
        self.assertIn("used already", play.text_of(self.press(button, KEEPER).response.calls[0]))
        with request(KEEPER, TABLE, None):
            fresh = reopened_belief(self.db, cost, "en").buttons.belief_button
        self.assertIn("7 hours", play.text_of(self.press(fresh, KEEPER).response.calls[0]))
        self.assertEqual(self.conditions(), [("Temporarily insane (7 hours)", "temporary")])
        svc.revert(KEEPER, self.cid, source)
        self.assertEqual((self.inv().believer, self.values()[2], self.conditions()), (False, 45, []))

    def test_int_prompt_with_an_earlier_insanity(self):
        self.kadjust(san="-9")
        self.keeper_cmd("day", self.it(KEEPER, TABLE))
        self.assertIn("Success adds 1D10 hours of temporary insanity", play.text_of(self.kadjust(san="-5")))

    def test_reverting_zero_cost_belief_reopens_the_loss_button(self):
        from cocbot.campaigns.service import CampaignService
        self.keeper_cmd("change", self.it(KEEPER, TABLE), "Ada", "Believer", "no")
        button = self.adjust(san="-1")[2]["view"].buttons.belief_button
        source = self.last_event()
        self.assertIn("costs no Sanity", play.text_of(self.press(button, KEEPER).response.calls[0]))
        from apps.discord_bot.play.sanity.sanity_day_views import reopened_belief
        cost = self.last_event()
        CampaignService(self.reader).revert(KEEPER, self.cid, cost)
        self.assertFalse(self.inv().believer)
        with request(KEEPER, TABLE, None):
            fresh = reopened_belief(self.db, cost, "en").buttons.belief_button
        self.press(fresh, KEEPER)
        self.assertEqual((self.inv().believer, self.values()[2]), (True, 44))
        CampaignService(self.reader).revert(KEEPER, self.cid, source)
        self.assertFalse(self.inv().believer)

    def test_one_change_carries_the_dying_buttons_and_roll_int(self):
        """One /adjust that leaves Ada dying (a hit of 12 from 10, half of 24 or more, to 0) and loses 6 Sanity
        is one post with both sets of buttons, each still for Ada's player only; using one leaves the other live; a
        gain later clears the wound states and leaves the insanity."""
        from tests.test_pulp_discord_creation import check_view_limits
        self.put(hp=10, luck=50)
        call = self.adjust(hp="-12", san="-6")
        text, view = play.text_of(call), call[2]["view"]
        self.assertIn("Condition — → Dying, Condition — → Unconscious", text)
        self.assertIn("**Ada**, roll INT for 6 Sanity lost at once", text)
        self.assertEqual([(b.label, b.row) for b in view.children],
                         [("Roll CON (dying)", 0), ("Avoid death (all Luck)", 0), ("Roll INT: Ada", 1)])
        check_view_limits(self, view)
        dying, sanity = view.parts
        self.assertIn("player or a Keeper of this campaign can use this",       # a Keeper may press it
                      play.text_of(self.press(dying.con_button, ERIN).response.calls[0]))
        self.assertIn("Only the player of Ada",
                      play.text_of(self.press(sanity.buttons.int_button, ERIN).response.calls[0]))
        posted = Message()
        play.feed(0, 3)                                          # CON 30 of 55: holds on
        i = play.it(ALICE, TABLE, message=posted)
        self.arun(dying.con_button.callback(i))
        self.assertIn("holds on this round", i.followup.calls[-1][0][0])
        self.assertEqual([b.disabled for b in posted.edits[-1]["view"].children], [True, True, False])
        play.feed(3, 2, 7)                                       # INT 23 of 80; 1D10 hours: 7
        i = play.it(ALICE, TABLE, message=posted)
        self.arun(sanity.buttons.int_button.callback(i))
        self.assertIn("**Ada is temporarily insane** for 7 hours", i.followup.calls[-1][0][0])
        self.adjust(hp="+5")
        self.assertEqual(self.conditions(), [("Temporarily insane (7 hours)", "temporary")])


if __name__ == "__main__":
    unittest.main()
