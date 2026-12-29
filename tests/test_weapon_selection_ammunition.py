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

    def menu(self, skill="Handgun", channel=TABLE, target=None, **options):
        it = play.it(ALICE, channel)
        it.client = self.bot
        if target:
            it.channel = target
        self.arun(self.bot.tree.get_command("check").callback(it, skill, **options))
        return it.response.calls[0][2]["view"]

    def hit(self, item, value=None, *, actor=ALICE, channel=TABLE, restart=True, edit=None, dice=(2, 3), target=None):
        from types import SimpleNamespace as Box
        import discord
        from engine.discord import attacks, controls, recovery
        if item.view:
            controls.prepare(item.view)
        card = Box(id=123, flags=Box(ephemeral=True), components=[Box(children=[item])])
        it = play.it(actor, channel, message=card)
        if target:
            it.channel = target
        it.client, it.type = self.bot, discord.InteractionType.component
        it.data = dict(custom_id=item.custom_id, component_type=item.type.value)
        if hasattr(item, "options"):
            item._values = it.data["values"] = [value or item.options[0].value]
        if edit:
            original = it.response.edit_message

            async def during_edit(**fields):
                await edit(**fields)
                return await original(**fields)

            it.response.edit_message = during_edit
        play.feed(*dice)
        custom = controls.bare(item.custom_id)
        if not restart:
            self.arun(item.callback(it))
        elif route := recovery.route(custom):
            self.arun(recovery._recover(it, route.answer, custom))
        else:
            from apps.discord_bot.recovery import dead_buttons
            from datetime import datetime, timezone
            card.created_at = datetime(2020, 1, 1, tzinfo=timezone.utc)
            it.data["custom_id"] = custom
            self.arun(dead_buttons.answer(self.bot, it))
        return it

    def party(self):
        cog = self.keeper_cog
        it = play.it(KEEPER, TABLE)
        self.arun(cog.app_command.get_command("party").callback(cog, it, "Handgun"))
        readout = it.response.calls[0][2]["view"]
        readout.picked = [self.ada_id]
        return self.press(readout.picked_button, KEEPER).response.calls[0][2]["view"]

    def load_gun(self):
        self.reader.execute("UPDATE investigator_weapons SET ammo='4'")
        self.reader.commit()

    def test_weapon_menu_posts_the_roll_once_in_its_thread_or_privately_when_hidden(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        from engine.table.results import post_id
        from tests.fakes import fake_thread
        self.load_gun()
        thread = fake_thread(TABLE + 12, TABLE)
        posted = SimpleNamespace(id=912, channel=thread, flags=SimpleNamespace(ephemeral=False))
        thread.send = AsyncMock(return_value=posted)
        pick = self.menu(channel=thread.id, target=thread)
        press = self.hit(pick.select, channel=thread.id, target=thread)
        thread.send.assert_awaited_once()
        options = thread.send.await_args.kwargs
        self.assertNotIn("reference", options)
        self.assertNotIn("ephemeral", options)
        self.assertIn("Handgun", options["embed"].title)
        self.assertTrue(any("damage" in b.label.lower() for b in options["view"].children))
        self.assertEqual(post_id(self.reader, 1, str(thread.id)), "912")
        self.assertFalse(press.followup.calls)
        lounge = SimpleNamespace(id=play.LOUNGE, send=AsyncMock())
        pick = self.menu(channel=lounge.id, target=lounge, hidden=True)
        hidden = self.hit(pick.select, channel=lounge.id, target=lounge, restart=False)
        lounge.send.assert_not_awaited()
        (_, result), = hidden.followup.calls
        self.assertTrue(result["ephemeral"])
        self.assertIn("Handgun", result["embed"].title)
        self.assertIsNone(post_id(self.reader, 2, str(lounge.id)))

    def test_only_a_forbidden_weapon_post_falls_back(self):
        import discord
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        self.load_gun()
        for status in (403, 400):
            error = discord.HTTPException(SimpleNamespace(status=status, reason="refused"), "offline")
            channel = SimpleNamespace(id=TABLE, send=AsyncMock(side_effect=error))
            press = self.hit(self.menu().select, target=channel)
            channel.send.assert_awaited_once()
            (args, options), = press.followup.calls
            if status == 403:
                self.assertFalse(options.get("ephemeral"))
                self.assertIs(options["embed"], channel.send.await_args.kwargs["embed"])
                self.assertIs(options["view"], channel.send.await_args.kwargs["view"])
            else:
                self.assertTrue(options["ephemeral"])
                self.assertIn("/rolls roll:2", args[0])

    def test_interruption_before_and_after_pick_commit(self):
        from unittest.mock import patch
        from cocbot import combat_ammo
        self.load_gun()
        item = self.menu().select
        self.assertTrue(self.hit(item, actor=KEEPER).response.calls[0][2]["ephemeral"])
        self.assertFalse(self.q("SELECT roll_id FROM rolls"))
        with patch.object(combat_ammo, "take_round", side_effect=RuntimeError("interrupted")):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                self.hit(item, restart=False)
        self.assertEqual(self.q("SELECT status FROM question_records WHERE kind='attack.option'"), [("open",)])
        self.assertFalse(self.q("SELECT roll_id FROM rolls"))

        from engine.errors import InvalidState
        with patch.object(combat_ammo, "take_round", side_effect=InvalidState("changed")):
            refused = self.hit(item, restart=False)
        self.assertTrue(refused.response.calls[0][2]["ephemeral"])
        self.assertFalse(self.q("SELECT roll_id FROM rolls"))

        async def interrupted(**kw):
            raise OSError("lost after commit")

        self.hit(item, edit=interrupted)
        self.assertIn("/rolls roll:1", play.text_of(self.hit(item).response.calls[0]))
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons"), [("3",)])
        self.assertEqual(self.q("SELECT roll_id, ammo_before, ammo_after FROM combat_picks"), [(1, 4, 3)])

    def test_read_failure_before_outer_commit_keeps_pick_open(self):
        from unittest.mock import patch
        from cocbot.pulp.roll_talent_service import RollTalentService
        from engine.storage.requests import current
        self.load_gun()
        item = self.menu().select
        attempts = []

        def fail_read(number):
            attempts.append(current.get())
            raise OSError("read failed")

        def last_write(service, roll, user):
            service.rolls._get = fail_read  # the next read follows the roll block

        with patch.object(RollTalentService, "_psychic_line", last_write):
            failed = self.hit(item)
        self.assertIn("Nothing was saved", str(failed.response.calls))
        self.assertTrue(failed.response.calls[0][2]["ephemeral"])
        self.assertNotIn("/rolls", str(failed.followup.calls))
        self.assertIsNone(attempts[-1].roll_id)
        self.assertFalse(self.q("SELECT roll_id FROM rolls"))
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons"), [("4",)])
        self.hit(item)
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons"), [("3",)])

    def test_party_send_race_and_stored_slot(self):
        from copy import copy
        from unittest.mock import patch
        self.load_gun()
        prompt = self.party()
        with patch("engine.discord.replies.private", return_value=None):
            self.press(prompt.roll_button)
        player, keeper = play.it(ALICE, TABLE), play.it(KEEPER, TABLE)
        send = player.response.send_message

        async def overlap(*args, **kw):
            await prompt.roll_button.callback(keeper)
            return await send(*args, **kw)

        player.response.send_message = overlap
        self.arun(prompt.roll_button.callback(player))
        self.assertIsNone(keeper.response.calls[0][2].get("view"))
        first = player.response.calls[0][2]["view"]
        # A second live copy of the party post has no local reservation.
        other = copy(prompt)
        other.asking, other.rolled = {}, {}
        second_it = play.it(KEEPER, TABLE)
        self.arun(other._roll(second_it))
        second = second_it.response.calls[0][2]["view"]
        self.hit(first.select)
        lost = self.hit(second.select, actor=KEEPER)
        self.assertIn("/rolls roll:1", play.text_of(lost.response.calls[0]))
        self.assertTrue(lost.response.calls[0][2]["ephemeral"])
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons"), [("3",)])
        self.assertEqual(self.q("SELECT user_id FROM rolls"), [(str(ALICE),)])

    def test_party_deadline_and_revoked_delegate(self):
        from unittest.mock import patch
        from tests.test_keeper_adjust import CAROL
        from cocbot.campaigns.service import CampaignService
        from apps.discord_bot.play.combat.weapon_pick_views import Weapons
        self.load_gun()
        prompt = self.party()
        first = self.press(prompt.roll_button).response.calls[0][2]["view"]
        with patch("engine.discord.attacks.time.time", return_value=first.prompt.ask.snapshot["until"] + 1):
            self.assertIn("expired", play.text_of(self.hit(first.select).response.calls[0]))
            with self.subTest("expired reservation"):
                self.assertIn("view", self.press(prompt.roll_button, KEEPER).response.calls[0][2])
        next_pick = self.press(self.party().roll_button, CAROL).response.calls[0][2]["view"]
        selected = Weapons.selected

        async def revoke(host, *args):
            CampaignService(self.reader).set_assistant(KEEPER, self.cid, CAROL, False)
            await selected(host, *args)

        with patch.object(Weapons, "selected", revoke):
            refused = self.hit(next_pick.select, actor=CAROL)
        self.assertIn("assistant", str(refused.response.calls + refused.followup.calls))
        self.assertFalse(self.q("SELECT roll_id FROM rolls"))
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons"), [("4",)])

    def test_player_can_replace_a_revoked_assistants_menu(self):
        from cocbot.campaigns.service import CampaignService
        self.load_gun()
        party = self.party()
        first = self.press(party.roll_button, rs.CAROL).response.calls[0][2]["view"]
        CampaignService(self.reader).set_assistant(KEEPER, self.cid, rs.CAROL, False)
        replacement = self.press(party.roll_button).response.calls[0][2]["view"]
        self.assertEqual(self.q("SELECT status FROM question_records WHERE question_id=?",
                                first.prompt.ask.key), [("stale",)])
        self.hit(replacement.select)
        self.assertEqual(self.q("SELECT user_id FROM rolls"), [(str(ALICE),)])

    def test_party_redraw_after_unlink(self):
        from types import SimpleNamespace
        from cocbot.campaigns.service import CampaignService
        self.load_gun()
        prompt = self.party()
        edits = []

        async def update(**kw):
            edits.append(kw)

        prompt.message = SimpleNamespace(id=500, edit=update)
        view = self.press(prompt.roll_button, KEEPER).response.calls[0][2]["view"]

        async def unlink(**kw):
            CampaignService(self.reader).unlink_channel(KEEPER, self.cid, TABLE)

        with self.assertNoLogs(level="ERROR"):
            it = self.hit(view.select, actor=KEEPER, restart=False, edit=unlink)
        (args, options), = it.followup.calls
        self.assertTrue(options["ephemeral"])
        self.assertIn("Saved, but I couldn’t deliver the result.", args[0])
        self.assertIn(f"<@{ALICE}>", args[0])
        self.assertIn("/rolls roll:1", args[0])
        self.assertEqual(edits, [])
        self.assertEqual(self.q("SELECT roll_id FROM rolls"), [(1,)])

    def revolver_offer(self):
        listing = self.hit(self.menu().select, "list").response.calls[0][2]["view"]
        return self.hit(listing.list_select, "e:revolver_45").followup.calls[-1][1]["view"]

    def shotgun_target(self, channel=TABLE, hidden=False):
        from cocbot import weapon_list as weapons
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_edit import SheetRestService
        with self.conn() as tx:
            InvestigatorService(tx).set_skill(ALICE, self.ada_id, "Rifle/Shotgun", 60)
            SheetRestService(tx).add_weapon(ALICE, self.ada_id,
                                           **weapons.sheet_fields(weapons.get("g12_semi"), "pulp", "en"))
        pick = self.menu("Rifle/Shotgun", channel, shots=2, hidden=hidden)
        target = self.hit(pick.select, channel=channel).followup.calls[-1][1]["view"]
        return pick, target

    SHOTS = (3, 2, 1, 1, 1, 1, 5, 1, 2, 2, 2, 2)

    def test_after_restart_add_and_targets_only_give_directions(self):
        offer = self.revolver_offer()
        _, targets = self.shotgun_target()
        for item, advice in ((offer.yes_button, "sheet"), (targets.same_button, "/check")):
            with self.subTest(advice):
                it = self.hit(item, dice=self.SHOTS)
                self.assertEqual(len(it.response.calls), 1)
                self.assertTrue(it.response.calls[0][2]["ephemeral"])
                self.assertFalse(it.followup.calls)
                text = play.text_of(it.response.calls[0])
                self.assertIn(advice, text)
                if item is offer.yes_button:
                    self.assertIn("/rolls roll:1", text)
        self.assertEqual(self.q("SELECT roll_id FROM rolls"), [(1,)])
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons ORDER BY weapon_id"), [("0",), ("5",)])

    def test_live_add_refuses_a_departed_player(self):
        from cocbot.campaigns.service import CampaignService
        add = self.revolver_offer()
        CampaignService(self.reader).leave(ALICE, self.cid)
        it = self.hit(add.yes_button, restart=False)
        self.assertTrue(it.response.calls[0][2]["ephemeral"])
        self.assertIn("changes nothing", play.text_of(it.response.calls[0]))
        self.assertFalse(self.q("SELECT weapon_id FROM investigator_weapons WHERE name='.45 revolver'"))

    def test_live_add_rechecks_link_after_private_edit(self):
        from cocbot.campaigns.service import CampaignService
        add = self.revolver_offer()

        async def relink(**kw):
            svc = CampaignService(self.reader)
            svc.unlink_channel(KEEPER, self.cid, TABLE)
            svc.link_channel(KEEPER, self.lamp, TABLE, GUILD)
            return True

        it = self.hit(add.yes_button, restart=False, edit=relink)
        self.assertTrue(all(kw.get("ephemeral") for _, kw in it.followup.calls))
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons WHERE name='.45 revolver'"), [("5",)])
        self.assertEqual(self.q("SELECT delivery FROM sheet_outbox WHERE interaction_id=?", str(it.id)),
                         [("private",)])

    def test_lost_hidden_shots_point_to_first_roll(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        import discord
        from tests.fakes import FakeFollowup
        _, targets = self.shotgun_target(play.LOUNGE, True)
        send = FakeFollowup.send
        attempts = []

        async def refuse_once(sender, *args, **kw):
            attempts.append(args)
            if len(attempts) == 1:
                raise discord.HTTPException(SimpleNamespace(status=503, reason="offline"), "failed")
            return await send(sender, *args, **kw)

        with patch.object(FakeFollowup, "send", refuse_once):
            it = self.hit(targets.same_button, channel=play.LOUNGE, restart=False, dice=self.SHOTS)
        self.assertEqual(len(it.followup.calls), 1)
        self.assertTrue(it.followup.calls[0][1]["ephemeral"])
        code = self.q("SELECT shown_id FROM tests WHERE test_id=1")[0][0]
        self.assertIn(f"/rolls code:{code}", str(it.followup.calls))
        self.assertEqual(self.q("SELECT roll_id FROM rolls ORDER BY roll_id"), [(1,), (2,)])
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons WHERE name LIKE '12-gauge%'"), [("3",)])

    def test_hidden_handoffs_and_saved_reload(self):
        channel = play.LOUNGE

        def press(item, value=None, **kw):
            it = self.hit(item, value, channel=channel, **kw)
            self.assertTrue(all(opts.get("ephemeral") for _, opts in it.followup.calls), it.followup.calls)
            self.assertTrue(all(kind == "edit_message" or opts.get("ephemeral")
                                for kind, _, opts in it.response.calls))
            return it

        def private_rows():
            rows = self.q("SELECT delivery FROM sheet_outbox WHERE interaction_id IS NOT NULL")
            self.assertTrue(rows)
            self.assertTrue(all(row[0] in ("private", "quiet") for row in rows), rows)
            return len(rows)

        pick = self.menu(channel=channel, hidden=True)
        reload = press(pick.select).followup.calls[-1][1]["view"].reload_button
        load = press(reload).response.calls[0][2]["view"].children[0]
        wrong = self.hit(load)
        self.assertIn("original channel", play.text_of(wrong.response.calls[0]))
        with self.subTest("older Reload"):
            again = press(reload)
            self.assertIn("Full", again.response.calls[0][2]["view"].children[0].label)
        with self.subTest("load privately"):
            press(load)
            private_rows()
        count = len(self.q("SELECT delivery FROM sheet_outbox WHERE interaction_id IS NOT NULL"))
        with self.subTest("repeat"):
            self.assertIn("0 → 6", play.text_of(press(load).response.calls[0]))
            self.assertEqual(private_rows(), count)
        pick = self.menu(channel=channel, hidden=True)
        listing = press(pick.select, "list").response.calls[0][2]["view"]
        add = press(listing.list_select, "e:revolver_45").followup.calls[-1][1]["view"]
        with self.subTest("add privately"):
            press(add.yes_button, restart=False)
            self.assertGreater(private_rows(), count)
        count = len(self.q("SELECT delivery FROM sheet_outbox WHERE interaction_id IS NOT NULL"))
        pick, target = self.shotgun_target(channel, True)
        press(target.same_button, restart=False, dice=self.SHOTS)
        self.assertGreater(private_rows(), count)
        self.assertEqual(self.q("SELECT test_id FROM question_records WHERE question_id=?", pick.prompt.ask.key),
                         [(2,)])
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons WHERE name LIKE '12-gauge%'"), [("3",)])

    def test_stale_press_restores_current_page_after_lost_edit(self):
        self.load_gun()
        original = self.menu().select
        listing = self.hit(original, "list").response.calls[0][2]["view"]

        async def lost(**kw):
            raise OSError("lost edit")

        with self.subTest("fallback"):
            current = self.hit(original, edit=lost)
            self.assertFalse(self.q("SELECT roll_id FROM rolls"))
            self.assertTrue(current.response.calls[0][2]["ephemeral"])
            self.assertEqual(current.response.calls[0][2]["view"].mode, "list")
        # Returning to the first stage must not authorize its older copy.
        self.hit(listing.back_button)
        redrawn = self.hit(original)
        self.assertFalse(self.q("SELECT roll_id FROM rolls"))
        self.assertIn("Which weapon", play.text_of(redrawn.response.calls[0]))

    def test_list_value_must_match_before_removing_prefix(self):
        listing = self.hit(self.menu().select, "list").response.calls[0][2]["view"]
        rejected = self.hit(listing.list_select, "XXrevolver_45")
        self.assertFalse(self.q("SELECT roll_id FROM rolls"))
        self.assertTrue(rejected.response.calls[0][2]["ephemeral"])
        self.hit(listing.list_select, "e:revolver_45")
        self.assertEqual(self.q("SELECT roll_id FROM rolls"), [(1,)])

    def test_rename_does_not_change_the_roller(self):
        listing = self.hit(self.menu().select, "list").response.calls[0][2]["view"]
        self.reader.execute("UPDATE characters SET name='Aria' WHERE character_id=?", (self.ada_id,))
        self.reader.commit()
        self.hit(listing.list_select, "e:revolver_45", restart=False)
        self.assertEqual(self.q("SELECT investigator_name FROM rolls"), [("Aria",)])

    def test_full_and_undersized_reload(self):
        from cocbot.characters.sheet_edit import SheetRestService
        from engine.errors import CharacterError
        self.reader.execute("UPDATE investigator_weapons SET ammo='2', ammo_capacity=NULL, attacks='1 (3)'")
        self.reader.commit()
        view = self.menu(shots=3)
        offer = self.hit(view.select).followup.calls[-1][1]["view"]
        it = play.it(ALICE, TABLE)
        it.client = self.bot
        form = self.hit(offer.reload_button).response.calls[0][1][0]
        form.size._value = "1"
        self.arun(form.on_submit(it))
        with self.subTest("size"):
            self.assertIn("already 2 rounds", play.text_of(it.response.calls[0]))
            self.assertTrue(it.response.calls[0][2]["ephemeral"])
        wid, = self.q("SELECT weapon_id FROM investigator_weapons")[0]
        with self.subTest("writer"), self.assertRaises(CharacterError):
            SheetRestService(self.reader).reload_weapon(ALICE, self.ada_id, wid, 1)
        self.reader.execute("UPDATE investigator_weapons SET ammo_capacity=2, ammo='2'")
        self.reader.commit()
        refusal = self.hit(self.menu(shots=3).select).followup.calls[-1]
        self.assertTrue(refusal[1]["view"].reload_button.disabled)
        self.assertNotIn("Press **Reload**", str(refusal))
        self.assertIn("fewer", str(refusal))

    def test_prior_list_page_cannot_select_after_a_turn(self):
        pick = self.menu()
        listing = self.hit(pick.select, "list").response.calls[0][2]["view"]
        search = next(b for b in listing.children if getattr(b, "label", "") == "Search")
        form = self.hit(search).response.calls[0][1][0]
        form.words._value = "a"
        it = play.it(ALICE, TABLE)
        it.client = self.bot
        self.arun(form.on_submit(it))
        page = it.response.calls[0][2]["view"]
        next_page = next(b for b in page.children if getattr(b, "label", "") == "Next")
        self.hit(next_page)
        stale = self.hit(page.list_select)
        self.assertEqual(stale.response.calls[0][0], "edit_message")
        self.assertEqual(stale.response.calls[0][2]["view"].spot.page, 1)
        self.assertFalse(self.q("SELECT roll_id FROM rolls"))

    def test_queued_pick_loses_the_link_during_the_private_edit(self):
        import asyncio
        from types import SimpleNamespace
        from cocbot.campaigns.service import CampaignService
        from engine.discord import delivery
        view = self.ask("Handgun")
        self.press(view.select, value="none")
        press = play.it(ALICE, TABLE, message=SimpleNamespace(id=819, flags=SimpleNamespace(ephemeral=True)))
        press.client = self.bot
        edits = []

        async def moved(**fields):
            edits.append(fields)
            with self.conn() as tx:
                CampaignService(tx).unlink_channel(KEEPER, self.cid, TABLE)

        async def run():
            press.edit_original_response = moved
            async with delivery.edit_lock(self.db, TABLE, 819):
                task = asyncio.create_task(view.none_button.callback(press))
                await asyncio.sleep(0)
                self.assertEqual(press.response.calls[0][0], "defer")
            await task

        play.feed(1, 4)
        self.arun(run())
        self.assertIsNone(edits[0]["view"])
        self.assertEqual(self.q("SELECT roll_id FROM rolls"), [(1,)])
        self.assertEqual(len(press.followup.calls), 1)
        words, kwargs = press.followup.calls[0]
        self.assertTrue(kwargs.get("ephemeral"))
        self.assertIn("/rolls roll:1", str(words))

    def test_reload_rejects_an_intervening_ammo_edit(self):
        pick = self.ask("Handgun")
        offer = self.press(pick.select, ALICE, pick.select.options[0].value).followup.calls[-1][1]["view"]
        menu = self.press(offer.reload_button).response.calls[-1][2]["view"]
        with self.conn() as tx:
            tx.execute("UPDATE investigator_weapons SET ammo='2' WHERE name='.38 revolver'")
            tx.commit()
        refused = self.hit(menu.children[0]).response.calls[-1]
        self.assertIn("2", play.text_of(refused))
        self.assertIn("/check", play.text_of(refused))
        self.assertIsNone(refused[2].get("view"))
        self.assertEqual(self.q("SELECT status FROM question_records WHERE kind='attack.action'"), [("stale",)])
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons WHERE name='.38 revolver'"), [("2",)])

    def test_reload_rolls_back_if_receipt_cannot_be_saved(self):
        offer = self.hit(self.menu().select).followup.calls[-1][1]["view"]
        load = self.hit(offer.reload_button).response.calls[0][2]["view"].children[0]
        with self.reader:
            self.reader.execute("CREATE TRIGGER miss BEFORE UPDATE OF snapshot ON question_records "
                                "BEGIN SELECT RAISE(IGNORE); END")
        self.hit(load)
        self.assertEqual(self.q("SELECT ammo FROM investigator_weapons"), [("0",)])
        self.assertEqual(self.q("SELECT status FROM question_records WHERE kind='attack.action'"), [("open",)])
        self.reader.execute("DROP TRIGGER miss")
        self.hit(load)
        self.assertIn("0 → 6", play.text_of(self.hit(load).response.calls[0]))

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
        self.assertEqual(gone.response.calls[0][0], "edit_message")
        self.assertIsNone(gone.response.calls[0][2]["view"])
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
        resumed = self.hit(pick.list_select, "e:modern_g12_pump")
        self.assertEqual(resumed.response.calls[0][0], "edit_message")
        self.assertIn("Something changed", play.text_of(resumed.response.calls[0]))
        self.assertNotIn("e:modern_g12_pump", [o.value for o in resumed.response.calls[0][2]["view"].list_select.options])
        CampaignService(self.reader).set_rules(KEEPER, self.cid, modern_game=True)
        pick = self.ask("Rifle/Shotgun")
        self.press(pick.select, value="list")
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
        self.assertIn("Ada", play.text_of(refused.response.calls[0]))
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
        from tests.fakes import visible_reply
        kind, args, kw = visible_reply(i) if i.response.calls[-1][0] == 'defer' else i.response.calls[-1]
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
        from engine.discord import picker, pick_listing, sheets
        from engine.table import contracts as c
        rows = tuple(c.Entry(str(n), f"Row {n} " + "a" * 70, "a") for n in range(30))
        warning = ("Something changed. Check the new details. / 内容有变动。请查看新的详情。",)

        def page(picks, words, number=0, after=()):
            view = sheets.Controls(self.it())
            lines, _ = pick_listing.listing(view, picks, picker.Spot(page=number, words=words), "both", title="My items",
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
        from engine.discord import sheets, sheet_viewer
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
                place = sheet_viewer.Place("story", key, row=row)
                _, view = sheets.draw(self.it(), self.ada_id, "rows", place=place)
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
        from engine.discord import controls, sheet_open, sheets, sheet_viewer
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
                _, view = sheets.draw(i, self.ada_id, "rows", place=sheet_viewer.Place("story", key), campaign=self.cid)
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
