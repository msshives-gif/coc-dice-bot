import unittest

from cocbot.characters.service import InvestigatorService
from cocbot.db.repo_skill_defs import resolve_skill, search_skills, skill_display_names
from cocbot.ui.sheet_text import build_sheet_text
from tests.helpers import fresh_db

FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}


class SheetTextTests(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()
        self.svc = InvestigatorService(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_draft_sheet_lists_missing(self):
        inv = self.svc.create("1", "Ada", occupation="Librarian", age=31)
        text = build_sheet_text(inv, {})
        self.assertEqual(text.title, "Ada")
        self.assertIn("Draft", text.description)
        self.assertIn("Librarian · age 31", text.description)
        fields = dict((n, v) for n, v, _ in text.fields)
        self.assertIn("STR", fields["To finish the basic sheet"])
        self.assertIn("**HP** —/—", fields["Status"])

    def test_complete_sheet(self):
        inv = self.svc.create("1", "Ada")
        self.svc.set_characteristics("1", inv.id, FULL)
        inv = self.svc.set_skill("1", inv.id, "listen", 55)
        names = skill_display_names(self.conn, inv.skills.keys())
        text = build_sheet_text(inv, names, active_here=True)
        fields = dict((n, v) for n, v, _ in text.fields)
        self.assertIn("**STR** 60 (30/12)", fields["Characteristics"])
        self.assertIn("**HP** 12/12", fields["Status"])
        self.assertIn("**DB** +1D4", fields["Derived"])
        self.assertIn("**Dodge** 35", fields["Derived"])
        self.assertIn("Listen **55**", fields["Trained skills (1)"])
        self.assertNotIn("To finish the basic sheet", fields)
        self.assertIn("Active here", text.description)


class SkillLookupTests(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()

    def tearDown(self):
        self.conn.close()

    def test_resolution_variants(self):
        self.assertEqual(resolve_skill("Forensics", conn=self.conn).key, "forensic")
        self.assertEqual(resolve_skill("Language (Other)", conn=self.conn).key, "language_foreign")
        for q in ("Spot Hidden", "spot hidden", "SPOT HIDDEN", "spot_hidden", "侦查"):
            with self.subTest(q=q):
                self.assertEqual(resolve_skill(q, conn=self.conn).key, "spot_hidden")
        self.assertEqual(resolve_skill("侦查", conn=self.conn).display_name, "侦查")
        self.assertEqual(resolve_skill("spot hidden", conn=self.conn).display_name, "Spot Hidden")
        self.assertIsNone(resolve_skill("nonsense", conn=self.conn))

    def test_search(self):
        keys = [k for k, _ in search_skills(self.conn, "spot")]
        self.assertIn("spot_hidden", keys)
        self.assertIn("spot_hidden", [k for k, _ in search_skills(self.conn, "侦")])
        self.assertEqual(len(search_skills(self.conn, "")), 25)


class SelectionSummaryTests(unittest.TestCase):
    """The list explains server choice vs. default."""

    def test_wording(self):
        from cocbot.characters.models import Investigator
        from cocbot.ui.sheet_text import selection_summary
        ada = Investigator(id=1, owner_user_id="1", name="Ada", status="draft")
        bram = Investigator(id=2, owner_user_id="1", name="Bram", status="draft")
        s = selection_summary(ada, bram, in_guild=True)
        self.assertIn("Ada — chosen for this server (overrides your default)", s)
        self.assertIn("Default elsewhere: Bram", s)
        self.assertIn("/character unselect", s)
        self.assertIn("Bram — your default", selection_summary(None, bram, in_guild=True))
        self.assertIn("none", selection_summary(None, None, in_guild=True))
        self.assertIn("Default (everywhere):** Bram", selection_summary(None, bram, in_guild=False))


if __name__ == "__main__":
    unittest.main()
