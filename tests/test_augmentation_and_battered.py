"""Augmentation, the stay-conscious roll and Battered.

Ada (Pulp, in Masks at TABLE): HP at most 24 (CON 55 + SIZ 65) / 5, CON 55. Expected values by hand from the books:
an augmented use fails when neither a fifth of the skill nor Cthulhu Mythos is met (P pp. 78-79); a hit of 12 of 24 that
leaves her above 0 asks a CON roll to stay conscious (P p. 66); Battered halves the hit points held before the
insanity (P p. 76).
"""
import unittest

from engine.storage.requests import request
from tests import test_psychic_power_costs as np
from tests import test_pulp_table_results as nt
from tests import test_keeper_adjust as rs
from tests import test_pulp_discord_play as play
from tests.fakes import HAVE_DISCORD, set_input
from tests.test_keeper_adjust import ALICE, KEEPER, TABLE


def _labels(view):
    return [b.label for b in view.children] if view is not None else []


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class AugmentAndConTests(rs.KeeperAdjustBase):
    skill, press = np.PsychicPowerCostsTests.skill, np.PsychicPowerCostsTests.press        # helpers only (not the parent's tests)

    def augmented(self, skill, natural):
        play.feed(natural % 10, natural // 10)
        i = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, skill, 0, None, True, False,
                                                             "insane_skill_augmentation:roll:"))
        return i.response.calls[0][2].get("view")

    def test_a_failed_augmented_roll_offers_no_heal_and_a_failed_push_is_fatal_for_the_dying(self):
        """70 on First Aid 60 fails; pushed to 37 (a success of the skill) with Mythos 10 meets neither 12 nor 10,
        with Erin dying: the fatal patient picker, no Heal."""
        self.put(iid=self.erin_id, hp=10)
        self.kadjust("Erin", hp="-12")
        self.skill("First Aid", 60)
        self.skill("Cthulhu Mythos", 10)
        play.PulpDiscordTests.give(self, "insane_skill_augmentation", "insane", "insanity")
        view = self.augmented("first_aid", 70)
        modal = self.press(view.push_button).response.calls[0][1][0]
        set_input(modal.line, "reach inside the wound")
        play.feed(7, 3, 4)  # 37, then the minimum further SAN loss
        u = play.it(ALICE, TABLE)
        self.arun(modal.on_submit(u))
        view = u.response.calls[0][2]["view"]
        self.assertIn(view.fatal_button, view.children)
        self.assertNotIn("Heal", _labels(view))

    def test_a_typed_con_check_is_the_stay_conscious_roll_once(self):
        """After the hit, /check CON rolled 80 against 55 marks Unconscious, once: a second typed CON check is not
        read again, and the hit's own Roll CON refuses."""
        self.put(hp=20)
        hit = self.kadjust("Ada", hp="-12")[2]["view"]
        play.feed(0, 8)
        i = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, "CON", 0, None, True, False, None))
        self.assertEqual(self.q("SELECT state_key FROM campaign_conditions WHERE removed_at IS NULL"),
                         [("unconscious_con",)])
        self.assertTrue(i.followup.calls)                   # Stay conscious (Luck) follows
        play.feed(0, 8)
        self.arun(self.bot.tree.get_command("check").callback(play.it(ALICE, TABLE), "CON", 0, None, True, False, None))
        self.assertEqual(self.q("SELECT COUNT(*) FROM campaign_events WHERE kind='judged_roll'"), [(1,)])
        con = next(b for b in hit.children if "CON" in (b.label or ""))
        self.assertEqual(len(self.press(con).response.calls), 1)        # refused in words, nothing rolled
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls"), [(2,)])

    def test_a_typed_check_outside_the_bounds_is_an_ordinary_check(self):
        """An Idea roll of 30 against INT 80 after a loss of 6 is not the
        loss's INT roll (no insanity); a CON check of 80 against 55 after the hit of 12 was healed is not the roll to
        stay conscious (no mark)."""
        self.put(san=45, hp=24)
        self.kadjust("Ada", san="-6")
        play.feed(0, 3, 7)
        self.arun(self.bot.tree.get_command("check").callback(play.it(ALICE, TABLE), "Idea", 0, None, True, False,
                                                             None))
        self.kadjust("Ada", hp="-12")
        self.kadjust("Ada", hp="+12")
        play.feed(0, 8)
        self.arun(self.bot.tree.get_command("check").callback(play.it(ALICE, TABLE), "CON", 0, None, True, False, None))
        self.assertEqual(self.q("SELECT label FROM campaign_conditions WHERE removed_at IS NULL"), [])
        self.assertEqual(self.q("SELECT COUNT(*) FROM campaign_events WHERE kind IN ('sanity_int', 'judged_roll')"),
                         [(0,)])

    def test_a_line_that_changed_nothing_leaves_the_typed_int_roll_due(self):
        """Mythos Hardened (Cthulhu Mythos 40), a loss of 6, then Insane skill augmentation, whose point
        halves to nothing: a typed INT check of 33 against 80 is still the loss's INT roll (temporarily insane)."""
        from cocbot.campaigns.service import CampaignService
        with self.conn() as c:
            CampaignService(c).set_rules(KEEPER, self.cid, mythos_hardened=True)
        self.put(san=45)
        self.skill("Cthulhu Mythos", 40)
        self.skill("First Aid", 60)
        play.PulpDiscordTests.give(self, "insane_skill_augmentation", "insane", "insanity")
        self.kadjust("Ada", san="-6")
        self.augmented("first_aid", 70)
        play.feed(3, 3, 5)
        self.arun(self.bot.tree.get_command("check").callback(play.it(ALICE, TABLE), "INT", 0, None, True, False,
                                                             None))
        self.assertEqual(self.q("SELECT COUNT(*) FROM campaign_events WHERE kind='sanity_int'"), [(1,)])


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class BatteredTests(rs.KeeperAdjustBase):
    table, press = nt.PulpTableResultsTests.table, nt.PulpTableResultsTests.press

    def test_battered_uses_hit_points_at_onset_even_after_a_later_hit(self):
        self.put(hp=16, san=45)
        self.kadjust(san="-9")
        self.kadjust(hp="-4")
        view = self.table("bout_summary", 3, 6, inv="Ada")
        self.assertIn("HP 12 → 8", self.press(view.apply_button))

    def test_battered_uses_the_hit_as_it_stood_before_late_tough_guy(self):
        from tests.test_roll_followups import Message
        play.PulpDiscordTests.give(self, "tough_guy")
        self.put(hp=24, san=60)
        hit = self.kadjust(hp="-7")[2]["view"]
        self.kadjust(san="-12")
        i = play.it(ALICE, TABLE, message=Message())
        self.arun(next(b for b in hit.children if "Tough Guy" in b.label).callback(i))
        self.arun(i.response.calls[0][2]["view"].confirm_button.callback(play.it(ALICE, TABLE)))
        self.assertEqual(self.values()[0], 22)
        view = self.table("bout_summary", 3, 6, inv="Ada")
        self.assertIn("HP 22 → 8", self.press(view.apply_button))

    def test_history_reopens_battered_with_its_original_fallback(self):
        from apps.discord_bot.play.sanity.table_views import reopened_battered
        from cocbot.campaigns.service import CampaignService
        self.put(hp=16)
        view = self.table("bout_summary", 3, 6, inv="Ada")
        self.kadjust(hp="-4")
        self.press(view.apply_button)
        event = self.last_event()
        CampaignService(self.reader).revert(KEEPER, self.cid, event)
        with request(KEEPER, TABLE, None):
            again = reopened_battered(self.reader, self.db, event, "en")
        self.assertIn("HP 12 → 8", self.press(again.apply_button))

    def test_battered_for_a_reverted_insanity_names_no_command_that_would_judge_a_hit(self):
        """The loss behind the insanity reverted, then Apply: nothing changes, and the refusal does not send the Keeper
        to /keeper adjust, which would judge the halving as a hit."""
        from cocbot.campaigns.service import CampaignService
        self.put(hp=16, san=45)
        self.kadjust(san="-9")
        loss = self.q("SELECT MAX(event_id) FROM campaign_events WHERE kind='resource' AND field='san'")[0][0]
        view = self.table("bout_summary", 3, 6, inv="Ada")
        CampaignService(self.reader).revert(KEEPER, self.cid, loss)
        said = self.press(view.apply_button)
        self.assertIn("no longer held by **Ada**", said)
        self.assertNotIn("enter it with `/keeper adjust`", said)
        self.assertIn("it is not a hit", said)
        self.assertIn("could trigger a wound or a CON roll", said)      # possible, not certain: -8 of 16 is no wound
        self.assertEqual(self.values()[0], 16)

    def test_battered_halves_the_hit_points_at_the_roll_and_never_takes_the_last(self):
        """Rolled at 15, 6 lost before Apply: 9 -> 7 (half of 15). Rolled at 1: nothing taken."""
        self.put(hp=15)
        view = self.table("bout_summary", 3, 6, inv="Ada")
        self.kadjust(hp="-6")
        self.assertIn("HP 9 → 7", self.press(view.apply_button))
        self.put(hp=1)
        view = self.table("bout_summary", 3, 6, inv="Ada")
        self.assertIn("nothing was taken", self.press(view.apply_button))
        self.assertEqual(self.values()[0], 1)


if __name__ == "__main__":
    unittest.main()
