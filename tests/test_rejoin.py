"""A return to the same campaign: the warning, and each prompt a Keeper can ask again, played with and without the
departure through the real campaign and play callbacks."""
import re
from unittest import mock

from apps.discord_bot.recovery.question_recovery import recover
from cocbot.campaigns import questions, sanity_day
from cocbot.campaigns.waiting import keeper_waiting
from cocbot.campaigns.service import CampaignService
from cocbot.pulp.states_std import healing
from engine.discord.controls import bare
from engine.errors import InvalidState
from tests import test_pulp_discord_play as play
from tests.fakes import set_input
from tests.test_keeper_adjust import ALICE, BOB, KEEPER, LAMP_CH, TABLE, KeeperAdjustBase
from tests.test_roll_followups import Message
from tests import test_standard_wound_states as wound_states

SANITY_CONTROLS = {"day", "running", "natural", "mythos", "talent", "san.bout", "san.add", "recovery", "belief"}


class Returns(KeeperAdjustBase):
    dying_patient_and_healer = wound_states.StandardWoundStatesTests.dying_patient_and_healer
    hit = wound_states.StandardWoundStatesTests.hit

    def setUp(self):
        super().setUp()
        self.svc = CampaignService(self.reader)
        self.put(hp=24, san=45, luck=50)
        self.put(iid=self.bob_id, hp=12)

    def join(self, *args, **options):
        """A return whose warning was read without a fault: the join would hide one."""
        with self.assertNoLogs("cocbot.campaigns.roster", "ERROR"):
            return self.join_anyway(*args, **options)

    def join_anyway(self, user=ALICE, channel=TABLE, *, remove=False, leave=True):
        cid = self.lamp if channel == LAMP_CH else self.cid
        if remove:
            self.svc.remove_player(KEEPER, cid, user)
        elif leave:
            self.svc.leave(user, cid)
        self.svc.invite(KEEPER, cid, user)
        it = play.it(user, channel)
        it.client = self.bot
        name = {ALICE: "Ada", BOB: "Bob", wound_states.CY: "Cy"}[user]
        self.arun(self.campaign_cog.join.callback(self.campaign_cog, it, name))
        args, kw = it.followup.calls[0]
        self.controls = list(getattr(kw.get("view"), "children", ()))
        return args[0], {b.question.question_data["action"]: b for b in self.controls}

    def click(self, button, user=KEEPER, channel=TABLE, dice=()):
        it = play.it(user, channel, message=Message())
        play.feed(*dice)
        self.arun(button.callback(it))
        return it

    def apply(self, button, channel=TABLE):
        """Press a control as rebuilt after a restart; a second press is refused."""
        async def restart():
            return recover(self.db, KEEPER, channel, "en", custom=bare(button.custom_id))
        view, why = self.arun(restart())
        self.assertIsNotNone(view, why)
        it = self.click(view.children[0], channel=channel)
        result = it.response.calls[0]
        self.assertNotIn("⚠", play.text_of(result))
        self.assertIn("already", play.text_of(self.click(button, channel=channel).response.calls[0]))
        return result

    def temporary(self):
        """Ada loses 5 and is temporarily insane for 4 hours: the INT result's post."""
        loss = self.kadjust(san="-5")[2]["view"]
        return self.click(loss.buttons.int_button, ALICE, dice=(0, 3, 4)).followup.calls[0][1]["view"]

    def change(self, what, value):
        return self.keeper_cmd("change", play.it(KEEPER, TABLE), "Ada", what, value)

    @staticmethod
    def line(text, part):
        return next((row for row in text.split("\n") if part in row), None)

    @staticmethod
    def find(view, text):
        return next(b for b in view.children if text in (b.label or ""))

    def state(self, iid, cid, since):
        """What a press leaves: values, marks, the Keeper's waiting list and History since the prompt."""
        marks = sorted((m.state_key or "", m.bot_key or "", m.label) for m in self.svc.conditions(cid, iid))
        waiting = sorted(q.kind for q in keeper_waiting(self.reader, cid, keeper=KEEPER))
        # Ids differ between the two stories: a condition's number, the rolls a judgement lists.
        history = [tuple(re.sub(r"^\[[\d, ]*\]$", "[ids]", v) if isinstance(v, str) else v for v in row)
                   for row in self.q("SELECT kind, field, old_value, new_value, reason FROM campaign_events "
                                     "WHERE event_id>? AND kind NOT IN ('condition_add','condition_remove') "
                                     "ORDER BY event_id", since)]
        labels = self.q("SELECT kind, CASE kind WHEN 'condition_add' THEN new_value ELSE old_value END "
                        "FROM campaign_events WHERE event_id>? AND kind IN ('condition_add','condition_remove') "
                        "ORDER BY event_id", since)
        return self.values(iid), marks, waiting, history, labels

    def compare(self, story, action, press, *, user=ALICE, channel=TABLE):
        """The same story uninterrupted and with a departure and an Apply: the same buttons, and the same values,
        marks, waiting list, History and reply after the prompt is answered."""
        iid, cid = (self.bob_id, self.lamp) if channel == LAMP_CH else (self.ada_id, self.cid)
        seen = []
        for depart in (False, True):
            if depart:
                self.tearDown()
                self.setUp()
            view, labels = story()
            text = None
            if depart:
                warning, buttons = self.join(user, channel)
                self.assertIn("Not carried over when", warning)
                self.assertFalse(SANITY_CONTROLS & set(buttons))
                reply = self.apply(buttons[action], channel)
                text, view = play.text_of(reply), reply[2]["view"]
                self.assertIn("Asked again", text)
            since = self.last_event()
            reply = press(view)
            texts = ([play.text_of(c) for c in reply.response.calls]
                     + [play.text_of(("followup", *c)) for c in reply.followup.calls])
            seen.append(([b.label for b in view.children if b.label in labels],
                         sorted(line for t in texts for line in t.split("\n")),
                         self.state(iid, cid, since)))
        self.maxDiff = None
        for name, a, b in zip(("buttons", "replies", "outcome"), seen[0], seen[1]):
            self.assertEqual(a, b, name)
        return text

    # --- each control that remains, with and without the departure ---------------------------------------------
    def test_dying_roll(self):
        def story():
            self.kadjust(hp="-12")
            view = self.kadjust(hp="-12")[2]["view"]
            return view, ["Roll CON (dying)", "Avoid death (all Luck)"]
        text = self.compare(story, "dying", lambda v: self.click(self.find(v, "dying"), ALICE, dice=(0, 9)))
        self.assertIn("each round after that", text)

    def test_avoid_death(self):
        def story():
            return self.kadjust(hp="-24")[2]["view"], ["Avoid death (all Luck)"]

        def press(view):
            ask = self.click(self.find(view, "Avoid death"), ALICE)
            return self.click(ask.response.calls[0][2]["view"].confirm_button, ALICE, dice=(3,))
        self.compare(story, "avoid", press)

    def test_stay_conscious(self):
        def story():
            hit = self.kadjust(hp="-13")[2]["view"]
            failed = self.click(hit.con_button, ALICE, dice=(5, 9)).followup.calls[0][1]["view"]
            return failed, ["Stay conscious (Luck)"]

        def press(view):
            ask = self.click(self.find(view, "Stay conscious"), ALICE)
            return self.click(ask.response.calls[0][2]["view"].confirm_button, ALICE)
        self.compare(story, "conscious", press)

    def test_wake(self):
        def story():
            hit = self.kadjust(hp="-13")[2]["view"]
            self.click(hit.con_button, ALICE, dice=(5, 9))
            rest = self.keeper_cmd("rest", play.it(KEEPER, TABLE))
            view = rest[2]["view"] if isinstance(rest, tuple) else None
            return view, [b.label for b in view.children if "Wakes up" in (b.label or "")]
        self.compare(story, "wake", lambda v: self.click(self.find(v, "Wakes up")))

    def test_major_wound_con(self):
        def story():
            return self.kadjust("Bob", channel=LAMP_CH, hp="-7")[2]["view"], ["Roll CON"]
        text = self.compare(story, "major", lambda v: self.click(self.find(v, "Roll CON"), BOB, LAMP_CH, (0, 9)),
                            user=BOB, channel=LAMP_CH)
        self.assertIn("still owes the Major Wound", text)

    def test_hourly_con(self):
        def story():
            self.kadjust("Bob", channel=LAMP_CH, hp="-12")
            with healing("first_aid"):
                view = self.kadjust("Bob", channel=LAMP_CH, hp="+1")[2]["view"]
            return view, ["Roll CON (hourly)"]
        self.compare(story, "hourly", lambda v: self.click(self.find(v, "hourly"), BOB, LAMP_CH, (0, 9)),
                     user=BOB, channel=LAMP_CH)

    def test_weekly_recovery_two_posts(self):
        def story():
            self.kadjust("Bob", channel=LAMP_CH, hp="-6")
            first = self.keeper_cmd("recovery", play.it(KEEPER, LAMP_CH))[2]["view"]
            return first, ["Roll recovery: Bob"]

        def press(view):
            menu = self.click(self.find(view, "Bob"), BOB, LAMP_CH).response.calls[0][2]["view"]
            menu.select._values = ["none"]
            return self.click(menu.select, BOB, LAMP_CH, (0, 1, 2, 3))
        self.compare(story, "week", press, user=BOB, channel=LAMP_CH)

    def test_two_weekly_posts_each_ask_again(self):
        self.kadjust("Bob", channel=LAMP_CH, hp="-6")
        self.keeper_cmd("recovery", play.it(KEEPER, LAMP_CH))
        again = self.keeper_cmd("recovery", play.it(KEEPER, LAMP_CH))[2]["view"]
        self.click(again.confirm_button, channel=LAMP_CH)
        text, _ = self.join(BOB, LAMP_CH)
        self.assertEqual(text.count("A week’s recovery roll was waiting"), 2)
        rolled = []
        for button in [b for b in self.controls if b.question.question_data["action"] == "week"]:
            view = self.apply(button, LAMP_CH)[2]["view"]
            menu = self.click(self.find(view, "Bob"), BOB, LAMP_CH).response.calls[0][2]["view"]
            menu.select._values = ["none"]
            # the roll is the first follow-up; "Done" comes after it
            rolled.append(play.text_of(("f", *self.click(menu.select, BOB, LAMP_CH, (8, 8)).followup.calls[0])))
        self.assertEqual(len(rolled), 2)
        self.assertTrue(all("recovery roll" in t for t in rolled), rolled)

    def test_failed_treatment_ruling(self):
        def rule(view):
            reply = self.click(view.die, KEEPER, LAMP_CH)
            self.assertEqual(reply.response.calls[0][2]["allowed_mentions"].to_dict(), {"parse": []})
            (args, options), = reply.followup.calls
            self.assertIn(f"<@{BOB}>", args[0])
            self.assertEqual(options["allowed_mentions"].to_dict(), {"users": [BOB], "parse": []})
            return reply

        self.compare(self.failed_treatment, "fatal", rule, user=BOB, channel=LAMP_CH)

    def failed_treatment(self):
        self.dying_patient_and_healer()
        play.feed(0, 8)
        roll = play.it(wound_states.CY, LAMP_CH)
        self.arun(self.bot.tree.get_command("check").callback(roll, "Medicine"))
        modal = self.click(roll.response.calls[0][2]["view"].push_button, wound_states.CY, LAMP_CH).response.calls[0][1][0]
        set_input(modal.line, "Attempt surgery")
        play.feed(0, 9)
        push = play.it(wound_states.CY, LAMP_CH)
        self.arun(modal.on_submit(push))
        pick = self.click(push.response.calls[0][2]["view"].fatal_button, wound_states.CY, LAMP_CH).response.calls[0][2]["view"]
        pick.select._values = [str(self.bob_id)]
        choice = self.click(pick.select, wound_states.CY, LAMP_CH).followup.calls[0][1]["view"]
        return choice, [choice.die.label, choice.other.label]

    # --- the findings --------------------------------------------------------------------------------------------
    def test_sanity_side_is_named_with_its_remedy_and_offers_no_control(self):
        self.kadjust(san="-3")
        self.kadjust(san="-6")      # 9 of 45: indefinitely insane, with Mythos, bout and talent offered
        text, buttons = self.join()
        self.assertFalse(buttons)
        for line in ("9 Sanity lost earlier today is no longer in the bot's total", "the threshold is 9, and 9 of it is lost already", "`/keeper change`",
                     "real-time or summary bout is closed", "`/pulp table table:Insane talent`"):
            self.assertIn(line, text)
        self.assertFalse({"mythos", "san.bout"} & {q.kind for q in keeper_waiting(self.reader, self.cid, keeper=KEEPER)})
        self.assertEqual(sanity_day.day_state(self.reader, self.cid, self.ada_id).lost, 0)

    def test_battered_already_rolled_is_named(self):
        loss = self.kadjust(san="-5")[2]["view"]
        post = self.click(loss.buttons.int_button, ALICE, dice=(0, 3, 4)).followup.calls[0][1]["view"]
        self.kadjust(hp="-4")
        self.click(self.find(post, "summary"), dice=(3, 4))      # Battered, from 24 HP at the onset
        text, buttons = self.join()
        line = self.line(text, "Battered")
        self.assertIn("**Ada** should be at 12 HP (half of 24)", line)
        self.assertNotIn("`/", line)        # /keeper adjust would judge a wound
        self.assertNotIn("table", [q.kind for q in keeper_waiting(self.reader, self.cid, keeper=KEEPER)])

    def test_battered_line_only_where_it_lowers_hp(self):
        post = self.temporary()
        self.click(self.find(post, "summary"), dice=(3, 4))
        self.put(hp=10)
        self.assertIsNone(self.line(self.join()[0], "Battered"))

    def test_battered_without_a_recorded_onset_uses_the_roll(self):
        self.click(self.find(self.temporary(), "summary"), dice=(3, 4))
        with mock.patch("cocbot.campaigns.rejoin.insanity_hp", return_value=None):
            self.assertIn("12 HP (half of 24)", self.line(self.join()[0], "Battered"))

    def test_bout_by_hand_names_the_hp_battered_would_get_wrong(self):
        self.temporary()
        self.kadjust(hp="-4")
        text, _ = self.join()
        self.assertIn("**Ada** should be at 12 HP (the insanity began at 24)", text)

    def test_mythos_line_followed_literally(self):
        self.temporary()
        text, _ = self.join()
        self.assertIn("add 5 to Cthulhu Mythos", text)
        self.assertIn("when it later gives 5, take 4 off", text)
        self.change("Cthulhu Mythos", "+5")
        self.svc.remove_condition(KEEPER, self.cid, self.svc.conditions(self.cid, self.ada_id)[0].id)
        again = self.kadjust(san="-9")[2]["view"]
        self.click(self.find(again, "Mythos"))
        self.change("Cthulhu Mythos", "-4")
        self.assertEqual(self.inv().skills["cthulhu_mythos"], 6)       # 5 for the first, 1 for the next
        text, _ = self.join()
        self.assertNotIn("Mythos award", text)

    def test_later_mythos_award_needs_no_correction(self):
        self.click(self.find(self.temporary(), "Mythos"))
        self.kadjust(san="-4")
        line = self.line(self.join()[0], "Mythos award")
        self.assertIn("add 1 to Cthulhu Mythos", line)
        self.assertNotIn("take", line)

    def test_belief_line_gives_the_cost_at_the_encounter(self):
        self.change("Believer", "no")
        self.change("Cthulhu Mythos", "10")
        self.kadjust(san="-3")
        self.change("Cthulhu Mythos", "+5")
        line = self.line(self.join()[0], "believer")
        self.assertIn("costs 10 Sanity", line)
        self.assertNotIn("SAN with `/keeper adjust`", line)
        self.change("Believer", "yes")
        self.assertEqual((self.inv().believer, self.values()[2]), (True, 42))

    def test_drawn_talent_line_followed_by_the_keeper(self):
        self.click(self.find(self.temporary(), "insane talent"), dice=(4,))
        line = self.line(self.join()[0], "drawn")
        self.assertIn("`/keeper change` (what: Insane constitution, value: add)", line)
        self.assertNotIn("/pulp", line)
        self.change("Insane constitution", "add")
        self.assertIn("insane_constitution", self.inv().talents)

    def test_treatment_ruling_is_not_offered_once_the_healer_left(self):
        self.failed_treatment()
        self.svc.leave(BOB, self.lamp)
        self.svc.leave(wound_states.CY, self.lamp)
        text, buttons = self.join(BOB, LAMP_CH, leave=False)
        self.assertIn("dying", buttons)
        self.assertNotIn("fatal", buttons)
        self.assertNotIn("treatment", text)

    def test_talent_line_only_for_an_offered_and_undrawn_roll(self):
        add = self.click(self.find(self.temporary(), "insane talent"), dice=(4,)).response.calls[0][2]["view"]
        self.click(add.talent_buttons[0], ALICE)
        second = self.kadjust(san="-4")[2]["view"]      # indefinite while already insane: Mythos, no talent roll
        self.assertFalse([b for b in second.children if "talent" in b.label])
        self.assertIsNone(self.line(self.join()[0], "talent"))

    def test_talent_line_reads_an_award_without_a_draw(self):
        self.temporary()
        self.pulp_cmd("talent_add", play.it(ALICE, TABLE), "insane_constitution", play.choice("insane"))
        self.assertIsNone(self.line(self.join()[0], "insane talent"))

    def test_offers_for_an_insanity_lost_elsewhere_leave_the_waiting_list(self):
        self.click(self.find(self.temporary(), "summary"), dice=(3, 4))
        self.keeper_cmd("day", play.it(KEEPER, TABLE))
        waiting = lambda: {q.kind for q in keeper_waiting(self.reader, self.cid, keeper=KEEPER)}
        self.assertLessEqual({"table", "recovery"}, waiting())
        self.svc.leave(ALICE, self.cid)
        self.svc.set_rules(KEEPER, self.lamp, allow_other_ruleset=True)
        self.join(ALICE, LAMP_CH, leave=False)
        mark, = [m for m in self.svc.conditions(self.lamp, self.ada_id) if m.bot_key]
        self.svc.remove_condition(KEEPER, self.lamp, mark.id)
        self.svc.leave(ALICE, self.lamp)
        text, _ = self.join(leave=False)
        self.assertFalse({"table", "recovery"} & waiting())
        self.assertNotIn("Battered", text)
        self.assertNotIn("recovers", text)

    def test_recovery_line_only_while_the_offer_stands(self):
        for turned in (False, True):
            with self.subTest(turned=turned):
                if turned:
                    self.tearDown()
                    self.setUp()
                self.temporary()
                self.keeper_cmd("day", play.it(KEEPER, TABLE))
                self.svc.leave(ALICE, self.cid)
                if turned:
                    sanity_day.begin_day(self.reader, KEEPER, self.cid)
                self.assertEqual(bool(self.line(self.join(leave=False)[0], "recovers")), not turned)

    def test_refused_control_gives_its_reason_after_a_restart(self):
        self.kadjust(hp="-12")
        self.kadjust(hp="-12")
        _, buttons = self.join()
        self.svc.leave(ALICE, self.cid)
        said = play.text_of(self.click(buttons["dying"]).response.calls[0])
        view, why = recover(self.db, KEEPER, TABLE, "en", custom=bare(buttons["dying"].custom_id))
        self.assertIsNone(view)
        self.assertIn(why, said)
        self.assertIn("left again", why)

    def test_detour_through_another_campaign_keeps_the_dying_roll(self):
        self.kadjust(hp="-12")
        self.kadjust(hp="-12")
        self.svc.leave(ALICE, self.cid)
        self.svc.set_rules(KEEPER, self.lamp, allow_other_ruleset=True)
        self.join(ALICE, LAMP_CH, leave=False)
        self.svc.leave(ALICE, self.lamp)
        text, buttons = self.join(leave=False)
        self.assertIn("A dying roll was waiting", text)
        reply = self.apply(buttons["dying"])
        self.click(self.find(reply[2]["view"], "dying"), ALICE, dice=(0, 9))
        self.assertIn("dead", [m.state_key for m in self.svc.conditions(self.cid, self.ada_id)])

    def test_typed_int_after_return_points_to_the_button(self):
        loss = self.kadjust(san="-9")[2]["view"]
        text, _ = self.join()
        self.assertIn("INT roll for the 9 Sanity lost is still waiting", text)
        self.click(loss.buttons.int_button, ALICE, dice=(0, 3, 4))
        self.assertIn("temporary", [m.bot_key for m in self.svc.conditions(self.cid, self.ada_id)])

    def test_sanity_line_is_the_sheet_figure(self):
        """A reverted loss, and a loss already named at an earlier return, are not in the sheet's day line."""
        self.kadjust(san="-1")
        (loss,), = self.q("SELECT event_id FROM campaign_events WHERE kind='resource' AND field='san'")
        self.svc.revert(KEEPER, self.cid, loss)
        self.assertNotIn("Not carried over", self.join()[0])
        self.kadjust(san="-1")
        self.assertIn("1 Sanity lost earlier today", self.join()[0])
        self.assertIn("Sanity lost today 0", sanity_day.day_line(self.reader, self.cid, self.ada_id, "en"))
        self.assertNotIn("Sanity lost earlier", self.join()[0])

    def test_sanity_line_says_what_the_figures_are(self):
        """45, a loss of 5, the return at 40: the bot counts new losses from 40 (8 more marks her, as it does), the
        whole day's threshold is 9 with 5 of it lost: both said, each as what it is."""
        self.kadjust(san="-5")
        line = self.line(self.join()[0], "Sanity lost earlier")
        self.assertIn("5 Sanity lost earlier today is no longer in the bot's total for the day.", line)
        self.assertIn("From the return, at 40 SAN, the bot marks **Ada** indefinitely insane once new losses reach 8 "
                      "(a fifth of 40).", line)
        self.assertIn("Counted from the day's first recorded Sanity, 45, the threshold is 9, and 5 of it is lost "
                      "already: the Keeper decides which applies.", line)
        self.kadjust(san="-7")
        self.assertNotIn("indefinite", [m.bot_key for m in self.svc.conditions(self.cid, self.ada_id)])
        self.kadjust(san="-1")
        self.assertIn("indefinite", [m.bot_key for m in self.svc.conditions(self.cid, self.ada_id)])

    def test_starting_score_line_gives_both_fifths(self):
        """A day with only gains: 45, +5, return, +5, return. After each return the bot counts from the Sanity then
        (50, then 55); the day's threshold stays a fifth of 45, the day's first recorded Sanity, both times."""
        self.kadjust(san="+5")
        line = self.line(self.join()[0], "From the return")
        self.assertIn("From the return, at 50 SAN, the bot marks **Ada** indefinitely insane once new losses reach 10 "
                      "(a fifth of 50).", line)
        self.assertIn("Counted from the day's first recorded Sanity, 45, the threshold is 9: the Keeper decides", line)
        self.kadjust(san="+5")
        line = self.line(self.join()[0], "From the return")
        self.assertIn("at 55 SAN, the bot marks **Ada** indefinitely insane once new losses reach 11", line)
        self.assertIn("Counted from the day's first recorded Sanity, 45, the threshold is 9:", line)
        self.assertEqual(sanity_day.day_state(self.reader, self.cid, self.ada_id).threshold, 11)

    def test_day_line_never_promises_a_mark_already_held(self):
        """Indefinitely insane already (9 of 45), carried back with the return: the bot's count adds no new mark."""
        self.kadjust(san="-9")
        line = self.line(self.join()[0], "From the return")
        self.assertIn("**Ada** already holds indefinite insanity, so reaching it adds no new mark", line)
        self.assertNotIn("the bot marks", line)

    def test_revert_after_the_return_does_not_call_it_an_earlier_day(self):
        """A loss before the return, reverted after it, on the same game day: the return restarted the day's count, so
        the revert changes no insanity, and the post says that rather than "an earlier day"."""
        from apps.discord_bot.play.sanity.sanity_news import withdrawn_lines
        self.kadjust(san="-3")
        (loss,), = self.q("SELECT event_id FROM campaign_events WHERE kind='resource' AND field='san'")
        self.join()
        self.svc.revert(KEEPER, self.cid, loss)
        text = "\n".join(withdrawn_lines(self.svc.last_withdrawn, "en"))
        self.assertNotIn("earlier day", text)
        self.assertIn("before **Ada** returned", text)
        self.assertIn("the return restarted the day's count", text)

    def test_a_reduction_after_the_return_dates_the_original_loss(self):
        """A failed SAN roll's loss of 10 before the return; after it, Reduce with Luck, then the Keeper reverts the
        Sanity that gave back. Both changes are made after the return: each post says the ORIGINAL loss was before it."""
        from apps.discord_bot.play.sanity.sanity_news import withdrawn_lines
        from tests.test_sanity_loss_buttons import SanityLossButtonsTests as S
        ask = play.it(KEEPER, TABLE, message=Message())
        self.arun(S.check(self, 80).sanity_button.callback(ask))
        (modal,) = ask.response.calls[0][1]
        set_input(modal.loss, "10")
        submit = play.it(KEEPER, TABLE)
        self.arun(modal.on_submit(submit))
        kw, posted = submit.response.calls[0][2], ask.message
        self.join()
        press = play.it(ALICE, TABLE, message=posted)
        self.arun(kw["view"].reduce_button.callback(press))
        play.PulpDiscordTests.confirm(self, press.response.calls[0], ALICE, channel=TABLE)
        reduced = posted.edits[-1]["content"]
        self.assertIn("The original SAN loss was made on game day 1 before **Ada** returned", reduced)
        (back,), = self.q("SELECT MAX(event_id) FROM campaign_events WHERE kind='resource' AND field='san'")
        self.svc.revert(KEEPER, self.cid, back)
        text = "\n".join(withdrawn_lines(self.svc.last_withdrawn, "en"))
        self.assertIn("The original SAN loss was made on game day 1 before **Ada** returned", text)
        self.assertNotIn("The change was made", text)

    def test_int_roll_still_owed_is_named_and_typed_check_counts(self):
        self.kadjust(san="-5")              # below a fifth: no mark comes back with her
        line = self.line(self.join()[0], "INT")
        self.assertIn("The INT roll for the 5 Sanity lost is still waiting", line)
        self.assertIn("`/check INT`", line)
        play.feed(0, 3, 4)
        self.arun(self.bot.tree.get_command("check").callback(play.it(ALICE, TABLE), "INT"))
        self.assertIn("temporary", [m.bot_key for m in self.svc.conditions(self.cid, self.ada_id)])

    def test_no_int_line_for_a_reverted_loss(self):
        self.kadjust(san="-5")
        (loss,), = self.q("SELECT event_id FROM campaign_events WHERE kind='resource' AND field='san'")
        self.svc.revert(KEEPER, self.cid, loss)
        self.assertEqual(sanity_day.day_state(self.reader, self.cid, self.ada_id).lost, 0)
        self.assertNotIn("INT", self.join()[0])

    def test_the_original_prompt_says_it_closed_on_return(self):
        """Bob's Major Wound CON roll, then a return before rolling. The original Roll CON is closed in storage (its
        snapshot kept for the Keeper's re-offer); pressed live or after a restart it says the offer closed and that the
        Keeper can ask again, marked, rolling nothing. The re-offer still works."""
        view = self.kadjust("Bob", channel=LAMP_CH, hp="-7")[2]["view"]
        original = self.find(view, "Roll CON")
        _, buttons = self.join(BOB, LAMP_CH)
        (status, answer, snapshot), = self.q("SELECT status, answer, snapshot FROM question_records WHERE kind='con.major'")
        self.assertEqual((status, answer), ("stale", "rejoin"))
        self.assertIn("data", snapshot)
        rolls = self.q("SELECT count(*) FROM rolls")
        said = play.text_of(self.click(original, BOB, LAMP_CH, dice=(0, 9)).response.calls[0])
        self.assertEqual(said, "⚠️ That offer closed on return. A Keeper can ask again with the button on the "
                               "latest join post.")
        self.assertEqual(self.q("SELECT count(*) FROM rolls"), rolls)
        _, line = recover(self.db, BOB, LAMP_CH, "en", custom=bare(original.custom_id))
        self.assertEqual(line, said.removeprefix("⚠️ "))
        reply = self.apply(buttons["major"], LAMP_CH)
        self.click(self.find(reply[2]["view"], "Roll CON"), BOB, LAMP_CH, (0, 9))
        self.assertEqual(self.q("SELECT count(*) FROM rolls"), [(rolls[0][0] + 1,)])

    def test_used_control_shows_used_live_and_after_a_restart(self):
        self.kadjust("Bob", channel=LAMP_CH, hp="-6")
        self.keeper_cmd("recovery", play.it(KEEPER, LAMP_CH))
        self.join(BOB, LAMP_CH)
        major, week = self.controls
        post = Message()
        it = play.it(KEEPER, LAMP_CH, message=post)
        self.arun(major.callback(it))
        self.assertEqual([b.disabled for b in post.edits[-1]["view"].children], [True, False])
        with self.reader:       # the id a delivered post records (the test channel returns none)
            self.reader.execute("UPDATE question_records SET message_id='900' WHERE kind='rejoin'")
        view, _ = recover(self.db, KEEPER, LAMP_CH, "en", custom=bare(week.custom_id))
        self.assertEqual(view.original_id, "900")
        view.original_post = post               # as the dead-button reply sets it for the public post
        self.click(view.children[0], channel=LAMP_CH)
        self.assertEqual([b.disabled for b in post.edits[-1]["view"].children], [True, True])

    def test_one_control_says_button(self):
        self.kadjust(hp="-12")
        self.kadjust(hp="-12")
        text, _ = self.join()
        self.assertIn("with the button below.", text)
        self.assertIn("Not carried over when **Ada** returned", text)

    def test_controls_that_no_longer_apply_are_not_offered(self):
        self.kadjust("Bob", channel=LAMP_CH, hp="-6")
        self.kadjust("Bob", channel=LAMP_CH, hp="-6")      # dying before the wound's CON was rolled
        text, buttons = self.join(BOB, LAMP_CH)
        self.assertNotIn("major", buttons)
        self.assertIn("dying", buttons)

    def test_relinked_channel_refuses_privately(self):
        self.kadjust(hp="-12")
        self.kadjust(hp="-12")
        _, buttons = self.join()
        self.svc.unlink_channel(KEEPER, self.cid, TABLE)
        self.svc.link_channel(KEEPER, self.lamp, TABLE, play.GUILD)
        before = self.snapshot()
        it = self.click(buttons["dying"])
        self.assertIn("no longer belongs to that campaign", play.text_of(it.response.calls[0]))
        self.assertEqual(before, self.snapshot())

    def test_removed_mark_and_player_press(self):
        self.kadjust(hp="-12")
        self.kadjust(hp="-12")
        _, buttons = self.join(remove=True)
        self.assertIn("Keeper", play.text_of(self.click(buttons["dying"], ALICE).response.calls[0]))
        dying = next(m for m in self.svc.conditions(self.cid, self.ada_id) if m.state_key == "dying")
        self.svc.remove_condition(KEEPER, self.cid, dying.id)
        self.assertIn("That mark was removed", play.text_of(self.click(buttons["dying"]).response.calls[0]))

    def test_expired_control_says_so(self):
        self.kadjust(hp="-12")
        self.kadjust(hp="-12")
        _, buttons = self.join()
        with self.reader:
            questions.finish(self.reader, buttons["dying"].question.question_id, "stale", "bot", "expired")
        text = play.text_of(self.click(buttons["dying"]).response.calls[0])
        self.assertIn("Nothing was saved by this press.", text)
        self.assertIn("/keeper panel", text)

    def test_a_failing_warning_does_not_stop_the_join(self):
        self.kadjust(hp="-12")
        self.kadjust(hp="-12")
        for fault in (KeyError("data"), InvalidState("premise")):
            with self.subTest(fault=fault), self.assertLogs("cocbot.campaigns.roster", "ERROR"), \
                    mock.patch("cocbot.campaigns.rejoin._arrivals", side_effect=fault):
                text, buttons = self.join_anyway()
                self.assertNotIn("Not carried over", text)
                self.assertIn("joined", text)

    def test_clean_return_and_other_campaign(self):
        text, buttons = self.join()
        self.assertNotIn("Not carried over", text)
        self.assertFalse(buttons)
        self.kadjust(hp="-12", san="-3")
        self.kadjust(hp="-12")
        self.svc.leave(ALICE, self.cid)
        self.svc.set_rules(KEEPER, self.lamp, allow_other_ruleset=True)
        text, buttons = self.join(ALICE, LAMP_CH, leave=False)
        self.assertIn("Dying", text)
        self.assertNotIn("Not carried over", text)
        self.assertFalse(buttons)
