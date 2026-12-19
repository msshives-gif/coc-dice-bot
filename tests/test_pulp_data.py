"""Pulp Cthulhu data files (data/pulp/) and the loader cocbot/pulp/data.py.

Expected values are typed in from the book (Pulp Cthulhu, Chaosium, PDF v1.7; printed page
numbers) and from docs/PULP.md section 6, never recomputed from the data files.
"""
import json
import re
import unittest

from cocbot.occupations import catalogue
from cocbot.pulp import data
from tests.helpers import fresh_db

# Keys lane B1's migration adds; before it lands validate() may report exactly these.
B1_KEYS = {"lore", "clairvoyance", "divination", "medium", "psychometry", "telekinesis", "@psychic"}


def _occupations():
    return {o["key"]: o for o in json.loads(data.occupations_path().read_text(encoding="utf-8"))["occupations"]}


def _covers(ranges, n):
    """Each of 1..n is covered by exactly one range."""
    hits = {}
    for lo, hi in ranges:
        for r in range(lo, hi + 1):
            hits[r] = hits.get(r, 0) + 1
    return hits == {r: 1 for r in range(1, n + 1)}


class Counts(unittest.TestCase):
    """docs/PULP.md section 6."""


    def test_roll_tables(self):
        expected = {  # key: (die size, entry count), book pp. 75, 76, 77-78, 82
            "bout_real_time": (10, 10),
            "bout_summary": (10, 10),
            "insane_talents": (20, 19),
            "failed_casting": (20, 20),
            # sweep S: the standard 7e bouts and the phobia and mania lists, Keeper Rulebook pp. 157, 159, 160, 161
            "bout_real_time_7e": (10, 10),
            "bout_summary_7e": (10, 10),
            "phobias": (100, 100),
            "manias": (100, 100),
        }
        tabs = data.tables()
        self.assertEqual(set(tabs), set(expected))
        for key, (n, count) in expected.items():
            with self.subTest(table=key):
                t = tabs[key]
                self.assertEqual(t.die, f"1D{n}")
                self.assertEqual(len(t.entries), count)
                self.assertTrue(_covers([(e.low, e.high) for e in t.entries], n))


class Shape(unittest.TestCase):
    def test_archetypes_share_the_creation_rule(self):
        # p. 15-22: every archetype gives 100 bonus points and two talents
        for a in data.archetypes().values():
            with self.subTest(archetype=a.key):
                self.assertEqual(a.bonus_points, 100)
                self.assertEqual(a.talent_count, 2)
                self.assertIn(len(a.core), (1, 2))
                self.assertTrue(a.skills)
                self.assertTrue(a.suggested_occupations)

    def test_summary_lengths(self):
        for t in data.talents().values():
            with self.subTest(talent=t.key):
                self.assertTrue(0 < len(t.summary) <= 140)
        for key, tab in data.tables().items():
            for e in tab.entries:
                with self.subTest(table=key, roll=e.low):
                    self.assertTrue(e.name)
                    if key in ("phobias", "manias"):        # sweep S: names only
                        continue
                    self.assertTrue(0 < len(e.summary) <= 200)

    def test_talent_effect_keys(self):
        allowed = {"healing_per_day", "luck_recovery_bonus", "starting_skill", "unlocks", "sanity_luck", "psychic_costs",
                   "damage_reduction"}
        for t in data.talents().values():
            with self.subTest(talent=t.key):
                self.assertLessEqual(set(t.effects), allowed)
                self.assertTrue(t.luck_cost is None or t.luck_cost == "1:1" or isinstance(t.luck_cost, int))

    def test_occupation_entries_follow_the_catalogue_schema(self):
        for key, o in _occupations().items():
            with self.subTest(occupation=key):
                self.assertTrue(key.startswith("pulp_"))
                self.assertEqual(o["era"], "pulp")
                self.assertIsNone(o["name_zh"])
                self.assertTrue(24 <= o["page"] <= 34)
                self.assertTrue(o["slots"])                  # the structured skill list the bot uses (lane T5, Y5)
                for slot in o["slots"]:
                    self.assertGreaterEqual(slot["count"], 1)
                    self.assertEqual(bool(slot["options"]), slot["kind"] != "any")
                lo, hi = o["credit_rating"]
                self.assertTrue(0 <= lo <= hi <= 99)
                for slot in o["slots"]:
                    self.assertEqual(slot["source_zh"], "")
                    self.assertIn(slot["kind"], ("fixed", "choose", "any"))
                if not o["verified"]:
                    self.assertTrue(o["issues"])


class BookValues(unittest.TestCase):
    """Spot values typed in from the book."""

    def test_archetype_core_characteristics(self):
        a = data.archetypes()
        self.assertEqual(a["cold_blooded"].core, ("INT",))         # p. 17
        self.assertEqual(a["femme_fatale"].core, ("APP", "INT"))  # p. 19
        self.assertEqual(a["two_fisted"].core, ("STR", "SIZ"))    # p. 22
        self.assertEqual(a["scholar"].core, ("EDU",))             # p. 20
        self.assertEqual(a["bon_vivant"].core, ("SIZ",))          # p. 16

    def test_archetype_talent_rules(self):
        a = data.archetypes()
        self.assertEqual(a["cold_blooded"].required_talents, ("hardened",))   # p. 17
        self.assertEqual(a["mystic"].required_talents, ())                     # bullet says recommended
        self.assertEqual(a["mystic"].recommended_talents, ("psychic_power",))
        self.assertIsNotNone(a["mystic"].special)
        self.assertEqual(a["dreamer"].recommended_talents, ("strong_willed",))
        self.assertEqual(a["grease_monkey"].recommended_talents, ("weird_science",))
        self.assertIsNotNone(a["scholar"].special)                            # non-believer, p. 21
        # fix run FX12B: the flag the code reads was dropped from the data, and every archetype lost its traits
        self.assertTrue(a["scholar"].non_believer)
        self.assertEqual([k for k, x in a.items() if not x.traits], [])

    def test_archetype_skill_lists(self):
        a = data.archetypes()
        # Hunter's list starts at the foot of p. 19: Firearms (Rifle and/or Handgun)
        self.assertIn("rifle_shotgun", a["hunter"].skills)
        self.assertIn("handgun", a["hunter"].skills)
        self.assertEqual(a["hunter"].skills, ("animal_handling", "@combat", "rifle_shotgun", "handgun", "first_aid",
                                              "listen", "natural_world", "navigate", "spot_hidden", "stealth",
                                              "survival", "swim", "track"))   # p. 19: twelve items, Firearms as two
        # Beefcake, p. 16: eight skills
        self.assertEqual(a["beefcake"].skills, ("climb", "brawl", "intimidate", "listen", "mechanical_repair",
                                                "psychology", "swim", "throw"))

    def test_occupation_formulas_and_credit(self):
        o = _occupations()
        self.assertEqual(o["pulp_dilettante"]["credit_rating"], [50, 99])          # p. 28
        self.assertEqual(o["pulp_gangster_boss"]["credit_rating"], [60, 95])       # p. 29
        self.assertEqual(o["pulp_yogi"]["credit_rating"], [6, 60])                 # p. 34
        self.assertEqual(o["pulp_drifter"]["credit_rating"], [0, 5])               # p. 28
        self.assertEqual(o["pulp_drifter"]["skill_points"],
                         [{"stats": ["EDU"], "mult": 2}, {"stats": ["APP", "DEX", "STR"], "mult": 2}])
        self.assertEqual(o["pulp_zealot"]["skill_points"],                         # p. 34
                         [{"stats": ["EDU"], "mult": 2}, {"stats": ["APP", "POW"], "mult": 2}])
        self.assertEqual(o["pulp_author"]["skill_points"], [{"stats": ["EDU"], "mult": 4}])

    def test_formulas_printed_with_plus(self):
        # Laborer p. 31 and Tribe Member p. 33 print EDU x 2 + (DEX x 2 + STR x 2), with "+" where every
        # comparable occupation prints "or". Read as "or" by the owner's decision of 2026-12-14 (the
        # printed "+" is taken to be a misprint); the entries stay unverified with the printed text
        # in their issue note.
        o = _occupations()
        for key in ("pulp_laborer", "pulp_tribe_member"):
            with self.subTest(occupation=key):
                self.assertEqual(o[key]["skill_points"], [{"stats": ["EDU"], "mult": 2},
                                                          {"stats": ["DEX", "STR"], "mult": 2}])
                self.assertFalse(o[key]["verified"])
                self.assertTrue(o[key]["issues"])

    def test_talent_luck_costs(self):
        t = data.talents()
        self.assertEqual(t["iron_liver"].luck_cost, 5)      # p. 24
        self.assertEqual(t["tough_guy"].luck_cost, 10)      # p. 24
        self.assertEqual(t["rapid_attack"].luck_cost, 10)   # p. 25
        self.assertEqual(t["resilient"].luck_cost, "1:1")   # p. 25
        self.assertNotIn("sanity_luck", t["resilient"].effects)    # lane T1: no code read it; parts say it
        self.assertIsNone(t["keen_vision"].luck_cost)

    def test_talent_rolls_and_effects(self):
        t = data.talents()
        self.assertEqual((t["psychic_power"].table, t["psychic_power"].roll), ("mental", 9))   # p. 25
        self.assertEqual((t["endurance"].table, t["endurance"].roll), ("physical", 4))         # p. 24
        self.assertEqual((t["resourceful"].table, t["resourceful"].roll), ("miscellaneous", 10))
        self.assertEqual(t["quick_healer"].effects, {"healing_per_day": 3})
        self.assertEqual(t["lucky"].effects, {"luck_recovery_bonus": "1D10"})
        self.assertEqual(t["mythos_knowledge"].effects, {"starting_skill": {"skill": "cthulhu_mythos", "value": 10}})
        self.assertEqual(t["lore"].effects, {"unlocks": ["lore"]})

    def test_bonus_die_versus_reminder(self):
        t = data.talents()
        self.assertEqual(t["keen_vision"].bonus_die, ("spot_hidden",))
        self.assertEqual(t["endurance"].bonus_die, ("CON",))
        self.assertEqual(t["strong_willed"].bonus_die, ("POW",))
        # Sharp Witted excludes Idea rolls: lane T2 (U7) tells an Idea roll from an INT roll (CheckTarget.alias), so
        # the die is automatic on INT with "except": ["idea"] (tests/test_pulp_roll_talents.py covers the Idea roll)
        self.assertEqual(t["sharp_witted"].bonus_die, ("INT",))
        die = next(p for p in t["sharp_witted"].parts if p.id == "die")
        self.assertEqual((die.mode, die.except_aliases), ("auto", ("idea",)))
        # Power Lifter applies only to lifting; Scary is at the Keeper's discretion
        self.assertEqual(t["power_lifter"].bonus_die, ())
        self.assertIn("STR", t["power_lifter"].reminder)
        self.assertEqual(t["scary"].bonus_die, ())
        self.assertIn("intimidate", t["scary"].reminder)

    def test_table_entries(self):
        tabs = data.tables()
        last = tabs["insane_talents"].entries[-1]
        self.assertEqual((last.low, last.high, last.name), (19, 20, "Insane skill augmentation"))   # p. 78

        def at(key, roll):
            return next(e for e in tabs[key].entries if e.low <= roll <= e.high)

        self.assertEqual(at("insane_talents", 12).name, "Insanely hard to hit")
        self.assertEqual(at("bout_real_time", 6).name, "Flee in panic")        # p. 75
        self.assertEqual(at("bout_summary", 3).name, "Battered")               # p. 76
        self.assertEqual(at("bout_summary", 7).name, "Institutionalized or apprehended")
        self.assertEqual(tabs["insane_talents"].page, 77)
        self.assertEqual(tabs["failed_casting"].page, 82)


class AgainstDatabase(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()

    def tearDown(self):
        self.conn.close()

    def test_validate_reports_only_lane_b1_keys(self):
        has_lore = self.conn.execute("SELECT 1 FROM skill_defs WHERE key='lore'").fetchone() is not None
        allowed = set() if has_lore else B1_KEYS
        unexpected = []
        for p in data.validate(self.conn):
            m = re.search(r"unknown skill '([^']+)'$", p)
            if not (m and m.group(1) in allowed):
                unexpected.append(p)
        self.assertEqual(unexpected, [])

    def test_validate_catches_bad_entries(self):
        conn = fresh_db()
        conn.execute("DELETE FROM skill_defs WHERE key='climb'")
        problems = data.validate(conn)
        conn.close()
        self.assertIn("archetype adventurer: unknown skill 'climb'", problems)
        self.assertIn("occupation pulp_athlete: unknown skill 'climb'", problems)

    def test_expand_skills(self):
        self.assertEqual(data.expand_skills(["@combat", "brawl", "dodge"], self.conn),
                         ["axe", "brawl", "chainsaw", "fighting", "flail", "garrote", "spear", "sword", "whip", "dodge"])
        with self.assertRaises(ValueError):
            data.expand_skills(["@nonsense"], self.conn)

    def test_occupations_load_into_the_catalogue(self):
        result = catalogue.sync_builtin(self.conn, data.occupations_path())
        self.assertEqual(result["builtin"], 68)
        row = self.conn.execute("SELECT credit_min, credit_max, era FROM occupations WHERE key='pulp_gun_moll'").fetchone()
        self.assertEqual(tuple(row), (10, 80, "pulp"))                     # p. 30


class NoTextAsPrinted(unittest.TestCase):
    """Lane T5, Y5: no data file keeps a list or sentence as the book prints it (the repository holds names, numbers
    and our own words only); the bot's skill lists are the structured ones."""

    def test_no_field_holds_the_book_as_printed(self):
        import os
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
        found, files = [], 0

        def walk(node, where):
            if isinstance(node, dict):
                for k, v in node.items():
                    if "printed" in k.lower() or "verbatim" in k.lower():
                        found.append(f"{where}: {k}")
                    walk(v, where)
            elif isinstance(node, list):
                for v in node:
                    walk(v, where)

        for d, _, names in os.walk(root):
            for n in names:
                if n.endswith(".json"):
                    files += 1
                    with open(os.path.join(d, n), encoding="utf-8") as fh:
                        walk(json.load(fh), os.path.relpath(os.path.join(d, n), root))
        self.assertGreaterEqual(files, 5)
        self.assertEqual(found, [])
        self.assertFalse(hasattr(data.archetypes()["hunter"], "skills_as_printed"))


if __name__ == "__main__":
    unittest.main()
