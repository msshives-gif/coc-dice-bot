"""The skills panel of the creation screens (cocbot.ui.skills_panel; Skill points and Review steps in
apps/discord_bot/creation/points_views.py and apps/discord_bot/creation/review_views.py): one alphabetical list of skills, as on a paper sheet.

Expected lines are written out by hand from the layout the owner chose: a mark (`»` occupation skill
on the current form, `•` other occupation skill), the name in 18 columns, the present value in 4, then
for a skill holding points its base and the points added (o occupation, i interest, a archetype), and
the occupation's Credit Rating range on that row (in the name column, to keep the row narrow).
Discord's limits are the API's published ones. The point forms' labels and modes are tested here too.
"""
import asyncio
import unittest

from cocbot.db.repo_skill_defs import skill_names
from tests.fakes import HAVE_DISCORD, fake_interaction, visible_reply
from tests.test_pulp_discord_creation import check_embed_limits, check_view_limits

ALICE, BOB = 111111111111111111, 222222222222222222
GUILD = 900000000000000001
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 80, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}
NAMES = {"archaeology": "Archaeology", "spot_hidden": "Spot Hidden", "credit_rating": "Credit Rating",
         "climb": "Climb", "dodge": "Dodge", "appraise": "Appraise", "accounting": "Accounting",
         "operate_heavy_machinery": "Operate Heavy Machinery", "zoology": "Zoology"}


def row(key, base, occ=0, interest=0, is_occ=False, arch=0):
    from cocbot.occupations.rules import SkillRow
    return SkillRow(key, base, occ, interest, is_occ, arch)


class PanelTextTests(unittest.TestCase):
    def rows(self):
        return [row("archaeology", 1, 50, 0, True), row("spot_hidden", 25, 30, 10, True),
                row("credit_rating", 0, 25, 0, True), row("appraise", 5, 0, 0, True),
                row("climb", 20, 0, 0, False, 30), row("dodge", 40, 0, 20), row("accounting", 5)]

    def test_rows_listed_alphabetically_with_untouched_skills_only_when_full(self):
        from cocbot.ui import skills_panel as sp
        bases = {"accounting": 5, "zoology": 1, "archaeology": 1, "operate_heavy_machinery": 1, "dodge": None}
        offered = ["zoology", "accounting", "archaeology", "operate_heavy_machinery", "dodge"]
        compact, unknown = sp.panel_rows(self.rows(), bases, offered, NAMES)
        # "accounting" is in the check with no points and is not an occupation skill: left out
        self.assertEqual([r.key for r in compact],
                         ["appraise", "archaeology", "climb", "credit_rating", "dodge", "spot_hidden"])
        self.assertEqual(unknown, ["dodge"])     # no base for it in this fixture
        full, unknown = sp.panel_rows(self.rows(), bases, offered, NAMES, full=True, current={"zoology": 10})
        self.assertEqual([r.key for r in full], ["accounting", "appraise", "archaeology", "climb", "credit_rating",
                                                 "dodge", "operate_heavy_machinery", "spot_hidden", "zoology"])
        # untouched skills: the stored value when there is one (a talent's gift), else the base
        self.assertEqual([(r.key, r.total) for r in full if r.key in ("accounting", "zoology")],
                         [("accounting", 5), ("zoology", 10)])
        self.assertEqual(unknown, ["dodge"])     # its base cannot be worked out, points or not
        self.assertEqual(sp.panel_lines([r for r in full if r.key == "dodge"], NAMES, "en", unknown=unknown),
                         ["  Dodge                ?  ?+20i"])

    def test_a_base_that_cannot_be_worked_out_is_listed_with_a_question_mark(self):
        from cocbot.ui import skills_panel as sp
        rows, unknown = sp.panel_rows([], {"dodge": None, "accounting": 5}, ["dodge", "accounting"], NAMES, full=True)
        self.assertEqual(unknown, ["dodge"])
        self.assertEqual(sp.panel_lines(rows, NAMES, "en", unknown=unknown),
                         ["  Accounting           5", "  Dodge                ?"])
        self.assertEqual(sp.panel_lines(rows, {"dodge": "闪避", "accounting": "会计"}, "zh", unknown=unknown)[1],
                         "▫ **闪避** ?")

    def test_english_lines_by_hand(self):
        from cocbot.ui import skills_panel as sp
        rows, _ = sp.panel_rows(self.rows() + [row("operate_heavy_machinery", 1)], {}, [], NAMES)
        rows.append(row("operate_heavy_machinery", 1, 0, 5))
        lines = sp.panel_lines(rows, NAMES, "en", True, form_keys=("appraise", "archaeology"), credit=(10, 40))
        self.assertEqual(lines, [
            "» Appraise             5",
            "» Archaeology         51  1+50o",
            "  Climb               50  20+30a",
            "• Credit (10-40)      25  0+25o",
            "  Dodge               60  40+20i",
            "• Spot Hidden         65  25+30o+10i",
            "  Operate Heavy…       6  1+5i",           # a name too long for the column: cut at a word
        ])
        self.assertEqual(sp.HEADER, "  SKILL              NOW")
        # no occupation known: the plain name
        self.assertEqual(sp.panel_lines([row("credit_rating", 0, 25, 0, True)], NAMES, "en"),
                         ["• Credit Rating       25  0+25o"])
        # standard 7e: no archetype column even if a row carried such points
        self.assertEqual(sp.panel_lines([row("climb", 20, 0, 10, False, 30)], NAMES, "en", False),
                         ["  Climb               60  20+10i"])
        # Two specializations whose cut names would read the same stay apart, in both English tables.
        from cocbot.ui.creation_text import rows_table
        two = {"science__forensic_chemistry": "Science (Forensic Chemistry)",
               "science__forensic_biology": "Science (Forensic Biology)"}
        both = [row(key, 1, 0, 30) for key in two]
        names = [line[2:20] for line in sp.panel_lines(both, two, "en")]
        self.assertEqual(len(set(names)), 2, names)
        table = rows_table(both, two, "en").split("\n")[2:4]
        self.assertEqual(len({line[:20] for line in table}), 2, table)


    def test_other_languages_use_a_list(self):
        from cocbot.ui import skills_panel as sp
        zh = sp.panel_lines([row("spot_hidden", 25, 30, 10, True), row("dodge", 40)],
                            {"spot_hidden": "侦查", "dodge": "闪避"}, "zh", True, form_keys=("spot_hidden",))
        self.assertEqual(zh, ["▶ **侦查** 65 = 25 + 职30 + 兴10", "▫ **闪避** 40"])
        both = sp.panel_lines([row("climb", 20, 0, 0, False, 30), row("credit_rating", 0, 25, 0, True)],
                              {"climb": "Climb · 攀爬", "credit_rating": "Credit Rating · 信誉"}, "both", True,
                              credit=(10, 40))
        self.assertEqual(both, ["▫ **Climb · 攀爬** 50 = 20 + Arc30",
                                "■ **Credit Rating · 信誉** 25 = 0 + Occ25 (10-40)"])
        self.assertEqual(len(set(sp.marks("zh"))), 3)
        self.assertEqual(sp.marks("en"), ("»", "•", " "))


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class PanelScreenTests(unittest.TestCase):
    def setUp(self):
        from engine.storage.connection import get_conn
        from cocbot.occupations import catalogue
        from cocbot.occupations.service import CreationService
        from cocbot.pulp.service import PulpService
        from tests.helpers import prepared_db
        self.db, _ = self.enterContext(prepared_db(in_memory=True))
        with get_conn(self.db) as conn:
            svc = CreationService(conn)
            hero = svc.investigators.create(ALICE, "Ada Lark", "pulp")
            PulpService(conn).set_archetype(ALICE, hero.id, "adventurer", "DEX")
            svc.investigators.set_characteristics(ALICE, hero.id, FULL)
            occ = catalogue.find(conn, str(ALICE), "pulp_archaeologist", ruleset="pulp")
            svc.set_occupation(ALICE, hero.id, str(occ.id))
            svc.set_slot_picks(ALICE, hero.id, 7, ["navigate"])
            from cocbot.specializations import ensure       # the occupation's Language is named
            with conn:
                svc.set_slot_picks(ALICE, hero.id, 3, [ensure(conn, "language_foreign", "Latin")])
            svc.allocate_batch(ALICE, hero.id, {"archaeology": (50, None), "spot_hidden": (30, 10),
                                                "credit_rating": (25, None), "dodge": (None, 20),
                                                "climb": (None, 10)})
            svc.allocate_archetype(ALICE, hero.id, {"climb": 30, "jump": 20})
            self.hero = hero.id
            plain = svc.investigators.create(BOB, "Bram", "coc7e")
            svc.investigators.set_characteristics(BOB, plain.id, FULL)
            svc.set_occupation(BOB, plain.id, "actor_film_actor")
            svc.set_slot_picks(BOB, plain.id, 3, ["charm", "persuade"])
            svc.set_slot_picks(BOB, plain.id, 5, ["dodge", "stealth"])
            self.plain = plain.id
        self.loop = asyncio.new_event_loop()

    def tearDown(self):
        self.loop.close()

    def ctx(self, user=ALICE, lang="en"):
        from apps.discord_bot.posts.panels import Ctx
        return Ctx(self.db, user, GUILD, lang)

    def step(self, inv_id=None, user=ALICE, lang="en", step="allocation", **state):
        from apps.discord_bot.creation.creation_views import render_step

        async def make():
            return render_step(self.ctx(user, lang), inv_id or self.hero, step, **state)
        return self.loop.run_until_complete(make())

    def panel(self, embed):
        return [x for x in embed.description.split("```")[1].strip("\n").split("\n")]

    def test_whole_occupation_and_every_skill_with_points_on_one_list(self):
        """The overview: occupation skills first, each with its base and what each pool gave it, then
        the skills with interest points, then the others holding points; nothing else unless Show all is on."""
        embed, view = self.step()
        lines = embed.description.split("\n\n", 1)[1].split("\n")
        self.assertEqual(lines, [
            "**Occupation skills**",
            "Appraise **5** · base 5",
            "Archaeology **51** · base 1 + 50 occupation",
            "History **5** · base 5",
            "Language (Latin) **1** · base 1",            # named: base 1 as Language (Other)
            "Library Use **20** · base 20",
            "Spot Hidden **65** · base 25 + 30 occupation + 10 interest",
            "Mechanical Repair **10** · base 10",           # the occupation's own order (occupations.json)
            "Navigate **10** · base 10",
            "Credit Rating **25** · base 0 + 25 occupation · range 10–40",     # occupations.json
            "**Skills with interest points**",
            "Climb **60** · base 20 + 10 interest + 30 archetype",
            "Dodge **60** · base 40 + 20 interest",       # DEX 80 / 2
            "**Other skills with points**",
            "Jump **40** · base 20 + 20 archetype",       # archetype points only
        ])
        self.assertTrue(embed.description.startswith("**Occupation** 105 of 300"))
        self.assertEqual([f.name for f in embed.fields], ["How"])
        self.assertNotIn("99", embed.fields[0].value)          # no creation cap for a Pulp hero (docs/PULP.md 1.15)
        self.assertEqual(list(view.box_buttons), ["occupation", "interest", "archetype"])
        seven, _ = self.step(self.plain, BOB)
        self.assertIn("Max 99 per skill", seven.fields[[f.name for f in seven.fields].index("How")].value)
        zh, _ = self.step(lang="zh")
        self.assertIn("考古学 **51** · 基础 1 + 50 职业", zh.description)
        check_embed_limits(self, embed)
        check_view_limits(self, view)


    def test_show_all_lists_every_skill_of_the_ruleset_once_and_is_per_player(self):
        from engine.storage.connection import get_conn
        from cocbot.occupations.choices import all_skill_keys
        embed, view = self.step()
        self.assertEqual(view.all_button.label, "Show all skills")
        it = fake_interaction(ALICE)
        self.loop.run_until_complete(view.all_button.callback(it))
        kind, _, kw = it.response.calls[0]
        self.assertEqual(kind, "edit_message")
        self.assertEqual(kw["view"].all_button.label, "Show fewer skills")
        check_embed_limits(self, kw["embed"])
        text = "\n".join([kw["embed"].description.split("\n\n", 1)[1]]
                         + [f.value for f in kw["embed"].fields if f.name == "Skills (continued)"])
        shown = [x.split(" **")[0] for x in text.split("\n") if " **" in x and not x.startswith("**")]
        with get_conn(self.db) as conn:
            # and the hero's own specialization (Language (Latin)), which general lists leave out
            names, keys = skill_names(conn, "en"), all_skill_keys(conn, "pulp") + ["language_foreign__latin"]
            keys.remove("electronics")      # modern-only, not offered without a modern-game campaign
        self.assertEqual(sorted(shown), sorted(names[k] for k in keys))        # each skill once, nothing else
        self.assertIn("Telekinesis **0** · base 0", text)                    # a Pulp-only skill (docs/PULP.md 1.16)
        self.assertNotIn("more", text.split("\n")[-1])
        # the other player still gets the short list, and no Pulp-only skill
        embed, view = self.step(self.plain, BOB)
        self.assertEqual(view.all_button.label, "Show all skills")
        self.assertNotIn("Accounting", embed.description)
        from apps.discord_bot.creation import point_forms
        point_forms.set_show_all_skills(self.ctx(BOB), True)
        embed, view = self.step(self.plain, BOB)
        self.assertIn("Accounting **5** · base 5", embed.description)
        self.assertNotIn("Telekinesis", embed.description + "".join(f.value for f in embed.fields))
        # toggling back
        it = fake_interaction(ALICE)
        self.loop.run_until_complete(kw["view"].all_button.callback(it))
        self.assertEqual(it.response.calls[0][2]["view"].all_button.label, "Show all skills")

    # --- the point forms: labels and modes -------------------------------------------------------
    def labels(self, modal):
        return {k: (ti.label, ti.default, ti.placeholder) for k, (ti, _) in modal.inputs.items()}

    def submit(self, modal, entries):
        from tests.fakes import set_input
        for key, (ti, _) in modal.inputs.items():
            set_input(ti, entries.get(key, ti.default or ""))
        it = fake_interaction(ALICE)
        self.loop.run_until_complete(modal.on_submit(it))
        return visible_reply(it)[2]

    def points(self):
        from engine.storage.connection import get_conn
        from cocbot.occupations.choices import load_archetype_points, load_points
        with get_conn(self.db) as conn:
            return load_points(conn, self.hero), load_archetype_points(conn, self.hero)

    def test_form_fields_show_the_skill_value_and_that_budgets_points(self):
        """A one-skill form shows the skill's value with every pool's points (Climb: 20 + 10 + 30 archetype);
        a field label's long name gives way, the numbers stay."""
        from apps.discord_bot.creation.point_forms import SkillEditModal, points_field_label
        _, view = self.step()
        self.assertEqual(SkillEditModal(view, "climb", False).title, "Climb 60 (base 20)")     # 20 + 10 + 30 archetype
        long = points_field_label("en", "Operate Heavy Machinery (Experimental)", 100, "occupation", 99)
        self.assertEqual(long, "Operate Heavy… = 100 · occupation 99")
        self.assertLessEqual(len(long), 45)                       # within a form label
        # One form's labels, and one menu's options, keep two different skills apart.
        from cocbot.ui.creation_text import skill_total_labels
        from apps.discord_bot.creation.point_forms import points_field_labels
        pair = ["Science (Forensic Chemistry and Toxicology)", "Science (Forensic Chemistry and Biology)"]
        labels = points_field_labels("en", [(name, 31, 30) for name in pair], "occupation")
        self.assertEqual(len(set(labels)), 2, labels)
        options = skill_total_labels([(name * 2, 31, 1) for name in pair], "en")
        self.assertEqual(len(set(options)), 2, options)


    def test_archetype_form_follows_the_mode(self):
        """Climb holds 30 archetype points. In add mode +10 makes 40 (it used to be read as a new total of
        10); in set mode 10 makes 10."""
        from apps.discord_bot.creation.archetype_points_views import ArchetypePointsModal
        from cocbot.occupations.point_batches import MODE_ADD, MODE_SET
        embed, view = self.step(screen="archetype", mode=MODE_ADD)
        self.assertIn("The forms add or remove points.", embed.description)
        modal = ArchetypePointsModal(view)
        self.assertEqual(modal.title, "Add archetype points (50 left)")
        self.assertEqual(self.labels(modal)["climb"], ("Climb = 60 · archetype 30", None,
                                                       "10 or +10 to add, -5 to remove"))
        kw = self.submit(modal, {"climb": "+10"})
        self.assertIn("Climb: archetype 30 → 40 (skill now 70)", kw["content"])
        self.assertEqual(self.points()[1]["climb"], 40)
        kw = self.submit(ArchetypePointsModal(kw["view"]), {"climb": "-15", "diving": "5"})
        self.assertEqual((self.points()[1]["climb"], self.points()[1]["diving"]), (25, 5))
        kw = self.submit(ArchetypePointsModal(kw["view"]), {"climb": "-50"})          # more than it holds
        self.assertIn("Nothing was saved", kw["content"])
        self.assertEqual(self.points()[1]["climb"], 25)
        # typing what it already holds is still an addition in add mode (30 held here after +5)
        kw = self.submit(ArchetypePointsModal(kw["view"]), {"climb": "+5"})
        kw = self.submit(ArchetypePointsModal(kw["view"]), {"climb": "+30"})
        self.assertEqual(self.points()[1]["climb"], 60)
        # the budget holds in add mode: 60 + 5 + Jump 20 = 85 of 100, so +20 is refused whole
        kw = self.submit(ArchetypePointsModal(kw["view"]), {"climb": "+20"})
        self.assertIn("Nothing was saved", kw["content"])
        self.assertEqual(self.points()[1]["climb"], 60)
        embed, view = self.step(screen="archetype", mode=MODE_SET)
        self.assertIn("The forms set points.", embed.description)
        modal = ArchetypePointsModal(view)
        self.assertEqual(modal.title, "Set archetype points (15 left)")
        self.assertEqual(self.labels(modal)["climb"][:2], ("Climb = 90 · archetype 60", "60"))
        self.submit(modal, {"climb": "10"})
        self.assertEqual(self.points()[1]["climb"], 10)

    def test_a_signed_number_is_refused_while_the_forms_set_points(self):
        """+10 in a form that sets points would silently become a total of 10. Each form says so instead."""
        from apps.discord_bot.creation.allocation_views import InterestPointsModal
        from apps.discord_bot.creation.point_forms import SkillEditModal
        from apps.discord_bot.creation.archetype_points_views import ArchetypePointsModal
        from tests.fakes import set_input
        before = self.points()
        from apps.discord_bot.creation.point_forms import signed_in_set
        signs = [chr(0xFF0B) + "10", chr(0xFF0D) + "5", chr(0x2212) + "5", " +10", "-0"]     # full-width and minus too
        self.assertTrue(all(signed_in_set(s, "set") for s in signs))
        self.assertFalse(any(signed_in_set(s, "set") for s in ("", "0", " 10 ", "1 0")))
        self.assertFalse(signed_in_set("+10", "add"))
        _, arch = self.step(screen="archetype")
        kw = self.submit(ArchetypePointsModal(arch), {"climb": "-5"})
        self.assertIn("has a + or - sign", kw["content"])
        _, view = self.step()
        edit = SkillEditModal(view, "spot_hidden", True)
        set_input(edit.occ_input, "+5")
        set_input(edit.int_input, "10")
        it = fake_interaction(ALICE)
        self.loop.run_until_complete(edit.on_submit(it))
        self.assertIn("has a + or - sign", visible_reply(it)[2]["content"])
        _, picker = self.step(picking=True)
        one = InterestPointsModal(picker, "archaeology")
        set_input(one.points_input, "+6")
        it = fake_interaction(ALICE)
        self.loop.run_until_complete(one.on_submit(it))
        self.assertIn("has a + or - sign", visible_reply(it)[2]["content"])
        self.assertEqual(self.points(), before)                                        # nothing changed anywhere


    def test_review_lists_more_than_fifteen_skills(self):
        """The old Review table stopped at 15 rows. 9 occupation skills, Climb, Dodge, Jump and 8 more
        interest skills make 20."""
        from engine.storage.connection import get_conn
        from cocbot.occupations.service import CreationService
        extra = ["accounting", "anthropology", "charm", "listen", "occult", "persuade", "psychology", "stealth"]
        with get_conn(self.db) as conn:
            CreationService(conn).allocate_batch(ALICE, self.hero, {k: (None, 5) for k in extra})
        embed, view = self.step(step="review")
        fields = [f for f in embed.fields if f.name.startswith("Skills")]
        self.assertIn("o occupation", fields[0].name)
        text = "\n".join(f.value for f in fields)
        rows = [x for x in text.split("\n") if x and x != "```" and not x.startswith("  SKILL")]
        self.assertEqual(len(rows), 20)
        for name in ("Accounting", "Stealth", "Spot Hidden", "Jump", "Credit (10-40)"):
            self.assertTrue(any(x[2:].startswith(name) for x in rows), name)
        self.assertFalse(any(x.startswith("»") for x in rows))     # no form on the Review step
        self.assertNotIn("more skills not shown", text)
        check_embed_limits(self, embed)
        check_view_limits(self, view)


if __name__ == "__main__":
    unittest.main()
