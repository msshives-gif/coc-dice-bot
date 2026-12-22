"""Pulp storage: investigator columns, talents, rule-profile JSON."""
import json
import sqlite3
import unittest

from cocbot.campaigns.rules import RulesError, CampaignRules, from_json, validate
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import InvestigatorService
from cocbot.db import repo_investigators as repo
from tests.helpers import fresh_db

ALICE, KEEPER = "1001", "100"
OLD_RULES = json.dumps({"schema": 1, "critical_max": 2, "fumble": "only_100", "roll_visibility": "private",
                        "luck_spending": True}, sort_keys=True)


def _skill_rows(conn):
    return {r[0]: tuple(r[1:]) for r in conn.execute(
        "SELECT key, category_key, base, is_derived, derived_formula FROM skill_defs")}


class PulpSkillTests(unittest.TestCase):
    """docs/PULP.md 1.16: Lore at 01 and five psychic skills at 00 (book pp. 35-36, 84, 271)."""

    EXPECTED = {
        "lore": ("special", 1), "clairvoyance": ("psychic", 0), "divination": ("psychic", 0),
        "medium": ("psychic", 0), "psychometry": ("psychic", 0), "telekinesis": ("psychic", 0),
    }

    def setUp(self):
        self.conn = fresh_db()
        self.addCleanup(self.conn.close)

    def test_p35_pulp_skill_bases_and_availability(self):
        after = _skill_rows(self.conn)
        for key, (category, base) in self.EXPECTED.items():
            with self.subTest(key=key):
                self.assertEqual(after[key], (category, base, 0, None))
        flags = dict(self.conn.execute("SELECT key, ruleset FROM skill_defs").fetchall())
        # migration 104 clears Lore's flag (an uncommon standard skill, Keeper Rulebook p. 56)
        self.assertEqual({k for k, v in flags.items() if v is not None}, set(self.EXPECTED) - {"lore"})
        self.assertEqual({flags[k] for k in self.EXPECTED if k != "lore"}, {"pulp"})
        self.assertIsNone(flags["lore"])

    def test_names_in_both_languages_and_lookup_for_everyone(self):
        from cocbot.db.repo_skill_defs import resolve_skill
        for key in self.EXPECTED:
            with self.subTest(key=key):
                langs = {r[0] for r in self.conn.execute(
                    "SELECT i.lang FROM skill_def_i18n i JOIN skill_defs sd ON sd.skill_id=i.skill_id WHERE sd.key=?",
                    (key,))}
                self.assertEqual(langs, {"en", "zh"})
        for text, key in (("Telekinesis", "telekinesis"), ("lore", "lore"), ("念动力", "telekinesis"),
                          ("千里眼", "clairvoyance")):
            with self.subTest(text=text):
                self.assertEqual(resolve_skill(text, conn=self.conn).key, key)


    def test_picker_groups_pulp_skills(self):
        from cocbot.ui.skill_picker import group_label, group_of, picker_page, build_search_index
        from cocbot.occupations.choices import all_skill_keys
        self.assertEqual(group_of("lore"), "knowledge")
        for key in ("clairvoyance", "divination", "medium", "psychometry", "telekinesis"):
            self.assertEqual(group_of(key), "psychic")
        self.assertEqual((group_label("psychic", "en"), group_label("psychic", "zh")), ("Psychic", "超能力"))
        index = build_search_index(self.conn)
        groups = dict(picker_page(all_skill_keys(self.conn), index).categories)
        self.assertNotIn("psychic", groups)                               # coc7e list: no psychic group shown
        groups = dict(picker_page(all_skill_keys(self.conn, "pulp"), index).categories)
        self.assertEqual(groups["psychic"], 5)


class SchemaTests(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()
        self.addCleanup(self.conn.close)
        self.svc = InvestigatorService(self.conn)
        self.inv = self.svc.create(ALICE, "Dirk", ruleset="pulp")


    def test_repo_reads_and_writes_new_columns(self):
        repo.update(self.conn, self.inv.id, {"archetype_key": "adventurer", "core_characteristic": "DEX",
                                             "low_pulp_hp": 1, "ruleset": "pulp"})
        self.conn.commit()
        inv = repo.get(self.conn, self.inv.id)
        self.assertEqual((inv.ruleset, inv.archetype_key, inv.core_characteristic, inv.low_pulp_hp),
                         ("pulp", "adventurer", "DEX", True))
        listed = repo.list_for_owner(self.conn, ALICE)[0]
        self.assertEqual(listed, inv)

    def test_talents_in_insertion_order_and_cascade(self):
        repo.add_talent(self.conn, self.inv.id, "quick_healer", "pulp")
        repo.add_talent(self.conn, self.inv.id, "alert", "pulp", source="creation")
        repo.add_talent(self.conn, self.inv.id, "photographic_memory", "insane", source="insanity", note="bout 3")
        self.conn.commit()
        self.assertEqual(repo.load_talents(self.conn, self.inv.id), [
            ("quick_healer", "pulp", "creation", None), ("alert", "pulp", "creation", None),
            ("photographic_memory", "insane", "insanity", "bout 3")])
        self.assertEqual(repo.get(self.conn, self.inv.id).talents, ("quick_healer", "alert", "photographic_memory"))
        with self.assertRaises(sqlite3.IntegrityError):
            repo.add_talent(self.conn, self.inv.id, "alert", "pulp", source="award")
        self.conn.rollback()
        repo.remove_talent(self.conn, self.inv.id, "alert")
        self.conn.commit()
        self.assertEqual(repo.get(self.conn, self.inv.id).talents, ("quick_healer", "photographic_memory"))
        other = self.svc.create(ALICE, "Ada", ruleset="coc7e")
        self.assertEqual(other.talents, ())                                  # control
        self.svc.archive(ALICE, self.inv.id)
        self.svc.delete(ALICE, self.inv.id)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM investigator_talents").fetchone()[0], 0)


class RuleProfileJsonTests(unittest.TestCase):
    def test_old_json_loads_with_defaults(self):
        rules = from_json(OLD_RULES)
        self.assertEqual(rules, CampaignRules(critical_max=2, fumble="only_100", roll_visibility="private",
                                              luck_spending=True))
        self.assertEqual(from_json(json.dumps({"schema": 1})), CampaignRules())

    def test_round_trip(self):
        r = CampaignRules(ruleset="pulp", luck_spending=True, luck_cap=25, pulp_talents=4, pulp_avoid_death=False,
                          pulp_halve_san=False, pulp_fumble_cost=0)
        self.assertEqual(from_json(r.to_json()), r)

    def test_defaults(self):
        r = CampaignRules()
        self.assertEqual((r.ruleset, r.luck_cap, r.pulp_talents, r.pulp_avoid_death, r.pulp_halve_san,
                          r.pulp_fumble_cost), ("coc7e", 0, 2, True, True, 10))

    def test_validation(self):
        self.assertEqual(validate({"ruleset": "PULP"}).ruleset, "pulp")
        self.assertEqual(validate({"ruleset": "coc7"}).ruleset, "coc7e")
        for ok in ({"luck_cap": 0}, {"luck_cap": 10}, {"luck_cap": 25}, {"pulp_talents": 0}, {"pulp_talents": 4},
                   {"pulp_fumble_cost": 0}, {"pulp_fumble_cost": 25}, {"pulp_avoid_death": False}):
            with self.subTest(ok=ok):
                validate(ok)
        for bad in ({"ruleset": "dnd"}, {"ruleset": None}, {"luck_cap": 15}, {"luck_cap": True},
                    {"pulp_talents": 5}, {"pulp_talents": -1}, {"pulp_fumble_cost": 5},
                    {"pulp_avoid_death": "yes"}, {"pulp_halve_san": 1}, {"pulp_speed": 1}):
            with self.subTest(bad=bad), self.assertRaises(RulesError):
                validate(bad)

    def test_keeper_can_set_pulp_rules(self):
        conn = fresh_db()
        self.addCleanup(conn.close)
        camps = CampaignService(conn)
        c = camps.create(KEEPER, "Masks")
        version, rules = camps.set_rules(KEEPER, c.id, ruleset="pulp", luck_cap=10, pulp_talents=3)
        self.assertEqual((version, rules.ruleset, rules.luck_cap, rules.pulp_talents), (2, "pulp", 10, 3))


if __name__ == "__main__":
    unittest.main()
