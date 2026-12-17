"""Lane B2: Pulp hero creation services (docs/PULP.md 1.2-1.20).

Expected values come from docs/PULP.md (book pages cited per test), data/pulp/*.json for
the archetype and talent lists, and the existing standard 7e behaviour as the control.
"""
import os
import unittest

from cocbot.characters.service import InvalidState, InvestigatorService, NotFound, UnspentPoints, ValidationError
from cocbot.db.bootstrap import bootstrap
from cocbot.db.connection import connect
from cocbot.occupations import catalogue
from cocbot.occupations.service import (
    ArchetypeRejected,
    BatchRejected,
    CreationService,
    UnspentPulpPoints,
    load_archetype_points,
    load_points,
)
from cocbot.pulp import rules as R
from cocbot.pulp.service import PulpService
from tests.helpers import SeqRandom, fresh_db

ALICE, BOB = "1001", "1002"
# Pulp: HP (55+65)/5 = 24; EDU 75 -> Author EDU x4 = 300; INT 80 -> interest 160
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}
STANDARD_COUNT, PULP_COUNT = 113, 68      # data/occupations (existing tests); docs/PULP.md section 6


def codes(msgs):
    return [getattr(m, "code", None) for m in msgs]


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()
        # the Pulp file is present whatever the start-up wiring (scope keeps the standard file intact)
        catalogue.sync_builtin(self.conn, catalogue.PULP_CATALOGUE_PATH, scope=catalogue.SCOPE_PULP)
        self.inv_svc = InvestigatorService(self.conn)
        self.svc = CreationService(self.conn)
        self.pulp = PulpService(self.conn)
        self.hero = self.inv_svc.create(ALICE, "Ada", ruleset="pulp")
        self.inv_svc.set_characteristics(ALICE, self.hero.id, FULL)
        self.std = self.inv_svc.create(BOB, "Bram", ruleset="coc7e")
        self.inv_svc.set_characteristics(BOB, self.std.id, FULL)

    def tearDown(self):
        self.conn.close()

    def author(self, other_pick="climb"):
        """Pulp Author (p. 26): slot 3 Natural World/Occult, slot 4 Language (Other), named since lane S
        (Latin here), slot 7 any one skill."""
        from cocbot.specializations import ensure
        self.svc.set_occupation(ALICE, self.hero.id, "pulp_author")
        self.svc.set_pick(ALICE, self.hero.id, 3, 0, "occult")
        self.svc.set_pick(ALICE, self.hero.id, 4, 0, ensure(self.svc.conn, "language_foreign", "Latin"))
        return self.svc.set_pick(ALICE, self.hero.id, 7, 0, other_pick)

    def skills(self, inv_id, owner=ALICE):
        return self.inv_svc.get(owner, inv_id).skills


# --- item 1: catalogue ------------------------------------------------------------------------

class CatalogueTests(Base):
    def active(self, pulp):
        op = "LIKE" if pulp else "NOT LIKE"
        return self.conn.execute(f"SELECT COUNT(*) FROM occupations WHERE retired=0 AND key {op} 'pulp\\_%' ESCAPE '\\'"
                                 ).fetchone()[0]

    def test_neither_file_retires_the_other(self):
        """Fail-before: sync_builtin retired every built-in key missing from the one file it was given
        (lane A report, baseline gap)."""
        self.assertEqual((self.active(False), self.active(True)), (STANDARD_COUNT, PULP_COUNT))
        self.assertEqual(catalogue.sync_builtin(self.conn)["retired"], 0)                    # standard file alone
        self.assertEqual(catalogue.sync_builtin(self.conn, catalogue.PULP_CATALOGUE_PATH)["retired"], 0)
        self.assertEqual((self.active(False), self.active(True)), (STANDARD_COUNT, PULP_COUNT))
        out = catalogue.sync_all(self.conn, [(catalogue.SCOPE_STANDARD, catalogue.CATALOGUE_PATH),
                                             (catalogue.SCOPE_PULP, catalogue.PULP_CATALOGUE_PATH)])
        self.assertEqual(out, [("standard", STANDARD_COUNT, 0), ("pulp", PULP_COUNT, 0)])

    def _bootstrap(self, **env):
        saved = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        try:
            logs = []
            bootstrap(self.conn, log=logs.append)
            return logs
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_disabled_or_missing_pulp_file_retires_nothing(self):
        logs = self._bootstrap(COC_PULP_OCCUPATIONS_PATH="none")
        self.assertTrue(any("Pulp occupation catalogue disabled" in line for line in logs))
        self.assertEqual((self.active(False), self.active(True)), (STANDARD_COUNT, PULP_COUNT))
        logs = self._bootstrap(COC_PULP_OCCUPATIONS_PATH="/nonexistent/pulp.json")
        self.assertTrue(any("not found" in line for line in logs))
        self.assertEqual((self.active(False), self.active(True)), (STANDARD_COUNT, PULP_COUNT))

    def _fresh(self, **env):
        """Bootstrap a new database under ``env`` (None = unset); returns (standard, pulp) row counts and logs."""
        names = ("COC_OCCUPATIONS_PATH", "COC_PULP_OCCUPATIONS_PATH")
        saved = {k: os.environ.get(k) for k in names}
        for k in names:
            os.environ.pop(k, None)
        os.environ.update({k: v for k, v in env.items() if v is not None})
        try:
            conn = connect(":memory:")
            logs = []
            bootstrap(conn, log=logs.append)
            pulp = conn.execute("SELECT COUNT(*) FROM occupations WHERE key LIKE 'pulp\\_%' ESCAPE '\\'").fetchone()[0]
            total = conn.execute("SELECT COUNT(*) FROM occupations").fetchone()[0]
            conn.close()
            return (total - pulp, pulp), logs
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_pulp_variable_rule(self):
        """Dispatcher rule: unset loads the bundled Pulp file unless COC_OCCUPATIONS_PATH is set;
        "none" disables it; a path loads that file; "bundled" loads the shipped file."""
        self.assertEqual(self._fresh()[0], (STANDARD_COUNT, PULP_COUNT))
        self.assertEqual(self._fresh(COC_PULP_OCCUPATIONS_PATH="none")[0], (STANDARD_COUNT, 0))
        self.assertEqual(self._fresh(COC_PULP_OCCUPATIONS_PATH=str(catalogue.PULP_CATALOGUE_PATH))[0],
                         (STANDARD_COUNT, PULP_COUNT))
        counts, logs = self._fresh(COC_OCCUPATIONS_PATH="none")                  # operator took over: no Pulp
        self.assertEqual(counts, (0, 0))
        self.assertTrue(any("Pulp occupation catalogue not loaded" in line for line in logs))
        self.assertEqual(self._fresh(COC_OCCUPATIONS_PATH="none", COC_PULP_OCCUPATIONS_PATH="bundled")[0],
                         (0, PULP_COUNT))
        self.assertEqual(self._fresh(COC_OCCUPATIONS_PATH="/nonexistent/x.json")[0], (0, 0))

    def test_search_count_find_by_ruleset(self):
        """docs/PULP.md 1.11: a Pulp hero sees the Pulp entries first and may take any occupation."""
        self.assertEqual(catalogue.count_visible(self.conn, ALICE), STANDARD_COUNT)                 # control
        self.assertEqual(catalogue.count_visible(self.conn, ALICE, ruleset="coc7e"), STANDARD_COUNT)
        self.assertEqual(catalogue.count_visible(self.conn, ALICE, ruleset="pulp"), STANDARD_COUNT + PULP_COUNT)
        self.assertFalse([o for o in catalogue.search(self.conn, ALICE, "", limit=1000) if o.era == "pulp"])
        found = catalogue.search(self.conn, ALICE, "", limit=1000, ruleset="pulp")
        self.assertEqual([o.era for o in found[:PULP_COUNT]], ["pulp"] * PULP_COUNT)
        self.assertNotIn("pulp", [o.era for o in found[PULP_COUNT:]])
        moll = catalogue.find(self.conn, ALICE, "Gun Moll", ruleset="pulp")
        self.assertEqual((moll.key, moll.credit_min, moll.credit_max), ("pulp_gun_moll", 10, 80))     # p. 30
        self.assertIsNone(catalogue.find(self.conn, ALICE, "Gun Moll"))
        self.assertIsNone(catalogue.find(self.conn, ALICE, str(moll.id), ruleset="coc7e"))
        self.assertEqual(catalogue.find(self.conn, ALICE, "accountant", ruleset="pulp").key, "accountant")

    def test_set_occupation_follows_the_ruleset(self):
        self.assertEqual(self.svc.set_occupation(ALICE, self.hero.id, "Gun Moll").occupation, "Gun Moll")
        with self.assertRaises(NotFound):
            self.svc.set_occupation(BOB, self.std.id, "pulp_gun_moll")
        self.svc.set_occupation(BOB, self.std.id, "accountant")                                   # control


# --- item 0: skill lists in creation follow the ruleset ------------------------------------------

class SkillListTests(Base):
    def test_slot_options_follow_the_hero_ruleset(self):
        """Fail-before (lane B1 report A3): the slot lists used the standard 7e skill list for everyone."""
        self.svc.set_occupation(ALICE, self.hero.id, "pulp_author")
        hero = self.inv_svc.get(ALICE, self.hero.id)
        opts = self.svc.pick_options(hero, 7, 0)
        for key in ("lore", "clairvoyance", "divination", "medium", "psychometry", "telekinesis"):   # PULP.md 1.16
            self.assertIn(key, opts)
        # lane S: Lore is named (Lore (Dream)); the pick is the specialization
        from cocbot.specializations import ensure
        self.svc.set_pick(ALICE, self.hero.id, 7, 0, ensure(self.svc.conn, "lore", "Dream"))
        self.svc.set_slot_picks(ALICE, self.hero.id, 7, ["telekinesis"])
        # control: a standard 7e investigator never gets the psychic skills (Lore is standard since lane S)
        self.svc.set_occupation(BOB, self.std.id, "accountant")
        std = self.inv_svc.get(BOB, self.std.id)
        std_opts = self.svc.pick_options(std, 6, 0)
        self.assertFalse({"telekinesis", "clairvoyance"} & set(std_opts))
        self.assertIn("lore", std_opts)
        with self.assertRaises(ValidationError):
            self.svc.set_pick(BOB, self.std.id, 6, 0, "clairvoyance")
        with self.assertRaises(ValidationError):
            self.svc.set_slot_picks(BOB, self.std.id, 6, ["telekinesis", "charm"])


# --- item 2: archetype ------------------------------------------------------------------------

class ArchetypeTests(Base):
    def test_core_characteristic_rules(self):
        """docs/PULP.md 1.2, 1.3; archetypes.json: Beefcake STR (p. 16), Adventurer DEX or APP (p. 15)."""
        r = self.pulp.set_archetype(ALICE, self.hero.id, "beefcake")
        self.assertEqual((r.archetype_key, r.core, r.investigator.core_characteristic), ("beefcake", "STR", "STR"))
        with self.assertRaises(ValidationError) as e:
            self.pulp.set_archetype(ALICE, self.hero.id, "adventurer")
        self.assertEqual(e.exception.args[0].code, "archetype_core_required")
        self.assertEqual(self.pulp.set_archetype(ALICE, self.hero.id, "adventurer", "app").core, "APP")
        with self.assertRaises(ValidationError):
            self.pulp.set_archetype(ALICE, self.hero.id, "adventurer", "STR")
        with self.assertRaises(ValidationError):
            self.pulp.set_archetype(ALICE, self.hero.id, "wizard")
        with self.assertRaises(InvalidState):
            self.pulp.set_archetype(BOB, self.std.id, "beefcake")             # control: standard 7e
        self.inv_svc.finalize(ALICE, self.hero.id)                             # basic sheet, no occupation
        with self.assertRaises(InvalidState):
            self.pulp.set_archetype(ALICE, self.hero.id, "beefcake")           # drafts only

    def test_changing_archetype_drops_points_it_does_not_list(self):
        """Beefcake lists Climb and Listen; Dreamer lists Listen, not Climb (archetypes.json, pp. 16-17)."""
        self.author()
        self.pulp.set_archetype(ALICE, self.hero.id, "beefcake")
        self.svc.allocate_archetype(ALICE, self.hero.id, {"climb": 30, "listen": 20})
        r = self.pulp.set_archetype(ALICE, self.hero.id, "dreamer")
        self.assertEqual(r.dropped, (("climb", 30),))
        self.assertEqual(load_archetype_points(self.conn, self.hero.id), {"listen": 20})
        self.assertEqual(r.investigator.skills.get("listen"), 20 + 20)
        self.assertNotIn("climb", r.investigator.skills)                      # back to base
        cleared = self.pulp.clear_archetype(ALICE, self.hero.id)
        self.assertEqual((cleared.dropped, cleared.investigator.archetype_key,
                          cleared.investigator.core_characteristic), ((("listen", 20),), None, None))
        self.assertEqual(load_archetype_points(self.conn, self.hero.id), {})


# --- item 3: talents ---------------------------------------------------------------------------

class TalentTests(Base):
    def test_creation_talent_set(self):
        """docs/PULP.md 1.8 (two talents), 1.9 (Cold Blooded must take Hardened), 1.20 (0-4)."""
        with self.assertRaises(ValidationError):
            self.pulp.set_creation_talents(ALICE, self.hero.id, ["keen_vision", "endurance", "lucky"])
        with self.assertRaises(ValidationError):
            self.pulp.set_creation_talents(ALICE, self.hero.id, ["keen_vision", "flying"])
        with self.assertRaises(ValidationError):
            self.pulp.set_creation_talents(ALICE, self.hero.id, ["keen_vision", "keen_vision"])
        r = self.pulp.set_creation_talents(ALICE, self.hero.id, ["keen_vision"])
        self.assertEqual((r.talents, codes(r.problems)), (("keen_vision",), ["talents_too_few"]))
        self.pulp.set_archetype(ALICE, self.hero.id, "cold_blooded")
        r = self.pulp.set_creation_talents(ALICE, self.hero.id, ["keen_vision", "endurance"])
        self.assertEqual(codes(r.problems), ["talent_required_missing"])
        r = self.pulp.set_creation_talents(ALICE, self.hero.id, ["hardened", "endurance"])
        self.assertEqual((r.talents, r.problems), (("hardened", "endurance"), ()))
        self.assertEqual(self.inv_svc.get(ALICE, self.hero.id).talents, ("hardened", "endurance"))
        r = self.pulp.set_creation_talents(ALICE, self.hero.id, ["hardened", "endurance", "lucky"], allowed=3)
        self.assertEqual(r.problems, ())
        with self.assertRaises(InvalidState):
            self.pulp.set_creation_talents(BOB, self.std.id, ["keen_vision"])       # control: standard 7e

    def test_mythos_knowledge_during_creation(self):
        """talents.json mythos_knowledge (p. 26): Cthulhu Mythos 10 while held; Maximum SAN 99 - 10."""
        self.inv_svc.set_characteristics(ALICE, self.hero.id, {"POW": 95})
        self.inv_svc.set_resources(ALICE, self.hero.id, san=95)
        r = self.pulp.set_creation_talents(ALICE, self.hero.id, ["mythos_knowledge", "keen_vision"])
        self.assertEqual(r.investigator.skills.get("cthulhu_mythos"), 10)
        self.assertEqual((r.investigator.derived().san_max, r.investigator.san_current), (89, 89))
        r = self.pulp.set_creation_talents(ALICE, self.hero.id, ["keen_vision", "endurance"])
        self.assertNotIn("cthulhu_mythos", r.investigator.skills)                  # undone
        # with an occupation the allocation sync keeps it, and the creation check does not flag it
        self.author()
        self.pulp.set_creation_talents(ALICE, self.hero.id, ["mythos_knowledge", "keen_vision"])
        self.assertEqual(self.skills(self.hero.id).get("cthulhu_mythos"), 10)
        self.assertNotIn("mythos_no_raise", codes(self.svc.check(ALICE, self.hero.id).errors))
        self.assertNotIn("manual_mythos", codes(self.svc.check(ALICE, self.hero.id).errors))
        # CX6: a draft's talents change only on the Talents step (set_creation_talents above undoes the skill)
        with self.assertRaises(InvalidState) as e:
            self.pulp.remove_talent(ALICE, self.hero.id, "mythos_knowledge")
        self.assertEqual(e.exception.args[0].code, "pulp_talent_draft")

    def test_award_and_insane_talents(self):
        """docs/PULP.md 2.19 (awards), 3.3 (insane talents, tables.json insane_talents)."""
        self.inv_svc.finalize(ALICE, self.hero.id)
        c = self.pulp.add_talent(ALICE, self.hero.id, "mythos_knowledge", "pulp", "award")
        self.assertEqual((c.skill_changes, c.investigator.skills.get("cthulhu_mythos")), ((("cthulhu_mythos", 0, 10),), 10))
        self.pulp.remove_talent(ALICE, self.hero.id, "mythos_knowledge")
        self.assertEqual(self.skills(self.hero.id).get("cthulhu_mythos"), 10)     # finished: progression is manual
        c = self.pulp.add_talent(ALICE, self.hero.id, "insane_skill_augmentation", "insane", "insanity")
        self.assertEqual(self.inv_svc.get(ALICE, self.hero.id).talents, ("insane_skill_augmentation",))
        for bad in (("keen_vision", "insane", "insanity"), ("insane_strength", "pulp", "award"),
                    ("keen_vision", "pulp", "insanity"), ("keen_vision", "pulp", "creation"),
                    ("insane_skill_augmentation", "insane", "insanity")):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                self.pulp.add_talent(ALICE, self.hero.id, *bad)
        with self.assertRaises(NotFound):
            self.pulp.remove_talent(ALICE, self.hero.id, "keen_vision")
        with self.assertRaises(InvalidState):
            self.pulp.add_talent(BOB, self.std.id, "keen_vision", "pulp", "award")   # control: standard 7e

    def test_random_talents(self):
        """docs/PULP.md 1.8: 1D4 table (physical, mental, combat, miscellaneous), 1D10 talent;
        duplicates re-rolled. Table 3 roll 1 Keen Vision (p. 24), table 4 roll 2 Resilient (p. 25)."""
        rolled = R.random_talents(2, SeqRandom([1, 1, 1, 1, 2, 2]))
        self.assertEqual([(t.table_roll, t.entry_roll, t.key) for t in rolled],
                         [(1, 1, "keen_vision"), (2, 2, "resilient")])


# --- item 4: the third budget -------------------------------------------------------------------

class ArchetypePointTests(Base):
    def setUp(self):
        super().setUp()
        self.author()
        self.pulp.set_archetype(ALICE, self.hero.id, "beefcake")      # 100 points; climb, listen, swim... (p. 16)

    def test_budget_list_and_separate_tracking(self):
        """docs/PULP.md 1.13: 100 points, only on the archetype's skills, kept apart from the others."""
        inv, res = self.svc.allocate_archetype(ALICE, self.hero.id, {"climb": 60, "listen": 40})
        self.assertEqual((res.budget, res.spent_after, res.remaining_after), (100, 100, 0))
        self.assertEqual(inv.skills["climb"], 20 + 60)
        self.assertEqual(load_points(self.conn, self.hero.id)["climb"], (0, 0))       # pairs untouched
        c = self.svc.check(ALICE, self.hero.id)
        self.assertEqual((c.archetype_budget, c.archetype_spent, c.archetype_remaining), (100, 100, 0))
        for proposal, code in (({"swim": 1}, "arch_over"), ({"climb": 50, "library_use": 10}, "arch_not_allowed"),
                               ({"cthulhu_mythos": 5}, "batch_mythos")):
            with self.subTest(proposal=proposal), self.assertRaises(ArchetypeRejected) as e:
                self.svc.allocate_archetype(ALICE, self.hero.id, proposal)
            self.assertIn(code, codes(e.exception.result.errors))
        self.assertEqual(load_archetype_points(self.conn, self.hero.id), {"climb": 60, "listen": 40})   # unchanged

    def test_group_tokens_expand(self):
        """Adventurer lists Fighting (any): the @combat token covers every combat skill (p. 15)."""
        self.pulp.set_archetype(ALICE, self.hero.id, "adventurer", "DEX")
        self.svc.allocate_archetype(ALICE, self.hero.id, {"sword": 10})
        self.assertEqual(self.skills(self.hero.id)["sword"], 20 + 10)

    def test_value_is_base_plus_three_budgets_and_no_99_cap(self):
        """docs/PULP.md 1.15: no 99 cap for Pulp heroes; the bot's 0-200 range (SKILL_MAX) still applies."""
        self.svc.allocate_batch(ALICE, self.hero.id, {"climb": (50, 30)})
        self.svc.allocate_archetype(ALICE, self.hero.id, {"climb": 60})
        self.assertEqual(self.skills(self.hero.id)["climb"], 20 + 50 + 30 + 60)       # 160
        self.assertNotIn("over_max", codes(self.svc.check(ALICE, self.hero.id).errors))
        with self.assertRaises(BatchRejected) as e:
            self.svc.allocate_batch(ALICE, self.hero.id, {"climb": (50, 71)})          # 201
        self.assertEqual(codes(e.exception.result.errors), ["pulp_over_limit"])
        # control: standard 7e keeps the 99 creation cap
        self.svc.set_occupation(BOB, self.std.id, "accountant")
        self.svc.set_pick(BOB, self.std.id, 6, 0, "climb")
        with self.assertRaises(BatchRejected) as e:
            self.svc.allocate_batch(BOB, self.std.id, {"climb": (50, 30)})
        self.assertEqual(codes(e.exception.result.errors), ["batch_over_max"])

    def test_pair_edits_keep_archetype_points(self):
        """Fail-before: clearing a skill's occupation and interest points deleted its whole row."""
        self.svc.allocate_batch(ALICE, self.hero.id, {"climb": (0, 30)})
        self.svc.allocate_archetype(ALICE, self.hero.id, {"climb": 40})
        self.svc.allocate_batch(ALICE, self.hero.id, {"climb": (0, 0)})
        self.assertEqual(load_archetype_points(self.conn, self.hero.id), {"climb": 40})
        self.assertEqual(self.skills(self.hero.id)["climb"], 20 + 40)

    def test_no_age_warning_for_pulp(self):
        """docs/PULP.md 1.4: Pulp uses no age modifiers, so the age-adjustment warning is not shown."""
        self.assertNotIn("warn_age", codes(self.svc.check(ALICE, self.hero.id).warnings))
        self.svc.set_occupation(BOB, self.std.id, "accountant")                     # control: standard 7e
        self.assertIn("warn_age", codes(self.svc.check(BOB, self.std.id).warnings))

    def test_unlock_needs_talent_is_a_warning(self):
        """docs/PULP.md 1.17: Lore and the psychic skills need their talent; a warning, not an error. Lane S:
        the points go on a Lore specialization (Lore itself takes none)."""
        from cocbot.specializations import ensure
        dream = ensure(self.svc.conn, "lore", "Dream")
        self.svc.allocate_batch(ALICE, self.hero.id, {dream: (0, 10), "telekinesis": (0, 10)})
        c = self.svc.check(ALICE, self.hero.id)
        self.assertEqual(codes(c.warnings).count("warn_needs_talent"), 2)
        self.assertNotIn("warn_needs_talent", codes(c.errors))
        self.pulp.set_creation_talents(ALICE, self.hero.id, ["lore", "psychic_power"])
        self.assertNotIn("warn_needs_talent", codes(self.svc.check(ALICE, self.hero.id).warnings))


class FinalizeTests(Base):
    def spend_all(self):
        """Author: 300 occupation points, 160 interest; Beefcake 100 archetype points."""
        self.author()
        self.svc.allocate_batch(ALICE, self.hero.id, {
            "credit_rating": (20, 0), "literature": (70, 0), "history": (70, 0), "library_use": (70, 0),
            "occult": (70, 0), "climb": (0, 80), "listen": (0, 80)})

    def test_pulp_hero_needs_archetype_and_talents(self):
        self.spend_all()
        with self.assertRaises(InvalidState) as e:
            self.inv_svc.finalize(ALICE, self.hero.id)
        errors = e.exception.args[0].params["errors"]
        self.assertEqual(codes(errors), ["archetype_required", "talents_too_few"])
        self.pulp.set_archetype(ALICE, self.hero.id, "beefcake")
        self.inv_svc.set_characteristics(ALICE, self.hero.id, {"STR": 80})   # FX1: a value a core roll can give
        self.pulp.set_creation_talents(ALICE, self.hero.id, ["keen_vision", "endurance"])
        self.svc.allocate_archetype(ALICE, self.hero.id, {"climb": 50, "listen": 40})
        with self.assertRaises(UnspentPulpPoints) as e:
            self.inv_svc.finalize(ALICE, self.hero.id)
        self.assertEqual((e.exception.occupation, e.exception.interest, e.exception.archetype), (0, 0, 10))
        self.assertIsInstance(e.exception, UnspentPoints)                       # callers catching it still work
        self.assertEqual(self.svc.check(ALICE, self.hero.id).unspent, (0, 0))    # the pair is unchanged
        inv = self.inv_svc.finalize(ALICE, self.hero.id, confirm_unspent=True)
        self.assertEqual((inv.status, inv.skills["climb"]), ("ready", 20 + 80 + 50))   # 150: no 99 cap

    def test_talent_number_in_force(self):
        self.spend_all()
        self.pulp.set_archetype(ALICE, self.hero.id, "beefcake")
        self.inv_svc.set_characteristics(ALICE, self.hero.id, {"STR": 80})   # FX1: a value a core roll can give
        self.svc.allocate_archetype(ALICE, self.hero.id, {"climb": 50, "listen": 50})
        self.pulp.set_creation_talents(ALICE, self.hero.id, ["keen_vision"], allowed=1)
        with self.assertRaises(InvalidState):
            self.inv_svc.finalize(ALICE, self.hero.id)                       # default 2 is in force
        self.assertEqual(self.inv_svc.finalize(ALICE, self.hero.id, talents_allowed=1).status, "ready")

    def test_without_occupation_keeps_the_basic_sheet(self):
        self.assertEqual(self.inv_svc.finalize(ALICE, self.hero.id).status, "ready")      # no archetype needed

    def test_standard_7e_finalize_unchanged(self):
        self.svc.set_occupation(BOB, self.std.id, "accountant")
        self.svc.set_pick(BOB, self.std.id, 6, 0, "psychology")
        self.svc.set_pick(BOB, self.std.id, 6, 1, "charm")
        self.svc.allocate(BOB, self.std.id, "credit_rating", occupation_points=30)
        with self.assertRaises(UnspentPoints) as e:
            self.inv_svc.finalize(BOB, self.std.id)
        self.assertNotIsInstance(e.exception, UnspentPulpPoints)
        c = self.svc.check(BOB, self.std.id)
        self.assertEqual((c.archetype_budget, c.archetype_unspent), (None, 0))
        self.assertNotIn("archetype_required", codes(c.errors))


if __name__ == "__main__":
    unittest.main()
