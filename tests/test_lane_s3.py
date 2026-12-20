"""Lane S3: standard 7e wounds in a campaign (cocbot.pulp.states.after_hp_std; Keeper Rulebook pp. 119-121). Bob, a
standard 7e investigator in Lamp: HP (CON 55 + SIZ 65) / 10 = 12, so half the maximum is 6. By hand: a hit of 5 is
regular damage; 6 is a Major Wound; 13 (more than 12) is death; 12 on an uninjured Bob is a Major Wound that reaches 0,
so dying; regular damage to 0 is Unconscious only, and to 0 with a Major Wound already marked is dying.
"""
import unittest

from tests import test_lane_rs as rs
from tests import test_pulp_discord_play as play
from tests.test_lane_nb import Message
from tests.test_lane_rs import BOB, KEEPER, LAMP_CH  # noqa: F401

CY = 888888888888888888


class LaneS3Tests(rs.RsBase):
    def states(self):
        return sorted(r[0] for r in self.q("SELECT state_key FROM campaign_conditions WHERE investigator_id=? AND "
                                           "removed_at IS NULL AND state_key IS NOT NULL", self.bob_id))

    def fresh(self, hp):
        self.reader.execute("UPDATE campaign_conditions SET removed_at='x' WHERE investigator_id=?", (self.bob_id,))
        self.reader.commit()
        self.put(iid=self.bob_id, hp=hp)

    def hit(self, typed):
        return self.kadjust("Bob", channel=LAMP_CH, hp=typed)

    def test_typed_hard_failure_can_pass_the_waiting_roll(self):
        self.fresh(12)
        self.hit("-12")
        play.feed(2, 4)  # 42 passes CON 55
        i = play.it(BOB, LAMP_CH)
        self.arun(self.bot.tree.get_command("check").callback(i, "CON", difficulty=play.choice("hard")))
        self.assertIn("read at Regular", play.text_of(i.response.calls[0]))
        self.assertIn("dying", self.states())
        self.fresh(12)
        self.kadjust("Bob", channel=LAMP_CH, san="-5")
        play.feed(5, 5, 3)  # 55 passes INT 80
        i = play.it(BOB, LAMP_CH)
        self.arun(self.bot.tree.get_command("check").callback(i, "INT", difficulty=play.choice("hard")))
        self.assertIn("temporarily insane", i.followup.calls[0][0][0])

    def test_each_kind_of_hit_sets_its_state(self):
        cases = [(12, ["-5"], []),
                 (12, ["-6"], ["major_wound"]),
                 (3, ["-3"], ["unconscious_zero"]),
                 (12, ["-6", "-6"], ["dying", "major_wound", "unconscious_zero"]),
                 (12, ["-13"], ["dead"]),
                 (12, ["-12"], ["dying", "major_wound", "unconscious_zero"]),
                 (0, ["-6"], ["dying", "major_wound", "unconscious_zero"]),     # a hit on one already at 0 is judged
                 (0, ["-13"], ["dead"])]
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

    def test_fx14x_a_carried_major_wound_owes_its_con_roll_once(self):
        """Fix run FX14X, X-2: Bob takes 7 of 12 (Major Wound), leaves before rolling CON and rejoins; two 1-point hits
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
        """B10 fix: reverting a later +1 put back the Major Wound the Keeper had removed by hand after it. Fix run X: the
        removal by hand is a later wound line, so the +1 is not reverted at all (newest first)."""
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvalidState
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
        """Fix run X (reviews F9 and F11): 12 then 13 on Bob; reverting the first hit while the killing one stands left
        him Dying at full hit points. It is refused, naming the later line; newest first leaves him whole and unmarked.
        The same for a First Aid and a failed hourly roll after the hit (by hand: 12 -> 0 -> 1 -> 0)."""
        from cocbot.campaigns.quick_adjust import keeper_adjust
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvalidState
        from cocbot.pulp.states_std import healing, stabilised_failed
        from apps.discord_bot.pulp_next import write_states
        self.fresh(12)
        self.hit("-12")
        self.hit("-13")
        first, second = (r[0] for r in self.q("SELECT event_id FROM campaign_events WHERE investigator_id=? AND "
                                              "kind IN ('resource', 'hp_hit') ORDER BY event_id", self.bob_id))
        with self.conn() as c:
            with self.assertRaises(InvalidState) as cm:
                CampaignService(c).revert(KEEPER, self.lamp, first)
        self.assertIn(f"#{second} ", str(cm.exception))
        self.assertIn("a hit of 13 at 0 HP", str(cm.exception))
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

    def test_the_consoles_hit_at_0_is_judged_in_7e(self):
        """The Keeper Console's Adjust judged a hit at 0 in Pulp only: in 7e it said nothing was changed."""
        from cocbot.campaigns.service import CampaignService
        self.fresh(0)
        with self.conn() as c:
            svc = CampaignService(c)
            self.assertEqual(svc.zero_hit(KEEPER, self.lamp, self.bob_id, {"hp": 0}, {"hp": 6}), 6)
            svc.adjust(KEEPER, self.lamp, self.bob_id, {"hp": 0}, confirmed=True, losses={"hp": 6})
        self.assertEqual(self.states(), ["dying", "major_wound", "unconscious_zero"])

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

    def test_failed_pushed_medicine_needs_the_keepers_ruling(self):
        from cocbot.campaigns.quick_adjust import keeper_adjust
        from cocbot.pulp.states_std import healing
        from tests.test_discord_layer import set_input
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
        pick = press(push.response.calls[0][2]["view"].fatal_button).response.calls[0][2]["view"]
        pick.select._values = [str(self.bob_id)]
        choice = press(pick.select).followup.calls[0][1]["view"]
        self.assertIn("stabilised", self.states())
        press(choice.die, KEEPER)
        self.assertIn("dead", self.states())
        self.assertNotIn("stabilised", self.states())
        self.assertEqual(self.values(self.bob_id)[0], 0)
        from cocbot.campaigns.service import CampaignService
        death = self.q("SELECT event_id FROM campaign_events WHERE kind='condition_add' AND new_value='Dead'")[0][0]
        CampaignService(self.reader).revert(KEEPER, self.lamp, death)
        self.assertEqual(self.values(self.bob_id)[0], 1)
        self.assertEqual(set(self.states()), {"major_wound", "unconscious_zero", "stabilised"})
        press(choice.other, KEEPER)
        self.assertTrue(self.q("SELECT 1 FROM campaign_events WHERE kind='fx17c2_spared'"))

    def test_dying_stabilised_treated(self):
        self.dying_patient_and_healer()

        def heal(skill, die=None):
            play.feed(0, 3)                                         # 30 against 60: a success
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
        play.feed(0, 9)                                             # 90 against CON 55: the hourly roll fails
        i = play.it(BOB, LAMP_CH, message=Message())
        self.arun(kw["view"].con_button.callback(i))
        self.assertEqual((self.values(self.bob_id)[0], self.states()), (0, ["dying", "major_wound", "unconscious_zero"]))
        heal("First Aid")
        heal("Medicine", 2)                                         # 1D3 = 2: treated, no longer stabilised
        self.assertEqual((self.values(self.bob_id)[0], self.states()), (3, ["major_wound"]))


if __name__ == "__main__":
    unittest.main()
