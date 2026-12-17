"""Lane F fix round (the brief and the two reviews it answers: docs/audit/): items F1 to F11.

Expected values come from the brief's invariants and authored tables written here (the identity pairs, the
refused labels), the catalogues read as data (data/pulp/archetypes.json for which archetypes list Pilot;
data/occupations/occupations.json for Doctor's slots: a fixed Language and "any two" skills; Antiquarian:
fixed Language in slot 4) and the review reports' reproduction steps. Nothing is read back from the code
under test.
"""
import os
import unittest
from types import SimpleNamespace

from tests import test_specializations as spec_tests
from tests.test_specializations import ALICE, BOB, FULL, GUILD, ANTIQUARIAN_LANGUAGE_SLOT, Base, codes

try:
    from tests.test_discord_layer import HAVE_DISCORD, fake_interaction, set_input
except ImportError:                                    # pragma: no cover
    HAVE_DISCORD = False

KEEPER, TABLE = 333333333333333333, 700000000000000001


def defined(conn, key):
    return conn.execute("SELECT COUNT(*) FROM skill_defs WHERE key = ?", (key,)).fetchone()[0] == 1


def spec_rows(conn):
    return sorted(r[0] for r in conn.execute("SELECT key FROM skill_defs WHERE parent_key IS NOT NULL"))


# --- F4 identity, keys and refused labels ---------------------------------------------------------------

class IdentityTests(Base):
    SAME = [  # authored: each group is one specialization
        ("language_foreign", ("French", "FRENCH", "  french ", "Ｆｒｅｎｃｈ")),
        ("language_foreign", ("Français", "FRANÇAIS", "francais", "Francais")),
        ("language_foreign", ("Ancient Greek", "ancient-greek", "ANCIENT  GREEK!", "Ancient. Greek")),
        ("language_foreign", ("Ελληνικά", "Ελληνικα", "ΕΛΛΗΝΙΚΆ")),
        ("language_foreign", ("Straße", "STRASSE", "strasse")),
        ("language_foreign", ("Sámi", "Sami")),
    ]
    DIFFERENT = [("中文1", "日语1"), ("Old 汉语", "Old 日语"), ("中文", "日语"), ("Old 汉语", "Old")]
    REFUSED = [("​", "spec_label_invisible"), ("‍", "spec_label_invisible"),
               ("‮321", "spec_label_invisible"), ("⁦x", "spec_label_invisible"),
               ("a\x07", "spec_label_invisible"), ("!!!", "spec_label_no_letter"), ("...", "spec_label_no_letter"),
               ("x" * 25, "spec_label_long"), ("Own", "spec_label_taken"), ("Foreign", "spec_label_taken"),
               ("Fr*nch", "spec_label_chars"), ("Old\nNorse", "spec_label_newline")]

    def test_same_normal_form_is_one_specialization_and_one_row(self):
        from cocbot.specializations import key_for, normal_form
        a = self.seven()
        for family, spellings in self.SAME:
            with self.subTest(spellings=spellings):
                keys = {key_for(family, s) for s in spellings}
                self.assertEqual(len(keys), 1, keys)
                self.assertEqual(len({normal_form(s) for s in spellings}), 1)
                for s in spellings:
                    self.name(family, s)
                self.assertEqual(len([k for k in spec_rows(self.conn) if k in keys]), 1)
        self.conn.rollback()
        self.assertEqual(spec_rows(self.conn), [])            # naming wrote nothing that was kept
        self.assertTrue(a)

    def test_different_labels_get_different_keys(self):
        from cocbot.specializations import key_for
        for x, y in self.DIFFERENT:
            with self.subTest(pair=(x, y)):
                self.assertNotEqual(key_for("language_foreign", x), key_for("language_foreign", y))
                self.assertNotEqual(self.name("language_foreign", x), self.name("language_foreign", y))

    def test_keys_are_readable_ascii_or_a_hash_and_never_longer_than_64(self):
        from cocbot.specializations import FAMILIES, key_for
        self.assertEqual(key_for("language_foreign", "Old Norse"), "language_foreign__old_norse")
        self.assertRegex(key_for("language_foreign", "Old 汉语"), r"^language_foreign___[0-9a-f]{16}$")
        self.assertRegex(key_for("language_foreign", "中文1"), r"^language_foreign___[0-9a-f]{16}$")
        for family in FAMILIES:
            for label in ("Ⅷ" * 24, "a" * 24, "ab " * 8, "ﬃ" * 24, "㎞" * 24, "中" * 24):
                with self.subTest(family=family, label=label):
                    self.assertLessEqual(len(key_for(family, label)), 64)
        # the Roman-numeral case of the screens review: accepted, its key within the bound
        key = self.name("language_foreign", "Ⅷ" * 24)
        self.assertLessEqual(len(key), 64)

    def test_refused_labels_say_why(self):
        from cocbot.characters.service import ValidationError
        for text, code in self.REFUSED:
            with self.subTest(text=repr(text)):
                with self.assertRaises(ValidationError) as e:
                    self.name("language_foreign", text)
                self.assertEqual(e.exception.args[0].code, code)
        self.assertEqual(spec_rows(self.conn), [])
        # the stored label keeps the spelling: a first letter whose capital is longer stays as typed
        key = self.name("language_foreign", "ß" + "a" * 23)
        label = self.conn.execute("SELECT spec_label FROM skill_defs WHERE key = ?", (key,)).fetchone()[0]
        self.assertEqual(label, "ß" + "a" * 23)
        self.assertEqual(self.conn.execute("SELECT spec_label FROM skill_defs WHERE key = ?",
                                           (self.name("lore", "ufo"),)).fetchone()[0], "ufo")

    def test_every_resolver_finds_any_spelling_with_either_family_name(self):
        from cocbot.characters.check_target import resolve_check_target
        from cocbot.db.repo_skill_defs import resolve_skill
        a = self.seven()
        french = self.name("language_foreign", "Français")
        self.svc.set_pick(ALICE, a, ANTIQUARIAN_LANGUAGE_SLOT, 0, french)
        self.svc.allocate(ALICE, a, french, occupation_points=40)
        self.inv.select(ALICE, a, GUILD)
        for text in ("Language (Français)", "language (FRANÇAIS)", "Language(francais)", "外语 (francais)",
                     "外语(FRANÇAIS)", "Language（Français）", "LANGUAGE (Ｆｒａｎｃａｉｓ)", "Language(Foreign) (français)"):
            with self.subTest(text=text):
                self.assertEqual(resolve_skill(text, conn=self.conn).key, french)
                self.assertEqual(resolve_check_target(self.conn, ALICE, GUILD, text).value, 41)
        self.assertIsNone(resolve_skill("Pilot (Français)", conn=self.conn))

    def test_check_title_takes_the_language_from_the_family_part(self):
        """F10: "/check Language (中文)" is titled in English, "外语 (French)" in Chinese."""
        from cocbot.characters.check_target import resolve_check_target
        a = self.seven()
        zh = self.name("language_foreign", "中文")
        self.svc.set_pick(ALICE, a, ANTIQUARIAN_LANGUAGE_SLOT, 0, zh)
        self.inv.select(ALICE, a, GUILD)
        self.assertEqual(resolve_check_target(self.conn, ALICE, GUILD, "Language (中文)").label, "Language (中文)")
        self.assertEqual(resolve_check_target(self.conn, ALICE, GUILD, "外语 (中文)").label, "外语 (中文)")


# --- F1 archetype points on a specialization ---------------------------------------------------------------

class ArchetypeTests(Base):
    def test_set_archetype_keeps_points_the_new_archetype_allows(self):
        from cocbot.occupations.service import load_archetype_points
        from cocbot.pulp import data as pulp_data
        from cocbot.pulp.service import PulpService
        pulp = PulpService(self.conn)
        h = self.pulp()                                             # Adventurer, core DEX
        aircraft = ("pilot__aircraft", "pilot", "Aircraft")
        self.svc.allocate_archetype(ALICE, h, {"pilot__aircraft": 30}, pending=[aircraft])
        self.svc.allocate_archetype(ALICE, h, {"climb": 10})
        adventurer = pulp_data.archetype("adventurer")
        other_core = next(c for c in adventurer.core if c != "DEX")
        lists_pilot = [a.key for a in pulp_data.archetypes().values() if "pilot" in a.skills and a.key != "adventurer"]
        no_pilot = next(a for a in pulp_data.archetypes().values() if "pilot" not in a.skills)
        self.assertTrue(lists_pilot)
        for archetype, core in (("adventurer", "DEX"), ("adventurer", other_core),
                                (lists_pilot[0], pulp_data.archetype(lists_pilot[0]).core[0])):
            with self.subTest(archetype=archetype, core=core):
                result = pulp.set_archetype(ALICE, h, archetype, core)
                self.assertNotIn("pilot__aircraft", dict(result.dropped))
                self.assertEqual(load_archetype_points(self.conn, h)["pilot__aircraft"], 30)
        result = pulp.set_archetype(ALICE, h, no_pilot.key, no_pilot.core[0])
        self.assertEqual(dict(result.dropped)["pilot__aircraft"], 30)         # dropped, and said so
        self.assertNotIn("pilot__aircraft", load_archetype_points(self.conn, h))
        self.assertFalse(defined(self.conn, "pilot__aircraft"))               # its last use went


# --- F2 a definition exists only while something uses it ------------------------------------------------------

class LifetimeTests(Base):
    def test_each_way_a_last_use_goes_removes_the_definition(self):
        from cocbot.occupations.service import load_points
        a = self.seven()
        french = ("language_foreign__french", "language_foreign", "French")
        german = ("language_foreign__german", "language_foreign", "German")
        # a pick replaced: French to German leaves no French row
        self.svc.set_slot_picks(ALICE, a, ANTIQUARIAN_LANGUAGE_SLOT, [french[0]], pending=[french])
        self.assertTrue(defined(self.conn, french[0]))
        self.svc.set_slot_picks(ALICE, a, ANTIQUARIAN_LANGUAGE_SLOT, [german[0]], pending=[german])
        self.assertFalse(defined(self.conn, french[0]))
        self.assertTrue(defined(self.conn, german[0]))
        # a pick cleared
        self.svc.set_slot_picks(ALICE, a, ANTIQUARIAN_LANGUAGE_SLOT, [])
        self.assertFalse(defined(self.conn, german[0]))
        # points set to zero
        arabic = ("language_foreign__arabic", "language_foreign", "Arabic")
        self.svc.allocate_batch(ALICE, a, {arabic[0]: (None, 10)}, pending=[arabic])
        self.assertEqual(load_points(self.conn, a)[arabic[0]], (0, 10))
        self.svc.allocate_batch(ALICE, a, {arabic[0]: (None, 0)})
        self.assertFalse(defined(self.conn, arabic[0]))
        # occupation points refunded by a changed occupation
        self.svc.set_slot_picks(ALICE, a, ANTIQUARIAN_LANGUAGE_SLOT, [french[0]], pending=[french])
        self.svc.allocate_batch(ALICE, a, {french[0]: (20, None)})
        self.svc.set_occupation(ALICE, a, "accountant", force=True)
        self.assertFalse(defined(self.conn, french[0]))
        # a manual value removed, on a finished investigator; an investigator deleted
        b = self.inv.create(BOB, "Bo", "coc7e").id
        self.inv.set_characteristics(BOB, b, FULL)
        self.inv.finalize(BOB, b)
        self.inv.set_skill(BOB, b, "Pilot (Boat)", 40)
        self.assertTrue(defined(self.conn, "pilot__boat"))
        self.inv.set_skill(BOB, b, "Pilot (Boat)", None)
        self.assertFalse(defined(self.conn, "pilot__boat"))
        self.inv.set_skill(BOB, b, "Survival (Sea)", 40)
        self.inv.archive(BOB, b)
        self.inv.delete(BOB, b)
        self.assertFalse(defined(self.conn, "survival__sea"))
        self.assertEqual(spec_rows(self.conn), [])
        # roll history keeps its text and is not a use (the rolls table holds no key reference)
        cols = [r[1] for r in self.conn.execute("PRAGMA foreign_key_list(rolls)")]
        self.assertNotIn("skill_defs", [r[2] for r in self.conn.execute("PRAGMA foreign_key_list(rolls)")], cols)

    def test_a_refused_save_keeps_nothing(self):
        from cocbot.occupations.service import BatchRejected
        a = self.seven()
        raft = ("survival__raft", "survival", "Raft")
        with self.assertRaises(BatchRejected):          # 500 interest points: over the budget
            self.svc.allocate_batch(ALICE, a, {raft[0]: (None, 500)}, pending=[raft])
        self.assertFalse(defined(self.conn, raft[0]))
        self.svc.allocate_batch(ALICE, a, {raft[0]: (None, 0)}, pending=[raft])      # nothing changed
        self.assertFalse(defined(self.conn, raft[0]))

    def test_menu_lists_the_suggestions_first_then_names_in_use(self):
        from cocbot.specializations import name_options
        a = self.seven()
        for n in range(30):
            k = self.name("pilot", f"Craft {n}")
            self.conn.execute("INSERT INTO investigator_skill_points (investigator_id, skill_key, interest_points) "
                              "VALUES (?, ?, 1)", (a, k))
        self.conn.commit()
        menu = name_options(self.conn, "pilot", a)
        self.assertEqual(len(menu), 25)
        self.assertEqual([t for t, _ in menu[:4]], ["Aircraft", "Boat", "Dirigible", "Balloon"])

    def test_the_limit_counts_definitions_in_use_not_leftovers(self):
        a = self.seven()
        for n in range(200):                              # 200 leftover rows nothing uses (from before F2)
            self.name("lore", f"Junk {n}")
        self.conn.commit()
        dream = self.name("lore", "Dream")                # still accepted
        self.svc.allocate_batch(ALICE, a, {dream: (None, 5)})
        self.assertEqual(spec_rows(self.conn), [dream])   # the save swept the leftovers


# --- F3 the family's own skill never holds a trained value --------------------------------------------------

class FamilyWriterTests(Base):
    def finished(self, owner, ruleset, name):
        inv = self.inv.create(owner, name, ruleset)
        self.inv.set_characteristics(owner, inv.id, FULL)
        return self.inv.finalize(owner, inv.id, confirm_unspent=True).id

    def test_set_skill_refuses_a_family_in_both_rulesets_draft_and_finished(self):
        from cocbot.characters.service import ValidationError
        for ruleset in ("coc7e", "pulp"):
            draft = self.inv.create(ALICE, f"D {ruleset}", ruleset)
            self.inv.set_characteristics(ALICE, draft.id, FULL)
            done = self.finished(ALICE, ruleset, f"F {ruleset}")
            for inv_id in (draft.id, done):
                for family, text in (("pilot", "Pilot"), ("language_foreign", "Language(Foreign)"),
                                     ("survival", "survival"), ("lore", "Lore")):
                    with self.subTest(ruleset=ruleset, inv=inv_id, family=family):
                        with self.assertRaises(ValidationError) as e:
                            self.inv.set_skill(ALICE, inv_id, text, 50)
                        self.assertIn(e.exception.args[0].code, ("spec_points_name", "spec_points_name_free"))
                        self.assertNotIn(family, self.inv.get(ALICE, inv_id).skills)
                self.inv.set_skill(ALICE, inv_id, "Pilot", 1)            # at its base: allowed (no information)

    def test_set_skill_names_a_new_specialization_in_either_language(self):
        b = self.finished(BOB, "coc7e", "Bo")
        for text, key in (("Language (German)", "language_foreign__german"), ("外语(Arabic)", "language_foreign__arabic"),
                          ("pilot(boat)", "pilot__boat"), ("生存 (Sea)", "survival__sea")):
            with self.subTest(text=text):
                self.inv.set_skill(BOB, b, text, 45)
                self.assertEqual(self.inv.get(BOB, b).skills[key], 45)
        self.assertEqual(self.conn.execute("SELECT spec_label FROM skill_defs WHERE key='language_foreign__arabic'")
                         .fetchone()[0], "Arabic")

    def test_a_refused_set_skill_keeps_no_definition(self):
        from cocbot.characters.service import InvalidState
        a = self.seven()                                         # occupation draft: values come from points
        with self.assertRaises(InvalidState):
            self.inv.set_skill(ALICE, a, "Language (German)", 45)
        self.assertEqual(spec_rows(self.conn), [])

    def test_allocate_refuses_the_family_in_both_rulesets(self):
        """/character allocate (CreationService.allocate) and the archetype points writer."""
        from cocbot.occupations.service import ArchetypeRejected, BatchRejected
        for inv_id, owner in ((self.seven(), ALICE), (self.pulp(BOB), BOB)):
            with self.subTest(inv=inv_id):
                with self.assertRaises(BatchRejected):
                    self.svc.allocate(owner, inv_id, "Pilot", interest_points=5)
        with self.assertRaises(ArchetypeRejected):
            self.svc.allocate_archetype(BOB, inv_id, {"pilot": 5})

    def test_review_notes_points_or_a_value_on_a_family(self):
        for inv_id, owner in ((self.seven(), ALICE), (self.pulp(BOB), BOB)):
            with self.subTest(inv=inv_id):
                self.conn.execute("INSERT INTO investigator_skill_points (investigator_id, skill_key, occupation_points, "
                                  "interest_points) VALUES (?, 'language_foreign', 0, 40)", (inv_id,))
                self.conn.commit()
                warnings = self.svc.check_for(self.inv.get(owner, inv_id)).warnings
                self.assertIn("warn_family_points", codes(warnings))
                self.assertTrue(any("Language(Foreign) holds points" in w for w in warnings))


# --- F5 a refund confirmation applies only what it showed -------------------------------------------------

class RefundTests(Base):
    def test_stale_confirmation_saves_nothing(self):
        from cocbot.occupations.service import ChoicesChanged, load_picks, load_points
        a = self.seven()
        french = self.name("language_foreign", "French")
        self.svc.set_pick(ALICE, a, ANTIQUARIAN_LANGUAGE_SLOT, 0, french)
        self.svc.allocate_batch(ALICE, a, {french: (10, None)})
        latin = ("language_foreign__latin", "language_foreign", "Latin")
        shown = ((french,), [(french, 10)])                       # panel A's confirmation
        italian = ("language_foreign__italian", "language_foreign", "Italian")
        self.svc.set_slot_picks(ALICE, a, ANTIQUARIAN_LANGUAGE_SLOT, [italian[0]], pending=[italian],
                                expect=((french,), [(french, 10)]))           # panel B
        self.svc.allocate_batch(ALICE, a, {italian[0]: (33, None)})
        with self.assertRaises(ChoicesChanged):
            self.svc.set_slot_picks(ALICE, a, ANTIQUARIAN_LANGUAGE_SLOT, [latin[0]], pending=[latin], expect=shown)
        self.assertEqual(load_picks(self.conn, a)[(ANTIQUARIAN_LANGUAGE_SLOT, 0)], italian[0])
        self.assertEqual(load_points(self.conn, a)[italian[0]], (33, 0))
        self.assertFalse(defined(self.conn, latin[0]))
        self.svc.set_slot_picks(ALICE, a, ANTIQUARIAN_LANGUAGE_SLOT, [latin[0]], pending=[latin],
                                expect=((italian[0],), [(italian[0], 33)]))
        self.assertEqual(load_picks(self.conn, a)[(ANTIQUARIAN_LANGUAGE_SLOT, 0)], latin[0])


# --- F7 catalogue issues ---------------------------------------------------------------------------------------

class CatalogueTests(unittest.TestCase):
    def test_no_issue_says_a_named_family_is_kept_generic(self):
        import json
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "occupations",
                            "occupations.json")
        with open(path, encoding="utf-8") as fh:
            occupations = json.load(fh)["occupations"]
        issues = [(o["key"], s) for o in occupations for s in o.get("issues") or []]
        self.assertEqual([i for i in issues if "kept as generic" in i[1]], [])
        art = sorted(k for k, s in issues if "any Art/Craft offered" in s)     # not a family yet: kept
        self.assertEqual(art, ["architect", "engineer", "entertainer", "farmer", "musician", "secretary",
                               "technician"])


# --- F10 names are never re-cased -----------------------------------------------------------------------------

class RenderTests(unittest.TestCase):
    def test_a_rendered_name_passes_through_a_key_is_localized(self):
        from cocbot.i18n import render
        self.assertIn("Lore (UFO)", render("interest_row", "en", skill="Lore (UFO)", interest=5, total=10))
        self.assertIn("Spot Hidden", render("interest_row", "en", skill="spot_hidden", interest=5, total=10))
        self.assertIn("Lore (UFO)", render("interest_row", "en", {"en": {"lore__ufo": "Lore (UFO)"}},
                                           skill="lore__ufo", interest=5, total=10))


# --- screens ----------------------------------------------------------------------------------------------------

@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class LaneFScreenTests(spec_tests.ScreenTests):
    """The screens (fake interactions). Runs only the tests defined here, not ScreenTests' own."""

    def setUp(self):
        super().setUp()
        from apps.discord_bot.characters_cog import CharacterCog
        self.cog = CharacterCog(self.bot, self.db)
        self.arun(self.bot.add_cog(self.cog))

    def rows(self):
        with self.conn() as conn:
            return spec_rows(conn)

    def values_within_limit(self, view):
        import discord
        for item in view.children:
            if isinstance(item, discord.ui.Select):
                for o in item.options:
                    self.assertLessEqual(len(o.value), 100, o.value)

    # F2 (a)
    def test_interest_form_with_bad_points_writes_nothing(self):
        a = self.hero()
        _, view = self.step(a, "allocation", picking=True, query="survival")
        _, _, kw = self.click(view.picker_selected, "survival")
        _, (modal,), _ = self.click(kw["view"].type_button.callback)
        set_input(modal.name_input, "Raft")
        set_input(modal.points_input, "abc")
        _, _, kw = self.click(modal.on_submit)
        self.assertIn("Nothing was saved", kw["content"])
        self.assertEqual(self.rows(), [])
        _, view = self.step(a, "allocation", picking=True, naming="survival")
        self.assertNotIn("Raft", [o.label for o in view.spec_select.options])

    def test_back_from_the_archetype_naming_screen_writes_nothing(self):
        h = self.hero("pulp", "pulp_archaeologist", archetype="adventurer")
        _, ap = self.step(h, "allocation", screen="archetype")
        _, _, kw = self.click(ap.add_buttons[0].callback)
        _, (modal,), _ = self.click(kw["view"].type_button.callback)
        set_input(modal.name_input, "Greek")
        _, _, kw = self.click(modal.on_submit)
        self.assertIn("language_foreign__greek", kw["view"].keys)           # listed, not written
        self.assertEqual(self.rows(), [])
        _, _, kw = self.click(kw["view"].add_buttons[0].callback)
        _, _, kw = self.click(kw["view"]._back)
        self.assertEqual(self.rows(), [])
        self.assertIn("language_foreign__greek", kw["view"].keys)

    def test_rename_french_to_german_through_the_screen_leaves_no_french(self):
        from cocbot.occupations.service import CreationService
        a = self.hero()
        _, view = self.step(a, "choices", group=1)
        _, (modal,), _ = self.click(view.type_button.callback)
        set_input(modal.name_input, "French")
        self.click(modal.on_submit)
        with self.conn() as conn:
            CreationService(conn).allocate_batch(ALICE, a, {"language_foreign__french": (20, None)})
        _, view = self.step(a, "choices", group=1)
        _, (modal,), _ = self.click(view.type_button.callback)
        set_input(modal.name_input, "German")
        _, _, kw = self.click(modal.on_submit)
        self.assertIn("20", kw["embed"].description)                        # the refund, shown first
        self.assertEqual(self.rows(), ["language_foreign__french"])          # German not written yet
        self.click(kw["view"].save_button.callback)
        self.assertEqual(self.rows(), ["language_foreign__german"])
        self.assertEqual(self.picks(a)[(ANTIQUARIAN_LANGUAGE_SLOT, 0)], "language_foreign__german")

    # F6 several family skills ticked together
    def doctor_group(self, a):
        _, view = self.step(a, "choices", group=1, category="knowledge")  # Doctor: "any two" is group 2
        self.assertTrue({"language_foreign", "lore"} <= set(view.picker.keys))
        return view

    def test_every_family_ticked_together_is_named_in_order_and_saved(self):
        a = self.hero(occupation="doctor")
        view = self.doctor_group(a)
        _, _, kw = self.click(view.picker_selected_many, ["language_foreign", "lore"])
        spec = kw["view"]
        self.assertEqual(spec.family, "language_foreign")
        _, (modal,), _ = self.click(spec.type_button.callback)
        set_input(modal.name_input, "Arabic")
        _, _, kw = self.click(modal.on_submit)
        spec = kw["view"]
        self.assertEqual(spec.family, "lore")                               # the next one ticked
        self.assertEqual(self.rows(), [])
        spec.spec_select._values = ["Dream"]
        self.click(spec._on_select)
        self.assertEqual(sorted(k for (s, _), k in self.picks(a).items() if s == 6),
                         ["language_foreign__arabic", "lore__dream"])
        self.assertEqual(self.rows(), ["language_foreign__arabic", "lore__dream"])

    def test_leaving_part_way_writes_nothing(self):
        a = self.hero(occupation="doctor")
        view = self.doctor_group(a)
        _, _, kw = self.click(view.picker_selected_many, ["language_foreign", "lore"])
        _, (modal,), _ = self.click(kw["view"].type_button.callback)
        set_input(modal.name_input, "Arabic")
        _, _, kw = self.click(modal.on_submit)
        _, _, kw = self.click(kw["view"]._back)
        self.assertEqual(self.rows(), [])
        self.assertEqual({k for (s, _), k in self.picks(a).items() if s == 6}, set())

    # F5 the two-panel sequence of the review
    def test_two_panels_the_stale_confirmation_saves_nothing_and_shows_the_current_refund(self):
        from cocbot.occupations.service import CreationService
        a = self.hero()
        _, view = self.step(a, "choices", group=1)
        _, (modal,), _ = self.click(view.type_button.callback)
        set_input(modal.name_input, "French")
        self.click(modal.on_submit)
        with self.conn() as conn:
            CreationService(conn).allocate_batch(ALICE, a, {"language_foreign__french": (10, None)})
        _, panel_a = self.step(a, "choices", group=1)
        _, panel_b = self.step(a, "choices", group=1)
        _, (modal,), _ = self.click(panel_a.type_button.callback)
        set_input(modal.name_input, "Latin")
        _, _, kw = self.click(modal.on_submit)
        confirm_a = kw["view"]
        self.assertIn("Language (French)", kw["embed"].description)
        _, (modal,), _ = self.click(panel_b.type_button.callback)
        set_input(modal.name_input, "Italian")
        _, _, kw = self.click(modal.on_submit)
        self.click(kw["view"].save_button.callback)
        with self.conn() as conn:
            CreationService(conn).allocate_batch(ALICE, a, {"language_foreign__italian": (33, None)})
        _, _, kw = self.click(confirm_a.save_button.callback)
        self.assertIn("Nothing was saved", kw["content"])
        self.assertIn("Language (Italian)", kw["embed"].description)
        self.assertNotIn("Latin", kw["embed"].description)    # lane R2 X1: rebuilt from storage, no stale draft
        self.assertEqual(self.picks(a)[(ANTIQUARIAN_LANGUAGE_SLOT, 0)], "language_foreign__italian")
        self.assertEqual(self.points(a)[0]["language_foreign__italian"], (33, 0))
        _, (modal,), _ = self.click(kw["view"].type_button.callback)       # named again on the current screen
        set_input(modal.name_input, "Latin")
        _, _, kw = self.click(modal.on_submit)
        self.assertIn("33", kw["embed"].description)                        # the refund as it is now
        self.click(kw["view"].save_button.callback)                         # confirmed with the numbers shown
        self.assertEqual(self.picks(a)[(ANTIQUARIAN_LANGUAGE_SLOT, 0)], "language_foreign__latin")

    # F3 the sheet's Skill form, /character skill and its autocomplete
    def test_sheet_skill_form_and_skill_command_refuse_the_family_and_name_new_ones(self):
        from apps.discord_bot.views import SkillModal
        from cocbot.characters.service import InvestigatorService, ValidationError
        for ruleset, owner in (("coc7e", ALICE), ("pulp", BOB)):
            inv_id = self.hero(ruleset, occupation=None, archetype="adventurer" if ruleset == "pulp" else None,
                               owner=owner)
            with self.conn() as conn:
                inv = InvestigatorService(conn).get(owner, inv_id)
            modal = self.build(lambda: SkillModal(self.ctx(user=owner), inv))
            set_input(modal.skill_input, "Pilot")
            set_input(modal.value_input, "75")
            with self.conn() as conn, self.assertRaises(ValidationError):
                self.arun(modal.apply(InvestigatorService(conn)))
            set_input(modal.skill_input, "Pilot (Aircraft)")
            with self.conn() as conn:
                self.assertEqual(self.arun(modal.apply(InvestigatorService(conn))).skills["pilot__aircraft"], 75)
            it = fake_interaction(owner)
            it.namespace = SimpleNamespace(investigator=str(inv_id))
            self.arun(self.cog.skill.callback(self.cog, it, "Survival", 65, str(inv_id)))
            self.assertIn("name the specialization", it.response.calls[0][2].get("content", "")
                          or str(it.response.calls[0][1]))
            it = fake_interaction(owner)
            self.arun(self.cog.skill.callback(self.cog, it, "Survival (Desert)", 65, str(inv_id)))
            with self.conn() as conn:
                self.assertEqual(InvestigatorService(conn).get(owner, inv_id).skills["survival__desert"], 65)
            it = fake_interaction(owner)
            it.namespace = SimpleNamespace(investigator=str(inv_id))
            offered = [c.value for c in self.arun(self.cog.skill_autocomplete(it, "surv"))]
            self.assertIn("survival__desert", offered)

    # F9 other players' specializations never take a place
    def test_autocomplete_is_not_crowded_out(self):
        from cocbot.specializations import ensure
        a = self.hero()
        b = self.hero(owner=BOB)
        with self.conn() as conn:
            for n in range(150):
                conn.execute("INSERT INTO investigator_skill_points (investigator_id, skill_key, interest_points) "
                             "VALUES (?, ?, 1)", (b, ensure(conn, "language_foreign", f"A{n}")))
            conn.execute("INSERT INTO investigator_skill_points (investigator_id, skill_key, interest_points) "
                         "VALUES (?, ?, 1)", (a, ensure(conn, "language_foreign", "Zulu")))
            conn.commit()
        it = fake_interaction(ALICE)
        it.namespace = SimpleNamespace(investigator=str(a))
        found = [c.value for c in self.arun(self.cog.skill_autocomplete(it, "lang"))]
        self.assertIn("language_own", found)
        self.assertIn("language_foreign", found)
        self.assertIn("language_foreign__zulu", found)
        self.assertFalse([k for k in found if k.startswith("language_foreign__a")])
        auto = self.bot.tree.get_command("check")._params["target_or_skill"].autocomplete
        it = fake_interaction(ALICE)
        it.channel_id, it.locale = None, None
        found = [c.value for c in self.arun(auto(it, "lang"))]
        self.assertIn("language_own", found)
        self.assertIn("language_foreign", found)
        self.assertFalse([k for k in found if k.startswith("language_foreign__a")])

    # F4 the long Roman-numeral label on every screen
    def test_every_select_and_autocomplete_value_within_100(self):
        from cocbot.occupations.service import CreationService
        a = self.hero()
        _, view = self.step(a, "choices", group=1)
        _, (modal,), _ = self.click(view.type_button.callback)
        set_input(modal.name_input, "Ⅷ" * 24)
        self.click(modal.on_submit)
        key = self.picks(a)[(ANTIQUARIAN_LANGUAGE_SLOT, 0)]
        self.assertLessEqual(len(key), 64)
        with self.conn() as conn:
            CreationService(conn).allocate_batch(ALICE, a, {key: (10, 5)})
        for lang in ("en", "zh", "both"):
            for state in ({"step": "allocation"}, {"step": "allocation", "picking": True, "query": "language"},
                          {"step": "allocation", "screen": "interest"}, {"step": "choices", "group": 1}):
                with self.subTest(lang=lang, state=state):
                    s = dict(state)
                    _, view = self.step(a, s.pop("step"), lang=lang, **s)
                    self.values_within_limit(view)
        auto = self.bot.tree.get_command("check")._params["target_or_skill"].autocomplete
        it = fake_interaction(ALICE)
        it.channel_id, it.locale = None, None
        for c in self.arun(auto(it, "")) + self.arun(auto(it, "lang")):
            self.assertLessEqual(len(c.value), 100)
            self.assertLessEqual(len(c.name), 100)

    # F10 Lore (UFO) keeps its spelling in the saved message and the interest listing
    def test_ufo_keeps_its_spelling(self):
        a = self.hero()
        _, view = self.step(a, "allocation", picking=True, query="lore")
        _, _, kw = self.click(view.picker_selected, "lore")
        kw["view"].spec_select._values = ["UFO"]
        _, (modal,), _ = self.click(kw["view"]._on_select)
        set_input(modal.points_input, "10")
        _, _, kw = self.click(modal.on_submit)
        self.assertIn("Lore (UFO)", kw["content"])
        self.assertNotIn("Ufo", kw["content"])
        listing = " ".join(f.value for f in kw["embed"].fields)
        self.assertIn("Lore (UFO)", listing)
        self.assertNotIn("Ufo", listing)

    # F11 Finish unchecked confirms under both rulesets
    def test_finish_unchecked_confirms_in_both_rulesets(self):
        from apps.discord_bot.views import render_panel
        for ruleset, owner in (("coc7e", ALICE), ("pulp", BOB)):
            inv_id = self.hero(ruleset, occupation=None, archetype="adventurer" if ruleset == "pulp" else None,
                               owner=owner)
            panel = self.build(lambda: render_panel(self.ctx(user=owner), inv_id)[1])
            _, _, kw = self.click(panel.finish_button.callback, user=owner)
            with self.subTest(ruleset=ruleset):
                self.assertEqual(kw["view"].finish_button.label, "Confirm unchecked")
                with self.conn() as conn:
                    self.assertEqual(conn.execute("SELECT status FROM investigators WHERE investigator_id=?",
                                                  (inv_id,)).fetchone()[0], "draft")
                self.click(kw["view"].finish_button.callback, user=owner)
                with self.conn() as conn:
                    self.assertEqual(conn.execute("SELECT status FROM investigators WHERE investigator_id=?",
                                                  (inv_id,)).fetchone()[0], "ready")

    # F8 the Keeper's detail screen shows the stored creation notes
    def test_keeper_detail_shows_the_creation_notes_in_the_keepers_language(self):
        from apps.discord_bot.keeper_views import render_detail
        from apps.discord_bot.views import Ctx
        from cocbot.campaigns.service import CampaignService
        from cocbot.i18n import Msg, encode_msgs
        from tests.test_pulp_discord_creation import check_embed_limits
        inv_id = self.hero(occupation=None)
        with self.conn() as conn:
            conn.execute("UPDATE investigators SET status='ready', creation_notes=? WHERE investigator_id=?",
                         (encode_msgs([Msg("warn_lore_uncommon", skill="lore")]), inv_id))
            conn.commit()
            camp = CampaignService(conn)
            cid = camp.create(KEEPER, "Masks", channel_id=TABLE, guild_id=GUILD).id
            camp.invite(KEEPER, cid, ALICE)
            camp.join(ALICE, cid, inv_id)
        for lang, title, text in (("en", "Keeper notes (from creation)", "Lore: Lore is an uncommon skill"),
                                  ("zh", "守秘人备注（来自创建）", "学识：学识在标准克苏鲁的呼唤中是少见技能")):
            embed, _ = self.build(lambda: render_detail(Ctx(self.db, KEEPER, GUILD, lang), cid, inv_id))
            with self.subTest(lang=lang):
                field = next(f for f in embed.fields if f.name == title)
                self.assertIn(text, field.value)
                check_embed_limits(self, embed)


# ScreenTests' own tests run in their own module, not again here
for _name in [n for n in vars(spec_tests.ScreenTests) if n.startswith("test_")]:
    setattr(LaneFScreenTests, _name, None)


if __name__ == "__main__":
    unittest.main()
