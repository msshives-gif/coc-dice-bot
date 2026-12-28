"""The occupation list and the Pulp talent tables on the shared list pieces (engine/discord/picker.py::listing,
engine/discord/tick_menu.py::menu). Mocked interactions against a real temporary database, with the helpers of
tests.test_pulp_discord_creation."""
import re
import unittest
import unittest.mock

from tests.fakes import HAVE_DISCORD, fake_interaction, set_input, visible_reply
from tests import test_pulp_discord_creation as base     # the module, so its tests are not collected here too
from tests.test_pulp_discord_creation import ALICE, FULL, check_embed_limits, check_view_limits


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class OccupationListTests(unittest.TestCase):
    setUp, tearDown, arun, build, ctx, svc, click, step, inv, pulp_hero = (
        base.PulpDiscordTests.setUp, base.PulpDiscordTests.tearDown, base.PulpDiscordTests.arun,
        base.PulpDiscordTests.build, base.PulpDiscordTests.ctx, base.PulpDiscordTests.svc, base.PulpDiscordTests.click,
        base.PulpDiscordTests.step, base.PulpDiscordTests.inv, base.PulpDiscordTests.pulp_hero)

    def seven(self, title="", name="Alma"):
        from cocbot.characters.service import InvestigatorService
        with self.svc() as conn:
            svc = InvestigatorService(conn)
            inv = svc.create(ALICE, name, "coc7e")
            svc.set_characteristics(ALICE, inv.id, FULL)
            if title:
                svc.update_bio(ALICE, inv.id, occupation=title)
        return inv.id

    def pick(self, view, option):
        menu = view.sel
        menu._values = [menu.options[option].value]
        return self.click(menu.callback)[2]

    def test_outside_space_a_redraw_keeps_every_row_and_trims_the_lines_around_them(self):
        """A list drawn into one message (no space given): a page turn reuses the first draw's row budget while
        the closing text grows; every row of the page stays listed, as before the occupation list's fallback."""
        from engine.discord import picker, pick_listing, sheets
        from engine.table import contracts
        picks = contracts.Picks(tuple(contracts.Entry(str(n), f"Row {n:02} " + "a" * 60, "b" * 10) for n in range(40)))

        async def move(interaction, there):
            return None

        def draw(spot, after=()):
            async def make():
                view = sheets.Controls(contracts.Viewing(str(ALICE), 1, "en", channel=1))
                return pick_listing.listing(view, picks, spot, "en", title="Items", move=move, search=None, after=after), view
            (lines, drawn), view = self.arun(make())
            return "\n".join(line for line in lines if line), drawn, view

        _, spot, _ = draw(picker.Spot())
        text, _, view = draw(spot._replace(page=1), after=("This list is nearly full. " * 40,))
        self.assertLessEqual(len(text), 2000)
        shown = [o.value[2:] for o in view.children[0].options]
        self.assertTrue(shown)
        for key in shown:
            self.assertIn(f"Row {int(key):02} ", text)
        self.assertNotIn("\n…\n", text)

    def test_every_list_page_is_one_shared_listing_with_the_step_arrows(self):
        """Every range and suggestion list, and a long search, in each language: one menu, every entry in the
        message, never the shared arrows inside the step's own page."""
        for iid, suggested in ((self.seven(), ()), (self.pulp_hero(archetype="beefcake", core="STR"), ("suggested",))):
            for lang in ("en", "zh", "both"):
                _, view = self.step(iid, "occupation", lang)
                states = [dict(way="browse", browse=o.value[2:]) for o in view.browse_select.options]
                states += [dict(way="search", query="a", page=p) for p in range(6)]
                states += [dict(way=way) for way in suggested]
                for state in states:
                    with self.subTest(iid=iid, lang=lang, **state):
                        embed, shown = self.step(iid, "occupation", lang, **state)
                        check_view_limits(self, shown)
                        check_embed_limits(self, embed)
                        captions = {getattr(i, "label", None) for i in shown.children}
                        self.assertFalse({"Previous", "Next", "上一页", "下一页"} & captions)
                        self.assertIn(f"**{shown.sel.placeholder}**", embed.description)
                        for o in shown.sel.options:
                            self.assertIn(f"{o.label} · {o.description}", embed.description)
                        self.assertEqual({"◀", "▶"} <= captions, bool(re.search(r"\d+/\d+", shown.sel.placeholder)))
        _, view = self.step(self.seven(name="Bea"), "occupation", way="search", query="a")
        self.assertIn("(page 1/", view.sel.placeholder)
        forward = next(i for i in view.children if getattr(i, "label", None) == "▶")
        moved = self.click(forward.callback)[2]
        self.assertIn("(page 2/", moved["view"].sel.placeholder)
        card = self.pick(moved["view"], 0)["view"]
        self.assertEqual(card.occupation_id, int(moved["view"].sel.options[0].value[2:]))

    def test_single_hit_held_title_custom_back_and_changed_terms(self):
        from apps.discord_bot.creation.occupation_views import HomebrewModal, OccupationCardView
        from cocbot.occupations.service import CreationService
        iid = self.seven(title="Night clerk")
        _, view = self.step(iid, "occupation")
        it = fake_interaction(ALICE)
        self.arun(view.search(it, "Accountant"))           # one match: its card straight away
        card = visible_reply(it)[2]["view"]
        self.assertIsInstance(card, OccupationCardView)
        taken = self.click(card.take)[2]
        self.assertIn("Night clerk", taken["content"])      # the typed title stays, and the reply says so
        self.assertEqual(self.inv(iid).occupation, "Night clerk")
        # a custom occupation's card goes Back to the list it was opened from
        _, view = self.step(iid, "occupation", way="search", query="doctor")
        modal = self.build(lambda: HomebrewModal(view))
        for field, value in ((modal.name_input, "Lamplighter"), (modal.credit_input, "5-20"),
                             (modal.formula_input, "EDU*4")):
            set_input(field, value)
        it = fake_interaction(ALICE)
        self.arun(modal.on_submit(it))
        pending = visible_reply(it)[2]["view"]
        self.assertEqual(pending.pending[1], "Lamplighter")
        back = self.click(pending.back_button.callback)[2]["view"]
        self.assertEqual((back.way, back.query), ("search", "doctor"))
        self.assertIn("Doctor", " ".join(o.label for o in back.sel.options))
        # spending after the card was drawn: its Take writes nothing, and the card comes back with what it returns
        card = self.pick(back, 0)["view"]
        with self.svc() as conn:
            CreationService(conn).allocate(ALICE, iid, "credit_rating", occupation_points=20)
        before = self.inv(iid)
        again = self.click(card.take)[2]
        self.assertEqual(self.inv(iid).occupation_id, before.occupation_id)
        self.assertIn("20", again["view"].take_button.label)

    def test_custom_occupations_past_25_ranges_page_the_ranges_and_reach_every_occupation_once(self):
        """Real data past one menu of letter ranges: 21 two-letter groups of 13 custom occupations cannot merge, so
        7th edition has more than 25 ranges; Page ▶ opens the next page's first range and every id shows once."""
        from cocbot.occupations import catalogue
        from engine.storage.one_tx import one_tx
        iid = self.seven(name="Rae")
        formula = catalogue.parse_formula_choice("EDU*4")
        with self.svc() as conn, one_tx(conn):
            for second in "abcdefghijklmnopqrstu":
                for n in range(13):
                    catalogue.create_homebrew(conn, ALICE, f"Q{second} crew {n:02}", 10, 90, formula, commit=False)
            everyone = sorted(str(o.id) for o in catalogue.search(conn, ALICE, "", 1000, ruleset="coc7e"))
        def choose(view, option):        # the option selected in the range menu, through its callback
            menu = view.browse_select
            return self.click(lambda it: (setattr(menu, "_values", [option.value]), menu.callback(it))[1])[2]["view"]

        def entries(view):
            return [o.value[2:] for o in view.sel.options]
        _, view = self.step(iid, "occupation")
        first = view.browse_select.options
        self.assertEqual((len(first), first[-1].label), (24, "Page ▶"))
        shown, ranges = [], 0
        for option in first[:-1]:
            chosen = choose(view, option)
            self.assertEqual([o.label for o in chosen.browse_select.options if o.default], [option.label])
            shown += entries(chosen)
            ranges += 1
        later = choose(view, first[-1])         # Page ▶: the next page, its first range chosen and counted once
        second = later.browse_select.options
        self.assertEqual(([o.label for o in second if o.default], second[-1].label), ([second[0].label], "◀ Page"))
        shown += entries(later)
        ranges += 1
        for option in second[1:-1]:
            chosen = choose(later, option)
            self.assertEqual([o.label for o in chosen.browse_select.options if o.default], [option.label])
            shown += entries(chosen)
            ranges += 1
        back = choose(later, second[-1]).browse_select.options     # ◀ Page: the first page, its first range
        self.assertEqual(([o.label for o in back if o.default], back[-1].label), ([first[0].label], "Page ▶"))
        self.assertGreater(ranges, 25)
        self.assertEqual(sorted(shown), everyone)

    def test_long_custom_names_keep_the_heading_closing_line_and_the_held_lines(self):
        from cocbot.occupations import catalogue
        from cocbot.occupations.service import CreationService
        from engine.text.i18n import render
        iid = self.pulp_hero(archetype="beefcake", core="STR")
        with self.svc() as conn:
            for n in range(30):     # 64-character names, 15 of them "Odd"
                name = f"Qz Archivist {'Odd' if n % 2 else 'Even'} {n:02} "
                catalogue.create_homebrew(conn, ALICE, (name + "x" * 64)[:64], 10, 90,
                                          catalogue.parse_formula_choice("APP/CON/DEX/POW/STR"))
            CreationService(conn).set_occupation(ALICE, iid, "pulp_elected_official")
        for query, count in (("Qz Archivist Odd", 15), ("Qz Archivist", 30)):
            for lang in ("en", "zh", "both"):
                with self.subTest(query=query, lang=lang):
                    embed, view = self.step(iid, "occupation", lang, way="search", query=query)
                    check_embed_limits(self, embed)
                    text = embed.description
                    self.assertEqual(len(view.sel.options), min(count, 25))
                    for line in (f"**{view.sel.placeholder}**", render("browse_choose", lang),
                                 render("ou_keep_hint", lang)):
                        self.assertIn(line, text)
                    self.assertIn("Elected Official", text)          # the held occupation and its balance
                    rows = [o.label for o in view.sel.options if f"{o.label} · {o.description}" in text]
                    if len(rows) < len(view.sel.options):            # rows left to the menu are marked
                        self.assertIn("\n…\n", text)



@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class TalentTableTests(unittest.TestCase):
    setUp, tearDown, arun, build, ctx, svc, click, step, inv, pulp_hero = base.PulpDiscordTests.setUp, \
        base.PulpDiscordTests.tearDown, base.PulpDiscordTests.arun, base.PulpDiscordTests.build, \
        base.PulpDiscordTests.ctx, base.PulpDiscordTests.svc, base.PulpDiscordTests.click, base.PulpDiscordTests.step, \
        base.PulpDiscordTests.inv, base.PulpDiscordTests.pulp_hero

    def tick(self, view, table, keys):
        """A press on the table's shared menu, as Discord sends it."""
        from types import SimpleNamespace
        from tests.fakes import as_discord
        menu = view.table_selects[table]
        menu._values = [f"e:{k}" for k in keys]
        it = fake_interaction(ALICE)
        it.client = SimpleNamespace(db_path=self.db)
        self.arun(as_discord(menu.callback, it))
        return visible_reply(it)

    def held(self, iid):
        from cocbot.pulp.hero_creation import creation_talents
        with self.svc() as conn:
            return creation_talents(conn, iid)

    KEEPER = 333333333333333333

    def campaign_hero(self, number, talents, name="Ada"):
        """A Pulp draft made for a campaign whose number of talents is `number`, holding `talents`."""
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        with self.svc() as conn:
            cid = CampaignService(conn).create(self.KEEPER, name + " campaign").id
            CampaignService(conn).set_rules(self.KEEPER, cid, ruleset="pulp", pulp_talents=max(number, len(talents)))
            inv = InvestigatorService(conn).create(ALICE, name, "pulp", creation_campaign_id=cid)
            PulpService(conn).set_archetype(ALICE, inv.id, "beefcake", "STR")
            InvestigatorService(conn).set_characteristics(ALICE, inv.id, FULL)
            PulpService(conn).set_creation_talents(ALICE, inv.id, list(talents))
        self.keeper_sets(cid, number)
        return cid, inv.id

    def keeper_sets(self, cid, number):
        from cocbot.campaigns.service import CampaignService
        with self.svc() as conn:
            CampaignService(conn).set_rules(self.KEEPER, cid, pulp_talents=number)

    def test_the_writer_judges_the_count_as_it_is_when_pressed(self):
        # lowered to 1, the screen opened, raised to 2 again: a one-for-one replacement saves, in main's order
        cid, iid = self.campaign_hero(1, ("keen_vision", "resilient"))
        embed, view = self.step(iid, "talents")
        self.assertIn("Chosen: **2 of 1**", embed.description)
        self.keeper_sets(cid, 2)
        self.tick(view, "physical", ["quick_healer"])
        self.assertEqual(self.held(iid), ["resilient", "quick_healer"])
        # 0 raised to 2 on the open screen: the held table's replacement saves too
        cid, iid = self.campaign_hero(0, ("keen_vision",), "Bea")
        embed, view = self.step(iid, "talents")
        self.assertIn("Chosen: **1 of 0**", embed.description)
        self.keeper_sets(cid, 2)
        self.tick(view, "physical", ["quick_healer", "night_vision"])
        self.assertEqual(self.held(iid), ["quick_healer", "night_vision"])

    def test_a_second_copy_and_a_swap_over_the_count_get_the_writers_words(self):
        from cocbot.characters.service import InvestigatorService
        iid = self.pulp_hero(archetype="beefcake", core="STR",
                             talents=("keen_vision", "resilient", "alert", "gadget"))
        with self.svc() as conn:
            InvestigatorService(conn).set_talents_allowed(ALICE, iid, 1)
        _, first = self.step(iid, "talents")
        _, second = self.step(iid, "talents")
        for table in ("combat", "miscellaneous", "mental"):        # the other copy clears three tables
            second = self.tick(second, table, [])[2]["view"]
        self.assertEqual(self.held(iid), ["keen_vision"])
        stale = self.tick(first, "physical", ["quick_healer"])     # this copy is out of date, as on main
        self.assertIn("out of date", stale[2]["content"])
        self.assertEqual(self.held(iid), ["keen_vision"])
        # over the count, a swap in a held table: the writer's refusal, as on main
        cid, iid = self.campaign_hero(1, ("keen_vision", "resilient"), "Bea")
        _, view = self.step(iid, "talents")
        refused = self.tick(view, "physical", ["quick_healer"])
        self.assertIn("holds more talents than its number now (1), so none can be added. Take talents away first.",
                      str(refused))
        self.assertEqual(self.held(iid), ["keen_vision", "resilient"])

    def test_held_tables_are_tick_lists_and_the_reason_says_how_many_to_untick(self):
        from cocbot.characters.service import InvestigatorService
        iid = self.pulp_hero(archetype="beefcake", core="STR", talents=("keen_vision", "resilient", "alert"))
        with self.svc() as conn:
            InvestigatorService(conn).set_talents_allowed(ALICE, iid, 1)
        for lang, words in (("en", "To pick from an empty list, untick 3 first."),
                            ("zh", "要从空的列表中选择，请先取消勾选 3 项。")):
            embed, view = self.step(iid, "talents", lang)
            self.assertIn(words, embed.description)
            self.assertNotIn("取消勾选一项才能" if lang == "zh" else "As many as allowed", embed.description)
        self.assertEqual([(t, s.disabled, s.max_values) for t, s in view.table_selects.items()],
                         [("physical", False, 2), ("mental", False, 2), ("combat", False, 2),
                          ("miscellaneous", True, 1)])
        view = self.tick(view, "combat", [])[2]["view"]            # an emptied table saves the removal
        self.assertEqual(self.held(iid), ["keen_vision", "resilient"])
        with self.svc() as conn:
            InvestigatorService(conn).set_talents_allowed(ALICE, iid, 0)
        embed, view = self.step(iid, "talents")
        self.assertNotIn("untick", embed.description)              # at 0 the step's own words explain it
        refused = self.tick(view, "physical", ["keen_vision", "quick_healer"])     # adding: refused privately
        self.assertIn("Take talents away first", str(refused))
        self.assertEqual(self.held(iid), ["keen_vision", "resilient"])
        self.tick(view, "physical", [])
        self.assertEqual(self.held(iid), ["resilient"])

    def test_a_default_host_draws_a_removable_tick_as_a_list_and_bounds_the_press(self):
        import discord
        from types import SimpleNamespace
        from tests.fakes import as_discord
        from engine.discord import tick_menu
        from engine.table import ticks
        got = []

        async def tick(it, after):
            got.append(after)

        async def make():
            view = discord.ui.View()
            return tick_menu.menu(view, [("a", "A", ""), ("b", "B", "")], ticks.Many(1, 0, ("a",)), ("a",), "Pick",
                                  tick)
        menu = self.arun(make())
        self.assertEqual(menu.max_values, 2)
        menu._values = ["e:a", "e:b"]
        it = fake_interaction(ALICE)
        it.client = SimpleNamespace(db_path=self.db)
        self.arun(as_discord(menu.callback, it))
        self.assertEqual(got, [])
        self.assertIn("At most 1 can be ticked", str(visible_reply(it)))
        menu._values = []
        self.arun(as_discord(menu.callback, fake_interaction(ALICE)))
        self.assertEqual(got, [()])

    def test_full_count_greys_the_other_tables_with_the_reason_and_random_skips_held(self):
        from apps.discord_bot.creation import pulp_creation_views as P
        from cocbot.pulp import data
        from tests.helpers import SeqRandom
        tables = {t.table for t in data.talents().values()}
        for table in tables:                    # the largest table still fits one menu (tick_menu.menu)
            self.assertLessEqual(sum(t.table == table for t in data.talents().values()), 25)
        iid = self.pulp_hero(archetype="beefcake", core="STR", talents=("keen_vision",))
        _, view = self.step(iid, "talents")
        kw = self.tick(view, "physical", ["keen_vision", "quick_healer"])[2]
        self.assertEqual(self.held(iid), ["keen_vision", "quick_healer"])
        for lang in ("en", "zh", "both"):
            embed, full = self.step(iid, "talents", lang)
            check_view_limits(self, full)
            self.assertEqual([s.disabled for s in full.table_selects.values()], [False, True, True, True])
            self.assertIn("取消勾选一项" if lang == "zh" else "Untick one to choose another", embed.description)
        kw = self.tick(kw["view"], "physical", ["quick_healer"])[2]     # one open: Random fills it, never a held one
        self.assertEqual(kw["view"].random_button.label, "Roll randomly (1 left)")
        with unittest.mock.patch.object(P, "make_rng", lambda: SeqRandom([1, 2, 1, 1])):
            self.click(kw["view"]._random)
        self.assertEqual(sorted(self.held(iid)), ["keen_vision", "quick_healer"])


if __name__ == "__main__":
    unittest.main()
