"""Pulp actions at the table (docs/PULP.md 2.2-2.6, 2.9, 2.15, 2.16, 3.x).

Expected values are the book's worked examples (pages cited; rules as listed in docs/PULP.md)
and the formulas in docs/PULP.md; every action sits beside a control (a standard 7e hero,
a campaign rule turned off, a replayed request_id, not enough Luck).
"""
import unittest

from cocbot.campaigns.membership import Forbidden
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import InvestigatorService
from cocbot.errors import InvalidState, ValidationError
from cocbot.pulp import rules as R
from cocbot.pulp.service import PulpService
from tests.helpers import SeqRandom, fresh_db

KEEPER, ALICE, BOB, CAROL = "100", "1001", "1002", "1003"
GUILD, CH, CH_OUT = 42, 5001, 5999
# Pulp HP (55+65)/5 = 24; Luck 50
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}


# --- pure rules --------------------------------------------------------------------------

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


# --- service ----------------------------------------------------------------------------------------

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
        self.assertEqual(self.personal(ALICE, self.ada).san, 41)                  # the remaining 4 subtracted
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

    def test_recover_luck_standard_7e(self):
        """Keeper Rulebook p. 99: above current Luck gains 1D10, equal or under nothing; never past 99."""
        cora = self.ready(CAROL, "Cora", "coc7e")
        self.inv.set_resources(CAROL, cora.id, luck=40)
        r = self.svc.recover_luck(CAROL, SeqRandom([41, 6]))
        self.assertEqual((r.recovery_rule, r.recovery_beat_luck, r.recovery_dice, r.luck_after), ("coc7e", True, (6,), 46))
        r = self.svc.recover_luck(CAROL, SeqRandom([46, 9]))                       # equal: no die rolled, no gain
        self.assertEqual((r.recovery_beat_luck, r.recovery_dice, r.luck_gain, r.luck_after), (False, (), 0, 46))
        self.inv.set_resources(CAROL, cora.id, luck=95)
        self.assertEqual(self.svc.recover_luck(CAROL, SeqRandom([100, 9])).luck_after, 99)
        self.assertEqual(self.personal(CAROL, cora).luck, 99)


class CampaignActionTests(Base):
    def setUp(self):
        super().setUp()
        self.camp = self.campaign()
        self.seat(self.camp, ALICE, self.ada)

    def campaign_values(self, inv):
        return self.conn.execute("SELECT luck, hp_current FROM investigators WHERE investigator_id=?",
                                 (inv.id,)).fetchone()

    def test_scratch_uses_campaign_values_and_is_audited(self):
        self.camps.adjust(KEEPER, self.camp.id, self.ada.id, {"hp": 10}, confirmed=True)
        r = self.svc.scratch(ALICE, SeqRandom([5]), guild_id=GUILD, channel_id=CH)
        self.assertEqual((r.campaign_id, r.luck_after, r.hp_before, r.hp_after), (self.camp.id, 30, 10, 15))
        self.assertEqual(tuple(self.campaign_values(self.ada)), (30, 15))
        evs = self.camps.history(KEEPER, self.camp.id, self.ada.id, limit=2)
        self.assertEqual(sorted((e.kind, e.field, e.old_value, e.new_value, e.ref_id) for e in evs),
                         [("pulp_hp", "hp", "10", "15", r.event_id), ("pulp_scratch", "luck", "50", "30", r.event_id)])
        self.assertFalse(any(e.revertible for e in evs))
        # outside the campaign channel a participant's values do not change
        with self.assertRaises(InvalidState):
            self.svc.ignore_fumble(ALICE, guild_id=GUILD, channel_id=CH_OUT)
        self.assertEqual(self.personal(ALICE, self.ada).luck, 30)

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
        self.assertEqual(len(self.events()), 3)       # two participants + the campaign-level request row


if __name__ == "__main__":
    unittest.main()
