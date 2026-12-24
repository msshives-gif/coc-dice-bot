"""Standard 7e wounds in a campaign (cocbot.pulp.states_std.after_hp; Keeper Rulebook pp. 119-121). Bob, a
standard 7e investigator in Lamp: HP (CON 55 + SIZ 65) / 10 = 12, so half the maximum is 6. By hand: a hit of 5 is
regular damage; 6 is a Major Wound; 13 (more than 12) is death; 12 on an uninjured Bob is a Major Wound that reaches 0,
so dying; regular damage to 0 is Unconscious only, and to 0 with a Major Wound already marked is dying.
"""
from tests.fakes import press_offer
import unittest
from tests.test_event_kinds import record_event

from tests import test_keeper_adjust as rs
from tests import test_pulp_discord_play as play
from tests.test_roll_followups import Message
from tests.test_keeper_adjust import BOB, KEEPER, LAMP_CH  # noqa: F401
from engine.discord.controls import bare

CY = 888888888888888888


class StandardWoundStatesTests(rs.KeeperAdjustBase):
    def states(self):
        return sorted(r[0] for r in self.q("SELECT state_key FROM campaign_conditions WHERE investigator_id=? AND "
                                           "removed_at IS NULL AND state_key IS NOT NULL", self.bob_id))

    def fresh(self, hp):
        self.reader.execute("UPDATE campaign_conditions SET removed_at='x' WHERE investigator_id=?", (self.bob_id,))
        self.reader.commit()
        self.put(iid=self.bob_id, hp=hp)

    def hit(self, typed):
        return self.kadjust("Bob", channel=LAMP_CH, hp=typed)

    def test_typed_hard_is_dropped_before_a_waiting_roll(self):
        self.fresh(12)
        self.hit("-12")
        play.feed(2, 4)  # 42 passes CON 55
        i = play.it(BOB, LAMP_CH)
        self.arun(self.bot.tree.get_command("check").callback(i, "CON", difficulty=play.choice("hard")))
        self.assertIn("read at Regular", play.text_of(i.response.calls[0]))
        self.assertNotIn("FAILURE", play.text_of(i.response.calls[0]))
        self.assertIn("dying", self.states())
        self.fresh(12)
        self.kadjust("Bob", channel=LAMP_CH, san="-5")
        play.feed(5, 5, 3)  # 55 passes INT 80
        i = play.it(BOB, LAMP_CH)
        self.arun(self.bot.tree.get_command("check").callback(i, "INT", difficulty=play.choice("hard")))
        self.assertIn("temporarily insane", i.followup.calls[0][0][0])
        self.assertEqual(self.q("SELECT difficulty FROM rolls"), [("regular",), ("regular",)])

    def test_each_kind_of_hit_sets_its_state(self):
        cases = [(12, ["-5"], []),
                 (12, ["-6"], ["major_wound"]),
                 (3, ["-3"], ["unconscious_zero"]),
                 (12, ["-6", "-6"], ["dying", "major_wound", "unconscious_zero"]),
                 (12, ["-13"], ["dead"]),
                 (12, ["-12"], ["dying", "major_wound", "unconscious_zero"])]
        for hp, hits, expected in cases:
            self.fresh(hp)
            for typed in hits:
                call = self.hit(typed)
            with self.subTest(hp=hp, hits=hits):
                self.assertEqual(self.states(), expected)
        # the Major Wound above 0 carries Roll CON for Bob; a gain back to half (6) removes it
        self.fresh(12)
        self.assertEqual([b.label for b in self.hit("-8")[2]["view"].children], ["Roll CON"])
        self.assertIn("**Major Wound** is gone", play.text_of(self.hit("+2")))
        self.assertEqual(self.states(), [])

    def test_pulp_dying_brings_no_extra_major_wound_roll(self):
        from cocbot.campaigns.service import CampaignService
        self.put(hp=12)
        self.kadjust(hp="-12")
        svc = CampaignService(self.reader)
        svc.leave(rs.ALICE, self.cid)
        svc.set_rules(KEEPER, self.lamp, allow_other_ruleset=True)
        svc.invite(KEEPER, self.lamp, rs.ALICE)
        svc.join(rs.ALICE, self.lamp, self.ada_id)
        self.kadjust(channel=LAMP_CH, hp="+3")
        hit = self.kadjust(channel=LAMP_CH, hp="-1")
        self.assertIsNone(getattr(hit[2].get("view"), "con_button", None))
        self.assertEqual(self.q("SELECT state_key FROM campaign_conditions WHERE investigator_id=? "
                                "AND removed_at IS NULL", self.ada_id), [("major_wound",)])

    def test_a_carried_major_wound_owes_its_con_roll_once(self):
        """Bob takes 7 of 12 (Major Wound), leaves before rolling CON and rejoins; two 1-point hits
        each offer the roll still owed: the first press rolls (20 against CON 55: conscious), the second is refused."""
        from cocbot.campaigns.service import CampaignService
        self.fresh(12)
        self.hit("-7")
        with self.conn() as c:
            svc = CampaignService(c)
            svc.leave(BOB, self.lamp)
            svc.invite(KEEPER, self.lamp, BOB)
            svc.join(BOB, self.lamp, self.bob_id)
        first, second = (self.hit("-1")[2]["view"] for _ in range(2))
        play.feed(0, 2)
        self.arun(first.con_button.callback(play.it(BOB, LAMP_CH, message=Message())))
        again = play.it(BOB, LAMP_CH, message=Message())
        self.arun(second.con_button.callback(again))
        self.assertIn("already", play.text_of(again.response.calls[0]))
        self.assertEqual(self.states(), ["major_wound"])

    def test_a_mark_removed_by_hand_stays_off_when_another_change_is_reverted(self):
        """Reverting a later +1 put back the Major Wound the Keeper had removed by hand after it. The
        removal by hand is a later wound line, so the +1 is not reverted at all (newest first)."""
        from cocbot.campaigns.service import CampaignService
        from engine.errors import InvalidState
        self.fresh(12)
        self.hit("-8")
        self.hit("+1")
        ev = self.q("SELECT MAX(event_id) FROM campaign_events WHERE kind='resource' AND field='hp'")[0][0]
        cond = self.q("SELECT condition_id FROM campaign_conditions WHERE investigator_id=? AND removed_at IS NULL",
                      self.bob_id)[0][0]
        with self.conn() as c:
            CampaignService(c).remove_condition(KEEPER, self.lamp, cond)
            with self.assertRaises(InvalidState):
                CampaignService(c).revert(KEEPER, self.lamp, ev)
        self.assertEqual((self.values(self.bob_id)[0], self.states()), (5, []))

    def test_hit_points_are_reverted_newest_first(self):
        """12 then 13 on Bob; reverting the first hit while the killing one stands left
        him Dying at full hit points. It is refused, naming the later line; newest first leaves him whole and unmarked.
        The same for a First Aid and a failed hourly roll after the hit (by hand: 12 -> 0 -> 1 -> 0)."""
        from cocbot.campaigns.quick_adjust import keeper_adjust
        from cocbot.campaigns.service import CampaignService
        from engine.errors import InvalidState
        from cocbot.pulp.states_std import healing, stabilised_failed
        from apps.discord_bot.play.wounds.wound_followups import write_states
        self.fresh(12)
        self.hit("-12")
        pending = self.hit("-13")[2]["view"]
        self.assertIn("dying", self.states())
        self.arun(pending.kill.callback(play.it(KEEPER, LAMP_CH)))
        self.assertIn("dead", self.states())
        first, second = (r[0] for r in self.q("SELECT event_id FROM campaign_events WHERE investigator_id=? AND "
                                              "kind IN ('resource', 'hp_hit') ORDER BY event_id", self.bob_id))
        with self.conn() as c:
            with self.assertRaises(InvalidState) as cm:
                CampaignService(c).revert(KEEPER, self.lamp, first)
        self.assertIn(f"#{second} ", str(cm.exception))
        self.assertIn("Killing blow at 0 HP (13 damage)", str(cm.exception))
        with self.conn() as c:
            CampaignService(c).revert(KEEPER, self.lamp, second)
            CampaignService(c).revert(KEEPER, self.lamp, first)
        self.assertEqual((self.values(self.bob_id)[0], self.states()), (12, []))
        self.hit("-12")
        with self.conn() as c:
            with healing("first_aid"):
                keeper_adjust(c, KEEPER, self.lamp, self.bob_id, {"hp": "+1"}, None, False)
        write_states(self.db, lambda svc: stabilised_failed(svc, self.lamp, self.bob_id, BOB, "hourly"))
        events = [r[0] for r in self.q("SELECT event_id FROM campaign_events WHERE investigator_id=? AND kind='resource' "
                                       "AND field='hp' AND reverted_by_event_id IS NULL ORDER BY event_id", self.bob_id)]
        with self.conn() as c:
            with self.assertRaises(InvalidState):
                CampaignService(c).revert(KEEPER, self.lamp, events[0])
            for ev in reversed(events):
                CampaignService(c).revert(KEEPER, self.lamp, ev)
        self.assertEqual((self.values(self.bob_id)[0], self.states()), (12, []))

    def test_automatic_fire_reaches_zero_then_asks_once(self):
        from cocbot.characters.service import InvestigatorService
        InvestigatorService(self.reader).set_skill(BOB, self.bob_id, "Submachine Gun", 63)
        play.feed(1, 3, 10, 5, 4)  # 31, three hits for 12, 7 and 6
        shot = play.it(BOB, LAMP_CH)
        self.arun(self.bot.tree.get_command("check").callback(shot, "Submachine Gun", bullets=6, weapon="list:thompson"))
        press = play.it(KEEPER, LAMP_CH)
        self.arun(press_offer(shot.response.calls[0][2]["view"].apply_button, press))
        menu = press.response.calls[0][2]["view"].select
        menu._values = [str(self.bob_id)]
        pick = play.it(KEEPER, LAMP_CH)
        self.arun(menu.callback(pick))
        self.assertIn("dying", self.states())
        self.arun(pick.followup.calls[-1][1]["view"].kill.callback(play.it(KEEPER, LAMP_CH)))
        self.assertIn("dead", self.states())
        self.assertIn("already Dead", play.text_of(self.hit("-2")))

    def test_blast_post_names_the_killing_blow(self):
        self.hit("-12")
        play.feed(1, 1, 5, 6, 6, 6)
        shot = play.it(BOB, LAMP_CH)
        self.arun(self.bot.tree.get_command("check").callback(shot, "Throw", weapon="list:grenade"))

        def press(button, uid=KEEPER):
            i = play.it(uid, LAMP_CH, message=Message())
            self.arun(press_offer(button, i))
            return i

        post = press(shot.response.calls[0][2]["view"].damage_buttons[0], BOB)
        damage = post.response.calls[0][2]["view"]
        damage.message = Message()
        menu = press(damage.apply_button).response.calls[0][2]["view"].select
        menu._values = [str(self.bob_id)]
        half = press(menu).response.calls[0][2]["view"].children[1]
        question = press(half).followup.calls[-1][1]["view"]
        press(question.kill)
        self.assertIn("Half (11) → Killing blow", damage.message.edits[-1]["content"])

    def shortfall_at_zero(self):
        self.fresh(3)
        pay = self.adjust(BOB, LAMP_CH, hp="-6", mp="-12")[2]["view"].pay
        ask = play.it(BOB, LAMP_CH)
        self.arun(pay.callback(ask))
        return ask.response.calls[0][2]["view"]

    def test_killing_shortfall_replaces_the_first_hits_dying_instructions(self):
        answer = play.it(KEEPER, LAMP_CH)
        self.arun(self.shortfall_at_zero().kill.callback(answer))
        post = play.text_of(answer.response.calls[0])
        self.assertIn("Dead", post)
        self.assertNotIn("dying", post.lower())

    def test_ignored_shortfall_is_not_reported_as_damage(self):
        answer = play.it(KEEPER, LAMP_CH)
        self.arun(self.shortfall_at_zero().ignore.callback(answer))
        post = play.text_of(answer.response.calls[0])
        self.assertIn("Ignored 3 damage", post)
        self.assertNotIn("shortfall deals", post)

    def test_a_hit_at_zero_waits_for_the_keeper(self):
        self.fresh(12)
        for _ in range(3):
            self.hit("-4")
        before = self.last_event()
        ask = self.adjust(BOB, LAMP_CH, hp="-6")[2]["view"]
        self.arun(ask.kill.callback(play.it(BOB, LAMP_CH)))
        self.assertEqual(self.last_event(), before)
        self.arun(ask.ignore.callback(play.it(KEEPER, LAMP_CH)))
        self.arun(ask.kill.callback(play.it(KEEPER, LAMP_CH)))
        self.assertEqual(self.states(), ["unconscious_zero"])
        self.assertEqual(self.q("SELECT old_value FROM campaign_events WHERE kind='hp_hit'"), [("ignore",)])

    def test_ignoring_a_second_hit_does_not_discard_the_first(self):
        self.hit("-12")
        first = self.hit("-7")[2]["view"]
        second = self.hit("-3")[2]["view"]
        self.arun(second.ignore.callback(play.it(KEEPER, LAMP_CH)))
        self.arun(first.kill.callback(play.it(KEEPER, LAMP_CH)))
        self.assertIn("dead", self.states())
        self.assertEqual(self.q("SELECT old_value,new_value FROM campaign_events WHERE kind='hp_hit' ORDER BY event_id"),
                         [("ignore", "3"), ("kill", "7")])

    def test_personal_ruling_cannot_follow_bob_to_another_injury(self):
        from apps.discord_bot.recovery.question_recovery import recover
        from cocbot.campaigns.service import CampaignService
        svc = CampaignService(self.reader)
        self.hit("-12")
        svc.leave(BOB, self.lamp)
        original = self.adjust(BOB, rs.LOUNGE, hp="-4")[2]["view"]
        view, _ = recover(self.db, BOB, rs.LOUNGE, "en", custom=bare(original.kill.custom_id))
        svc.invite(KEEPER, self.lamp, BOB)
        svc.join(BOB, self.lamp, self.bob_id)
        self.hit("+12")
        self.hit("-12")
        svc.leave(BOB, self.lamp)
        _, refusal = recover(self.db, BOB, rs.LOUNGE, "en", custom=bare(original.kill.custom_id))
        self.assertIn("/adjust", refusal)
        press = play.it(BOB, rs.LOUNGE)
        self.arun(view.kill.callback(press))
        self.assertIn("new ruling", play.text_of(press.response.calls[0]))
        self.assertEqual(self.q("SELECT state_key FROM carried_marks WHERE investigator_id=? "
                                "AND state_key IN ('dying','dead')", self.bob_id), [("dying",)])

    def test_reverting_the_stabilising_first_aid_leaves_them_dying(self):
        """Reverting the First Aid that stabilised took Stabilised away and left no Dying: no roll could kill them."""
        from cocbot.campaigns.quick_adjust import keeper_adjust
        from cocbot.campaigns.service import CampaignService
        from cocbot.pulp.states_std import healing
        self.fresh(6)
        self.hit("-6")
        with self.conn() as c:
            with healing("first_aid"):
                keeper_adjust(c, KEEPER, self.lamp, self.bob_id, {"hp": "+1"}, None, False)
        self.assertEqual(self.states(), ["major_wound", "stabilised", "unconscious_zero"])
        ev = self.q("SELECT MAX(event_id) FROM campaign_events WHERE kind='resource' AND field='hp'")[0][0]
        with self.conn() as c:
            CampaignService(c).revert(KEEPER, self.lamp, ev)
        self.assertEqual((self.values(self.bob_id)[0], self.states()), (0, ["dying", "major_wound", "unconscious_zero"]))

    def dying_patient_and_healer(self):
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            inv = InvestigatorService(c)
            cy = inv.create(CY, "Cy", ruleset="coc7e")
            inv.set_characteristics(CY, cy.id, play.FULL)
            cy_id = inv.finalize(CY, cy.id).id
            inv.select(CY, cy_id, play.GUILD)
            inv.set_skill(CY, cy_id, "First Aid", 60)
            inv.set_skill(CY, cy_id, "Medicine", 60)
            svc = CampaignService(c)
            svc.invite(KEEPER, self.lamp, CY)
            svc.join(CY, self.lamp, cy_id)
        self.put(iid=self.bob_id, hp=6)
        self.assertEqual([b.label for b in self.hit("-6")[2]["view"].children], ["Roll CON (dying)"])

    def test_recorded_fatal_results_close_the_offer_and_survive_a_repeat_press(self):
        from apps.discord_bot.play.wounds.fatal_first_aid import fatal_lines, offer_fatal
        from cocbot.rolls.service import RollService
        from tests.fakes import set_input
        self.dying_patient_and_healer()
        for result, phrase in (("first_aid_died", "**Bob** died"), ("first_aid_spared", "different consequence")):
            play.feed(0, 8)
            check = play.it(CY, LAMP_CH)
            self.arun(self.bot.tree.get_command("check").callback(check, "First Aid"))
            push = play.it(CY, LAMP_CH, message=Message())
            self.arun(check.response.calls[0][2]["view"].push_button.callback(push))
            modal = push.response.calls[0][1][0]
            set_input(modal.line, "Try again")
            play.feed(0, 9)
            submit = play.it(CY, LAMP_CH)
            self.arun(modal.on_submit(submit))
            view = submit.response.calls[0][2]["view"]
            roll = RollService(self.reader).get(CY, view.roll_id)
            self.assertTrue(offer_fatal(self.reader, roll))
            record_event(self.reader, self.lamp, self.bob_id, result, field="first_aid", new="Bob", ref_id=roll.id)
            self.assertFalse(offer_fatal(self.reader, roll))
            self.assertIn(phrase, fatal_lines(self.reader, roll, "en")[0])
            before = self.snapshot()
            press = play.it(CY, LAMP_CH, message=Message())
            self.arun(view.fatal_button.callback(press))
            self.assertEqual(self.snapshot(), before)

    def test_failed_pushed_medicine_needs_the_keepers_ruling(self):
        from cocbot.campaigns.quick_adjust import keeper_adjust
        from cocbot.pulp.states_std import healing
        from tests.fakes import set_input
        self.dying_patient_and_healer()
        with self.conn() as c, healing("first_aid"):
            keeper_adjust(c, KEEPER, self.lamp, self.bob_id, {"hp": "+1"})

        def press(button, user=CY):
            p = play.it(user, LAMP_CH, message=Message())
            self.arun(button.callback(p))
            return p

        play.feed(0, 8)
        roll = play.it(CY, LAMP_CH)
        self.arun(self.bot.tree.get_command("check").callback(roll, "Medicine"))
        modal = press(roll.response.calls[0][2]["view"].push_button).response.calls[0][1][0]
        set_input(modal.line, "Attempt surgery")
        play.feed(0, 9)
        push = play.it(CY, LAMP_CH)
        self.arun(modal.on_submit(push))
        fatal = push.response.calls[0][2]["view"].fatal_button
        self.kadjust("Cy", channel=LAMP_CH, hp="-12")
        first = press(fatal).response.calls[0][2]["view"]
        first.select._values = [next(o.value for o in first.select.options if o.label == "Cy")]
        old = press(first.select).followup.calls[0][1]["view"]
        pick = press(fatal).response.calls[0][2]["view"]
        pick.select._values = [str(self.bob_id)]
        choice = press(pick.select).followup.calls[0][1]["view"]
        press(old.die, KEEPER)
        from apps.discord_bot.recovery.question_recovery import recover
        recovered, _ = recover(self.db, KEEPER, LAMP_CH, "en", roll=choice.pick.roll_id)
        self.assertIn("Bob", recovered.die.label)
        self.assertFalse(any("Cy" in (item.label or "") for item in recovered.children))
        self.assertIn("stabilised", self.states())
        press(recovered.die, KEEPER)
        self.assertIn("dead", self.states())
        self.assertNotIn("stabilised", self.states())
        self.assertEqual(self.values(self.bob_id)[0], 0)
        from cocbot.campaigns.service import CampaignService
        death = self.q("SELECT event_id FROM campaign_events WHERE kind='condition_add' AND new_value='Dead'")[0][0]
        CampaignService(self.reader).revert(KEEPER, self.lamp, death)
        self.assertEqual(self.values(self.bob_id)[0], 1)
        self.assertEqual(set(self.states()), {"major_wound", "unconscious_zero", "stabilised"})
        press(choice.other, KEEPER)
        self.assertFalse(self.q("SELECT 1 FROM campaign_events WHERE kind='first_aid_spared'"))
        from apps.discord_bot.play.wounds.fatal_first_aid import reopened_choice
        from apps.discord_bot.posts.panels import Ctx
        fresh = reopened_choice(Ctx(self.db, KEEPER, None, "en", LAMP_CH), choice.pick.roll_id, self.bob_id)
        press(fresh.other, KEEPER)
        self.assertTrue(self.q("SELECT 1 FROM campaign_events WHERE kind='first_aid_spared'"))

    def test_dying_stabilised_treated(self):
        self.dying_patient_and_healer()

        def heal(skill, die=None, tens=3):
            play.feed(0, tens)
            roll = play.it(CY, LAMP_CH)
            self.arun(self.bot.tree.get_command("check").callback(roll, skill, 0, None, True, False, None))
            press = play.it(CY, LAMP_CH, message=Message())
            self.arun(roll.response.calls[0][2]["view"].heal_button.callback(press))
            chooser = press.response.calls[0][2]["view"]
            chooser.select._values = [str(self.bob_id)]
            if die is not None:
                play.feed(die)
            pick = play.it(CY, LAMP_CH)
            self.arun(chooser.select.callback(pick))
            return pick

        refused = heal("Medicine", 2)                               # Medicine on the dying: First Aid first
        self.assertIn("First Aid comes first", play.text_of(refused.response.calls[0]))
        self.assertEqual(self.values(self.bob_id)[0], 0)
        (args, kw), = heal("First Aid").followup.calls              # stabilised: 1 hit point, the hourly button
        self.assertIn("next round", args[0])
        self.assertNotIn("a second try is a pushed roll", args[0])
        self.assertEqual((self.values(self.bob_id)[0], self.states()),
                         (1, ["major_wound", "stabilised", "unconscious_zero"]))
        from cocbot.campaigns.sanity_day import begin_day
        begin_day(self.reader, KEEPER, self.lamp)
        play.feed(0, 9)                                             # 90 against CON 55: the hourly roll fails
        i = play.it(BOB, LAMP_CH, message=Message())
        self.arun(kw["view"].con_button.callback(i))
        self.assertEqual((self.values(self.bob_id)[0], self.states()), (0, ["dying", "major_wound", "unconscious_zero"]))
        heal("First Aid")
        # Losing the temporary HP and stabilising again did not change the injury date.
        self.assertIn("needs Hard", play.text_of(heal("Medicine", tens=4).response.calls[0]))
        self.assertEqual(self.values(self.bob_id)[0], 1)
        heal("Medicine", 2)                                         # 1D3 = 2: treated, no longer stabilised
        self.assertEqual((self.values(self.bob_id)[0], self.states()), (3, ["major_wound"]))

        # After another injury the day rolls over. A Regular success cannot heal it.
        self.hit("-1")
        begin_day(self.reader, KEEPER, self.lamp)
        self.assertIn("one-hour", play.text_of(heal("First Aid").response.calls[0]))
        self.assertIn("needs Hard", play.text_of(heal("Medicine", tens=4).response.calls[0]))
        self.assertEqual(self.values(self.bob_id)[0], 2)
        heal("Medicine", 3)
        self.assertEqual((self.values(self.bob_id)[0], self.states()), (5, ["major_wound"]))


if __name__ == "__main__":
    unittest.main()
