"""Pulp storage (lane B1): migration 100_pulp, investigator columns, talents, rule-profile JSON."""
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from cocbot.campaigns.rules import RulesError, CampaignRules, from_json, validate
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import InvestigatorService
from cocbot.db import repo_investigators as repo
from cocbot.db.connection import connect
from cocbot.db.migrate import MIGRATIONS_DIR, applied_versions, migrate
from tests.helpers import fresh_db

ALICE, KEEPER = "1001", "100"
OLD_RULES = json.dumps({"schema": 1, "critical_max": 2, "fumble": "only_100", "roll_visibility": "private",
                        "luck_spending": True}, sort_keys=True)


class UpgradeFrom015Tests(unittest.TestCase):
    """A database created at migration 015 with data in it upgrades in place and keeps its rows."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        mig_dir = Path(self.tmp.name) / "m015"
        mig_dir.mkdir()
        for p in MIGRATIONS_DIR.iterdir():
            if p.is_file() and p.name[:3].isdigit() and int(p.name[:3]) <= 15:
                shutil.copy(p, mig_dir / p.name)
            elif p.is_dir() and p.name == "lang":
                shutil.copytree(p, mig_dir / p.name)
        self.conn = connect(os.path.join(self.tmp.name, "bot.sqlite3"))
        self.addCleanup(self.conn.close)
        migrate(self.conn, mig_dir)
        self.assertEqual(max(applied_versions(self.conn)), 15)
        c = self.conn
        c.execute("INSERT INTO investigators (owner_user_id, name, status, char_con, char_siz, luck, hp_current, age) "
                  "VALUES (?, 'Ada', 'ready', 60, 50, 55, 9, 70)", (ALICE,))
        self.inv_id = c.execute("SELECT investigator_id FROM investigators").fetchone()[0]
        c.execute("INSERT INTO investigator_skills (investigator_id, skill_key, specialization, value) "
                  "VALUES (?, 'spot_hidden', '', 60)", (self.inv_id,))
        c.execute("INSERT INTO investigator_skill_points (investigator_id, skill_key, occupation_points, "
                  "interest_points) VALUES (?, 'library_use', 30, 10)", (self.inv_id,))
        c.execute("INSERT INTO campaigns (name, created_by) VALUES ('Masks', ?)", (KEEPER,))
        self.camp_id = c.execute("SELECT campaign_id FROM campaigns").fetchone()[0]
        c.execute("INSERT INTO campaign_members (campaign_id, user_id, role, status) VALUES (?, ?, 'keeper', 'active')",
                  (self.camp_id, KEEPER))
        c.execute("INSERT INTO campaign_rules (campaign_id, version, rules_json, created_by) VALUES (?, 1, ?, ?)",
                  (self.camp_id, OLD_RULES, KEEPER))
        c.commit()

    def snapshot(self):
        return {t: [tuple(r) for r in self.conn.execute(f"SELECT * FROM {t} ORDER BY rowid")]
                for t in ("investigator_skills", "campaigns", "campaign_rules", "campaign_members")}

    def test_upgrade_keeps_rows_and_adds_defaults(self):
        before = self.snapshot()
        inv_before = dict(self.conn.execute("SELECT * FROM investigators").fetchone())
        points_before = dict(self.conn.execute("SELECT * FROM investigator_skill_points").fetchone())
        self.assertEqual(migrate(self.conn), ["100_pulp.sql", "101_characteristic_rolls.sql", "102_mathematics_base.sql",
                                              "103_creation_notes.sql", "104_specializations.sql",
                                              "105_roll_talents.sql", "106_investigator_rev.sql",
                                              "107_creation_campaign.sql"])
        self.assertEqual(self.snapshot(), before)
        inv_after = dict(self.conn.execute("SELECT * FROM investigators").fetchone())
        self.assertEqual({k: inv_after[k] for k in inv_before}, inv_before)
        self.assertEqual({k: inv_after[k] for k in set(inv_after) - set(inv_before)},
                         {"archetype_key": None, "core_characteristic": None, "low_pulp_hp": 0,
                          "creation_talents": 2,                         # FX9: default 2 (docs/PULP.md 1.8)
                          "core_pending": 0,                             # CX12: nothing pending on old rows
                          "char_rolls": None,                            # 101: no dice recorded for old rows
                          "creation_notes": None,                        # 103: no notes kept for old rows
                          "rev": 0,                                      # 106: old rows start at revision 0
                          "creation_campaign_id": None})                 # 107: old rows made for no campaign
        points_after = dict(self.conn.execute("SELECT * FROM investigator_skill_points").fetchone())
        self.assertEqual(points_after, {**points_before, "archetype_points": 0})
        inv = repo.get(self.conn, self.inv_id)
        self.assertEqual((inv.ruleset, inv.is_pulp, inv.talents, inv.low_pulp_hp, inv.archetype_key),
                         ("coc7e", False, (), False, None))
        self.assertEqual((inv.derived().hp_max, inv.hp), (11, 9))          # standard 7e HP unchanged
        version, rules = CampaignService(self.conn)._rules(self.camp_id)
        self.assertEqual((version, rules), (1, CampaignRules(critical_max=2, fumble="only_100",
                                                              roll_visibility="private", luck_spending=True)))
        self.assertEqual((rules.ruleset, rules.luck_cap, rules.pulp_talents, rules.pulp_avoid_death,
                          rules.pulp_halve_san, rules.pulp_fumble_cost), ("coc7e", 0, 2, True, True, 10))
        self.assertEqual(migrate(self.conn), [])


def _db_at(version):
    """A database built from the migrations up to ``version`` only (the catalogue before Pulp)."""
    tmp = tempfile.TemporaryDirectory()
    mig_dir = Path(tmp.name) / "m"
    mig_dir.mkdir()
    for p in MIGRATIONS_DIR.iterdir():
        if p.is_file() and p.name[:3].isdigit() and int(p.name[:3]) <= version:
            shutil.copy(p, mig_dir / p.name)
        elif p.is_dir() and p.name == "lang":
            shutil.copytree(p, mig_dir / p.name)
    conn = connect(":memory:")
    migrate(conn, mig_dir)
    tmp.cleanup()
    return conn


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
        self.old = _db_at(15)
        self.conn = fresh_db()
        self.addCleanup(self.old.close)
        self.addCleanup(self.conn.close)

    def test_p35_six_pulp_skills_added_and_the_85_others_unchanged(self):
        before, after = _skill_rows(self.old), _skill_rows(self.conn)
        self.assertEqual(len(before), 85)
        self.assertEqual(set(after) - set(before), set(self.EXPECTED))
        # keys, categories and bases unchanged, but for Mathematics, corrected from 1 to 10 by migration 102
        # (Keeper Rulebook pp. 56, 75)
        self.assertEqual(before["mathematics"][1], 1)
        expected = dict(before, mathematics=(before["mathematics"][0], 10) + tuple(before["mathematics"][2:]))
        self.assertEqual({k: after[k] for k in before}, expected)
        for key, (category, base) in self.EXPECTED.items():
            with self.subTest(key=key):
                self.assertEqual(after[key], (category, base, 0, None))
        flags = dict(self.conn.execute("SELECT key, ruleset FROM skill_defs").fetchall())
        # lane S: migration 104 clears Lore's flag (an uncommon standard skill, Keeper Rulebook p. 56)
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

    def test_skill_lists_coc7e_86_pulp_91(self):
        """Lane S: Lore is offered under standard 7e too (migration 104; Keeper Rulebook p. 56), so 85 + Lore."""
        from cocbot.occupations.service import all_skill_keys
        coc7e, pulp = all_skill_keys(self.conn), all_skill_keys(self.conn, "pulp")
        self.assertEqual(len(coc7e), 86)
        self.assertEqual(all_skill_keys(self.conn, "coc7e"), coc7e)
        self.assertEqual(set(coc7e), set(_skill_rows(self.old)) | {"lore"})   # control: the pre-Pulp catalogue
        self.assertEqual(len(pulp), 91)
        self.assertEqual(set(pulp) - set(coc7e), set(self.EXPECTED) - {"lore"})

    def test_picker_groups_pulp_skills(self):
        from cocbot.ui.skill_picker import group_label, group_of, picker_page, build_search_index
        from cocbot.occupations.service import all_skill_keys
        self.assertEqual(group_of("lore"), "knowledge")
        for key in ("clairvoyance", "divination", "medium", "psychometry", "telekinesis"):
            self.assertEqual(group_of(key), "psychic")
        self.assertEqual((group_label("psychic", "en"), group_label("psychic", "zh")), ("Psychic", "超能力"))
        index = build_search_index(self.conn)
        groups = dict(picker_page(all_skill_keys(self.conn), index).categories)
        self.assertNotIn("psychic", groups)                               # coc7e list: no psychic group shown
        groups = dict(picker_page(all_skill_keys(self.conn, "pulp"), index).categories)
        self.assertEqual(groups["psychic"], 5)


class RunnerTests(unittest.TestCase):
    def test_fork_migration_100_runs_after_015(self):
        """The fork numbers its migrations from 100; the runner orders by number, so 100 follows 015."""
        from cocbot.db.migrate import discover
        names = [m.name for m in discover()]
        self.assertIn("100_pulp.sql", names)
        self.assertNotIn("016_pulp.sql", names)
        self.assertLess(names.index("015_rolls_target_range.py"), names.index("100_pulp.sql"))


class SchemaTests(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()
        self.addCleanup(self.conn.close)
        self.svc = InvestigatorService(self.conn)
        self.inv = self.svc.create(ALICE, "Dirk", ruleset="pulp")

    def test_constraints(self):
        bad = [
            ("UPDATE investigators SET core_characteristic='LUCK' WHERE investigator_id=?", (self.inv.id,)),
            ("UPDATE investigators SET low_pulp_hp=2 WHERE investigator_id=?", (self.inv.id,)),
            ("INSERT INTO investigator_talents (investigator_id, talent_key, kind) VALUES (?, 'x', 'other')",
             (self.inv.id,)),
            ("INSERT INTO investigator_talents (investigator_id, talent_key, kind, source) "
             "VALUES (?, 'x', 'pulp', 'shop')", (self.inv.id,)),
            ("INSERT INTO investigator_skill_points (investigator_id, skill_key, archetype_points) "
             "VALUES (?, 'climb', 1000)", (self.inv.id,)),
        ]
        for sql, args in bad:
            with self.subTest(sql=sql), self.assertRaises(sqlite3.IntegrityError):
                self.conn.execute(sql, args)
        for key in ("STR", "CON", "SIZ", "DEX", "APP", "INT", "POW", "EDU"):
            self.conn.execute("UPDATE investigators SET core_characteristic=? WHERE investigator_id=?",
                              (key, self.inv.id))
        self.conn.rollback()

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


class PulpEventKindTests(unittest.TestCase):
    """Every kind PulpService writes into pulp_events is accepted by the table's CHECK (data/sql/100_pulp.sql)."""

    # typed from the service: _run(..., "<kind>", ...) per action, _apply(..., "recover_luck", ...) per
    # participant, and CAMPAIGN_RECOVERY_KIND for the campaign-level recovery row
    EXPECTED = {"scratch", "avoid_death", "ignore_fumble", "halve_sanity", "stay_conscious", "talent_spend",
                "heal", "recover_luck", "recover_luck_campaign"}

    def test_every_kind_the_service_writes_is_accepted(self):
        import re
        from cocbot.pulp import service
        src = Path(service.__file__).read_text(encoding="utf-8")
        written = set(re.findall(r'self\._run\([^)]*?"(\w+)", request_id', src))
        written |= set(re.findall(r'self\._apply\(actor_id, hero, "(\w+)"', src))
        written.add(service.CAMPAIGN_RECOVERY_KIND)
        self.assertEqual(written, self.EXPECTED)
        conn = fresh_db()
        self.addCleanup(conn.close)
        for kind in sorted(written):
            with self.subTest(kind=kind):
                luck = None if kind == service.CAMPAIGN_RECOVERY_KIND else 50
                conn.execute("INSERT INTO pulp_events (user_id, kind, luck_before, luck_after) VALUES (?, ?, ?, ?)",
                             (ALICE, kind, luck, luck))
        with self.assertRaises(sqlite3.IntegrityError):                # control: an unknown kind
            conn.execute("INSERT INTO pulp_events (user_id, kind, luck_before, luck_after) VALUES (?, 'cure', 1, 1)",
                         (ALICE,))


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
