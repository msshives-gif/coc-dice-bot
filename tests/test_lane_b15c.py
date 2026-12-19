"""Batch fifteen C: the quick-fire skill step of a Pulp hero (Pulp Cthulhu p. 41; cocbot.pulp.quick_skills)."""
import unittest

from cocbot import specializations as specs
from cocbot.characters.service import InvestigatorService
from cocbot.occupations.rules import occupation_skills, pick_positions
from cocbot.occupations.service import BatchRejected, CreationService, QuickRejected, load_picks, load_points
from cocbot.pulp.service import PulpService
from tests.helpers import fresh_db

ALICE = 111111111111111111
QUICK = {"STR": "80", "CON": "70", "SIZ": "60", "DEX": "90", "APP": "60", "INT": "50", "POW": "50", "EDU": "40",
         "LUCK": "50"}
OTHERS = {k: (None, 20) for k in ("dodge", "stealth", "listen", "psychology", "spot_hidden")}


def codes(msgs):
    return [getattr(m, "code", None) for m in msgs]


class QuickFireSkillsTests(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()
        self.addCleanup(self.conn.close)
        self.inv, self.svc = InvestigatorService(self.conn), CreationService(self.conn)

    def hero(self, occupation, chars=QUICK):
        i = self.inv.create(ALICE, "Ada", "pulp").id
        PulpService(self.conn).set_archetype(ALICE, i, "adventurer", "DEX")
        self.inv.set_characteristics(ALICE, i, chars)
        self.inv.update_bio(ALICE, i, age=30)
        PulpService(self.conn).set_creation_talents(ALICE, i, ["keen_vision", "lucky"])
        self.svc.set_occupation(ALICE, i, occupation)
        occ = self.svc.occupation_of(self.inv.get(ALICE, i))
        for s, p in pick_positions(occ):
            opts = self.svc.pick_options(self.inv.get(ALICE, i), s, p)
            self.svc.set_pick(ALICE, i, s, p, next(o for o in opts if not specs.is_family(o)))
        keys = occupation_skills(occ, load_picks(self.conn, i))
        return i, [k for k in keys if k != "credit_rating"]

    def review(self, i):
        return self.svc.check_for(self.inv.get(ALICE, i))

    def test_the_values_go_once_each_to_the_occupation_and_review_checks_them(self):
        """The nine values set the skills straight (outside the formula's points), each once; ordinary occupation
        points are refused; the five +20s are interest; a change of occupation clears the values."""
        i, eight = self.hero("pulp_athlete")
        self.assertIn("b15c_err_unassigned", codes(self.review(i).errors))
        values = dict(zip(eight, (80, 70, 70, 60, 60, 50, 50, 50)), credit_rating=40)
        self.svc.set_quick_skills(ALICE, i, values)
        self.assertEqual({k: self.inv.get(ALICE, i).skills.get(k) for k in values}, values)
        with self.assertRaises(QuickRejected) as refused:           # a second 80
            self.svc.set_quick_skills(ALICE, i, {eight[1]: 80})
        self.assertEqual(codes(refused.exception.result.errors), ["b15c_err_unfit"])
        with self.assertRaises(BatchRejected) as refused:           # occupation points of the formula
            self.svc.allocate_batch(ALICE, i, {eight[0]: (5, None)})
        self.assertEqual(codes(refused.exception.result.errors), ["b15c_occ_by_form"])
        self.svc.allocate_batch(ALICE, i, OTHERS)
        c = self.review(i)
        self.assertEqual((c.errors, c.unspent), ([], (0, 0)))
        self.svc.set_occupation(ALICE, i, "pulp_hobo", force=True)
        self.assertFalse(any(o for o, _ in load_points(self.conn, i).values()))

    def test_a_credit_rating_below_forty_shares_the_rest(self):
        """Hobo (Credit Rating 0-5): Credit Rating sits in its range and what it leaves of 40 goes on the eight."""
        i, eight = self.hero("pulp_hobo")
        values = dict(zip(eight, (80, 70, 70, 60, 60, 50, 50, 50)), credit_rating=5)
        self.svc.set_quick_skills(ALICE, i, values)
        self.assertIn("b15c_err_spare", codes(self.review(i).errors))
        self.svc.set_quick_skills(ALICE, i, {eight[0]: 115})          # 80 + the 35 Credit Rating leaves
        self.assertEqual([c for c in codes(self.review(i).errors) if c.startswith("b15c")], [])
