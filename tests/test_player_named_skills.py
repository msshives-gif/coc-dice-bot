"""Skills named by the player in creation and play."""
import unittest

from tests.helpers import fresh_db

ALICE = 111111111111111111
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 50, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}
ANTIQUARIAN_CRAFT_SLOT = 1                      # Antiquarian: any one Art/Craft


class NamedSkillTests(unittest.TestCase):
    def setUp(self):
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.service import CreationService
        self.conn = fresh_db()
        self.addCleanup(self.conn.close)
        self.inv = InvestigatorService(self.conn)
        self.svc = CreationService(self.conn)

    def test_family_box_keeps_saved_labels_before_removing_its_own_heading(self):
        from cocbot import specializations as specs
        for label in ("Science Radio ［X］", "Science ［Radio］", "Science - Ice", "Science Fiction"):
            specs.ensure(self.conn, "science", label)
        for typed, expected in (
            ("science radio ［x］", "Science Radio ［X］"),
            ("Science ［Radio］", "Science ［Radio］"),
            ("Science - Ice", "Science - Ice"),
            ("Science (Ice)", "Ice"),
            ("Science (Science Fiction)", "Science Fiction"),
            ("science: Radio", "Radio"),
            ("SCIENCE - Radio", "Radio"),
            ("Science [Radio]", "Radio"),
            ("Science ［Ice］", "Ice"),
            ("Science（Radio ［X］）", "Radio ［X］"),
            ("Science 【Radio】", "Radio"),
            ("Science Optics", "Science Optics"),
            ("Science-Optics", "Science-Optics"),
            ("Pilot - Radio", "Pilot - Radio"),
            ("Radio ［X］", "Radio ［X］"),
        ):
            with self.subTest(typed=typed):
                self.assertEqual(specs.prepare_input(self.conn, "science", typed)[1], expected)

    def test_named_art_craft_fills_an_any_art_craft_slot_and_rolls(self):
        from cocbot.characters.check_target import resolve_check_target
        from cocbot import specializations as specs
        inv = self.inv.create(ALICE, "Bram", "coc7e")
        self.inv.set_characteristics(ALICE, inv.id, FULL)
        self.svc.set_occupation(ALICE, inv.id, "antiquarian")
        inv = self.inv.get(ALICE, inv.id)
        self.assertIn("art_craft", self.svc.pick_options(inv, ANTIQUARIAN_CRAFT_SLOT, 0))   # the way to name one
        key, label, exists = specs.prepare(self.conn, "art_craft", "Pottery")
        self.assertFalse(exists)
        self.svc.set_slot_picks(ALICE, inv.id, ANTIQUARIAN_CRAFT_SLOT, [key], pending=[(key, "art_craft", label)])
        self.svc.allocate_batch(ALICE, inv.id, {key: (30, None)})
        target = resolve_check_target(self.conn, ALICE, None, "Art/Craft (pottery)", investigator=self.inv.get(ALICE, inv.id))
        self.assertEqual((target.key, target.value), ("art_craft__pottery", 35))       # base 05 + 30
        # a fixed member typed in the family is that skill, not a twin
        self.assertEqual(specs.prepare(self.conn, "art_craft", "PHOTOGRAPHY")[0], "photography")

    def test_custom_skill_named_like_an_existing_skill_is_that_skill(self):
        inv = self.inv.create(ALICE, "Ada", "coc7e")
        inv = self.inv.set_skill(ALICE, inv.id, "Custom skill (spot hidden)", 60)
        self.assertEqual(inv.skills, {"spot_hidden": 60})
        inv = self.inv.set_skill(ALICE, inv.id, "Custom skill (Etiquette)", 30)
        self.assertEqual(inv.skills["custom_skill__etiquette"], 30)
        self.assertEqual(self.conn.execute("SELECT base FROM skill_defs WHERE key = 'custom_skill__etiquette'").fetchone()[0], 1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM skill_defs WHERE parent_key = 'custom_skill'").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
