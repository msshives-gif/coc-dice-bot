"""Lane B2: Pulp actions at the table (docs/PULP.md 2.2-2.6, 2.9, 2.15, 2.16, 3.x).

Expected values are the book's worked examples (pages cited; rules as listed in docs/PULP.md)
and the formulas in docs/PULP.md; every action sits beside a control (a standard 7e hero,
a campaign rule turned off, a replayed request_id, not enough Luck).
"""
import sqlite3
import unittest

from cocbot.campaigns.service import CampaignService, Forbidden
from cocbot.characters.service import InvalidState, InvestigatorService, NotFound, ValidationError
from cocbot.pulp import rules as R
from cocbot.pulp.service import PulpService
from tests.helpers import SeqRandom, fresh_db

KEEPER, ALICE, BOB, CAROL = "100", "1001", "1002", "1003"
GUILD, CH, CH_OUT = 42, 5001, 5999
# Pulp HP (55+65)/5 = 24; Luck 50
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}


# --- pure rules (item 5) --------------------------------------------------------------------------

class RuleTests(unittest.TestCase):
    def test_p61_halving_sanity_loss(self):
        self.assertEqual(R.halve_sanity_loss(8), (16, 4))          # p. 61 example
        self.assertEqual(R.halve_sanity_loss(20), (40, 10))        # plan.md example
        self.assertEqual(R.resilient(10, 5), (5, 5))               # Resilient 5 more for 5
        self.assertEqual(R.halve_sanity_loss(7), (14, 3))          # assumption: odd loss rounds down
        with self.assertRaises(ValueError):
            R.resilient(4, 5)

    def test_p61_staying_conscious(self):
        self.assertEqual([R.stay_conscious_cost(n) for n in (1, 2, 3, 4)], [1, 2, 4, 8])
        self.assertEqual(sum(R.stay_conscious_cost(n) for n in (1, 2, 3)), 7)   # three rounds: 1+2+4

    def test_p62_luck_recovery(self):
        r = R.luck_recovery(4, SeqRandom([36, 3, 7]))               # roll 36 above Luck 4: 2D10+10
        self.assertEqual((r.roll, r.beat_luck, r.dice, r.gain, r.luck_after), (36, True, (3, 7), 20, 24))
        r = R.luck_recovery(36, SeqRandom([36, 4]))                 # equal is not above: 1D10+5
        self.assertEqual((r.beat_luck, r.dice, r.gain, r.luck_after), (False, (4,), 9, 45))
        r = R.luck_recovery(36, SeqRandom([36, 4, 6]), lucky=True)  # Lucky +1D10 (p. 26)
        self.assertEqual((r.lucky_die, r.gain, r.luck_after), (6, 15, 51))
        r = R.luck_recovery(95, SeqRandom([99, 10, 10]))
        self.assertEqual((r.gain, r.luck_after, r.applied), (30, 99, 4))   # never above 99

    def test_p66_wounds(self):
        self.assertEqual(R.wound_outcome(22, 8, 18).outcome, "dying")       # Jack, p. 66
        self.assertEqual(R.wound_outcome(22, 8, 22).outcome, "dead")
        self.assertEqual(R.wound_outcome(34, 17, 19).outcome, "dying")      # plan.md example
        self.assertEqual(R.wound_outcome(22, 8, 8).outcome, "unconscious")  # under half, reaches 0
        self.assertEqual(R.wound_outcome(22, 20, 11).outcome, "con_roll")   # half, still above 0
        self.assertEqual(R.wound_outcome(22, 20, 10).outcome, "hurt")
        self.assertEqual(R.wound_outcome(23, 20, 11).outcome, "hurt")       # 11 is under half of 23
        self.assertEqual(R.wound_outcome(23, 20, 12).hp_after, 8)

    def test_healing(self):
        """docs/PULP.md 2.15 (pp. 37-38, 66)."""
        self.assertEqual(R.healing("first_aid", SeqRandom([3])).amount, 3)
        self.assertEqual(R.healing("medicine", SeqRandom([2])).dice, (2,))
        self.assertEqual(R.healing("medicine", extreme=True).amount, 4)
        self.assertEqual(R.healing("natural").amount, 2)
        self.assertEqual(R.healing("natural", quick_healer=True).amount, 3)
        self.assertEqual(R.healing("natural", medicine_success=True).amount, 3)
        self.assertEqual(R.healing("natural", quick_healer=True, medicine_success=True).amount, 4)   # assumption

    def test_fixed_costs(self):
        self.assertEqual((R.SCRATCH_COST, R.AVOID_DEATH_MIN, R.FUMBLE_COST), (20, 30, 10))    # pp. 61, 67
        self.assertEqual((R.avoid_death_eligible(29), R.avoid_death_eligible(30)), (False, True))

    def test_roll_table(self):
        """tables.json: insane talents 19-20 (p. 77), real-time bout 6 (p. 75)."""
        self.assertEqual(R.roll_table("insane_talents", SeqRandom([20])).entry.name, "Insane skill augmentation")
        self.assertEqual(R.roll_table("bout_real_time", SeqRandom([6])).entry.name, "Flee in panic")
        with self.assertRaises(ValueError):
            R.roll_table("nope", SeqRandom([1]))

    def test_check_modifiers(self):
        """plan.md: unconditional talent bonus dice apply, situational ones are reminders."""
        self.assertEqual(R.check_modifiers(["keen_vision", "night_vision"], "skill", "spot_hidden"),
                         (1, ("keen_vision",), ("night_vision",)))
        self.assertEqual(R.check_modifiers(["endurance"], "characteristic", "CON"), (1, ("endurance",), ()))
        self.assertEqual(R.check_modifiers(["power_lifter"], "characteristic", "STR"), (0, (), ("power_lifter",)))
        self.assertEqual(R.check_modifiers(["keen_vision"], "skill", "listen"), (0, (), ()))
        self.assertEqual(R.check_modifiers(["keen_vision"], "numeric", None), (0, (), ()))
        # lane T3: an insane talent's roll benefit is shown at its roll (manual, never an automatic die)
        self.assertEqual(R.check_modifiers(["insane_strength"], "characteristic", "STR"), (0, (), ("insane_strength",)))


# --- service (items 6, 7) ---------------------------------------------------------------------------

class Base(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()
        self.inv = InvestigatorService(self.conn)
        self.camps = CampaignService(self.conn)
        self.svc = PulpService(self.conn)
        self.ada = self.ready(ALICE, "Ada", "pulp")
        self.bram = self.ready(BOB, "Bram", "coc7e")

    def tearDown(self):
        self.conn.close()

    def ready(self, user, name, ruleset, talents=()):
        inv = self.inv.create(user, name, ruleset=ruleset)
        self.inv.set_characteristics(user, inv.id, FULL)
        if talents:
            self.svc.set_creation_talents(user, inv.id, list(talents), allowed=len(talents))
        inv = self.inv.finalize(user, inv.id)
        self.inv.select(user, inv.id, everywhere=True)
        return inv

    def personal(self, user, inv):
        return self.inv.get(user, inv.id)

    def events(self):
        return self.conn.execute("SELECT kind, luck_before, luck_after, hp_before, hp_after, campaign_id "
                                 "FROM pulp_events ORDER BY event_id").fetchall()

    def campaign(self, **rules):
        camp = self.camps.create(KEEPER, "Pulp night", channel_id=CH, guild_id=GUILD)
        self.camps.set_rules(KEEPER, camp.id, **{"ruleset": "pulp", **rules})
        return camp

    def seat(self, camp, user, inv):
        self.camps.invite(KEEPER, camp.id, user)
        self.assertEqual(self.camps.join(user, camp.id, inv.id), "active")


class PersonalActionTests(Base):
    def test_scratch(self):
        """p. 61: 20 Luck for 1D6 hit points, not above the maximum."""
        self.inv.set_resources(ALICE, self.ada.id, hp=10)
        r = self.svc.scratch(ALICE, SeqRandom([4]), guild_id=GUILD, request_id="r1")
        self.assertEqual((r.luck_before, r.luck_after, r.luck_cost, r.hp_before, r.hp_after, r.hp_max, r.dice),
                         (50, 30, 20, 10, 14, 24, (4,)))
        hero = self.personal(ALICE, self.ada)
        self.assertEqual((hero.luck, hero.hp), (30, 14))
        again = self.svc.scratch(ALICE, SeqRandom([6]), guild_id=GUILD, request_id="r1")      # replay
        self.assertTrue(again.replayed)
        self.assertEqual((again.luck_after, again.hp_after, again.event_id), (30, 14, r.event_id))
        self.assertEqual(len(self.events()), 1)
        self.inv.set_resources(ALICE, self.ada.id, hp=22)
        self.assertEqual(self.svc.scratch(ALICE, SeqRandom([6])).hp_after, 24)                 # capped
        with self.assertRaises(InvalidState):                                                  # Luck 10 < 20
            self.svc.scratch(ALICE, SeqRandom([6]))
        self.assertEqual((self.personal(ALICE, self.ada).luck, len(self.events())), (10, 2))   # nothing changed

    def test_standard_7e_hero_is_refused(self):
        for call in (lambda: self.svc.scratch(BOB, SeqRandom([1])), lambda: self.svc.ignore_fumble(BOB),
                     lambda: self.svc.stay_conscious(BOB, 1), lambda: self.svc.recover_luck(BOB, SeqRandom([1, 1]))):
            with self.assertRaises(InvalidState) as e:
                call()
            self.assertEqual(e.exception.args[0].code, "pulp_rules_off")
        self.assertEqual((self.personal(BOB, self.bram).luck, self.events()), (50, []))

    def test_no_hero(self):
        with self.assertRaises(NotFound):
            self.svc.ignore_fumble(CAROL)

    def test_avoid_death(self):
        """p. 61: all Luck, at least 30, regain 1D6+1 hit points."""
        self.inv.set_resources(ALICE, self.ada.id, hp=0, luck=29)
        with self.assertRaises(InvalidState):
            self.svc.avoid_death(ALICE, SeqRandom([3]))
        self.inv.set_resources(ALICE, self.ada.id, luck=30)
        r = self.svc.avoid_death(ALICE, SeqRandom([3]))
        self.assertEqual((r.luck_before, r.luck_after, r.hp_before, r.hp_after, r.heal), (30, 0, 0, 4, 4))

    def test_ignore_fumble_outside_campaigns_costs_10(self):
        """p. 61."""
        self.assertEqual(self.svc.ignore_fumble(ALICE).luck_after, 40)

    def test_halve_sanity(self):
        """p. 61: loss 8 costs 16 and becomes 4; loss 20 costs 40, becomes 10, Resilient 5 more for 5."""
        r = self.svc.halve_sanity(ALICE, 8)
        self.assertEqual((r.luck_cost, r.sanity_loss, r.sanity_loss_after, r.halved), (16, 8, 4, True))
        self.assertEqual(self.personal(ALICE, self.ada).san, 45)                  # Sanity itself is not changed
        with self.assertRaises(InvalidState):
            self.svc.halve_sanity(ALICE, 20, use_resilient=5)                     # no Resilient talent
        carol = self.ready(CAROL, "Cora", "pulp", talents=["resilient", "keen_vision"])
        self.inv.set_resources(CAROL, carol.id, luck=45)
        r = self.svc.halve_sanity(CAROL, 20, use_resilient=5)
        self.assertEqual((r.luck_cost, r.sanity_loss_after, r.resilient_points, r.luck_after), (45, 5, 5, 0))
        self.inv.set_resources(CAROL, carol.id, luck=44)
        with self.assertRaises(InvalidState):
            self.svc.halve_sanity(CAROL, 20, use_resilient=5)                     # one short: nothing changes
        self.assertEqual(self.personal(CAROL, carol).luck, 44)
        with self.assertRaises(ValidationError):
            self.svc.halve_sanity(CAROL, 4, use_resilient=3)                      # only 2 left after halving

    def test_stay_conscious(self):
        """p. 61: three rounds cost 1+2+4."""
        luck = [self.svc.stay_conscious(ALICE, n).luck_after for n in (1, 2, 3)]
        self.assertEqual(luck, [49, 47, 43])

    def test_talent_spend(self):
        """talents.json luck_cost: Tough Guy 10 (p. 24); Resilient is 1:1, not a fixed cost."""
        carol = self.ready(CAROL, "Cora", "pulp", talents=["tough_guy", "resilient"])
        self.assertEqual(self.svc.talent_spend(CAROL, "tough_guy").luck_after, 40)
        with self.assertRaises(InvalidState):
            self.svc.talent_spend(CAROL, "resilient")
        with self.assertRaises(InvalidState):
            self.svc.talent_spend(ALICE, "tough_guy")                              # not held
        self.assertEqual(self.personal(CAROL, carol).luck, 40)

    def test_recover_luck(self):
        """p. 62: Luck 4, roll 36 gains 2D10+10."""
        self.inv.set_resources(ALICE, self.ada.id, luck=4)
        r = self.svc.recover_luck(ALICE, SeqRandom([36, 3, 7]))
        self.assertEqual((r.recovery_roll, r.recovery_beat_luck, r.recovery_dice, r.luck_gain, r.luck_after, r.luck_cost),
                         (36, True, (3, 7), 20, 24, 0))
        self.assertEqual(self.personal(ALICE, self.ada).luck, 24)

    def test_request_id_reused_for_another_action(self):
        self.svc.ignore_fumble(ALICE, request_id="x")
        with self.assertRaises(InvalidState):
            self.svc.stay_conscious(ALICE, 1, request_id="x")
        with self.assertRaises(InvalidState):
            self.svc.ignore_fumble(BOB, request_id="x")                             # someone else's id
        self.assertEqual(self.personal(ALICE, self.ada).luck, 40)

    def test_events_are_append_only(self):
        self.svc.ignore_fumble(ALICE)
        with self.assertRaises(sqlite3.DatabaseError):
            self.conn.execute("UPDATE pulp_events SET luck_after=99")
        with self.assertRaises(sqlite3.DatabaseError):
            self.conn.execute("DELETE FROM pulp_events")
        self.conn.rollback()
        self.inv.archive(ALICE, self.ada.id)
        self.inv.delete(ALICE, self.ada.id)                                          # reference becomes NULL
        self.assertEqual(self.conn.execute("SELECT investigator_id, kind FROM pulp_events").fetchall()[0][:],
                         (None, "ignore_fumble"))


class CampaignActionTests(Base):
    def setUp(self):
        super().setUp()
        self.camp = self.campaign()
        self.seat(self.camp, ALICE, self.ada)

    def campaign_values(self, inv):
        return self.conn.execute("SELECT luck, hp FROM campaign_investigators WHERE investigator_id=?",
                                 (inv.id,)).fetchone()

    def test_scratch_uses_campaign_values_and_is_audited(self):
        self.camps.adjust(KEEPER, self.camp.id, self.ada.id, {"hp": 10}, confirmed=True)
        r = self.svc.scratch(ALICE, SeqRandom([5]), guild_id=GUILD, channel_id=CH)
        self.assertEqual((r.campaign_id, r.luck_after, r.hp_before, r.hp_after), (self.camp.id, 30, 10, 15))
        self.assertEqual(tuple(self.campaign_values(self.ada)), (30, 15))
        hero = self.personal(ALICE, self.ada)
        self.assertEqual((hero.luck, hero.hp), (50, 24))                            # personal sheet untouched
        evs = self.camps.history(KEEPER, self.camp.id, self.ada.id, limit=2)
        self.assertEqual(sorted((e.kind, e.field, e.old_value, e.new_value, e.ref_id) for e in evs),
                         [("pulp_hp", "hp", "10", "15", r.event_id), ("pulp_scratch", "luck", "50", "30", r.event_id)])
        self.assertFalse(any(e.revertible for e in evs))
        # outside the campaign channel the same player acts on the personal sheet
        self.assertIsNone(self.svc.ignore_fumble(ALICE, guild_id=GUILD, channel_id=CH_OUT).campaign_id)
        self.assertEqual(self.personal(ALICE, self.ada).luck, 40)

    def test_campaign_rules_decide(self):
        """docs/PULP.md 2.20: optional limits are campaign rules."""
        self.camps.set_rules(KEEPER, self.camp.id, pulp_fumble_cost=25)
        self.assertEqual(self.svc.ignore_fumble(ALICE, channel_id=CH).luck_cost, 25)
        self.camps.set_rules(KEEPER, self.camp.id, pulp_fumble_cost=0, pulp_avoid_death=False, pulp_halve_san=False)
        with self.assertRaises(InvalidState):
            self.svc.ignore_fumble(ALICE, channel_id=CH)
        with self.assertRaises(InvalidState):
            self.svc.avoid_death(ALICE, SeqRandom([1]), channel_id=CH)
        with self.assertRaises(InvalidState):
            self.svc.halve_sanity(ALICE, 8, channel_id=CH)
        self.assertEqual(tuple(self.campaign_values(self.ada))[0], 25)               # nothing else changed

    def test_resilient_alone_when_halving_is_off(self):
        carol = self.ready(CAROL, "Cora", "pulp", talents=["resilient", "keen_vision"])
        self.seat(self.camp, CAROL, carol)
        self.camps.set_rules(KEEPER, self.camp.id, pulp_halve_san=False)
        r = self.svc.halve_sanity(CAROL, 20, use_resilient=5, channel_id=CH)
        self.assertEqual((r.halved, r.luck_cost, r.sanity_loss_after), (False, 5, 15))

    def test_non_participants_cannot_change_personal_sheets_from_a_campaign_channel(self):
        """Dispatcher decision (A7 rejected): a Keeper or non-member in a campaign channel is refused."""
        carol = self.ready(CAROL, "Cora", "pulp")
        keeper_hero = self.ready(KEEPER, "Kit", "pulp")
        for user in (CAROL, KEEPER):
            with self.subTest(user=user), self.assertRaises(InvalidState) as e:
                self.svc.ignore_fumble(user, guild_id=GUILD, channel_id=CH)
            self.assertEqual(e.exception.args[0].code, "pulp_campaign_channel")
        with self.assertRaises(InvalidState):
            self.svc.recover_luck(CAROL, SeqRandom([1, 1]), channel_id=CH)
        self.assertEqual((self.personal(CAROL, carol).luck, self.personal(KEEPER, keeper_hero).luck), (50, 50))
        self.assertEqual(self.events(), [])
        self.assertEqual(self.svc.ignore_fumble(CAROL, guild_id=GUILD, channel_id=CH_OUT).luck_after, 40)   # control

    def test_standard_campaign_refuses_a_pulp_hero(self):
        """B1 regime rule: the campaign's rule profile decides roll rules (here: no Pulp spends)."""
        # FX3: with a Pulp participant the switch needs other rulesets allowed in the same change
        self.camps.set_rules(KEEPER, self.camp.id, ruleset="coc7e", allow_other_ruleset=True)
        with self.assertRaises(InvalidState):
            self.svc.ignore_fumble(ALICE, channel_id=CH)

    def test_recovery_is_the_keepers(self):
        """p. 62 recovery for every participant at once; a player cannot run or re-roll it."""
        carol = self.ready(CAROL, "Cora", "pulp", talents=["lucky", "keen_vision"])
        self.seat(self.camp, CAROL, carol)
        self.camps.adjust(KEEPER, self.camp.id, self.ada.id, {"luck": 4}, confirmed=True)
        with self.assertRaises(Forbidden):
            self.svc.recover_luck(ALICE, SeqRandom([36, 3, 7]), channel_id=CH)
        with self.assertRaises(Forbidden):
            self.svc.recover_luck_campaign(ALICE, self.camp.id, SeqRandom([36, 3, 7]))
        # Ada: 36 > 4 -> 3+7+10 = 20 -> 24; Cora: 36 <= 50 -> 4+5 = 9, Lucky +6 -> 65
        rec = self.svc.recover_luck_campaign(KEEPER, self.camp.id, SeqRandom([36, 3, 7, 36, 4, 6]), request_id="s1")
        self.assertEqual([(r.investigator_id, r.luck_before, r.luck_after) for r in rec.results],
                         [(self.ada.id, 4, 24), (carol.id, 50, 65)])
        self.assertEqual(rec.results[1].lucky_die, 6)
        again = self.svc.recover_luck_campaign(KEEPER, self.camp.id, SeqRandom([99, 9, 9, 99, 9, 9, 9]), request_id="s1")
        self.assertTrue(again.replayed)
        self.assertEqual([r.luck_after for r in again.results], [24, 65])
        self.assertEqual((self.campaign_values(self.ada)[0], self.campaign_values(carol)[0]), (24, 65))
        self.assertEqual(len(self.events()), 3)       # two participants + the campaign-level request row (FX13)


if __name__ == "__main__":
    unittest.main()
