"""Sanity and healing (docs/PULP.md 2.5, 2.15, "Sanity over a day").

By hand: Ada (Pulp, Masks) at SAN 11, Luck 50, loses 2 and then 10 on failed Sanity rolls: 11 -> 9 -> 0, permanently
insane. Halving the first loss afterwards would give back 1 (0 -> 1); halved first, the same losses end at 0, so the late
reduction is refused and nothing is spent. Erin's Medicine on Ada (24 HP, hit to 10) heals 4 (Extreme, 01): 14; a second
Medicine with no hit since is refused that game day, and after `/keeper day` is the day's point, +1: 15. Bob (standard 7e, Lamp, 12 HP, hit to 8): Medicine 1D3 rolls 2
(10); a second asks first. A loss of 5 from SAN 5 leaves 0: no INT roll; a loss of 9 from 45 is indefinitely insane.
"""
import unittest

from engine.storage.requests import request
from tests import test_pulp_discord_play as play
from tests.fakes import HAVE_DISCORD
from tests.test_keeper_adjust import ALICE, BOB, ERIN, KEEPER, LAMP_CH, TABLE
from tests.test_sanity_loss_buttons import Message
from tests import test_keeper_adjust as rs
from tests import test_sanity_loss_reductions as ss


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class SanityAndHealingTests(rs.KeeperAdjustBase):
    loss = ss.SanityLossReductionsTests.loss

    def setUp(self):
        super().setUp()
        self.put(san=45, luck=50)

    def test_a_late_reduction_cannot_undo_a_later_loss_to_zero(self):
        self.put(san=11, luck=50)
        first = self.loss(80, "2")
        self.loss(80, "10")
        press = play.it(ALICE, TABLE, message=Message())
        self.arun(first.reduce_button.callback(press))
        self.assertIn("A later Sanity loss of **Ada** stands", play.text_of(press.response.calls[0]))
        self.assertEqual(self.values()[2:], (0, 50))

    def test_a_late_reduction_sees_self_help_taking_sanity_to_zero(self):
        """A later lowering of any line kind (here self-help's) stops the reduction."""
        from apps.discord_bot.play.rolls.improvement_views import self_help_view
        from cocbot.campaigns.sanity_used import development_phase
        self.put(san=3, luck=50)
        first = self.loss(80, "2")
        with self.conn() as c:
            development_phase(c, KEEPER, self.cid, [self.ada_id])
        play.feed(9, 9, 9)                                      # 99: the self-help roll fails, Sanity 1 -> 0
        with request(ALICE, TABLE, None):
            button = self_help_view(self.db, self.cid, self.ada_id, "en").children[0]
        self.arun(button.callback(play.it(ALICE, TABLE, message=Message())))
        press = play.it(ALICE, TABLE, message=Message())
        self.arun(first.reduce_button.callback(press))
        self.assertIn("A later Sanity loss of **Ada** stands", play.text_of(press.response.calls[0]))
        self.assertEqual(self.values()[2:], (0, 50))

    def medicine(self, uid, channel, target, *dice, natural=1):
        play.feed(natural % 10, natural // 10, *dice)
        i = play.it(uid, channel)
        self.arun(self.bot.tree.get_command("check").callback(i, "Medicine", 0, None, True, False, None))
        opened = play.it(uid, channel, message=Message())
        self.arun(i.response.calls[0][2]["view"].heal_button.callback(opened))
        pick = opened.response.calls[0][2]["view"]
        pick.select._values = [str(target)]
        picked = play.it(uid, channel)
        self.arun(pick._picked(picked))
        return picked

    def test_late_pulp_treatment_needs_hard_but_daily_care_does_not(self):
        self.keeper_cmd("change", play.it(KEEPER, TABLE), "Erin", "Medicine", "60")
        self.kadjust(hp="-10")
        self.keeper_cmd("day", play.it(KEEPER, TABLE))
        pick = self.medicine(ERIN, TABLE, self.ada_id, natural=42)
        self.assertIn("needs Hard", play.text_of(pick.response.calls[0]))
        typed = self.pulp_cmd("heal", play.it(ALICE, TABLE), play.choice("medicine"))
        self.assertIn("needs Hard", play.text_of(typed))
        self.medicine(ERIN, TABLE, self.ada_id, 3, natural=22)
        self.assertEqual(self.values()[0], 17)
        self.keeper_cmd("day", play.it(KEEPER, TABLE))
        self.medicine(ERIN, TABLE, self.ada_id, natural=42)
        self.assertEqual(self.values()[0], 18)

    def test_a_second_medicine_is_the_days_point_in_pulp_and_asks_in_7e(self):
        """The point is once a game day, not on the treatment's day, and `/pulp heal medicine`
        shares the count."""
        from cocbot.campaigns.sanity_day import begin_day
        self.put(hp=20)
        self.kadjust("Ada", hp="-10")
        self.medicine(ERIN, TABLE, self.ada_id)
        same_day = self.medicine(ERIN, TABLE, self.ada_id)
        self.assertIn("had their Medicine treatment today", play.text_of(same_day.response.calls[0]))
        self.assertEqual(self.values()[0], 14)
        i = play.it(ALICE, TABLE)
        cog = next(c for c in self.bot.cogs.values() if hasattr(c, "heal"))
        self.arun(cog.heal.callback(cog, i, type("C", (), {"value": "medicine", "name": "Medicine"})(), False, False))
        self.assertIn("already had a Medicine treatment", play.text_of(i.response.calls[0]))
        with self.conn() as c:
            begin_day(c, KEEPER, self.cid)
        again = self.medicine(ERIN, TABLE, self.ada_id)
        self.assertIn("+1, the day's Medicine point", again.followup.calls[0][0][0])
        third = self.medicine(ERIN, TABLE, self.ada_id)
        self.assertIn("already had this game day's Medicine point", play.text_of(third.response.calls[0]))
        self.assertEqual(self.values()[0], 15)
        self.put(iid=self.bob_id, hp=12)
        self.kadjust("Bob", channel=LAMP_CH, hp="-4")
        self.medicine(BOB, LAMP_CH, self.bob_id, 2)
        asked = self.medicine(BOB, LAMP_CH, self.bob_id, 2)
        self.assertIn("already had Medicine", play.text_of(asked.response.calls[0]))
        self.assertEqual(self.values(self.bob_id, self.lamp)[0], 10)

    def test_the_medicine_option_preserves_only_base_healing_on_treatment_day(self):
        self.keeper_cmd("day", play.it(KEEPER, TABLE))
        self.put(hp=10)
        self.medicine(ERIN, TABLE, self.ada_id)
        self.pulp_cmd("heal", play.it(ALICE, TABLE), play.choice("natural"), medicine=True)
        self.assertEqual(self.values()[0], 16)  # 10 + 4 treatment + 2 rest

    def test_keeper_can_award_a_second_die_for_recovery_with_the_key_connection(self):
        from apps.discord_bot.play.rolls.improvement_views import self_help_view
        from cocbot.campaigns.sanity_used import development_phase
        self.kadjust(san="-10")
        development_phase(self.reader, KEEPER, self.cid, [self.ada_id])
        with request(ALICE, TABLE, None):
            button = self_help_view(self.db, self.cid, self.ada_id, "en").children[-1]
        self.arun(button.callback(play.it(ALICE, TABLE)))
        play.feed(5, 9, 8, 2, 6)  # only the extra die passes 35
        self.arun(button.callback(play.it(KEEPER, TABLE)))
        self.assertEqual(self.values()[2], 41)

    def test_private_self_help_cleanup_cannot_hide_a_refused_result(self):
        self._skip_privately(refused=True)

    def test_private_self_help_posts_once(self):
        self._skip_privately(refused=False)

    def _skip_privately(self, refused):
        import discord
        from types import SimpleNamespace
        from apps.discord_bot.play.rolls.improvement_views import self_help_view
        from cocbot.campaigns.sanity_used import development_phase
        from tests.fakes import on_private_button

        development_phase(self.reader, KEEPER, self.cid, [self.ada_id])
        with request(ALICE, TABLE, None):
            view = self_help_view(self.db, self.cid, self.ada_id, "en")
        skip = next(b for b in view.children if b.label == "Skip self-help")
        it = on_private_button(play.it(ALICE, TABLE), skip)
        it.client = self.bot
        send = it.followup.send

        async def deliver(*args, **kw):
            if refused and not kw.get("ephemeral"):
                raise discord.Forbidden(SimpleNamespace(status=403, reason="denied"), "denied")
            return await send(*args, **kw)

        it.followup.send = deliver
        self.arun(view._scheduled_task(skip, it))
        (args, fields), = it.followup.calls
        self.assertEqual(fields["ephemeral"], refused)
        self.assertIn("Discord refused" if refused else "skips self-help", args[0])

    def test_continued_medicine_and_natural_healing_share_one_point_in_either_order(self):
        self.put(hp=10)
        self.medicine(ERIN, TABLE, self.ada_id)  # 14 after treatment
        for first, expected in ((True, 17), (False, 20)):
            self.keeper_cmd("day", play.it(KEEPER, TABLE))
            if first:
                self.medicine(ERIN, TABLE, self.ada_id)
            self.pulp_cmd("heal", play.it(ALICE, TABLE), play.choice("natural"), medicine=True)
            if not first:
                self.medicine(ERIN, TABLE, self.ada_id)
            self.assertEqual(self.values()[0], expected)

    def test_no_int_roll_at_sanity_zero_and_a_failure_does_not_promise_sanity(self):
        call = self.adjust(san="-9")
        self.assertIn("Failure leaves existing insanity in place", play.text_of(call))
        self.put(san=5)
        call = self.kadjust(san="-5")
        self.assertIn("no INT roll for a temporary insanity is made", play.text_of(call))
        view = call[2].get("view")
        self.assertIsNone(getattr(getattr(view, "buttons", None), "int_button", None))


if __name__ == "__main__":
    unittest.main()
