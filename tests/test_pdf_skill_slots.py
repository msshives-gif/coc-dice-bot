"""The filled PDF sheet. One guard, no PDF needed: a skill raised above its base lands in its family's named
slot on the sheet (read from the specialization mechanism and the skill categories), a skill whose slots are taken goes
to the custom lines, and what is past those is reported with its value and tick rather than lost."""
import os
import tempfile
import unittest

from cocbot.characters.service import InvestigatorService
from engine.storage.connection import get_conn
from cocbot.export import sheet_pdf as sp
from tests.helpers import fresh_db

ALICE = 111
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}


class SheetValuesTests(unittest.TestCase):
    def test_named_skills_take_their_family_slots_then_custom_lines_then_overflow(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "bot.sqlite3")
            fresh_db(db).close()
            with get_conn(db) as conn:
                svc = InvestigatorService(conn)
                inv = svc.create(ALICE, "Bea", ruleset="pulp")
                svc.set_characteristics(ALICE, inv.id, FULL)
                for skill, value in (("Language (French)", 60), ("Pilot (Boat)", 35), ("Chemistry", 50),
                                     ("Sword", 50), ("Axe", 45), ("Hypnosis", 40), ("Anthropology", 35),
                                     ("Lore (Dream)", 25), ("Library Use", 70)):
                    svc.set_skill(ALICE, inv.id, skill, value)
                values = sp.sheet_values(conn, svc.get(ALICE, inv.id), ["lore__dream", "axe"])
        t = values.text
        self.assertEqual((t["skill_language_other_1_name"], t["skill_language_other_1"]), ("French", "60"))
        self.assertEqual((t["skill_pilot_name"], t["skill_science_1_name"], t["skill_fighting_1_name"]),
                         ("Boat", "Chemistry", "Sword"))
        # the Pulp sheet has one Fighting slot and three custom lines: Axe (under its family's name, which nothing
        # printed beside a custom line gives), Hypnosis, Anthropology; Lore overflows
        # (Anthropology in place of Electronics, which a Pulp draft takes only in a modern game)
        self.assertEqual([t[f"skill_custom_{n}_name"] for n in (1, 2, 3)], ["Fighting (Axe)", "Hypnosis", "Anthropology"])
        self.assertEqual(t["skill_library_use"], "70")
        self.assertEqual(t["skill_cthulhu_mythos"], "0")
        self.assertEqual(values.overflow, [("lore__dream", 25)])
        self.assertEqual(values.overflow_ticked, {"lore__dream"})
        self.assertIn("skill_custom_1_check", values.checks)


if __name__ == "__main__":
    unittest.main()
