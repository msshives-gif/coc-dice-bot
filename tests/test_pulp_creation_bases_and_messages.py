"""Mathematics base values and messages during Pulp character creation.

Expected values are the books': Mathematics 10 (Keeper Rulebook pp. 56, 75); no age adjustments for a
Pulp hero (Pulp Cthulhu p. 23); a Psychic Power talent gives a psychic skill to put points into
(Pulp Cthulhu pp. 25, 34).
"""
import unittest

from tests.helpers import fresh_db

ALICE = 111111111111111111
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 80, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}


class MathematicsBaseTests(unittest.TestCase):
    def test_mathematics_starts_at_ten_in_both_rulesets_and_other_sciences_at_one(self):
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.skill_bases import skill_bases
        conn = fresh_db()
        svc = InvestigatorService(conn)
        for ruleset in ("coc7e", "pulp"):
            inv = svc.set_characteristics(ALICE, svc.create(ALICE, "Ada " + ruleset, ruleset).id, FULL)
            bases = skill_bases(conn, inv)
            self.assertEqual(bases["mathematics"], 10, ruleset)
            self.assertEqual((bases["astronomy"], bases["physics"], bases["chemistry"]), (1, 1, 1), ruleset)
        conn.close()

    def test_points_on_mathematics_build_on_ten(self):
        from cocbot.occupations import catalogue
        from cocbot.occupations.service import CreationService
        from cocbot.pulp.service import PulpService
        conn = fresh_db()
        svc = CreationService(conn)
        inv = svc.investigators.create(ALICE, "Dee", "pulp")
        PulpService(conn).set_archetype(ALICE, inv.id, "adventurer", "DEX")
        svc.investigators.set_characteristics(ALICE, inv.id, FULL)
        occ = catalogue.find(conn, str(ALICE), "pulp_archaeologist", ruleset="pulp")
        svc.set_occupation(ALICE, inv.id, str(occ.id))
        svc.set_slot_picks(ALICE, inv.id, 7, ["mathematics"])        # Navigate or a Science
        svc.allocate_batch(ALICE, inv.id, {"mathematics": (40, None)})
        self.assertEqual(svc.investigators.get(ALICE, inv.id).skills["mathematics"], 50)
        conn.close()


class PulpMessagesTests(unittest.TestCase):
    def test_pulp_finish_message_does_not_mention_age_adjustments(self):
        from apps.discord_bot.creation.creation_views import creation_finished_text
        pulp = creation_finished_text("Ada", "en", pulp=True)
        self.assertIn("Pulp heroes take no age adjustments", pulp)
        self.assertNotIn("not automated", pulp)
        self.assertNotIn("not automated", creation_finished_text("Ada", "en"))    # the Age step does them
        self.assertIn("**Ada**", pulp)

    def test_psychic_power_with_no_power_funded_gets_a_reminder(self):
        from cocbot.occupations import catalogue
        from cocbot.occupations.service import CreationService
        from cocbot.pulp.service import PulpService
        conn = fresh_db()
        svc = CreationService(conn)
        inv = svc.investigators.create(ALICE, "Cy", "pulp")
        PulpService(conn).set_archetype(ALICE, inv.id, "mystic", "POW")
        svc.investigators.set_characteristics(ALICE, inv.id, FULL)
        occ = catalogue.find(conn, str(ALICE), "pulp_archaeologist", ruleset="pulp")
        svc.set_occupation(ALICE, inv.id, str(occ.id))
        svc.set_slot_picks(ALICE, inv.id, 7, ["navigate"])

        def codes():
            return [getattr(w, "code", None) for w in svc.check_for(svc.investigators.get(ALICE, inv.id)).warnings]

        self.assertNotIn("warn_psychic_unused", codes())                      # no talent, no reminder
        PulpService(conn).set_creation_talents(ALICE, inv.id, ["psychic_power", "quick_healer"])
        PulpService(conn).set_talent_choice(ALICE, inv.id, "psychic_power", "clairvoyance")
        self.assertIn("warn_psychic_unused", codes())
        text = [str(w) for w in svc.check_for(svc.investigators.get(ALICE, inv.id)).warnings
                if getattr(w, "code", None) == "warn_psychic_unused"][0]
        self.assertIn("0 of 1 has points", text)
        svc.allocate_batch(ALICE, inv.id, {"clairvoyance": (None, 30)})
        self.assertNotIn("warn_psychic_unused", codes())                      # a power is funded
        conn.close()


if __name__ == "__main__":
    unittest.main()
