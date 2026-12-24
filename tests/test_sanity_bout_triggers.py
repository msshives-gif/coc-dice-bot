"""The bout a Sanity loss brings, once per horror, read from the present state."""
import unittest

from tests import test_keeper_adjust as rs
from tests import test_pulp_discord_play as play
from tests.fakes import set_input
from tests.test_keeper_adjust import ALICE, ERIN, GUILD, KEEPER, TABLE
from tests.test_sanity_loss_buttons import Message
from engine.discord.controls import bare


@unittest.skipUnless(play.HAVE_DISCORD, "discord.py not installed")
class SanityBoutTriggersTests(rs.KeeperAdjustBase):
    def setUp(self):
        super().setUp()
        self.put(san=45, luck=50)

    def press(self, button, uid=KEEPER, *dice):
        if dice:
            play.feed(*dice)
        p = play.it(uid, TABLE, message=Message())
        self.arun(button.callback(p))
        return p

    def loss(self, typed):
        """A failed Sanity roll (80 against 45) and the Keeper's loss form: the loss's post and its view."""
        play.feed(0, 8)
        i = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, "SAN", 0, None, True, False, None))
        press = self.press(i.response.calls[0][2]["view"].sanity_button)
        modal = press.response.calls[0][1][0]
        set_input(modal.loss, typed)
        submit = play.it(KEEPER, TABLE)
        self.arun(modal.on_submit(submit))
        return submit, submit.response.calls[0][2]["view"]

    def halve(self, view):
        p = self.press(view.reduce_button, ALICE)
        confirm = play.it(ALICE, TABLE)
        self.arun(p.response.calls[0][2]["view"].confirm_button.callback(confirm))

    def restart(self, view, button, uid):
        import discord
        from apps.discord_bot.recovery.dead_buttons import reply
        from apps.discord_bot.posts.questions import posted
        message = Message()
        message.flags = discord.MessageFlags()
        message.id, message.created_at = 10004, discord.utils.utcnow()
        message.components = [discord.ActionRow(row) for row in view.to_components()]
        posted(view, message)
        view.stop()
        it = play.it(uid, TABLE, message=message)
        it.type = discord.InteractionType.component
        it.data = {"custom_id": bare(button.custom_id)}
        self.arun(reply(self.bot, it))
        self.assertFalse(message.edits)
        return message, it.response.calls[0][2]["view"]

    def test_reduce_after_restart_preserves_the_keepers_belief_link(self):
        from apps.discord_bot.recovery.question_recovery import recover
        from cocbot.campaigns.waiting import keeper_waiting
        self.keeper_cmd("change", play.it(KEEPER, TABLE), "Ada", "Believer", "no")
        _, loss = self.loss("4")
        source = self.last_event()
        post, fresh = self.restart(loss, loss.reduce_button, ALICE)
        self.assertTrue(callable(fresh.spent_controls))
        self.assertIsNone(recover(self.db, ALICE, TABLE + 1, "en", roll=loss.roll_id)[0])
        self.halve(fresh)
        gain = self.last_event()
        self.assertEqual(self.values()[2:], (43, 42))
        self.assertIn("spent 8 Luck", post.edits[-1]["content"])
        waiting = keeper_waiting(self.reader, self.cid, keeper=KEEPER)
        self.assertIn(("belief.first", str(post.id)), [(q.kind, q.message_id) for q in waiting])
        belief = next(b for b in post.edits[-1]["view"].children if "First-hand" in b.label and not b.disabled)
        live, _ = recover(self.db, KEEPER, TABLE, "en", custom=bare(belief.custom_id))
        self.press(live.buttons.belief_button)
        self.assertTrue(self.inv().believer)

        from cocbot.campaigns.service import CampaignService
        linked = self.last_event()
        back = CampaignService(self.reader).revert(KEEPER, self.cid, source)
        self.assertEqual(back.reverts_event_id, source)
        self.assertEqual(self.q("SELECT event_id FROM campaign_events WHERE reverted_by_event_id=? ORDER BY event_id",
                                back.id), [(source,), (gain,), (linked,)])
        self.assertEqual(self.values()[2:], (45, 42))
        self.assertFalse(self.inv().believer)

    def insanity(self):
        button = self.adjust(san="-5")[2]["view"].buttons.int_button
        return self.press(button, ALICE, 0, 3, 4).followup.calls[-1][1]["view"]

    def test_recovered_talent_roll_leaves_the_bout_and_mythos_answerable(self):
        from apps.discord_bot.recovery.question_recovery import recover
        view = self.insanity()
        button = view.buttons.talent_button
        post, fresh = self.restart(view, button, KEEPER)
        self.assertTrue(callable(fresh.spent_controls))
        other, _ = recover(self.db, KEEPER, TABLE, "en", custom=bare(button.custom_id))
        result = self.press(fresh.buttons.talent_button, KEEPER, 4)
        self.assertIn("Insane constitution", play.text_of(result.response.calls[0]))
        play.feed()  # no second draw
        self.assertIn("used already", play.text_of(self.press(other.buttons.talent_button).response.calls[0]))
        buttons = post.edits[-1]["view"].children
        for label in ("The Mythos", "real time"):
            old = next(b for b in buttons if label in b.label and not b.disabled)
            live, _ = recover(self.db, KEEPER, TABLE, "en", custom=bare(old.custom_id))
            self.press(live.children[0], KEEPER, 3, 3, 3)
        self.assertEqual(self.inv().skills["cthulhu_mythos"], 5)
        self.assertTrue(self.q("SELECT 1 FROM campaign_events WHERE kind='sanity_bout'"))

    def test_old_add_and_numbered_roll_share_the_original_talent(self):
        from apps.discord_bot.recovery.question_recovery import recover
        view = self.insanity()
        rolled = self.press(view.buttons.talent_button, KEEPER, 4).response.calls[0][2]["view"]
        post, fresh = self.restart(rolled, rolled.talent_buttons[0], ALICE)
        play.feed()
        other, _ = recover(self.db, ALICE, TABLE, "en", roll=view.buttons.talent_roll)
        self.press(fresh.talent_buttons[0], ALICE)
        self.assertIn("insane_constitution", self.inv().talents)
        self.assertTrue(post.edits[-1]["view"].talent_buttons[0].disabled)
        again = self.press(other.talent_buttons[0], ALICE)
        self.assertIn("used already", play.text_of(again.response.calls[0]))

    def test_table_and_insanity_post_share_one_draw_across_restart(self):
        post = self.insanity()
        _, keeper = self.restart(post, post.buttons.talent_button, KEEPER)
        play.feed(3)
        command = play.PulpDiscordTests.pulp_cmd(self, "table", play.it(ALICE, TABLE),
                                                play.choice("insane_talents"), "Ada")
        result = command[2]["view"]
        _, add = self.restart(result, result.talent_buttons[0], ALICE)
        play.feed()  # the Keeper's earlier copy cannot roll again
        refused = self.press(keeper.buttons.talent_button)
        self.assertIn("used already", play.text_of(refused.response.calls[0]))
        self.press(add.talent_buttons[0], ALICE)
        self.assertIn("insane_power", self.inv().talents)
        self.assertIn("used already", play.text_of(self.press(result.talent_buttons[0], ALICE).response.calls[0]))

    def old_press(self, view, button, who=ALICE, channel=TABLE):
        """A press on a post made before the restart (the view no longer listening): the private reply's text."""
        import discord
        from apps.discord_bot.recovery.dead_buttons import reply
        message = Message()
        message.flags = discord.MessageFlags()
        message.id, message.created_at = 10004, discord.utils.utcnow()
        message.components = [discord.ActionRow(row) for row in view.to_components()]
        view.stop()
        it = play.it(who, channel, message=message)
        it.type = discord.InteractionType.component
        it.data = {"custom_id": bare(button.custom_id)}
        self.arun(reply(self.bot, it))
        return "\n".join(play.text_of(c) for c in it.response.calls) + "".join(c[0][0] for c in it.followup.calls)

    def test_an_old_keeper_button_answers_who_can_act_and_names_no_roll(self):
        """After a restart the roller and another player press the Keeper's bout button on the roller's loss post: each
        gets the refusal that says who can act, marked once, with no /rolls hint (the roll is not the other player's,
        and reopening it gives the roller no Keeper decision). The same for a loss typed by hand."""
        _, view = self.loss("10")
        roll = self.q("SELECT MAX(roll_id) FROM rolls")[0][0]
        for who in (ALICE, ERIN):
            said = self.old_press(view, view.sanity_buttons.bout_buttons[1], who)
            self.assertTrue(said.startswith("⚠️ Only a Keeper or assistant of this campaign"), said)
            self.assertEqual(said.count("⚠️"), 1)
            self.assertNotIn("/rolls", said)
            self.assertNotIn(f"#{roll}", said)
        typed = self.kadjust(san="-9")[2]["view"]
        said = self.old_press(typed, typed.buttons.bout_buttons[1])
        self.assertTrue(said.startswith("⚠️ Only a Keeper or assistant of this campaign"), said)
        self.assertNotIn("Find the roll's number", said)

    def test_a_follow_up_in_another_channel_never_names_the_first_channels_roll(self):
        """Masks links a second channel. Ada's SAN roll is in TABLE; the typed INT roll in the second channel brings
        the bout and Mythos offers there. After a restart neither Erin nor Ada, pressing them there, is told roll #1."""
        other = 700000000000000055
        from cocbot.campaigns.service import CampaignService
        with self.conn() as c:
            CampaignService(c).link_channel(KEEPER, self.cid, other, GUILD)
            c.commit()
        self.loss("6")
        play.feed(0, 3, 4)
        int_roll = play.it(ALICE, other)
        self.arun(self.bot.tree.get_command("check").callback(int_roll, "INT"))
        view = int_roll.followup.calls[-1][1]["view"]
        for who in (ERIN, ALICE):
            for button in (view.buttons.bout_buttons[0], view.buttons.mythos_button):
                said = self.old_press(view, button, who, other)
                self.assertNotIn("roll:1", said)
                self.assertNotIn("#1", said)
                self.assertTrue(said.startswith("⚠️ "), said)

    def test_the_roll_hint_is_only_for_the_pressers_own_roll_here(self):
        """The stored question's roll is a hint only for its roller in its channel: a damage question carries the
        attacker's roll (here the Keeper's), which the injured player is never told."""
        from types import SimpleNamespace
        from apps.discord_bot.recovery.dead_buttons import _roll_hint
        play.feed(1, 1)
        keeper_roll = play.it(KEEPER, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(keeper_roll, "50"))
        number = self.q("SELECT MAX(roll_id) FROM rolls")[0][0]
        q = dict(roll_id=number, kind="damage.resist", event_id=None, campaign_id=self.cid, investigator_id=self.ada_id)

        def press(who, channel):
            it = SimpleNamespace(message=None, user=SimpleNamespace(id=who), channel_id=channel)
            return _roll_hint(self.db, it, ["question", "1", "x"], q)
        self.assertEqual(press(ALICE, TABLE), (None, True))
        self.assertEqual(press(KEEPER, TABLE), (str(number), True))
        self.assertEqual(press(KEEPER, TABLE + 1), (None, True))

    def test_without_a_roll_the_old_button_does_not_speak_of_one(self):
        """The Keeper presses a bout button of a loss typed by hand after it was answered: nothing to reopen, and no
        roll behind it, so no "don't reroll"."""
        typed = self.kadjust(san="-9")[2]["view"]
        self.press(typed.buttons.bout_buttons[1], KEEPER, 3, 4)
        said = self.old_press(typed, typed.buttons.bout_buttons[1], KEEPER)
        self.assertTrue(said.startswith("⚠️ "), said)
        self.assertNotIn("reroll", said)

    def test_a_halving_that_withdraws_the_insanity_leaves_the_int_success_its_own_bout(self):
        """10 from 45 halved to 5, INT passed: the temporary-insanity post carries working bout buttons,
        and once one is rolled the loss post's buttons refuse (one horror, one bout)."""
        _, view = self.loss("10")
        sb = view.sanity_buttons
        self.halve(view)
        self.assertNotIn(sb.bout_buttons[0], view.children)          # the onset was withdrawn: its bout went too
        p = self.press(sb.int_button, ALICE, 5, 0, 4)                # INT 05: temporarily insane
        int_view = p.followup.calls[-1][1]["view"]
        bout = self.press(int_view.buttons.bout_buttons[0], KEEPER, 3, 3, 3, 3)
        self.assertIn("Rage", play.text_of(bout.response.calls[0]))
        again = self.press(sb.bout_buttons[1], KEEPER, 3, 3, 3)
        self.assertIn("rolled already", play.text_of(again.response.calls[0]))
        self.assertEqual(self.q("SELECT COUNT(*) FROM campaign_events WHERE kind='sanity_bout'"), [(1,)])

    def test_injury_closes_open_luck_until_history_undoes_that_hit(self):
        from cocbot.campaigns.service import CampaignService
        from cocbot.pulp.service import PulpService
        PulpService(self.reader).add_talent(ALICE, self.ada_id, "insane_strength", "insane", "insanity")
        play.PulpDiscordTests.give(self, "tough_guy")
        play.feed(5, 9, 9, 3, 4)  # STR 95, then 7 damage, reduced to 2
        i = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, "STR", declare="insane_strength"))
        view = i.response.calls[0][2]["view"]
        luck = self.press(view.luck_button, ALICE).response.calls[0][2]["view"]
        hit = self.press(next(b for b in view.children if b.label.startswith("Apply")))
        tough = next(b for b in hit.response.calls[0][2]["view"].children if "Tough Guy" in b.label)
        confirm = self.press(tough, ALICE).response.calls[0][2]["view"]
        self.press(confirm.confirm_button, ALICE)
        refused = self.press(luck.option_buttons[0], ALICE)
        self.assertIn("already applied", play.text_of(refused.response.calls[0]))
        self.assertEqual((self.values()[0], self.values()[3]), (22, 40))
        event = self.q("SELECT event_id FROM campaign_events WHERE field='hp' ORDER BY event_id DESC LIMIT 1")[0][0]
        CampaignService(self.reader).revert(KEEPER, self.cid, event)
        fresh = self.press(view.luck_button, ALICE).response.calls[0][2]["view"]
        self.press(fresh.option_buttons[0], ALICE)
        self.assertEqual((self.values()[0], self.values()[3]), (24, 5))

    def failed_recall(self):
        from cocbot.pulp.service import PulpService
        PulpService(self.reader).add_talent(ALICE, self.ada_id, "insane_recall", "insane", "insanity")
        play.feed(0, 9, 8)
        i = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, "EDU", 0, None, True, False, "insane_recall"))
        view = i.response.calls[0][2]["view"]
        return view

    def test_recall_success_on_push_withdraws_the_original_bout(self):
        view = self.failed_recall()
        ask = self.press(view.push_button, ALICE)
        modal = ask.response.calls[0][1][0]
        set_input(modal.line, "Try again")
        play.feed(1, 1, 2)
        self.arun(modal.on_submit(play.it(ALICE, TABLE)))
        self.assertFalse(getattr(ask.message.edits[-1]["view"], "bout_buttons", None))
        self.press(view.bout_buttons[0], KEEPER, 3, 5, 4)
        self.assertEqual(self.values()[2], 45)

    def test_recall_cannot_spend_sanity_after_leaving_pulp(self):
        from cocbot.campaigns.service import CampaignService
        view = self.failed_recall()
        CampaignService(self.reader).set_rules(KEEPER, self.cid, ruleset="coc7e", allow_other_ruleset=True)
        reply = self.press(view.bout_buttons[1], KEEPER, 3, 5, 4)
        self.assertIn("rules have changed", play.text_of(reply.response.calls[0]))
        self.assertEqual(self.values()[2], 45)

    def test_recall_bout_closes_even_an_open_luck_offer(self):
        view = self.failed_recall()
        luck = self.press(view.luck_button, ALICE).response.calls[0][2]["view"]
        self.press(view.bout_buttons[0], KEEPER, 3, 5, 4)
        refused = self.press(luck.option_buttons[0], ALICE)
        self.assertIn("already rolled the bout", play.text_of(refused.response.calls[0]))
        self.assertEqual(self.values()[2:], (44, 50))

    def test_insane_recall_takes_its_point_inside_its_own_bout(self):
        """Already insane (9 from 45), a failed declared Insane recall: one bout, none offered after."""
        from cocbot.pulp.service import PulpService
        self.adjust(san="-9")
        PulpService(self.reader).add_talent(ALICE, self.ada_id, "insane_recall", "insane", "insanity")
        play.feed(0, 9, 8)
        i = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, "EDU", 0, None, True, False, "insane_recall"))
        h = self.press(i.response.calls[0][2]["view"].bout_buttons[0], KEEPER, 3, 5, 4)
        text, view = play.text_of(h.response.calls[0]), h.response.calls[0][2].get("view")
        self.assertIn("brings no other bout", text)
        self.assertFalse([b for b in (view.children if view else []) if "bout" in (b.label or "").lower()])


if __name__ == "__main__":
    unittest.main()
