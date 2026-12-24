"""/character import. The import reads the export's own field map backwards, so a sheet the bot fills
comes back as the same investigator (the guard against the two directions drifting); a name that matches nothing is
listed, never dropped; an imported draft finishes with its warnings only once they are confirmed, and keeps them for the
Keeper; the PDF layer reads a form's text and check box values."""
import unittest

from cocbot.export import import_fields
from cocbot.characters import sheet_edit, sheet_values
from cocbot.characters.service import InvestigatorService
from cocbot.export import sheet_import as si
from cocbot.export import sheet_pdf as sp
from cocbot.pulp import data as pulp_data
from cocbot.pulp.service import PulpService
from cocbot.rolls.improvement import set_tick, ticked
from tests.helpers import fresh_db
from tests.fakes import HAVE_DISCORD

ALICE = 111
CHARS = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}


def as_fields(conn, inv):
    """What the export writes into the sheet's fields, as a plain mapping (the reader's input), every field of the
    sheet's own present."""
    v = sp.sheet_values(conn, inv, list(ticked(conn, inv.id)))
    fields = dict(v.text)
    fields.update(v.metadata())
    fields.update({box: "/Yes" for box in v.checks})
    for whole, boxes in v.flows:
        fields[boxes[0]] = whole
    for name in import_fields.SIGNATURE[v.kind] + import_fields.COMMON:
        fields.setdefault(name, "")
    return fields


def legacy_readings():
    """One shared database. Also runnable against a checkout from before flexible names."""
    from contextlib import closing
    from cocbot import specializations as specs
    from cocbot.campaigns.keeper_sheet import _target
    from cocbot.characters.check_target import resolve_check_target
    from cocbot.db.repo_skill_defs import resolve_skill, search_skills
    from cocbot.ui.skill_picker import build_search_index, search
    from apps.discord_bot.creation.points_box import read_box
    from tests.test_quick_fire_skills import QUICK

    with closing(fresh_db()) as conn:
        svc = InvestigatorService(conn)
        hero = svc.create(ALICE, "Alma", "coc7e")
        svc.set_characteristics(ALICE, hero.id, CHARS)
        svc.set_skill(ALICE, hero.id, "Language (Own) (French)", 77)
        for name in ("Language (Other French)", "Language (French)", "Custom skill (Language Own English)",
                     "Science (Fiction)", "Science (Science Fiction)", "Art/Craft (Science Fiction)",
                     "Survival (Desert)", "Survival (Survival Desert)", "Survival (Survival)"):
            # French belongs to a second sheet, since it is Alma's own language.
            if name == "Language (French)":
                other = svc.create(ALICE, "Bea", "coc7e")
                svc.set_skill(ALICE, other.id, name, 65)
            elif name == "Science (Science Fiction)":
                key = specs.ensure(conn, "science", "Science Fiction")
                svc.set_skill(ALICE, hero.id, key, 32)
            else:
                svc.set_skill(ALICE, hero.id, name, 32)
        hero = svc.finalize(ALICE, hero.id, confirm_unspent=True)
        for n, (text, expected) in enumerate((
                ("Language: Other French", "language_foreign__other_french"),
                ("Language Own English", "custom_skill__language_own_english"),
                ("Science Fiction", "science__fiction"),
                ("Survival Desert", "survival__desert"),
                ("Firearms (Firearms-Handgun)", "firearms__firearms_handgun"),
                ("Language (Old ［Norse］)", "language_foreign__old_norse"),
                ("Firearms (Handgun)", "handgun"))):
            hero = svc.set_skill(ALICE, hero.id, text, 40 + n, base=12)
            yield text, expected, {
                "sheet": next(k for k, v in hero.skills.items() if v == 40 + n),
                "lookup": resolve_skill(text, conn=conn).key,
                "check": resolve_check_target(conn, ALICE, None, text, investigator=hero, pending=[]).key,
                "points": next(iter(read_box(conn, hero, text + ": 15").entries)),
                "keeper": _target(conn, text)[1],
                "tick": set_tick(conn, ALICE, hero.id, text, True)[1],
            }
        for name, key in (("Science (Fiction)", "science__fiction"), ("Survival (Desert)", "survival__desert")):
            index = build_search_index(conn)
            yield name, key, {"search": search(index, list(index), name)[0],
                              "autocomplete": search_skills(conn, name)[0][0]}
        prepare = getattr(specs, "prepare_input", specs.prepare)
        yield "Science Fiction", "science__science_fiction", {"family": prepare(conn, "science", "Science Fiction")[0]}
        hero = svc.set_skill(ALICE, other.id, "Language (Own) (Old ［Norse］)", None)
        yield "own", "Old ［Norse］", {"name": hero.own_language}

        hero = svc.set_skill(ALICE, other.id, "Language (Own) (Danish)", None)
        hero = svc.set_skill(ALICE, other.id, "Language (Own Danish)", 42)
        target = resolve_check_target(conn, ALICE, None, "Language Own Danish", investigator=hero, pending=[])
        yield "Language Own Danish", "language_foreign__own_danish", {"check": target.key}

        # These are the literal labels on old exported lines, even if they resemble whole names.
        for group, label, key in (("art_craft", "Science Fiction", "art_craft__science_fiction"),
                                  ("survival", "Survival Desert", "survival__survival_desert"),
                                  ("survival", "Survival", "survival__survival")):
            fields = as_fields(conn, other)
            part = "art_craft_1" if group == "art_craft" else group
            fields["skill_" + part + "_name"] = label
            fields["skill_" + part] = "53"
            fields[sp.check_field(part)] = "/Yes"
            copy = si.import_sheet(conn, ALICE, si.read_fields(fields)).investigator
            yield label, key, {"import": next(k for k, v in copy.skills.items() if v == 53),
                               "tick": si.record(copy)["ticks"][0]}

        pulp = PulpService(conn)
        iid = svc.create(ALICE, "Cam", "pulp", age=30).id
        pulp.set_archetype(ALICE, iid, "adventurer", "DEX")
        svc.set_characteristics(ALICE, iid, QUICK)
        pulp.set_creation_talents(ALICE, iid, ["lore", "lucky"])
        fields = as_fields(conn, svc.get(ALICE, iid))
        fields["investigator_talents"] = "Lore: Lore Dream\nLucky"
        copy = si.import_sheet(conn, ALICE, si.read_fields(fields)).investigator
        yield "Lore", "Lore Dream", {"talent": next(t.note for t in copy.talents if t == "lore")}


def test_legacy_readings():
    for text, expected, readings in legacy_readings():
        for reader, actual in readings.items():
            assert actual == expected, (text, reader, actual, expected)


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()
        self.addCleanup(self.conn.close)
        self.svc = InvestigatorService(self.conn)

    def pulp_hero(self):
        arch = next(a for a in pulp_data.archetypes().values() if len(a.core) == 1)
        inv = self.svc.create(ALICE, "Bea", ruleset="pulp", age=30, residence="Arkham")
        PulpService(self.conn).set_archetype(ALICE, inv.id, arch.key)
        self.svc.set_characteristics(ALICE, inv.id, {**CHARS, arch.core[0]: 90})
        PulpService(self.conn).set_creation_talents(ALICE, inv.id, list(pulp_data.talents())[:2])
        for skill, value in (("Language (French)", 60), ("Pilot (Boat)", 35), ("Chemistry", 50), ("Sword", 50),
                             ("Library Use", 70), ("Language (Own) (English)", 80), ("Credit Rating", 40)):
            self.svc.set_skill(ALICE, inv.id, skill, value)
        rest = sheet_edit.SheetRestService(self.conn)
        rest.set_backstory(ALICE, inv.id, {"people": "My sister Ada", "traits": "Brave"})
        rest.set_key_connection(ALICE, inv.id, "people")
        rest.add_weapon(ALICE, inv.id, name=".38 Revolver", skill="handgun", damage="1D10")
        self.svc.finalize(ALICE, inv.id)
        for key in ("library_use", "language_foreign__french"):
            set_tick(self.conn, ALICE, inv.id, key, True)
        return self.svc.get(ALICE, inv.id)

    def test_survival_score_and_tick_without_a_label_belong_to_plain_survival(self):
        inv = self.svc.create(ALICE, "Ada", "coc7e")
        self.svc.set_characteristics(ALICE, inv.id, CHARS)
        other = self.svc.create(ALICE, "Ben", "coc7e")
        self.svc.set_skill(ALICE, other.id, "Survival (Survival)", 60)
        inv = self.svc.set_skill(ALICE, inv.id, "Survival", 45)
        fields = as_fields(self.conn, inv)
        self.assertFalse(fields.get("skill_survival_name"))
        fields[sp.check_field("survival")] = "/Yes"
        copy = si.import_sheet(self.conn, ALICE, si.read_fields(fields)).investigator
        self.assertEqual(copy.skills["survival"], 45)
        self.assertIn("survival", si.record(copy)["ticks"])

    def test_a_filled_sheet_comes_back_as_the_same_investigator_and_what_matches_nothing_is_listed(self):
        inv = self.pulp_hero()
        fields = as_fields(self.conn, inv)
        fields["skill_custom_1_name"], fields["skill_custom_1"] = "Basket weaving", "33"
        # a skill the bot does not hold is not defined for everyone by an unfinished import; the
        # export's own marks line is listed; a list weapon keeps the list's magazine; a long printed value
        # still fits the record
        free = next(n for n in range(1, 9) if not fields.get(f"skill_science_{n}_name"))
        fields[f"skill_science_{free}_name"], fields[f"skill_science_{free}"] = "Xenology", "30"
        fields[sp.STORY_FIELDS[0]] = "Marks: Dead\n\n" + fields.get(sp.STORY_FIELDS[0], "")
        fields["weapon_2_name"] = "Bow and arrows"
        fields["attribute_move"] = "9" * 4000
        defs = self.conn.execute("SELECT COUNT(*) FROM skill_defs").fetchone()[0]
        result = si.import_sheet(self.conn, ALICE, si.read_fields(fields))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM skill_defs").fetchone()[0], defs)
        new = result.investigator
        self.assertEqual((new.name, result.taken_name, new.ruleset, new.status), ("Bea (imported)", "Bea", "pulp", "draft"))
        self.assertEqual((dict(new.characteristics), new.luck), (dict(inv.characteristics), inv.luck))
        self.assertEqual((new.archetype_key, new.core_characteristic, new.talents),
                         (inv.archetype_key, inv.core_characteristic, inv.talents))
        self.assertEqual((dict(new.skills), new.own_language, new.residence), (dict(inv.skills), "English", "Arkham"))
        rest, before = sheet_values.load(self.conn, new.id), sheet_values.load(self.conn, inv.id)
        self.assertEqual((dict(rest.backstory), rest.key_connection), (dict(before.backstory), "people"))
        self.assertEqual([(w.name, w.skill_key, w.damage) for w in rest.weapons][:1], [(".38 Revolver", "handgun", "1D10")])
        self.assertEqual(rest.weapons[1].ammo_capacity, 1)
        self.assertEqual(sorted(si.record(new)["ticks"]), ["language_foreign__french", "library_use"])
        codes = [m.code for m in result.notes]
        self.assertIn("b16i_n_skill", codes)             # listed with what it was and where, never dropped
        self.assertIn("fx15i_n_story_marks", codes)
        self.assertIn("fx15i_n_new_skill", codes)

    def test_ticked_boxes_arrive_once_without_a_new_con_roll(self):
        from cocbot.campaigns import carried
        from cocbot.campaigns.service import CampaignService
        from cocbot.pulp.states_std import major_con_owed
        inv = self.svc.create(ALICE, "Rita", age=30)
        self.svc.set_characteristics(ALICE, inv.id, CHARS)
        fields = as_fields(self.conn, self.svc.finalize(ALICE, inv.id))
        fields.update(attribute_major_wound_check="/Yes", attribute_sanity_temporary_insanity_check="/Yes",
                      attribute_unconsious_check="/Off")
        result = si.import_sheet(self.conn, ALICE, si.read_fields(fields))
        self.assertIn("Major Wound", result.marks_note)
        iid = self.svc.finalize(ALICE, result.investigator.id, confirm_unspent=True).id
        camp = CampaignService(self.conn)
        cid = camp.create(100, "Lamp", channel_id=1, guild_id=9).id
        camp.invite(100, cid, ALICE)
        camp.join(ALICE, cid, iid)
        self.assertCountEqual([m.state_key or m.bot_key for m in camp.conditions(cid, iid)], ["major_wound", "temporary"])
        self.assertIsNone(major_con_owed(self.conn, cid, iid))
        self.assertFalse(carried.held(self.conn, iid))

    def test_an_imported_draft_finishes_only_with_its_warnings_confirmed_and_keeps_them_for_the_keeper(self):
        inv = self.pulp_hero()
        fields = as_fields(self.conn, inv)
        fields["attribute_hit_point_max"] = "99"         # a derived value printed otherwise: a warning, not imported
        new = si.import_sheet(self.conn, ALICE, si.read_fields(fields)).investigator
        warnings = si.finish_warnings(self.conn, new)
        self.assertIn("b16i_w_derived", [m.code for m, _ in warnings])
        with self.assertRaises(si.ImportWarnings):
            self.svc.finalize(ALICE, new.id)
        done = self.svc.finalize(ALICE, new.id, confirm_unspent=True, expect_unspent=(len(warnings),))
        self.assertEqual(done.status, "ready")
        self.assertIn("b16i_w_derived", done.creation_notes)
        self.assertEqual(sorted(ticked(self.conn, done.id)), ["language_foreign__french", "library_use"])
        # current HP typed on a sheet whose CON was not imported is kept once CON is corrected
        bad = si.import_sheet(self.conn, ALICE, si.read_fields(
            {**fields, "characteristic_con": "500", "attribute_hit_point_current": "2"})).investigator
        self.svc.set_characteristics(ALICE, bad.id, {"CON": 55})
        n = len(si.finish_warnings(self.conn, self.svc.get(ALICE, bad.id)))
        self.assertEqual(self.svc.finalize(ALICE, bad.id, confirm_unspent=True, expect_unspent=(n,)).hp, 2)
        con_zero = si.import_sheet(self.conn, ALICE, si.read_fields({**fields, "characteristic_con": "0"})).investigator
        with self.assertRaises(Exception) as stop:       # CON 0 stops every draft's Finish, confirmed or not
            self.svc.finalize(ALICE, con_zero.id, confirm_unspent=True)
        self.assertNotIsInstance(stop.exception, si.ImportWarnings)

    def test_confirming_import_warnings_cannot_bypass_a_mystics_required_talent(self):
        from engine.errors import InvalidState
        fields = as_fields(self.conn, self.pulp_hero())
        fields.update(investigator_archetype="Mystic", investigator_occupation="Author",
                      investigator_talents="Keen Vision\nEndurance")
        draft = si.import_sheet(self.conn, ALICE, si.read_fields(fields)).investigator
        with self.assertRaisesRegex(InvalidState, "Psychic Power"):
            self.svc.finalize(ALICE, draft.id, confirm_unspent=True)
        PulpService(self.conn).set_creation_talents(ALICE, draft.id, ["keen_vision", "psychic_power"])
        self.assertEqual(self.svc.finalize(ALICE, draft.id, confirm_unspent=True).status, "ready")

    def test_cold_blooded_cannot_skip_hardened_on_basic_or_imported_sheets(self):
        from engine.errors import InvalidState
        i = self.svc.create(ALICE, "Cal", "pulp", age=30).id
        pulp = PulpService(self.conn)
        pulp.set_archetype(ALICE, i, "cold_blooded")
        self.svc.set_characteristics(ALICE, i, CHARS)
        pulp.set_creation_talents(ALICE, i, ["keen_vision", "endurance"])
        fields = as_fields(self.conn, self.svc.get(ALICE, i))
        fields.update(investigator_occupation="Author", investigator_talents="")
        draft = si.import_sheet(self.conn, ALICE, si.read_fields(fields)).investigator
        for iid in (i, draft.id):
            with self.assertRaisesRegex(InvalidState, "Hardened"):
                self.svc.finalize(ALICE, iid, confirm_unspent=True)
        self.assertEqual(self.svc.finalize(ALICE, i, talents_allowed=0).status, "ready")

    def test_an_imported_occupation_and_quick_fire_hero_review_and_finish(self):
        """A standard sheet with a catalogue occupation and a Pulp quick-fire hero's sheet each open the
        editor, Review and Finish; the hero is told once its values were not checked, never that it overspent or
        lacks its +20s; a ticked skill the bot does not hold says it was ticked, and the tick is set at Finish
        once the player has added a skill of that name."""
        from cocbot import specializations as specs
        from cocbot.occupations.rules import occupation_skills, pick_positions
        from cocbot.occupations.service import CreationService
        from cocbot.occupations.choices import load_picks
        cs = CreationService(self.conn)
        q = self.svc.create(ALICE, "Quin", ruleset="pulp", age=30)
        PulpService(self.conn).set_archetype(ALICE, q.id, "adventurer", "DEX")
        self.svc.set_characteristics(ALICE, q.id, {"STR": 80, "CON": 70, "SIZ": 60, "DEX": 90, "APP": 60, "INT": 50,
                                                   "POW": 50, "EDU": 40, "LUCK": 50})
        PulpService(self.conn).set_creation_talents(ALICE, q.id, ["keen_vision", "lucky"])
        cs.set_occupation(ALICE, q.id, "pulp_athlete")
        for slot, p in pick_positions(cs.occupation_of(self.svc.get(ALICE, q.id))):
            opts = cs.pick_options(self.svc.get(ALICE, q.id), slot, p)
            cs.set_pick(ALICE, q.id, slot, p, next(o for o in opts if not specs.is_family(o)))
        eight = [k for k in occupation_skills(cs.occupation_of(self.svc.get(ALICE, q.id)), load_picks(self.conn, q.id))
                 if k != "credit_rating"]
        cs.set_quick_skills(ALICE, q.id, dict(zip(eight, (80, 70, 70, 60, 60, 50, 50, 50)), credit_rating=40))
        cs.allocate_batch(ALICE, q.id, {k: (None, 20) for k in ("dodge", "stealth", "listen", "psychology", "law")})
        hero = self.svc.finalize(ALICE, q.id, confirm_unspent=True)
        s = self.svc.create(ALICE, "Sam", age=30)
        self.svc.set_characteristics(ALICE, s.id, CHARS)
        fields = as_fields(self.conn, self.svc.finalize(ALICE, s.id))
        fields.update({"investigator_occupation": "Accountant", "skill_custom_1_name": "Fine Coding",
                       "skill_custom_1": "43", "skill_custom_1_check": "/Yes"})
        for f in (as_fields(self.conn, hero), fields):
            new = si.import_sheet(self.conn, ALICE, si.read_fields(f)).investigator
            self.assertIsNotNone(new.occupation_id)
            if new.is_pulp:
                PulpService(self.conn).set_archetype(ALICE, new.id, "adventurer", "DEX")
            else:
                key = specs.ensure(self.conn, specs.CUSTOM, "Fine Coding", 1)
                cs.allocate_batch(ALICE, new.id, {key: (None, 42)})
            new = self.svc.get(ALICE, new.id)
            self.assertIsNotNone(si.sheet_field(self.conn, new, "en"))
            found = [m.code for m, _ in si.finish_warnings(self.conn, new)]
            done = self.svc.finalize(ALICE, new.id, confirm_unspent=True, expect_unspent=(len(found),))
            self.assertEqual(done.status, "ready")
            if new.is_pulp:
                self.assertIn("fx15x_w_quick_unchecked", found)
                self.assertFalse([c for c in found if "budget" in c or c.startswith("b15c")])
                self.assertNotIn("b15c_warn_others", done.creation_notes)
            else:
                self.assertIn("fx15x_n_skill_ticked", found)
                self.assertEqual(sorted(ticked(self.conn, done.id)), [key])

    def test_a_pulp_hero_keeps_the_standard_occultist_or_gets_a_warning_without_the_key(self):
        from cocbot.occupations import catalogue
        from cocbot.occupations.service import CreationService
        hero = self.svc.create(ALICE, "Olive", ruleset="pulp")
        standard = catalogue.find(self.conn, ALICE, "Occultist")
        hero = CreationService(self.conn).set_occupation(ALICE, hero.id, standard.id)
        fields = as_fields(self.conn, hero)
        result = si.import_sheet(self.conn, ALICE, si.read_fields(fields))
        self.assertEqual(result.investigator.occupation_id, standard.id)
        fields.pop(sp.OCCUPATION_META)
        hand = si.import_sheet(self.conn, ALICE, si.read_fields(fields)).investigator
        self.assertEqual(catalogue.get(self.conn, hand.occupation_id).credit_max, 80)
        self.assertIn("fx17a3_lists", [m.code for m, _ in si.stored_notes(hand)])

    def test_nonbelief_survives_finish_and_a_hand_sheet_explains_the_default(self):
        from dataclasses import replace
        draft = self.svc.create(ALICE, "Ada", "coc7e", age=30)
        self.svc.set_characteristics(ALICE, draft.id, CHARS)
        fields = as_fields(self.conn, replace(self.svc.finalize(ALICE, draft.id), believer=False))
        new = si.import_sheet(self.conn, ALICE, si.read_fields(fields)).investigator
        self.assertFalse(self.svc.finalize(ALICE, new.id, confirm_unspent=True).believer)
        fields.pop(sp.BELIEF_META)
        hand = si.import_sheet(self.conn, ALICE, si.read_fields(fields))
        self.assertIn("fx17y_assumed", [m.code for m in hand.notes])

    def test_the_pdf_layer_reads_text_and_check_box_values_and_refuses_what_is_not_a_sheet(self):
        fields = {name: "" for name in import_fields.SIGNATURE["standard"] + import_fields.COMMON}
        fields.update({"investigator_name": "Rita", "skill_spot_hidden": "45", "skill_spot_hidden_check": "/Yes"})
        read = si.read_fields(si.fields_from_pdf(_pdf(fields)))
        self.assertEqual((read.kind, read.name), ("standard", "Rita"))
        self.assertEqual([(l.value, l.ticked) for l in read.lines if l.part == "spot_hidden"], [(45, True)])
        fields["skill_spot_hidden"] = "x" * 70             # an unreadable value is quoted in the note cut, with a mark
        self.assertEqual(si.read_fields(fields).unreadable, [("spot hidden", "x" * 59 + "…")])
        for data in (b"not a pdf", _pdf({"some_other_form": "x"})):
            with self.assertRaises(si.ImportRefused):
                si.read_fields(si.fields_from_pdf(data))

    @unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
    def test_pdf_notes_give_the_armour_that_has_no_box(self):
        from apps.discord_bot.sheet.sheet_pdf_command import notes
        inv = self.svc.create(ALICE, "Bea", ruleset="coc7e")
        sheet_edit.SheetRestService(self.conn).set_armour(ALICE, inv.id, 4)
        text = "\n".join(notes(self.conn, sp.sheet_values(self.conn, inv), None, "both"))
        self.assertIn("armour", text)
        self.assertIn("护甲值（4 点）", text)

    def test_fast_load_keeps_a_custom_firearms_choice_on_import(self):
        inv = self.pulp_hero()
        self.svc.set_skill(ALICE, inv.id, "Firearms (Flare Gun)", 50, base=10)
        pulp = PulpService(self.conn)
        pulp.add_talent(ALICE, inv.id, "fast_load", "pulp", "award")
        hero, *_ = pulp.set_talent_choice(ALICE, inv.id, "fast_load", "firearms__flare_gun")
        draft = si.import_sheet(self.conn, ALICE, si.read_fields(as_fields(self.conn, hero))).investigator
        self.assertEqual(next(t.note for t in draft.talents if t == "fast_load"), "firearms__flare_gun")

    def test_specializations_a_choice_with_a_comma_and_an_unnamed_weapon_row_come_back_or_are_said(self):
        """The export's own specialization lines come back as themselves (not as the bare skill), a talent
        choice holding a comma stays whole (said), and a filled weapons row with no name is said, naming the row."""
        inv = self.pulp_hero()
        for skill, value in (("Science (Psychology)", 69), ("Psychology", 32), ("Art/Craft (Disguise)", 70),
                             ("Language (Greek)", 1), ("Sword", 20)):
            self.svc.set_skill(ALICE, inv.id, skill, value)
        pulp = PulpService(self.conn)
        pulp.add_talent(ALICE, inv.id, "gadget", "pulp", "award")
        pulp.set_talent_choice(ALICE, inv.id, "gadget", "Jet Pack, Lucky")
        inv = self.svc.get(ALICE, inv.id)
        fields = as_fields(self.conn, inv)
        fields.update(weapon_2="78", weapon_2_damage="2D8")
        result = si.import_sheet(self.conn, ALICE, si.read_fields(fields))
        new = result.investigator
        self.assertEqual(dict(new.skills), dict(inv.skills))
        self.assertEqual((new.talents, sp.sheet_values(self.conn, new).text["investigator_talents"]),
                         (inv.talents, sp.sheet_values(self.conn, inv).text["investigator_talents"]))
        codes = [m.code for m in result.notes]
        self.assertIn("b16p2_n_talent_choice", codes)
        self.assertIn(("b16p2_n_weapon_unnamed", 2), [(m.code, m.params.get("row")) for m in result.notes])


def _pdf(fields):
    """A minimal PDF whose form holds these fields (a value starting with "/" is a check box's state)."""
    objs = [None, None, None]
    for name, value in fields.items():
        kind, v = ("/Btn", value) if value.startswith("/") else ("/Tx", "(" + value + ")")
        objs.append(f"<< /FT {kind} /T ({name}) /V {v} /Type /Annot /Subtype /Widget /Rect [0 0 9 9] /P 3 0 R >>")
    refs = " ".join(f"{i} 0 R" for i in range(4, len(objs) + 1))
    objs[0] = f"<< /Type /Catalog /Pages 2 0 R /AcroForm << /Fields [{refs}] >> >>"
    objs[1] = "<< /Type /Pages /Kids [3 0 R] /Count 1 >>"
    objs[2] = f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 99 99] /Annots [{refs}] >>"
    out, offsets = b"%PDF-1.7\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    start = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    return out + f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode()


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
def test_the_import_reply_counts_the_notes_it_could_not_show():
    from apps.discord_bot.sheet.sheet_import_command import report_text
    notes = [f"- note {n} " + "Z" * 150 for n in range(16)]
    text = report_text(["Imported."], notes, lambda n: f"{n} more in Review", "Open Review.")
    shown = [line for line in text.split("\n") if line.startswith("- note")]
    assert len(text) <= 2000 and text.endswith(f"\n{16 - len(shown)} more in Review\nOpen Review.")
    assert all(line in notes for line in shown)                     # whole notes only
