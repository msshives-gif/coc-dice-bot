"""The weapon question and ammunition (docs/ROLLS.md section 13, "The weapon, picked before the
roll" and "Ammunition")."""
from tests import test_keeper_adjust as rs
from tests import test_pulp_discord_play as play
from tests.test_keeper_adjust import ALICE, ERIN, GUILD, KEEPER, TABLE


class WeaponQuestionTests(rs.KeeperAdjustBase):
    def setUp(self):
        super().setUp()
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_edit import SheetRestService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Handgun", 60)
            SheetRestService(c).add_weapon(ALICE, self.ada_id, name=".38 revolver", skill="Handgun", damage="1D10",
                                           ammo="0", ammo_capacity=6)

    def press(self, item, uid=ALICE, value=None, *dice):
        if value is not None:
            item._values = [value]
        play.feed(*dice)
        i = play.it(uid, TABLE)
        self.arun(item.callback(i))
        return i

    def ask(self, skill, *dice, uid=ALICE):
        play.feed(*dice)
        i = play.it(uid, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, skill))
        return i.response.calls[0][2]["view"]

    def test_the_question_finishes_its_own_roll_and_its_offer(self):
        """Answered after the player left the campaign, the question rolled a personal roll (a round spent). A
        roll made while it was open lost the add-to-sheet offer. Add after a shot stored a full magazine. Two
        open offers for one list gun made two guns."""
        from cocbot.campaigns.service import CampaignService
        pick = self.ask("Handgun")
        self.press(pick.select, value="list")
        with self.conn() as c:
            CampaignService(c).leave(ALICE, self.cid)
        gone = self.press(pick.list_select, ALICE, "e:revolver_45", 4, 2)
        self.assertIn("nothing was rolled", play.text_of(gone.response.calls[0]))
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls"), [(0,)])
        pick = self.ask("Handgun")
        play.feed(2, 3)
        self.arun(self.bot.tree.get_command("check").callback(play.it(ALICE, TABLE), "Spot Hidden"))
        self.press(pick.select, value="list")
        shot = self.press(pick.list_select, ALICE, "e:revolver_45", 4, 2)
        offer = shot.followup.calls[-1][1]["view"]
        play.feed(2, 4)                                 # a second shot, its offer open too
        again = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(again, "Handgun", weapon="list:revolver_45"))
        second = again.followup.calls[-1][1]["view"]
        added = self.press(offer.yes_button)
        self.assertIn("5 of 6", play.text_of(added.response.calls[0]))
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons WHERE name='.45 revolver'"), [("5",)])
        twice = self.press(second.yes_button)           # no second gun: this shot's round off the one added
        self.assertIn("already on", play.text_of(twice.response.calls[0]))
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons WHERE name='.45 revolver'"), [("4",)])

    def test_the_weapon_question_keeps_a_sheet_gun_with_a_modern_alias(self):
        from cocbot.characters.sheet_edit import SheetRestService
        SheetRestService(self.reader).add_weapon(ALICE, self.ada_id, name="M3", skill="Rifle/Shotgun",
                                                 damage="1D10", ammo="5", ammo_capacity=5)
        pick = self.ask("Rifle/Shotgun")
        gun = next(o for o in pick.select.options if o.label == "M3")
        self.press(pick.select, ALICE, gun.value, 1, 1)
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons WHERE name='M3'"), [("4",)])

    def test_modern_shotguns_have_their_own_slug_loads(self):
        from cocbot import weapon_list as wl
        from cocbot.campaigns.service import CampaignService
        guns = wl.available(wl.of_kind("shotgun"), True, "pulp")
        ids = {w["id"] for w in guns}
        for gun in ("modern_g12_pump", "modern_g12_semi", "benelli_m3", "spas"):
            self.assertIn(gun + "_slug", ids)
        self.assertEqual(wl.get("modern_chainsaw")["kind"], "melee")
        CampaignService(self.reader).set_rules(KEEPER, self.cid, modern_game=True)
        pick = self.ask("Rifle/Shotgun")
        self.press(pick.select, value="list")
        self.assertNotIn("e:g12_pump_slug", [o.value for o in pick.list_select.options])
        from tests.test_weapon_combat import CombatTests
        CombatTests.check(self, "Rifle/Shotgun", 2, 2, weapon="list:g12_pump_slug")
        self.assertFalse(self.q("SELECT roll_id FROM rolls"))

    def test_a_list_weapon_gone_since_the_list_answers_changed(self):
        """A modern gun picked after the Keeper turned the modern-game switch off: "changed", the list drawn again
        without it, nothing rolled."""
        from cocbot.campaigns.service import CampaignService
        CampaignService(self.reader).set_rules(KEEPER, self.cid, modern_game=True)
        pick = self.ask("Rifle/Shotgun")
        self.press(pick.select, value="list")
        self.assertIn("e:modern_g12_pump", [o.value for o in pick.list_select.options])
        CampaignService(self.reader).set_rules(KEEPER, self.cid, modern_game=False)
        changed = self.press(pick.list_select, ALICE, "e:modern_g12_pump")
        kind, _, kw = changed.response.calls[0]
        self.assertEqual(kind, "edit_message")
        self.assertTrue(kw["content"].startswith("Something changed. Check the new details.\n**Pick a weapon from the list**"))
        self.assertNotIn("e:modern_g12_pump", [o.value for o in pick.list_select.options])
        self.assertFalse(self.q("SELECT roll_id FROM rolls"))

    def test_a_hand_typed_gun_can_take_two_loose_rounds(self):
        from tests.test_weapon_combat import CombatTests
        self.reader.execute("UPDATE investigator_weapons SET name='Webley Mk VI'")
        self.reader.commit()
        empty = CombatTests.check(self, "Handgun", weapon="Webley Mk VI").response.calls[0][2]["view"]
        choices = self.press(empty.reload_button).response.calls[0][2]["view"]
        self.press(next(b for b in choices.children if b.label == "+2"))
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons"), [("2",)])

    def test_one_round_reminds_only_on_the_next_shot_with_that_gun(self):
        from tests.test_weapon_combat import CombatTests

        def shoot(**opts):
            return CombatTests.check(self, "Handgun", 4, 2, weapon=".38 revolver", **opts).response.calls[0]
        self.reader.execute("UPDATE investigator_weapons SET ammo='1', attacks='1 (3)'")
        self.reader.commit()
        choices = self.press(shoot(shots=2)[2]["view"].reload_button).response.calls[0][2]["view"]
        loaded = self.press(next(b for b in choices.children if b.label == "+1"))
        self.assertIn("one penalty die", play.text_of(loaded.response.calls[0]))
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons"), [("2",)])
        self.assertIn("one penalty die on this shot", play.text_of(shoot()))
        self.assertNotIn("penalty die", play.text_of(shoot()))

    def test_a_former_keeper_cannot_reload(self):
        """The Keeper's Reload (and Add, the same check) wrote to an investigator who had left for another Keeper's campaign."""
        from cocbot.campaigns.service import CampaignService
        cog = self.keeper_cog
        party = cog.app_command.get_command("party").callback
        r = play.it(KEEPER, TABLE)
        self.arun(party(cog, r, "Handgun"))
        readout = r.response.calls[0][2]["view"]
        readout.picked = [self.ada_id]
        prompt = self.press(readout.picked_button, KEEPER).response.calls[0][2]["view"]
        empty = self.press(prompt.roll_button, KEEPER).response.calls[0][2]["view"]
        reload_view = self.press(empty.select, KEEPER, empty.select.options[0].value).followup.calls[-1][1]["view"]
        with self.conn() as c:
            svc = CampaignService(c)
            svc.leave(ALICE, self.cid)
            south = svc.create(ERIN, "South", channel_id=TABLE + 122, guild_id=GUILD)
            svc.set_rules(ERIN, south.id, ruleset="pulp")
            svc.invite(ERIN, south.id, ALICE)
            svc.join(ALICE, south.id, self.ada_id)
        refused = self.press(reload_view.reload_button, KEEPER)
        self.assertIn("changes nothing", play.text_of(refused.response.calls[0]))
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons WHERE name='.38 revolver'"), [("0",)])


class SheetControlsBase(rs.KeeperAdjustBase):
    def setUp(self):
        super().setUp()
        from apps.discord_bot.sheet import weapon_list_views  # noqa: F401  (registers the weapons page's host)
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Handgun", 60)

    def it(self, uid=ALICE, channel=TABLE, modal=False):
        import discord
        from types import SimpleNamespace
        i = play.it(uid, channel, message=SimpleNamespace(flags=SimpleNamespace(ephemeral=True)))
        i.type = discord.InteractionType.modal_submit if modal else discord.InteractionType.component
        i.client = self.bot
        return i

    def language(self, lang):
        from engine.text.preferences import set_language
        with self.conn() as c:
            set_language(c, ALICE, lang)
            c.commit()

    def modern(self, on=True):
        from cocbot.campaigns.service import CampaignService
        CampaignService(self.reader).set_rules(KEEPER, self.cid, modern_game=on)

    @staticmethod
    def said(i):
        kind, args, kw = i.response.calls[-1]
        return (args[0] if args else kw.get("content")) or "", kw.get("view"), kind

    @staticmethod
    def labelled(view, *words):
        return next((b for b in view.children if any(w in (getattr(b, "label", None) or "") for w in words)), None)


class WeaponListRepairTests(SheetControlsBase):
    """The fix run of update 12 (the reviews' findings): each weapon list's page fits Discord, its help, its search,
    its ways back, where and when the weapon question is pressed, and the weapons page's Add to sheet."""

    def question(self):
        play.feed(1, 4)
        i = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(i, "Handgun"))
        pick = i.response.calls[0][2]["view"]
        pick.select._values = ["list"]
        self.arun(pick.select.callback(play.it(ALICE, TABLE)))
        return pick

    def form(self, view, **kw):
        opener = self.it(**kw)
        self.arun(self.labelled(view, "Search", "搜索").callback(opener))
        return opener.response.calls[-1][1][0]

    def submit(self, form, words, **kw):
        from tests.fakes import set_input
        set_input(form.words, words)
        i = self.it(modal=True, **kw)
        self.arun(form.on_submit(i))
        return i

    def sheet(self, **spot):
        from engine.discord import picker
        return picker._draw(self.it(), self.ada_id, picker.Spot("weapons", **spot))

    def rolls(self):
        return self.q("SELECT COUNT(*) FROM rolls")[0][0]

    def test_paging_after_a_changed_weapon_keeps_every_entry(self):
        from cocbot import weapon_list
        self.modern()
        self.language("both")
        pick = self.question()
        self.submit(self.form(pick), "f")
        self.assertIn("e:taser_dart", [o.value for o in pick.list_select.options])
        self.modern(False)
        pick.list_select._values = ["e:taser_dart"]

        def page(item):
            i = self.it()
            self.arun(item.callback(i))
            text = self.said(i)[0]
            keys = [o.value[2:] for o in pick.list_select.options]
            names = [line.split(" · ")[0] for line in text.splitlines() if " · " in line]
            return keys, names

        first = page(pick.list_select)
        self.assertIn("Something changed", pick.text())
        self.assertIn("武器列表中使用手枪的武器", pick.text())
        second = page(self.labelled(pick, "Next"))
        self.assertNotIn("Something changed", pick.text())
        back = page(self.labelled(pick, "Previous"))
        # The period results, Handgun first, including the row between Thompson and BAR.
        expected = (
            "flintlock flare_gun bullwhip knife_large knife_medium knife_small mace_spray musket_58 bolt_22 "
            "martini_45 air_rifle garand lee_enfield bolt_3006 elephant_gun g12_sawed g12_sawed_slug "
            "beretta_1938a mp18 mp28 bergmann thompson gatling bar browning_30 lewis_1 lewis_6 bren vickers "
            "dynamite field_gun_75 flamethrower").split()
        self.assertEqual(first[0] + second[0], expected)
        self.assertEqual(first[1] + second[1], [weapon_list.get(key)["en"] for key in expected])
        self.assertEqual(back, first)
        self.assertEqual(self.rolls(), 0)

    def test_surrounding_text_leaves_room_for_the_list(self):
        from engine.discord import picker, sheets
        from engine.table import contracts as c
        rows = tuple(c.Entry(str(n), f"Row {n} " + "a" * 70, "a") for n in range(30))
        warning = ("Something changed. Check the new details. / 内容有变动。请查看新的详情。",)

        def page(picks, words, number=0, after=()):
            view = sheets.Controls(self.it())
            lines, _ = picker.listing(view, picks, picker.Spot(page=number, words=words), "both", title="My items",
                                      move=self.it, search=self.it, above=warning, after=after)
            text = "\n".join(line for line in lines if line)
            self.assertLessEqual(len(text), 2000)
            return text, [o.value for b in view.children for o in getattr(b, "options", ())]

        hidden = c.Picks(rows, note="a" * 1500, hidden=(c.Entry("hidden", "*" * 100, ""),), hidden_note="h" * 156)
        text, keys = page(hidden, "*" * 100)
        self.assertIn("h" * 156, text)
        self.assertFalse(keys)
        long = c.Picks(rows, note="a" * 1750, split="-")
        for after in ((), ("x" * 3000,)):
            seen = []
            for n in range(len(rows)):
                text, keys = page(long, "a" + "-" * 99, n, after)
                self.assertTrue(keys)
                for key in keys:
                    self.assertIn(f"Row {key[2:]} ", text)
                seen.extend(keys)
                if len(seen) >= len(rows):
                    break
            self.assertEqual(seen, [f"e:{n}" for n in range(30)])

    def test_a_host_reload_does_not_allow_another_closure_or_receiver(self):
        from dataclasses import replace
        from importlib import reload
        from unittest.mock import patch
        from apps.discord_bot.sheet import weapon_list_views
        from engine.discord import picker
        original = picker.HOSTS["weapons"]
        reload(weapon_list_views)
        self.assertTrue(picker._same(original, picker.HOSTS["weapons"]))

        def make(value):
            return lambda *args: value

        class Receiver:
            def take(self):
                return self

        for one, two in ((make(1), make(2)), (Receiver().take, Receiver().take)):
            with self.subTest(callback=one), patch.dict(picker.HOSTS, clear=True):
                first = picker.host(replace(original, take=one))
                picker.host(first)
                with self.assertRaises(ValueError):
                    picker.host(replace(original, take=two))
                self.assertIs(picker.HOSTS["weapons"], first)

    def test_every_page_of_a_bilingual_search_opens(self):
        """Astra 1: English and Chinese together, modern weapons on, a search for "r": every Next is drawn through
        Discord's own limits (tests/fakes.py runs preflight on each edit), down to the last page."""
        self.modern()
        self.language("both")
        for words in ("r", " ".join(["r"] * 47)):      # a short search, and the longest the form takes
            pick = self.question()
            self.submit(self.form(pick), words)
            pages = 1
            while (nxt := self.labelled(pick, "Next")) is not None and not nxt.disabled:
                i = self.it()
                self.arun(nxt.callback(i))
                self.assertLessEqual(len(self.said(i)[0]), 2000)
                pages += 1
            self.assertGreaterEqual(pages, 3)

    def test_a_search_splits_words_as_the_weapons_list_did(self):
        """Astra 3, Opus 5b: punctuation separates words and an id matches with its underscores or spaces; a search
        within a kind says so."""
        for words, name in (("tommy-gun", "Thompson"), ("knife,large", "Knife, large"), (".38", ".38 automatic"),
                            ("revolver_45", ".45 revolver"), ("revolver 45", ".45 revolver")):
            self.assertIn(name, self.sheet(words=words)[0], words)
        pick = self.question()
        self.submit(self.form(pick), "tommy-gun")
        self.assertIn("Thompson · needs Submachine Gun", pick.text())
        self.assertIn("found for “38” in Handguns.", self.sheet(category="handgun", words="38")[0])
        self.language("zh")
        self.assertIn("在手枪中找到", self.sheet(category="handgun", words="38")[0])

    def test_a_search_for_a_modern_weapon_in_a_period_game_says_why(self):
        """Opus 1a/c, Astra 3: nothing found because the weapon is modern and the campaign is not: the old sentence,
        in both languages; a card whose weapon went that way says so too. Weapons not offered are never listed."""
        from engine.text.i18n import render
        text, view = self.sheet(words="minigun")
        self.assertIn("Nothing matches “minigun”.\n" + render("fx17b2_modern", "en"), text)
        self.assertNotIn("e:minigun", [o.value for b in view.children for o in getattr(b, "options", ())])
        pick = self.question()
        self.submit(self.form(pick), "glock")
        self.assertIn(render("fx17b2_modern", "en"), pick.text())
        self.assertIn("Nothing matches “zzz”.", self.sheet(words="zzz")[0])
        self.assertNotIn(render("fx17b2_modern", "en"), self.sheet(words="zzz")[0])
        self.modern()
        _, card = self.sheet(entry="glock_17", words="glock")
        self.modern(False)
        i = self.it()
        self.arun(card.children[0].callback(i))
        self.assertIn("That entry is no longer on the list.\n" + render("fx17b2_modern", "en"), self.said(i)[0])
        self.assertEqual(self.said(i)[0].count(render("fx17b2_modern", "en")), 1)
        self.language("zh")
        self.assertIn(render("fx17b2_modern", "zh"), self.sheet(words="minigun")[0])

    def test_separators_alone_are_not_a_blank_filter(self):
        text, view = self.sheet(words="...")
        self.assertIn("Nothing matches “...”", text)
        self.assertFalse(any(o.value.startswith("e:") for b in view.children for o in getattr(b, "options", ())))

    def test_section_forms_refuse_an_intervening_editor_write(self):
        from engine.discord import sheets
        from tests.fakes import set_input
        from cocbot.characters.sheet_edit import SheetRestService
        from cocbot.pulp.service import PulpService
        with self.conn() as tx:
            svc = SheetRestService(tx)
            gun = svc.add_weapon(ALICE, self.ada_id, name="Oak", skill="Brawl")
            svc.set_gear(ALICE, self.ada_id, "Rope\nMap")
            svc.set_backstory(ALICE, self.ada_id, {"possessions": "Letter"})
            PulpService(tx).add_talent(ALICE, self.ada_id, "gadget", "pulp", "award")
        opened = []
        for key, row in (("weapons", gun.id), ("gear", 2), ("possessions", 1), ("talents", 1)):
            with self.subTest(key):
                place = sheets.Place("story", key, row=row)
                _, view = sheets._draw(self.it(), self.ada_id, "rows", place=place)
                i = self.it()
                edit = self.labelled(view, "Edit")
                self.assertFalse(edit.disabled)
                self.arun(edit.callback(i))
                form = i.response.calls[0][1][0]
                set_input(form.children[0].component, "Changed")
                opened.append((key, form))
        with self.conn() as tx:
            svc = SheetRestService(tx)
            svc.set_gear(ALICE, self.ada_id, "Map\nRope")
        for key, form in opened:
            with self.subTest(key):
                submit = self.it(modal=True)
                self.arun(form.on_submit(submit))
                self.assertIn("changed", self.said(submit)[0].lower())
                self.assertFalse(self.q("SELECT request FROM receipts WHERE request=?", str(submit.id)))

    def test_keeper_sections_stay_read_only_after_restart(self):
        from engine.discord import controls, sheet_open, sheets
        from cocbot.characters.sheet_edit import SheetRestService
        from cocbot.pulp.service import PulpService
        with self.conn() as tx:
            svc = SheetRestService(tx)
            svc.add_weapon(ALICE, self.ada_id, name="Oak", skill="Brawl")
            svc.set_gear(ALICE, self.ada_id, "Rope")
            svc.set_backstory(ALICE, self.ada_id, {"possessions": "Letter"})
            PulpService(tx).add_talent(ALICE, self.ada_id, "gadget", "pulp", "award")
        for key in ("weapons", "gear", "possessions", "talents"):
            with self.subTest(key):
                i = self.it(KEEPER)
                _, view = sheets._draw(i, self.ada_id, "rows", place=sheets.Place("story", key), campaign=self.cid)
                menu = view.children[0]
                i.data = {"component_type": 3, "values": [menu.options[0].value]}
                self.arun(sheet_open.restore(i, controls.bare(menu.custom_id)))
                _, recovered, _ = self.said(i)
                for page in (view, recovered):
                    self.assertEqual([b.label for b in page.children if hasattr(b, "label")], ["View sheet"])
                self.assertTrue(recovered.children[0].options[0].default)

    def test_type_it_keeps_the_channel_of_the_list(self):
        from tests.fakes import set_input
        _, listing = self.sheet()
        i = self.it()
        self.arun(self.labelled(listing, "Type it").callback(i))
        form = i.response.calls[0][1][0]
        for label, value in zip(form.children, ("Oak", "Brawl", "1D6")):
            set_input(label.component, value)
        wrong = self.it(channel=play.LOUNGE, modal=True)
        self.assertFalse(self.arun(form.interaction_check(wrong)))
        self.assertIn("original channel", self.said(wrong)[0])
        self.assertFalse(self.q("SELECT name FROM investigator_weapons WHERE name='Oak'"))
        right = self.it(modal=True)
        self.assertTrue(self.arun(form.interaction_check(right)))
        self.arun(form.on_submit(right))
        self.assertEqual(self.q("SELECT name FROM investigator_weapons WHERE name='Oak'"), [("Oak",)])

    def test_expired_search_does_not_claim_a_restart_or_ask_twice(self):
        from datetime import timedelta
        from engine.discord import controls, picker
        for lang, retry, restart in (("en", "Search again.", "restarted"), ("zh", "请重新搜索。", "重启")):
            self.language(lang)
            form = self.form(self.sheet(words="knife")[1])
            for old in (False, True):
                i = self.it(modal=True)
                i.message.created_at = self.bot.started_at + timedelta(seconds=-1 if old else 1)
                self.arun(picker.restore(i, controls.bare(form.custom_id)))
                text = self.said(i)[0]
                self.assertEqual(restart in text, old, text)
                self.assertEqual(text.count(retry), 1)
                self.assertIn("were not applied" if lang == "en" else "没有生效", text)
            clear = self.it()
            clear.data = {"component_type": 2}
            clear.message.created_at = self.bot.started_at + timedelta(seconds=1)
            button = self.labelled(self.sheet(words="knife")[1], "Clear search", "清除搜索")
            self.arun(picker.restore(clear, controls.bare(button.custom_id)))
            self.assertNotIn(restart, self.said(clear)[0])

    def test_each_way_back_says_where_it_goes(self):
        """Opus 1b and 2, Astra 6: the question's list goes Back to its question; the weapons page's list and card go
        Back to the weapons page and offer Type it, the page's own form for a weapon the list lacks."""
        pick = self.question()
        self.assertEqual(pick.children[-1].label, "Back")
        text, listing = self.sheet()
        self.assertEqual([b.label for b in listing.children[-2:]], ["Type it", "Back to the weapons page"])
        typed = self.it()
        self.arun(self.labelled(listing, "Type it").callback(typed))
        self.assertEqual(typed.response.calls[0][0], "send_modal")
        back = self.it()
        self.arun(self.labelled(listing, "Back to the weapons page").callback(back))
        self.assertIsNotNone(back.response.calls[0][2]["embed"])            # the weapons page itself
        self.assertEqual(self.sheet(entry="knife_large")[1].children[-1].label, "Back to the weapons page")
        self.language("zh")
        self.assertEqual(self.sheet()[1].children[-1].label, "返回武器页")
        question = self.question()
        self.assertEqual(question.children[-1].label, "返回")
        self.assertIn("武器列表中使用手枪的武器", question.text())      # the skill's own name, not the words typed

    def test_the_question_answers_only_where_it_was_asked(self):
        """Astra 2: a press from another channel is refused privately: no dice, no roll, no offer; the question still
        works where it was asked."""
        pick = self.question()
        wrong = self.it(channel=play.LOUNGE)
        self.assertFalse(self.arun(pick.interaction_check(wrong)))
        text, _, kind = self.said(wrong)
        self.assertIn("original channel", text)
        self.assertTrue(wrong.response.calls[-1][2]["ephemeral"])
        self.assertEqual((self.rolls(), wrong.followup.calls), (0, []))
        pick.list_select._values = ["e:revolver_45"]
        play.feed(4, 2)
        self.arun(pick.list_select.callback(play.it(ALICE, TABLE)))
        self.assertEqual(self.rolls(), 1)

    def test_a_late_search_leaves_an_answered_question_alone(self):
        """Astra 4: a search form submitted after the question was answered, or after it ended, is refused privately;
        the result on screen is not drawn over."""
        pick = self.question()
        form = self.form(pick)
        pick.list_select._values = ["e:revolver_45"]
        play.feed(4, 2)
        self.arun(pick.list_select.callback(play.it(ALICE, TABLE)))
        late = self.submit(form, "knife")
        text, _, kind = self.said(late)
        self.assertEqual(kind, "send_message")
        self.assertIn("has been used already", text)
        pick = self.question()
        form = self.form(pick)
        pick.stop()                                                          # its time ran out
        text, _, kind = self.said(self.submit(form, "knife"))
        self.assertEqual((kind, "expired" in text), ("send_message", True))
        self.assertEqual(self.rolls(), 1)

    def test_saved_controls_cannot_revive_an_ended_question(self):
        for answered in (False, True):
            pick = self.question()
            select, back, main = pick.list_select, pick.children[-1], pick.select
            select._values = ["e:auto_22"]
            if answered:
                play.feed(4, 2)
                self.arun(select.callback(self.it()))
                select._values = ["e:gone"]       # used even before a stale-entry redraw
            else:
                pick.stop()
            for callback in (select.callback, back.callback, main.callback, pick._none):
                with self.subTest(answered=answered, callback=callback):
                    i = self.it()
                    self.arun(callback(i))
                    self.assertEqual(self.said(i)[2], "send_message")
                    self.assertTrue(i.response.calls[-1][2]["ephemeral"])
                    self.assertIn("used already" if answered else "expired", self.said(i)[0])
            self.assertEqual(self.rolls(), int(answered))

    def test_search_refused_elsewhere_survives_but_back_closes_the_list(self):
        pick = self.question()
        form = self.form(pick)
        wrong = self.it(channel=play.LOUNGE, modal=True)
        self.arun(form._scheduled_task(wrong, [], {}))
        self.assertIn("original channel", self.said(wrong)[0])
        self.assertFalse(form.is_finished())
        self.arun(pick.children[-1].callback(self.it()))
        late = self.submit(form, "colt")
        self.assertEqual(self.said(late)[2], "send_message")
        self.assertTrue(late.response.calls[-1][2]["ephemeral"])
        self.assertIn("were not applied", self.said(late)[0])
        self.assertEqual((pick.mode, pick.spot.words), ("main", ""))

    def test_add_to_sheet_twice_on_one_card_adds_one_weapon(self):
        """Opus 3: a double press of Add to sheet: the second answers that it was used; one knife on the sheet. A new
        card from the list can still add another on purpose."""
        from cocbot.characters.sheet_values import load_weapons
        _, card = self.sheet(entry="knife_large")
        first, second = self.it(), self.it()
        self.arun(card.children[0].callback(first))
        self.arun(card.children[0].callback(second))
        self.assertIn("has been used already", self.said(second)[0])
        knives = lambda: sum(w.name == "Knife, large (machete)" for w in load_weapons(self.reader, self.ada_id))
        self.assertEqual(knives(), 1)
        self.arun(self.sheet(entry="knife_large")[1].children[0].callback(self.it()))
        self.assertEqual(knives(), 2)

    def test_the_weapons_page_writes_against_the_cards_revision(self):
        """Opus 4: the host's take is told the revision the card was drawn at, so the sheet's own guard refuses a
        stale one."""
        from apps.discord_bot.sheet import weapon_list_views as host
        from engine.errors import StaleScreen
        from engine.storage.one_tx import one_tx
        from engine.table.records import Viewer
        with self.conn() as c, one_tx(c) as tx:
            revision = host._revision(tx, self.ada_id)
            with self.assertRaises(StaleScreen):
                host._take(tx, Viewer(str(ALICE), self.ada_id, "en"), "knife_large", "take", revision - 1)

    def test_an_add_that_cannot_work_is_greyed_with_its_reason(self):
        """Astra 6: a full weapons list, or an archived investigator: Add to sheet greyed, the reason on the card."""
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_edit import SheetRestService, WEAPONS_MAX
        from engine.discord import picker
        with self.conn() as c:
            for n in range(WEAPONS_MAX):
                SheetRestService(c).add_weapon(ALICE, self.ada_id, name=f"Cane {n}", skill="Brawl", damage="1D6")
        text, card = self.sheet(entry="knife_large")
        self.assertTrue(card.children[0].disabled)
        self.assertIn(f"⚠️ A sheet holds at most {WEAPONS_MAX} weapons: remove one first.", text)
        back = self.it()
        self.arun(self.labelled(card, "Back to the list").callback(back))
        listing, view, _ = self.said(back)
        self.assertTrue(self.labelled(view, "Type it").disabled)
        self.assertIn(f"⚠️ A sheet holds at most {WEAPONS_MAX} weapons: remove one first.", listing)
        with self.conn() as c:
            cleo = InvestigatorService(c).create(ALICE, "Cleo", ruleset="pulp").id
            InvestigatorService(c).archive(ALICE, cleo)
        text, card = picker._draw(self.it(), cleo, picker.Spot("weapons", entry="knife_large"))
        self.assertTrue(card.children[0].disabled)
        self.assertIn(f"⚠️ Restore with `/character restore investigator:{cleo}`.", text)
        self.language("zh")
        listing, view = picker._draw(self.it(), cleo, picker.Spot("weapons"))
        self.assertTrue(self.labelled(view, "手动输入").disabled)
        self.assertIn(f"⚠️ 用 `/character restore investigator:{cleo}` 恢复角色卡。", listing)

    def test_a_card_drawn_in_one_language_and_taken_in_another_is_drawn_again(self):
        """Opus 6d: the card changed (the reader's language) between the card and Add: nothing added, the card as it
        is now."""
        from cocbot.characters.sheet_values import load_weapons
        _, card = self.sheet(entry="knife_large")
        before = len(load_weapons(self.reader, self.ada_id))
        self.language("zh")
        i = self.it()
        self.arun(card.children[0].callback(i))
        self.assertTrue(self.said(i)[0].startswith("内容有变动。请查看新的详情。\n**武器列表"), self.said(i)[0])
        self.assertEqual(len(load_weapons(self.reader, self.ada_id)), before)
