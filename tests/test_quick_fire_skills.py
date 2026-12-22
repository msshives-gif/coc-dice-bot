"""The quick-fire skill step of a Pulp hero (Pulp Cthulhu p. 41; cocbot.pulp.quick_skills)."""
import unittest

from cocbot import specializations as specs
from cocbot.characters.service import InvestigatorService
from cocbot.occupations.rules import occupation_skills, pick_positions
from cocbot.occupations.allocation import BatchRejected
from cocbot.occupations.service import CreationService, QuickRejected
from cocbot.occupations.choices import load_picks, load_points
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

    def hero(self, occupation, chars=QUICK, name="Ada"):
        i = self.inv.create(ALICE, name, "pulp").id
        PulpService(self.conn).set_archetype(ALICE, i, "adventurer", "DEX")
        self.inv.set_characteristics(ALICE, i, chars)
        self.inv.update_bio(ALICE, i, age=30)
        PulpService(self.conn).set_creation_talents(ALICE, i, ["keen_vision", "lucky"])
        self.svc.set_occupation(ALICE, i, occupation)
        occ = self.svc.occupation_of(self.inv.get(ALICE, i))
        for s, p in pick_positions(occ):
            opts = self.svc.pick_options(self.inv.get(ALICE, i), s, p)
            pick = next((o for o in opts if not specs.is_family(o)), None)
            self.svc.set_pick(ALICE, i, s, p, pick or specs.ensure(self.conn, opts[0], "French"))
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

    def test_a_high_base_takes_no_value_and_a_draft_holding_points_keeps_the_budgets(self):
        """Professor, EDU 90: Language (Own) cannot take even the 80. Gangster Boss (Credit
        Rating 60-95): 40 refused at the step.
        A draft on the array holding formula points keeps the budgets until its player switches."""
        i = self.inv.create(ALICE, "Prof", "pulp").id
        PulpService(self.conn).set_archetype(ALICE, i, "scholar")
        self.inv.set_characteristics(ALICE, i, dict(QUICK, EDU="90", DEX="40", STR="80"))
        self.svc.set_occupation(ALICE, i, "pulp_professor")
        self.svc.set_pick(ALICE, i, 1, 0, specs.ensure(self.conn, "language_foreign", "French"))
        for p, k in enumerate(("accounting", "acting", "anthropology", "appraise")):
            self.svc.set_pick(ALICE, i, 4, p, k)
        self.svc.set_quick_skills(ALICE, i, {"library_use": 70, "language_foreign__french": 70, "psychology": 60,
                                             "accounting": 60, "acting": 50, "anthropology": 50, "appraise": 50,
                                             "credit_rating": 40})
        c = self.review(i)
        self.assertEqual((c.quick.missing, c.quick.owed), ((80,), ()))
        with self.assertRaisesRegex(QuickRejected, "90.*80"):
            self.svc.set_quick_skills(ALICE, i, {"language_own": 80})
        g, _ = self.hero("pulp_gangster_boss")
        with self.assertRaises(QuickRejected) as refused:
            self.svc.set_quick_skills(ALICE, g, {"credit_rating": 40})
        self.assertEqual(codes(refused.exception.result.errors), ["credit_range"])
        a, eight = self.hero("pulp_athlete", name="Bea")
        self.conn.execute("INSERT INTO investigator_skill_points (investigator_id, skill_key, occupation_points, "
                          "interest_points) VALUES (?, ?, 35, 0), (?, 'listen', 0, 30)", (a, eight[0], a))
        self.conn.commit()                                          # a draft from before the step
        c = self.review(a)
        self.assertIsNone(c.quick)
        self.assertFalse([x for x in codes(c.errors) if x and x.startswith("b15c")])
        self.svc.allocate_batch(ALICE, a, {eight[0]: (40, None)})     # typing points never switches
        self.assertIsNone(self.review(a).quick)
        self.svc.switch_to_quick(ALICE, a)
        self.assertEqual((load_points(self.conn, a), self.review(a).quick is not None), ({}, True))

    def test_a_standard_quick_fire_draft_takes_its_own_books_values_after_age(self):
        """(Keeper Rulebook p. 48): a standard 7e draft on the standard array, judged as it was before
        the Age step, takes 70, 60, 60, 50, 50, 50, 40, 40, 40 and four +20s; a second 70 is refused."""
        from cocbot.pulp import quick_skills as QS
        i = self.inv.create(ALICE, "Ann", "coc7e", age=30).id
        self.inv.set_characteristics(ALICE, i, {"STR": "80", "CON": "70", "SIZ": "60", "DEX": "60", "APP": "50",
                                                "INT": "50", "POW": "50", "EDU": "40", "LUCK": "50"})
        self.inv.update_bio(ALICE, i, age=30)
        self.svc.set_occupation(ALICE, i, "accountant")
        self.assertIs(QS.method(self.inv.get(ALICE, i)), QS.STANDARD)
        occ = self.svc.occupation_of(self.inv.get(ALICE, i))
        for s, p in pick_positions(occ):
            opts = self.svc.pick_options(self.inv.get(ALICE, i), s, p)
            self.svc.set_pick(ALICE, i, s, p, next(o for o in opts if not specs.is_family(o)))
        eight = [k for k in occupation_skills(occ, load_picks(self.conn, i)) if k != "credit_rating"]
        with self.assertRaises(QuickRejected) as refused:
            self.svc.set_quick_skills(ALICE, i, {eight[0]: 70, eight[1]: 70})
        self.assertEqual(codes(refused.exception.result.errors), ["b15c_err_unfit"])
        self.svc.set_quick_skills(ALICE, i, dict(zip(eight, (70, 60, 60, 50, 50, 50, 40, 40)), credit_rating=40))
        self.svc.allocate_batch(ALICE, i, {k: (None, 20) for k in ("climb", "swim", "jump", "stealth")})
        c = self.review(i)
        self.assertEqual(([x for x in codes(c.errors) if x], c.quick.missing, c.unspent), ([], (), (0, 0)))

    def test_a_credit_rating_below_forty_shares_the_rest_and_reads_back_where_it_went(self):
        """A saved placement under base can carry Credit Rating's remainder. Review suggests moving it but
        still counts it towards the array and lets the old draft finish."""
        from cocbot.pulp import quick_skills as QS
        i = self.inv.create(ALICE, "Ann", "pulp").id
        PulpService(self.conn).set_archetype(ALICE, i, "scholar")
        self.inv.set_characteristics(ALICE, i, dict(QUICK, EDU="90", DEX="40"))
        self.inv.update_bio(ALICE, i, age=30)
        PulpService(self.conn).set_creation_talents(ALICE, i, ["keen_vision", "lucky"])
        self.svc.set_occupation(ALICE, i, "pulp_author")
        occ = self.svc.occupation_of(self.inv.get(ALICE, i))
        for s, p in pick_positions(occ):
            opts = self.svc.pick_options(self.inv.get(ALICE, i), s, p)
            pick = next((o for o in opts if not specs.is_family(o) and o != "language_own"), None)
            self.svc.set_pick(ALICE, i, s, p, pick or specs.ensure(self.conn, opts[0], "French"))
        eight = [k for k in occupation_skills(occ, load_picks(self.conn, i)) if k not in ("credit_rating", "language_own")]
        values = dict(zip(eight, (80, 70, 70, 60, 60, 50, 50)), credit_rating=30)
        self.svc.set_quick_skills(ALICE, i, values)
        self.assertFalse(self.review(i).errors)
        self.conn.execute("INSERT INTO investigator_quick_values VALUES (?, 'language_own', 60)", (i,))
        self.conn.commit()
        self.assertIn("fx17a3_move", codes(self.review(i).warnings))
        inv = self.inv.get(ALICE, i)
        self.assertEqual(QS.values_now(self.conn, inv, occ), dict(values, language_own=60))
        self.assertEqual([c for c in codes(self.review(i).errors) if c and c.startswith("b15c")], [])
        self.svc.allocate_batch(ALICE, i, {k: (None, 20) for k in ("climb", "swim", "jump", "stealth", "listen")})
        self.inv.finalize(ALICE, i, confirm_unspent=True)

    def test_only_values_that_cannot_raise_an_empty_skill_may_stay_unused(self):
        i, skills = self.hero("pulp_author", dict(QUICK, EDU="70", CON="40"))
        skills.remove("language_own")
        self.svc.set_quick_skills(ALICE, i, dict(zip(skills, (80, 70, 70, 60, 60, 50)), credit_rating=30))
        self.assertTrue(self.review(i).quick.owed)
        self.svc.set_quick_skills(ALICE, i, {skills[-1]: 50})
        self.assertEqual(self.review(i).quick.missing, (50,))
        self.inv.finalize(ALICE, i, confirm_unspent=True)
