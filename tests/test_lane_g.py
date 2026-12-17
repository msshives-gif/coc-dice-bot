"""Lane G, the second fix round for specializations and the creation screens (docs/audit/: the brief and the
closing reviews it answers): items G1 to G6.

G1 is gated by one authored census (CENSUS below): every pair and string the four review reports of both
rounds name, plus the cases of the brief's G1 a to d. Expected values are written here by hand from the
brief's rule (accents fold on Latin, Greek and Cyrillic only; the label is stored as typed; names of
another skill are refused by normal form; blank letters are refused) and from the catalogue's own names
(Language(Own), Language(Foreign)). Nothing is read back from the code under test.
"""
import unittest
from types import SimpleNamespace

from tests import test_specializations as spec_tests
from tests.test_specializations import ALICE, BOB, FULL, GUILD, ANTIQUARIAN_LANGUAGE_SLOT, Base

try:
    from tests.test_discord_layer import HAVE_DISCORD, fake_interaction, set_input
except ImportError:                                    # pragma: no cover
    HAVE_DISCORD = False

ZWSP, ZWJ, RLO, LRI, BEL = chr(0x200B), chr(0x200D), chr(0x202E), chr(0x2066), chr(0x07)
HF, HCF, HJF, HWF, BRAILLE = chr(0x3164), chr(0x115F), chr(0x1160), chr(0xFFA0), chr(0x2800)
LANG = "language_foreign"

# --- the census (G1) ------------------------------------------------------------------------------------
# ("same", family, spellings): one specialization.  ("different", family, a, b): two.
# ("refused", family, text, catalogue code).  ("stored", family, typed, stored label).
# ("resolves", text, label it reaches or None): after RESOLVE_SETUP is named and given a value.
CENSUS = [
    # round 1 and lane F: case, width, accents on Latin and Greek, punctuation, sharp s
    ("same", LANG, ("French", "FRENCH", "  french ", "Ｆｒｅｎｃｈ")),
    ("same", LANG, ("Français", "FRANÇAIS", "francais", "Francais")),
    ("same", LANG, ("Ancient Greek", "ancient-greek", "ANCIENT  GREEK!", "Ancient. Greek", "Ancient-Gréek")),
    ("same", LANG, ("Ελληνικά", "Ελληνικα", "ΕΛΛΗΝΙΚΆ", "ελληνικα")),
    ("same", LANG, ("Straße", "STRASSE", "strasse")),
    ("same", LANG, ("Sámi", "Sami")),
    ("same", LANG, ("Русский", "РУССКИЙ")),
    ("same", LANG, ("Ｇｅｒｍａｎ", "German")),                      # round 2 (Opus): merged by design
    ("same", LANG, ("Ⅷ", "VIII")),
    ("same", "lore", ("UFO", "ufo", "Ufo")),
    # mixed scripts and digits (round 1), and marks that carry meaning on other scripts (round 2 Opus n1)
    ("different", LANG, "中文1", "日语1"),
    ("different", LANG, "法语1", "日语1"),
    ("different", LANG, "Old 汉语", "Old 日语"),
    ("different", LANG, "Old 汉语", "Old"),
    ("different", LANG, "中文", "日语"),
    ("different", LANG, "ガ", "カ"),
    ("different", LANG, "ドイツ語", "トイツ語"),
    ("different", LANG, "กิน", "กน"),
    ("different", LANG, "ปี", "ปิ"),
    ("different", LANG, "हिंदी", "हिदी"),
    ("different", LANG, "Øst", "Ost"),
    ("different", LANG, "Łódź", "Lodz"),
    ("different", LANG, "Đak", "Dak"),
    ("different", LANG, "ıstanbul", "Istanbul"),                     # round 2 (GPT F-M1): the dotless i
    # stored as typed: trimmed, spaces collapsed, no change of case (G1b)
    ("stored", LANG, "ıstanbul", "ıstanbul"),
    ("stored", "lore", "ufo", "ufo"),
    ("stored", LANG, "  old   norse ", "old norse"),
    ("stored", LANG, "tab" + chr(9) + "name", "tab name"),
    ("stored", LANG, "ß" + "a" * 23, "ß" + "a" * 23),
    # invisible: control and format characters (round 1 GPT m1), blank letters anywhere (G1d; round 2)
    ("refused", LANG, ZWSP, "spec_label_invisible"),
    ("refused", LANG, ZWJ, "spec_label_invisible"),
    ("refused", LANG, RLO + "321", "spec_label_invisible"),
    ("refused", LANG, LRI + "x", "spec_label_invisible"),
    ("refused", LANG, "a" + BEL, "spec_label_invisible"),
    ("refused", LANG, HF, "spec_label_invisible"),
    ("refused", LANG, HCF, "spec_label_invisible"),
    ("refused", LANG, HJF, "spec_label_invisible"),
    ("refused", LANG, HWF, "spec_label_invisible"),
    ("refused", LANG, BRAILLE + "x", "spec_label_invisible"),
    ("refused", LANG, "French" + HF, "spec_label_invisible"),
    ("refused", "pilot", "Air" + BRAILLE + "craft", "spec_label_invisible"),
    ("refused", LANG, "!!!", "spec_label_no_letter"),
    ("refused", LANG, "...", "spec_label_no_letter"),
    ("refused", LANG, "x" * 25, "spec_label_long"),
    ("refused", LANG, "Fr*nch", "spec_label_chars"),
    ("refused", LANG, "@everyone", "spec_label_chars"),
    ("refused", LANG, "Old\nNorse", "spec_label_newline"),
    # another skill's name (round 1 m4 / M2, round 2 Opus m1 and GPT F-M1): any spelling with its normal form
    ("refused", LANG, "Own", "spec_label_taken"),
    ("refused", LANG, "own", "spec_label_taken"),
    ("refused", LANG, "OWN", "spec_label_taken"),
    ("refused", LANG, "Own.", "spec_label_taken"),
    ("refused", LANG, "Ówn", "spec_label_taken"),
    ("refused", LANG, "Ｏｗｎ", "spec_label_taken"),
    ("refused", LANG, "Foreign", "spec_label_taken"),
    ("refused", LANG, "Fóreign", "spec_label_taken"),
    ("refused", LANG, "Ｆｏｒｅｉｇｎ", "spec_label_taken"),
    ("refused", LANG, "foreign!", "spec_label_taken"),
    # resolution (G1e): every spelling with the same normal form, either family name, nothing else
    ("resolves", "Language (Français)", "Français"),
    ("resolves", "language (FRANÇAIS)", "Français"),
    ("resolves", "Language(francais)", "Français"),
    ("resolves", "外语 (francais)", "Français"),
    ("resolves", "外语(FRANÇAIS)", "Français"),
    ("resolves", "Language（Français）", "Français"),
    ("resolves", "LANGUAGE (Ｆｒａｎｃａｉｓ)", "Français"),
    ("resolves", "Language(Foreign) (français)", "Français"),
    ("resolves", "Language Français", "Français"),
    ("resolves", "language - francais", "Français"),
    ("resolves", "Language (Ancient Greek)", "Ancient-Gréek"),
    ("resolves", "language (ancient-greek)", "Ancient-Gréek"),
    ("resolves", "外语 (ANCIENT GREEK)", "Ancient-Gréek"),
    ("resolves", "Language (ıstanbul)", "ıstanbul"),
    ("resolves", "Language (Istanbul)", None),
    ("resolves", "Language (ガ)", "ガ"),
    ("resolves", "Language (カ)", "カ"),
    ("resolves", "Lore (UFO)", "UFO"),
    ("resolves", "lore (ufo)", "UFO"),
    ("resolves", "学识 (Ufo)", "UFO"),
    ("resolves", "Pilot (Français)", None),
    ("resolves", "Language(Own)", "language_own"),                     # the catalogue's own skills keep theirs
    ("resolves", "Language (Own)", None),                              # not a catalogue name; no specialization can take it
    ("resolves", "Language (Ówn)", None),
    ("resolves", "Language(Foreign)", "language_foreign"),
]
RESOLVE_SETUP = [(LANG, "Français"), (LANG, "Ancient-Gréek"), (LANG, "ıstanbul"), (LANG, "ガ"), (LANG, "カ"),
                 ("lore", "UFO")]


class CensusTests(Base):
    """G1: the census passes as a whole; every failure is collected (subTest), none stops the run."""

    def test_same_different_stored(self):
        from cocbot.specializations import clean_label, key_for, normal_form
        for row in CENSUS:
            kind = row[0]
            with self.subTest(row=row):
                if kind == "same":
                    _, family, spellings = row
                    self.assertEqual(len({key_for(family, s) for s in spellings}), 1)
                    self.assertEqual(len({normal_form(s) for s in spellings}), 1)
                elif kind == "different":
                    _, family, a, b = row
                    self.assertNotEqual(normal_form(a), normal_form(b))
                    self.assertNotEqual(key_for(family, a), key_for(family, b))
                elif kind == "stored":
                    _, family, typed, stored = row
                    self.assertEqual(clean_label(typed), stored)
                    key = self.name(family, typed)
                    self.assertEqual(self.conn.execute("SELECT spec_label FROM skill_defs WHERE key = ?",
                                                       (key,)).fetchone()[0], stored)
                    self.conn.rollback()

    def test_refused(self):
        from cocbot.characters.service import ValidationError
        from cocbot.specializations import prepare
        for row in CENSUS:
            if row[0] != "refused":
                continue
            _, family, text, code = row
            with self.subTest(text=repr(text)):
                with self.assertRaises(ValidationError) as e:
                    prepare(self.conn, family, text)
                self.assertEqual(getattr(e.exception.args[0], "code", None), code)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM skill_defs WHERE parent_key IS NOT NULL")
                         .fetchone()[0], 0)

    def test_resolves(self):
        """Every resolver: resolve_skill (the catalogue lookup), /check's target and the sheet's set_skill."""
        from cocbot.characters.check_target import resolve_check_target
        from cocbot.db.repo_skill_defs import resolve_skill
        b = self.inv.create(BOB, "Bo", "coc7e").id
        self.inv.set_characteristics(BOB, b, FULL)
        self.inv.finalize(BOB, b, confirm_unspent=True)
        keys = {}
        for n, (family, label) in enumerate(RESOLVE_SETUP):
            keys[label] = self.name(family, label)
            self.inv.set_skill(BOB, b, keys[label], 40 + n)
        self.inv.select(BOB, b, GUILD)
        keys["language_own"], keys["language_foreign"] = "language_own", "language_foreign"
        for row in CENSUS:
            if row[0] != "resolves":
                continue
            _, text, expected = row
            with self.subTest(text=text):
                found = resolve_skill(text, conn=self.conn)
                self.assertEqual(found.key if found else None, keys.get(expected))
                if expected in RESOLVE_SETUP_LABELS:
                    target = resolve_check_target(self.conn, BOB, GUILD, text)
                    self.assertEqual(target.key, keys[expected])
                    self.assertEqual(target.value, 40 + RESOLVE_SETUP_LABELS.index(expected))


RESOLVE_SETUP_LABELS = [label for _, label in RESOLVE_SETUP]


# --- G6 a value already on a family's own skill can be lowered or cleared -----------------------------------

class FamilyValueTests(Base):
    def test_lowering_and_clearing_allowed_raising_refused(self):
        from cocbot.characters.service import ValidationError
        b = self.inv.create(BOB, "Bo", "coc7e").id
        self.inv.set_characteristics(BOB, b, FULL)
        self.inv.finalize(BOB, b, confirm_unspent=True)
        for family in ("language_foreign", "pilot", "survival", "lore"):
            with self.subTest(family=family):
                self.conn.execute("INSERT INTO investigator_skills (investigator_id, skill_key, value) VALUES (?, ?, 40)",
                                  (b, family))                     # a value from before specializations
                self.conn.commit()
                self.inv.set_skill(BOB, b, family, 30)              # lowered
                self.assertEqual(self.inv.get(BOB, b).skills[family], 30)
                with self.assertRaises(ValidationError):
                    self.inv.set_skill(BOB, b, family, 35)          # raised: refused
                self.assertEqual(self.inv.get(BOB, b).skills[family], 30)
                self.inv.set_skill(BOB, b, family, None)            # cleared
                self.assertNotIn(family, self.inv.get(BOB, b).skills)
                with self.assertRaises(ValidationError):
                    self.inv.set_skill(BOB, b, family, 30)          # no value now: above base is raising


# --- G2 a confirmation applies only the numbers it showed (service) -----------------------------------------

class ExpectTests(Base):
    def test_allocate_batch_saves_nothing_when_the_points_shown_changed(self):
        from cocbot.occupations.service import ChoicesChanged, load_points
        a = self.seven()
        raft = ("survival__raft", "survival", "Raft")
        self.svc.allocate_batch(ALICE, a, {raft[0]: (None, 10)}, pending=[raft])
        self.svc.allocate_batch(ALICE, a, {raft[0]: (None, 33)})            # another panel
        with self.assertRaises(ChoicesChanged):
            self.svc.allocate_batch(ALICE, a, {raft[0]: (None, 0)}, expect={raft[0]: (None, 10)})
        self.assertEqual(load_points(self.conn, a)[raft[0]], (0, 33))
        self.assertFalse(self.conn.in_transaction)
        self.svc.allocate_batch(ALICE, a, {raft[0]: (None, 0)}, expect={raft[0]: (None, 33)})
        self.assertNotIn(raft[0], load_points(self.conn, a))


# --- screens (fake interactions) ----------------------------------------------------------------------------

def embed_text(embed):
    return "\n".join([embed.title or "", embed.description or ""] + [f"{f.name}\n{f.value}" for f in embed.fields])


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class LaneGScreenTests(spec_tests.ScreenTests):
    """Runs only the tests defined here, not ScreenTests' own."""

    def setUp(self):
        super().setUp()
        from apps.discord_bot.characters_cog import CharacterCog
        self.cog = CharacterCog(self.bot, self.db)
        self.arun(self.bot.add_cog(self.cog))

    def defined(self, key):
        with self.conn() as conn:
            return conn.execute("SELECT COUNT(*) FROM skill_defs WHERE key = ?", (key,)).fetchone()[0] == 1

    def interest_named(self, a, family, text, points, lang="en"):
        """Other skill -> family -> Type another: name and interest points in one form; returns the reply."""
        _, view = self.step(a, "allocation", lang=lang, picking=True, query=family.split("_")[0])
        _, _, kw = self.click(view.picker_selected, family)
        _, (modal,), _ = self.click(kw["view"].type_button.callback)
        set_input(modal.name_input, text)
        set_input(modal.points_input, points)
        return self.click(modal.on_submit)[2]

    def modal_submit(self, opener, value):
        _, (modal,), _ = self.click(opener)
        set_input(modal.points_input, value)
        return self.click(modal.on_submit)[2]

    # G2: the two-panel sequence of the review (GPT F-M2)
    def test_confirm_remove_applies_only_the_points_it_showed(self):
        a = self.hero()
        self.interest_named(a, "survival", "Raft", "10")
        _, panel_a = self.step(a, "allocation", screen="interest", selected="survival__raft")
        _, panel_b = self.step(a, "allocation", screen="interest", selected="survival__raft")
        _, _, kw = self.click(panel_a._remove)
        confirm_a = kw["view"]
        self.assertIn("Remove all 10 interest points", embed_text(kw["embed"]))
        kw = self.modal_submit(panel_b._edit, "33")                        # panel B: Set mode, 33
        self.assertEqual(self.points(a)[0]["survival__raft"], (0, 33))
        _, _, kw = self.click(confirm_a._remove)
        self.assertIn("Nothing was saved", kw["content"])
        self.assertIn("33 interest points", embed_text(kw["embed"]))       # the screen as it is now
        self.assertEqual(self.points(a)[0]["survival__raft"], (0, 33))
        self.assertEqual(kw["view"].remove_button.label, "Remove")         # lane R2 X1: no stale confirmation kept
        _, _, kw = self.click(kw["view"]._remove)
        self.assertIn("Remove all 33 interest points", embed_text(kw["embed"]))
        _, _, kw = self.click(kw["view"]._remove)                          # confirmed with the numbers shown
        self.assertNotIn("survival__raft", self.points(a)[0])
        self.assertIn("Survival (Raft): Personal interest 33 → 0", kw["content"])

    # G2: Review's "Confirm: finish and lose N points"
    def test_finish_confirmation_applies_only_the_number_it_showed(self):
        from apps.discord_bot.creation_views import choice_slots
        from cocbot import specializations as specs
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.rules import choice_count
        from cocbot.occupations.service import CreationService
        a = self.hero(occupation="accountant")
        with self.conn() as conn:
            svc = CreationService(conn)
            inv = InvestigatorService(conn).get(ALICE, a)
            occ = svc.occupation_of(inv)
            for i in choice_slots(occ):
                opts = [k for k in svc.pick_options(inv, i, 0) if not specs.is_family(k)]
                svc.set_slot_picks(ALICE, a, i, opts[:choice_count(occ.slots[i])])
            svc.allocate(ALICE, a, "credit_rating", occupation_points=40)
        _, review = self.step(a, "review")
        _, _, kw = self.click(review._finish)
        confirm = kw["view"]
        shown = confirm.finish_btn.label
        self.assertIn("lose", shown)
        with self.conn() as conn:                                          # another panel spends 10 more
            CreationService(conn).allocate_batch(ALICE, a, {"accounting": (10, None)})
        _, _, kw = self.click(confirm._finish)
        self.assertIn("Nothing was saved", kw["content"])
        self.assertNotEqual(kw["view"].finish_btn.label, shown)
        self.assertFalse(kw["view"].confirm)                                # lane R2 X1: no stale confirmation kept
        with self.conn() as conn:
            self.assertEqual(InvestigatorService(conn).get(ALICE, a).status, "draft")
        _, _, kw = self.click(kw["view"]._finish)                           # asks again, with the number as it is now
        self.assertNotEqual(kw["view"].finish_btn.label, shown)
        _, _, kw = self.click(kw["view"]._finish)                           # confirmed with the number shown
        with self.conn() as conn:
            self.assertEqual(InvestigatorService(conn).get(ALICE, a).status, "ready")

    # G3: "Edit ... again" after a refused, zero or removing save (GPT F-m1)
    def test_edit_again_remakes_the_definition_it_carries(self):
        a = self.hero()
        for bad in ("abc", "0", "999"):
            with self.subTest(points=bad):
                kw = self.interest_named(a, "survival", "Raft", bad)
                self.assertFalse(self.defined("survival__raft"))
                again = kw["view"].previous_button
                self.assertIn("Survival (Raft)", again.label)
                kw = self.modal_submit(again.callback, "12")
                self.assertNotIn("Unknown skill", kw["content"])
                self.assertEqual(self.points(a)[0]["survival__raft"], (0, 12))
                _, _, kw = self.click(kw["view"]._remove)                  # and remove it again
                _, _, kw = self.click(kw["view"]._remove)
                self.assertFalse(self.defined("survival__raft"))
                if bad == "999":                                           # after the removing save too
                    kw = self.modal_submit(kw["view"].previous_button.callback, "7")
                    self.assertEqual(self.points(a)[0]["survival__raft"], (0, 7))

    def test_archetype_screen_remakes_a_named_specialization_set_to_zero(self):
        h = self.hero("pulp", "pulp_archaeologist", archetype="adventurer")
        _, ap = self.step(h, "allocation", screen="archetype")
        _, _, kw = self.click(ap.add_buttons[0].callback)
        _, (modal,), _ = self.click(kw["view"].type_button.callback)
        set_input(modal.name_input, "Greek")
        _, _, kw = self.click(modal.on_submit)
        key = "language_foreign__greek"
        for value in ("10", "0", "15"):
            view = kw["view"]
            _, (modal,), _ = self.click(view._edit)
            for k, (ti, _) in modal.inputs.items():
                set_input(ti, value if k == key else "")
            _, _, kw = self.click(modal.on_submit)
            with self.subTest(value=value):
                self.assertNotIn("Unknown skill", kw["content"])
                self.assertIn("Language (Greek)", kw["content"])
                self.assertIn(key, kw["view"].keys)
                self.assertEqual(self.points(h)[1].get(key, 0), int(value))
                self.assertEqual(self.defined(key), value != "0")

    # G4: no part-way save while the families ticked together are named
    def test_save_is_disabled_until_every_family_ticked_is_named(self):
        a = self.hero(occupation="doctor")
        _, view = self.step(a, "choices", group=1, category="knowledge")
        _, _, kw = self.click(view.picker_selected_many, ["language_foreign", "lore"])
        self.assertTrue(kw["view"].save_button.disabled)
        _, (modal,), _ = self.click(kw["view"].type_button.callback)
        set_input(modal.name_input, "Arabic")
        _, _, kw = self.click(modal.on_submit)
        self.assertEqual(kw["view"].family, "lore")
        self.assertTrue(kw["view"].save_button.disabled)                   # the review's premature Save
        _, _, kw = self.click(kw["view"]._back)                             # Back: nothing written
        self.assertEqual({k for (s, _), k in self.picks(a).items() if s == 6}, set())
        with self.conn() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM skill_defs WHERE parent_key IS NOT NULL")
                             .fetchone()[0], 0)

    # G5a: a receipt names what the save removed, through every batch path (Opus m2)
    def test_receipts_name_the_specialization_a_save_removed(self):
        a = self.hero()
        cases = (("lore", "Dream", "lore__dream"), ("lore", "梦境", None))
        for lang, family_name in (("en", "Lore"), ("zh", "学识")):
            for path in ("overview", "picker", "screen"):
                for family, text, _ in cases:
                    with self.subTest(lang=lang, path=path, label=text):
                        self.interest_named(a, family, text, "10")
                        with self.conn() as conn:
                            from cocbot.specializations import key_for
                            key = key_for(family, text)
                        self.assertTrue(self.defined(key))
                        if path == "overview":
                            _, view = self.step(a, "allocation", lang=lang)
                            _, _, kw = self.click(view.submit_batch, {key: (None, 0)}, [])
                        elif path == "picker":
                            _, view = self.step(a, "allocation", lang=lang, picking=True, query="lore")
                            _, _, kw = self.click(view.submit_batch, {key: (None, 0)}, [], key)
                        else:
                            _, view = self.step(a, "allocation", lang=lang, screen="interest", selected=key)
                            _, _, kw = self.click(view.submit_batch, {key: (None, 0)}, [], key)
                        self.assertFalse(self.defined(key))
                        self.assertIn(f"{family_name} ({text})", kw["content"])

    def test_archetype_change_receipt_names_what_it_removed(self):
        from cocbot.occupations.service import CreationService
        from cocbot.pulp import data as pulp_data
        h = self.hero("pulp", "pulp_archaeologist", archetype="adventurer")
        aircraft = ("pilot__aircraft", "pilot", "Aircraft")
        from cocbot.specializations import key_for
        zh = (key_for("language_foreign", "中文"), "language_foreign", "中文")
        with self.conn() as conn:
            CreationService(conn).allocate_archetype(ALICE, h, {aircraft[0]: 30, zh[0]: 20}, pending=[aircraft, zh])
        no_pilot = next(x for x in pulp_data.archetypes().values()
                        if "pilot" not in x.skills and "language_foreign" not in x.skills)
        _, view = self.step(h, "archetype")
        _, _, kw = self.click(view.take, no_pilot.key, no_pilot.core[0])
        self.assertIn("Pilot (Aircraft) 30", kw["content"])
        self.assertIn("Language (中文) 20", kw["content"])
        self.assertNotIn("pilot__aircraft", kw["content"])

    def test_allocate_command_receipt_names_what_it_removed(self):
        a = self.hero()
        self.interest_named(a, "survival", "Raft", "10")
        it = fake_interaction(ALICE)
        self.arun(self.cog.allocate.callback(self.cog, it, "survival__raft", None, 0, str(a)))
        text = it.response.calls[0][1][0] if it.response.calls[0][1] else it.response.calls[0][2]["content"]
        self.assertFalse(self.defined("survival__raft"))
        self.assertIn("Survival (Raft)", text)

    # G5b: the family part follows the viewer's language on the sheet, in /check titles and /character skill
    def test_family_part_follows_the_viewer(self):
        from apps.discord_bot.views import render_panel
        from cocbot.characters.service import InvestigatorService
        from cocbot.preferences import set_language
        b = self.hero(occupation=None)
        with self.conn() as conn:
            InvestigatorService(conn).finalize(ALICE, b, confirm_unspent=True)
        it = fake_interaction(ALICE)
        self.arun(self.cog.skill.callback(self.cog, it, "外语(Arabic)", 45, str(b)))      # typed in Chinese
        self.assertIn("Language (Arabic) = **45**", it.response.calls[0][1][0])         # English viewer
        for lang, name, typed in (("en", "Language (Arabic)", "外语 (Arabic)"), ("zh", "外语 (Arabic)", "Language (Arabic)")):
            with self.subTest(lang=lang):
                embed, _ = self.build(lambda: render_panel(self.ctx(lang), b))
                self.assertIn(name, embed_text(embed))
                with self.conn() as conn:
                    set_language(conn, ALICE, lang)
                it = fake_interaction(ALICE)
                it.locale = None
                self.arun(self.bot.tree.get_command("check").callback(it, typed, 0))
                self.assertIn(name, embed_text(it.response.calls[0][2]["embed"]))
        with self.conn() as conn:
            set_language(conn, ALICE, "zh")
        it = fake_interaction(ALICE)
        self.arun(self.cog.skill.callback(self.cog, it, "Language (Arabic)", 50, str(b)))
        self.assertIn("外语 (Arabic) = **50**", it.response.calls[0][1][0])


# ScreenTests' own tests run in their own module, not again here
for _name in [n for n in vars(spec_tests.ScreenTests) if n.startswith("test_")]:
    setattr(LaneGScreenTests, _name, None)


if __name__ == "__main__":
    unittest.main()
