"""Fixes from the play-through of character creation against the books
(docs/audit/reports/playthrough-astra.md).

Expected values are the books': Mathematics 10 (Keeper Rulebook pp. 56, 75); no age adjustments for a
Pulp hero (Pulp Cthulhu p. 23); a Psychic Power talent gives a psychic skill to put points into
(Pulp Cthulhu pp. 25, 34).
"""
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from tests.helpers import fresh_db

ALICE = 111111111111111111
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 80, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}


class MathematicsBaseTests(unittest.TestCase):
    def test_mathematics_starts_at_ten_in_both_rulesets_and_other_sciences_at_one(self):
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.service import skill_bases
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

    def test_migration_raises_values_the_creation_steps_wrote_and_leaves_typed_ones(self):
        from cocbot.db.connection import connect
        from cocbot.db.migrate import MIGRATIONS_DIR, discover, migrate
        with tempfile.TemporaryDirectory() as d:
            old = Path(d) / "sql"
            old.mkdir()
            for m in discover():
                if m.version <= 101:
                    shutil.copy(m.path, old / m.path.name)
            conn = connect(os.path.join(d, "bot.sqlite3"))
            migrate(conn, old)
            self.assertEqual(conn.execute("SELECT base FROM skill_defs WHERE key='mathematics'").fetchone()[0], 1)
            for name in ("Built", "Typed"):
                conn.execute("INSERT INTO investigators (owner_user_id, name, status) VALUES ('1', ?, 'ready')", (name,))
            conn.execute("INSERT INTO investigator_skills (investigator_id, skill_key, value, source) "
                         "VALUES (1, 'mathematics', 41, 'allocation'), (1, 'physics', 41, 'allocation'), "
                         "(2, 'mathematics', 41, 'manual')")
            conn.commit()
            self.assertEqual(migrate(conn, MIGRATIONS_DIR)[:8], ["102_mathematics_base.sql", "103_creation_notes.sql",
                                                             "104_specializations.sql", "105_roll_talents.sql",
                                                             "106_investigator_rev.sql", "107_creation_campaign.sql", "108_one_set_of_values.sql",
                                              "109_sanity_loss.sql"])
            rows = conn.execute("SELECT investigator_id, skill_key, value FROM investigator_skills "
                                "ORDER BY investigator_id, skill_key").fetchall()
            self.assertEqual([tuple(r) for r in rows],
                             [(1, "mathematics", 50), (1, "physics", 41), (2, "mathematics", 41)])
            self.assertEqual(conn.execute("SELECT base FROM skill_defs WHERE key='mathematics'").fetchone()[0], 10)
            self.assertEqual(migrate(conn, MIGRATIONS_DIR), [])
            conn.close()


class PulpMessagesTests(unittest.TestCase):
    def test_pulp_finish_message_does_not_mention_age_adjustments(self):
        from apps.discord_bot.creation_views import creation_finished_text
        pulp = creation_finished_text("Ada", "en", pulp=True)
        self.assertIn("Pulp heroes take no age adjustments", pulp)
        self.assertNotIn("not automated", pulp)
        self.assertNotIn("not automated", creation_finished_text("Ada", "en"))    # lane AG: the Age step does them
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
