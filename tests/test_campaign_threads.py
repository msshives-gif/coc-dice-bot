"""Scene posts belong to their thread, and play follows the current campaign link."""
from tests.fakes import press_offer
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from cocbot.campaigns.service import CampaignService
from tests import test_keeper_adjust as rs, test_pulp_discord_play as play
from tests.fakes import on_private_button, set_input
from tests.helpers import in_thread
from tests.test_keeper_adjust import ALICE, BOB, GUILD, KEEPER, LOUNGE, TABLE
from tests.test_roll_followups import Message
from engine.discord.announcer import sweep
from engine.discord.bot import GameBot, register_commands
from engine.discord.post_views import hold
from engine.discord.controls import bare


SCENE = 710000000000000001


class ThreadTests(rs.KeeperAdjustBase):
    def scene(self, user=ALICE, parent=TABLE, *, kind=None, message=None):
        it = in_thread(play.it(user, message=message), SCENE, parent, kind)
        it.client = self.bot
        return it

    def command(self, name, it, *args, **kwargs):
        self.arun(self.bot.tree.get_command(name).callback(it, *args, **kwargs))
        return it.response.calls[0]

    def check(self, subject, natural, it=None, **options):
        play.feed(natural % 10, natural // 10)
        return self.command("check", it or self.scene(), subject, **options)[2]

    def press(self, button, it):
        self.arun(press_offer(button, it))
        return it.response.calls[0]

    def party_post(self, button):
        it = self.scene(KEEPER)
        it.channel.send = AsyncMock(return_value=Message())
        self.press(button, it)
        it.channel.send.assert_awaited_once()
        return it.channel.send.await_args.kwargs["view"]

    def restart(self):
        from apps.discord_bot.keeper.keeper_cog import KeeperCog
        self.arun(self.bot.close())
        self.bot = GameBot(db_path=self.db)
        self.keeper_cog = KeeperCog(self.bot, self.db)
        self.arun(self.bot.add_cog(self.keeper_cog))
        register_commands(self.bot)

    def dead(self, it, custom):
        import asyncio
        from apps.discord_bot.recovery import dead_buttons
        from engine.discord import recovery

        async def dispatch():
            it.type = discord.InteractionType.component
            it.data = dict(custom_id=bare(custom), component_type=2)
            recovery.catch(self.bot, it)
            await asyncio.gather(*recovery._TASKS, *dead_buttons._TASKS)

        self.arun(dispatch())
        args, kw = (it.followup.calls[-1] if it.followup.calls else it.response.calls[-1][1:])
        self.assertTrue(kw["ephemeral"])
        return play.text_of(("send_message", args, kw)), kw

    def test_keepers_private_controls_follow_recipient(self):
        from apps.discord_bot.recovery import roll_controls
        from engine.discord.post_views import JoinedView

        async def page():
            parts = [discord.ui.View().add_item(discord.ui.Select(options=[discord.SelectOption(label=str(i))]))
                     for i in range(6)]
            original = JoinedView(parts, page_owner=ALICE, page_key="rollpage:1")
            with patch.object(roll_controls, "_controls", return_value=(original, None)):
                view, _ = roll_controls.recover_roll_controls(self.bot, KEEPER, 1, SCENE, "Keeper", "en")
            arrow = view.children[-1]
            self.assertIn(f"rollpage:1:{KEEPER}:", bare(arrow.custom_id))
            outsider = on_private_button(self.scene(ALICE), arrow)
            await arrow.callback(outsider)
            self.assertTrue(outsider.response.calls[0][2]["ephemeral"])
            self.assertEqual(view._page, 0)
            await arrow.callback(on_private_button(self.scene(KEEPER), arrow))
            self.assertEqual(view._page, 1)

        self.arun(page())

    def test_dead_button_recognizes_the_parent_campaign_keeper(self):
        message = SimpleNamespace(created_at=discord.utils.utcnow())
        text, _ = self.dead(self.scene(KEEPER, message=message), "expired")
        self.assertIn("**Waiting on you** in `/keeper panel`", text)
        self.assertNotIn("ask the Keeper", text)

    def test_dead_back_on_a_campaign_only_card_keeps_the_parent_catalogue(self):
        from apps.discord_bot.creation.creation_views import render_step
        from apps.discord_bot.posts.panels import Ctx
        from cocbot.characters.service import InvestigatorService
        from engine.discord.channels import channel_scope
        CampaignService(self.reader).set_rules(KEEPER, self.cid, allow_other_ruleset=True)
        inv = InvestigatorService(self.reader).create(ALICE, "Morgan", "coc7e", creation_campaign_id=self.cid)

        async def card():
            with await channel_scope(self.scene()):
                return render_step(Ctx(self.db, ALICE, GUILD, "en", SCENE), inv.id, "occupation", card="115")

        _, view = self.arun(card())
        self.assertTrue(view.take_button.disabled)
        self.restart()
        for custom in (view.back_button.custom_id, f"screen:occupation:{SCENE}:{inv.id}:115:abc"):
            it = on_private_button(self.scene(), view.back_button)
            it.message.created_at = discord.utils.utcnow()
            _, reply = self.dead(it, custom)
            self.assertIn("Actor, Film", str(reply["embed"].to_dict()))
            self.assertTrue(reply["view"].take_button.disabled)

    def test_sanity_loss_in_place_and_from_the_console_after_restart(self):
        post = self.check("SAN", 80)
        self.assertNotIn("Roll in its channels", post["embed"].description)
        loss = post["view"].sanity_button
        self.assertIsNotNone(loss)
        self.assertEqual(self.q("SELECT campaign_id,channel_id,luck_scope FROM rolls"),
                         [(self.cid, str(SCENE), "campaign")])
        self.assertTrue(self.press(loss, play.it(KEEPER, TABLE))[2]["ephemeral"])
        self.restart()
        parent = self.keeper_cmd("panel", play.it(KEEPER, TABLE))[2]
        self.assertIn(f"<#{SCENE}>", parent["embed"].description)
        self.assertIn("/rolls roll:1", parent["embed"].description)
        here = self.keeper_cmd("panel", self.scene(KEEPER))[2]
        self.assertIn("Masks", here["embed"].title)
        self.assertIn("Waiting on you", here["embed"].description)
        self.assertIn(f"<#{SCENE}> · `/rolls roll:1`", here["embed"].description)
        self.assertNotIn("view", self.command("rolls", play.it(KEEPER, TABLE), 1)[2])
        again = self.command("rolls", self.scene(KEEPER), 1)[2]["view"]
        form = self.press(again.children[0], self.scene(KEEPER))[1][0]
        set_input(form.loss, "2")
        self.arun(form.on_submit(self.scene(KEEPER)))
        self.assertEqual(self.values()[2], 43)

    def test_original_post_is_not_interchangeable_with_its_parent(self):
        from apps.discord_bot.recovery.question_recovery import recover
        for origin, wrong in ((play.it(ALICE, TABLE), self.scene(KEEPER)),
                              (self.scene(), play.it(KEEPER, TABLE))):
            loss = self.check("SAN", 80, origin)["view"].sanity_button
            self.assertEqual(self.press(loss, wrong)[0], "send_message")
            origin = self.scene(KEEPER) if origin.channel_id == SCENE else play.it(KEEPER, TABLE)
            modal = self.press(loss, origin)[1][0]
            self.assertIsNone(recover(self.db, KEEPER, wrong.channel_id, "en", custom=bare(modal.custom_id))[0])
            set_input(modal.loss, "2")
            wrong = self.scene(KEEPER) if origin.channel_id == TABLE else play.it(KEEPER, TABLE)
            self.arun(modal.on_submit(wrong))
            self.assertIn("Reopen this screen in its original channel.", play.text_of(wrong.response.calls[0]))
            self.assertEqual(self.values()[2], 45)

    def test_heal_and_apply_survive_restart(self):
        self.put(iid=self.erin_id, hp=10)
        aid = self.check("First Aid", 5)["view"]
        self.assertIsNotNone(aid.heal_button)
        hit = self.check("Brawl", 5, weapon="Unarmed")["view"]
        damage = self.press(hit.damage_buttons[0], self.scene(message=Message()))[2]["view"]
        self.assertIsNotNone(damage.apply_button)
        self.restart()
        restored = self.command("rolls", self.scene(KEEPER), 2)[2]["view"]
        pick = self.press(restored.apply_button, self.scene(KEEPER))[2]["view"]
        self.assertIn(str(self.erin_id), [o.value for o in pick.select.options])
        fresh = self.command("rolls", self.scene(), 1)[2]["view"]
        heal = self.press(fresh.heal_button, self.scene())[2]["view"]
        heal.select._values = [str(self.erin_id)]
        self.press(heal.select, self.scene())
        self.assertEqual(self.values(self.erin_id)[0], 14)

    def test_private_thread_roll_and_sheet_use_participant_over_selection(self):
        from apps.discord_bot.sheet.characters_cog import CharacterCog
        from cocbot.characters.service import InvestigatorService
        svc = InvestigatorService(self.reader)
        other = svc.create(ALICE, "Zoe")
        svc.select(ALICE, other.id, GUILD)
        cog = CharacterCog(self.bot, self.db)
        sheet = self.scene(kind=discord.ChannelType.private_thread)
        self.arun(cog.app_command.get_command("view").callback(cog, sheet))
        self.assertIn("Ada", sheet.response.calls[0][2]["embed"].title)
        hidden = self.command("roll", self.scene(), "1", hidden=True)
        self.assertIn("Nothing rolled", play.text_of(hidden))
        play.feed(3)
        self.assertIn("1d4", play.text_of(self.command("roll", self.scene(), "db")).lower())
        self.assertNotIn("ephemeral", self.command("roll", self.scene(KEEPER), "2")[2])

    def test_adjustments_luck_and_history(self):
        player = self.command("adjust", self.scene(), mp="-1", reason="Spell")
        self.assertFalse(player[2].get("ephemeral"), play.text_of(player))
        keeper = self.keeper_cmd("adjust", self.scene(KEEPER), "Ada", mp="+1", reason="Rest")
        self.assertFalse(keeper[2].get("ephemeral"), play.text_of(keeper))
        self.assertEqual(self.values()[1], 9)
        self.assertEqual(self.q("SELECT DISTINCT channel_id FROM sheet_outbox"), [(str(SCENE),)])
        svc = CampaignService(self.reader)
        svc.set_rules(KEEPER, self.cid, luck_spending=False)
        self.assertIsNone(self.check("STR", 63)["view"].luck_button)
        svc.set_rules(KEEPER, self.cid, luck_spending=True)
        self.check("STR", 63)
        self.restart()
        roll = self.command("rolls", self.scene(), 2)[2]["view"]
        price = self.press(roll.luck_button, self.scene())[2]["view"]
        self.press(price.option_buttons[0], self.scene())
        self.assertEqual(self.values()[3], 47)
        panel = self.keeper_cmd("panel", self.scene(KEEPER))[2]["view"]
        history = next(b for b in panel.children if getattr(b, "label", None) == "Campaign history")
        lines = self.press(history, self.scene(KEEPER))[2]["embed"].description
        for word in ("Spell", "Rest", "Luck"):
            self.assertIn(word, lines)

    def test_party_loss_from_old_button_and_link_to_thread_post(self):
        from apps.discord_bot.recovery.dead_buttons import reply
        panel = self.keeper_cmd("party", self.scene(KEEPER), "SAN")[2]["view"]
        panel.loss, panel.picked = "0/2", [self.ada_id, self.erin_id]
        post = self.party_post(panel.picked_button)
        msg = Message()
        msg.flags = discord.MessageFlags()
        msg.id, msg.channel, msg.created_at = 812, self.scene().channel, discord.utils.utcnow()
        msg.components = [discord.ActionRow(row) for row in post.to_components()]
        hold(post, msg)
        self.restart()
        waiting = self.keeper_cmd("panel", play.it(KEEPER, TABLE))[2]["embed"].description
        self.assertIn(f"/{GUILD}/{SCENE}/812", waiting)
        press = self.scene(message=msg)
        press.type = discord.InteractionType.component
        press.data = {"custom_id": bare(post.roll_button.custom_id)}
        self.arun(reply(self.bot, press))
        again = press.response.calls[0][2]["view"]
        custom = again.roll_button.custom_id
        msg.components = [discord.ActionRow(row) for row in again.to_components()]

        def keeper_picker():
            recovered = self.dead(self.scene(KEEPER, message=msg), custom)[1]["view"]
            return self.press(recovered.roll_button, self.scene(KEEPER, message=msg))[2]["view"]

        stale = keeper_picker()
        play.feed(0, 8)
        self.press(again.roll_button, self.scene(message=msg))
        self.assertEqual(self.values()[2], 43)
        # A timeout stops dispatch but the partially answered view is still reachable.
        hold(again, msg)
        again.stop()
        self.assertEqual([o.label for o in keeper_picker().select.options], ["Erin"])
        stale.select._values = [str(ALICE)]
        answer = self.press(stale.select, self.scene(KEEPER))
        self.assertTrue(answer[2]["ephemeral"])
        self.assertIn(str(ALICE), play.text_of(answer))
        self.assertIn("#1", play.text_of(answer))
        receipt, _ = self.dead(self.scene(message=msg), custom)
        self.assertIn("#1", receipt)
        self.assertEqual(self.q("SELECT channel_id,campaign_id FROM rolls"), [(str(SCENE), self.cid)])

    def test_party_reminder_follows_the_prompts_effective_link(self):
        from cocbot.campaigns.waiting import keeper_waiting
        svc = CampaignService(self.reader)
        panel = self.keeper_cmd("party", self.scene(KEEPER), "SAN")[2]["view"]
        panel.loss, panel.picked = "0/2", [self.ada_id]
        post = self.party_post(panel.picked_button)

        msg = Message()
        msg.id, msg.channel = 812, self.scene().channel
        hold(post, msg)

        def due():
            return [q.name for q in keeper_waiting(self.reader, self.cid, keeper=KEEPER) if q.kind == "party"]

        self.assertEqual(due(), ["Ada"])
        svc.link_channel(KEEPER, self.lamp, SCENE, GUILD)
        self.assertEqual(due(), [])
        self.assertIn("no longer linked", play.text_of(self.press(post.roll_button, self.scene())))
        svc.unlink_channel(KEEPER, self.lamp, SCENE)
        self.assertEqual(due(), ["Ada"])
        svc.unlink_channel(KEEPER, self.cid, TABLE)
        self.assertEqual(due(), [])
        svc.link_channel(KEEPER, self.cid, SCENE, GUILD)
        play.feed(0, 8)
        self.press(post.roll_button, self.scene(message=Message()))
        self.assertEqual(self.values()[2], 43)

    def test_direct_link_wins_then_parent_then_personal(self):
        svc = CampaignService(self.reader)
        svc.link_channel(KEEPER, self.lamp, SCENE, GUILD)
        self.check("SAN", 80, self.scene(BOB))
        svc.unlink_channel(KEEPER, self.lamp, SCENE)
        roll = self.check("SAN", 80)
        self.assertEqual(self.q("SELECT campaign_id FROM rolls ORDER BY roll_id"), [(self.lamp,), (self.cid,)])
        svc.unlink_channel(KEEPER, self.cid, TABLE)
        self.assertIn("no longer", play.text_of(self.press(roll["view"].sanity_button, self.scene(KEEPER))))
        outside = self.check("SAN", 80)
        self.assertIn("Ada plays in **Masks**", outside["embed"].description)
        elsewhere = in_thread(play.it(ALICE), SCENE + 1, LOUNGE)
        self.assertIn("Roll in its channels", self.check("SAN", 80, elsewhere)["embed"].description)
        self.assertEqual(self.q("SELECT campaign_id,luck_scope FROM rolls WHERE roll_id>2"),
                         [(None, "personal"), (None, "personal")])

    def test_partial_thread_autocomplete_and_announcement(self):
        it = self.scene(KEEPER)
        channel = it.channel
        it.channel = self.bot.get_partial_messageable(SCENE, guild_id=GUILD)
        it.client = SimpleNamespace(get_channel=lambda _: None, fetch_channel=AsyncMock(return_value=channel))
        choices = self.arun(self.keeper_cog._adjust_investigators(it, "Ada"))
        self.assertEqual([c.name for c in choices], ["Ada"])
        it.client.fetch_channel.assert_awaited_once_with(SCENE)
        # An editor control can need the same lookup and still have to open a form.
        from engine.discord.channels import channel_scope
        it.type = discord.InteractionType.component
        self.assertIsNotNone(self.arun(channel_scope(it)))
        self.assertEqual(it.client.fetch_channel.await_count, 2)
        invite = self.scene(KEEPER)
        invite.channel.send = AsyncMock(return_value=Message())
        self.keeper_cmd("invite", invite, SimpleNamespace(id=1234567))
        invite.channel.send.assert_awaited_once()
        self.assertIn("<@1234567>", invite.channel.send.await_args.args[0])

    def blocked(self, actor=ALICE):
        it = self.scene(actor)
        send = it.response.send_message

        async def locked(*args, **kw):
            if not kw.get("ephemeral"):
                raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "locked")
            return await send(*args, **kw)

        it.response.send_message = locked
        return it

    def test_locked_thread_reports_failed_public_post(self):
        it = self.blocked()
        call = self.command("roll", it, "2")
        self.assertTrue(call[2]["ephemeral"])
        self.assertIn("try again", play.text_of(call))
        it = self.blocked()
        saved = self.check("SAN", 80, it)
        self.assertTrue(saved["ephemeral"])
        self.assertIn("/rolls", play.text_of(it.response.calls[0]))
        self.assertEqual(self.q("SELECT campaign_id FROM rolls"), [(self.cid,)])

    def test_revealed_luck_button_works_at_the_table_from_a_prep_thread(self):
        table = SimpleNamespace(id=TABLE, type=discord.ChannelType.text, send=AsyncMock())
        msg = Message()
        msg.id, msg.channel = 234, table
        table.send.return_value = msg
        play.feed(1, 0)
        private = self.keeper_cmd("check", self.scene(KEEPER, LOUNGE), "Ada", "Luck", campaign=str(self.cid))
        press = self.scene(KEEPER, LOUNGE)
        press.client = SimpleNamespace(get_channel=lambda cid: table if cid == TABLE else None, db_path=self.db)
        press.edit_original_response = AsyncMock()
        self.press(private[2]["view"].post_button, press)
        view = table.send.await_args.kwargs["view"]
        play.feed(15)
        self.press(view.children[0], play.it(ALICE, TABLE, message=msg))
        self.assertEqual(self.q("SELECT percentile FROM luck_pow_checks"), [(15,)])
        # The public copy lives at the table. The concealed original has no editable post.
        self.assertEqual(self.q("SELECT about_kind, about_id, destination, message_id FROM posts"),
                         [("reveal", private[2]["view"].roll_id, str(TABLE), "234")])

    def test_no_retry_after_a_saved_day(self):
        from cocbot.campaigns.sanity_day import current_day
        day = self.keeper_cmd("day", self.blocked(KEEPER))
        self.assertEqual(current_day(self.reader, self.cid)[1], 2)
        self.assertTrue(day[2]["ephemeral"])
        self.assertNotIn("try again", play.text_of(day))
        self.assertIn("Day 2", play.text_of(day))

    def test_opposed_roll_delivery_failure_points_to_stored_roll(self):
        player = self.blocked()
        self.check("STR", 67, player, opposed=True)
        self.assertIn("/rolls", play.text_of(player.response.calls[0]))
        self.assertEqual(self.q("SELECT natural FROM rolls"), [(67,)])

    def test_refused_replies_are_neutral_before_and_after_a_change(self):
        expected = ("Discord refused the bot's reply here. Before trying again, check `/rolls` or the Console: "
                    "it may already be saved.")
        view = self.check("STR", 62)["view"]
        events = self.q("SELECT event_id FROM campaign_events ORDER BY event_id")
        denied = discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "locked")
        player = self.scene(message=Message())
        player.response.send_modal = AsyncMock(side_effect=denied)
        push = self.press(view.push_button, player)
        keeper = self.scene(KEEPER)
        send = keeper.response.send_message

        async def refuse_panel(*args, **kwargs):
            if "embed" in kwargs:
                raise denied
            return await send(*args, **kwargs)

        keeper.response.send_message = refuse_panel
        panel = self.keeper_cmd("panel", keeper)
        self.assertEqual(self.q("SELECT natural FROM rolls"), [(62,)])
        self.assertEqual(self.q("SELECT event_id FROM campaign_events ORDER BY event_id"), events)
        development = self.keeper_cmd("development", self.blocked(KEEPER))
        self.assertEqual(self.q("SELECT campaign_id FROM campaign_events WHERE kind='development_phase'"), [(self.cid,)])
        for action, call in (("push", push), ("panel", panel), ("development", development)):
            with self.subTest(action=action):
                self.assertTrue(call[2]["ephemeral"])
                self.assertEqual(play.text_of(call), expected)

    def test_stale_modal_and_view_fallback_retain_the_campaign(self):
        from apps.discord_bot.posts.panels import Ctx, OwnedView
        from apps.discord_bot.sheet.editor import modal as editor_form
        from cocbot.characters.service import InvestigatorService
        from engine.errors import StaleScreen
        ctx = Ctx(self.db, ALICE, GUILD, "en", SCENE)
        form = editor_form(ctx, InvestigatorService(self.reader).get(ALICE, self.ada_id), "bio")
        stale = StaleScreen(self.ada_id, 1, 2)
        for source, args in ((form, ()), (OwnedView(ctx), (None,))):
            it = self.scene()
            self.arun(source.on_error(it, stale, *args))
            panel = it.response.calls[0][2]["view"]
            self.assertEqual(panel.resources_button.label, "Use /adjust here")

    def test_unresolved_thread_refuses_a_personal_check_but_accepts_a_direct_link(self):
        from cocbot.characters.service import InvestigatorService
        svc = InvestigatorService(self.reader)
        other = svc.create(ALICE, "Zee")
        svc.set_characteristics(ALICE, other.id, play.FULL)
        svc.finalize(ALICE, other.id)
        svc.select(ALICE, other.id, GUILD)

        def partial():
            it = self.scene()
            it.channel = self.bot.get_partial_messageable(SCENE, guild_id=GUILD, type=discord.ChannelType.public_thread)
            denied = discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "no access")
            it.client = SimpleNamespace(db_path=self.db, get_channel=lambda _: None, fetch_channel=AsyncMock(side_effect=denied))
            return it

        blocked = partial()
        from apps.discord_bot.creation.creation_views import render_step
        from apps.discord_bot.posts.panels import Ctx
        draft = svc.create(ALICE, "Edna", "coc7e", age=45)
        svc.set_characteristics(ALICE, draft.id, play.FULL)

        async def split():
            return render_step(Ctx(self.db, ALICE, GUILD, "en", SCENE), draft.id, "age",
                               ag_split=(("STR", 2), ("CON", 2), ("DEX", 1)))

        _, view = self.arun(split())
        save = view.age_buttons["ag_btn_save"]
        it = on_private_button(partial(), save)
        it.message.created_at = discord.utils.utcnow()
        text, reply = self.dead(it, save.custom_id)
        self.assertIn("verify this channel", text)
        self.assertNotIn("view", reply)
        response = self.check("SAN", 80, blocked)
        self.assertEqual(self.q("SELECT investigator_id FROM rolls"), [])
        self.assertTrue(response["ephemeral"])
        self.assertIn("verify", play.text_of(blocked.response.calls[0]))
        CampaignService(self.reader).link_channel(KEEPER, self.cid, SCENE, GUILD)
        self.check("SAN", 80, partial())
        self.assertEqual(self.q("SELECT investigator_id,campaign_id FROM rolls"), [(self.ada_id, self.cid)])

    def test_report_sees_public_reveal_at_the_time_of_posting(self):
        from dataclasses import replace
        from cocbot.report_context import _visibility
        from cocbot.rolls.service import RollService

        def reveal():
            play.feed(4, 2)
            view = self.keeper_cmd("check", self.scene(KEEPER), "Ada", "INT", campaign=str(self.cid))[2]["view"]
            press = self.scene(KEEPER)
            press.edit_original_response = AsyncMock()
            press.client = SimpleNamespace(db_path=self.db, get_channel=lambda _: SimpleNamespace(send=AsyncMock()))
            self.press(view.post_button, press)
            return RollService(self.reader)._get(view.roll_id)

        first = reveal()
        for actor in (ALICE, KEEPER):
            body = self.command("report", self.scene(actor), "Where is the roll?")[2]["file"].fp.read().decode()
            self.assertIn("posted", body)
        svc = CampaignService(self.reader)
        svc.link_channel(KEEPER, self.lamp, SCENE, GUILD)
        elsewhere = reveal()
        svc.unlink_channel(KEEPER, self.lamp, SCENE)
        self.assertEqual(_visibility(self.reader, first, str(ALICE), self.cid), "posted")
        historical = replace(first, thread_parent=None)
        self.assertIsNone(_visibility(self.reader, historical, str(ALICE), self.cid))
        self.assertIsNone(_visibility(self.reader, elsewhere, str(ALICE), self.cid))

    def test_unlink_names_the_inherited_campaign_and_parent(self):
        svc = CampaignService(self.reader)
        room = SimpleNamespace(id=SCENE, guild_id=GUILD, type=discord.ChannelType.public_thread,
                               parent_id=TABLE, send=AsyncMock())
        for _ in range(2):
            link = play.it(KEEPER, TABLE)
            link.client = SimpleNamespace(get_channel=lambda n: room if n == SCENE else None)
            self.keeper_cmd("channel", link, True, str(self.lamp), target=room)
            room.send.assert_awaited_once()
        self.assertIn("/campaign join", room.send.await_args.args[0])
        self.assertEqual(room.send.await_args.kwargs["allowed_mentions"].to_dict(), {"parse": []})
        removed = f"<#{SCENE}> is no longer linked to **Lamp**."
        inherited = f"<#{SCENE}> uses **Masks** through its parent <#{TABLE}>."
        unlink = self.scene(KEEPER)
        unlink.channel.send = AsyncMock()
        first = self.keeper_cmd("channel", unlink, False)
        self.assertEqual(play.text_of(first).splitlines(), [removed, inherited])
        self.assertFalse(unlink.followup.calls)
        (args, options), = unlink.channel.send.await_args_list
        self.assertNotIn("reference", options)
        self.assertEqual(options["allowed_mentions"].to_dict(), {"parse": []})
        self.assertIn("no longer", args[0])
        self.assertIn(inherited, args[0])
        again = self.keeper_cmd("channel", self.scene(KEEPER), False)
        self.assertEqual(play.text_of(again), inherited)
        self.assertEqual(svc.campaign_for_channel(TABLE).id, self.cid)

    def test_create_announces_only_a_new_link_still_held_after_the_private_reply(self):
        command = self.campaign_cog.app_command.get_command("create")
        for name, link in (("Loose", False), ("Scene", True), ("Moved", True)):
            it = self.scene(KEEPER, LOUNGE)
            it.channel.send = AsyncMock()
            if name == "Moved":
                send = it.response.send_message

                async def unlink(*args, **kwargs):
                    result = await send(*args, **kwargs)
                    svc = CampaignService(self.reader)
                    svc.unlink_channel(KEEPER, svc.campaign_for_channel(SCENE).id, SCENE)
                    return result

                it.response.send_message = unlink
            self.arun(command.callback(self.campaign_cog, it, name, link))
            self.assertTrue(it.response.calls[0][2]["ephemeral"])
            self.assertFalse(any(not kw.get("ephemeral") for _, kw in it.followup.calls))
            if name == "Scene":
                (args, kw), = it.channel.send.await_args_list
                self.assertNotIn("reference", kw)
                self.assertIn("/campaign join", args[0])
                self.assertEqual(kw["allowed_mentions"].to_dict(), {"parse": []})
                svc = CampaignService(self.reader)
                svc.unlink_channel(KEEPER, svc.campaign_for_channel(SCENE).id, SCENE)
            else:
                it.channel.send.assert_not_awaited()

    def test_unlink_notice_stops_if_the_thread_is_reclaimed_during_the_receipt(self):
        svc = CampaignService(self.reader)
        svc.link_channel(KEEPER, self.lamp, SCENE, GUILD)
        it = self.scene(KEEPER)
        it.channel.send = AsyncMock()
        send = it.response.send_message

        async def reclaim(*args, **kwargs):
            result = await send(*args, **kwargs)
            svc.link_channel(KEEPER, self.lamp, SCENE, GUILD)
            return result

        it.response.send_message = reclaim
        self.keeper_cmd("channel", it, False)
        it.channel.send.assert_not_awaited()
        (args, options), = it.followup.calls
        self.assertTrue(options.get("ephemeral"))
        self.assertIn("verify", args[0])
        self.assertIn(f"<#{SCENE}>", args[0])
        self.assertEqual(svc.campaign_for_channel(SCENE).id, self.lamp)

    def test_remote_forum_link_cold_and_cached_post_and_override(self):
        from tests.test_buttons_after_restart import _press, BOT
        state = self.bot._connection
        state.user = discord.ClientUser(state=state, data=BOT)
        data = _press("old", 1)
        data["channel_id"] = data["message"]["channel_id"] = str(SCENE)
        data["channel"] = dict(id=str(SCENE), type=11, name="Scene", owner_id=str(KEEPER), parent_id=str(LOUNGE),
                               message_count=1, member_count=2, thread_metadata=dict(archived=False,
                               auto_archive_duration=60, archive_timestamp="2026-01-01T00:00:00.000Z"))
        cold = discord.Interaction(data=data, state=state)
        self.assertIsNone(cold.channel.parent)
        forum = discord.ForumChannel(state=state, guild=cold.guild,
                                     data=dict(id=str(LOUNGE), name="Scenes", type=15, position=1))
        link = self.keeper_cmd("channel", play.it(KEEPER, TABLE), True, target=forum)
        self.assertIn(f"<#{LOUNGE}>", play.text_of(link))
        it = self.scene()
        it.channel = cold.channel
        self.check("SAN", 80, it)
        state._add_guild(cold.guild)
        cold.guild._channels[LOUNGE] = forum
        cold.guild._threads[SCENE] = cold.channel
        warm = discord.Interaction(data=data, state=state)
        self.assertIs(warm.channel, cold.channel)
        self.assertIs(warm.channel.parent, forum)
        it = self.scene()
        it.channel = warm.channel
        self.check("SAN", 80, it)
        self.keeper_cmd("channel", play.it(KEEPER, TABLE), True, campaign=str(self.lamp), target=warm.channel)
        it = self.scene(BOB, LOUNGE)
        it.channel = warm.channel
        self.check("SAN", 80, it)
        self.assertEqual(self.q("SELECT campaign_id FROM rolls ORDER BY roll_id"), [(self.cid,), (self.cid,), (self.lamp,)])
        result = self.keeper_cmd("channel", play.it(KEEPER, TABLE), False, str(self.lamp), target=warm.channel)
        self.assertIn("Masks", play.text_of(result))
        self.assertIn(f"<#{LOUNGE}>", play.text_of(result))

    def test_remote_target_rejects_other_servers_unsupported_types_and_assistants(self):
        for actor, guild, kind in ((KEEPER, GUILD + 1, discord.ChannelType.text),
                                   (KEEPER, GUILD, discord.ChannelType.voice),
                                   (rs.CAROL, GUILD, discord.ChannelType.forum)):
            target = SimpleNamespace(id=SCENE, guild_id=guild, type=kind)
            call = self.keeper_cmd("channel", play.it(actor, TABLE), True, str(self.cid), target=target)
            self.assertTrue(call[2]["ephemeral"])
            self.assertIsNone(CampaignService(self.reader).campaign_for_channel(SCENE))

    def test_publication_skips_forums_and_keeps_the_button_if_no_destination(self):
        svc = CampaignService(self.reader)
        svc.unlink_channel(KEEPER, self.cid, TABLE)
        svc.link_channel(KEEPER, self.cid, LOUNGE, GUILD)
        forum = SimpleNamespace(id=LOUNGE, type=discord.ChannelType.forum, send=AsyncMock())
        table = SimpleNamespace(id=TABLE, type=discord.ChannelType.text, send=AsyncMock())
        client = SimpleNamespace(db_path=self.db, get_channel={TABLE: table, LOUNGE: forum}.get)
        play.feed(2, 5)
        private = self.keeper_cmd("check", play.it(KEEPER, rs.LAMP_CH), "Ada", "INT", campaign=str(self.cid))
        view = private[2]["view"]

        def publish():
            press = play.it(KEEPER, rs.LAMP_CH)
            press.client, press.edit_original_response = client, AsyncMock()
            self.press(view.post_button, press)
            return press

        failed = publish()
        forum.send.assert_not_awaited()
        self.assertIn("Could not post", failed.followup.calls[0][0][0])
        self.assertFalse(view.is_finished())
        self.assertFalse(self.q("SELECT 1 FROM campaign_events WHERE kind='concealed_post'"))
        svc.link_channel(KEEPER, self.cid, TABLE, GUILD)
        publish()
        table.send.assert_awaited_once()
        self.assertTrue(view.is_finished())
        forum.send.assert_not_awaited()

    def test_campaign_info_lists_the_linked_channels_in_link_order(self):
        from apps.discord_bot.campaigns.campaign_cog import CampaignCog
        cog = CampaignCog(self.bot, self.db)

        def info(user):
            it = play.it(user, TABLE)
            self.arun(cog.app_command.get_command("info").callback(cog, it))
            return it.response.calls[0][2]["embed"].description.splitlines()

        self.assertIn(f"Linked channels: <#{TABLE}>", info(KEEPER))
        forum = TABLE - 1000                                # a lower id than #table, linked later
        with self.conn() as c:
            CampaignService(c).link_channel(KEEPER, self.cid, forum, GUILD)
        for user in (KEEPER, ALICE, 987):                   # the Keeper, a player, someone outside the campaign
            self.assertIn(f"Linked channels: <#{TABLE}>, <#{forum}>", info(user))

    def test_announcement_and_end_use_message_channel_after_media_link(self):
        svc = CampaignService(self.reader)
        svc.unlink_channel(KEEPER, self.cid, TABLE)
        svc.link_channel(KEEPER, self.cid, LOUNGE, GUILD)
        media = SimpleNamespace(id=LOUNGE, type=discord.ChannelType.media, send=AsyncMock())
        table = SimpleNamespace(id=TABLE, type=discord.ChannelType.news, send=AsyncMock())
        client = SimpleNamespace(db_path=self.db, get_channel={TABLE: table, LOUNGE: media}.get)
        outside = play.it(KEEPER, rs.LAMP_CH)
        outside.client = client
        self.keeper_cmd("invite", outside, SimpleNamespace(id=12345), str(self.cid))
        media.send.assert_not_awaited()
        self.assertIn("could not post", outside.followup.calls[0][0][0])
        self.assertTrue(self.q("SELECT 1 FROM campaign_members WHERE user_id='12345' AND status='invited'"))
        svc.link_channel(KEEPER, self.cid, TABLE, GUILD)
        local = self.scene(KEEPER, LOUNGE)
        local.client = client
        self.keeper_cmd("invite", local, SimpleNamespace(id=67890))
        self.assertIn("<@67890>", local.followup.calls[0][0][0])
        table.send.assert_not_awaited()
        ending = self.keeper_cmd("end", play.it(KEEPER, rs.LAMP_CH), str(self.cid))[2]["view"]
        confirm = play.it(KEEPER, rs.LAMP_CH)
        confirm.client = client
        self.press(ending.confirm_button, on_private_button(confirm, ending.confirm_button))
        table.send.assert_awaited_once()
        media.send.assert_not_awaited()

    def test_late_sheet_receipt_is_never_sent_to_a_forum_container(self):
        self.command("adjust", self.scene(), mp="-1")
        with self.reader:
            self.reader.execute("UPDATE sheet_outbox SET channel_id=?,delivery='pending'", (str(LOUNGE),))
        forum = SimpleNamespace(id=LOUNGE, type=discord.ChannelType.forum, send=AsyncMock())
        self.arun(sweep(self.db, bot=SimpleNamespace(get_channel=lambda _: forum)))
        forum.send.assert_not_awaited()
        self.assertEqual(self.q("SELECT delivery FROM sheet_outbox"), [("pending",)])
