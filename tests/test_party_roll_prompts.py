"""The party readout's roll prompts (apps/discord_bot/keeper/party_prompts.py).

Masks (Pulp) at TABLE with Ada (Alice) and Erin; Erin is marked Dying. Expected values by hand from the dice fed in.
"""
import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from engine.text.i18n import render
from cocbot.pulp.service import PulpService
from tests import test_keeper_adjust as rs
from tests import test_pulp_discord_play as play
from tests.fakes import HAVE_DISCORD, visible_reply
from tests.test_roll_followups import Message
from tests.test_keeper_adjust import ALICE, ERIN, KEEPER, TABLE
from engine.discord.controls import bare

if HAVE_DISCORD:
    from engine.discord.post_views import hold


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class PartyPromptTests(rs.KeeperAdjustBase):
    def setUp(self):
        super().setUp()
        from cocbot.campaigns.service import CampaignService
        from cocbot.pulp import states
        with self.conn() as c:
            c.execute("BEGIN IMMEDIATE")
            states._add(CampaignService(c), self.cid, self.erin_id, states.DYING, KEEPER, None, ("Erin", str(ERIN)))
            c.commit()

    def readout(self, what):
        i = play.it(KEEPER, TABLE)
        self.arun(self.keeper_cog.app_command.get_command("party").callback(self.keeper_cog, i, what))
        return i.response.calls[0][2]["view"]

    def press(self, post, uid, *dice):
        play.feed(*dice)
        i = play.it(uid, TABLE, message=Message())
        i.client = self.bot
        self.arun(post.roll_button.callback(i))
        return i

    def prompt_press(self, error=None):
        press = play.it(KEEPER, TABLE, message=Message())
        press.client = self.bot
        press.channel = SimpleNamespace(id=TABLE, send=AsyncMock(return_value=None, side_effect=error))
        if error:
            followup = press.followup.send
            press.public_retry = AsyncMock(side_effect=error)

            async def send(*args, **kw):
                if kw.get("ephemeral"):
                    return await followup(*args, **kw)
                return await press.public_retry(*args, **kw)

            press.followup.send = send
        return press

    def test_keeper_roll_keeps_the_presenter_and_reports_a_failed_post(self):
        from tests.test_roll_discord import FakeMessage, GameBot, register_commands
        for failed in (True, False):
            prompt = play.it(KEEPER, TABLE)
            self.arun(self.readout("STR")._prompt_all(prompt))
            item = prompt.response.calls[0][2]["view"].roll_button
            made = play.it(KEEPER, TABLE, message=Message())
            made.user.display_name = "Other Person"
            post = FakeMessage()
            post.id = 193
            made.original_response = AsyncMock(return_value=post)
            send = made.response.send_message

            async def attempt(*args, **kw):
                if failed and kw.get("embed"):
                    raise TimeoutError()
                return await send(*args, **kw)

            made.response.send_message = attempt
            play.feed(2, 6)
            self.arun(item.callback(made))
            if failed:
                _, args, kw = made.response.calls[0]
                self.assertTrue(kw["ephemeral"])
                self.assertIn("/rolls roll:1", args[0])
                self.assertEqual(self.q("SELECT natural FROM rolls"), [(62,)])
        original = made.response.calls[0][2]["embed"]
        self.arun(self.bot.close())
        self.bot = GameBot(db_path=self.db)
        register_commands(self.bot)
        copy = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("rolls").callback(copy, 2))
        opened = play.it(ALICE, TABLE)
        self.arun(copy.response.calls[0][2]["view"].luck_button.callback(opened))
        buy = play.it(ALICE, TABLE)
        buy.channel = SimpleNamespace(id=TABLE, get_partial_message={193: post}.__getitem__)
        self.arun(opened.response.calls[0][2]["view"].option_buttons[0].callback(buy))
        edited = post.edits[-1]["embed"]
        self.assertIn("Other Person", original.footer.text)
        self.assertEqual(edited.footer.text, original.footer.text)
        self.assertIn(str(KEEPER), edited.description)
        self.assertIn("62 → **60**", edited.description)

    def test_refused_prompt_leaves_the_previous_post_answerable(self):
        import discord
        from cocbot.campaigns.waiting import keeper_waiting
        from engine.text.preferences import set_language
        set_language(self.reader, KEEPER, "both")
        panel = self.readout("SAN")
        panel.loss = "0/2"
        first = self.prompt_press()
        self.arun(panel.all_button.callback(first))
        first.channel.send.assert_awaited_once()
        post = first.channel.send.await_args.kwargs["view"]
        msg = Message()
        msg.id = 820
        hold(post, msg)
        # The first send gave no address. A repeat now needs the Keeper's consent.
        again = play.it(KEEPER, TABLE)
        self.arun(panel.all_button.callback(again))
        self.assertIn("Check the channel", play.text_of(again.response.calls[0]))
        confirm = again.response.calls[0][2]["view"].confirm_button
        error = discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "locked")
        denied = self.prompt_press(error)
        denied.edit_original_response = AsyncMock()
        self.arun(confirm.callback(denied))
        denied.channel.send.assert_awaited_once()
        denied.public_retry.assert_awaited_once()
        notice = denied.edit_original_response.await_args.kwargs["content"]
        self.assertIn("Could not post", notice)
        self.assertIn("无法在该团的频道中公开", notice)
        self.assertNotIn("Post it again", notice)
        self.assertTrue(self.q("SELECT 1 FROM questions WHERE kind='party' AND message_id IS NULL"))
        self.assertEqual([q.name for q in keeper_waiting(self.reader, self.cid, keeper=KEEPER)], ["Ada"])
        self.press(post, ALICE, 0, 8)
        self.assertEqual(self.values()[2], 43)

    def warning(self, panel=None):
        panel = panel or self.readout("Luck")
        panel.award, panel.picked = "2", [self.ada_id, self.erin_id]
        ask = play.it(KEEPER, TABLE)
        self.arun(panel.picked_button.callback(ask))
        return ask.response.calls[0][2]["view"].confirm_button

    def test_warning_corrects_posted_and_keeps_the_questions(self):
        import discord
        from cocbot.campaigns.waiting import keeper_waiting
        for status, text in ((403, "Could not post"), (503, "Check the channel")):
            with self.subTest(status=status):
                error = discord.HTTPException(SimpleNamespace(status=status, reason="failed"), "no")
                press = self.prompt_press(error)
                press.edit_original_response = AsyncMock()
                self.arun(self.warning().callback(press))
                press.channel.send.assert_awaited_once()
                self.assertEqual(press.public_retry.await_count, int(status == 403))
                self.assertEqual(play.text_of(press.response.calls[0]), "Posted.")
                self.assertIn(text, press.edit_original_response.await_args.kwargs["content"])
                self.assertFalse(keeper_waiting(self.reader, self.cid, keeper=KEEPER))
                self.assertTrue(self.q("SELECT 1 FROM questions WHERE kind='party' AND status='open'"))

    def test_warning_does_not_publish_twice_while_sending(self):
        panel = self.readout("Luck")
        button = self.warning(panel)
        first, second = self.prompt_press(), self.prompt_press()
        first.edit_original_response = AsyncMock()
        second.edit_original_response = AsyncMock()
        edit = first.response.edit_message

        async def close_warning(*args, **kw):
            panel.award = "9"
            await button.callback(second)
            return await edit(*args, **kw)

        first.response.edit_message = close_warning
        self.arun(button.callback(first))
        self.assertEqual(play.text_of(first.response.calls[0]), "Posted.")
        first.channel.send.assert_awaited_once()
        second.channel.send.assert_not_awaited()
        self.assertFalse(second.followup.calls)
        self.assertIn("used already", play.text_of(second.response.calls[0]))
        self.press(first.channel.send.await_args.kwargs["view"], ALICE)
        self.assertEqual(self.values()[3], 52)

        queued = self.warning()
        self.arun(queued.view.cancel_button.callback(play.it(KEEPER, TABLE)))
        late = play.it(KEEPER, TABLE)
        self.arun(queued.callback(late))
        self.assertFalse(late.followup.calls)
        self.assertIn("used already", play.text_of(late.response.calls[0]))

    def test_award_is_private_if_the_channel_moves_after_commit(self):
        from unittest.mock import patch
        from cocbot.campaigns.service import CampaignService
        from engine.discord import sheet_receipts
        panel = self.readout("Luck")
        panel.award = "3"
        prompt = play.it(KEEPER, TABLE)
        self.arun(panel.all_button.callback(prompt))
        view = prompt.response.calls[0][2]["view"]
        it = play.it(ALICE, TABLE, message=Message())
        it.client, it.message.id = self.bot, 876
        compose = sheet_receipts.Receipt.with_text

        def move(*args, **kw):
            svc = CampaignService(self.reader)
            svc.unlink_channel(KEEPER, self.cid, TABLE)
            svc.link_channel(KEEPER, self.lamp, TABLE, rs.GUILD)
            return compose(*args, **kw)

        with patch.object(sheet_receipts.Receipt, "with_text", move):
            self.arun(view.roll_button.callback(it))
        self.assertTrue(it.response.calls[0][2]["ephemeral"])
        self.assertIn("53", play.text_of(it.response.calls[0]))
        self.assertFalse(it.followup.calls)
        self.assertFalse(it.message.edits)

    def test_delivered_award_survives_a_refused_retry(self):
        import discord
        import json
        from unittest.mock import patch
        from tests.test_buttons_after_restart import BOT
        from apps.discord_bot.recovery.question_recovery import recover
        from cocbot.campaigns.waiting import keeper_waiting
        # A refused channel post reaches the webhook fallback and its retry loop.
        press = self.prompt_press(discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "locked"))
        press.edit_original_response = AsyncMock()
        msg = Message()
        state = self.bot._connection
        state.user = discord.ClientUser(state=state, data=BOT)
        msg.flags = discord.MessageFlags()
        msg.author, msg.id, msg.channel = state.user, 821, SimpleNamespace(id=TABLE)

        class Session:
            attempts = 0

            def request(self, method, url, **kw):
                self.attempts += 1
                if self.attempts == 1:
                    msg.components = [discord.ActionRow(row) for row in json.loads(kw["data"])["components"]]
                    state._messages.append(msg)
                    raise ConnectionResetError(10054, "lost response")
                raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "retry refused")

        session = Session()
        press.followup = discord.Webhook.partial(42, "offline", session=session)
        press.followup._state = state
        with patch("asyncio.sleep", new=AsyncMock()):
            self.arun(self.warning().callback(press))
        press.channel.send.assert_awaited_once()
        self.assertEqual(session.attempts, 2)
        self.assertIn("it may already be saved", press.edit_original_response.await_args.kwargs["content"])
        due = keeper_waiting(self.reader, self.cid, keeper=KEEPER)
        self.assertEqual({(q.name, q.message_id) for q in due}, {("Ada", "821"), ("Erin", "821")})
        restored, _ = recover(self.db, ALICE, TABLE, "en", custom=bare(msg.components[0].children[0].custom_id))
        self.press(restored, ALICE)
        self.assertEqual(self.values()[3], 52)

    def test_failure_before_the_part_with_roll_is_not_listed(self):
        import discord
        from unittest.mock import patch
        from cocbot.campaigns.waiting import keeper_waiting
        panel = self.readout("SAN")
        panel.loss = "0/2"
        press = self.prompt_press(discord.HTTPException(SimpleNamespace(status=503, reason="Unavailable"), "failed"))
        with patch("apps.discord_bot.keeper.party_prompts.PromptView.text", return_value="line\n" * 600):
            self.arun(panel.all_button.callback(press))
        press.channel.send.assert_awaited_once()
        press.public_retry.assert_not_awaited()
        self.assertNotIn("view", press.channel.send.await_args.kwargs)
        self.assertIn("it may already be saved", play.text_of(visible_reply(press)))
        self.assertFalse(keeper_waiting(self.reader, self.cid, keeper=KEEPER))
        self.assertTrue(self.q("SELECT 1 FROM questions WHERE kind='party'"))

    def test_everyone_leaves_out_the_dying_and_a_press_is_the_players_own_check_once(self):
        # Hard with one bonus die, Prompt everyone: Erin (Dying) is left out and named; her press is refused.
        # the Keeper's press makes Ada's own roll (a roll row by Alice, Spot Hidden, Hard, +1) in the open, naming the
        # Keeper; it is Ada's one roll, so her press rolls nothing
        view = self.readout("Spot Hidden")
        view.difficulty, view.bp = "hard", 1
        p = play.it(KEEPER, TABLE)
        self.arun(view._prompt_all(p))
        kind, args, kw = p.response.calls[0]
        self.assertNotIn("ephemeral", kw)
        self.assertIn("**Erin** (Dying)", args[0])
        self.assertEqual([u.id for u in kw["allowed_mentions"].users], [ALICE])
        post = kw["view"]
        self.assertIn("not for you", play.text_of(self.press(post, ERIN).response.calls[0]))
        # The second press arrives while the first success is still being sent.
        kept, late = (play.it(uid, TABLE, message=Message()) for uid in (KEEPER, ALICE))
        send = kept.response.send_message

        async def overlap(*args, **kwargs):
            await asyncio.sleep(0)
            return await send(*args, **kwargs)

        async def race():
            from apps.discord_bot.keeper.roster_views import render_roster
            message = Message()
            message.id, message.channel = 872, SimpleNamespace(id=TABLE)
            hold(post, message)
            self.assertIn("/872)", render_roster(view.ctx, self.cid)[0].description)
            kept.response.send_message = overlap
            await asyncio.gather(post.roll_button.callback(kept), post.roll_button.callback(late))
            self.assertNotIn("/872)", render_roster(view.ctx, self.cid)[0].description)

        play.feed(3, 1, 2)
        self.arun(race())
        self.assertTrue(late.response.calls[0][2]["ephemeral"])
        self.assertIn(str(KEEPER), play.text_of(late.response.calls[0]))
        self.assertIn("#1", play.text_of(late.response.calls[0]))
        kind, args, kw = kept.response.calls[0]
        self.assertNotIn("ephemeral", kw)
        self.assertEqual([u.id for u in kw["allowed_mentions"].users], [ALICE])
        self.assertIn("rolled this check for **Ada** from the party prompt", kw["embed"].description)
        self.assertEqual(self.q("SELECT user_id, investigator_id, subject_key, difficulty, bonus_penalty FROM rolls"),
                         [(str(ALICE), self.ada_id, "spot_hidden", "hard", 1)])
        self.assertIn("already", play.text_of(self.press(post, ALICE).response.calls[0]))
        self.assertEqual(len(self.q("SELECT roll_id FROM rolls")), 1)

    def sanity_posts(self, resilient, loss, tens):
        if resilient:
            PulpService(self.reader).add_talent(ALICE, self.ada_id, "resilient", "pulp", "award")
        panel = self.readout("SAN")
        panel.loss, panel.picked = loss, [self.ada_id]
        prompt = play.it(KEEPER, TABLE)
        self.arun(panel._prompt_picked(prompt))
        result = self.press(prompt.response.calls[0][2]["view"], ALICE, 0, tens)
        roll = result.response.calls[0][2]
        self.assertFalse(getattr(roll.get("allowed_mentions"), "users", None))
        self.assertNotIn(f"<@{KEEPER}>", play.text_of(result.response.calls[0]))
        buttons = [b.label for b in getattr(roll.get("view"), "children", ())]
        return roll["embed"].description, buttons, result.followup.calls

    def test_preset_success_has_nothing_to_reduce(self):
        for resilient in (False, True):
            with self.subTest(resilient=resilient):
                text, buttons, replies = self.sanity_posts(resilient, "0/1", 2)
                (args, kw), = replies
                self.assertIn("No Sanity lost: nothing was changed.", args[0])
                self.assertNotIn("Sanity loss (Keeper)", buttons)
                self.assertNotIn("Reduce with Luck", [b.label for b in getattr(kw.get("view"), "children", ())])
                self.assertNotIn("Resilient", text)

    def test_preset_failure_offers_reduction_on_the_loss_post(self):
        for resilient in (False, True):
            with self.subTest(resilient=resilient):
                text, buttons, replies = self.sanity_posts(resilient, "0/1", 8)
                (args, kw), = replies
                self.assertIn("Loss: **1**", args[0])
                self.assertNotIn("Sanity loss (Keeper)", buttons)
                self.assertIn("Reduce with Luck", [b.label for b in kw["view"].children])
                self.assertNotIn(render("pp_part_who_resilient_keeper", "en"), text)

    def test_sanity_without_a_preset_keeps_the_keepers_button_and_resilient_hint(self):
        for resilient in (False, True):
            with self.subTest(resilient=resilient):
                text, buttons, replies = self.sanity_posts(resilient, None, 2)
                self.assertFalse(replies)
                self.assertIn("Sanity loss (Keeper)", buttons)
                self.assertEqual(render("pp_part_who_resilient_keeper", "en") in text, resilient)

    def test_a_sanity_prompt_enters_its_loss_for_the_roll_with_the_keeper_as_actor(self):
        # loss 1/1D6; Ada rolls 99 against SAN 45: a fumble (below 50, 96-100), so the failure side's maximum, 6, is lost
        # without rolling (Keeper Rulebook p. 154): SAN 45 -> 39, the line logged under the Keeper who set the loss.
        # the roll's post fails to send; the loss is written all the same, and a second press rolls nothing
        import discord
        view = self.readout("SAN")
        view.loss, view.picked = "1/1D6", [self.ada_id]
        p = play.it(KEEPER, TABLE)
        self.arun(view._prompt_picked(p))
        post = p.response.calls[0][2]["view"]
        play.feed(9, 9)
        i = play.it(ALICE, TABLE, message=Message())

        async def fails(*a, **k):
            raise discord.HTTPException(SimpleNamespace(status=500, reason="Server Error"), "send failed")
        from engine.discord import delivery
        i.response.send_message = fails
        self.arun(post.roll_button.callback(i))
        self.assertTrue(delivery.record(i).noted)
        self.assertTrue(delivery.record(i).refused)
        self.assertEqual(self.q("SELECT san_current FROM investigators WHERE investigator_id=?", self.ada_id), [(39,)])
        self.assertEqual(self.q("SELECT actor_user_id FROM campaign_events WHERE field='san' ORDER BY event_id DESC LIMIT 1"),
                         [(str(KEEPER),)])
        self.assertIn("already", play.text_of(self.press(post, ALICE, 9, 9).response.calls[0]))
        self.assertEqual(self.q("SELECT count(*) FROM rolls"), [(1,)])
        self.assertEqual(self.q("SELECT san_current FROM investigators WHERE investigator_id=?", self.ada_id), [(39,)])

    def test_a_sanity_prompt_with_a_creature_counts_toward_getting_used_to_it(self):
        # (Keeper Rulebook p. 169): Ada has lost 4 of at most 4 to a Ghoul through the ordinary form; a
        # prompt with 0/1D4 to "ghoul" then enters a fumble's 4 through the same allowance: SAN stays where it was
        from cocbot.campaigns.sanity_loss import apply_loss
        from cocbot.campaigns.sanity_used import tally_of
        play.feed(9, 9)
        first = play.it(ALICE, TABLE)
        self.arun(self.bot.tree.get_command("check").callback(first, "SAN", 0, None, True))
        with self.conn() as c:
            roll_id = c.execute("SELECT max(roll_id) FROM rolls").fetchone()[0]
            apply_loss(c, KEEPER, roll_id, "0/1D4", creature="Ghoul")
        san = self.q("SELECT san_current FROM investigators WHERE investigator_id=?", self.ada_id)
        view = self.readout("SAN")
        view.picked = [self.ada_id]
        from apps.discord_bot.keeper.party_views import LossModal
        from tests.fakes import set_input
        modal = LossModal(view)
        set_input(modal.loss, "0/1D4")
        set_input(modal.creature, "ghoul")
        self.arun(modal.on_submit(play.it(KEEPER, TABLE)))
        self.assertEqual(view.creature, "Ghoul")
        p = play.it(KEEPER, TABLE)
        self.arun(view._prompt_picked(p))
        post = p.response.calls[0][2]["view"]
        self.assertIn("*Ghoul*", post.text())
        i = self.press(post, ALICE, 9, 9)
        self.assertIn("is used to *Ghoul*", "\n".join(a[0] for a, k in i.followup.calls))
        self.assertEqual(self.q("SELECT san_current FROM investigators WHERE investigator_id=?", self.ada_id), san)
        with self.conn() as c:
            self.assertEqual(tally_of(c, self.cid, self.ada_id, "Ghoul").lost, 4)

    def test_group_luck_01_improves_only_the_roller_once_even_after_revert(self):
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        inv = InvestigatorService(self.reader)
        inv.set_characteristics(ALICE, self.ada_id, {"POW": 99})
        svc = CampaignService(self.reader)
        p = play.it(KEEPER, TABLE)
        self.arun(self.readout("Luck")._group(p))
        roll = self.press(p.response.calls[0][2]["view"], ALICE, 1, 0)
        button = roll.response.calls[0][2]["view"].pow_button
        play.feed(96, 6)
        self.arun(button.callback(play.it(KEEPER, TABLE)))
        ada = inv.get(ALICE, self.ada_id)
        self.assertEqual((ada.characteristics["POW"], ada.derived().mp_max), (105, 21))
        back = svc.revert(KEEPER, self.cid, svc.history(KEEPER, self.cid, self.ada_id)[0].id)
        self.assertEqual((back.old_value, back.new_value), ("105", "99"))
        self.arun(button.callback(play.it(ALICE, TABLE)))
        ada = inv.get(ALICE, self.ada_id)
        self.assertEqual((ada.characteristics["POW"], ada.derived().mp_max), (99, 19))

    def test_a_group_luck_roll_is_made_by_whoever_has_the_lowest_luck_at_the_press(self):
        # (Keeper Rulebook p. 90): Erin is left out (Dying), so Ada alone is the group at the post; once
        # Erin is no longer Dying and Ada's Luck is above Erin's 40, Ada's press is refused naming Erin, and Erin's rolls
        from cocbot.pulp import states
        from cocbot.campaigns.service import CampaignService
        view = self.readout("Luck")
        p = play.it(KEEPER, TABLE)
        self.arun(view._group(p))
        post = p.response.calls[0][2]["view"]
        self.assertEqual(list(post.prompted), [str(ALICE)])
        with self.conn() as c:
            c.execute("UPDATE coc_sheets SET luck = 80 WHERE investigator_id=?", (self.ada_id,))
            c.execute("UPDATE coc_sheets SET luck = 40 WHERE investigator_id=?", (self.erin_id,))
            c.commit()
            c.execute("BEGIN IMMEDIATE")
            dying = states.held(c, self.cid, self.erin_id)[states.DYING]
            states._remove(CampaignService(c), self.cid, self.erin_id, dying, KEEPER, ("Erin", str(ERIN)))
            c.commit()
        refused = self.press(post, ALICE, 3, 6)
        self.assertIn("rolls for the group instead of **Ada**", play.text_of(visible_reply(refused)))
        self.assertEqual(self.q("SELECT roll_id FROM rolls"), [])
        self.press(post, ERIN, 3, 6)
        self.assertEqual(self.q("SELECT investigator_id, subject_key, target FROM rolls"), [(self.erin_id, "LUCK", 40)])

    def test_a_weapon_prompt_counts_the_roll_made_at_the_weapon_answer(self):
        # Ada's press asks the weapon; a second press while it is open opens no second question; the answer
        # rolls and counts as her one roll, so her next press and the Keeper's (Erin, Dying, is left out) roll nothing
        from tests.helpers import posted
        view = self.readout("Fighting (Brawl)")
        p = play.it(KEEPER, TABLE)
        self.arun(view._prompt_all(p))
        post = p.response.calls[0][2]["view"]
        first = self.press(post, ALICE)
        self.assertIn("open", play.text_of(self.press(post, ALICE).response.calls[0]))
        play.feed(5, 5)
        posted(self.arun, first, lambda: play.it(ALICE, TABLE), "none")
        self.assertEqual(self.q("SELECT user_id, investigator_id FROM rolls"), [(str(ALICE), self.ada_id)])
        self.assertIn("already", play.text_of(self.press(post, ALICE).response.calls[0]))
        self.assertIn("has rolled already", play.text_of(self.press(post, KEEPER).response.calls[0]))
        self.assertEqual(len(self.q("SELECT roll_id FROM rolls")), 1)


if __name__ == "__main__":
    unittest.main()
