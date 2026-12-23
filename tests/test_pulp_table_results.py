"""A /pulp table result carried through (docs/PULP.md "Table results carried through").

Masks (Pulp) at TABLE with Ada and Erin (both SAN 45 as made). By hand: Power surge (failed casting 16) with
1D10 POW 3 and 1D10 SAN 4 is POW 99 -> 102 and SAN 45 -> 41; Rage (real-time bout 3) with 1D10 rounds 5 is the
condition "Rage, 5 rounds".
"""
import unittest

from tests import test_keeper_adjust as rs
from tests import test_pulp_discord_play as play
from tests.fakes import HAVE_DISCORD
from tests.test_roll_followups import Message
from tests.test_keeper_adjust import ALICE, KEEPER, TABLE
from engine.discord.controls import bare


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class PulpTableResultsTests(rs.KeeperAdjustBase):
    def table(self, key, *dice, inv):
        play.feed(*dice)
        i = play.it(KEEPER, TABLE)
        self.arun(self.pulp.app_command.get_command("table").callback(self.pulp, i, play.choice(key), inv))
        return i.response.calls[0][2]["view"]

    def press(self, button, uid=KEEPER):
        i = play.it(uid, TABLE, message=Message())
        self.arun(button.callback(i))
        return play.text_of(i.response.calls[0])

    def sheet(self, iid):
        return self.q("SELECT san_current, char_pow FROM investigators WHERE investigator_id=?", iid)[0]

    def test_the_bouts_usual_hours_fill_a_missing_duration_in_both_rulesets(self):
        for key in ("bout_summary_7e", "bout_summary"):
            play.feed(4, 7)
            call = self.pulp_cmd("table", play.it(KEEPER, TABLE), play.choice(key))
            self.assertIn("7 hours", play.text_of(call))

    def test_apply_changes_the_named_investigator_once(self):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as conn:
            InvestigatorService(conn).set_characteristics(rs.ERIN, self.erin_id, {"POW": 99})
        ada, erin = self.sheet(self.ada_id), self.sheet(self.erin_id)
        view = self.table("failed_casting", 16, 3, 4, 2, inv="Erin")
        self.assertIn("Only a Keeper or assistant of this campaign", self.press(view.apply_button, ALICE))
        self.assertEqual(self.sheet(self.erin_id), erin)
        self.assertIn("SAN 45 → 41", self.press(view.apply_button))
        self.assertEqual(self.sheet(self.erin_id), (41, 102))
        self.assertEqual(self.sheet(self.ada_id), ada)                   # the other participant untouched
        self.assertIn("used already", self.press(view.apply_button))
        self.assertEqual(self.sheet(self.erin_id), (41, 102))
        logged = self.q("SELECT kind, field, old_value, new_value FROM campaign_events WHERE campaign_id=? AND "
                        "investigator_id=? AND kind IN ('resource', 'pulp_pow') ORDER BY event_id", self.cid, self.erin_id)
        self.assertEqual(sorted(logged), [("pulp_pow", "pow", "99", "102"), ("resource", "san", "45", "41")])

    def test_power_surge_waits_for_the_bout_ruling_and_applies_once(self):
        from cocbot.campaigns.sanity_bouts import record_bout
        record_bout(self.reader, KEEPER, self.cid, self.ada_id, "bout_real_time", "Amnesia")
        result = self.table("failed_casting", 16, 3, 4, 2, inv="Ada")
        ask = play.it(KEEPER, TABLE, message=Message())
        self.arun(result.apply_button.callback(ask))
        self.assertEqual(self.sheet(self.ada_id), (45, 45))
        self.press(ask.response.calls[0][2]["view"].still_button)
        self.press(result.apply_button)
        self.assertEqual(self.sheet(self.ada_id), (45, 48))

    def test_add_as_condition(self):
        view = self.table("bout_real_time", 3, 5, inv="Ada")
        self.assertIn("Only a Keeper or assistant of this campaign", self.press(view.condition_button, ALICE))
        self.assertIn("Rage, 5 rounds", self.press(view.condition_button))
        self.assertEqual(self.q("SELECT investigator_id, label FROM campaign_conditions WHERE campaign_id=?", self.cid),
                         [(self.ada_id, "Rage, 5 rounds")])
        self.assertIn("used already", self.press(view.condition_button))

    def test_rolled_phobia_explains_the_trigger_after_the_bout_post(self):
        from cocbot.campaigns.service import CampaignService
        view = self.table("bout_real_time", 9, 3, inv="Ada")
        play.feed(1)
        pick = play.it(KEEPER, TABLE, message=Message())
        self.arun(view.pick_button.callback(pick))
        post = pick.response.calls[0]
        self.assertIn("bathing", play.text_of(post))
        self.press(post[2]["view"].children[0])
        condition, = CampaignService(self.reader).conditions(self.cid, self.ada_id)
        self.assertEqual(condition.label, "Phobia: Ablutophobia")
        self.assertIn("bathing", condition.shown("en"))

    def test_recovered_phobia_and_original_add_share_one_condition(self):
        from apps.discord_bot.recovery.question_recovery import recover
        from tests.fakes import set_input
        view = self.table("bout_real_time", 9, 3, inv="Ada")
        play.feed(1)
        pick = play.it(KEEPER, TABLE, message=Message())
        self.arun(view.pick_button.callback(pick))
        add = pick.response.calls[0][2]["view"].children[0]
        late, _ = recover(self.db, KEEPER, TABLE, "en", custom=bare(add.custom_id))
        self.assertIsNotNone(late)
        press = play.it(KEEPER, TABLE)
        self.arun(late.condition_button.callback(press))
        modal = press.response.calls[0][1][0]
        set_input(modal.line, "Ablutophobia")
        self.arun(modal.on_submit(play.it(KEEPER, TABLE)))
        self.assertIn("used already", self.press(add))
        self.assertEqual(self.q("SELECT label FROM campaign_conditions"), [("Phobia: Ablutophobia",)])

    def test_robbed_roll_survives_restart_once_for_the_owner(self):
        from apps.discord_bot.recovery.question_recovery import recover
        view = self.table("bout_summary", 2, 3, inv="Ada")
        late, _ = recover(self.db, ALICE, TABLE, "en", custom=bare(view.robbed_button.custom_id))
        self.assertIsNotNone(late)
        play.feed(2, 3)
        self.press(late.robbed_button, ALICE)
        self.assertIn("used already", self.press(view.robbed_button, ALICE))
        self.assertEqual(self.q("SELECT natural FROM rolls"), [(32,)])

    def test_recovered_phobia_roll_leads_to_the_original_add(self):
        from apps.discord_bot.recovery.question_recovery import recover
        from cocbot.campaigns.questions import keeper_waiting
        view = self.table("bout_real_time", 9, 3, inv="Ada")
        self.assertEqual([q.kind for q in keeper_waiting(self.reader, self.cid, keeper=KEEPER)], ["table.mark"])
        late, _ = recover(self.db, KEEPER, TABLE, "en", custom=bare(view.pick_button.custom_id))
        self.assertIsNotNone(late)
        play.feed(1)
        pick = play.it(KEEPER, TABLE, message=Message())
        self.arun(late.pick_button.callback(pick))
        self.assertIn("used already", self.press(view.pick_button))
        self.press(pick.response.calls[0][2]["view"].children[0])
        self.assertEqual(self.q("SELECT label FROM campaign_conditions"), [("Phobia: Ablutophobia",)])

    def test_choreomania_can_also_mean_frenzy(self):
        from cocbot.campaigns.sanity_bouts import explained_condition
        play.feed(26)
        post = self.pulp_cmd("table", play.it(KEEPER, TABLE), play.choice("manias"))
        self.assertIn("frenzy", play.text_of(post))
        self.assertIn("狂乱", explained_condition("Mania: Choreomania", "zh"))

    def test_a_bout_in_history_explains_what_the_hero_did(self):
        from cocbot.campaigns.service import CampaignService
        from cocbot.ui.keeper_text import history_text
        self.table("bout_real_time", 8, 2, inv="Ada")
        events = CampaignService(self.reader).history(KEEPER, self.cid, self.ada_id)
        self.assertIn("opposite", history_text(events, "en"))


if __name__ == "__main__":
    unittest.main()
