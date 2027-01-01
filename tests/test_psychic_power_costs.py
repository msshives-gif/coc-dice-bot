"""A psychic power's magic-point cost, paid from the check's "Pay the cost" button.

Ada (Pulp, in Masks at TABLE, Psychic Power, Divination 50): MP at most 9 (POW 45 / 5). By hand: Divination costs 1D6;
a 4 takes MP 9 to 5, once.
"""
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from types import SimpleNamespace

from tests import test_keeper_adjust as rs
from tests import test_pulp_discord_play as play
from tests.fakes import HAVE_DISCORD, set_input
from tests.test_roll_followups import Message
from tests.test_keeper_adjust import ALICE, KEEPER, TABLE
from engine.discord.controls import bare
from engine.errors import InvalidState
from cocbot.db import repo_investigators
from cocbot.campaigns.records import COLUMNS
from cocbot.characters.service import InvestigatorService


def psychic_campaigns(conn):
    ids = rs._campaigns(conn)
    ada = ids[0]
    with conn:
        conn.execute("INSERT INTO investigator_talents (investigator_id, talent_key, kind, source, note) "
                     "VALUES (?, 'psychic_power', 'pulp', 'award', 'divination')", (ada,))
    InvestigatorService(conn).set_skill(ALICE, ada, "Divination", 50)
    with conn:
        conn.execute(f"UPDATE coc_sheets SET {COLUMNS['mp']}=9 WHERE investigator_id=?", (ada,))
    return ids


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class PsychicPowerCostsTests(rs.KeeperAdjustBase):
    def setUp(self):
        super().setUp(seed=psychic_campaigns)

    def skill(self, name, value):
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, name, value)

    def check(self, subject, natural, channel=TABLE, declare=None):
        play.feed(natural % 10, natural // 10)
        i = play.it(ALICE, channel)
        self.arun(self.bot.tree.get_command("check").callback(i, subject, 0, None, True, False, declare))
        (call,) = i.response.calls
        self.last_call = call
        return call[2].get("view")

    def press(self, button, message=None, channel=TABLE):
        i = play.it(ALICE, channel, message=message or Message())
        self.arun(button.callback(i))
        return i

    def test_power_tick_before_and_after_payment(self):
        from cocbot.rolls import improvement
        from engine.discord import action_groups
        for paid in (False, True):
            card = self.check("Divination", 30)
            opened = play.it(ALICE, TABLE)
            self.arun(self.bot.tree.get_command("rolls").callback(opened, card.roll_id))
            detail = opened.response.calls[0][2]["view"]
            self.assertIn("after payment", card.tick_button.label)
            if paid:
                play.feed(1)
                self.press(detail.psychic_button)
                press = play.it(ALICE, TABLE, message=Message())
                press.client = self.bot
                self.arun(action_groups.press(press, bare(card.tick_button.custom_id)))
            else:
                self.press(detail.tick_button)
            self.assertEqual(self.q("SELECT roll_id FROM investigator_ticks"), [(card.roll_id,)])
            improvement.set_tick(self.reader, ALICE, self.ada_id, "Divination", False)

    def test_pending_push_has_one_question_and_keeps_its_deadline(self):
        failed = self.failed_cost()
        modal = self.press(failed.push_button).response.calls[0][1][0]
        set_input(modal.line, "Focus")
        for key in (89001, 89001, 89002):
            press = play.it(ALICE, TABLE, key)
            self.arun(modal.on_submit(press))
            if not "view" in press.response.calls[0][2]:
                self.assertIn("waiting", play.text_of(press.response.calls[0]))
            else:
                choice = press.response.calls[0][2]["view"]
        self.assertEqual(self.q("SELECT status FROM questions WHERE kind='psychic.hit' AND status='open'"), [("open",)])
        self.advance_clock()
        late = self.press(choice.resist)
        self.assertIn("30 minutes", play.text_of(late.response.calls[0]))
        self.assertEqual(self.q("SELECT natural FROM rolls"), [(30,), (60,)])
        self.assertFalse(self.q("SELECT 1 FROM hit_choices WHERE offer_id='89001'"))

    def test_keeper_sees_the_players_unsettled_cost_through_con(self):
        from cocbot.campaigns.waiting import keeper_waiting
        from engine.discord.report import file as report

        def waiting():
            return [q.roll_id for q in keeper_waiting(self.reader, self.cid, keeper=KEEPER)]

        self.put(mp=2)
        view = self.check("Divination", 30)
        self.assertEqual(waiting(), [view.roll_id])
        play.feed(6)
        con = self.press(view.psychic_button).response.calls[0][2]["view"].con_button
        self.advance_clock()
        self.assertEqual(waiting(), [view.roll_id])
        # The debt survives, but the roll no longer offers the payment in the player's report.
        body = report(self.reader, ALICE, play.GUILD, TABLE, None, "Payment").body
        self.assertNotIn(" psychic roll ", body)
        play.feed(0, 2)
        self.press(con)
        self.assertFalse(waiting())

    def advance_clock(self):
        clock = patch("cocbot.rolls.service.datetime")
        clock.start().now.return_value = datetime.now(timezone.utc) + timedelta(minutes=45)
        self.addCleanup(clock.stop)

    def test_expired_pay_explains_the_manual_charge_in_both_recovery_paths(self):
        from apps.discord_bot.recovery.question_recovery import recover
        from cocbot.campaigns.waiting import keeper_waiting
        view = self.check("Divination", 30)
        self.advance_clock()
        self.assertFalse(keeper_waiting(self.reader, self.cid, keeper=KEEPER))
        fresh, line = recover(self.db, ALICE, TABLE, "en", custom=bare(view.psychic_button.custom_id))
        self.assertIsNone(fresh)
        self.assertIn("/adjust", line)
        history = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("rolls").callback(history, view.roll_id))
        answer = history.response.calls[0]
        self.assertTrue(any("/adjust" in field.value for field in answer[2]["embed"].fields))
        self.assertFalse(any("Pay the cost" in b.label for b in getattr(answer[2].get("view"), "children", ())))

    def test_no_psychic_debt_or_manual_charge_for_a_dead_hero(self):
        from apps.discord_bot.recovery.question_recovery import recover
        from cocbot.campaigns.waiting import keeper_waiting
        view = self.check("Divination", 30)
        self.kadjust(hp="-25")
        self.assertNotIn("psychic", [q.kind for q in keeper_waiting(self.reader, self.cid, keeper=KEEPER)])
        self.advance_clock()
        _, line = recover(self.db, ALICE, TABLE, "en", custom=bare(view.psychic_button.custom_id))
        self.assertNotIn("/adjust", line or "")
        history = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("rolls").callback(history, view.roll_id))
        fields = history.response.calls[0][2]["embed"].fields
        self.assertFalse(any("/adjust" in field.value for field in fields))

    def test_only_successful_clairvoyance_warns_about_mythos_exposure(self):
        self.reader.execute("UPDATE investigator_talents SET note='clairvoyance' WHERE investigator_id=?",
                            (self.ada_id,))
        self.reader.commit()
        self.skill("Clairvoyance", 50)
        self.check("Clairvoyance", 70)
        self.assertNotIn("Sanity roll", play.text_of(self.last_call))
        self.check("Clairvoyance", 30)
        self.assertIn("Sanity roll", play.text_of(self.last_call))

    def test_old_pay_recovers_con_for_an_entered_cost(self):
        from apps.discord_bot.recovery.question_recovery import recover
        with self.reader as conn:
            conn.execute("UPDATE investigator_talents SET note='telekinesis' WHERE investigator_id=? "
                         "AND talent_key='psychic_power'", (self.ada_id,))
        self.skill("Telekinesis", 50)
        self.put(mp=2)
        pay = self.check("Telekinesis", 30).psychic_button
        custom = bare(pay.custom_id)
        modal = self.press(pay, Message(fail=True)).response.calls[0][1][0]
        set_input(modal.amount, "5")
        self.arun(modal.on_submit(play.it(ALICE, TABLE)))
        fresh, _ = recover(self.db, ALICE, TABLE, "en", custom=custom)
        self.assertIsNotNone(fresh)
        play.feed(0, 2)
        self.press(fresh.con_button)
        self.assertEqual(self.values()[:2], (21, 0))

    def test_a_failed_telekinesis_check_says_armour_is_not_pushed(self):
        """(Pulp Cthulhu p. 85): Telekinesis used as armour may not be pushed; the bot cannot tell the uses
        apart, so a failed, pushable check says so in one line and keeps Push; a success says nothing."""
        self.reader.execute("UPDATE investigator_talents SET note='telekinesis' WHERE investigator_id=? AND "
                            "talent_key='psychic_power'", (self.ada_id,))       # one talent, one named power
        self.reader.commit()
        self.skill("Telekinesis", 50)
        line = "Telekinesis is not pushed when it is used as armour against an attack, or as the combined Telekinesis"
        self.assertIsNotNone(self.check("Telekinesis", 70).push_button)
        failed = play.text_of(self.last_call)
        self.assertIn(line, failed)
        self.check("Telekinesis", 21)
        self.assertNotIn(line, play.text_of(self.last_call))

    def test_passing_con_cannot_rescue_a_failed_augmented_power(self):
        self.skill("Cthulhu Mythos", 10)
        play.PulpDiscordTests.give(self, "insane_skill_augmentation", "insane", "insanity")
        self.put(mp=2)
        view = self.check("Divination", 37, declare="insane_skill_augmentation:roll:")
        self.assertIn("The power did not work", self.last_call[2]["embed"].description)
        play.feed(6)
        cost = self.press(view.psychic_button).response.calls[0]
        self.assertIn("The power failed", play.text_of(cost))
        play.feed(0, 1)
        result = self.press(cost[2]["view"].con_button)
        self.assertIn("The power did not work", result.followup.calls[0][0][0])
        self.assertEqual(self.values()[:2], (20, 0))

    def test_pending_cost_uses_the_pushed_augmented_result(self):
        self.skill("Cthulhu Mythos", 10)
        play.PulpDiscordTests.give(self, "insane_skill_augmentation", "insane", "insanity")
        self.put(mp=2)
        view = self.check("Divination", 37, declare="insane_skill_augmentation:roll:")
        play.feed(6)
        con = self.press(view.psychic_button).response.calls[0][2]["view"].con_button
        modal = self.press(view.push_button).response.calls[0][1][0]
        set_input(modal.line, "Try again")
        play.feed(5, 0)
        self.arun(modal.on_submit(play.it(ALICE, TABLE)))
        play.feed(0, 1)
        self.assertIn("The power takes effect", self.press(con).followup.calls[0][0][0])

    def test_an_unnamed_power_keeps_the_skill_without_its_cost(self):
        self.reader.execute("UPDATE investigator_talents SET note=NULL WHERE investigator_id=?", (self.ada_id,))
        self.reader.commit()
        view = self.check("Divination", 30)
        text = play.text_of(self.last_call)
        self.assertIn("/pulp talents", text)
        self.assertNotIn("Pay the cost", text)
        self.assertIsNone(getattr(view, "psychic_button", None))
        self.assertEqual(self.q("SELECT target, effective_level FROM rolls"), [(50, "SUCCESS")])
        self.keeper_cmd("change", play.it(KEEPER, TABLE), "Ada", "Psychic Power", "Divination")
        play.feed(1, 1)
        i = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, "Psychometry", also="Divination"))
        self.assertIn("1D6 MP", i.response.calls[0][2]["view"].psychic_button.label)

    def test_pay_the_cost_lowers_magic_points_once(self):
        view = self.check("Divination", 30)
        self.assertIn("1D6", view.psychic_button.label)
        play.feed(4)
        msg = Message()
        call = self.press(view.psychic_button, msg).response.calls[0]
        self.assertFalse(call[2].get("ephemeral"))
        self.assertIn("MP 9 → 5", play.text_of(call))
        self.assertEqual(self.values()[1], 5)
        self.assertIsNone(getattr(msg.edits[-1]["view"], "psychic_button", None))     # the button is gone
        again = self.press(view.psychic_button).response.calls[0]    # the old button: the stored payment only
        self.assertIn("paid already", play.text_of(again))
        self.assertEqual(self.values()[1], 5)

    # (p. 83): a cost above the magic points left. By hand: Divination 1D6 rolls 6 with MP 2: nothing is
    # taken until CON (55) is rolled; a 10 passes: MP 2 -> 0 and the other 4 off HP 24 -> 20, both in the history
    # under the roller; a 90 fails: MP 2 -> 0, HP kept, Ada marked Unconscious.
    def short_cost_then_con(self, con_natural):
        from apps.discord_bot.play.rolls.psychic_costs import PsychicConView
        self.put(mp=2, hp=24)
        view = self.check("Divination", 30)
        play.feed(6)
        pay = self.press(view.psychic_button)
        con_view = pay.response.calls[0][2]["view"]
        self.assertIsInstance(con_view, PsychicConView)
        self.assertEqual(self.values()[:2], (24, 2))             # nothing taken yet
        play.feed(con_natural % 10, con_natural // 10)
        press = self.press(con_view.con_button)
        (posted,) = press.followup.calls
        return posted

    def test_death_closes_all_pending_costs_even_after_the_mark_is_removed(self):
        from cocbot.campaigns.service import CampaignService
        self.put(mp=2)
        power = self.check("Divination", 30)
        play.feed(6)
        con = self.press(power.psychic_button).response.calls[0][2]["view"].con_button
        other = self.check("Divination", 25)
        play.feed(5)
        self.press(other.psychic_button)
        pending = "SELECT roll_id FROM questions WHERE kind='psychic' AND status='open' ORDER BY roll_id"
        self.assertEqual(self.q(pending), [(power.roll_id,), (other.roll_id,)])
        self.kadjust(hp="-25")
        self.assertFalse(self.q(pending))
        svc = CampaignService(self.reader)
        svc.revert(KEEPER, self.cid, self.last_event())
        self.press(con)
        detail = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("rolls").callback(detail, power.roll_id))
        reply = detail.response.calls[0][2]
        self.assertTrue(any("closed" in f.value and "Dead" in f.value for f in reply["embed"].fields))
        self.assertFalse(any("Roll CON" in (b.label or "") for b in getattr(reply.get("view"), "children", ())))
        self.assertEqual(self.values()[1], 2)
        self.assertFalse(self.q("SELECT 1 FROM rolls WHERE subject_key='CON'"))

    def test_the_rolled_cost_survives_a_change_in_magic_points(self):
        def pending():
            self.put(mp=2)
            view = self.check("Divination", 30)
            play.feed(6)
            return self.press(view.psychic_button).response.calls[0][2]["view"].con_button

        con = pending()
        self.kadjust(mp="+5")
        self.assertIn("No CON roll", play.text_of(self.press(con).response.calls[0]))
        self.assertEqual(self.values()[:2], (24, 1))
        con = pending()
        self.kadjust(mp="-2")
        play.feed(0, 1)
        self.press(con)
        self.assertEqual(self.values()[:2], (18, 0))

    def test_hp_paid_for_mp_starts_treatment_until_reverted(self):
        from cocbot.campaigns.service import CampaignService
        from cocbot.campaigns.wounds import treatment_day
        self.kadjust(hp="-4")
        self.keeper_cmd("day", play.it(KEEPER, TABLE))

        def check_payment():
            treatment_day(self.reader, self.cid, self.ada_id, "first_aid")
            injury = self.q("SELECT MAX(event_id) FROM campaign_events WHERE kind='resource' AND field='hp'")[0][0]
            CampaignService(self.reader).revert(KEEPER, self.cid, injury)
            with self.assertRaises(InvalidState):
                treatment_day(self.reader, self.cid, self.ada_id, "first_aid")

        self.short_cost_then_con(10)
        check_payment()
        self.press(self.adjust(mp="-3")[2]["view"].pay)
        check_payment()

    def test_deleted_hero_keeps_the_unpaid_cost_in_roll_detail(self):
        from cocbot.campaigns.service import CampaignService
        from cocbot.pulp import psychic
        self.put(mp=2)
        view = self.check("Divination", 30)
        play.feed(6)
        self.press(view.psychic_button)
        with self.conn() as c, c:
            CampaignService(c).leave(ALICE, self.cid)
            archived = InvestigatorService(c).archive(ALICE, self.ada_id)
            self.assertTrue(archived.is_archived)
            held = psychic.stored(c, view.roll_id)
            self.assertTrue(held.pending)
            self.assertEqual((held.cost, held.spent), (6, 0))
            repo_investigators.delete(c, self.ada_id, ALICE)  # Simulate a deletion by a pre-022 release.
        i = play.it(ALICE)
        self.arun(self.bot.tree.get_command("rolls").callback(i, view.roll_id))
        fields = i.response.calls[0][2]["embed"].fields
        self.assertIn("🔮 Cost 6 magic points. Unpaid.", [f.value for f in fields])

    def test_con_success_splits_the_cost_between_mp_and_hp(self):
        (text,), _ = self.short_cost_then_con(10)
        self.assertIn("HP 24 → 20 of 24 (-4), MP 2 → 0 of 9 (-2)", text)
        self.assertEqual(self.values()[:2], (20, 0))
        changes = self.q("SELECT field, old_value, new_value FROM campaign_events WHERE kind='resource' "
                         "AND campaign_id=? ORDER BY event_id", self.cid)
        self.assertEqual([tuple(map(str, c)) for c in changes], [("hp", "24", "20"), ("mp", "2", "0")])

    def test_con_failure_marks_unconscious_and_keeps_hp(self):
        (text,), kw = self.short_cost_then_con(90)
        self.assertIn("Stay conscious (Luck)", [b.label for b in kw["view"].children])
        self.assertIn("falls unconscious and the power does not work. No hit points lost.", text)
        self.assertEqual(self.values()[:2], (24, 0))
        self.assertEqual(self.q("SELECT state_key FROM campaign_conditions WHERE removed_at IS NULL"),
                         [("unconscious_con",)])

    def _resist_after_change(self, push, channel=TABLE):
        from cocbot.campaigns.service import CampaignService
        from cocbot.pulp.service import PulpService
        PulpService(self.reader).add_talent(ALICE, self.ada_id, "insane_constitution", "insane", "insanity")
        self.put(mp=2, hp=24, luck=50)
        if channel == rs.LOUNGE:
            CampaignService(self.reader).leave(ALICE, self.cid)

        def press(button):
            return self.press(button, channel=channel)

        power = self.check("Divination", 30, channel)
        play.feed(6)
        bill = press(power.psychic_button).response.calls[0][2]["view"]
        initial = press(bill.con_button).response.calls[0][2]["view"]
        play.feed(0, 6)
        failed = press(initial.take).response.calls[0][2]["view"]
        if push:
            modal = press(failed.push_button).response.calls[0][1][0]
            set_input(modal.line, "Try again")
            change = play.it(ALICE, channel)
            self.arun(modal.on_submit(change))
            play.feed(0, 2, 5, 1)
        else:
            menu = press(failed.luck_button).response.calls[0][2]["view"]
            change = play.it(ALICE, channel, message=SimpleNamespace(id=404, flags=SimpleNamespace(ephemeral=True)))
            from tests.fakes import checked_edit
            edits = []
            change.edit_original_response = checked_edit(edits)
            self.arun(menu.option_buttons[0].callback(change))
            play.feed(5, 1)
        choice = change.response.calls[0][2]["view"] if push else change.followup.calls[0][1]["view"]
        reply = self.press(choice.resist, SimpleNamespace(id=405, flags=SimpleNamespace(ephemeral=True)), channel)
        if not push:
            self.assertEqual(len(edits), 1)
            self.assertIn("Spent 5 Luck", edits[0]["content"])
            self.assertIsNone(reply.response.calls[0][2]["view"])
            self.assertEqual(play.text_of(reply.response.calls[0]), "Choice recorded.")
            self.assertEqual(edits[0]["content"].count("15/55"), 1)
            self.assertNotIn("15/55", str(reply.followup.calls))
        elif channel == rs.LOUNGE:
            self.assertNotIn("15/55", play.text_of(reply.response.calls[0]))
            self.assertTrue(any("15/55" in str(args) and kw.get("ephemeral") for args, kw in reply.followup.calls))
        else:
            self.assertIn("15/55", play.text_of(reply.response.calls[0]))
        self.assertEqual(self.values()[:2], (22, 0))
        self.assertEqual(self.values()[3], 50 if push else 45)
        self.assertEqual(self.q("SELECT natural FROM rolls ORDER BY roll_id"),
                         [(30,), (60,), (20,), (15,)] if push else [(30,), (60,), (15,)])
        self.assertFalse(self.q("SELECT 1 FROM campaign_conditions WHERE removed_at IS NULL"))

    def failed_cost(self):
        from cocbot.pulp.service import PulpService
        PulpService(self.reader).add_talent(ALICE, self.ada_id, "insane_constitution", "insane", "insanity")
        self.put(mp=2, hp=24, luck=50)
        power = self.check("Divination", 30)
        play.feed(6)
        bill = self.press(power.psychic_button).response.calls[0][2]["view"]
        initial = self.press(bill.con_button).response.calls[0][2]["view"]
        play.feed(0, 6)
        failed = self.press(initial.take).response.calls[0][2]["view"]
        return failed

    def test_luck_resist_redraws_the_initiating_copy(self):
        from tests.fakes import checked_edit
        from engine.discord import roll_address
        failed = self.failed_cost()
        original = Message()
        original.id = 310
        roll_address.remember(self.db, TABLE, failed.roll_id, original)
        copy = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("rolls").callback(copy, failed.roll_id))
        private = SimpleNamespace(id=311, flags=SimpleNamespace(ephemeral=True))
        open_menu = self.press(copy.response.calls[0][2]["view"].luck_button, private)
        buy = play.it(ALICE, TABLE, message=private)
        edits = []
        buy.edit_original_response = checked_edit(edits)
        self.arun(open_menu.response.calls[0][2]["view"].option_buttons[0].callback(buy))
        self.assertEqual(buy.response.calls[0][0], "defer")
        choice = buy.followup.calls[0][1]["view"]
        answer = play.it(ALICE, TABLE, message=SimpleNamespace(id=312, flags=SimpleNamespace(ephemeral=True)))
        answer.channel = SimpleNamespace(id=TABLE, get_partial_message={310: original}.__getitem__)
        play.feed(5, 1)
        self.arun(choice.resist.callback(answer))
        self.assertEqual(self.values()[:2], (22, 0))
        self.assertEqual(self.values()[3], 45)
        self.assertIsNone(answer.response.calls[0][2]["view"])
        self.assertIsNone(answer.response.calls[0][2]["embed"])
        for updates in (original.edits, edits):
            self.assertEqual(len(updates), 1)
            self.assertIn("60 → **55**", updates[0]["embed"].description)

    def test_luck_redraws_share_one_cost(self):
        from engine.discord import roll_address
        from apps.discord_bot.recovery.question_recovery import recover
        for public in (True, False):
            card = self.check("Divination", 55)
            n = card.roll_id
            original = Message()
            original.id = 770 + n
            roll_address.remember(self.db, TABLE, n, original)
            copy = play.it(ALICE, TABLE)
            self.arun(self.bot.tree.get_command("rolls").callback(copy, n))
            message = SimpleNamespace(id=780 + n, flags=SimpleNamespace(ephemeral=True))
            menu = self.press(copy.response.calls[0][2]["view"].luck_button, message).response.calls[0][2]["view"]
            buy = play.it(ALICE, TABLE, message=message)
            buy.channel = SimpleNamespace(id=TABLE, get_partial_message={original.id: original}.__getitem__)
            self.arun(menu.option_buttons[0].callback(buy))
            shown = buy.response.calls[0][2]["view"].psychic_button
            posted = original.edits[0]["view"].psychic_button
            self.assertEqual(shown.question.question_id, posted.question.question_id)
            sql = "SELECT status FROM questions WHERE kind='psychic.pay' AND roll_id=? AND status<>'stale'"
            self.assertEqual(self.q(sql, n), [("open",)])
            recovered, _ = recover(self.db, ALICE, TABLE, "en", roll=n)
            play.feed(2)
            self.press(posted if public else recovered.psychic_button, original if public else message)
            self.assertEqual(self.q(sql, n), [("answered",)])
        self.assertEqual(self.values()[1], 5)

    def pending_resist(self):
        from tests.test_roll_discord import readable
        failed = self.failed_cost()
        first = Message()
        first.id = 465
        modal = self.press(failed.push_button, first).response.calls[0][1][0]
        set_input(modal.line, "Focus")
        submission = play.it(ALICE, TABLE, 89001, first)
        self.arun(modal.on_submit(submission))
        choice = submission.response.calls[0][2]["view"]
        it = play.it(ALICE, TABLE, 89002, SimpleNamespace(id=477, flags=SimpleNamespace(ephemeral=True)))
        it.client = self.bot
        it.channel = readable(SimpleNamespace(id=TABLE, get_partial_message={465: first}.__getitem__))
        play.feed(0, 2, 5, 1)
        return choice, it

    def test_omit_resist(self):
        from cocbot.rolls import offers
        choice, it = self.pending_resist()
        original = offers.settle
        before = self.values()

        def omit(*args):
            return original(*args[:-1], lambda incoming: incoming)

        with patch.object(offers, "settle", omit):
            self.arun(choice.resist.callback(it))
        self.assertEqual(self.values(), before)
        self.assertEqual(self.q("SELECT natural FROM rolls ORDER BY roll_id"), [(30,), (60,)])
        self.assertFalse(self.q("SELECT request FROM receipts WHERE request='89001'"))
        self.assertFalse(self.q("SELECT 1 FROM hit_choices WHERE offer_id='89001'"))
        self.assertEqual(self.q("SELECT answer FROM questions WHERE kind='psychic.hit' AND status='open'"), [(None,)])
        self.assertIn("Nothing changed", play.text_of(it.response.calls[0]))

    def test_sheet_twice(self):
        from engine.storage.requests import request
        from apps.discord_bot import coc_commands
        from tests.test_roll_discord import readable
        choice, it = self.pending_resist()
        posts, sent = [], []
        channel = readable(it.channel, posts)
        bot = SimpleNamespace(db_path=self.db, get_channel=lambda _: channel, user=channel.guild.me)

        async def accepted(**kwargs):
            self.assertIn("HP 24", kwargs["embed"].description)
            posts.append(SimpleNamespace(id=480, content=kwargs["content"], author=bot.user,
                                         interaction_metadata=SimpleNamespace(id=it.id), channel=channel))
            raise SystemExit()

        async def send(*args, **kwargs):
            sent.append(args[0] if args else kwargs["content"])
            return SimpleNamespace(id=500+len(sent), channel=channel)

        channel.send, it.response.send_message = send, accepted
        with request(ALICE, TABLE, None, it.id, self.db), self.assertRaises(SystemExit):
            self.arun(choice.resist.callback(it))
        self.arun(coc_commands.sweep(bot))
        self.arun(coc_commands.sweep(bot))
        self.assertEqual(len(sent), 2, sent)
        self.assertIn("push succeeded", sent[0])
        self.assertIn("made CON", sent[1])
        self.assertEqual(self.values()[0], 22)
        self.assertFalse(self.q("SELECT 1 FROM sheet_outbox WHERE interaction_id='89002' AND delivery='pending'"))

    def resist_repeat(self, dead):
        import discord
        from apps.discord_bot.play.rolls import push_delivery
        from apps.discord_bot.recovery import dead_buttons
        choice, it = self.pending_resist()
        normal = it.response.send_message

        async def refused(*args, **kwargs):
            if kwargs.get("content", "").startswith("💪"):
                raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Cannot post")
            return await normal(*args, **kwargs)

        it.response.send_message = refused
        self.arun(choice.resist.callback(it))
        self.assertTrue(push_delivery.pending(self.db))
        retry = play.it(ALICE, TABLE, 89003, it.message)
        retry.client, retry.channel = self.bot, it.channel
        retry.message.created_at, retry.message.embeds = discord.utils.utcnow(), []
        retry.type = discord.InteractionType.component
        retry.data = dict(component_type=2, custom_id=bare(choice.resist.custom_id))
        self.arun(dead_buttons.answer(self.bot, retry) if dead else choice.resist.callback(retry))
        self.assertFalse(push_delivery.pending(self.db))
        self.assertEqual(retry.response.calls[0][0], "defer")
        self.assertIn("pushes roll #2", retry.followup.calls[0][1]["content"])
        self.assertIn("roll #3", retry.followup.calls[1][0][0])
        self.assertTrue(retry.followup.calls[1][1]["ephemeral"])
        self.assertEqual(self.q("SELECT natural FROM rolls ORDER BY roll_id"), [(30,), (60,), (20,), (15,)])
        self.assertEqual(self.values()[0], 22)

    def test_resist_repeat_live(self):
        self.resist_repeat(False)

    def test_resist_repeat_dead(self):
        self.resist_repeat(True)

    def test_private_push_restarts_between_each_followup(self):
        from apps.discord_bot.play.rolls import push_delivery
        from engine.table import receipts
        from tests.fakes import checked_edit
        failed = self.failed_cost()
        original = Message()
        original.id = 443
        from engine.discord import roll_address
        roll_address.remember(self.db, TABLE, failed.roll_id, original)
        copy = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("rolls").callback(copy, failed.roll_id))
        message = SimpleNamespace(id=444, flags=SimpleNamespace(ephemeral=True), embeds=[1])
        modal = self.press(copy.response.calls[0][2]["view"].push_button, message).response.calls[0][1][0]
        set_input(modal.line, "Stay awake")
        origin = play.it(ALICE, TABLE, 89100, message)
        edits = []
        origin.edit_original_response = checked_edit(edits)
        self.arun(modal.on_submit(origin))
        choice = origin.followup.calls[0][1]["view"]
        answer = play.it(ALICE, TABLE, 89101, SimpleNamespace(id=445, flags=SimpleNamespace(ephemeral=True)))
        answer.channel = SimpleNamespace(id=TABLE, get_partial_message={443: original}.__getitem__)
        from tests.test_roll_discord import readable
        readable(answer.channel)
        play.feed(0, 2, 5, 1)
        real = push_delivery.notice
        for stop in ("undo", "payment"):
            def interrupt(path, child, lang, key, data):
                if key == stop:
                    raise SystemExit()
                return real(path, child, lang, key, data)
            with patch.object(push_delivery, "notice", interrupt), self.assertRaises(SystemExit):
                if stop == "undo":
                    self.arun(choice.resist.callback(answer))
                else:
                    self.arun(push_delivery.resume(self.db, answer, failed.roll_id))
            self.assertEqual(next(iter(receipts.delivery(self.reader, "89100")["steps"])), stop)
        self.arun(push_delivery.resume(self.db, answer, failed.roll_id))
        self.assertIsNone(receipts.delivery(self.reader, "89100"))
        self.assertEqual(len(original.edits), 1)
        self.assertEqual(len(edits), 1)
        self.assertIn("second attempt is roll #3", edits[0]["embed"].description)
        roll, pushed, made = answer.followup.calls
        self.assertIn("15/55", play.text_of(("followup", *roll)))
        self.assertIn("push succeeded", pushed[0][0])
        self.assertIn("made CON", made[0][0])
        self.assertIn("roll #3", play.text_of(self.press(choice.resist).response.calls[0]))
        self.assertEqual(self.q("SELECT natural FROM rolls ORDER BY roll_id"), [(30,), (60,), (20,), (15,)])

    def test_resist_after_cost_luck(self):
        self._resist_after_change(False)

    def test_resist_after_cost_push(self):
        self._resist_after_change(True)

    def test_resist_after_personal_cost_luck(self):
        self._resist_after_change(False, rs.LOUNGE)

    def test_resist_after_personal_cost_push(self):
        self._resist_after_change(True, rs.LOUNGE)

    def test_lethal_cost_after_luck_closes_the_other_pending_question(self):
        from apps.discord_bot.recovery.question_recovery import recover
        from cocbot.pulp import psychic
        with self.reader as c:
            c.execute("UPDATE investigator_talents SET note='telekinesis' WHERE investigator_id=? "
                      "AND talent_key='psychic_power'", (self.ada_id,))
        self.skill("Telekinesis", 50)
        self.put(mp=2, hp=24, luck=50)

        def pending():
            power = self.check("Telekinesis", 30)
            modal = self.press(power.psychic_button).response.calls[0][1][0]
            set_input(modal.amount, "30")
            self.arun(modal.on_submit(play.it(ALICE, TABLE)))
            return power

        first, second = pending(), pending()
        con, _ = recover(self.db, ALICE, TABLE, "en", custom=bare(second.psychic_button.custom_id))
        play.feed(0, 6)
        failed = self.press(con.con_button).response.calls[0][2]["view"]
        menu = self.press(failed.luck_button).response.calls[0][2]["view"]
        self.assertEqual(psychic.stored(self.reader, first.roll_id).con, psychic.PENDING)
        self.press(menu.option_buttons[0])
        self.assertEqual(psychic.stored(self.reader, first.roll_id).con, psychic.CLOSED)
        self.assertEqual(self.q("SELECT kind, status FROM questions WHERE roll_id=? AND "
                                "kind IN ('psychic','psychic.pay') ORDER BY kind", first.roll_id),
                         [("psychic", "stale"), ("psychic.pay", "stale")])

    def test_luck_on_the_cost_con_roll_settles_it_as_a_success(self):
        """(p. 83): the cost's CON roll fails (60 against 55): Unconscious, HP kept; Push offered; 5 Luck makes
        it 55, a success: Unconscious goes, the other 4 come off HP 24 -> 20 and the payment says passed.
        All of it is written with the spend, even when the confirmation's Discord edit fails; Luck pressed again
        says what was spent."""
        from cocbot.pulp.psychic import PASSED, stored
        self.put(mp=2, hp=24, luck=50)
        view = self.check("Divination", 30)
        play.feed(6)
        con_view = self.press(view.psychic_button).response.calls[0][2]["view"]
        play.feed(0, 6)
        roll_view = self.press(con_view.con_button).response.calls[0][2]["view"]
        self.assertIsNotNone(getattr(roll_view, "push_button", None))
        self.assertEqual(self.q("SELECT state_key FROM campaign_conditions WHERE removed_at IS NULL"), [("unconscious_con",)])
        opened = self.press(roll_view.luck_button)
        spend = play.it(ALICE, TABLE, message=SimpleNamespace(flags=SimpleNamespace(ephemeral=True)))

        async def gone(**kw):           # the confirmation's edit fails (Unknown Interaction)
            import discord
            raise discord.NotFound(SimpleNamespace(status=404, reason="Not Found"), "Unknown Interaction")
        spend.response.edit_message = gone
        self.arun(opened.response.calls[0][2]["view"].option_buttons[0].callback(spend))
        self.assertEqual((self.values()[:2], self.q("SELECT state_key FROM campaign_conditions WHERE removed_at IS NULL")),
                         ((20, 0), []))
        with self.conn() as c:
            self.assertEqual(stored(c, 1).con, PASSED)
        again = self.press(roll_view.luck_button)
        self.assertIn("Luck was already spent on roll #2", play.text_of(again.response.calls[0]))

    def test_fx_y_a_push_while_suspended_and_without_the_talent(self):
        """Amnesia after a failed Divination: its push is refused as a first roll is, nothing rolled.
        Without Psychic Power, the pushed roll writes the Keeper's history line as the first one did."""
        from cocbot.pulp import amnesia as A
        view = self.check("Divination", 80)
        with self.conn() as c:
            A.set_from_bout(c, KEEPER, self.cid, self.ada_id, 5)
        press = self.press(view.push_button)
        self.assertIn("suspended by Amnesia", play.text_of(press.response.calls[0]))
        self.reader.execute("DELETE FROM investigator_talents WHERE investigator_id=?", (self.ada_id,))
        self.reader.commit()
        view = self.check("Divination", 80)
        modal = self.press(view.push_button).response.calls[0][1][0]
        set_input(modal.line, "I try harder")
        play.feed(0, 9)
        self.arun(modal.on_submit(play.it(ALICE, TABLE)))
        rolls = self.q("SELECT ref_id FROM campaign_events WHERE kind='pulp_psychic_untalented' ORDER BY event_id")
        self.assertEqual(rolls, [(2,), (3,)])


if __name__ == "__main__":
    unittest.main()
