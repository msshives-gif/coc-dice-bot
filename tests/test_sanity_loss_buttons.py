"""A participant's Sanity check carries a "Sanity loss" button for the Keeper; in Pulp the player may then
reduce the loss with Luck.

Ada (Pulp, in Masks at TABLE): SAN 45 of 99, Luck 50. Expected values by hand: a d100 of 80 fails, 20 succeeds, 99 is a
fumble (SAN below 50: 96-100). "0/1D6" on a failure with a 4 on the die loses 4 (45 -> 41); "1/1D6" on a success loses
1 and on a fumble 6 (the most 1D6 gives), which calls for the 5-or-more reminder. Halving a loss of 8 costs 16 Luck
and leaves 4: Luck 50 -> 34, and SAN 37 -> 41 (the 4 the halving removed given back).
"""
import unittest
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from engine.storage.requests import request
from cocbot.campaigns import sanity_loss
from cocbot.campaigns.sanity_bouts import record_bout

from tests.rules_screen import options
from tests import test_pulp_discord_play as play
from tests import test_keeper_adjust as rs
from tests.fakes import HAVE_DISCORD, check_controls, set_input
from tests.test_keeper_adjust import ALICE, CAROL, KEEPER, TABLE
from engine.discord.controls import bare

if HAVE_DISCORD:
    import discord
    from apps.discord_bot.recovery.dead_buttons import reply
    from apps.discord_bot.recovery.question_recovery import recover

INVOLUNTARY = "Keeper, choose an involuntary action"


class Message:
    """A posted message whose edits are recorded."""

    def __init__(self):
        self.edits = []

    async def edit(self, **kw):
        check_controls(kw.get("view"), sent=kw)
        self.edits.append(kw)


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class SanityLossButtonsTests(rs.KeeperAdjustBase):
    def setUp(self):
        super().setUp()
        self.put(san=45, luck=50)

    def check(self, natural):
        play.feed(natural % 10, natural // 10)                  # the ones die, then the tens die
        i = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, "SAN", 0, None, True, False, None))
        (call,) = i.response.calls
        self.roll_text = play.text_of(call)
        return call[2].get("view")

    def press(self, view, uid=KEEPER):
        i = play.it(uid, TABLE, message=Message())
        self.arun(view.sanity_button.callback(i))
        return i

    def enter(self, view, typed, *dice, uid=KEEPER):
        press = self.press(view, uid)
        kind, (modal,), _ = press.response.calls[0]
        self.assertEqual(kind, "send_modal")
        set_input(modal.loss, typed)
        play.feed(*dice)
        submit = play.it(uid, TABLE)
        self.arun(modal.on_submit(submit))
        return submit.response.calls[0], press.message, modal

    def events(self, last):
        return self.q("SELECT actor_user_id, kind, field, old_value, new_value FROM campaign_events "
                      "WHERE event_id>? AND kind<>'roll' ORDER BY event_id", last)

    def dead_loss_reply(self, original, form=None):
        now = discord.utils.utcnow()
        if form:
            it = play.it(KEEPER, TABLE)
            it.type = discord.InteractionType.modal_submit
            it.data = {"custom_id": bare(form.custom_id)}
        else:
            button = original.sanity_button
            embed = discord.Embed().set_footer(text=f"Roll #{original.roll_id}")
            message = SimpleNamespace(components=[SimpleNamespace(children=[button])], embeds=[embed],
                                      created_at=now - timedelta(hours=1))
            it = play.it(KEEPER, TABLE, message=message)
            it.type = discord.InteractionType.component
            it.data = {"custom_id": bare(button.custom_id)}
        self.arun(reply(SimpleNamespace(db_path=self.db, started_at=now), it))
        return it.followup.calls[0][0][0] if it.followup.calls else play.text_of(it.response.calls[-1])

    def test_missed_loss_after_restart(self):
        original = self.check(80)
        with patch.object(sanity_loss, "WINDOW_SECONDS", -1):
            line = self.dead_loss_reply(original)
        self.assertIn("/keeper adjust", line)
        self.assertNotIn("Waiting on you", line)

        from apps.discord_bot.play.rolls.check_post import roll_card
        from cocbot.campaigns.waiting import keeper_waiting
        from cocbot.rolls.history import projection
        from engine.errors import NotFound
        with patch.object(sanity_loss, "WINDOW_SECONDS", -1), self.conn() as conn:
            roll = sanity_loss._roll(conn, original.roll_id)
            card = roll_card(self.db, roll, "Ada", "en")
            self.assertIn(f"/keeper adjust investigator:{self.ada_id} campaign:{self.cid} san:-N", "\n".join(card.lines))
            def review(who):
                return projection(self.db, who, TABLE, roll.id, "en", controls=False, line=None, show_luck=False)
            self.assertIn("/keeper adjust", review(KEEPER)[1])
            with self.assertRaises(NotFound):
                review(play.BOB)
            self.assertFalse(keeper_waiting(conn, self.cid, keeper=KEEPER))

    def test_late_loss_buttons_respect_both_bout_answers(self):
        with self.conn() as c:
            record_bout(c, KEEPER, self.cid, self.ada_id, "bout_real_time", "Rage")
        for answer, expected in (("still", "no loss was entered"), ("over", "already been entered")):
            original = self.check(80)
            old = self.press(original).response.calls[0][1][0]
            call, _, submitted = self.enter(original, "0/6")
            decision = call[2]["view"]
            with patch.object(sanity_loss, "WINDOW_SECONDS", -1):
                self.arun(getattr(decision, answer + "_button").callback(play.it(KEEPER, TABLE)))
                from apps.discord_bot.play.rolls.check_post import roll_card
                from cocbot.rolls.history import detail, projection
                with self.conn() as conn:
                    roll = sanity_loss._roll(conn, original.roll_id)
                    card = roll_card(self.db, roll, "Ada", "en")
                owner = detail(self.db, roll.user_id, roll.id, "en")
                gm = projection(self.db, KEEPER, TABLE, roll.id, "en", controls=False, line=None, show_luck=False)
                for shown in (card, owner, gm):
                    self.assertNotIn("/keeper adjust", str(shown))
                for form in (None, old, submitted):
                    line = self.dead_loss_reply(original, form)
                    with self.subTest(answer=answer, form=form):
                        self.assertIn(expected, line)
                        self.assertNotIn("/keeper adjust", line)
                        self.assertNotIn("this button takes the new loss", line)
        self.assertEqual(self.values()[2], 39)

    def test_only_a_loss_already_submitted_survives_the_deadline(self):
        with self.conn() as c:
            record_bout(c, KEEPER, self.cid, self.ada_id, "bout_real_time", "Rage")
        form = self.press(self.check(80)).response.calls[0][1][0]
        call, _, _ = self.enter(self.check(80), "3")
        button = call[2]["view"].over_button
        with patch.object(sanity_loss, "WINDOW_SECONDS", -1):
            view, _ = recover(self.db, KEEPER, TABLE, "en", custom=bare(button.custom_id))
            self.assertIsNotNone(view)
            self.arun(view.over_button.callback(play.it(KEEPER, TABLE)))
            self.assertEqual(self.values()[2], 42)
            view, line = recover(self.db, KEEPER, TABLE, "en", custom=bare(form.custom_id))
            self.assertIsNone(view)
            self.assertIn("/keeper adjust", line)

    def test_waiting_loss_reopens_in_original_channel_until_entered(self):
        original = self.check(80)
        other = play.LOUNGE
        panel = self.keeper_cmd("panel", play.it(KEEPER, other), str(self.cid))[2]["embed"]
        self.assertIn("involuntary action", panel.description)
        self.assertIn("enter Sanity loss", panel.description)
        self.assertIn(f"<#{TABLE}>", panel.description)
        self.assertIn(f"/rolls roll:{original.roll_id}", panel.description)
        press = play.it(KEEPER, TABLE)
        self.arun(self.bot.tree.get_command("rolls").callback(press, original.roll_id))
        restored = press.response.calls[0][2]["view"]
        self.enter(restored, "3")
        self.assertEqual(self.values()[2], 42)
        reminder = self.keeper_cmd("panel", play.it(KEEPER, TABLE))[2]["embed"].description
        self.assertIn("involuntary action", reminder)
        self.assertNotIn("enter Sanity loss", reminder)
        self.assertNotIn("/rolls", reminder)

    def test_a_reverted_loss_is_no_involuntary_action_on_the_console(self):
        """A failed SAN roll's loss reverted: the row no longer asks for an involuntary action but says the loss was
        reverted and the roll still failed. It stays while the loss can be entered again, including while the entry
        waits on a bout decision (entered again during a running bout), and goes once it cannot."""
        from cocbot.campaigns.service import CampaignService
        original = self.check(80)
        self.enter(original, "3")
        event = self.q("SELECT MAX(event_id) FROM campaign_events WHERE kind='resource' AND field='san'")[0][0]
        with self.conn() as c:
            CampaignService(c).revert(KEEPER, self.cid, event)
        reminder = self.keeper_cmd("panel", play.it(KEEPER, TABLE))[2]["embed"].description
        self.assertNotIn("involuntary action", reminder)
        self.assertIn("Sanity loss reverted: enter it again, or leave it. The SAN roll still failed.", reminder)
        self.assertIn(f"/rolls roll:{original.roll_id}", reminder)
        with patch.object(sanity_loss, "WINDOW_SECONDS", -1):
            reminder = self.keeper_cmd("panel", play.it(KEEPER, TABLE))[2]["embed"].description
        self.assertNotIn("Sanity loss reverted", reminder)
        self.assertNotIn("involuntary action", reminder)
        with self.conn() as c:
            record_bout(c, KEEPER, self.cid, self.ada_id, "bout_real_time", "Rage")
        self.assertIn("over_button", dir(self.enter(original, "2")[0][2]["view"]))      # the bout question waits
        reminder = self.keeper_cmd("panel", play.it(KEEPER, TABLE))[2]["embed"].description
        self.assertIn("Sanity loss reverted", reminder)

    def test_interrupted_int_push_keeps_the_keeper_buttons(self):
        from apps.discord_bot.play.rolls import push_delivery
        call = self.adjust(san="-6")
        play.feed(0, 9)
        roll = play.it(ALICE, TABLE, message=Message())
        self.arun(call[2]["view"].buttons.int_button.callback(roll))
        card = roll.response.calls[0][2]["view"]
        source = Message()
        source.id = 390
        opened = play.it(ALICE, TABLE, message=source)
        self.arun(card.push_button.callback(opened))
        form = opened.response.calls[0][1][0]
        set_input(form.line, "Recall the scene")
        play.feed(3, 2, 7)
        pushed = play.it(ALICE, TABLE, message=source)
        with patch.object(push_delivery, "notice", side_effect=SystemExit), self.assertRaises(SystemExit):
            self.arun(form.on_submit(pushed))
        restart = play.it(ALICE, TABLE)
        from tests.test_roll_discord import readable
        from types import SimpleNamespace
        restart.channel = readable(SimpleNamespace(id=TABLE))
        self.arun(push_delivery.resume(self.db, restart, card.roll_id))
        self.assertEqual(restart.response.calls[0][0], "defer")
        self.assertIn("7 hours", restart.followup.calls[0][0][0])
        self.assertTrue(restart.followup.calls[0][1]["view"].buttons.bout_buttons)
        self.assertFalse(push_delivery.pending(self.db))

    def test_one_loss_decision_per_roll_during_a_bout(self):
        call = self.adjust(san="-6")
        play.feed(3, 2, 7)
        roll = play.it(ALICE, TABLE, message=Message())
        self.arun(call[2]["view"].buttons.int_button.callback(roll))
        play.feed(2, 2, 2, 2)
        self.arun(roll.followup.calls[-1][1]["view"].buttons.bout_buttons[0].callback(play.it(KEEPER, TABLE)))
        original = self.check(80)
        other = self.press(original, CAROL).response.calls[0][1][0]
        decision = self.enter(original, "3")[0][2]["view"]
        set_input(other.loss, "4")
        submit = play.it(CAROL, TABLE)
        self.arun(other.on_submit(submit))
        self.assertIn("Waiting for a Keeper", play.text_of(submit.response.calls[0]))
        history = play.it(CAROL, TABLE)
        self.arun(self.bot.tree.get_command("rolls").callback(history, original.roll_id))
        controls = history.response.calls[0][2]["view"]
        self.assertEqual([b.label for b in controls.children], ["The bout is over", "Still in the bout: no loss"])
        self.arun(decision.still_button.callback(play.it(KEEPER, TABLE)))
        self.assertEqual(self.values()[2], 39)
        fresh = self.enter(original, "4", uid=CAROL)[0][2]["view"]
        self.arun(fresh.over_button.callback(play.it(CAROL, TABLE)))
        self.assertEqual(self.values()[2], 35)

    def test_failed_check_the_keeper_enters_the_notation_once(self):
        last = self.last_event()
        view = self.check(80)
        (kind, args, kw), roll_msg, modal = self.enter(view, "0/1D6", 4)
        self.assertFalse(kw.get("ephemeral", False))
        text = args[0]
        self.assertIn("🎲 1D6 → 4 = **4**", text)
        self.assertIn("SAN 45 → 41 of 99 (-4)", text)
        self.assertIn(INVOLUNTARY, self.roll_text)
        self.assertNotIn(INVOLUNTARY, text)
        self.assertNotIn("Sanity lost at once", text)
        self.assertEqual(self.values()[2], 41)
        self.assertEqual(self.events(last), [(str(KEEPER), "resource", "san", "45", "41")])
        # the button stays on the roll, so that a reverted loss can be entered again
        self.assertEqual([c.label for c in roll_msg.edits[-1]["view"].children], ["Check SAN loss (Keeper)"])
        # a second press, and the old form sent again, apply nothing
        again = self.press(view)
        self.assertTrue(again.response.calls[0][2].get("ephemeral"))
        self.assertIn("already been entered", play.text_of(again.response.calls[0]))
        submit = play.it(KEEPER, TABLE)
        self.arun(modal.on_submit(submit))
        self.assertIn("already been entered", play.text_of(submit.response.calls[0]))
        self.assertEqual(self.values()[2], 41)
        self.assertEqual(len(self.events(last)), 1)

    def test_belief_and_the_encounter_are_one_shock(self):
        self.keeper_cmd("change", play.it(KEEPER, TABLE), "Ada", "Believer", "no")
        self.keeper_cmd("change", play.it(KEEPER, TABLE), "Ada", "Cthulhu Mythos", "4")
        (_, _, kw), _, _ = self.enter(self.check(20), "1/1D6")  # even a success can cost Sanity
        button = kw["view"].buttons.belief_button
        press = play.it(KEEPER, TABLE, message=Message())
        self.arun(button.callback(press))
        self.assertIn("5 Sanity lost at once", play.text_of(press.response.calls[0]))
        self.arun(button.callback(play.it(KEEPER, TABLE, message=Message())))
        self.assertEqual(self.values()[2], 40)
        self.assertTrue(self.inv().believer)
        play.feed(1, 9)
        self.arun(self.bot.tree.get_command("check").callback(play.it(ALICE, TABLE), "INT", 0, None, True))
        self.assertEqual(self.q("SELECT field FROM campaign_events WHERE kind='sanity_int'"), [("int",)])

    def test_belief_waits_for_confirmation_while_luck_is_open(self):
        self.keeper_cmd("change", play.it(KEEPER, TABLE), "Ada", "Believer", "no")
        call, _, _ = self.enter(self.check(90), "1/1D6", 4)
        self.assertIn("before confirming belief", play.text_of(call))
        prompt = play.it(KEEPER, TABLE)
        self.arun(call[2]["view"].sanity_buttons.belief_button.callback(prompt))
        self.assertFalse(self.inv().believer)
        confirm = prompt.response.calls[0][2]["view"].children[0]
        self.arun(confirm.callback(play.it(KEEPER, TABLE)))
        self.assertTrue(self.inv().believer)

    def test_success_takes_the_left_side_and_a_fumble_the_maximum(self):
        view = self.check(20)
        panel = lambda: self.keeper_cmd("panel", play.it(KEEPER, TABLE))[2]["embed"].description
        self.assertIn("enter Sanity loss", panel())
        self.press(view)
        self.assertEqual(panel().count("enter Sanity loss"), 1)
        (_, args, _), _, _ = self.enter(view, "1/1D6")
        self.assertNotIn("Waiting on you", panel())
        self.assertIn("Loss: **1**", args[0])
        self.assertIn("SAN 45 → 44 of 99 (-1)", args[0])
        self.assertNotIn(INVOLUNTARY, args[0])
        (_, args, _), _, _ = self.enter(self.check(99), "1/1D6")    # no die is fed: none is rolled
        self.assertIn("A fumble takes the most the dice can give: 1D6 = **6**", args[0])
        self.assertIn("SAN 44 → 38 of 99 (-6)", args[0])
        self.assertIn("6 Sanity lost at once", args[0])
        self.assertIn(INVOLUNTARY, self.roll_text)
        self.assertEqual(self.values()[2], 38)

    def test_only_the_keepers_can_press_and_bad_input_is_refused(self):
        view = self.check(80)
        press = self.press(view, uid=ALICE)
        self.assertEqual(play.text_of(press.response.calls[0]),
                         "⚠️ Only this campaign's Keepers can enter a Sanity loss.")
        self.assertTrue(press.response.calls[0][2].get("ephemeral"))
        (_, args, kw), _, _ = self.enter(view, "lots")
        self.assertTrue(kw.get("ephemeral"))
        self.assertIn("like `0/1D6`", args[0])
        self.assertEqual(self.values()[2], 45)

    def test_luck_takes_back_the_mark_when_mythos_only_equals_corrected_sanity(self):
        from cocbot.campaigns.hardened import held
        options(self, play.it(KEEPER, TABLE), mythos_hardened=True)
        self.put(san=48)
        self.keeper_cmd("change", play.it(KEEPER, TABLE), "Ada", "Cthulhu Mythos", "45")
        (_, _, kw), _, _ = self.enter(self.check(80), "0/6")
        self.assertTrue(held(self.reader, self.cid, self.ada_id))
        press = play.it(ALICE, TABLE, message=Message())
        self.arun(kw["view"].reduce_button.callback(press))
        play.PulpDiscordTests.confirm(self, press.response.calls[0], channel=TABLE)
        self.assertFalse(held(self.reader, self.cid, self.ada_id))
        self.assertIn("mark from this loss has been removed", press.message.edits[-1]["content"])
        from cocbot.campaigns.service import CampaignService
        svc = CampaignService(self.reader)
        (loss,), (refund,) = self.q("SELECT event_id FROM campaign_events WHERE kind='resource' AND field='san' "
                                    "ORDER BY event_id")
        svc.revert(KEEPER, self.cid, refund)
        self.assertTrue(held(self.reader, self.cid, self.ada_id))
        svc.revert(KEEPER, self.cid, loss)
        self.assertFalse(held(self.reader, self.cid, self.ada_id))

    def test_pulp_the_player_halves_the_loss_with_luck_once(self):
        last = self.last_event()
        (_, args, kw), _, _ = self.enter(self.check(80), "0/1D10", 8)
        self.assertIn("SAN 45 → 37 of 99 (-8)", args[0])
        reduce_view = kw["view"]
        posted = Message()
        keeper = play.it(KEEPER, TABLE, message=posted)
        self.arun(reduce_view.reduce_button.callback(keeper))
        self.assertIn("Only Ada's player", play.text_of(keeper.response.calls[0]))
        press = play.it(ALICE, TABLE, message=posted)
        self.arun(reduce_view.reduce_button.callback(press))
        prompt = press.response.calls[0]
        self.assertTrue(prompt[2].get("ephemeral"))
        self.assertIn("37 → 41", play.text_of(prompt))
        play.PulpDiscordTests.confirm(self, prompt, ALICE, channel=TABLE)
        text = posted.edits[-1]["content"]
        self.assertIn("spent 16 Luck and the loss is **4** instead of 8", text)
        self.assertIn("SAN 37 → 41 of 99 (+4)", text)                       # SAN as it is now
        self.assertNotIn("Sanity lost at once", text)
        self.assertEqual(self.values()[2:], (41, 34))
        self.assertEqual(self.events(last), [(str(KEEPER), "resource", "san", "45", "37"),
                                             (str(ALICE), "pulp_halve_sanity", "luck", "50", "34"),
                                             (str(ALICE), "resource", "san", "37", "41")])
        play.PulpDiscordTests.confirm(self, prompt, ALICE, channel=TABLE)      # a second press changes nothing
        self.assertEqual(self.values()[2:], (41, 34))
        self.assertEqual(len(self.events(last)), 3)


    def test_a_reduction_after_the_keepers_revert_is_refused_and_spends_nothing(self):
        from cocbot.campaigns.service import CampaignService
        (_, _, kw), _, _ = self.enter(self.check(80), "0/1D10", 8)
        event = self.q("SELECT MAX(event_id) FROM campaign_events WHERE kind='resource'")[0][0]
        with self.conn() as c:
            CampaignService(c).revert(KEEPER, self.cid, event)
        self.assertEqual(self.values()[2:], (45, 50))
        press = play.it(ALICE, TABLE, message=Message())
        self.arun(kw["view"].reduce_button.callback(press))
        self.assertIn("reverted this loss", play.text_of(press.response.calls[0]))
        self.assertEqual(self.values()[2:], (45, 50))

    def test_resilient_points_alone_from_the_button(self):
        self.reader.execute("INSERT INTO investigator_talents (investigator_id, talent_key, kind, source, note) "
                            "VALUES (?, 'resilient', 'pulp', 'award', NULL)", (self.ada_id,))
        self.reader.commit()
        (_, _, kw), _, _ = self.enter(self.check(80), "0/1D10", 8)             # SAN 45 -> 37
        posted = Message()
        press = play.it(ALICE, TABLE, message=posted)
        self.arun(kw["view"].reduce_button.callback(press))
        kind, (modal,), _ = press.response.calls[0]
        self.assertEqual((kind, modal.points.label), ("send_modal", "Resilient points (0-4 halved, 0-8 not)"))
        set_input(modal.points, "3")
        set_input(modal.halve, "no")
        submit = play.it(ALICE, TABLE)
        self.arun(modal.on_submit(submit))
        play.PulpDiscordTests.confirm(self, submit.response.calls[0], ALICE, channel=TABLE)
        self.assertEqual(self.values()[2:], (40, 47))                          # 3 Luck, 3 points back: no halving
        self.assertIn("the loss is **5** instead of 8", posted.edits[-1]["content"])


    def test_int_closes_luck_but_keeps_the_indefinite_bout(self):
        (_, args, kw), _, _ = self.enter(self.check(80), "10")
        posted = Message()
        posted.content = args[0]
        view = kw["view"]
        self.assertFalse(view.reduce_button.disabled)
        play.feed(3, 9)
        self.arun(view.sanity_buttons.int_button.callback(play.it(ALICE, TABLE, message=posted)))
        edit = posted.edits[-1]
        self.assertTrue(edit["view"].reduce_button.disabled)
        self.assertNotIn("20 Luck", edit["content"])
        self.assertTrue(any(not b.disabled for b in edit["view"].sanity_buttons.bout_buttons))

    def undo_reduction(self, loss, *, before=None, after=None, channel=TABLE):
        from tests.fakes import on_private_button
        from apps.discord_bot.keeper.history_posts import render_history
        from apps.discord_bot.posts.panels import Ctx
        (_, _, kw), posted, _ = self.enter(self.check(80), str(loss))
        if before:
            before(kw["view"].sanity_buttons)
        press = play.it(ALICE, TABLE, message=posted)
        self.arun(kw["view"].reduce_button.callback(press))
        play.PulpDiscordTests.confirm(self, press.response.calls[0], ALICE, channel=TABLE)
        event = self.q("SELECT MAX(event_id) FROM campaign_events WHERE kind='resource' AND field='san'")[0][0]
        if after:
            after(kw["view"].sanity_buttons)

        async def undo():
            ctx = Ctx(self.db, KEEPER, play.GUILD, "en", channel)
            _, history = render_history(ctx, self.cid, self.ada_id)
            ask, confirm = play.it(KEEPER, channel), play.it(KEEPER, channel)
            history.revert_select._values = [str(event)]
            await history.revert_select.callback(ask)
            button = ask.response.calls[0][2]["view"].confirm_button
            await button.callback(on_private_button(confirm, button))
            self.revert_button = button
            return confirm.followup.calls[-1][1].get("view")
        return self.arun(undo())

    def reversal_note(self):
        from tests.fakes import on_private_button
        press = on_private_button(play.it(KEEPER, TABLE), self.revert_button)
        self.arun(self.revert_button.callback(press))
        call, = press.response.calls
        self.assertTrue(call[2]["ephemeral"])
        self.assertIsNone(call[2].get("view"))
        self.assertFalse(press.followup.calls)
        return call[1][0]

    def test_restoration_respects_the_original_talent_draw(self):
        def draw(buttons):
            play.feed(3)
            keeper = play.it(KEEPER, TABLE, message=Message())
            self.arun(buttons.talent_button.callback(keeper))
            add = keeper.response.calls[0][2]["view"].talent_buttons[0]
            self.arun(add.callback(play.it(ALICE, TABLE, message=Message())))
        buttons = self.undo_reduction(9, before=draw).buttons
        self.assertIn("insane_power", self.inv().talents)
        self.assertIsNone(buttons.talent_button)
        self.assertIsNotNone(buttons.mythos_button)

    def test_restoration_keeps_the_independent_talent_after_a_mythos_gain(self):
        def gain(buttons):
            play.feed(3, 2, 7)
            player = play.it(ALICE, TABLE, message=Message())
            self.arun(buttons.int_button.callback(player))
            temporary = player.followup.calls[-1][1]["view"].buttons
            self.arun(temporary.mythos_button.callback(play.it(KEEPER, TABLE, message=Message())))
        buttons = self.undo_reduction(10, after=gain).buttons
        note = self.reversal_note()
        self.assertIn("/pulp table table:Insane talent", note)
        self.assertNotIn("did the Mythos cause it", note)
        self.assertIsNone(buttons.mythos_button)
        self.assertIsNone(buttons.int_button)
        fresh, _ = recover(self.db, KEEPER, TABLE, "en", custom=bare(buttons.talent_button.custom_id))
        self.assertIsNotNone(fresh)

    def test_recovered_int_after_reversal_uses_the_current_rules(self):
        from cocbot.campaigns.service import CampaignService
        def switch(buttons):
            CampaignService(self.reader).set_rules(KEEPER, self.cid, ruleset="coc7e", allow_other_ruleset=True)
        button = self.undo_reduction(10, after=switch).buttons.int_button
        fresh, _ = recover(self.db, ALICE, TABLE, "en", custom=bare(button.custom_id))
        play.feed(3, 2, 7)
        player = play.it(ALICE, TABLE, message=Message())
        self.arun(fresh.buttons.int_button.callback(player))
        result = player.followup.calls[-1][1]["view"].buttons
        self.assertIsNone(result.talent_button)
        self.assertEqual(result.bout_buttons[0].question.question_data["ruleset"], "coc7e")

    def test_two_channels_share_one_int_reminder(self):
        from cocbot.campaigns.service import CampaignService
        from cocbot.campaigns.waiting import keeper_waiting
        CampaignService(self.reader).link_channel(KEEPER, self.cid, play.LOUNGE, play.GUILD)
        old = []
        view = self.undo_reduction(11, after=lambda b: old.append(b.int_button), channel=play.LOUNGE)
        due = keeper_waiting(self.reader, self.cid, keeper=KEEPER)
        self.assertEqual([q.name for q in due if q.kind == "int"], ["Ada"])
        play.feed(3, 9)
        self.arun(old[0].callback(play.it(ALICE, TABLE, message=Message())))
        self.arun(view.buttons.int_button.callback(play.it(ALICE, play.LOUNGE, message=Message())))
        self.assertEqual(self.q("SELECT natural FROM rolls WHERE subject_key='INT'"), [(93,)])

    def test_timeout_keeps_the_last_insane_talent_offer(self):
        self.check_last_offer(self.undo_reduction(9))

    def test_timeout_keeps_the_last_ordinary_talent_offer(self):
        self.check_last_offer(self.adjust(san="-9")[2]["view"])

    def check_last_offer(self, view):
        view.message = Message()
        buttons = view.buttons
        play.feed(3, 9, 3, 3, 3)
        for b in (buttons.int_button, buttons.mythos_button, buttons.bout_buttons[0]):
            self.arun(b.callback(play.it(KEEPER, TABLE, message=view.message)))
        self.assertFalse(buttons.talent_button.disabled)
        self.arun(view.on_timeout())
        self.assertIs(view.message.edits[-1]["view"], view)

    def test_reverted_reduction_offers_the_original_int_roll(self):
        view = self.undo_reduction(8)
        self.assertEqual(self.values()[2], 37)
        self.assertIsNotNone(view)
        play.feed(3, 2, 7)
        self.arun(view.buttons.int_button.callback(play.it(ALICE, TABLE, message=Message())))
        self.assertEqual(self.q("SELECT bot_key FROM campaign_conditions WHERE removed_at IS NULL"), [("temporary",)])

    def test_restored_insanity_has_its_keeper_actions(self):
        buttons = self.undo_reduction(9).buttons
        note = self.reversal_note()
        for phrase in ("Question #", "roll INT", "Mythos", "bout or summary", "/keeper panel",
                       "/pulp table table:Insane talent"):
            self.assertIn(phrase, note)
        self.assertIsNotNone(buttons.mythos_button)
        self.assertTrue(buttons.bout_buttons)
        self.assertIsNotNone(buttons.talent_button)
        self.assertIsNone(buttons.belief_button)
        self.arun(buttons.mythos_button.callback(play.it(KEEPER, TABLE, message=Message())))
        self.assertEqual(self.inv().skills["cthulhu_mythos"], 5)

    def test_a_reduced_loss_withdraws_the_insanity_only_the_full_loss_brought(self):
        """SAN 45 (a fifth: 9); a loss of 10 sets Indefinitely insane; halved to 5 the day's total is 5, so it is
        withdrawn, said on the edited post, and the Mythos button goes with it."""
        (_, _, kw), posted, _ = self.enter(self.check(80), "10")
        view = kw["view"]
        self.assertEqual(self.q("SELECT bot_key FROM campaign_conditions WHERE removed_at IS NULL"), [("indefinite",)])
        press = play.it(ALICE, TABLE, message=posted)
        self.arun(view.reduce_button.callback(press))
        play.PulpDiscordTests.confirm(self, press.response.calls[0], ALICE, channel=TABLE)
        text = posted.edits[-1]["content"]
        self.assertIn("Sanity lost today 5", text)
        self.assertIn("Withdrawn from **Ada**: *Indefinitely insane*", text)
        self.assertEqual(self.q("SELECT bot_key FROM campaign_conditions WHERE removed_at IS NULL"), [])
        self.assertNotIn(view.sanity_buttons.mythos_button, view.children)
        self.assertIn(view.sanity_buttons.int_button, view.children)            # 5 left: Roll INT stays

    def test_an_earlier_days_insanity_stays_when_its_loss_is_reduced_the_next_day(self):
        """Day 1's loss of 10 sets Indefinitely insane; on day 2 it is halved: nothing is withdrawn and
        the post says the insanity is still marked, from day 1, for the Keeper to remove."""
        (_, _, kw), posted, _ = self.enter(self.check(80), "10")
        view = kw["view"]
        self.keeper_cmd("day", play.it(KEEPER, TABLE))
        press = play.it(ALICE, TABLE, message=posted)
        self.arun(view.reduce_button.callback(press))
        play.PulpDiscordTests.confirm(self, press.response.calls[0], ALICE, channel=TABLE)
        text = posted.edits[-1]["content"]
        self.assertNotIn("Withdrawn", text)
        self.assertIn("still marked *Indefinitely insane* (set on day 1)", text)
        self.assertEqual(self.q("SELECT bot_key FROM campaign_conditions WHERE removed_at IS NULL"), [("indefinite",)])


    def test_fx_y_a_loss_posts_buttons_die_with_their_loss(self):
        """The Keeper enters 4, reverts it and enters 6: the first post's Reduce refuses and spends
        nothing (the new loss has its own post). A loss of 2 while temporarily insane, reverted: its bout buttons refuse
        and roll nothing."""
        from cocbot.campaigns.service import CampaignService
        roll = self.check(80)
        (_, _, kw), _, _ = self.enter(roll, "4")
        event = self.q("SELECT MAX(event_id) FROM campaign_events WHERE kind='resource'")[0][0]
        with self.conn() as c:
            CampaignService(c).revert(KEEPER, self.cid, event)
        self.enter(roll, "6")
        press = play.it(ALICE, TABLE, message=Message())
        self.arun(kw["view"].reduce_button.callback(press))
        self.assertIn("This post's loss of 4 was reverted", play.text_of(press.response.calls[0]))
        self.assertEqual(self.values()[2:], (39, 50))
        call = self.adjust(san="-6")
        play.feed(3, 2, 7)                                       # INT 23 of 80: temporarily insane
        self.arun(call[2]["view"].buttons.int_button.callback(play.it(ALICE, TABLE, message=Message())))
        bouts = self.kadjust(san="-2")[2]["view"].buttons.bout_buttons
        event = self.q("SELECT MAX(event_id) FROM campaign_events WHERE kind='resource'")[0][0]
        with self.conn() as c:
            CampaignService(c).revert(KEEPER, self.cid, event)
        press = play.it(KEEPER, TABLE, message=Message())
        self.arun(bouts[0].callback(press))                      # no die is fed: none may be rolled
        self.assertIn("has been reverted", play.text_of(press.response.calls[0]))

    def test_fx_y_sanity_0_is_permanent_and_an_earlier_day_is_the_keepers(self):
        """SAN 8, a loss of 8 (a roll, to 0), halved (SAN 4, Permanent withdrawn), its give-back reverted:
        SAN 0 again, Permanent held and said. (A later loss to 0 before the halving now refuses it.) Day 1's loss of 10 halved, day 2 begun, the
        give-back reverted: nothing set, and the post says an earlier day is the Keeper's."""
        from cocbot.campaigns.service import CampaignService
        from apps.discord_bot.play.sanity.sanity_news import withdrawn_lines

        def revert_give_back():
            event = self.q("SELECT MAX(event_id) FROM campaign_events WHERE kind='resource' AND field='san'")[0][0]
            with self.conn() as c:
                svc = CampaignService(c)
                svc.revert(KEEPER, self.cid, event)
                return "\n".join(withdrawn_lines(svc.last_withdrawn, "en"))

        def halve(kw, posted):
            press = play.it(ALICE, TABLE, message=posted)
            self.arun(kw["view"].reduce_button.callback(press))
            play.PulpDiscordTests.confirm(self, press.response.calls[0], ALICE, channel=TABLE)

        self.put(san=8)
        (_, _, kw), posted, _ = self.enter(self.check(80), "8")
        halve(kw, posted)
        self.assertEqual(self.values()[2], 4)
        self.assertNotIn(("permanent",), self.q("SELECT bot_key FROM campaign_conditions WHERE removed_at IS NULL"))
        text = revert_give_back()
        self.assertEqual(self.values()[2], 0)
        self.assertIn("**Ada is permanently insane**", text)
        self.assertIn(("permanent",), self.q("SELECT bot_key FROM campaign_conditions WHERE removed_at IS NULL"))
        self.reader.execute("UPDATE campaign_conditions SET removed_at='2000-01-01T00:00:00.000000Z'")
        self.reader.commit()
        self.put(san=45)
        (_, _, kw), posted, _ = self.enter(self.check(80), "10")
        halve(kw, posted)                                        # 5 left: under 9, Indefinite withdrawn
        self.keeper_cmd("day", play.it(KEEPER, TABLE))
        text = revert_give_back()
        self.assertEqual(self.q("SELECT bot_key FROM campaign_conditions WHERE removed_at IS NULL"), [])
        self.assertIn("made on game day 1; today is day 2", text)
        self.assertNotIn("indefinitely insane", text)

    def test_old_posts_of_an_ended_campaign_change_nothing(self):
        # Masks ends and Ada joins another Keeper's campaign at the same table; the old loss's
        # Reduce and the old roll's Sanity loss button answer in words and charge nothing
        from cocbot.campaigns.lifecycle import end
        from cocbot.campaigns.service import CampaignService
        (_, _, kw), _, _ = self.enter(self.check(80), "0/1D10", 8)
        roll_view = self.check(80)
        with self.conn() as c:
            end(c, KEEPER, self.cid)
            svc = CampaignService(c)
            other = svc.create(CAROL, "Next", channel_id=TABLE, guild_id=play.GUILD).id
            svc.set_rules(CAROL, other, ruleset="pulp")
            svc.invite(CAROL, other, ALICE)
            svc.join(ALICE, other, self.ada_id)
        before = self.values()
        press = play.it(ALICE, TABLE, message=Message())
        self.arun(kw["view"].reduce_button.callback(press))
        self.assertIn("**Masks** has ended", play.text_of(press.response.calls[0]))
        self.assertIn("**Masks** has ended", play.text_of(self.press(roll_view, uid=CAROL).response.calls[0]))
        self.assertEqual(self.values(), before)


    def test_the_bout_question_comes_before_the_loss_and_one_horror_gets_one_bout(self):
        """Ada loses 6 and her INT succeeds (temporarily insane). Two presses at once on that horror's bout
        buttons, from two posts (each send yields, as Discord's does): one bout. Then a loss of 1D10 entered while
        that bout may run writes nothing and asks the Keeper privately; "Still" writes nothing; entered again, "Over"
        writes it (8) on one post with Reduce with Luck live."""
        import asyncio
        from apps.discord_bot.play.sanity.sanity_day_views import SanityButtons
        from tests.fakes import FakeResponse
        from tests.test_keeper_adjust import CAROL
        call = self.adjust(san="-6")
        play.feed(3, 2, 7)                                       # INT 23 of 80: temporarily insane for 7 hours
        i = play.it(ALICE, TABLE, message=Message())
        self.arun(call[2]["view"].buttons.int_button.callback(i))
        first = i.followup.calls[-1][1]["view"].buttons
        with request(ALICE, TABLE, None):
            second = SanityButtons(self.db, "en", self.cid, self.ada_id, "Ada", first.news, bouts=True,
                                   insanity_event=first.insanity_event, loss_event=first.loss_event)
        record = FakeResponse._record

        async def slow(response, kind, *a, **k):
            for _ in range(3):
                await asyncio.sleep(0)
            await record(response, kind, *a, **k)
        FakeResponse._record = slow
        k1, k2 = play.it(KEEPER, TABLE, message=Message()), play.it(CAROL, TABLE, message=Message())
        try:
            play.feed(*[2] * 20)

            async def both():
                await asyncio.gather(first.bout_buttons[0].callback(k1), second.bout_buttons[1].callback(k2))
            self.arun(both())
        finally:
            FakeResponse._record = record
        self.assertEqual(self.q("SELECT COUNT(*) FROM campaign_events WHERE kind='sanity_bout'"), [(1,)])
        self.assertIn("rolled already", play.text_of(k2.response.calls[0]))
        last, san = self.last_event(), self.values()[2]
        view = self.check(80)

        def ask():
            press = self.press(view)
            modal = press.response.calls[0][1][0]
            set_input(modal.loss, "0/1D10")
            submit = play.it(KEEPER, TABLE)
            self.arun(modal.on_submit(submit))
            (asked,) = submit.response.calls
            self.assertTrue(asked[2].get("ephemeral"))
            self.assertEqual((self.values()[2], self.events(last)), (san, []))      # nothing written yet
            return asked[2]["view"]
        still = play.it(KEEPER, TABLE)
        self.arun(ask().still_button.callback(still))
        self.assertIn("nothing was entered", still.followup.calls[0][0][0])
        self.assertEqual((self.values()[2], self.events(last)), (san, []))
        over = play.it(KEEPER, TABLE)
        play.feed(8)
        self.arun(ask().over_button.callback(over))
        self.assertEqual(self.values()[2], san - 8)
        (args, kw), = over.followup.calls
        self.assertIn(f"SAN {san} → {san - 8} of 99 (-8)", args[0])
        self.assertFalse(kw["view"].reduce_button.disabled)


if __name__ == "__main__":
    unittest.main()

