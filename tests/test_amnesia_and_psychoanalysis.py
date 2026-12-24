"""A bout's Amnesia suspends a hero's talents; Psychoanalysis treats another participant.

Masks (Pulp) at TABLE with Ada and Erin (tests.test_keeper_adjust). By hand: the real-time bout's roll 1 is Amnesia, its 1D10
rounds 5; while it is held Ada's Tough Guy (10 Luck) is refused in words that name Amnesia and Keen Vision adds no
bonus die to Spot Hidden; after Talents return both work. Ada's Psychoanalysis 60 succeeds at 20; Erin at SAN 40 with
the bot's "Temporarily insane (7 hours)" gains 1D3 = 2 (40 -> 42) and the insanity becomes 4 hours (7 / 2 rounded up).
"""
import unittest
from tests.test_event_kinds import record_event

from tests import test_keeper_adjust as rs
from tests import test_pulp_discord_play as play
from tests.fakes import HAVE_DISCORD
from tests.test_roll_followups import Message
from tests.test_keeper_adjust import ALICE, KEEPER, TABLE


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class AmnesiaAndPsychoanalysisTests(rs.KeeperAdjustBase):
    give = play.PulpDiscordTests.give

    def press(self, button, uid=ALICE):
        i = play.it(uid, TABLE, message=Message())
        if "jd:" in button.custom_id:
            import discord
            from tests.fakes import source_message
            i.type, i.client = discord.InteractionType.component, self.bot
            source_message(i, button.view)
        self.arun(button.callback(i))
        return i

    def check(self, subject, natural, uid=ALICE):
        play.feed(natural % 10, natural // 10, natural // 10)
        i = play.it(uid, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, subject, 0, None, True, False, None))
        return i.response.calls[0]

    def test_a_talent_is_refused_while_suspended_and_works_after(self):
        from cocbot.characters.service import InvestigatorService
        self.give("tough_guy")
        self.give("keen_vision")
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Spot Hidden", 50)
        play.feed(1, 5)
        i = play.it(KEEPER, TABLE)
        self.arun(self.pulp.app_command.get_command("table").callback(self.pulp, i, play.choice("bout_real_time"), "Ada"))
        view = i.response.calls[0][2]["view"]
        self.assertIn("suspended for 5 rounds", play.text_of(i.response.calls[0]))
        refused = play.text_of(self.pulp_cmd("talent_luck", play.it(ALICE, TABLE), "tough_guy"))
        self.assertIn("Tough Guy cannot be used", refused)
        self.assertIn("Amnesia", refused)
        self.assertNotIn("Bonus Dice", play.text_of(self.check("Spot Hidden", 30)))
        self.assertIn("talents return", play.text_of(self.press(view.return_button).response.calls[0]))
        # the crisis Luck roll after the lift is refused in the presser's own language (saved zh), marked once
        from engine.text.i18n import render
        from engine.text.preferences import set_language
        with self.conn() as c, c:
            set_language(c, ALICE, "zh")
        # A second live copy can outlast removal by the Keeper.
        play.feed(1, 3)
        i = play.it(KEEPER, TABLE)
        self.arun(self.pulp.app_command.get_command("table").callback(self.pulp, i, play.choice("bout_summary"), "Ada"))
        summary = i.response.calls[0][2]["view"]
        from cocbot.pulp.amnesia import end
        with self.conn() as c:
            end(c, KEEPER, summary.crisis_button.question.question_data["mark"]["condition_id"])
        self.assertEqual(play.text_of(self.press(summary.crisis_button).response.calls[0]),
                         "⚠️ " + render("am_gone", "zh", name="Ada"))
        with self.conn() as c, c:
            set_language(c, ALICE, "en")
        self.assertNotIn("cannot be used", play.text_of(self.pulp_cmd("talent_luck", play.it(ALICE, TABLE),
                                                                      "tough_guy")))
        self.assertIn("Keen Vision", play.text_of(self.check("Spot Hidden", 30)))

    def treat_temporary(self, label):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Psychoanalysis", 60)
        self.put(iid=self.erin_id, san=40)
        self.reader.execute("INSERT INTO campaign_conditions (campaign_id, investigator_id, label, added_by, bot_key) "
                            "VALUES (?, ?, ?, ?, 'temporary')", (self.cid, self.erin_id, label, str(KEEPER)))
        self.reader.commit()
        view = self.check("Psychoanalysis", 20)[2]["view"]
        chooser = self.press(view.treat_button).response.calls[0][2]["view"]
        self.assertEqual([o.value for o in chooser.select.options], [str(self.erin_id)])      # never oneself
        chooser.select._values = [str(self.erin_id)]
        play.feed(2)
        i = play.it(ALICE, TABLE)
        self.arun(chooser.select.callback(i))
        return view, i

    def test_treat_leaves_unknown_hours_to_the_keeper(self):
        _, i = self.treat_temporary("Temporary Insanity")
        self.assertIn("Keeper, halve the time left", i.followup.calls[0][0][0])
        self.assertEqual(self.values(self.erin_id)[2], 42)

    def test_treat_gives_sanity_and_halves_a_temporary_insanity(self):
        view, i = self.treat_temporary("Temporarily insane (7 hours)")
        self.assertIn("SAN 40 → 42", i.followup.calls[0][0][0])
        self.assertEqual(self.values(self.erin_id)[2], 42)
        self.assertEqual(self.q("SELECT label FROM campaign_conditions WHERE investigator_id=? AND removed_at IS NULL",
                                self.erin_id), [("Temporarily insane (4 hours)",)])
        self.assertIn("used already", play.text_of(self.press(view.treat_button).response.calls[0]))

    def test_permanent_patient_at_zero_maximum_cannot_be_treated(self):
        from cocbot.characters.service import InvestigatorService
        InvestigatorService(self.reader).set_skill(ALICE, self.ada_id, "Psychoanalysis", 60)
        self.put(iid=self.erin_id, san=0)
        self.keeper_cmd("change", play.it(KEEPER, TABLE), "Erin", "Cthulhu Mythos", "99")
        self.reader.execute("INSERT INTO campaign_conditions (campaign_id, investigator_id, label, added_by, bot_key) "
                            "VALUES (?, ?, 'Permanently insane', ?, 'permanent')", (self.cid, self.erin_id, str(KEEPER)))
        self.reader.commit()
        view = self.check("Psychoanalysis", 20)[2]["view"]
        pick = self.press(view.treat_button).response.calls[0][2]["view"]
        pick.select._values = [str(self.erin_id)]
        play.feed()      # refused before rolling the gain
        self.assertIn("Permanently insane", play.text_of(self.press(pick.select).response.calls[0]))
        self.assertEqual(self.q("SELECT event_id FROM campaign_events WHERE kind='psy_treat'"), [])

    def test_a_fumble_counts_for_the_patient_and_bars_the_analyst(self):
        from cocbot.campaigns.service import CampaignService
        from cocbot.pulp.psychoanalysis import last_treated_day
        svc = CampaignService(self.reader)
        svc.set_rules(KEEPER, self.cid, ruleset="coc7e", allow_other_ruleset=True)

        def fumble():
            roll = self.check("Psychoanalysis", 0)[2]["view"]  # 00
            pick = self.press(roll.psy_fumble_button, KEEPER).response.calls[0][2]["view"]
            pick.select._values = [str(self.erin_id)]
            play.feed(2)
            return self.press(pick.select, KEEPER)

        fumble()
        self.assertIsNone(last_treated_day(self.reader, self.cid, self.erin_id))
        self.keeper_cmd("day", play.it(KEEPER, TABLE))
        self.assertEqual(last_treated_day(self.reader, self.cid, self.erin_id), 1)
        self.assertIn("can no longer treat", play.text_of(fumble().response.calls[0]))
        self.assertEqual(self.values(self.erin_id)[2], 43)

    def recorded_treatment(self):
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        InvestigatorService(self.reader).set_skill(ALICE, self.ada_id, "Psychoanalysis", 50)
        CampaignService(self.reader).set_rules(KEEPER, self.cid, ruleset="coc7e", allow_other_ruleset=True,
                                               luck_spending=True)
        roll = self.check("Psychoanalysis", 60)[2]["view"]
        pick = self.press(roll.therapy_button, KEEPER).response.calls[0][2]["view"]
        pick.select._values = [str(self.erin_id)]
        self.assertIn("/keeper day", self.press(pick.select, KEEPER).followup.calls[0][0][0])
        self.keeper_cmd("day", play.it(KEEPER, TABLE))
        ask = self.press(roll.luck_button)
        self.press(ask.response.calls[0][2]["view"].option_buttons[0])
        treat = ask.message.edits[-1]["view"].treat_button
        self.assertIn("Erin", treat.label)
        return treat

    def test_recorded_benefit_blocks_a_pending_treatment_button(self):
        from cocbot.pulp.psychoanalysis import recorded_patient
        from cocbot.rolls.service import RollService
        button = self.recorded_treatment()
        roll = RollService(self.reader).get(ALICE, button.view.roll_id)
        self.assertEqual(recorded_patient(self.reader, roll), self.erin_id)
        record_event(self.reader, self.cid, self.erin_id, "psychoanalysis_luck", ref_id=roll.id, new=roll.id)
        self.assertIsNone(recorded_patient(self.reader, roll))
        play.feed(2)
        self.press(button)
        self.assertEqual(self.values(self.erin_id)[2], 45)

    def test_luck_treats_the_recorded_patient_once(self):
        treat = self.recorded_treatment()
        play.feed(2)
        self.press(treat)
        self.press(treat)
        self.assertEqual((self.values()[3], self.values(self.erin_id)[2]), (40, 47))

    def test_failed_treatment_keeps_the_days_starting_sanity(self):
        from cocbot.campaigns.service import CampaignService
        CampaignService(self.reader).set_rules(KEEPER, self.cid, ruleset="coc7e", allow_other_ruleset=True)
        self.keeper_cmd("day", play.it(KEEPER, TABLE))
        button = self.check("Psychoanalysis", 80)[2]["view"].therapy_button
        pick = self.press(button, KEEPER).response.calls[0][2]["view"].select
        pick._values = [str(self.erin_id)]
        self.press(pick, KEEPER)
        self.kadjust("Erin", san="-4")
        self.assertIn("indefinite insanity at 9 (a fifth of 45)", play.text_of(self.kadjust("Erin", san="-4")))
        self.assertIn("Erin is indefinitely insane", play.text_of(self.kadjust("Erin", san="-1")))

    def test_failed_monthly_treatment_prompts_before_a_fumble(self):
        from cocbot.campaigns.service import CampaignService
        from cocbot.pulp.psychoanalysis import barred
        CampaignService(self.reader).set_rules(KEEPER, self.cid, ruleset="coc7e", allow_other_ruleset=True)
        self.keeper_cmd("day", play.it(KEEPER, TABLE))

        def name_patient(button):
            pick = self.press(button, KEEPER).response.calls[0][2]["view"]
            pick.select._values = [str(self.erin_id)]
            return self.press(pick.select, KEEPER)

        name_patient(self.check("Psychoanalysis", 80)[2]["view"].therapy_button)
        question = name_patient(self.check("Psychoanalysis", 0)[2]["view"].psy_fumble_button)
        self.assertFalse(barred(self.reader, self.cid, self.ada_id, self.erin_id))
        play.feed(3)
        self.press(question.response.calls[0][2]["view"].go, KEEPER)
        self.assertEqual(self.values(self.erin_id)[2], 42)
        self.assertTrue(barred(self.reader, self.cid, self.ada_id, self.erin_id))

    def test_fumbled_therapy_during_a_bout_counts_without_sanity_loss(self):
        from cocbot.campaigns.sanity_bouts import record_bout
        from cocbot.campaigns.service import CampaignService
        from cocbot.pulp.psychoanalysis import barred, last_treated_day
        CampaignService(self.reader).set_rules(KEEPER, self.cid, ruleset="coc7e", allow_other_ruleset=True)
        self.keeper_cmd("day", play.it(KEEPER, TABLE))
        record_bout(self.reader, KEEPER, self.cid, self.erin_id, "bout_real_time_7e", "Amnesia")
        roll = self.check("Psychoanalysis", 0)[2]["view"]
        pick = self.press(roll.psy_fumble_button, KEEPER).response.calls[0][2]["view"]
        pick.select._values = [str(self.erin_id)]
        question = self.press(pick.select, KEEPER).response.calls[0][2]["view"]
        self.assertFalse(barred(self.reader, self.cid, self.ada_id, self.erin_id))
        self.press(question.still_button, KEEPER)
        self.assertEqual(self.values(self.erin_id)[2], 45)
        self.assertTrue(barred(self.reader, self.cid, self.ada_id, self.erin_id))
        self.assertEqual(last_treated_day(self.reader, self.cid, self.erin_id), 2)

    def test_an_insane_talent_cannot_be_added_after_switching_rules(self):
        from cocbot.campaigns.service import CampaignService
        post = self.kadjust(san="-10")[2]["view"]
        play.feed(2)
        rolled = self.press(next(b for b in post.children if "talent" in b.label), KEEPER)
        add = rolled.response.calls[0][2]["view"].children[0]
        CampaignService(self.reader).set_rules(KEEPER, self.cid, ruleset="coc7e", allow_other_ruleset=True)
        self.assertIn("original Pulp campaign", play.text_of(self.press(add).response.calls[0]))
        self.assertEqual(self.q("SELECT talent_key FROM investigator_talents WHERE investigator_id=?", self.ada_id), [])


if __name__ == "__main__":
    unittest.main()
