"""Lane X: experience packages (docs/PULP.md "Experience packages"). Two guards: taking a package lowers Sanity by
its kept roll and opens points only for its skills, with a "two of" group refusing a third; dropping it gives the
points and the Sanity back, and taking it again reuses the roll."""
import random
import unittest

from cocbot.characters.experience import ExperienceService, PackageRejected, taken
from cocbot.characters.service import InvestigatorService
from cocbot.mechanics import dice
from cocbot.occupations.service import CreationService
from tests.helpers import fresh_db

ALICE = "1001"
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 85, "LUCK": 50}


class ExperiencePackageTests(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()
        self.addCleanup(self.conn.close)
        self.addCleanup(dice.set_rng, dice.current_rng())
        dice.set_rng(random.Random(3))
        self.inv = InvestigatorService(self.conn)
        self.xp = ExperienceService(self.conn)
        self.id = self.inv.create(ALICE, "Ada").id
        self.inv.set_characteristics(ALICE, self.id, FULL)
        self.inv.update_bio(ALICE, self.id, age=30)
        CreationService(self.conn).set_occupation(ALICE, self.id, "police_detective")

    def test_taking_police_lowers_sanity_and_limits_points(self):
        hero = self.xp.take(ALICE, self.id, "police")
        roll = taken(self.conn, hero).roll["total"]
        self.assertTrue(1 <= roll <= 10)
        self.assertEqual(hero.san, 45 - roll)                   # POW 45, less the kept roll
        hero, _ = self.xp.allocate(ALICE, self.id, {"law": 20, "charm": 10, "persuade": 10})
        self.assertEqual((hero.skills["law"], hero.skills["charm"]), (25, 25))      # bases 5 and 15
        for refused in ({"fast_talk": 10}, {"accounting": 10}):  # a third of the two talking skills; off the list
            with self.assertRaises(PackageRejected):
                self.xp.allocate(ALICE, self.id, refused)
        self.assertEqual(CreationService(self.conn).check_for(hero).package_unspent, 20)

    def test_dropping_gives_points_and_sanity_back(self):
        first = taken(self.conn, self.xp.take(ALICE, self.id, "police")).roll
        self.xp.allocate(ALICE, self.id, {"law": 20})
        hero = self.xp.drop(ALICE, self.id)
        self.assertEqual((hero.san, hero.skills.get("law"), hero.experience_package), (45, None, None))
        again = self.xp.take(ALICE, self.id, "police")
        self.assertEqual(taken(self.conn, again).roll, first)    # the same roll, not a new one


if __name__ == "__main__":
    unittest.main()
