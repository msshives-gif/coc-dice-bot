"""/check target resolution against the invoking player's investigator."""
import unittest

from cocbot.characters.check_target import CheckTargetError, resolve_check_target
from cocbot.characters.service import InvestigatorService
from tests.helpers import fresh_db

ALICE, BOB, CAROL = "1001", "1002", "1003"
GUILD = 42
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}


class CheckTargetTests(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()
        svc = InvestigatorService(self.conn)
        a = svc.create(ALICE, "Ada")
        svc.set_characteristics(ALICE, a.id, FULL)
        svc.set_skill(ALICE, a.id, "spot hidden", 75)
        svc.select(ALICE, a.id, GUILD)
        b = svc.create(BOB, "Bram")
        svc.set_characteristics(BOB, b.id, {**FULL, "DEX": 40})
        svc.set_skill(BOB, b.id, "spot hidden", 30)
        svc.select(BOB, b.id, GUILD)

    def tearDown(self):
        self.conn.close()

    def r(self, user, text, guild=GUILD):
        return resolve_check_target(self.conn, user, guild, text)

    def test_targets_with_a_selected_investigator(self):
        with self.subTest("trained skill per player"):
            self.assertEqual(self.r(ALICE, "Spot Hidden").value, 75)
            self.assertEqual(self.r(BOB, "spot hidden").value, 30)
            t = self.r(ALICE, "侦查")
            self.assertEqual((t.value, t.label, t.detail), (75, "侦查", "trained"))
        with self.subTest("untrained uses base"):
            t = self.r(ALICE, "listen")
            self.assertEqual((t.value, t.detail, t.base_value), (20, "base", 20))
        with self.subTest("derived skill uses investigator"):
            self.assertEqual(self.r(ALICE, "dodge").value, 35)
            self.assertEqual(self.r(BOB, "Dodge").value, 20)
            self.assertEqual(self.r(ALICE, "language_own").value, 75)
        with self.subTest("characteristics and resources"):
            self.assertEqual(self.r(ALICE, "STR").value, 60)
            self.assertEqual(self.r(ALICE, "力量").label, "力量")
            self.assertEqual(self.r(ALICE, "luck").value, 50)
            self.assertEqual(self.r(ALICE, "SAN").value, 45)
            self.assertEqual(self.r(BOB, "dex").value, 40)

    def test_targets_without_a_selection(self):
        with self.subTest("no active investigator"):
            t = self.r(CAROL, "spot hidden")
            self.assertEqual(t.value, 25)
            self.assertIn("no active investigator", t.detail)
            with self.assertRaises(CheckTargetError):
                self.r(CAROL, "dodge")
            with self.assertRaises(CheckTargetError):
                self.r(CAROL, "STR")
        with self.subTest("other guild without selection"):
            # Alice selected only for GUILD; elsewhere she has no active investigator
            self.assertIn("no active investigator", self.r(ALICE, "spot hidden", guild=7).detail)

    def test_numeric_and_invalid_targets(self):
        with self.subTest("numeric independent of character"):
            for user in (ALICE, CAROL):
                t = self.r(user, "999")
                self.assertEqual((t.value, t.kind, t.investigator), (999, "numeric", None))
            for bad in ("0", "1000"):
                with self.assertRaises(CheckTargetError):
                    self.r(CAROL, bad)
        with self.subTest("unknown"):
            with self.assertRaises(CheckTargetError):
                self.r(ALICE, "basket weaving")
            with self.assertRaises(CheckTargetError):
                self.r(ALICE, "   ")

    def test_own_language_name_is_not_taken_over_by_another_players_skill(self):
        # Bob's custom skill "English" must not change what Alice's own language "English" rolls
        svc = InvestigatorService(self.conn)
        alice = svc.active(ALICE, GUILD)
        svc.set_skill(ALICE, alice.id, "Language (Own) (English)", 80)
        bob = svc.active(BOB, GUILD)
        svc.set_skill(BOB, bob.id, "Custom skill (English)", 30, base=10)
        t = self.r(ALICE, "English")
        self.assertEqual((t.key, t.value), ("language_own", 80))

    def test_untrained_specialization_whoever_else_has_it(self):
        """(KRB pp. 54, 66-67): a specialization no sheet names rolls at its family's base (Survival 10,
        Language 1), the same before, while and after another player holds it."""
        svc = InvestigatorService(self.conn)
        bram = svc.active(BOB, GUILD)
        for step in ("before", "held", "cleared"):
            if step == "held":
                svc.set_skill(BOB, bram.id, "Survival (Sea)", 50)
            elif step == "cleared":
                svc.set_skill(BOB, bram.id, "Survival (Sea)", None)
            with self.subTest(step):
                t = self.r(ALICE, "Survival (Sea)")
                self.assertEqual((t.value, t.detail, t.label), (10, "base", "Survival (Sea)"))
                self.assertEqual(self.r(ALICE, "Language (French)").value, 1)


if __name__ == "__main__":
    unittest.main()
