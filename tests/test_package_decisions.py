"""Competing private copies of the experience package menu and its prompts."""
import asyncio
import random
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from cocbot.campaigns import questions
from cocbot.campaigns.service import CampaignService
from cocbot.characters.experience import ExperienceService
from cocbot.characters.service import InvestigatorService
from cocbot.occupations.choices import load_package_points
from cocbot.occupations.service import CreationService
from engine.rolling import dice
from engine.storage.connection import get_conn
from tests.helpers import prepared_db
from tests.test_experience_packages import ALICE, FULL, HAVE_DISCORD

if HAVE_DISCORD:
    import discord
    from apps.discord_bot.recovery import dead_buttons, screen_recovery
    from engine.discord import step_place, open_build
    from engine.storage import builds
    from engine.storage.one_tx import one_tx
    from apps.discord_bot.creation.creation_views import render_step
    from apps.discord_bot.posts.panels import Ctx
    from apps.discord_bot.recovery.question_recovery import recover
    from engine.discord.controls import bare
    from tests.fakes import as_discord, fake_interaction, set_input, visible_reply

BOW = "firearms__crossbow"


async def press(callback, *args, channel=901):
    it = fake_interaction(int(ALICE))
    it.channel_id = channel
    await as_discord(callback, it, *args)
    kind, args, kw = visible_reply(it)
    if kind == "send_modal":
        return args[0]
    if kw.get("view"):
        return kw["view"]
    assert kw.get("ephemeral")
    return args[0] if args else kw["content"]


async def submit(form, value, believer):
    set_input(form.value, value)
    set_input(form.believer, believer)
    return await press(form.on_submit)


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class PackageDecisions(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.addCleanup(dice.set_rng, dice.current_rng())
        dice.set_rng(random.Random(3))
        self.db, _ = self.enterContext(prepared_db(in_memory=True))
        self.conn = self.enterContext(get_conn(self.db))
        self.service = InvestigatorService(self.conn)
        self.ctx = Ctx(self.db, int(ALICE), 1, "en", 901)

    def start(self, package="police", spent=True, campaign=None):
        name = package + str(getattr(self, "iid", ""))
        self.iid = self.service.create(ALICE, name, "coc7e", age=30, creation_campaign_id=campaign).id
        self.service.set_characteristics(ALICE, self.iid, FULL)
        CreationService(self.conn).set_occupation(ALICE, self.iid, "police_detective")
        xp = ExperienceService(self.conn)
        xp.take(ALICE, self.iid, package)
        if spent:
            xp.allocate(ALICE, self.iid, {"law": 20} if package == "police" else {"handgun": 10})
        return self.menu()

    def menu(self, **state):
        return render_step(self.ctx, self.iid, "allocation", screen="package", **state)[1]

    def inv(self):
        return self.service.get(ALICE, self.iid)

    def copy(self, view):
        item = getattr(view, "box_button", view.children[0])
        return recover(self.db, int(ALICE), 901, "en", custom=bare(item.custom_id))

    async def add(self, view):
        return await press(next(b for b in view.add_buttons if "Firearms" in b.label).callback)

    async def named(self, spent=False):
        return await press((await self.add(self.start("crime", spent))).named, "Crossbow", None, "20")

    async def spend(self, view, key=BOW, value="10", channel=901):
        form = await press(view.box_button.callback)
        label = {"brawl": "Fighting (Brawl)", BOW: "Firearms (Crossbow)",
                 "firearms__arbalest": "Firearms (Arbalest)"}[key]
        line = next((line for line in form.box.default.splitlines() if label in line), label)
        set_input(form.box, f"{line.split(':')[0]}: {value}")
        preview = await press(form.on_submit, channel=channel)
        if isinstance(preview, str) or preview.save_button.disabled:
            return preview
        return await press(preview.save_button.callback, channel=channel)

    async def test_keep_recovers_crossbow_after_expired_spend(self):
        original = await self.named(True)
        menu, _ = self.copy(original)
        prompt = await press(menu.choose, "none")
        kept = await press(prompt.children[1].callback)
        self.assertIn("replaced by a newer", self.copy(original)[1])
        self.assertIn("Crossbow) base 20: 0", (await press(kept.box_button.callback)).box.default)
        self.assertIn("Crossbow) base 20: 0", (await press(self.copy(kept)[0].box_button.callback)).box.default)
        self.assertEqual(load_package_points(self.conn, self.iid), {"handgun": 10})

    async def test_spend_then_edit_leaves_no_pending_definition(self):
        await self.spend(await self.named())
        self.assertEqual(self.inv().skills[BOW], 30)
        await self.spend(self.menu(focus=BOW), value="15")
        self.assertEqual(self.inv().skills[BOW], 35)
        self.assertFalse(self.conn.execute("SELECT 1 FROM questions WHERE status='open'").fetchone())

    async def test_two_mythos_forms_return_both_fields_after_keep_or_save(self):
        menu = self.start()
        for cancel in (True, False):
            prompt = await press(menu.choose, "mythos")
            copy, _ = self.copy(prompt)
            first = await press(prompt.children[0].callback)
            if cancel:
                await press(copy.children[1].callback)
                reason, late, value, belief = "already cancelled", first, "12", "maybe"
            else:
                late = await press(copy.children[0].callback)
                await submit(first, "11", "yes")
                reason, value, belief = "used already", "13", "yes"
            reply = await submit(late, value, belief)
            for word in (reason, value, belief, "This press saved nothing."):
                self.assertIn(word, reply)
        self.assertEqual(self.inv().experience_san, 11)

    async def test_keeper_blocks_live_mythos_change(self):
        service = CampaignService(self.conn)
        cid = service.create("1002", "Masks", guild_id=1).id
        service.set_rules("1002", cid, experience_packages=True)
        menu = self.start(campaign=cid)
        prompt = await press(menu.choose, "mythos")
        form = await press(prompt.children[0].callback)
        service.set_rules("1002", cid, experience_packages=False)
        blocked = await press(prompt.children[0].callback)
        self.assertIn("Masks", blocked)
        self.assertTrue(blocked.startswith("⚠️"))
        self.assertTrue(self.copy(prompt)[0].children[0].disabled)
        reply = await submit(form, "12", "yes")
        for word in ("Masks", "12", "yes", "This press saved nothing."):
            self.assertIn(word, reply)
        drop = await press(menu.choose, "none")
        await press(drop.children[0].callback)
        self.assertIsNone(self.inv().experience_package)

    async def test_restart_during_second_name(self):
        naming = await self.add(await self.named())
        restored, _ = recover(self.db, int(ALICE), 901, "en", custom=bare(naming.back_button.custom_id))
        self.assertIn("Crossbow) base 20: 0", (await press(restored.box_button.callback)).box.default)

    async def test_wrong_channel_spend(self):
        for menu, key in ((self.start(), "brawl"), (await self.named(), BOW)):
            for channel in (900, 902):
                self.assertIn("channel", await self.spend(menu, key, channel=channel))
                self.assertNotIn(key, load_package_points(self.conn, menu.investigator_id))

    async def test_preview_keeps_rejected_entries_until_edit(self):
        menu = await self.named()
        preview = await self.spend(menu, value="999")
        self.assertTrue(preview.save_button.disabled)
        self.assertNotIn(BOW, self.inv().skills)
        form = await press(preview.edit_button.callback)
        self.assertIn("Crossbow) base 20: 999", form.box.default)
        set_input(form.box, "Firearms (Crossbow) base 20: 10")
        ready = await press(form.on_submit)
        await press(ready.save_button.callback)
        self.assertEqual(self.inv().skills[BOW], 30)

    async def test_forwarded_copy_follows_prompt(self):
        old = await self.named(True)
        prompt = await press(old.choose, "none")
        current, text = self.copy(old)
        self.assertIn("replaced by a newer", text)
        self.assertEqual(current.question_id, prompt.question_id)
        self.assertEqual(questions.get(self.conn, old.question_id)["answer"], f"next:{prompt.question_id}")

    async def test_back_closes_even_a_form_already_open(self):
        menu = await self.named()
        copy, _ = self.copy(menu)
        form = await press(copy.box_button.callback)
        await press(menu._back)
        set_input(form.box, "Firearms (Crossbow) base 20: 10")
        self.assertIn("already cancelled", await press(form.on_submit))
        self.assertIn("already cancelled", self.copy(menu)[1])
        self.assertNotIn(BOW, self.inv().skills)

    async def test_reselection_refuses_late_mythos_and_spend(self):
        menu = await self.named()
        copy, _ = self.copy(menu)
        await press(menu.choose, "crime")
        self.assertIn("No changes", self.copy(menu)[1])
        self.assertIn("No changes", await press(copy.choose, "mythos"))
        self.assertIn("No changes", await press(copy.box_button.callback))

    async def test_keep_then_discard_live_and_after_restart(self):
        prompt = await press(self.start().choose, "none")
        copy, _ = self.copy(prompt)
        await press(prompt.children[1].callback)
        text = await press(copy.children[0].callback)
        self.assertIn("already cancelled", text)
        self.assertEqual(text, text.rstrip())
        self.assertIn("already cancelled", self.copy(prompt)[1])
        self.assertEqual((await press(copy.children[1].callback)).current, "police")
        self.assertEqual(load_package_points(self.conn, self.iid), {"law": 20})

    async def test_drop_restores_once_and_retake_uses_cached_roll(self):
        prompt = await press(self.start().choose, "none")
        loss = self.inv().experience_san
        with patch("cocbot.characters.experience._roll", side_effect=AssertionError):
            copy, _ = self.copy(prompt)
            await press(copy.children[0].callback)
            revision = self.inv().rev
            self.assertIn("used already", await press(prompt.children[0].callback))
            self.assertIsNone((await press(prompt.children[1].callback)).current)
            self.assertEqual((self.inv().rev, self.inv().san, self.inv().san_current), (revision, 45, None))
            self.assertFalse(load_package_points(self.conn, self.iid))
            await press(self.menu().choose, "police")
            self.assertEqual(self.inv().experience_san, loss)

    async def test_restart_named_and_stale(self):
        menu = await self.named()
        self.assertIn("Crossbow) base 20: 0", (await press(self.copy(menu)[0].box_button.callback)).box.default)
        self.service.update_bio(ALICE, self.iid, age=31)
        _, text = self.copy(menu)
        for word in ("out of date", "Crossbow", "20"):
            self.assertIn(word, text)

    async def test_direct_mythos(self):
        saved = await submit(await press(self.start(spent=False).choose, "mythos"), "12", "yes")
        self.assertEqual(self.inv().experience_san, 12)
        change = next(b for b in saved.children if getattr(b, "label", "") == "Edit Mythos answer")
        await press(change.callback)  # dismiss, then reopen without changing the selected package
        edit = await press(change.callback)
        self.assertEqual((edit.value.default, edit.believer.default), ("12", "yes"))
        await submit(edit, "12", "no")
        self.assertEqual(self.inv().experience_san, 0)
        self.assertEqual((await press(self.menu()._edit_mythos)).believer.default, "no")

    async def open_mythos_via_gateway(self, *, shared=False, timeout=False):
        from discord.ui.view import ViewStore
        from engine.discord import recovery
        from tests.fakes import source_message

        menu = await self.shared_crime() if shared else self.start(spent=False)
        message = self.message if shared else SimpleNamespace(id=5150, flags=SimpleNamespace(ephemeral=True), created_at=None)
        store = ViewStore(None)
        menu.to_components()
        store.add_view(menu, message.id)
        edits = []

        async def edit(number=message.id, *, view, **fields):
            if shared:
                self.assertIn("<@333>", fields["content"])
                store.remove_message_tracking(number)  # Message.edit before sending the PATCH
            edits.append(view.to_components()[0]["components"][0])
            if timeout and len(edits) == 1:
                raise TimeoutError("Discord applied the edit but its reply was lost")
            store.add_view(view, number)
            return message

        if shared:
            message.edit = edit

        async def pick(custom):
            it = self.interaction(333 if shared else ALICE, message)
            it.client._connection = SimpleNamespace(_view_store=store)
            it.client.dead_press = dead_buttons.catch
            it.type = discord.InteractionType.component
            it.followup.edit_message = edit
            source_message(it, menu, menu.children.index(menu.pick))
            it.data.update(custom_id=custom, values=["mythos"])
            self.assertTrue(recovery.admit(it, gateway=True))
            tasks = []
            store.add_task = tasks.append
            recovery.dispatch_control(it.client, it, gateway=True)
            await asyncio.gather(*tasks, *recovery._TASKS, *dead_buttons._TASKS)
            self.assertEqual(len(it.response.calls), 1)
            if not (shared and timeout and len(edits) == 1):
                self.assertFalse(it.followup.calls)
            return it.response.calls[0]

        old = menu.pick.custom_id
        self.assertEqual((await pick(old))[0], "send_modal")
        new = edits[0]["custom_id"]
        self.assertNotEqual(new, old)
        self.assertEqual(new.rsplit(":", 1)[0], old.rsplit(":", 1)[0])
        self.assertEqual([o["value"] for o in edits[0]["options"] if o.get("default")],
                         ["crime" if shared else "police"])
        return pick, old, new, edits

    async def test_gateway_repeat_mythos_on_redrawn_menu(self):
        pick, _, new, edits = await self.open_mythos_via_gateway()
        self.assertEqual((await pick(new))[0], "send_modal")
        self.assertNotEqual(edits[1]["custom_id"], new)

    async def test_gateway_retired_pick_answers_once_and_leaves_the_new_menu_working(self):
        for shared in (False, True):
            with self.subTest(shared=shared):
                pick, old, new, edits = await self.open_mythos_via_gateway(shared=shared)
                kind, args, kw = await pick(old)
                self.assertEqual(kind, "send_message")
                self.assertTrue(kw["ephemeral"])
                self.assertIn("This menu was just redrawn. This press saved nothing. Pick again.", args[0])
                self.assertEqual(len(edits), 1)
                self.assertEqual((await pick(new))[0], "send_modal")

    async def test_gateway_pick_after_losing_the_edit_response(self):
        for shared in (False, True):
            with self.subTest(shared=shared):
                pick, old, new, edits = await self.open_mythos_via_gateway(shared=shared, timeout=True)
                self.assertEqual((await pick(new))[0], "send_modal")
                self.assertEqual(len(edits), 2)
                self.assertNotIn(edits[-1]["custom_id"], (old, new))
                self.assertEqual((await pick(old))[0], "send_message")
                self.assertEqual((await pick(new))[0], "send_message")

    async def test_back_while_mythos_menu_reset_is_in_flight(self):
        from discord.ui.view import ViewStore
        from apps.discord_bot.creation.points_views import AllocationStepView
        from tests.fakes import source_message

        menu = self.start(spent=False)
        back = next(b for b in menu.children if getattr(b, "label", "") == "Back")
        message = SimpleNamespace(id=5150, flags=SimpleNamespace(ephemeral=True))
        store = ViewStore(None)
        menu.to_components()
        store.add_view(menu, message.id)
        started, release = asyncio.Event(), asyncio.Event()
        edits = []

        async def reset(number, *, view):
            started.set()
            await release.wait()
            edits.append(view.to_components())
            store.add_view(view, number)

        async def replace(**fields):
            edits.append(fields["view"])
            store.add_view(fields["view"], message.id)
            return message

        def interaction(item):
            it = self.interaction(message=message)
            it.client._connection = SimpleNamespace(_view_store=store)
            it.type = discord.InteractionType.component
            source_message(it, menu, menu.children.index(item))
            return it

        pick, leave = interaction(menu.pick), interaction(back)
        pick.data["values"] = ["mythos"]
        pick.followup.edit_message = reset
        leave.edit_original_response = leave.response.edit_message = replace
        first = asyncio.create_task(menu._scheduled_task(menu.pick, pick))
        try:
            await asyncio.wait_for(started.wait(), 3)
            second = asyncio.create_task(menu._scheduled_task(back, leave))
            await asyncio.sleep(0)
            self.assertEqual([kind for kind, *_ in leave.response.calls], ["defer"])
            self.assertFalse(edits)
        finally:
            release.set()
        await asyncio.wait_for(asyncio.gather(first, second), 3)
        options = edits[0][0]["components"][0]["options"]
        self.assertEqual([o["value"] for o in options if o.get("default")], ["police"])
        self.assertIsInstance(edits[-1], AllocationStepView)
        self.assertIs(store._synced_message_views[message.id], edits[-1])

    async def test_legacy_drop_owns_the_only_claim(self):
        self.start()
        with self.conn:
            key = questions.ask(self.conn, "sheet.step", {"data": dict(guild=1, step="allocation",
                                rev=self.inv().rev, state={"screen": "package"})}, "opener",
                                user=ALICE, channel=901, investigator=self.iid)
        a, b = [recover(self.db, int(ALICE), 901, "en", custom=f"question:{key}:old")[0] for _ in range(2)]
        prompt = await press(a.choose, "none")
        self.assertEqual((await press(b.box_button.callback)).question_id, prompt.question_id)
        await press(prompt.children[0].callback)
        self.assertIsNone(self.inv().experience_package)

    async def test_spending_only_one_of_two_names_forwards_the_other(self):
        first = await self.named()
        both = await press((await self.add(first)).named, "Arbalest", None, "23")
        forwarded = self.copy(first)[0]
        self.assertEqual(forwarded.question_id, both.question_id)
        box = await press(forwarded.box_button.callback)
        self.assertIn("Crossbow) base 20: 0", box.box.default)
        self.assertIn("Arbalest) base 23: 0", box.box.default)
        refused = await self.spend(both, value="999")
        self.assertEqual(self.copy(refused)[0].question_id, both.question_id)
        saved = await self.spend(both, "firearms__arbalest")
        self.assertEqual(saved.named, (BOW,))
        restored = self.copy(first)[0]
        self.assertEqual(restored.question_id, saved.question_id)
        self.assertIn("Crossbow) base 20: 0", (await press(restored.box_button.callback)).box.default)
        self.assertNotIn(BOW, self.inv().skills)
        self.assertEqual(self.inv().skills["firearms__arbalest"], 33)

    def interaction(self, actor=None, message=None):
        it = fake_interaction(int(actor or ALICE), guild_id=1)
        it.channel_id, it.message, it.client = 901, message, SimpleNamespace(db_path=self.db)
        return it

    async def test_stale_navigation_and_plain_write(self):
        menu = self.start(spent=False)
        self.service.update_bio(ALICE, self.iid, age=31)
        self.assertEqual((await press(menu._back)).drawn[0], "allocation")
        self.assertEqual((await press(menu._goto("review"))).drawn[0], "review")
        self.assertTrue((await press(menu._to_sheet)).children)
        for callback, args in ((menu.choose, ("medical",)), (menu.box_button.callback, ())):
            it = self.interaction()
            await as_discord(callback, it, *args)
            _, a, kw = visible_reply(it)
            self.assertIn("out of date", a[0] if a else kw["content"])
            self.assertEqual(kw["view"].current, "police")
            self.assertEqual(kw["view"].rev, self.inv().rev)

    async def test_stale_keep_returns_to_police_without_changing_points(self):
        prompt = await press(self.start().choose, "medical")
        self.service.update_bio(ALICE, self.iid, age=31)
        revision = self.inv().rev
        kept = await press(prompt.children[1].callback)
        self.assertEqual((kept.current, kept.rev, self.inv().rev), ("police", revision, revision))
        self.assertEqual(questions.get(self.conn, prompt.question_id)["answer"], "cancel")
        self.assertIn("already cancelled", await press(prompt.children[0].callback))
        self.assertEqual(load_package_points(self.conn, self.iid), {"law": 20})
        self.assertIn("Law: 20", (await press(kept.box_button.callback)).box.default)

    async def test_stale_terms_and_settled_navigation(self):
        menu = await self.named(True)
        prompt = await press(menu.choose, "none")
        other, _ = self.copy(prompt)
        self.service.update_bio(ALICE, self.iid, age=31)
        self.assertIn("Crossbow 20", await press(prompt.children[0].callback))
        kept = await press(prompt.children[1].callback)
        self.assertEqual(questions.get(self.conn, prompt.question_id)["answer"], "cancel")
        self.assertIn("Crossbow) base 20: 0", (await press(kept.box_button.callback)).box.default)
        self.assertEqual(load_package_points(self.conn, self.iid), {"handgun": 10})
        self.assertFalse((await press(other.children[1].callback)).named)
        self.assertIn("Crossbow) base 20: 0", (await press(self.copy(kept)[0].box_button.callback)).box.default)
        await self.spend(kept)
        self.assertEqual(load_package_points(self.conn, self.iid), {"handgun": 10, BOW: 10})
        self.assertEqual((await press(menu._back)).drawn[0], "allocation")
        old = await self.named()
        self.service.update_bio(ALICE, self.iid, age=31)
        detour = await self.add(old)
        self.assertIn("Crossbow 20", await press(detour.type_button.callback))
        back = await press(detour.back_button.callback)
        it = self.interaction()
        await back._back(it)
        _, args, kw = visible_reply(it)
        self.assertIn("Crossbow 20", args[0] if args else kw["content"])
        self.assertEqual(questions.get(self.conn, old.question_id)["answer"], "left")
        self.assertTrue((await press(old._goto("review"))).children)

    async def test_dismissed_named_mythos_keeps_issuing_menu(self):
        menu = await self.named()
        earlier = await press(menu.box_button.callback)
        await press(menu.choose, "mythos")
        set_input(earlier.box, "Firearms (Crossbow) base 20: 10")
        await press(earlier.on_submit)
        self.assertNotIn(BOW, self.inv().skills)
        self.assertIn("Crossbow", (await press(menu.box_button.callback)).box.default)
        self.assertTrue((await press(menu.choose, "mythos")).believer)
        await press(menu._back)
        self.assertIn("already cancelled", await press(menu.box_button.callback))

    async def test_late_second_name_returns_both_fields(self):
        for action in ("back", "reselect", "mythos", "spend", "bio", "invalid"):
            with self.subTest(action=action):
                old = await self.named()
                a, b = self.copy(old)[0], self.copy(old)[0]
                naming = await self.add(a)
                form = await press(naming.type_button.callback)
                if action == "bio":
                    self.service.update_bio(ALICE, self.iid, age=31)
                elif action != "invalid":
                    await self.other_press(b, action)
                set_input(form.name_input, "Arbalest")
                base = "xx" if action == "invalid" else "23"
                set_input(form.base_input, base)
                it = self.interaction()
                await as_discord(form.on_submit, it)
                _, args, kw = visible_reply(it)
                self.assertTrue(kw.get("ephemeral"))
                for word in ("Arbalest", base, "This press saved nothing."):
                    self.assertIn(word, args[0])
                if action in ("bio", "mythos", "invalid", "reselect"):
                    self.assertIn("Crossbow 20", args[0])

    async def other_press(self, view, action):
        if action == "spend":
            await self.spend(view)
        elif action == "back":
            await press(view._back)
        else:
            await press(view.choose, "crime" if action == "reselect" else action)

    async def test_disabled_legacy_menu_is_unavailable(self):
        campaigns = CampaignService(self.conn)
        cid = campaigns.create("1002", "Masks", guild_id=1).id
        campaigns.set_rules("1002", cid, experience_packages=True)
        self.start(spent=False, campaign=cid)
        ExperienceService(self.conn).drop(ALICE, self.iid)
        with self.conn:
            key = questions.ask(self.conn, "sheet.step", {"data": dict(guild=1, step="allocation",
                                rev=self.inv().rev, state={"screen": "package"})}, "opener",
                                user=ALICE, channel=901, investigator=self.iid)
        campaigns.set_rules("1002", cid, experience_packages=False)
        menu, text = recover(self.db, int(ALICE), 901, "en", custom=f"question:{key}:old")
        self.assertTrue(menu.pick.disabled)
        self.assertIn("no longer available", text)
        self.assertNotIn("Pending decision", text)

    async def test_expired_issuing_post_adopts_only_its_own_mythos(self):
        menu = self.start("crime", False)
        custom = bare(menu.box_button.custom_id)
        it = self.interaction(message=SimpleNamespace(id=43, flags=SimpleNamespace(ephemeral=True)))
        await menu.choose(it, "mythos")
        def restore(mid):
            it.message.id = mid
            return screen_recovery.recover(self.db, it, custom.split(":"), "en",
                                           at=step_place.parse(custom)[1])[1]["view"]
        self.assertIsNone(getattr(restore(44), "question_id", None))
        restored = restore(43)
        await press(restored.choose, "mythos")
        await press(restored._back)
        self.assertEqual(questions.get(self.conn, menu.question_id)["answer"], "left")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM questions WHERE kind='sheet.package'").fetchone()[0], 1)

    async def test_empty_expired_form_has_no_empty_heading(self):
        form = await press(self.start(spent=False).choose, "mythos")
        it = self.interaction()
        it.type, it.data = discord.InteractionType.modal_submit, dict(custom_id=bare(form.custom_id), components=[])
        await dead_buttons.reply(it.client, it)
        text = visible_reply(it)[1][0]
        self.assertTrue(text.startswith("This screen timed out or the bot restarted. Nothing was saved by this press."))
        self.assertNotIn("Your unsaved entries", text)

    async def test_late_mythos_returns_typed_entries_after_package_save(self):
        menu = await self.named()
        form = await press(menu.choose, "mythos")
        await self.spend(self.copy(menu)[0])
        text = await submit(form, "12", "yes")
        self.assertEqual(self.inv().skills[BOW], 30)
        self.assertIn("12", text)
        self.assertIn("yes", text)
        self.assertIn("This press saved nothing.", text)
        receipt = await press(menu.box_button.callback)
        self.assertEqual(receipt, receipt.rstrip())
        empty = await submit(form, "", "")
        self.assertNotIn("Your unsaved entries", empty)

    async def shared(self, item, actor, value=None):
        it = self.interaction(actor, self.message)
        it.data = dict(custom_id=item.custom_id)
        self.message.edit.reset_mock()
        if value:
            item._values = [value]
        if isinstance(item, discord.ui.Modal):
            await item.on_submit(it)
        else:
            await item.callback(it)
        for call in self.message.edit.call_args_list:
            if call.kwargs.get("view"):
                return call.kwargs["view"]
        kind, args, kw = visible_reply(it)
        if kind == "send_modal":
            form = args[0]
            self.assertIs(form.build_card, item.view.build_card)
            return form
        self.assertTrue(kw.get("ephemeral") and not kw.get("view"))
        return args[0]

    async def shared_crime(self):
        from cocbot.pulp.service import PulpService
        name = "Shared" + str(getattr(self, "iid", ""))
        self.iid = self.service.create(ALICE, name, "pulp", age=30).id
        PulpService(self.conn).set_archetype(ALICE, self.iid, "beefcake", "STR")
        self.service.set_characteristics(ALICE, self.iid, FULL)
        CreationService(self.conn).set_occupation(ALICE, self.iid, "police_detective")
        with one_tx(self.conn) as tx:
            builds.start(tx, self.iid, ALICE, 1, 901, str(self.iid))
            tx.execute("UPDATE open_builds SET message='40' WHERE character_id=?", (self.iid,))
        self.message = SimpleNamespace(id=40, edit=AsyncMock(), flags=SimpleNamespace(ephemeral=False))
        self.message.edit.return_value = self.message
        menu = self.menu()
        open_build.Card(builds.read(self.conn, self.iid), "en", message=self.message).bind(menu)
        menu = await self.shared(menu.pick, 333, "crime")
        naming = await self.shared(next(b for b in menu.add_buttons if "Firearms" in b.label), 222)
        form = await self.shared(naming.type_button, 222)
        set_input(form.name_input, "Crossbow")
        set_input(form.base_input, "20")
        return await self.shared(form, 222)

    async def test_public_mythos_dismiss_or_refuse_and_retry(self):
        for invalid in (False, True):
            with self.subTest(invalid=invalid):
                await self.shared_retry(invalid)

    async def test_public_untracked_pick_still_attributes_the_form_once(self):
        from tests.fakes import source_message
        menu = await self.shared_crime()
        it = self.interaction(333, self.message)
        it.type = discord.InteractionType.component
        source_message(it, menu, menu.children.index(menu.pick))
        it.data["values"] = ["mythos"]
        self.message.edit.reset_mock()
        with self.assertLogs("engine.discord.menu_reset", "INFO") as logs:
            await menu._scheduled_task(menu.pick, it)
        self.assertEqual(len(logs.records), 1)
        self.assertRegex(logs.output[0], f"INFO:.*Interaction {it.id}.*no tracked view")
        self.message.edit.assert_awaited_once()
        fields = self.message.edit.await_args.kwargs
        self.assertNotIn("view", fields)
        self.assertIn("<@333>", fields["content"])

    async def shared_retry(self, invalid):
        menu = await self.shared_crime()
        from tests.fakes import source_message
        it = self.interaction(333, self.message)
        it.type = discord.InteractionType.component
        source_message(it, menu, menu.children.index(menu.pick))
        it.data["values"] = ["mythos"]
        store = SimpleNamespace(_synced_message_views={self.message.id: menu})
        it.client._connection = SimpleNamespace(_view_store=store)
        self.message.edit.reset_mock()
        await menu._scheduled_task(menu.pick, it)
        self.assertEqual([kind for kind, *_ in it.response.calls], ["send_modal"])
        form = it.response.calls[0][1][0]
        self.message.edit.assert_awaited_once()
        fields = self.message.edit.await_args.kwargs
        self.assertIs(fields["view"], menu)
        self.assertNotEqual(menu.pick.custom_id, it.data["custom_id"])
        self.assertNotIn(bare(it.data["custom_id"]), menu.build_ids)
        self.assertIn("<@333>", fields["content"])
        if invalid:
            set_input(form.value, "12")
            set_input(form.believer, "maybe")
            self.assertIn("maybe", await self.shared(form, 333))
        self.assertIn("Crossbow", (await self.shared(menu.box_button, 222)).box.default)
        self.assertTrue((await self.shared(menu.pick, ALICE, "mythos")).believer)
        back = await self.shared(next(b for b in menu.children if getattr(b, "label", "") == "Back"), 222)
        self.assertEqual(back.drawn[0], "allocation")
        row = questions.get(self.conn, menu.question_id)
        self.assertEqual((row["answer"], row["message_id"], row["answered_by"]), ("left", "40", "222"))

    async def test_public_naming_form_after_keeper_backs_out(self):
        menu = await self.shared_crime()
        naming = await self.shared(next(b for b in menu.add_buttons if "Firearms" in b.label), 222)
        form = await self.shared(naming.type_button, 222)
        await self.shared(naming.back_button, 333)
        set_input(form.name_input, "Arbalest")
        set_input(form.base_input, "23")
        reply = await self.shared(form, 222)
        for value in ("This press saved nothing.", "Arbalest", "23"):
            self.assertIn(value, reply)

    async def test_refused_points_are_personal_on_shared_card(self):
        menu = await self.shared_crime()
        form = await self.shared(menu.box_button, 222)
        set_input(form.box, "Listen: 999\nFirearms (Crossbow) base 20: 10")
        self.assertIn("999", await self.shared(form, 222))
        keeper = await self.shared(menu.box_button, 333)
        self.assertNotIn("999", keeper.box.default)
        self.assertIn("Crossbow) base 20: 0", keeper.box.default)
        set_input(keeper.box, "Listen: 5")
        preview = await self.shared(keeper, 333)
        self.assertFalse(load_package_points(self.conn, self.iid))
        await self.shared(preview.save_button, 333)
        self.assertEqual(load_package_points(self.conn, self.iid), {"listen": 5})
