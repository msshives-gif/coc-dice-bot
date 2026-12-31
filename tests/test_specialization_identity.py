"""Specialization names, skill values, refunds and creation screens.

Expected values come from the tables written here (the identity pairs, the
refused labels), the catalogues read as data (data/pulp/archetypes.json for which archetypes list Pilot;
data/occupations/occupations.json for Doctor's slots: a fixed Language and "any two" skills; Antiquarian:
fixed Language in slot 4) and the steps to reproduce each issue. Nothing is read back from the code
under test.
"""
import unittest
from types import SimpleNamespace

from tests import test_specializations as spec_tests
from tests.test_specializations import ALICE, BOB, FULL, GUILD, ANTIQUARIAN_LANGUAGE_SLOT, Base

try:
    from tests.fakes import HAVE_DISCORD, fake_interaction, set_input
except ImportError:                                    # pragma: no cover
    HAVE_DISCORD = False

KEEPER, TABLE = 333333333333333333, 700000000000000001


def defined(conn, key):
    return conn.execute("SELECT COUNT(*) FROM skill_defs WHERE key = ?", (key,)).fetchone()[0] == 1


def spec_rows(conn):
    return sorted(r[0] for r in conn.execute("SELECT key FROM skill_defs WHERE parent_key IS NOT NULL"))


# --- identity, keys and refused labels ---------------------------------------------------------------

class IdentityTests(Base):
    SAME = [  # authored: each group is one specialization
        ("language_foreign", ("French", "FRENCH", "  french ", "Ｆｒｅｎｃｈ")),
        ("language_foreign", ("Français", "FRANÇAIS", "francais", "Francais")),
        ("language_foreign", ("Ancient Greek", "ancient-greek", "ANCIENT  GREEK!", "Ancient. Greek")),
        ("language_foreign", ("Ελληνικά", "Ελληνικα", "ΕΛΛΗΝΙΚΆ")),
        ("language_foreign", ("Straße", "STRASSE", "strasse")),
        ("language_foreign", ("Sámi", "Sami")),
    ]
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


    def test_refused_labels_say_why(self):
        from engine.errors import ValidationError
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


    def test_check_title_takes_the_language_from_the_family_part(self):
        """"/check Language (中文)" is titled in English, "外语 (French)" in Chinese."""
        from cocbot.characters.check_target import resolve_check_target
        a = self.seven()
        zh = self.name("language_foreign", "中文")
        self.svc.set_pick(ALICE, a, ANTIQUARIAN_LANGUAGE_SLOT, 0, zh)
        self.inv.select(ALICE, a, GUILD)
        self.assertEqual(resolve_check_target(self.conn, ALICE, GUILD, "Language (中文)").label, "Language (中文)")
        self.assertEqual(resolve_check_target(self.conn, ALICE, GUILD, "外语 (中文)").label, "外语 (中文)")


# --- archetype points on a specialization ---------------------------------------------------------------

class ArchetypeTests(Base):
    def test_set_archetype_keeps_points_the_new_archetype_allows(self):
        from cocbot.occupations.choices import load_archetype_points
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


# --- a definition exists only while something uses it ------------------------------------------------------

class LifetimeTests(Base):

    def test_a_refused_save_keeps_nothing(self):
        from cocbot.occupations.allocation import BatchRejected
        a = self.seven()
        raft = ("survival__raft", "survival", "Raft")
        with self.assertRaises(BatchRejected):          # 500 interest points: over the budget
            self.svc.allocate_batch(ALICE, a, {raft[0]: (None, 500)}, pending=[raft])
        self.assertFalse(defined(self.conn, raft[0]))
        self.svc.allocate_batch(ALICE, a, {raft[0]: (None, 0)}, pending=[raft])      # nothing changed
        self.assertFalse(defined(self.conn, raft[0]))


# --- the family's own skill never holds a trained value --------------------------------------------------

class FamilyWriterTests(Base):
    def finished(self, owner, ruleset, name):
        inv = self.inv.create(owner, name, ruleset)
        self.inv.set_characteristics(owner, inv.id, FULL)
        return self.inv.finalize(owner, inv.id, confirm_unspent=True).id

    def test_set_skill_refuses_a_family_in_both_rulesets_draft_and_finished(self):
        from engine.errors import ValidationError
        for ruleset in ("coc7e", "pulp"):
            draft = self.inv.create(ALICE, f"D {ruleset}", ruleset)
            self.inv.set_characteristics(ALICE, draft.id, FULL)
            done = self.finished(ALICE, ruleset, f"F {ruleset}")
            for inv_id in (draft.id, done):
                for family, text in (("pilot", "Pilot"), ("language_foreign", "Language(Foreign)"),
                                     ("lore", "Lore")):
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


# --- a refund confirmation applies only what it showed -------------------------------------------------

class RefundTests(Base):
    def test_stale_confirmation_saves_nothing(self):
        from cocbot.occupations.choices import ChoicesChanged, load_picks, load_points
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


# --- catalogue issues ---------------------------------------------------------------------------------------


# --- names are never re-cased -----------------------------------------------------------------------------


# --- screens ----------------------------------------------------------------------------------------------------

@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class SpecializationIdentityScreenTests(spec_tests.ScreenTests):
    """The screens (fake interactions). Runs only the tests defined here, not ScreenTests' own."""

    def setUp(self):
        super().setUp()
        from apps.discord_bot.sheet.characters_cog import CharacterCog
        self.cog = CharacterCog(self.bot, self.db)
        self.arun(self.bot.add_cog(self.cog))

    def rows(self):
        with self.conn() as conn:
            return spec_rows(conn)


    def test_allocate_base_example_can_be_pasted_into_skill(self):
        i = self.hero()

        def allocate(name):
            it = fake_interaction(ALICE)
            self.arun(self.cog.allocate.callback(self.cog, it, name, None, 30, str(i)))
            return it.response.calls[0]

        reply = allocate("Firearms (NewGun)")[1][0]
        example = reply[reply.index("Firearms (NewGun)"):].rstrip(".")
        self.assertIn("view", allocate(example)[2])

    def test_interest_form_with_bad_points_writes_nothing(self):
        a = self.hero()
        _, view = self.step(a, "allocation", picking=True, query="survival")
        _, _, kw = self.click(view.picker_selected_many, ["survival"])
        _, (modal,), _ = self.click(kw["view"].type_button.callback)
        set_input(modal.name_input, "Raft")
        _, _, kw = self.click(modal.on_submit)
        _, (box,), _ = self.click(kw["view"].box_button.callback)
        set_input(box.box, "Survival (Raft): abc")
        _, _, kw = self.click(box.on_submit)
        self.assertTrue(kw["view"].save_button.disabled)
        self.assertEqual(self.rows(), [])
        _, view = self.step(a, "allocation", picking=True, naming="survival")
        self.assertNotIn("Raft", [o.label for o in view.spec_select.options])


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


    # the sheet's Skill form, /character skill and its autocomplete
    def test_skill_refusal_keeps_the_english_family_name(self):
        inv_id = self.hero(occupation=None)
        for key, name in (("art_craft", "Art/Craft"), ("language_foreign", "Language(Foreign)")):
            it = fake_interaction(ALICE)
            self.arun(self.cog.skill.callback(self.cog, it, key, 97, str(inv_id)))
            self.assertIn(name, it.response.calls[0][1][0])

    def test_sheet_skill_form_and_skill_command_refuse_the_family_and_name_new_ones(self):
        from apps.discord_bot.sheet.editor import modal as editor_form
        from cocbot.characters.service import InvestigatorService
        from engine.errors import ValidationError
        for ruleset, owner in (("coc7e", ALICE), ("pulp", BOB)):
            inv_id = self.hero(ruleset, occupation=None, archetype="adventurer" if ruleset == "pulp" else None,
                               owner=owner)
            with self.conn() as conn:
                inv = InvestigatorService(conn).get(owner, inv_id)
            modal = self.build(lambda: editor_form(self.ctx(user=owner), inv, "skill"))
            set_input(modal.skill_input, "Pilot")
            set_input(modal.value_input, "75")
            refused = fake_interaction(owner)
            self.arun(modal.on_submit(refused))
            self.assertIn("specialization", str(refused.response.calls[0]))
            set_input(modal.skill_input, "Pilot (Aircraft)")
            self.arun(modal.on_submit(fake_interaction(owner)))
            with self.conn() as conn:
                self.assertEqual(InvestigatorService(conn).get(owner, inv_id).skills["pilot__aircraft"], 75)
            it = fake_interaction(owner)
            it.namespace = SimpleNamespace(investigator=str(inv_id))
            self.arun(self.cog.skill.callback(self.cog, it, "Survival", 65, str(inv_id)))
            with self.conn() as conn:
                self.assertEqual(InvestigatorService(conn).get(owner, inv_id).skills["survival"], 65)
            it = fake_interaction(owner)
            self.arun(self.cog.skill.callback(self.cog, it, "Survival (Desert)", 65, str(inv_id)))
            with self.conn() as conn:
                self.assertEqual(InvestigatorService(conn).get(owner, inv_id).skills["survival__desert"], 65)
            it = fake_interaction(owner)
            it.namespace = SimpleNamespace(investigator=str(inv_id))
            offered = [c.value for c in self.arun(self.cog.skill_autocomplete(it, "surv"))]
            self.assertIn("survival__desert", offered)

    # other players' specializations never take a place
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


    # Lore (UFO) keeps its spelling in the saved message and the interest listing
    def test_ufo_keeps_its_spelling(self):
        a = self.hero()
        _, view = self.step(a, "allocation", picking=True, query="lore")
        _, _, kw = self.click(view.picker_selected_many, ["lore"])
        kw["view"].spec_select._values = ["UFO"]
        _, _, kw = self.click(kw["view"].spec_select.callback)
        _, (modal,), _ = self.click(kw["view"].box_button.callback)
        self.assertIn("Lore (UFO): 0", modal.box.default)
        set_input(modal.box, "Lore (UFO): 10")
        _, _, kw = self.click(modal.on_submit)
        _, _, kw = self.click(kw["view"].save_button.callback)
        self.assertIn("Lore (UFO)", kw["content"])
        self.assertNotIn("Ufo", kw["content"])
        listing = kw["embed"].description
        self.assertIn("Lore (UFO)", listing)
        self.assertNotIn("Ufo", listing)


    # the Keeper's detail screen shows the stored creation notes
    def test_keeper_detail_shows_the_creation_notes_in_the_keepers_language(self):
        from apps.discord_bot.keeper.keeper_views import render_detail
        from apps.discord_bot.posts.panels import Ctx
        from cocbot.campaigns.service import CampaignService
        from engine.text.i18n import Msg, encode_msgs
        from tests.test_pulp_discord_creation import check_embed_limits
        inv_id = self.hero(occupation=None)
        with self.conn() as conn:
            conn.execute("UPDATE coc_sheets SET status='ready', creation_notes=? WHERE investigator_id=?",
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
    setattr(SpecializationIdentityScreenTests, _name, None)


if __name__ == "__main__":
    unittest.main()
