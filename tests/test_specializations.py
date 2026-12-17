"""Lane S: skill specializations (Language (French), Pilot (Aircraft), Survival (Arctic), Lore (Dream)) and
Lore for standard 7e.

Expected values come from the lane brief (D1-D12, invariants I1-I9), the book lists it names (Pilot:
Aircraft, Boat, Dirigible, Balloon; Survival: Desert, Sea, Arctic; Lore: Dream, Necronomicon, UFO,
Vampire, Werewolf, Yaddithian; Language: none) and the catalogues (data/occupations/occupations.json:
Antiquarian has a fixed Language (Other) in slot 4 and "any one skill" in slot 7; data/pulp/archetypes.json:
Adventurer lists language_foreign, pilot and survival, Beefcake none of them). Nothing here is read back
from the code under test.
"""
import asyncio
import os
import shutil
import sqlite3
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.helpers import fresh_db

try:
    from tests.test_discord_layer import HAVE_DISCORD, as_discord, fake_interaction, set_input
    from tests.test_pulp_discord_creation import CJK, check_embed_limits, check_view_limits, screen_texts
except ImportError:                                    # pragma: no cover
    HAVE_DISCORD = False

ALICE, BOB = 111111111111111111, 222222222222222222
GUILD = 900000000000000001
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 50, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}
LANGS = ("en", "zh", "both")
ANTIQUARIAN_LANGUAGE_SLOT, ANTIQUARIAN_ANY_SLOT = 4, 7


def codes(msgs):
    return [getattr(m, "code", None) for m in msgs]


class Base(unittest.TestCase):
    def setUp(self):
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.service import CreationService
        self.conn = fresh_db()
        self.addCleanup(self.conn.close)
        self.inv = InvestigatorService(self.conn)
        self.svc = CreationService(self.conn)

    def seven(self, owner=ALICE, name="Bram", occupation="antiquarian"):
        inv = self.inv.create(owner, name, "coc7e")
        self.inv.set_characteristics(owner, inv.id, FULL)
        if occupation:
            self.svc.set_occupation(owner, inv.id, occupation)
        return inv.id

    def pulp(self, owner=ALICE, archetype="adventurer", occupation="pulp_archaeologist"):
        from cocbot.pulp.service import PulpService
        inv = self.inv.create(owner, "Ada", "pulp")
        PulpService(self.conn).set_archetype(owner, inv.id, archetype, "DEX" if archetype == "adventurer" else "STR")
        self.inv.set_characteristics(owner, inv.id, dict(FULL, DEX=80, STR=80))
        if occupation:
            self.svc.set_occupation(owner, inv.id, occupation)
        return inv.id

    def name(self, family, label):
        from cocbot.specializations import ensure
        return ensure(self.conn, family, label)

    def get(self, inv_id, owner=ALICE):
        return self.inv.get(owner, inv_id)


# --- I1 one definition per name, shared ------------------------------------------------------------

class NamingTests(Base):
    def test_same_label_any_spelling_is_one_definition_two_labels_two(self):
        french = self.name("language_foreign", "French")
        self.assertEqual(french, "language_foreign__french")
        for spelling in ("french", "  FRENCH ", "French"):
            self.assertEqual(self.name("language_foreign", spelling), french)
        self.assertEqual(self.name("language_foreign", "Old  norse"), "language_foreign__old_norse")
        self.assertEqual(self.name("language_foreign", "old Norse"), "language_foreign__old_norse")
        arabic = self.name("language_foreign", "Arabic")
        rows = self.conn.execute("SELECT key, parent_key, spec_label, category_key, base, ruleset FROM skill_defs "
                                 "WHERE parent_key IS NOT NULL ORDER BY key").fetchall()
        self.assertEqual([tuple(r) for r in rows], [
            (arabic, "language_foreign", "Arabic", "general", 1, None),
            (french, "language_foreign", "French", "general", 1, None),
            ("language_foreign__old_norse", "language_foreign", "Old norse", "general", 1, None)])
        names = dict(self.conn.execute("SELECT i.lang, i.name FROM skill_def_i18n i JOIN skill_defs sd "
                                       "ON sd.skill_id = i.skill_id WHERE sd.key = ?", (french,)).fetchall())
        self.assertEqual(names, {"en": "Language (French)", "zh": "外语 (French)"})
        self.assertEqual(self.name("pilot", "aircraft"), "pilot__aircraft")
        self.assertEqual(self.conn.execute("SELECT base, category_key FROM skill_defs WHERE key='pilot__aircraft'")
                         .fetchone()[:], (1, "general"))
        self.assertEqual(self.conn.execute("SELECT base FROM skill_defs WHERE key=?",
                                           (self.name("survival", "Arctic"),)).fetchone()[0], 10)

    def test_another_player_sees_and_picks_one_someone_else_named(self):
        from cocbot.specializations import name_options
        a = self.seven(ALICE)
        b = self.seven(BOB, "Bo")
        french = self.name("language_foreign", "French")           # named by Alice's play
        self.svc.set_pick(ALICE, a, ANTIQUARIAN_LANGUAGE_SLOT, 0, french)
        self.assertIn(("French", french), name_options(self.conn, "language_foreign", b))
        self.svc.set_pick(BOB, b, ANTIQUARIAN_LANGUAGE_SLOT, 0, "Language (French)")
        self.svc.allocate(BOB, b, "Language (French)", occupation_points=30)
        self.assertEqual(self.get(b, BOB).skills[french], 31)

    def test_two_requests_naming_the_same_one_at_once_get_one_row(self):
        """Planted race: the second request's existence check ran before the first one's insert."""
        from cocbot import specializations as S
        first = S.ensure(self.conn, "survival", "Jungle")

        class Racing:                                   # answers "not there yet" to the first existence check
            def __init__(self, conn):
                self.conn, self.fooled = conn, False

            def execute(self, sql, params=()):
                if not self.fooled and sql.startswith("SELECT 1 FROM skill_defs WHERE key"):
                    self.fooled = True
                    return SimpleNamespace(fetchone=lambda: None)
                return self.conn.execute(sql, params)

            def __getattr__(self, name):
                return getattr(self.conn, name)
        self.assertEqual(S.ensure(Racing(self.conn), "survival", "jungle"), first)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM skill_defs WHERE key=?", (first,)).fetchone()[0], 1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM skill_def_i18n i JOIN skill_defs sd ON "
                                           "sd.skill_id=i.skill_id WHERE sd.key=?", (first,)).fetchone()[0], 2)

    def test_a_family_holds_at_most_200(self):
        """Lane F (F2 d): the limit counts definitions in use."""
        from cocbot.characters.service import ValidationError
        from cocbot.specializations import drop_unused
        a = self.seven()
        for n in range(200):                            # each one used: a point row on Alice's hero
            self.conn.execute("INSERT INTO investigator_skill_points (investigator_id, skill_key, interest_points) "
                              "VALUES (?, ?, 1)", (a, self.name("lore", f"Tome {n}")))
        self.conn.commit()
        with self.assertRaises(ValidationError) as e:
            self.name("lore", "Tome 200")
        self.assertEqual(e.exception.args[0].code, "spec_too_many")
        self.assertEqual(self.name("lore", "Tome 7"), "lore__tome_7")     # an existing one is still found
        # a use goes, its definition goes with it, and the place is free again
        self.conn.execute("DELETE FROM investigator_skill_points WHERE skill_key = 'lore__tome_3'")
        self.assertEqual(drop_unused(self.conn), 1)
        self.assertEqual(self.name("lore", "Tome 200"), "lore__tome_200")


# --- I7 labels ------------------------------------------------------------------------------------------

class LabelTests(Base):
    def test_refused_characters_line_breaks_and_length(self):
        from cocbot.characters.service import ValidationError
        from cocbot.specializations import clean_label
        for text in ("Fr*nch", "a_b", "x~y", "x|y", "x`y", "x>y", "#lang", "@everyone", "Lore: Dream",
                     "French (Paris)", "x[y]", "x{y}", "x<y"):
            with self.subTest(text=text), self.assertRaises(ValidationError) as e:
                clean_label(text)
            self.assertEqual(e.exception.args[0].code, "spec_label_chars")
        with self.assertRaises(ValidationError) as e:
            clean_label("Old\nNorse")
        self.assertEqual(e.exception.args[0].code, "spec_label_newline")
        with self.assertRaises(ValidationError) as e:
            clean_label("   ")
        self.assertEqual(e.exception.args[0].code, "spec_label_empty")
        with self.assertRaises(ValidationError) as e:
            clean_label("x" * 25)
        self.assertEqual(e.exception.args[0].code, "spec_label_long")
        self.assertEqual(clean_label("y" * 24), "y" * 24)            # the spelling as typed (lane G, G1b)
        self.assertEqual(clean_label("  old   norse "), "old norse")
        with self.assertRaises(ValidationError):                  # and nothing was written
            self.name("language_foreign", "Fr*nch")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM skill_defs WHERE parent_key IS NOT NULL")
                         .fetchone()[0], 0)

    def test_a_non_latin_label_works_and_keeps_its_key(self):
        key = self.name("language_foreign", "普通话")
        self.assertRegex(key, r"^language_foreign___[0-9a-f]{16}$")      # lane F (F4 b): a hash of the normal form
        self.assertEqual(self.name("language_foreign", " 普通话 "), key)
        self.assertNotEqual(self.name("language_foreign", "粤语"), key)
        from cocbot.db.repo_skill_defs import resolve_skill
        self.assertEqual(resolve_skill("外语 (普通话)", conn=self.conn).key, key)
        self.assertEqual(resolve_skill("Language (普通话)", conn=self.conn).key, key)
        self.assertEqual(self.name("language_foreign", "Français"), "language_foreign__francais")


# --- I2 lists and totals; D12 /check --------------------------------------------------------------------

class ListTests(Base):
    def test_general_lists_do_not_grow_and_children_follow_their_parent(self):
        from cocbot.occupations.service import all_skill_keys, skill_offered
        from cocbot.ui.skill_picker import group_of
        before = (len(all_skill_keys(self.conn, "coc7e")), len(all_skill_keys(self.conn, "pulp")))
        self.assertEqual(before, (86, 91))                         # 85 + Lore (lane S); + 5 psychic for Pulp
        for family, label in (("language_foreign", "French"), ("pilot", "Boat"), ("survival", "Sea"),
                              ("lore", "Dream")):
            self.name(family, label)
        self.assertEqual((len(all_skill_keys(self.conn, "coc7e")), len(all_skill_keys(self.conn, "pulp"))), before)
        self.assertTrue(skill_offered(self.conn, "coc7e", "lore__dream"))
        self.assertTrue(skill_offered(self.conn, "pulp", "language_foreign__french"))
        self.assertEqual(group_of("language_foreign__french"), "knowledge")
        self.assertEqual(group_of("pilot__boat"), "technical")

    def test_check_resolves_by_name_and_alias_and_the_generic_rolls_at_base(self):
        from cocbot.characters.check_target import resolve_check_target
        a = self.seven()
        french = self.name("language_foreign", "French")
        self.svc.set_pick(ALICE, a, ANTIQUARIAN_LANGUAGE_SLOT, 0, french)
        self.svc.allocate(ALICE, a, french, occupation_points=40)
        self.inv.select(ALICE, a, GUILD)
        for text, shown in (("Language (French)", "Language (French)"), ("language(french)", "Language (French)"),
                            ("外语 (French)", "外语 (French)"),        # shown in the language typed
                            ("language_foreign__french", "Language (French)")):
            with self.subTest(text=text):
                t = resolve_check_target(self.conn, ALICE, GUILD, text)
                self.assertEqual((t.key, t.value, t.label), (french, 41, shown))
        t = resolve_check_target(self.conn, ALICE, GUILD, "Language(Foreign)")
        self.assertEqual((t.key, t.value), ("language_foreign", 1))


# --- I3 I4 I5 points and occupation choices -------------------------------------------------------------

class PointsTests(Base):
    def test_two_languages_each_from_the_right_budget(self):
        from cocbot.occupations.service import BatchRejected, load_points
        a = self.seven()
        french = self.name("language_foreign", "French")
        self.svc.set_pick(ALICE, a, ANTIQUARIAN_LANGUAGE_SLOT, 0, french)
        arabic = self.name("language_foreign", "Arabic")      # named with its use (lane F: F2)
        self.svc.allocate_batch(ALICE, a, {french: (40, 5), arabic: (None, 20)})
        with self.assertRaises(BatchRejected) as e:
            self.svc.allocate_batch(ALICE, a, {arabic: (10, None)})
        self.assertEqual(codes(e.exception.result.errors), ["batch_occ_not_allowed"])
        self.assertEqual(load_points(self.conn, a), {french: (40, 5), arabic: (0, 20)})
        inv = self.get(a)
        self.assertEqual((inv.skills[french], inv.skills[arabic]), (46, 21))
        check = self.svc.check_for(inv)
        occ_rows = {r.key for r in check.rows if r.is_occupation_skill}
        self.assertIn(french, occ_rows)
        self.assertNotIn(arabic, occ_rows)
        self.assertNotIn("language_foreign", occ_rows)
        # an occupation choice slot may take a second language (Antiquarian: any one skill)
        self.svc.set_pick(ALICE, a, ANTIQUARIAN_ANY_SLOT, 0, arabic)
        self.svc.allocate_batch(ALICE, a, {arabic: (10, None)})
        self.assertEqual(load_points(self.conn, a)[arabic], (10, 20))

    def test_the_generic_never_gains_points_through_any_call(self):
        from cocbot.characters.service import ValidationError
        from cocbot.occupations.rules import MODE_ADD
        from cocbot.occupations.service import ArchetypeRejected, BatchRejected, load_points
        a = self.seven()
        with self.assertRaises(BatchRejected) as e:
            self.svc.allocate(ALICE, a, "Language(Foreign)", interest_points=10)
        self.assertEqual(codes(e.exception.result.errors), ["spec_points_name_free"])
        with self.assertRaises(BatchRejected) as e:
            self.svc.allocate_batch(ALICE, a, {"pilot": (None, 5), "survival": (None, 5)}, MODE_ADD)
        self.assertEqual(codes(e.exception.result.errors), ["spec_points_name", "spec_points_name"])
        self.assertIn("Aircraft, Boat, Dirigible, Balloon", str(e.exception.result.errors[0]))
        self.assertIn("Desert, Sea, Arctic", str(e.exception.result.errors[1]))
        with self.assertRaises(BatchRejected) as e:
            self.svc.allocate(ALICE, a, "lore", interest_points=1)
        self.assertIn("Dream, Necronomicon, UFO, Vampire, Werewolf, Yaddithian", str(e.exception.result.errors[0]))
        # a hand-entered value on the generic cannot be converted into points either
        self.conn.execute("INSERT INTO investigator_skills (investigator_id, skill_key, specialization, value, source) "
                          "VALUES (?, 'survival', '', 30, 'manual')", (a,))
        self.conn.commit()
        with self.assertRaises(ValidationError):
            self.svc.reconcile(ALICE, a, "survival", "convert")
        self.assertEqual(load_points(self.conn, a), {})
        # archetype points: Adventurer lists Pilot, but the bare Pilot takes none
        h = self.pulp()
        with self.assertRaises(ArchetypeRejected) as e:
            self.svc.allocate_archetype(ALICE, h, {"pilot": 10})
        self.assertEqual(codes(e.exception.result.errors), ["spec_points_name"])
        # old data: points already on a generic may be lowered
        self.conn.execute("INSERT INTO investigator_skill_points (investigator_id, skill_key, occupation_points, "
                          "interest_points) VALUES (?, 'pilot', 0, 15)", (a,))
        self.conn.commit()
        self.svc.allocate_batch(ALICE, a, {"pilot": (None, 5)})
        self.assertEqual(load_points(self.conn, a)["pilot"], (0, 5))
        with self.assertRaises(BatchRejected):
            self.svc.allocate_batch(ALICE, a, {"pilot": (None, 6)})

    def test_a_fixed_family_slot_must_be_named_and_renaming_refunds(self):
        from cocbot.characters.service import InvalidState, ValidationError
        from cocbot.occupations.rules import pick_positions
        from cocbot.occupations.service import load_points
        a = self.seven()
        occ = self.svc.occupation_of(self.get(a))
        self.assertEqual(len(pick_positions(occ)), 4)                     # slots 1, 4 (Language), 5, 7
        for slot, key in ((1, "fine_art"), (5, "charm"), (7, "climb")):
            self.svc.set_pick(ALICE, a, slot, 0, key)
        check = self.svc.check_for(self.get(a))
        self.assertIn("picks_missing", codes(check.errors))
        self.assertEqual(check.picks_missing, 1)
        with self.assertRaises(InvalidState):
            self.inv.finalize(ALICE, a, confirm_unspent=True)
        with self.assertRaises(ValidationError) as e:                     # the bare family is never the pick
            self.svc.set_pick(ALICE, a, ANTIQUARIAN_LANGUAGE_SLOT, 0, "language_foreign")
        self.assertEqual(e.exception.args[0].code, "spec_pick_name")
        with self.assertRaises(ValidationError) as e:                     # another family does not fit the slot
            self.svc.set_pick(ALICE, a, ANTIQUARIAN_LANGUAGE_SLOT, 0, self.name("pilot", "Boat"))
        self.assertEqual(e.exception.args[0].code, "pick_not_option")
        french = self.name("language_foreign", "French")
        self.svc.set_pick(ALICE, a, ANTIQUARIAN_LANGUAGE_SLOT, 0, french)
        self.assertNotIn("picks_missing", codes(self.svc.check_for(self.get(a)).errors))
        self.svc.allocate_batch(ALICE, a, {french: (30, 10)})
        german = self.name("language_foreign", "German")      # named with its use (lane F: F2)
        _, refunds = self.svc.preview_slot_picks(self.get(a), ANTIQUARIAN_LANGUAGE_SLOT, [german])
        self.assertEqual(refunds, [(french, 30)])
        self.svc.set_slot_picks(ALICE, a, ANTIQUARIAN_LANGUAGE_SLOT, [german])
        self.assertEqual(load_points(self.conn, a)[french], (0, 10))      # interest points stay

    def test_an_old_pick_of_a_bare_generic_counts_as_not_made(self):
        from cocbot.occupations.service import load_picks
        a = self.seven(occupation="hunter")                                # slot: Language (Other) or Survival
        occ = self.svc.occupation_of(self.get(a))
        slot = next(i for i, s in enumerate(occ.slots) if set(s.options) == {"language_foreign", "survival"})
        self.conn.execute("INSERT INTO investigator_occupation_picks (investigator_id, slot_index, pick_index, "
                          "skill_key) VALUES (?, ?, 0, 'survival')", (a, slot))
        self.conn.commit()
        self.assertNotIn((slot, 0), load_picks(self.conn, a))
        self.assertGreaterEqual(self.svc.check_for(self.get(a)).picks_missing, 1)
        sea = self.name("survival", "Sea")
        self.svc.set_pick(ALICE, a, slot, 0, sea)                         # the choose slot takes a named one
        self.assertEqual(load_picks(self.conn, a)[(slot, 0)], sea)


# --- I6 archetype, talents, Lore ------------------------------------------------------------------------

class PulpTests(Base):
    def test_archetype_points_only_where_the_archetype_lists_the_family(self):
        from cocbot.occupations.service import ArchetypeRejected, archetype_skill_keys, load_archetype_points
        h = self.pulp()
        french = self.name("language_foreign", "French")
        self.assertNotIn(french, archetype_skill_keys(self.conn, self.get(h)))   # not held, not named here
        self.assertIn(french, archetype_skill_keys(self.conn, self.get(h), [french]))
        self.svc.allocate_archetype(ALICE, h, {french: 10})
        self.assertEqual(load_archetype_points(self.conn, h), {french: 10})
        self.assertIn(french, archetype_skill_keys(self.conn, self.get(h)))       # held now
        self.assertNotIn("arch_points_off_list", codes(self.svc.check_for(self.get(h)).errors))
        b = self.pulp(BOB, archetype="beefcake")
        with self.assertRaises(ArchetypeRejected) as e:
            self.svc.allocate_archetype(BOB, b, {french: 10})
        self.assertEqual(codes(e.exception.result.errors), ["arch_not_allowed"])

    def test_linguist_bonus_die_reaches_a_language(self):
        from cocbot.pulp.rules import check_modifiers
        self.assertEqual(check_modifiers(["linguist"], "skill", "language_foreign__french"), (1, ("linguist",), ()))
        self.assertEqual(check_modifiers(["linguist"], "skill", "pilot__boat"), (0, (), ()))
        self.assertEqual(check_modifiers(["linguist"], "skill", "language_foreign"), (1, ("linguist",), ()))

    def test_lore_specialization_warns_without_the_talent_and_is_uncommon_in_7e(self):
        from cocbot.pulp.service import PulpService
        h = self.pulp()
        dream = self.name("lore", "Dream")                     # named with its use (lane F: F2)
        self.svc.allocate(ALICE, h, dream, interest_points=10)
        warnings = self.svc.check_for(self.get(h)).warnings
        self.assertEqual([(w.code, w.params["skill"]) for w in warnings if w.code == "warn_needs_talent"],
                         [("warn_needs_talent", dream)])
        self.assertIn("Lore (Dream) has points but needs the Lore talent", " ".join(warnings))
        self.assertNotIn("warn_lore_uncommon", codes(warnings))
        PulpService(self.conn).set_creation_talents(ALICE, h, ["lore", "keen_vision"])
        self.assertNotIn("warn_needs_talent", codes(self.svc.check_for(self.get(h)).warnings))
        a = self.seven(BOB, occupation="accountant")
        self.assertNotIn("warn_lore_uncommon", codes(self.svc.check_for(self.get(a, BOB)).warnings))
        self.svc.allocate(BOB, a, dream, interest_points=10)
        warnings = self.svc.check_for(self.get(a, BOB)).warnings
        self.assertIn("warn_lore_uncommon", codes(warnings))
        self.assertIn("Lore (Dream): Lore is an uncommon skill in standard Call of Cthulhu; it needs the "
                      "Keeper's agreement.", warnings)


# --- I8 migration 104 ---------------------------------------------------------------------------------------

class MigrationTests(unittest.TestCase):
    def test_on_a_database_at_103_with_rows_twice_and_fresh(self):
        from cocbot.db.connection import connect
        from cocbot.db.migrate import MIGRATIONS_DIR, migrate
        with tempfile.TemporaryDirectory() as tmp:
            old_dir = os.path.join(tmp, "sql")
            os.mkdir(old_dir)
            for name in os.listdir(MIGRATIONS_DIR):
                if name[:3].isdigit() and int(name[:3]) <= 103:
                    shutil.copy(os.path.join(MIGRATIONS_DIR, name), old_dir)
            from pathlib import Path
            conn = connect(os.path.join(tmp, "db.sqlite3"))
            try:
                migrate(conn, Path(old_dir))
                conn.execute("INSERT INTO investigators (owner_user_id, name, status, ruleset) "
                             "VALUES ('1', 'Old', 'draft', 'pulp')")
                conn.execute("INSERT INTO investigator_skills (investigator_id, skill_key, specialization, value, "
                             "source) VALUES (1, 'lore', '', 21, 'allocation')")
                conn.execute("INSERT INTO investigator_skill_points (investigator_id, skill_key, interest_points) "
                             "VALUES (1, 'lore', 20)")
                conn.commit()
                cols = [r[1] for r in conn.execute("PRAGMA table_info(skill_defs)")]
                before = [tuple(r) for r in conn.execute(f"SELECT {', '.join(cols)} FROM skill_defs ORDER BY key")]
                tables = ("investigators", "investigator_skills", "investigator_skill_points",
                          "skill_def_i18n", "skill_def_aliases")
                old_cols = {t: ", ".join(r[1] for r in conn.execute(f"PRAGMA table_info({t})")) for t in tables}
                others = {t: [tuple(r) for r in conn.execute(f"SELECT {old_cols[t]} FROM {t} ORDER BY rowid")]
                          for t in tables}
                # 105 (roll talents), 106 (the investigator revision) and 107 (the campaign made for) follow 104; the
                # columns 104 found are unchanged
                self.assertEqual(migrate(conn), ["104_specializations.sql", "105_roll_talents.sql",
                                                  "106_investigator_rev.sql", "107_creation_campaign.sql"])
                after = [tuple(r) for r in conn.execute(f"SELECT {', '.join(cols)} FROM skill_defs ORDER BY key")]
                ruleset = cols.index("ruleset")
                lore_before = next(r for r in before if r[cols.index("key")] == "lore")
                self.assertEqual(lore_before[ruleset], "pulp")
                expected = [r if r is not lore_before else r[:ruleset] + (None,) + r[ruleset + 1:] for r in before]
                self.assertEqual(after, expected)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM skill_defs WHERE parent_key IS NOT NULL "
                                              "OR spec_label IS NOT NULL").fetchone()[0], 0)
                for t, rows in others.items():
                    self.assertEqual([tuple(r) for r in conn.execute(f"SELECT {old_cols[t]} FROM {t} ORDER BY rowid")],
                                     rows, t)
                self.assertEqual(migrate(conn), [])                      # run again: nothing to do
            finally:
                conn.close()
        conn = fresh_db()
        try:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(skill_defs)")}
            self.assertTrue({"parent_key", "spec_label"} <= cols)
            self.assertIsNone(conn.execute("SELECT ruleset FROM skill_defs WHERE key='lore'").fetchone()[0])
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM skill_defs").fetchone()[0], 91)
        finally:
            conn.close()


# --- D11 the English table -------------------------------------------------------------------------------

class DisplayTests(unittest.TestCase):
    def test_a_long_specialization_gets_its_short_family_name(self):
        from cocbot.occupations.rules import SkillRow
        from cocbot.ui.skills_panel import fit_name, panel_lines
        self.assertEqual(fit_name("language_foreign__mandarin", "Language (Mandarin)"), "Lang (Mandarin)")
        self.assertEqual(fit_name("survival__antarctica", "Survival (Antarctica)"), "Surv (Antarctica)")
        self.assertEqual(fit_name("pilot__boat", "Pilot (Boat)"), "Pilot (Boat)")
        self.assertEqual(fit_name("lore__necronomicon", "Lore (Necronomicon)"), "Lore (Necronomico…")
        self.assertEqual(fit_name("language_foreign__x", "Language (Old High German)"), "Lang (Old High Ge…")
        self.assertEqual(fit_name("operate_heavy_machinery", "Operate Heavy Machinery"), "Operate Heavy Mac…")
        lines = panel_lines([SkillRow("language_foreign__mandarin", 1, 0, 30, False)],
                            {"language_foreign__mandarin": "Language (Mandarin)"})
        self.assertEqual(lines, ["  Lang (Mandarin)     31  1+30i"])


# --- the screens: D4, D7, I9, D12 autocomplete -----------------------------------------------------------

@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class ScreenTests(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"COC_DEFAULT_RULESET": "coc7e"})
        self.env.start()
        from apps.discord_bot.main import CocBot, register_commands
        from cocbot.db.bootstrap import bootstrap
        from cocbot.db.connection import get_conn
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "bot.sqlite3")
        with get_conn(self.db) as conn:
            bootstrap(conn)
        self.loop = asyncio.new_event_loop()
        self.bot = CocBot(db_path=self.db)
        register_commands(self.bot)

    def tearDown(self):
        try:
            self.loop.run_until_complete(self.bot.close())
        except Exception:
            pass
        self.loop.close()
        self.tmp.cleanup()
        self.env.stop()

    def arun(self, coro):
        return self.loop.run_until_complete(coro)

    def build(self, factory):
        async def make():
            return factory()
        return self.arun(make())

    def conn(self):
        from cocbot.db.connection import get_conn
        return get_conn(self.db)

    def ctx(self, lang="en", user=ALICE):
        from apps.discord_bot.views import Ctx
        return Ctx(self.db, user, GUILD, lang)

    def step(self, inv_id, step=None, lang="en", user=ALICE, **state):
        from apps.discord_bot.creation_views import render_step
        return self.build(lambda: render_step(self.ctx(lang, user), inv_id, step, **state))

    def click(self, callback, *args, user=ALICE):
        it = fake_interaction(user)
        self.arun(as_discord(callback, it, *args))
        return it.response.calls[0]

    def hero(self, ruleset="coc7e", occupation="antiquarian", archetype=None, owner=ALICE, core="DEX"):
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.service import CreationService
        from cocbot.pulp.service import PulpService
        with self.conn() as conn:
            svc = InvestigatorService(conn)
            inv = svc.create(owner, "Ada", ruleset)
            if archetype:
                PulpService(conn).set_archetype(owner, inv.id, archetype, core)
            svc.set_characteristics(owner, inv.id, dict(FULL, DEX=80))
            if occupation:
                CreationService(conn).set_occupation(owner, inv.id, occupation)
            svc.select(owner, inv.id, GUILD)
        return inv.id

    def picks(self, inv_id):
        from cocbot.occupations.service import load_picks
        with self.conn() as conn:
            return load_picks(conn, inv_id)

    def points(self, inv_id):
        from cocbot.occupations.service import load_archetype_points, load_points
        with self.conn() as conn:
            return load_points(conn, inv_id), load_archetype_points(conn, inv_id)

    # D7 (a) a fixed family group on the Choices step
    def test_choices_names_the_fixed_language_and_saves_it(self):
        from apps.discord_bot.creation_views import ChoiceSpecView, ChoicesStepView
        a = self.hero()
        embed, view = self.step(a, "choices", group=1)                    # Antiquarian slot 4: Language (Other)
        self.assertIsInstance(view, ChoiceSpecView)
        self.assertIn("Language(Foreign) (name one)", embed.description)
        self.assertNotIn("✔ Language(Foreign)", embed.description)        # no longer listed as a fixed skill
        self.assertFalse(hasattr(view, "spec_select"))                     # no language named by anyone yet
        self.assertEqual(view.type_button.label, "Type another…")
        _, (modal,), _ = self.click(view.type_button.callback)
        self.assertEqual(modal.name_input.placeholder, "e.g. French, Arabic, Mandarin")
        self.assertIsNone(modal.points_input)
        set_input(modal.name_input, "french")
        kind, _, kw = self.click(modal.on_submit)
        self.assertEqual(self.picks(a)[(ANTIQUARIAN_LANGUAGE_SLOT, 0)], "language_foreign__french")
        self.assertIn("Saved: Language (french)", kw["content"])      # stored as typed (lane G, G1b)
        self.assertIsInstance(kw["view"], ChoicesStepView)                 # on to the next open group
        # back on the group: the menu offers it first, then nothing else (no list for languages)
        _, view = self.step(a, "choices", group=1)
        self.assertEqual([(o.label, o.description) for o in view.spec_select.options], [("french", "Yours")])

    # D7 (a) ticking a family in an "any" group, and the refund rule
    def test_ticking_pilot_in_any_group_names_it_and_renaming_waits_when_points_return(self):
        from apps.discord_bot.creation_views import ChoiceSpecView
        from cocbot.occupations.service import CreationService
        a = self.hero()
        _, view = self.step(a, "choices", group=3, query="pilot")          # slot 7: any one skill
        self.assertIn("pilot", view.picker.keys)
        _, _, kw = self.click(view.picker_selected_many, ["pilot"])
        spec = kw["view"]
        self.assertIsInstance(spec, ChoiceSpecView)
        self.assertEqual([o.label for o in spec.spec_select.options], ["Aircraft", "Boat", "Dirigible", "Balloon"])
        self.assertEqual({o.description for o in spec.spec_select.options}, {"Suggested in the rules"})
        _, (modal,), _ = self.click(spec.type_button.callback)
        self.assertEqual(modal.name_input.placeholder, "Aircraft, Boat, Dirigible, Balloon")
        self.assertTrue(hasattr(spec, "back_button"))
        spec.spec_select._values = ["Aircraft"]
        self.click(spec._on_select)
        self.assertEqual(self.picks(a)[(ANTIQUARIAN_ANY_SLOT, 0)], "pilot__aircraft")
        with self.conn() as conn:
            CreationService(conn).allocate_batch(ALICE, a, {"pilot__aircraft": (20, None)})
        _, view = self.step(a, "choices", group=3, query="pilot")
        _, _, kw = self.click(view.picker_selected_many, ["pilot"])
        spec = kw["view"]
        self.assertEqual(spec.spec_select.options[0].label, "Aircraft")    # the hero's own first
        self.assertEqual(spec.spec_select.options[0].description, "Yours")
        spec.spec_select._values = ["Boat"]
        _, _, kw = self.click(spec._on_select)
        self.assertEqual(self.picks(a)[(ANTIQUARIAN_ANY_SLOT, 0)], "pilot__aircraft")   # not saved yet
        self.assertIn("20 occupation points", kw["embed"].description)
        self.assertFalse(kw["view"].save_button.disabled)
        self.click(kw["view"].save_button.callback)
        self.assertEqual(self.picks(a)[(ANTIQUARIAN_ANY_SLOT, 0)], "pilot__boat")
        self.assertNotIn("pilot__aircraft", self.points(a)[0])

    # D7 (b) the Interest picker
    def test_interest_picker_names_survival_then_points(self):
        from apps.discord_bot.creation_views import InterestPointsModal, InterestSpecView
        a = self.hero()
        _, view = self.step(a, "allocation", picking=True, query="survival")
        self.assertIn("survival", view.picker.keys)
        _, _, kw = self.click(view.picker_selected, "survival")
        spec = kw["view"]
        self.assertIsInstance(spec, InterestSpecView)
        spec.spec_select._values = ["Arctic"]
        kind, (modal,), _ = self.click(spec._on_select)
        self.assertEqual(kind, "send_modal")
        self.assertIsInstance(modal, InterestPointsModal)
        self.assertEqual(modal.key, "survival__arctic")
        self.assertTrue(modal.title.startswith("Survival (Arctic) = 10"))
        # a new one: name and interest points in one form
        _, (modal,), _ = self.click(spec.type_button.callback)
        self.assertIsNotNone(modal.points_input)
        set_input(modal.name_input, "Jungle")
        set_input(modal.points_input, "15")
        _, _, kw = self.click(modal.on_submit)
        self.assertEqual(self.points(a)[0]["survival__jungle"], (0, 15))
        self.assertIn("Survival (Jungle)", kw["content"])
        # the hero's own specialization is in the picker now; another player's is not
        with self.conn() as conn:
            from cocbot.specializations import ensure
            ensure(conn, "survival", "Mountain")
        _, view = self.step(a, "allocation", picking=True, query="survival")
        self.assertIn("survival__jungle", view.picker.keys)
        self.assertNotIn("survival__mountain", view.picker.keys)
        self.assertNotIn("survival__arctic", view.picker.keys)

    # D7 (c) the archetype points screen; D8
    def test_archetype_screen_adds_a_specialization_and_gives_it_points(self):
        from apps.discord_bot import pulp_creation_views as P
        from apps.discord_bot.creation_views import ArchetypeSpecView
        h = self.hero("pulp", "pulp_archaeologist", archetype="adventurer")
        _, ap = self.step(h, "allocation", screen="archetype")
        self.assertEqual([b.label for b in ap.add_buttons],
                         ["Add Language(Foreign)…", "Add Pilot…", "Add Survival…"])
        all_keys = []
        for p in range(5):
            all_keys += self.step(h, "allocation", screen="archetype", apage=p)[1].keys
        self.assertFalse({"language_foreign", "pilot", "survival"} & set(all_keys))
        _, _, kw = self.click(ap.add_buttons[0].callback)
        spec = kw["view"]
        self.assertIsInstance(spec, ArchetypeSpecView)
        _, (modal,), _ = self.click(spec.type_button.callback)
        set_input(modal.name_input, "Greek")
        _, _, kw = self.click(modal.on_submit)
        ap = kw["view"]
        self.assertIsInstance(ap, P.ArchetypePointsView)
        self.assertIn("language_foreign__greek", ap.keys)                 # listed while unsaved
        self.assertEqual(self.points(h)[1], {})
        modal = self.build(lambda: P.ArchetypePointsModal(ap))
        for key, (ti, _) in modal.inputs.items():
            set_input(ti, "20" if key == "language_foreign__greek" else ti.default or "")
        _, _, kw = self.click(modal.on_submit)
        self.assertEqual(self.points(h)[1], {"language_foreign__greek": 20})
        self.assertIn("Language (Greek): archetype 0 → 20 (skill now 21)", kw["content"])
        # a single family gets the plain label
        b = self.hero("pulp", "pulp_archaeologist", archetype="bon_vivant", owner=BOB, core="SIZ")
        _, ap = self.step(b, "allocation", screen="archetype", user=BOB)
        self.assertEqual([x.label for x in ap.add_buttons], ["Add a specialization…"])

    # I2 / D12: panel, sheet and the /check autocomplete
    def test_held_specialization_on_panel_sheet_and_check_autocomplete(self):
        from apps.discord_bot import creation_views
        from apps.discord_bot.views import render_panel
        from cocbot.occupations.service import CreationService
        from cocbot.specializations import ensure
        a = self.hero()
        with self.conn() as conn:
            mandarin = ensure(conn, "language_foreign", "Mandarin")
            ensure(conn, "language_foreign", "Basque")                    # someone else's
            svc = CreationService(conn)
            svc.set_pick(ALICE, a, ANTIQUARIAN_LANGUAGE_SLOT, 0, mandarin)
            svc.allocate_batch(ALICE, a, {mandarin: (40, None)})
        embed, _ = self.step(a, "allocation")
        self.assertIn("Lang (Mandarin)     41  1+40o", embed.description)
        creation_views.set_show_all_skills(self.ctx(), True)
        embed, _ = self.step(a, "allocation")
        text = embed.description + "".join(f.value for f in embed.fields)
        self.assertEqual(text.count("Lang (Mandarin)"), 1)
        self.assertNotIn("Basque", text)
        self.assertIn("Language(Foreign)", text)                          # the family: its "name one" entry
        creation_views.set_show_all_skills(self.ctx(), False)
        sheet, _ = self.build(lambda: render_panel(self.ctx(), a))
        self.assertIn("Language (Mandarin)", sheet.description + "".join(f.value for f in sheet.fields))
        auto = self.bot.tree.get_command("check")._params["target_or_skill"].autocomplete
        it = fake_interaction(ALICE)
        it.channel_id, it.locale = None, None
        found = {c.value: c.name for c in self.arun(auto(it, "mand"))}
        self.assertEqual(found, {mandarin: "Language (Mandarin) 41 (Ada)"})
        it = fake_interaction(ALICE)
        it.channel_id, it.locale = None, None
        self.assertNotIn("language_foreign__basque", [c.value for c in self.arun(auto(it, "basq"))])
        # a specialization picked but holding no points: offered at its base
        b = self.hero(owner=BOB)
        with self.conn() as conn:
            CreationService(conn).set_pick(BOB, b, ANTIQUARIAN_LANGUAGE_SLOT, 0, ensure(conn, "language_foreign",
                                                                                         "Basque"))
        it = fake_interaction(BOB)
        it.channel_id, it.locale = None, None
        self.assertIn("Language (Basque) 1 (Ada)", [c.name for c in self.arun(auto(it, "basq"))])

    # I9 limits and languages
    def test_every_new_screen_within_limits_in_every_language(self):
        from apps.discord_bot.creation_views import SpecNameModal
        from cocbot.specializations import ensure
        a = self.hero()
        h = self.hero("pulp", "pulp_archaeologist", archetype="adventurer", owner=BOB)
        with self.conn() as conn:
            for n in range(30):                                            # more than one menu holds; each in use
                conn.execute("INSERT INTO investigator_skill_points (investigator_id, skill_key, interest_points) "
                             "VALUES (?, ?, 1)", (h, ensure(conn, "pilot", f"Craft {n}")))
            conn.commit()
        for lang in LANGS:
            screens = [self.step(a, "choices", lang=lang, group=1),
                       self.step(a, "choices", lang=lang, group=3, naming="pilot"),
                       self.step(a, "allocation", lang=lang, picking=True, naming="survival"),
                       self.step(h, "allocation", lang=lang, user=BOB, screen="archetype"),
                       self.step(h, "allocation", lang=lang, user=BOB, screen="archetype", naming="lore")]
            for embed, view in screens:
                with self.subTest(lang=lang, view=type(view).__name__):
                    check_embed_limits(self, embed)
                    check_view_limits(self, view)
                    if lang == "zh":
                        self.assertTrue(CJK.search(embed.description or ""))
                    if lang == "en":
                        for text in screen_texts(embed, view):
                            self.assertIsNone(CJK.search(text), text)
                    modal = SpecNameModal(view) if hasattr(view, "type_button") else None
                    if modal is not None:
                        self.assertLessEqual(len(modal.title), 45)
                        for ti in modal.children:
                            self.assertLessEqual(len(ti.label), 45)
                            self.assertLessEqual(len(ti.placeholder or ""), 100)
                        if lang == "en":
                            self.assertIsNone(CJK.search(modal.title + "".join(t.label + (t.placeholder or "")
                                                                               for t in modal.children)))
            pilot = screens[1][1]
            self.assertEqual(len(pilot.spec_select.options), 25)
        # a label typed in Chinese is the player's own text: an English user sees it, and only it
        with self.conn() as conn:                                          # in use by Bob's hero
            conn.execute("INSERT INTO investigator_skill_points (investigator_id, skill_key, interest_points) "
                         "VALUES (?, ?, 1)", (h, ensure(conn, "language_foreign", "普通话")))
            conn.commit()
        embed, view = self.step(a, "choices", group=1)
        texts = screen_texts(embed, view)
        self.assertEqual([t for t in texts if CJK.search(t)], ["普通话"])


if __name__ == "__main__":
    unittest.main()
