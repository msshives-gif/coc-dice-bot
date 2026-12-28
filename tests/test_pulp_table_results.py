"""A /pulp table result carried through (docs/PULP.md "Table results carried through").

Masks (Pulp) at TABLE with Ada and Erin (both SAN 45 as made). By hand: Power surge (failed casting 16) with
1D10 POW 3 and 1D10 SAN 4 is POW 99 -> 102 and SAN 45 -> 41; Rage (real-time bout 3) with 1D10 rounds 5 is the
condition "Rage, 5 rounds".
"""
import asyncio
import unittest
from types import SimpleNamespace

from tests import test_keeper_adjust as rs
from tests import test_pulp_discord_play as play
from tests.fakes import HAVE_DISCORD
from tests.test_roll_followups import Message
from tests.test_keeper_adjust import ALICE, KEEPER, TABLE
from engine.discord.controls import bare


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class PulpTableResultsTests(rs.KeeperAdjustBase):
    def table(self, key, *dice, inv):
        play.feed(*dice)
        i = play.it(KEEPER, TABLE)
        self.arun(self.pulp.app_command.get_command("table").callback(self.pulp, i, play.choice(key), inv))
        return i.response.calls[0][2]["view"]

    def click(self, button, i, *, restart=False):
        import discord
        from tests.fakes import source_message
        from engine.discord import decisions
        i.type, i.client = discord.InteractionType.component, self.bot
        source_message(i, button.view, button.view.children.index(button))
        self.arun(decisions.restore(i, bare(button.custom_id)) if restart else button.callback(i))

    def press(self, button, uid=KEEPER, *, restart=False):
        i = play.it(uid, TABLE, message=Message())
        PulpTableResultsTests.click(self, button, i, restart=restart)
        return play.text_of(i.response.calls[0])

    def sheet(self, iid):
        return self.q("SELECT san_current, char_pow FROM investigators WHERE investigator_id=?", iid)[0]

    def queued_private_press(self, button, user):
        import discord
        from engine.discord import delivery
        from tests.fakes import checked_edit, source_message
        message = SimpleNamespace(id=724, flags=SimpleNamespace(ephemeral=True))
        it = play.it(user, TABLE, message=message)
        it.type, it.client = discord.InteractionType.component, self.bot
        source_message(it, button.view, button.view.children.index(button))
        edits = []
        it.edit_original_response = checked_edit(edits)

        async def exercise():
            acknowledged = asyncio.Event()
            defer = it.response.defer

            async def acknowledge(**kwargs):
                await defer(**kwargs)
                acknowledged.set()

            it.response.defer = acknowledge
            async with delivery.edit_lock(self.db, TABLE, message.id):
                task = asyncio.create_task(button.callback(it))
                await asyncio.wait_for(acknowledged.wait(), 2)
                self.assertFalse(edits)
            await task
            self.assertEqual(len(edits), 1)
            self.assertTrue(all(b.disabled for b in getattr(edits[0]["view"], "children", ())))

        self.arun(exercise())

    def test_the_bouts_usual_hours_fill_a_missing_duration_in_both_rulesets(self):
        for key in ("bout_summary_7e", "bout_summary"):
            play.feed(4, 7)
            call = self.pulp_cmd("table", play.it(KEEPER, TABLE), play.choice(key))
            self.assertIn("7 hours", play.text_of(call))

    def test_apply_changes_the_named_investigator_once(self):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as conn:
            InvestigatorService(conn).set_characteristics(rs.ERIN, self.erin_id, {"POW": 99})
        ada, erin = self.sheet(self.ada_id), self.sheet(self.erin_id)
        view = self.table("failed_casting", 16, 3, 4, 2, inv="Erin")
        self.assertIn("Only a Keeper or assistant of this campaign", self.press(view.apply_button, ALICE))
        self.assertEqual(self.sheet(self.erin_id), erin)
        self.assertIn("SAN 45 → 41", self.press(view.apply_button))
        self.assertEqual(self.sheet(self.erin_id), (41, 102))
        self.assertEqual(self.sheet(self.ada_id), ada)                   # the other participant untouched
        self.assertIn("used already", self.press(view.apply_button))
        self.assertEqual(self.sheet(self.erin_id), (41, 102))
        logged = self.q("SELECT kind, field, old_value, new_value FROM campaign_events WHERE campaign_id=? AND "
                        "investigator_id=? AND kind IN ('resource', 'pulp_pow') ORDER BY event_id", self.cid, self.erin_id)
        self.assertEqual(sorted(logged), [("pulp_pow", "pow", "99", "102"), ("resource", "san", "45", "41")])

    def test_power_surge_waits_for_the_bout_ruling_and_applies_once(self):
        from cocbot.campaigns.sanity_bouts import record_bout
        record_bout(self.reader, KEEPER, self.cid, self.ada_id, "bout_real_time", "Amnesia")
        result = self.table("failed_casting", 16, 3, 4, 2, inv="Ada")
        ask = play.it(KEEPER, TABLE, message=Message())
        self.click(result.apply_button, ask)
        self.assertEqual(self.sheet(self.ada_id), (45, 45))
        self.queued_private_press(ask.response.calls[0][2]["view"].still_button, KEEPER)
        self.press(result.apply_button)
        self.assertEqual(self.sheet(self.ada_id), (45, 48))

    def test_add_as_condition(self):
        view = self.table("bout_real_time", 3, 5, inv="Ada")
        self.assertIn("Only a Keeper or assistant of this campaign", self.press(view.condition_button, ALICE))
        self.assertIn("Rage, 5 rounds", self.press(view.condition_button))
        self.assertEqual(self.q("SELECT investigator_id, label FROM campaign_conditions WHERE campaign_id=?", self.cid),
                         [(self.ada_id, "Rage, 5 rounds")])
        self.assertIn("used already", self.press(view.condition_button))

    def test_rolled_phobia_explains_the_trigger_after_the_bout_post(self):
        from cocbot.campaigns.service import CampaignService
        view = self.table("bout_real_time", 9, 3, inv="Ada")
        play.feed(1)
        pick = play.it(KEEPER, TABLE, message=Message())
        self.click(view.pick_button, pick)
        post = pick.response.calls[0]
        self.assertIn("bathing", play.text_of(post))
        self.press(post[2]["view"].children[0])
        condition, = CampaignService(self.reader).conditions(self.cid, self.ada_id)
        self.assertEqual(condition.label, "Phobia: Ablutophobia")
        self.assertIn("bathing", condition.shown("en"))

    def test_recovered_phobia_and_original_add_share_one_condition(self):
        view = self.table("bout_real_time", 9, 3, inv="Ada")
        play.feed(1)
        pick = play.it(KEEPER, TABLE, message=Message())
        self.click(view.pick_button, pick)
        add = pick.response.calls[0][2]["view"].children[0]
        play.feed(26)  # a second roll would name a different phobia
        self.press(add, restart=True)
        self.assertIn("used already", self.press(view.condition_button))
        self.assertIn("used already", self.press(add))
        self.assertEqual(self.q("SELECT label FROM campaign_conditions"), [("Phobia: Ablutophobia",)])

    def test_robbed_roll_survives_restart_once_for_the_owner(self):
        view = self.table("bout_summary", 2, 3, inv="Ada")
        play.feed(2, 3)
        self.press(view.robbed_button, ALICE, restart=True)
        self.assertIn("Luck roll #1 succeeded", self.press(view.robbed_button, ALICE))
        self.assertEqual(self.q("SELECT natural FROM rolls"), [(32,)])

    def test_recovered_phobia_roll_leads_to_the_original_add(self):
        from cocbot.campaigns.waiting import keeper_waiting
        view = self.table("bout_real_time", 9, 3, inv="Ada")
        self.assertEqual([q.kind for q in keeper_waiting(self.reader, self.cid, keeper=KEEPER)], ["table.mark"])
        play.feed(1)
        pick = play.it(KEEPER, TABLE, message=Message())
        self.click(view.pick_button, pick, restart=True)
        self.assertIn("Ablutophobia", self.press(view.pick_button))
        self.press(pick.response.calls[0][2]["view"].children[0])
        self.assertEqual(self.q("SELECT label FROM campaign_conditions"), [("Phobia: Ablutophobia",)])

    def test_hit_rivals_while_first_reply_is_in_flight(self):
        import discord
        from tests.fakes import source_message

        play.PulpDiscordTests.give(self, "insane_constitution", "insane", "insanity")
        result = self.table("failed_casting", 12, 2, 3, inv="Ada")
        ask = play.it(KEEPER, TABLE, message=Message())
        self.click(result.apply_button, ask)
        hit = ask.response.calls[0][2]["view"]
        before = self.q("SELECT hp_current FROM investigators WHERE investigator_id=?", self.ada_id)[0][0]

        async def compete():
            shown, release = asyncio.Event(), asyncio.Event()
            first = play.it(ALICE, TABLE, message=Message())
            first.type, first.client = discord.InteractionType.component, self.bot
            source_message(first, hit, 1)
            send = first.response.send_message

            async def delayed(*args, **kw):
                shown.set()
                await release.wait()
                return await send(*args, **kw)

            first.response.send_message = delayed
            writing = asyncio.create_task(hit.take.callback(first))
            try:
                await asyncio.wait_for(shown.wait(), 3)
                for button in (hit.resist, hit.take):
                    rival = play.it(KEEPER, TABLE, message=first.message)
                    rival.type, rival.client = discord.InteractionType.component, self.bot
                    source_message(rival, hit, hit.children.index(button))
                    await button.callback(rival)
                    self.assertTrue(rival.response.calls[0][2]["ephemeral"])
            finally:
                release.set()
                await writing

        self.arun(compete())
        self.assertEqual(self.q("SELECT hp_current FROM investigators WHERE investigator_id=?", self.ada_id),
                         [(before - 2,)])
        self.assertEqual(self.q("SELECT natural FROM rolls"), [])

    def test_lost_hit_and_demoted_keeper_do_not_consume_apply(self):
        from cocbot.campaigns.service import CampaignService
        play.PulpDiscordTests.give(self, "insane_constitution", "insane", "insanity")
        post = self.table("failed_casting", 12, 2, 3, inv="Ada")
        first = play.it(rs.CAROL, TABLE, message=Message())
        self.click(post.apply_button, first)
        self.assertFalse(post.apply_button.disabled)
        self.assertEqual(self.q("SELECT status FROM questions WHERE kind='table'"), [("open",)])
        CampaignService(self.reader).set_assistant(KEEPER, self.cid, rs.CAROL, False)
        self.press(first.response.calls[0][2]["view"].take, ALICE)
        self.assertEqual(self.q("SELECT status FROM questions WHERE kind='table.hit'"), [("stale",)])
        # No message id was returned for this replacement. The parent must let us get it back.
        self.press(post.apply_button)
        retry = play.it(KEEPER, TABLE, message=Message())
        self.click(post.apply_button, retry, restart=True)
        self.assertTrue(retry.response.calls[0][2]["ephemeral"])
        self.press(retry.response.calls[0][2]["view"].take, ALICE)
        self.assertEqual(self.values()[0], 22)
        self.assertEqual(self.q("SELECT kind FROM questions WHERE status='open'"), [])

    def test_delivered_hit_is_reoffered_privately_with_one_identity(self):
        from engine.discord import post_views
        play.PulpDiscordTests.give(self, "insane_constitution", "insane", "insanity")
        post = self.table("failed_casting", 12, 2, 3, inv="Ada")
        ask = play.it(KEEPER, TABLE, message=Message())
        self.click(post.apply_button, ask)
        hit = ask.response.calls[0][2]["view"]
        msg = Message()
        msg.id, msg.flags, msg.channel = 723, SimpleNamespace(ephemeral=False), SimpleNamespace(id=TABLE)
        post_views.hold(hit, msg)
        retry = play.it(rs.CAROL, TABLE, message=Message())
        self.click(post.apply_button, retry, restart=True)
        reply = retry.response.calls[0]
        self.assertTrue(reply[2]["ephemeral"])
        self.assertIn(f"/{TABLE}/723", play.text_of(reply))
        copy = reply[2]["view"]
        self.assertEqual(copy.take.custom_id, hit.take.custom_id)
        self.queued_private_press(copy.take, rs.CAROL)
        self.assertIn("used already", self.press(hit.take, ALICE))
        self.assertEqual(self.values()[0], 22)

    def test_changed_zero_hit_releases_the_saved_damage(self):
        from cocbot.campaigns.service import CampaignService
        CampaignService(self.reader).leave(rs.BOB, self.lamp)
        self.put(iid=self.bob_id, hp=0)
        play.feed(12, 2, 3)
        draw = self.pulp_cmd("table", play.it(rs.BOB), play.choice("failed_casting"))[2]["view"]
        ask = play.it(rs.BOB, message=Message())
        self.click(draw.apply_button, ask)
        self.put(iid=self.bob_id, hp=5)
        kill = play.it(rs.BOB, message=Message())
        self.click(ask.response.calls[0][2]["view"].kill, kill)
        self.assertIn("new ruling", play.text_of(kill.response.calls[0]))
        self.assertEqual(self.q("SELECT status FROM questions WHERE kind='table.hit'"), [("stale",)])
        self.click(draw.apply_button, play.it(rs.BOB, message=Message()), restart=True)
        self.assertEqual(self.values(self.bob_id)[0], 3)

    def test_lost_first_draw_returns_the_control_privately(self):
        import discord
        it = play.it(KEEPER, TABLE)
        send = it.response.send_message

        async def denied(*args, **kw):
            if not kw.get("ephemeral"):
                raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "No permission")
            return await send(*args, **kw)

        it.response.send_message = denied
        play.feed(12, 2, 5)
        result = self.pulp_cmd("table", it, play.choice("failed_casting"), "Ada")
        self.assertTrue(result[2]["ephemeral"])
        self.press(result[2]["view"].apply_button)
        self.assertEqual(self.values()[0], 22)

    def test_unposted_crisis_leaves_manual_instructions_with_keeper(self):
        import discord
        it = play.it(KEEPER, TABLE)
        send = it.response.send_message

        async def refused(*args, **kw):
            if not kw.get("ephemeral"):
                raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Blocked")
            return await send(*args, **kw)

        it.response.send_message = refused
        play.feed(1, 4)
        reply = self.pulp_cmd("table", it, play.choice("bout_summary"), "Ada")
        self.assertTrue(reply[2]["ephemeral"])
        self.assertFalse(reply[2].get("view"))
        self.assertIn("/keeper panel", play.text_of(reply))
        self.assertIn("/check Luck", play.text_of(reply))
        self.assertIn("suspended", play.text_of(reply))
        self.assertNotIn("presses", play.text_of(reply))
        self.assertEqual(self.q("SELECT answer FROM questions WHERE kind='amnesia'"), [("not posted",)])
        self.assertEqual(self.q("SELECT bot_key FROM campaign_conditions WHERE removed_at IS NULL"),
                         [("talents_suspended",)])

    def test_personal_reading_does_not_follow_a_new_link(self):
        from cocbot.campaigns.service import CampaignService
        svc = CampaignService(self.reader)
        svc.leave(ALICE, self.cid)
        play.feed(2, 4)
        draw = self.pulp_cmd("table", play.it(ALICE, play.LOUNGE), play.choice("bout_summary"))[2]["view"]
        it = play.it(ALICE, play.LOUNGE, message=Message())
        send = it.response.send_message

        async def link(*args, **kw):
            sent = await send(*args, **kw)
            svc.link_channel(KEEPER, self.lamp, play.LOUNGE, play.GUILD)
            return sent

        it.response.send_message = link
        play.feed(2, 3)
        self.click(draw.robbed_button, it)
        self.assertFalse(it.message.edits)
        self.assertTrue(any("Treasured Possession" in str(a) for a, kw in it.followup.calls))
        self.assertTrue(all(kw.get("ephemeral") for _, kw in it.followup.calls))

    def test_failed_fallback_cannot_release_guarded_change_to_sweep(self):
        import discord
        from cocbot.campaigns.service import CampaignService
        from engine.discord import announcer
        post = self.table("bout_real_time", 3, 5, inv="Ada")
        it = play.it(KEEPER, TABLE, message=Message())
        send, attempts = it.response.send_message, []

        async def block(*args, **kw):
            attempts.append(kw.get("ephemeral"))
            if len(attempts) == 1:
                # Even an interruption here must leave no public retry behind.
                svc = CampaignService(self.reader)
                svc.unlink_channel(KEEPER, self.cid, TABLE)
                svc.link_channel(KEEPER, self.lamp, TABLE, play.GUILD)
            if len(attempts) <= 2:
                raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Blocked")
            return await send(*args, **kw)

        it.response.send_message = block
        self.click(post.condition_button, it)
        self.arun(announcer.sweep(self.db, it=it))
        self.assertTrue(all(kw.get("ephemeral") for _, kw in it.followup.calls))
        self.assertEqual(self.q("SELECT delivery FROM sheet_outbox WHERE interaction_id=?", str(it.id)),
                         [("private",)])

    def test_saved_delay_outlives_its_retry_and_retires_the_public_copy(self):
        from engine.discord import post_views
        draw = self.table("bout_summary", 1, 4, inv="Ada")
        play.feed(9, 8, 4)
        first = play.it(ALICE, TABLE, message=Message())
        self.click(draw.crisis_button, first)
        retry = first.followup.calls[0][1]["view"]
        public = Message()
        public.id, public.flags, public.channel = 777, SimpleNamespace(ephemeral=False), SimpleNamespace(id=TABLE)
        post_views.hold(retry, public)
        self.table("bout_real_time", 1, 3, inv="Ada")
        it = play.it(ALICE, TABLE, message=Message())
        self.click(draw.crisis_button, it, restart=True)
        reply = it.response.calls[0]
        self.assertIn("**4** rounds", play.text_of(reply))
        self.assertFalse(reply[2].get("view"))
        self.assertTrue(public.edits and retry.crisis_button.disabled)
        self.assertEqual(self.q("SELECT status FROM questions WHERE kind='amnesia' ORDER BY question_id"),
                         [("answered",), ("stale",), ("open",)])
        self.assertEqual(self.q("SELECT natural FROM rolls"), [(89,)])

    def test_stale_suspension_retires_and_greys_even_after_restart(self):
        old = self.table("bout_summary", 1, 4, inv="Ada")
        self.table("bout_real_time", 1, 3, inv="Ada")
        it = play.it(ALICE, TABLE, message=Message())
        self.click(old.crisis_button, it, restart=True)
        self.assertIn("replaced", play.text_of(it.response.calls[0]))
        self.assertTrue(it.response.calls[0][2]["ephemeral"])
        self.assertTrue(it.message.edits[0]["view"].children[0].disabled)
        self.assertEqual(self.q("SELECT status FROM questions WHERE kind='amnesia' ORDER BY question_id"),
                         [("stale",), ("open",)])
        self.assertFalse(self.q("SELECT natural FROM rolls"))

    def test_private_resistance_breakdown_on_table_and_wound(self):
        from cocbot.campaigns.service import CampaignService
        play.PulpDiscordTests.give(self, "insane_constitution", "insane", "insanity")
        CampaignService(self.reader).leave(ALICE, self.cid)
        play.feed(12, 2, 4)
        table = self.pulp_cmd("table", play.it(ALICE), play.choice("failed_casting"))[2]["view"]
        ask = play.it(ALICE, message=Message())
        self.click(table.apply_button, ask)
        for source in ("table", "wound"):
            view = (ask.response.calls[0][2]["view"] if source == "table"
                    else self.pulp_cmd("wound", play.it(ALICE), 2)[2]["view"])
            it = play.it(ALICE, message=Message())
            it.message.flags = SimpleNamespace(ephemeral=True)
            play.feed(1, 2)
            self.click(view.resist, it)
            self.assertFalse(it.message.edits)
            sends = [(a, kw) for kind, a, kw in it.response.calls if kind == "send_message"] + it.followup.calls
            public = " ".join(str(a) for a, kw in sends if not kw.get("ephemeral"))
            self.assertIn("HP", public)
            self.assertNotIn("CON 21", public)
            self.assertIn("CON 21", " ".join(str(a) for a, kw in sends if kw.get("ephemeral")))
        self.assertEqual(self.values()[0], 22)

    def test_lost_private_calculation_points_to_owner_detail_once(self):
        import discord
        from cocbot.campaigns.service import CampaignService
        from cocbot.rolls.history import detail
        from engine.discord import delivery
        play.PulpDiscordTests.give(self, "insane_constitution", "insane", "insanity")
        CampaignService(self.reader).leave(ALICE, self.cid)
        play.feed(12, 2, 4)
        table = self.pulp_cmd("table", play.it(ALICE), play.choice("failed_casting"))[2]["view"]
        ask = play.it(ALICE, message=Message())
        self.click(table.apply_button, ask)
        for n in (1, 2):
            view = (ask.response.calls[0][2]["view"] if n == 1
                    else self.pulp_cmd("wound", play.it(ALICE), 2)[2]["view"])
            it = play.it(ALICE, message=Message())
            it.message.flags = SimpleNamespace(ephemeral=True)
            send = it.followup.send

            async def block(*args, **kw):
                if kw.get("ephemeral") and "CON 21" in str(args):
                    raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Blocked")
                return await send(*args, **kw)

            it.followup.send = block
            play.feed(1, 2)
            self.click(view.resist, it)
            self.assertEqual(delivery.record(it).status, delivery.Status.PARTIAL)
            notices = [a for a, kw in it.followup.calls if kw.get("ephemeral") and "/rolls" in str(a)]
            self.assertEqual(len(notices), 1)
            code = self.reader.execute("SELECT shown_id FROM tests WHERE test_id=?", (n,)).fetchone()[0]
            self.assertIn(f"code:{code}", str(notices))
            self.assertIn("halves 2 damage", str(detail(self.db, ALICE, n, "en").fields))
        self.assertEqual(self.values()[0], 22)

    def test_same_interaction_has_one_publisher(self):
        import discord
        from tests.fakes import source_message
        post = self.table("bout_real_time", 3, 5, inv="Ada")

        async def race():
            a, b = [play.it(KEEPER, TABLE, interaction_id=98765432, message=Message()) for _ in range(2)]
            for it in (a, b):
                it.type, it.client = discord.InteractionType.component, self.bot
                source_message(it, post)
            sending, resume = asyncio.Event(), asyncio.Event()
            send = a.response.send_message

            async def delayed(*args, **kw):
                sending.set()
                await resume.wait()
                return await send(*args, **kw)

            a.response.send_message = delayed
            task = asyncio.create_task(post.condition_button.callback(a))
            try:
                await asyncio.wait_for(sending.wait(), 4)
                await post.condition_button.callback(b)
                self.assertTrue(b.response.calls[0][2]["ephemeral"])
                self.assertFalse(b.followup.calls)
            finally:
                resume.set()
                await task
            self.assertIn("Rage, 5 rounds", play.text_of(a.response.calls[0]))
        self.arun(race())

    def test_relink_after_roll_shows_the_delay_privately_without_a_dead_retry(self):
        from cocbot.campaigns.service import CampaignService
        post = self.table("bout_summary", 1, 3, inv="Ada")
        it = play.it(ALICE, TABLE, message=Message())
        send = it.response.send_message

        async def relink(*args, **kw):
            sent = await send(*args, **kw)
            svc = CampaignService(self.reader)
            svc.unlink_channel(KEEPER, self.cid, TABLE)
            svc.link_channel(KEEPER, self.lamp, TABLE, play.GUILD)
            return sent

        it.response.send_message = relink
        play.feed(9, 8, 4)
        self.click(post.crisis_button, it)
        self.assertFalse(it.message.edits)
        self.assertTrue(all(kw.get("ephemeral") for _, kw in it.followup.calls))
        self.assertEqual(len(it.followup.calls), 1)
        args, options = it.followup.calls[0]
        self.assertIn("**4** rounds", str(args))
        self.assertNotIn("button", str(args))
        self.assertFalse(options.get("view"))
        self.assertFalse(self.q("SELECT id FROM sheet_outbox WHERE delivery='pending'"))

    def test_missing_original_does_not_prevent_greying_the_child(self):
        from engine.discord import post_views
        play.PulpDiscordTests.give(self, "insane_constitution", "insane", "insanity")
        post = self.table("failed_casting", 12, 2, 3, inv="Ada")
        original = Message(fail=True)
        original.id, original.flags, original.channel = 435, SimpleNamespace(ephemeral=False), SimpleNamespace(id=TABLE)
        post_views.hold(post, original)
        it = play.it(KEEPER, TABLE, message=original)
        self.click(post.apply_button, it)
        again = play.it(KEEPER, TABLE, message=original)
        self.click(post.apply_button, again)
        hit = it.response.calls[0][2]["view"]
        take = play.it(ALICE, TABLE, message=Message())
        # The fake send returned no id. Only the re-offered copy still stands.
        self.assertIn("replaced", self.press(hit.take, ALICE))
        self.click(again.response.calls[0][2]["view"].take, take)
        self.assertTrue(take.message.edits[0]["view"].take.disabled)
        self.assertFalse(post.apply_button.disabled)
        self.assertEqual(self.values()[0], 22)

    def test_mismatched_message_and_wrong_sheet_form_are_refused(self):
        import discord
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        from engine.discord import decisions
        from tests.fakes import source_message
        post = self.table("bout_real_time", 9, 3, inv="Ada")
        other = self.table("bout_real_time", 8, 4, inv="Erin")
        it = play.it(KEEPER, TABLE, message=Message())
        it.type, it.client = discord.InteractionType.component, self.bot
        source_message(it, post)
        it.data["custom_id"] = other.condition_button.custom_id
        self.arun(decisions.restore(it, bare(it.data["custom_id"])))
        self.assertTrue(it.response.calls[0][2]["ephemeral"])
        self.assertFalse(self.q("SELECT label FROM campaign_conditions"))
        svc = CampaignService(self.reader)
        svc.leave(ALICE, self.cid)
        new = InvestigatorService(self.reader).copy(ALICE, self.ada_id, "Amy")
        svc.invite(KEEPER, self.cid, ALICE)
        svc.join(ALICE, self.cid, new.id)
        self.assertIn("no longer plays", self.press(post.condition_button))

    def test_choreomania_can_also_mean_frenzy(self):
        from cocbot.campaigns.sanity_bouts import explained_condition
        play.feed(26)
        post = self.pulp_cmd("table", play.it(KEEPER, TABLE), play.choice("manias"))
        self.assertIn("frenzy", play.text_of(post))
        self.assertIn("狂乱", explained_condition("Mania: Choreomania", "zh"))

    def test_a_bout_in_history_explains_what_the_hero_did(self):
        from cocbot.campaigns.service import CampaignService
        from cocbot.ui.keeper_text import history_text
        self.table("bout_real_time", 8, 2, inv="Ada")
        events = CampaignService(self.reader).history(KEEPER, self.cid, self.ada_id)
        self.assertIn("opposite", history_text(events, "en"))


if __name__ == "__main__":
    unittest.main()
