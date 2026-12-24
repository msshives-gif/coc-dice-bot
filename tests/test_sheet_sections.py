"""Two open copies of the same section, ordinary play between presses, and restoration by ID."""
from types import SimpleNamespace
from unittest.mock import patch

from tests import test_weapon_selection_ammunition as weapons
from tests.fakes import check_controls, set_input, source_message
from tests.test_keeper_adjust import ALICE, BOB, GUILD, KEEPER, LOUNGE, TABLE

from cocbot.characters import sheet_values
from cocbot.characters.service import InvestigatorService
from cocbot.characters.sheet_edit import SheetRestService
from cocbot.pulp.service import PulpService
from engine.discord import controls, sections, sheet_open, sheets
from engine.table import prompts


class SectionTests(weapons.SheetControlsBase):
    def setUp(self):
        super().setUp()
        self.svc = SheetRestService(self.reader)
        self.inv = InvestigatorService(self.reader)
        self.pulp = PulpService(self.reader)

    def page(self, key, row=0, *, iid=None, window=0):
        return sheets._draw(self.it(), iid or self.ada_id, "rows", place=sheets.Place("story", key, window, row))[1]

    def press(self, view, label, **kwargs):
        i = self.it(**kwargs)
        if self.arun(view.interaction_check(i)):
            self.arun(self.labelled(view, label).callback(i))
        return i

    def opened(self, view, label="Edit"):
        return self.press(view, label).response.calls[-1][1][0]

    def send(self, form, value=None, index=0):
        i = self.it(modal=True)
        if value is not None:
            set_input(getattr(form.children[index], "component", form.children[index]), value)
        self.arun(form.on_submit(i))
        return i

    def restore(self, item, value=None, *, modal=False, request=None):
        i = self.it(modal=modal)
        if request is not None:
            i.id = request
        i.data = {"component_type": 3, "values": [value]} if value else {"component_type": 2}
        self.arun(sheet_open.restore(i, controls.bare(item.custom_id)))
        return i

    def pick(self, view, value):
        menu = view.children[0]
        menu._values = [value]
        i = self.it()
        self.arun(menu.callback(i))
        return i

    def unselected(self, i, notice="Pick a row again"):
        text, view, _ = self.said(i)
        self.assertIn(notice, text)
        self.assertFalse(any(o.default for o in view.children[0].options))
        for label in ("Edit", "Remove"):
            self.assertTrue(self.labelled(view, label).disabled)

    def answer(self, question, *, restart=False, host=None, cancel=False):
        from engine.discord import recovery
        i = self.it()
        controls.prepare(host or question)
        source_message(i, host or question, int(cancel))
        button = question.children[int(cancel)]
        i.data = {"custom_id": button.custom_id, "component_type": 2}
        if restart:
            self.arun(recovery._decision(i, controls.bare(button.custom_id)))
        else:
            self.arun(button.callback(i))
        return i

    def removal(self, view):
        text, question, _ = self.said(self.press(view, "Remove"))
        self.assertIn("Remove", text)
        self.assertEqual(question.children[0].style.name, "danger")
        return question

    def test_duplicate_weapons_use_card_numbers(self):
        for pick in (1, 0):
            guns = [self.svc.add_weapon(ALICE, self.ada_id, name="Colt", skill="Handgun", ammo=n)
                    for n in ("1", "6")]
            pages = [self.page("weapons", w.id) for w in guns]
            questions = [self.said(self.press(page, "Remove")) for page in pages]
            for n, (text, _, _) in enumerate(questions, 1):
                self.assertIn(f"Colt** (Weapons, row {n})", text)
            self.assertEqual([o.label for o in pages[0].children[0].options], ["1. Colt", "2. Colt"])
            self.answer(questions[pick][1], restart=True)
            self.assertEqual(sheet_values.load_weapons(self.reader, self.ada_id), [guns[1 - pick]])
            self.answer(self.removal(self.page("weapons", guns[1 - pick].id)))

    def test_clipped_gear_uses_visible_rows(self):
        lines = ["A" * 301 + end for end in ("ONE", "TWO")]
        for pick, lang in enumerate(("en", "zh")):
            self.language(lang)
            self.svc.set_gear(ALICE, self.ada_id, "\n\n".join(lines))
            questions = [self.said(self.press(self.page("gear", j), "Remove" if lang == "en" else "移除"))
                         for j in (1, 3)]
            for n, (text, _, _) in enumerate(questions, 1):
                self.assertIn(f"Gear, row {n}" if lang == "en" else f"装备中移除第 {n} 项", text)
            self.answer(questions[pick][1])
            self.assertEqual(sheet_values.load(self.reader, self.ada_id).gear.strip(), lines[1 - pick])

    def test_cancel_deadline_and_second_press(self):
        self.svc.set_gear(ALICE, self.ada_id, "Rope")
        for offset in (0, 1):
            q = self.removal(self.page("gear", 1))
            with patch("engine.table.prompts.time.time", return_value=q.button.until + offset):
                text = self.said(self.answer(q, restart=True, cancel=True))[0]
            repeat = self.said(self.answer(q, restart=True))[0]
            state = prompts.recall(self.db, q.button)
            receipts = self.q("SELECT request FROM receipts WHERE confirmation=?", q.button.encode())
            if offset:
                self.assertEqual(text, "This has expired. Please start again.")
                self.assertEqual(repeat, text)
                self.assertEqual((state.status, state.ended, len(receipts)), ("stale", "expired", 0))
            else:
                self.assertIn("Cancelled.", text)
                self.assertIn("already cancelled", repeat)
                self.assertEqual((state.status, state.ended, len(receipts)), ("withdrawn", "cancel", 1))
        self.assertEqual(sheet_values.load(self.reader, self.ada_id).gear, "Rope")

    def test_removal_has_its_own_restart_route(self):
        self.svc.set_gear(ALICE, self.ada_id, "Rope")
        q = self.removal(self.page("gear", 1))
        self.assertEqual(prompts.recall(self.db, q.button).asker, "section_remove")
        self.assertIn("Rope", self.said(self.answer(q, restart=True, cancel=True))[1].card.description)

    def test_remove_after_armour_edit_or_deletion(self):
        gun = self.svc.add_weapon(ALICE, self.ada_id, name="Colt", skill="Handgun")
        self.svc.set_gear(ALICE, self.ada_id, "Lamp")
        for key, row in (("weapons", gun.id), ("gear", 1)):
            q = self.removal(self.page(key, row))
            self.svc.set_armour(ALICE, self.ada_id, 2 if key == "weapons" else 3)
            text, view, _ = self.said(self.answer(q, restart=key == "gear"))
            self.assertIn("The sheet changed", text)
            self.assertIn("press Remove again", text)
            self.assertNotIn("list changed", text)
            self.assertIn("Lamp" if key == "gear" else "Colt", view.card.description)
            self.assertEqual(prompts.recall(self.db, q.button).status, "stale")
            self.assertIn("sheet changed", self.said(self.answer(q, restart=True))[0])
        copy = self.inv.copy(ALICE, self.ada_id, "Zed")
        q = self.removal(self.page("gear", 1, iid=copy.id))
        self.inv.archive(ALICE, copy.id)
        self.inv.delete(ALICE, copy.id)
        self.assertEqual(self.said(self.answer(q, restart=True))[0], "This is no longer available.")

    def test_cancel_must_belong_to_this_message(self):
        self.svc.set_gear(ALICE, self.ada_id, "Lamp\nRope")
        lamp, rope = [self.removal(self.page("gear", j)) for j in (1, 2)]
        for restart in (False, True):
            wrong = self.answer(lamp, cancel=True, restart=restart, host=rope)
            self.assertEqual(self.said(wrong)[1:], (None, "send_message"))
            self.assertTrue(wrong.response.calls[-1][2]["ephemeral"])
            for q in (lamp, rope):
                self.assertEqual(prompts.recall(self.db, q.button).status, "open")
        self.answer(lamp, cancel=True)
        self.assertIn("already cancelled", self.said(self.answer(lamp, cancel=True, host=rope))[0])

    def test_remove_only_from_its_question_once(self):
        self.svc.set_gear(ALICE, self.ada_id, "A\nB\nC")
        earlier = self.removal(self.page("gear", 2))
        current = self.removal(self.page("gear", 1))
        for restart in (False, True):
            wrong = self.answer(current, restart=restart, host=earlier)
            self.assertEqual(self.said(wrong)[2], "send_message")
            self.assertEqual(sheet_values.load(self.reader, self.ada_id).gear, "A\nB\nC")
        self.answer(current, restart=True)
        self.unselected(self.answer(earlier), "The sheet changed")
        for restart in (False, True):
            for cancel in (False, True):
                late = self.answer(current, restart=restart, cancel=cancel)
                self.assertEqual(self.said(late)[1:], (None, "send_message"))
                self.assertTrue(late.response.calls[0][2]["ephemeral"])
        self.assertEqual(sheet_values.load(self.reader, self.ada_id).gear, "B\nC")
        replaced = self.removal(self.page("gear", 1))
        self.assertTrue(prompts.retire(self.db, replaced.button, str(ALICE), reason="replaced"))
        late = self.answer(replaced, cancel=True)
        self.assertIn("replaced by a newer one", self.said(late)[0])
        self.assertEqual(self.said(late)[1:], (None, "send_message"))

    def test_two_screens_never_transfer_a_position(self):
        from cocbot.campaigns.keeper_sheet import keeper_change
        for key in ("gear", "possessions", "talents"):
            with self.subTest(key):
                if key == "gear":
                    self.svc.set_gear(ALICE, self.ada_id, "A\nB\nC")
                elif key == "possessions":
                    self.svc.set_backstory(ALICE, self.ada_id, {key: "A\nB\nC"})
                else:
                    for talent in ("gadget", "keen_vision", "fast_load"):
                        self.pulp.add_talent(ALICE, self.ada_id, talent, "pulp", "award")
                menu = self.page(key)
                second = self.said(self.pick(menu, "2"))[1]
                if key == "talents":
                    keeper_change(self.reader, KEEPER, self.cid, self.ada_id, "talent gadget", "remove", "restore")
                else:
                    form = self.opened(second)
                    self.answer(self.removal(self.page(key, 1)))
                    self.unselected(self.send(form))
                    self.unselected(self.send(form, "X"))
                    self.unselected(self.press(second, "Edit"))
                self.unselected(self.pick(menu, "2"))
                self.unselected(self.press(second, "Remove"))
                self.unselected(self.restore(menu.children[0], "2"))
                self.unselected(self.restore(self.labelled(second, "Remove")))
                rest = sheet_values.load(self.reader, self.ada_id)
                if key == "talents":
                    self.assertEqual(list(self.inv.get(ALICE, self.ada_id).talents), ["keen_vision", "fast_load"])
                else:
                    self.assertEqual(rest.gear if key == "gear" else rest.backstory[key], "B\nC")
                    fresh = self.page(key)
                    self.answer(self.removal(self.said(self.pick(fresh, "1"))[1]), restart=True)
                    rest = sheet_values.load(self.reader, self.ada_id)
                    self.assertEqual(rest.gear if key == "gear" else rest.backstory[key], "C")

    def test_restored_receipt_never_selects_a_replacement(self):
        self.svc.set_gear(ALICE, self.ada_id, "Rope")
        add = self.opened(self.page("gear"), "Add")
        saved = self.send(add, "Compass")
        self.svc.set_gear(ALICE, self.ada_id, "Rope\nMap")
        replay = self.restore(add, modal=True, request=saved.id)
        self.unselected(replay)
        self.assertNotIn("expired", self.said(replay)[0])
        self.assertEqual(sheet_values.load(self.reader, self.ada_id).gear, "Rope\nMap")

    def test_paragraph_positions_and_nonblank_rows(self):
        self.svc.set_gear(ALICE, self.ada_id, "Rope\n\nMap\nLamp")
        gear = self.page("gear")
        self.assertEqual(gear.children[0].options[1].value, "3")
        chosen = self.said(self.pick(gear, "3"))[1]
        self.send(self.opened(chosen), "Atlas\nLetter")
        self.assertEqual(sheet_values.load(self.reader, self.ada_id).gear, "Rope\n\nAtlas\nLetter\nLamp")
        for key in ("gear", "possessions"):
            if key == "possessions":
                self.svc.set_backstory(ALICE, self.ada_id, {key: "Ring"})
            before = sheet_values.load(self.reader, self.ada_id)
            for action in ("Add", "Edit"):
                with self.subTest(key, action=action):
                    answer = self.send(self.opened(self.page(key, 1), action), "  \n \t")
                    self.assertIn("nonblank", self.said(answer)[0])
                    self.assertEqual(sheet_values.load(self.reader, self.ada_id), before)
            self.send(self.opened(self.page(key), "Add"), "\n".join(["X"] * 25))
            last = self.send(self.opened(self.page(key), "Add"), "Compass")
            self.assertIn("Compass", self.said(last)[1].card.description)

    def test_sheet_reload_checks_the_row_even_on_a_forced_press(self):
        knife = self.svc.add_weapon(ALICE, self.ada_id, name="Knife", skill="Brawl")
        gun = self.svc.add_weapon(ALICE, self.ada_id, name="Ruby", skill="Handgun", ammo="6", ammo_capacity=6)
        for weapon, why in ((knife, "does not use ammunition"), (gun, "already full")):
            with self.subTest(weapon.name):
                view = self.page("weapons", weapon.id)
                self.assertTrue(self.labelled(view, "Reload").disabled)
                refused = self.press(view, "Reload")
                self.assertIn(why, self.said(refused)[0])
                self.assertTrue(refused.response.calls[-1][2]["ephemeral"])
        self.assertEqual([(w.ammo, w.ammo_capacity) for w in sheet_values.load_weapons(self.reader, self.ada_id)],
                         [(None, None), ("6", 6)])
        # A custom weapon with counted uses can be refilled even with the same skill as the knife.
        uses = self.svc.add_weapon(ALICE, self.ada_id, name="Charge", skill="Brawl", ammo="0", ammo_capacity=2)
        self.assertFalse(self.labelled(self.page("weapons", uses.id), "Reload").disabled)

    def test_section_notice_follows_public_edits_even_outside_a_campaign(self):
        from tests.test_pulp_discord_play import FULL
        en = "Edits to this finished sheet are posted in this channel."
        zh = "修改这张已完成的角色卡会在本频道公布。"
        for key in ("weapons", "gear", "possessions", "talents"):
            page = self.page(key)
            self.assertIn(en, page.card.description)
            self.assertEqual(self.opened(page, "Add").children[0].description, en)
        iid = self.inv.create(ALICE, "Sam", ruleset="coc7e").id
        page = self.page("gear", iid=iid)
        self.assertNotIn(en, page.card.description)
        form = self.opened(page, "Add")
        self.assertFalse(form.children[0].description)
        self.send(form, "Rope")
        deliveries = "SELECT delivery FROM sheet_outbox WHERE investigator_id=? AND field='gear'"
        self.assertEqual(self.q(deliveries, iid), [])
        self.inv.set_characteristics(ALICE, iid, FULL)
        self.inv.finalize(ALICE, iid)
        self.language("zh")
        page = self.page("gear", 1, iid=iid)
        self.assertIn(zh, page.card.description)
        form = self.opened(page, "编辑")
        self.assertEqual(form.children[0].description, zh)
        self.send(form, "Cord")
        self.assertEqual(self.q(deliveries, iid), [("public",)])

    def test_reload_and_weapon_edit_watch_the_ammunition_seen(self):
        from tests.test_weapon_combat import CombatTests
        gun = self.svc.add_weapon(ALICE, self.ada_id, name="Ruby", skill="Handgun", attacks="1", ammo="5",
                                  ammo_capacity=6, malfunction=99)

        def current():
            return sheet_values.load_weapons(self.reader, self.ada_id)[0]

        page = self.page("weapons", gun.id)
        self.assertFalse(self.labelled(page, "Reload").disabled)
        count, size, distance = [self.opened(page) for _ in range(3)]
        questions = [self.said(self.press(page, "Reload"))[1] for _ in range(3)]
        wrong = self.press(questions[0], "+1", uid=BOB)
        self.assertIn("Only the person who opened this", self.said(wrong)[0])
        self.assertTrue(wrong.response.calls[-1][2].get("ephemeral"))
        self.assertEqual(current().ammo, "5")
        CombatTests.check(self, "Handgun", 1, 3, weapon="Ruby")
        self.assertEqual(current().ammo, "4")
        for form, tail in ((count, "1 / 6 / 99 / / 6"), (size, "1 / 5 / 99 / / 7")):
            with self.subTest(tail):
                self.assertIn("changed", self.said(self.send(form, tail, 4))[0])
                self.assertEqual((current().ammo, current().ammo_capacity), ("4", 6))
        for q, action in zip(questions, ("Full", "+1", "+2")):
            with self.subTest(action):
                text, fresh, _ = self.said(self.press(q, action))
                self.assertIn("changed", text)
                self.assertIn("4", text)
                self.assertIn("6", text)
                self.assertIsNotNone(self.labelled(fresh, "+1"))
                self.assertEqual(current().ammo, "4")
        self.send(distance, "30", 3)
        self.assertEqual((current().range, current().ammo), ("30", "4"))
        selected = self.page("weapons", gun.id)
        CombatTests.check(self, "Handgun", 1, 2, weapon="Ruby")
        self.answer(self.removal(selected))
        self.assertFalse(sheet_values.load_weapons(self.reader, self.ada_id))

    def test_reload_size_after_shot(self):
        from tests.test_weapon_combat import CombatTests
        gun = self.svc.add_weapon(ALICE, self.ada_id, name="Ruby", skill="Handgun", ammo="4")
        size = self.opened(self.page("weapons", gun.id), "Reload")
        CombatTests.check(self, "Handgun", 1, 3, weapon="Ruby")
        text, view, _ = self.said(self.send(size, "6"))
        self.assertIn("changed", text)
        self.assertIn("3", text)
        current, = sheet_values.load_weapons(self.reader, self.ada_id)
        self.assertEqual((current.ammo, current.ammo_capacity), ("3", None))
        self.press(view, "+1")
        current, = sheet_values.load_weapons(self.reader, self.ada_id)
        self.assertEqual((current.ammo, current.ammo_capacity), ("4", 6))

    def test_every_long_weapon_is_on_its_page(self):
        for n in range(20):
            gun = self.svc.add_weapon(ALICE, self.ada_id, name=f"W{n:02d}" + "中"*37, skill="Submachine Gun",
                                      damage="1"*20, weapon_range="A"*20, attacks="A"*20, ammo="2"*20,
                                      impales=1, malfunction=100, ammo_capacity=99)
        for lang in ("en", "zh", "both"):
            with self.subTest(lang):
                self.language(lang)
                last = self.page("weapons", gun.id)
                self.assertIn("20. **W19", last.card.description)
                start = window = 0
                while start < 20:
                    view = self.page("weapons", window=window)
                    check_controls(view, sent={"embed": view.card})
                    for option in view.children[0].options:
                        self.assertIn(f"{start+1}. **{option.label}**", view.card.description)
                        start += 1
                    window += 1

    def test_list_card_opens_sections_and_the_same_editor(self):
        _, card = sheets._draw(self.it(), key="list", listing={"entry": str(self.ada_id)})

        def follow(view, index):
            i = self.it()
            source_message(i, view, index)
            self.arun(view.children[index].callback(i))
            return self.said(i)[1]

        main = follow(card, 0)
        story = follow(main, 2)
        weapons = self.said(self.restore(self.labelled(story, "Weapons")))[1]
        self.assertIsNotNone(self.labelled(weapons, "Armour"))
        back = self.said(self.press(weapons, "Back"))[1]
        self.assertIsNotNone(self.labelled(back, "Gear list"))
        editor = follow(card, 1)
        self.assertIsNotNone(editor.story_button)

    def test_restored_entrances_and_expired_form(self):
        _, story = sheets._draw(self.it(), self.ada_id, index=2)
        for label in ("Gear", "Treasured", "Talents", "Weapons"):
            with self.subTest(label):
                button = self.labelled(story, label)
                text, restored, _ = self.said(self.restore(button))
                self.assertIsNotNone(self.labelled(restored, "Add"))
                self.assertEqual(restored.card.title, self.said(self.press(story, label))[1].card.title)
        form = self.opened(self.page("gear"), "Add")
        for lang, line in (("en", "Nothing was saved"), ("zh", "未保存任何内容")):
            self.language(lang)
            self.assertIn(line, self.said(self.restore(form, modal=True))[0])

    def test_missing_form_values_after_archive(self):
        from engine.discord import picker
        copy = self.inv.copy(ALICE, self.ada_id, "Zed")
        self.svc.set_gear(ALICE, copy.id, "Lantern")
        gear = self.page("gear", 1, iid=copy.id)
        gun = self.page("weapons", iid=copy.id)
        listing = picker._draw(self.it(), copy.id, picker.Spot("weapons"))[1]
        buttons = [(gear, "Edit"), (gear, "Add"), (gun, "Armour"), (gun, "Add"), (listing, "Type it"),
                   (self.page("possessions", iid=copy.id), "Add"), (self.page("talents", iid=copy.id), "Add")]
        forms = [self.opened(page, label) for page, label in buttons]
        self.inv.archive(ALICE, copy.id)
        for page, label in buttons:
            with self.subTest(label):
                self.assertEqual(self.said(self.press(page, label))[0], "This is no longer available.")
        for form in forms:
            with self.subTest(form.title):
                self.assertEqual(self.said(self.send(form, "2"))[0], "This is no longer available.")
                self.assertEqual(self.said(self.restore(form, modal=True))[0], "This is no longer available.")

    def test_talent_choice(self):
        self.pulp.add_talent(ALICE, self.ada_id, "fast_load", "pulp", "award")
        for typed in ("Handgun", "手枪"):
            form = self.opened(self.page("talents", 1))
            self.assertIn("skill's name", form.children[0].component.placeholder)
            self.assertIn("Saved", self.said(self.send(form, typed))[0])
            self.assertEqual(self.inv.get(ALICE, self.ada_id).talents[0].note, "handgun")
        invalid = self.send(self.opened(self.page("talents", 1)), "Climb")
        self.assertIn("/pulp talents", self.said(invalid)[0])

    def test_inactive_hero(self):
        self.pulp.add_talent(ALICE, self.ada_id, "fast_load", "pulp", "award")
        other = self.inv.copy(ALICE, self.ada_id, "Zed")
        self.inv.select(ALICE, other.id, GUILD)
        text, view = sheets._draw(self.it(channel=LOUNGE), self.ada_id, "rows",
                                  place=sheets.Place("story", "talents", row=1))
        self.assertIn("Play this hero in this channel", text)
        self.assertTrue(self.labelled(view, "Remove").disabled)
        from engine.errors import InvalidState
        forged = self.it(channel=LOUNGE)
        remove = self.labelled(view, "Remove")
        try:
            self.arun(remove.callback(forged))
        except InvalidState as error:
            self.arun(view.on_error(forged, error, remove))
        self.assertIn("Play this hero in this channel", self.said(forged)[0])
        self.assertIn("fast_load", self.inv.get(ALICE, self.ada_id).talents)

    def test_shortcuts_keep_the_opening_channel(self):
        from apps.discord_bot.creation.review_views import ReviewFixView
        from apps.discord_bot.posts.panels import Ctx
        from apps.discord_bot.sheet import sheet_pages
        ctx = Ctx(self.db, ALICE, GUILD, "en", TABLE)
        story = sheet_pages.render_story(ctx, self.ada_id, "story")[1]
        draft = self.inv.create(ALICE, "New", "pulp")
        review = ReviewFixView(ctx, draft.id, False)
        review.add_fixes([SimpleNamespace(button="Weapons", line="", go=("weapons",))])
        for page, label in ((story, "Weapons"), (story, "Gear list"), (review, "Weapons")):
            with self.subTest(label):
                i = self.press(page, label, channel=LOUNGE)
                self.assertIn("original channel", self.said(i)[0])
                self.assertIsNone(self.said(i)[1])

    def test_link_registration_cannot_replace_a_callback(self):
        with patch.dict(sections._LINKS):
            sections.link("test", self.press)
            with self.assertRaises(ValueError):
                sections.link("test", self.restore)
