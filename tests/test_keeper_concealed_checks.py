"""The Keeper sees a participant's sheet and rolls a concealed check (docs/CAMPAIGNS.md, "The Keeper's
concealed check"). Mocked interactions, a real temporary database. Ada (ALICE) plays in Masks (KEEPER, #table);
Psychology is set to 60, so 10 is an Extreme success.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from engine.rolling import dice
from tests.fakes import HAVE_DISCORD, check_controls
from tests import test_roll_discord as base
from tests.test_roll_discord import ALICE, BOB, GUILD, KEEPER, LOUNGE, TABLE, d100, it


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class KeeperConcealedChecksTests(unittest.TestCase):
    tearDown = base.RollDiscordTests.tearDown
    arun = base.RollDiscordTests.arun
    conn = base.RollDiscordTests.conn

    def setUp(self):
        base.RollDiscordTests.setUp(self)
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Psychology", 60)
            svc = CampaignService(c)
            self.camp = svc.create(KEEPER, "Masks", channel_id=TABLE, guild_id=GUILD)
            svc.invite(KEEPER, self.camp.id, ALICE)
            svc.join(ALICE, self.camp.id, self.ada_id)
            svc.create(BOB, "Other")                       # BOB keeps another campaign

    def shown(self, number):
        with self.conn() as db:
            return db.execute("SELECT shown_id FROM tests WHERE test_id=?", (number,)).fetchone()[0]

    def keeper(self, name, uid, *args, **kw):
        interaction = it(uid, TABLE)
        interaction.client = self.bot                      # as Discord gives it
        cmd = self.keeper_cog.app_command.get_command(name)
        self.arun(cmd.callback(self.keeper_cog, interaction, *args, **kw))
        return interaction.response.calls[0]

    def concealed(self, natural=10):
        d100(natural)
        return self.keeper("check", KEEPER, str(self.ada_id), "Psychology")

    def test_keeper_sees_the_sheet_others_are_refused(self):
        kind, args, kw = self.keeper("sheet", KEEPER, "Ada")
        self.assertTrue(kw["ephemeral"])
        embed = kw["embed"]
        text = embed.title + (embed.description or "") + "".join(f.name + f.value for f in embed.fields)
        self.assertIn("Ada", embed.title)
        self.assertIn("Psychology", text)
        self.assertIn("60", text)
        from apps.discord_bot.keeper.keeper_views import render_detail
        from apps.discord_bot.posts.panels import Ctx
        _, view = render_detail(Ctx(self.db, KEEPER, GUILD), self.camp.id, self.ada_id)   # the panel's Sheet button
        press = it(KEEPER, TABLE)
        press.client = self.bot
        self.arun(view._sheet(press))
        self.assertEqual(press.response.calls[0][2]["embed"].title, embed.title)
        for uid in (ALICE, BOB):                           # the player; a Keeper of another campaign
            kind, args, kw = self.keeper("sheet", uid, str(self.ada_id), campaign=str(self.camp.id))
            self.assertNotIn("embed", kw)
            self.assertTrue(kw.get("ephemeral"))

    def test_failed_private_check_delivers_only_the_keepers_recovery_route(self):
        made = it(KEEPER, TABLE)
        made.client = self.bot
        send = made.response.send_message

        async def fail_card(*args, **kw):
            if "embed" in kw:
                raise TimeoutError()
            return await send(*args, **kw)

        made.response.send_message = fail_card
        d100(10)
        check = self.keeper_cog.app_command.get_command("check")
        self.arun(check.callback(self.keeper_cog, made, str(self.ada_id), "Psychology"))
        (_, args, kw), = made.response.calls
        self.assertTrue(kw["ephemeral"])
        self.assertIn("private reply", args[0])
        self.assertIn(f"/rolls code:{self.shown(1)}", args[0])
        with self.conn() as c:
            self.assertFalse(c.execute("SELECT 1 FROM posts").fetchone())

    def test_concealed_check_is_private_stored_logged_and_offers_no_luck_or_push(self):
        kind, args, kw = self.concealed()
        self.assertTrue(kw["ephemeral"])
        self.assertIn("Concealed check for **Ada**", kw["embed"].description)
        self.assertIn("EXTREME SUCCESS", kw["embed"].title)
        self.assertEqual([b.label for b in kw["view"].children], ["Post it"])
        with self.conn() as c:
            row = c.execute("SELECT roll_id, user_id, investigator_id, visibility, luck_scope, campaign_id "
                            "FROM rolls").fetchone()
            self.assertEqual(tuple(row)[1:], (str(KEEPER), self.ada_id, "private", "none", self.camp.id))
            ev = c.execute("SELECT actor_user_id, investigator_id, ref_id FROM campaign_events "
                           "WHERE kind='concealed_roll'").fetchone()
            self.assertEqual(tuple(ev), (str(KEEPER), self.ada_id, row[0]))
            from cocbot.rolls.push import can_push
            from cocbot.rolls.service import RollService
            svc = RollService(c)
            roll = svc.get(KEEPER, row[0])
            self.assertFalse(svc.luck_status(KEEPER, roll.id).eligible)
            self.assertIsNone(c.execute("SELECT 1 FROM posts").fetchone())
            self.assertFalse(can_push(svc, roll))
            from cocbot.campaigns.service import CampaignService
            self.assertIn(f"concealed check: #{roll.shown} Psychology 60",
                          __import__("cocbot.ui.keeper_text", fromlist=["x"]).event_line(
                              CampaignService(c).history(KEEPER, self.camp.id, limit=1)[0], "en"))
        from cocbot.rolls import history as roll_history
        from engine.discord import cards
        from engine.table import results
        self.assertFalse(results.note_post(self.db, None, roll.id, str(TABLE), "901"))
        self.assertNotIn("Psychology", cards.draw(roll_history.recent(self.db, ALICE, "en"), "en").description or "")

    def test_waiting_verifies_a_concealed_source_across_channels_and_campaigns(self):
        from apps.discord_bot.posts.questions import Decision, posted
        from cocbot.campaigns import waiting
        from cocbot.campaigns.service import CampaignService
        view = self.concealed()[2]["view"]
        cid = self.camp.id
        with self.conn() as db:
            svc = CampaignService(db)
            svc.link_channel(KEEPER, cid, LOUNGE, GUILD)
            svc.set_assistant(KEEPER, cid, BOB, True)
            other = db.execute("SELECT campaign_id FROM campaigns WHERE name='Other'").fetchone()[0]
            svc.set_assistant(BOB, other, KEEPER, True)
            svc.link_channel(BOB, other, LOUNGE + 1, GUILD)
            roll = db.execute("SELECT roll_id FROM rolls").fetchone()[0]
            for campaign, channel in ((cid, LOUNGE), (other, LOUNGE + 1)):
                prompt = Decision(SimpleNamespace()).ask(self.db, "int", "keeper", campaign=campaign,
                                                         roll=roll, channel=channel)
                posted(prompt, SimpleNamespace(id=10004 + campaign, flags=SimpleNamespace(ephemeral=False)))
            own, = waiting.keeper_waiting(db, cid, keeper=KEEPER)
            self.assertEqual((own.kind, own.roll_id, own.message_id), ("int", None, None))
            self.assertTrue(own.concealed)
            self.assertFalse(waiting.keeper_waiting(db, cid, keeper=BOB))
            self.assertFalse(waiting.keeper_waiting(db, other, keeper=KEEPER))
        self.press(view)
        with self.conn() as db:
            for viewer in (KEEPER, BOB):
                public, = waiting.keeper_waiting(db, cid, keeper=viewer)
                self.assertFalse(public.concealed)
                self.assertEqual((public.channel_id, public.message_id, public.roll_id),
                                 (str(LOUNGE), str(10004 + cid), None))
                self.assertFalse(waiting.keeper_waiting(db, other, keeper=viewer))

    def test_primary_keeper_reads_an_assistants_check(self):
        from apps.discord_bot.keeper.history_posts import render_history
        from apps.discord_bot.keeper.keeper_views import render_detail
        from apps.discord_bot.posts.panels import Ctx
        from cocbot.campaigns.service import CampaignService
        from engine.discord.report import file as report
        cid, other = self.camp.id, 300000000000000088
        with self.conn() as db:
            for uid in (BOB, other):
                CampaignService(db).set_assistant(KEEPER, cid, uid, True)
        d100(95)
        card = self.keeper("check", BOB, "Ada", "SAN")[2]
        rid = self.shown(card["view"].roll_id)
        for viewer in (KEEPER, BOB, other):
            ctx = Ctx(self.db, viewer, GUILD, "en", TABLE)
            detail = render_detail(ctx, cid, self.ada_id)[0]
            visible = viewer in (KEEPER, BOB)
            self.assertEqual(f"#{rid}" in detail.description, visible)
            self.assertEqual("concealed check" in " ".join(f.value for f in detail.fields), visible)
            for iid in (None, self.ada_id):
                history = render_history(ctx, cid, iid)[0]
                self.assertEqual(f"concealed check: #{rid}" in history.description, visible)
        with self.conn() as db:
            for viewer in (KEEPER, BOB, other, ALICE):
                body = report(db, viewer, GUILD, TABLE, None, "Check").body
                line = next((s for s in body.splitlines() if f"#{rid} concealed " in s), "")
                if viewer in (KEEPER, BOB):
                    self.assertIn("SAN 45", line)
                    self.assertIn("95 FAIL", line)
                else:
                    self.assertFalse(line)
            CampaignService(db).set_assistant(KEEPER, cid, BOB, False)
            self.assertTrue(any(e.kind == "concealed_roll" for e in CampaignService(db).history(KEEPER, cid)))

    def test_post_it_changes_who_sees_a_failed_san_reminder(self):
        from apps.discord_bot.keeper.history_posts import render_history
        from apps.discord_bot.keeper.keeper_views import render_detail
        from apps.discord_bot.keeper.roster_views import render_roster
        from apps.discord_bot.posts.panels import Ctx
        from cocbot.campaigns.service import CampaignService
        from cocbot.rolls import history
        from engine.table import results
        from engine.text.i18n import render
        with self.conn() as db:
            CampaignService(db).set_assistant(KEEPER, self.camp.id, BOB, True)
        d100(95)
        check = self.keeper("check", KEEPER, "Ada", "SAN")[2]
        rid = check["view"].roll_id
        code = self.shown(rid)

        def verify(posted, linked=False):
            for lang in ("en", "zh"):
                private = render("rolls_private", lang)
                detail = history.detail(self.db, KEEPER, rid, lang)
                for page in (history.recent(self.db, KEEPER, lang), detail):
                    self.assertEqual(private in page.lines[0], not posted)
                self.assertIn(render("rolls_public", lang) if posted else private, detail.fields[1][1])
                for viewer in (KEEPER, BOB):
                    ctx = Ctx(self.db, viewer, GUILD, lang, TABLE)
                    card = render_detail(ctx, self.camp.id, self.ada_id)[0]
                    visible = posted or viewer == KEEPER
                    line = render("ev_concealed_roll", lang, new=f"#{code}")
                    self.assertEqual(line in " ".join(f.value for f in card.fields), visible)
                    for target in (None, self.ada_id):
                        full, _ = render_history(ctx, self.camp.id, target)
                        self.assertEqual(line in full.description, visible)
                    for panel in (render_roster(ctx, self.camp.id)[0], card):
                        text = panel.description
                        self.assertEqual(render("wl_involuntary", lang) in text, visible)
                        self.assertEqual(render("wl_own_roll", lang) in text, visible and not posted)
                        self.assertEqual(f"<#{TABLE}> · #{code}" in text, visible)
                        if linked:
                            self.assertIn(f"https://discord.com/channels/{GUILD}/{TABLE}/901", text)
                        else:
                            self.assertNotIn("https:", text)

        verify(False)
        sent = SimpleNamespace(id=901, channel_id=TABLE, flags=SimpleNamespace(ephemeral=True))
        self.press(check["view"], sent=sent)
        verify(False)
        sent.flags.ephemeral = False
        self.press(check["view"], embeds=[check["embed"]], sent=sent)
        verify(True, linked=True)
        with self.conn() as db:
            self.assertIsNone(results.post_id(db, rid, str(TABLE)))
            svc = CampaignService(db)
            svc.link_channel(KEEPER, self.camp.id, LOUNGE, GUILD)
            svc.unlink_channel(KEEPER, self.camp.id, TABLE)
        verify(True)

    def test_hidden_checks_leave_five_visible_changes_on_the_card(self):
        from apps.discord_bot.keeper.keeper_views import render_detail
        from apps.discord_bot.posts.panels import Ctx
        from cocbot.campaigns.service import CampaignService
        from engine.text.i18n import render
        with self.conn() as db:
            CampaignService(db).set_assistant(KEEPER, self.camp.id, BOB, True)
        d100(35, 20)
        older = self.keeper("check", BOB, "Ada", "Psychology")[2]["view"]
        own = self.keeper("check", BOB, "Ada", "Psychology")[2]["view"]
        d100(95)
        public = self.keeper("check", KEEPER, "Ada", "SAN")[2]["view"]
        self.press(public, sent=SimpleNamespace(id=901, channel_id=TABLE, flags=SimpleNamespace(ephemeral=False)))
        hidden = [self.shown(self.concealed()[2]["view"].roll_id) for _ in range(5)]

        def recent(viewer):
            card = render_detail(Ctx(self.db, viewer, GUILD, "en", TABLE), self.camp.id, self.ada_id)[0]
            return next(f.value for f in card.fields if f.name == render("kp_recent", "en"))

        assistant = recent(BOB)
        self.assertIn(f"#{self.shown(own.roll_id)} Psychology 60", assistant)
        self.assertIn(f"#{self.shown(public.roll_id)} SAN 45", assistant)
        self.assertIn(f"#{self.shown(older.roll_id)} Psychology 60", assistant)
        self.assertEqual(len(assistant.splitlines()), 5)
        keeper = recent(KEEPER)
        for rid in hidden:
            self.assertNotIn(f"#{rid} Psychology", assistant)
            self.assertIn(f"#{rid} Psychology", keeper)
        self.assertNotIn(f"#{self.shown(public.roll_id)} SAN", keeper)

    def test_reveal_in_another_thread_keeps_its_link_from_the_parent(self):
        import discord
        from apps.discord_bot.keeper.keeper_views import render_detail
        from apps.discord_bot.keeper.roster_views import render_roster
        from apps.discord_bot.posts.panels import Ctx
        from cocbot.campaigns.service import CampaignService
        from engine.storage.channel_links import in_channel
        scene = SimpleNamespace(id=710000000000000001, parent_id=LOUNGE, type=discord.ChannelType.public_thread)
        scene.send = AsyncMock(return_value=SimpleNamespace(id=940, channel=scene, flags=SimpleNamespace(ephemeral=False)))
        cid = self.camp.id
        with self.conn() as db:
            svc = CampaignService(db)
            svc.set_assistant(KEEPER, cid, BOB, True)
            svc.unlink_channel(KEEPER, cid, TABLE)  # Start in an unlinked prep channel.
            svc.link_channel(KEEPER, cid, scene.id, GUILD)
            svc.link_channel(KEEPER, cid, LOUNGE, GUILD)
        d100(95)
        view = self.keeper("check", KEEPER, "Ada", "SAN", campaign=str(cid))[2]["view"]
        self.press(view, remote=scene)
        with self.conn() as db:
            CampaignService(db).unlink_channel(KEEPER, cid, scene.id)
        url = f"https://discord.com/channels/{GUILD}/{scene.id}/940"
        for channel, parent in ((LOUNGE, None), (scene.id, LOUNGE)):
            with in_channel(channel, parent):
                ctx = Ctx(self.db, BOB, GUILD, "en", channel)
                self.assertIn(url, render_roster(ctx, cid)[0].description)
                self.assertIn(url, render_detail(ctx, cid, self.ada_id)[0].description)
        with self.conn() as db:
            other = db.execute("SELECT campaign_id FROM campaigns WHERE name='Other'").fetchone()[0]
            CampaignService(db).link_channel(BOB, other, scene.id, GUILD)
        ctx = Ctx(self.db, BOB, GUILD, "en", LOUNGE)
        self.assertNotIn(url, render_roster(ctx, cid)[0].description)

    def test_ephemeral_replies_on_either_path_leave_post_it_available(self):
        from cocbot.campaigns.concealed import was_posted
        from cocbot.campaigns.service import CampaignService
        view = self.concealed()[2]["view"]
        private = SimpleNamespace(id=930, flags=SimpleNamespace(ephemeral=True))
        remote = SimpleNamespace(id=LOUNGE, send=AsyncMock(return_value=private))
        self.press(view, sent=private)
        with self.conn() as db:
            self.assertFalse(was_posted(db, self.camp.id, view.roll_id))
            self.assertFalse(view.is_finished())
            svc = CampaignService(db)
            svc.link_channel(KEEPER, self.camp.id, LOUNGE, GUILD)
            svc.unlink_channel(KEEPER, self.camp.id, TABLE)
        self.press(view, remote=remote)
        remote.send.assert_awaited_once()
        with self.conn() as db:
            self.assertFalse(was_posted(db, self.camp.id, view.roll_id))
        self.assertFalse(view.is_finished())

    def press(self, view, channel=TABLE, embeds=(), sent=None, remote=None):
        """Post it; the Keeper's private message as edited after the post, if it was."""
        press = it(KEEPER, channel)
        if remote is not None:
            press.client = SimpleNamespace(db_path=self.db, get_channel={remote.id: remote}.get)
        if sent is not None:
            press.followup.send = AsyncMock(return_value=sent)
        press.message = SimpleNamespace(embeds=list(embeds))
        press.edited = []

        async def edit_original_response(**kw):
            check_controls(kw.get("view"), sent=kw)
            press.edited.append(kw)
        press.edit_original_response = edit_original_response
        self.arun(view.post_button.callback(press))
        return press

    def test_concealed_check_gets_the_automatic_talent_die_check_gives(self):
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        from tests.helpers import SeqRandom
        from tests.test_roll_discord import FULL
        pulp_channel = 700000000000000077
        with self.conn() as c:                     # Rex: a Pulp hero with Keen Vision, Spot Hidden 60, in a Pulp campaign
            inv = InvestigatorService(c)
            rex = inv.create(BOB, "Rex", ruleset="pulp")
            PulpService(c).set_archetype(BOB, rex.id, "beefcake")
            inv.set_characteristics(BOB, rex.id, FULL)
            rex_id = inv.finalize(BOB, rex.id).id
            inv.set_skill(BOB, rex_id, "Spot Hidden", 60)
            PulpService(c).add_talent(BOB, rex_id, "keen_vision", "pulp", "award")
            svc = CampaignService(c)
            camp = svc.create(KEEPER, "Pulp", channel_id=pulp_channel, guild_id=GUILD)
            svc.set_rules(KEEPER, camp.id, ruleset="pulp")
            svc.invite(KEEPER, camp.id, BOB)
            svc.join(BOB, camp.id, rex_id)
        dice.set_rng(SeqRandom([3, 7, 2]))         # ones 3; tens 7 and 2: 73 and 23, the bonus die keeps 23
        check = it(BOB, pulp_channel)
        self.arun(self.bot.tree.get_command("check").callback(check, "Spot Hidden", 0, None))
        self.assertIn("HARD SUCCESS", check.response.calls[0][2]["embed"].title)
        dice.set_rng(SeqRandom([3, 7, 2]))
        kw = self.keeper("check", KEEPER, str(rex_id), "Spot Hidden", campaign=str(camp.id))[2]
        self.assertIn("HARD SUCCESS", kw["embed"].title)
        self.assertIn("Keen Vision", kw["embed"].description)

    def test_concealed_bonus_success_rules_out_a_manual_tick(self):
        d100(15, 22)
        text = self.keeper("check", KEEPER, "Ada", "Psychology", bonus=1)[2]["embed"].description
        self.assertIn("not earned — the roll used a bonus die", text)
        self.assertNotIn("ticks it by hand", text)

    def test_post_it_that_cannot_post_keeps_the_button_and_a_retry_posts(self):
        view = self.concealed()[2]["view"]
        failed = self.press(view, LOUNGE)                  # sent from elsewhere: the channel cannot be reached here
        self.assertEqual(failed.edited, [])
        (said,) = failed.followup.calls
        self.assertIn("Could not post it", said[0][0])
        self.assertFalse(view.is_finished())
        with self.conn() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM campaign_events WHERE kind='concealed_post'")
                             .fetchone()[0], 0)
        retry = self.press(view)
        self.assertIsNone(retry.edited[0]["view"])
        self.assertIn("Rolled by the Keeper", retry.followup.calls[0][1]["embed"].description)
        with self.conn() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM campaign_events WHERE kind='concealed_post'")
                             .fetchone()[0], 1)

    def test_the_card_stops_saying_secret_once_posted(self):
        kw = self.concealed()[2]
        before = kw["embed"].description.splitlines()
        (secret,) = [n for n in before if "only you see it" in n]
        (edited,) = self.press(kw["view"], embeds=[kw["embed"]]).edited
        self.assertEqual(edited["content"], "Posted in the campaign's channel.")
        self.assertEqual(edited["embed"].description.splitlines(), [n for n in before if n != secret])

    def test_post_it_from_history_redraws_the_private_detail(self):
        self.concealed()
        code = self.shown(1)

        def detail():
            request = it(KEEPER, TABLE)
            self.arun(self.bot.tree.get_command("rolls").callback(request, code=code))
            return request.response.calls[0][2]
        opened = detail()
        edited = self.press(opened["view"], embeds=[opened["embed"]]).edited[0]
        self.assertIsNone(edited["view"])
        self.assertNotEqual(opened["embed"].description, edited["embed"].description)
        self.assertEqual(edited["embed"].to_dict(), detail()["embed"].to_dict())

    def test_retry_after_lost_reveal_response_has_no_second_ping(self):
        view = self.concealed()[2]["view"]
        press = it(KEEPER, TABLE)
        press.followup.send = AsyncMock(side_effect=[TimeoutError(), SimpleNamespace()])
        self.arun(view.post_button.callback(press))
        first = press.followup.send.await_args_list[0].kwargs
        self.assertEqual(first["allowed_mentions"].to_dict()["users"], [ALICE])
        from engine.table import results
        from apps.discord_bot.keeper.sheet_and_check import recover_post
        with self.conn() as db:
            self.assertIsNone(results.reveal_address(db, view.roll_id))
            self.assertTrue(results.publication_pending(db, view.roll_id))
            restored = recover_post(db, self.db, KEEPER, TABLE, view.roll_id, "Keeper", "en")
        retry = self.press(restored)
        with self.conn() as db:
            self.assertFalse(results.publication_pending(db, view.roll_id))
        self.assertNotIn("content", retry.followup.calls[0][1])
        self.assertNotIn("allowed_mentions", retry.followup.calls[0][1])

    def test_post_it_posts_once(self):
        view = self.concealed()[2]["view"]
        press = self.press(view)
        self.assertIsNone(press.edited[0]["view"])
        (posted,) = press.followup.calls
        self.assertNotIn("ephemeral", posted[1])
        self.assertIn("Rolled by the Keeper", posted[1]["embed"].description)
        self.assertIn(f"<@{ALICE}>", posted[1]["content"])
        self.assertEqual(posted[1]["allowed_mentions"].to_dict(), {"users": [ALICE], "parse": []})
        again = it(KEEPER, TABLE)
        self.arun(view.post_button.callback(again))
        self.assertIn("already been posted", str(again.response.calls[0]))
        self.assertEqual(again.followup.calls, [])
        with self.conn() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM campaign_events WHERE kind='concealed_post'")
                             .fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
