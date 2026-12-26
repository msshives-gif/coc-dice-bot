"""Specialization edits and confirmations on the creation screens.
"""
import unittest
from types import SimpleNamespace

from tests import test_specializations as spec_tests
from tests.test_specializations import ALICE, BOB, FULL, Base

try:
    from tests.fakes import HAVE_DISCORD, fake_interaction, set_input, visible_reply
except ImportError:                                    # pragma: no cover
    HAVE_DISCORD = False

HF, HCF, HJF, HWF, BRAILLE = chr(0x3164), chr(0x115F), chr(0x1160), chr(0xFFA0), chr(0x2800)


# --- a value already on a family's own skill can be lowered or cleared -----------------------------------

class FamilyValueTests(Base):
    def test_lowering_and_clearing_allowed_raising_refused(self):
        from engine.errors import ValidationError
        b = self.inv.create(BOB, "Bo", "coc7e").id
        self.inv.set_characteristics(BOB, b, FULL)
        self.inv.finalize(BOB, b, confirm_unspent=True)
        for family in ("language_foreign", "pilot", "lore"):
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


# --- a confirmation applies only the numbers it showed (service) -----------------------------------------

class ExpectTests(Base):
    def test_allocate_batch_saves_nothing_when_the_points_shown_changed(self):
        from cocbot.occupations.choices import ChoicesChanged, load_points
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
class SpecializationEditsScreenTests(spec_tests.ScreenTests):
    """Runs only the tests defined here, not ScreenTests' own."""

    def setUp(self):
        super().setUp()
        from apps.discord_bot.sheet.characters_cog import CharacterCog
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

    # two panels open at once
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
        self.assertEqual(kw["view"].remove_button.label, "Remove")         # no stale confirmation kept
        _, _, kw = self.click(kw["view"]._remove)
        self.assertIn("Remove all 33 interest points", embed_text(kw["embed"]))
        _, _, kw = self.click(kw["view"]._remove)                          # confirmed with the numbers shown
        self.assertNotIn("survival__raft", self.points(a)[0])
        self.assertIn("Survival (Raft): Personal interest 33 → 0", kw["content"])

    # Review's "Confirm: finish and lose N points"
    def test_finish_confirmation_applies_only_the_number_it_showed(self):
        from cocbot.occupations.choices import choice_slots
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
        self.assertFalse(kw["view"].confirm)                                # no stale confirmation kept
        with self.conn() as conn:
            self.assertEqual(InvestigatorService(conn).get(ALICE, a).status, "draft")
        _, _, kw = self.click(kw["view"]._finish)                           # asks again, with the number as it is now
        self.assertNotEqual(kw["view"].finish_btn.label, shown)
        _, _, kw = self.click(kw["view"]._finish)                           # confirmed with the number shown
        with self.conn() as conn:
            self.assertEqual(InvestigatorService(conn).get(ALICE, a).status, "ready")

    # "Edit ... again" after a refused, zero or removing save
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

    def test_edit_again_shows_the_base_typed_with_the_name(self):
        """A new Firearms named with base 10 and no points ("No changes."): the reopened form's title said 0."""
        a = self.hero()
        _, view = self.step(a, "allocation", picking=True, query="firearms")
        _, _, kw = self.click(view.picker_selected, "firearms")
        _, (modal,), _ = self.click(kw["view"].type_button.callback)
        set_input(modal.name_input, "Crossbow")
        set_input(modal.base_input, "10")
        set_input(modal.points_input, "")
        kw = self.click(modal.on_submit)[2]
        _, (again,), _ = self.click(kw["view"].previous_button.callback)
        self.assertTrue(again.title.endswith("= 10"), again.title)

    def test_archetype_screen_remakes_a_named_specialization_set_to_zero(self):
        h = self.hero("pulp", "pulp_archaeologist", archetype="adventurer")
        _, ap = self.step(h, "allocation", screen="archetype")
        _, _, kw = self.click(ap.add_buttons[2].callback)                 # Language(Foreign)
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

    def test_group_exit_keeps_ticks_and_leaves_refund_for_save(self):
        from cocbot.occupations.service import CreationService
        a = self.hero(occupation="dilettante")
        with self.conn() as conn:
            svc = CreationService(conn)
            svc.set_slot_picks(ALICE, a, 5, ["charm", "fast_talk", "survival"])
            svc.allocate(ALICE, a, "fast_talk", occupation_points=7)
        saved = self.picks(a)
        _, view = self.step(a, "choices", group=4, query="charm")
        menu = self.click(view.clear_button.callback)[2]["view"].skill_select
        menu._values = ["charm"]
        view = self.click(menu.callback)[2]["view"]
        arrow = next(b for b in view.children if getattr(b, "label", "") == "◀ Group")
        question = self.click(arrow.callback)[2]
        self.assertIn("Save before leaving?", question["content"])
        self.assertIn("returns 7", question["embed"].description)
        kept = self.click(question["view"].keep_button.callback)[2]
        self.assertEqual(kept["view"].draft, ("charm",))
        self.assertIn("Not saved yet", kept["embed"].description)
        self.assertEqual(self.picks(a), saved)
        self.assertEqual(self.points(a)[0]["fast_talk"], (7, 0))
        leave = self.click(kept["view"].all_button.callback)[2]["view"]
        overview = self.click(leave.save_button.callback)[2]["view"]
        self.assertTrue(overview.form_buttons)
        self.assertEqual(list(self.picks(a).values()), ["charm"])
        self.assertNotIn("fast_talk", self.points(a)[0])

    def test_leave_save_draws_the_requested_screen_once(self):
        from cocbot.characters.service import InvestigatorService
        a = self.hero(occupation="students_interns")
        for target, key in (("Group ▶", "charm"), ("Review", "persuade"), ("Sheet", "charm")):
            with self.subTest(target=target):
                _, group = self.step(a, "choices", group=1, query=key)
                if group.draft:
                    group = self.click(group.clear_button.callback)[2]["view"]
                group.skill_select._values = [key]
                changed = self.click(group.skill_select.callback)[2]["view"]
                exit_button = next(b for b in changed.children if getattr(b, "label", "") == target)
                question = self.click(exit_button.callback)[2]["view"]
                it = fake_interaction(ALICE)
                self.arun(question.save_button.callback(it))
                self.assertEqual(len(it.edited), 1)
                result = it.edited[0]
                self.assertIn("Saved:", result["content"])
                if target == "Sheet":
                    self.assertTrue(result["view"].creation_button)
                elif target == "Review":
                    self.assertIn("Review", result["embed"].title)
                else:
                    self.assertIn("Group 3/", result["embed"].description)
                with self.conn() as conn:
                    rev = InvestigatorService(conn).get(ALICE, a).rev
                self.assertEqual(rev, group.rev + 1)
                self.assertEqual(self.picks(a)[group.slots[1], 0], key)
                self.assertTrue(self.click(question.save_button.callback)[2]["ephemeral"])

    def test_naming_the_saved_pick_again_leaves_without_a_question(self):
        a = self.hero(occupation="dilettante")
        _, group = self.step(a, "choices", group=4, query="art")
        for repeat in (False, True):
            if repeat:
                group = self.click(group.clear_button.callback)[2]["view"]
            group.skill_select._values = ["art_craft"]
            art = self.click(group.skill_select.callback)[2]["view"]
            box = self.click(art.type_button.callback)[1][0]
            set_input(box.name_input, "Painting")
            group = self.click(box.on_submit)[2]["view"]
            if not repeat:
                self.click(group.save_button.callback)
                _, group = self.step(a, "choices", group=4, query="art")
        self.assertTrue(group.save_button.disabled)
        self.assertTrue(self.click(group.all_button.callback)[2]["view"].form_buttons)

    def test_invalid_specialization_returns_the_escaped_name_and_interest_points(self):
        a = self.hero(occupation="dilettante")
        _, picker = self.step(a, "allocation", picking=True, query="language")
        language = self.click(picker.picker_selected, "language_foreign")[2]["view"]
        box = self.click(language.type_button.callback)[1][0]
        set_input(box.name_input, "**@everyone**")
        set_input(box.points_input, "017")
        _, args, options = self.click(box.on_submit)
        self.assertTrue(options["ephemeral"])
        self.assertIn(r"\*\*", args[0])
        self.assertNotIn("@everyone", args[0])
        self.assertIn("everyone", args[0])
        self.assertIn("Interest points", args[0])
        self.assertIn("017", args[0])
        self.assertFalse(self.points(a)[0])

    def test_last_name_after_back_acknowledges_before_redraw_and_saves_once(self):
        import discord
        a = self.hero(occupation="dilettante")
        _, group = self.step(a, "choices", group=4)
        search = next(b for b in group.children if getattr(b, "label", "") == "Search")
        form = self.click(search.callback)[1][0]
        set_input(form.query_input, "a")
        group = self.click(form.on_submit)[2]["view"]

        def paint(view):
            view.skill_select._values = ["art_craft", "language_foreign"]
            art = self.click(view.skill_select.callback)[2]["view"]
            box = self.click(art.type_button.callback)[1][0]
            set_input(box.name_input, "Painting")
            return self.click(box.on_submit)[2]["view"]

        leave = self.click(paint(group).back_button.callback)[2]["view"]
        group = self.click(leave.discard_button.callback)[2]["view"]
        language = paint(group)
        french = self.click(language.type_button.callback)[1][0]

        async def submit(name="French", overlap=False):
            it = fake_interaction(ALICE)
            it.type = discord.InteractionType.modal_submit
            it.message = SimpleNamespace(flags=SimpleNamespace(ephemeral=True))
            if overlap:
                defer = it.response.defer

                async def delayed(**kw):
                    retries.append(await submit("Dutch"))
                    await defer(**kw)

                it.response.defer = delayed
            fields = [dict(type=4, custom_id=french.name_input.custom_id, value=name)]
            await french._scheduled_task(it, fields, {})
            return it

        retries = []
        first = self.arun(submit(overlap=True))
        self.assertTrue(visible_reply(retries[0])[2]["ephemeral"])
        self.assertEqual([kind for kind, _, _ in first.response.calls], ["defer"])
        pending = first.edited[0]["view"]
        self.assertEqual(pending.draft, ("art_craft__painting", "language_foreign__french"))
        self.assertTrue(visible_reply(self.arun(submit()))[2]["ephemeral"])
        self.assertFalse(self.picks(a))
        self.click(pending.save_button.callback)
        self.assertCountEqual(self.picks(a).values(), ["art_craft__painting", "language_foreign__french"])

    # no part-way save while the families ticked together are named
    def test_back_restores_the_base_before_a_repeated_name(self):
        a = self.hero(occupation="actor_film_actor")
        _, view = self.step(a, "choices", group=1, category="fighting")
        for base, selected in (("12", ["fighting"]), ("65", ["fighting", "firearms"])):
            view.skill_select._values = selected
            _, _, kw = self.click(view.skill_select.callback)
            _, (form,), _ = self.click(kw["view"].type_button.callback)
            set_input(form.name_input, "Foilwork")
            set_input(form.base_input, base)
            _, _, kw = self.click(form.on_submit)
            view = kw["view"]
            if base == "12":
                _, _, kw = self.click(view.picker_navigate, None, "fi", 0)
                view = kw["view"]
        self.assertEqual(view.family, "firearms")
        _, _, kw = self.click(view.back_button.callback)
        _, _, kw = self.click(kw["view"].discard_button.callback)
        self.click(kw["view"].save_button.callback)
        with self.conn() as conn:
            self.assertEqual(conn.execute("SELECT base FROM skill_defs WHERE key='fighting__foilwork'").fetchone()[0], 12)

    def test_save_is_disabled_until_every_family_ticked_is_named(self):
        a = self.hero(occupation="doctor")
        _, view = self.step(a, "choices", group=1, category="knowledge")
        search = next(x for x in view.children if getattr(x, "label", "") == "Search")
        _, (old,), _ = self.click(search.callback)
        set_input(old.query_input, "History")
        view.skill_select._values = ["language_foreign", "lore"]
        _, _, kw = self.click(view.skill_select.callback)
        self.assertTrue(kw["view"].save_button.disabled)
        _, (modal,), _ = self.click(kw["view"].type_button.callback)
        set_input(modal.name_input, "Arabic")
        _, _, kw = self.click(modal.on_submit)
        self.assertEqual(kw["view"].family, "lore")
        self.assertTrue(kw["view"].save_button.disabled)                   # premature Save
        self.assertIn("needs naming", kw["embed"].description)
        self.assertNotIn("press Save choices", kw["embed"].footer.text)
        self.assertNotIn("press **Save choices**", kw["embed"].description)
        _, _, kw = self.click(kw["view"].back_button.callback)
        self.assertTrue(kw["view"].save_button.disabled)
        self.assertIn("needs naming", kw["content"])
        _, _, kw = self.click(kw["view"].discard_button.callback)
        self.assertTrue(self.click(old.on_submit)[2].get("ephemeral"))
        self.assertIn("lore", [o.value for o in kw["view"].skill_select.options])
        self.assertNotIn("Arabic", kw["embed"].description)
        self.assertEqual({k for (s, _), k in self.picks(a).items() if s == 6}, set())
        with self.conn() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM skill_defs WHERE parent_key IS NOT NULL")
                             .fetchone()[0], 0)

        # A new tick can temporarily remove a name staged by an earlier tick. Back restores
        # the name as well as its key, so a subsequent partial Save can still define it.
        _, _, kw = self.click(kw["view"].picker_selected_many, ["language_foreign"])
        _, _, kw = self.click(kw["view"].named, "Arabic")
        _, _, kw = self.click(kw["view"].picker_navigate, "knowledge", "", 0)
        _, _, kw = self.click(kw["view"].picker_selected_many, ["lore"])
        _, _, kw = self.click(kw["view"].back_button.callback)
        _, _, kw = self.click(kw["view"].discard_button.callback)
        self.assertIn("Arabic", kw["embed"].description)
        self.assertFalse(self.defined("language_foreign__arabic"))
        self.click(kw["view"].save_button.callback)
        self.assertIn("language_foreign__arabic", self.picks(a).values())
        self.assertTrue(self.defined("language_foreign__arabic"))

    # a receipt names what the save removed, through every batch path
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


# ScreenTests' own tests run in their own module, not again here
for _name in [n for n in vars(spec_tests.ScreenTests) if n.startswith("test_")]:
    setattr(SpecializationEditsScreenTests, _name, None)


if __name__ == "__main__":
    unittest.main()
