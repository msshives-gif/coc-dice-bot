"""Discord layer: /check difficulty, the Spend Luck flow and /rolls (mocked interactions)."""
import asyncio
import itertools
import random
import unittest
from types import SimpleNamespace

from engine.rolling import dice
from tests.helpers import SeqRandom
from tests.fakes import HAVE_DISCORD, FakeFollowup, FakeResponse, check_controls, visible_reply, with_edits

if HAVE_DISCORD:
    from engine.discord.bot import GameBot, register_commands

KEEPER, ALICE, BOB = 300000000000000001, 111111111111111111, 222222222222222222
GUILD, TABLE, LOUNGE = 900000000000000001, 700000000000000001, 700000000000000099
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}
_ids = itertools.count(1)


class FakeMessage:
    def __init__(self):
        self.edits = []

    async def edit(self, **kw):
        check_controls(kw.get("view"), sent=kw)
        self.edits.append(kw)


def it(user_id, channel_id=LOUNGE, message=None, interaction_id=None):
    return SimpleNamespace(id=interaction_id or next(_ids), user=SimpleNamespace(id=user_id, display_name="User"),
                           guild_id=GUILD, channel_id=channel_id, response=FakeResponse(), followup=FakeFollowup(),
                           locale=None, message=message)


def readable(channel, posts=()):
    async def history(**kwargs):
        for post in posts:
            yield post

    channel.history = history
    channel.permissions_for = lambda actor: SimpleNamespace(read_message_history=True)
    channel.guild = SimpleNamespace(me=SimpleNamespace(id=40))
    return channel


def d100(*values):
    seq = []
    for v in values:
        v = 0 if v == 100 else v
        seq += [v % 10, v // 10]
    dice.set_rng(SeqRandom(seq))


def _ada(conn):
    from cocbot.characters.service import InvestigatorService
    svc = InvestigatorService(conn)
    ada = svc.create(ALICE, "Ada")
    svc.set_characteristics(ALICE, ada.id, FULL)
    ada_id = svc.finalize(ALICE, ada.id).id
    svc.select(ALICE, ada_id, GUILD)
    return ada_id


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class RollDiscordTests(unittest.TestCase):
    def setUp(self, *, in_memory=True, seed=_ada):
        from apps.discord_bot.campaigns.campaign_cog import CampaignCog
        from apps.discord_bot.keeper.keeper_cog import KeeperCog

        from tests.helpers import prepared_db
        self.db, self.ada_id = self.enterContext(prepared_db(seed, in_memory=in_memory))
        self.loop = asyncio.new_event_loop()
        self.bot = GameBot(db_path=self.db)
        self.campaign_cog = CampaignCog(self.bot, self.db)
        self.keeper_cog = KeeperCog(self.bot, self.db)
        for cog in (self.campaign_cog, self.keeper_cog):
            self.arun(self.bot.add_cog(cog))
        register_commands(self.bot)

    def tearDown(self):
        dice.set_rng(random.Random())
        try:
            self.loop.run_until_complete(self.bot.close())
        except Exception:
            pass
        self.loop.close()

    def arun(self, coro):
        return self.loop.run_until_complete(coro)

    def conn(self):
        from engine.storage.connection import get_conn
        return get_conn(self.db)

    def luck(self):
        with self.conn() as c:
            return c.execute("SELECT luck FROM investigators WHERE investigator_id=?", (self.ada_id,)).fetchone()[0]

    def check(self, uid, text, natural, channel=LOUNGE, difficulty=None):
        d100(natural)
        interaction = it(uid, channel)
        choice = SimpleNamespace(value=difficulty) if difficulty else None
        self.arun(self.bot.tree.get_command("check").callback(interaction, text, 0, choice))
        return interaction.response.calls[0][2]

    def rolls_cmd(self, uid, roll=None):
        interaction = it(uid)
        self.arun(self.bot.tree.get_command("rolls").callback(interaction, roll))
        return interaction.response.calls[0]

    # --- tests -----------------------------------------------------------------------------
    def test_difficulty_display_and_roll_id(self):
        kw = self.check(ALICE, "STR", 25, difficulty="extreme")
        desc = kw["embed"].description
        self.assertIn("Required: **Extreme**", desc)
        self.assertIn("❌ not met", desc)
        self.assertIn("FAILURE", kw["embed"].title)                 # headed by the required level
        self.assertIn("Rolled: **Hard success**", desc)               # the level rolled, underneath
        self.assertIn("Roll #1", kw["embed"].footer.text)
        self.assertIn("view", kw)                       # 13 Luck lowers 25 to 12: Extreme reachable
        # The engine places the number; a press on an old post still finds it there, in either language.
        from apps.discord_bot.recovery.roll_controls import _roll_number
        from engine.discord.cards import footer_text
        from engine.table.records import Footer
        for footer in (kw["embed"].footer.text, footer_text(Footer("检定者 Ada", "", "1"), "zh"),
                       footer_text(Footer("Check by Roll #8", "x" * 3000, "1"), "en")):       # cut, never the number
            self.assertEqual(_roll_number(SimpleNamespace(embeds=[SimpleNamespace(footer=SimpleNamespace(text=footer))])),
                             "1", footer)

        # Without a required difficulty the same card omits the requirement.
        kw = self.check(ALICE, "STR", 10)
        self.assertNotIn("Required", kw["embed"].description)
        self.assertNotIn("view", kw)                    # Extreme success: nothing left to buy
        self.assertNotIn("ephemeral", kw)

    def test_spend_luck_on_public_roll(self):
        from apps.discord_bot.play.rolls.roll_views import RollActionsView
        kw = self.check(ALICE, "STR", 62)
        view = kw["view"]
        self.assertIsInstance(view, RollActionsView)
        public = FakeMessage()

        # someone else presses the button
        other = it(BOB, message=public)
        self.arun(view.luck_button.callback(other))
        self.assertEqual(other.response.calls[0][1][0], "⚠️ Only Ada’s player can use this.")

        # the roller opens a private prompt
        click = it(ALICE, message=public)
        self.arun(view.luck_button.callback(click))
        kind, _, pkw = click.response.calls[0]
        self.assertEqual(kind, "send_message")
        self.assertTrue(pkw["ephemeral"])
        confirm = pkw["view"]
        self.assertIn("Your Luck: 50", pkw["embed"].description)
        self.assertEqual([b.label for b in confirm.option_buttons],
                         ["Regular: −2 Luck", "Hard: −32 Luck", "Extreme: −50 Luck"])
        self.assertFalse(self.arun(confirm.interaction_check(it(BOB))))

        # While Discord is still editing the first result, a second delivery
        # of the same price and a competing Push arrive on the old buttons.
        press, duplicate, push = it(ALICE), it(ALICE), it(ALICE)
        private = SimpleNamespace(flags=SimpleNamespace(ephemeral=True))
        press.message = duplicate.message = private
        edit = public.edit

        async def delayed(**changes):
            await asyncio.gather(confirm.option_buttons[0].callback(duplicate), view.push_button.callback(push))
            await edit(**changes)

        public.edit = delayed
        self.arun(confirm.option_buttons[0].callback(press))
        self.assertIn("already spent", duplicate.response.calls[0][1][0])
        self.assertIn("Only a failed roll", push.response.calls[0][1][0])
        self.assertEqual(len(public.edits), 1)
        self.assertIn("Spent 2 Luck", press.response.calls[0][2]["content"])
        self.assertEqual(self.luck(), 48)
        edited = public.edits[0]["embed"]
        self.assertIn("62 → **60**", edited.description)
        self.assertNotIn("## 🎲 `62`", edited.description)
        self.assertIn("SUCCESS · 60", edited.title)
        self.assertIsNone(public.edits[0]["view"])

        # replaying the same interaction charges nothing more; a new press is refused
        replay = it(ALICE, interaction_id=press.id)
        self.arun(confirm.option_buttons[0].callback(replay))
        self.assertIn("Spent 2 Luck", replay.response.calls[0][1][0])
        again = it(ALICE)
        self.arun(confirm.option_buttons[1].callback(again))
        self.assertIn("Luck was already spent on roll #1", again.response.calls[0][1][0])
        self.assertEqual(self.luck(), 48)

    def test_failed_private_receipt_does_not_cancel_the_public_redraw(self):
        from engine.discord import delivery
        from unittest.mock import AsyncMock
        public = FakeMessage()
        public.id = 666
        opened = it(ALICE, message=public)
        self.arun(self.check(ALICE, "STR", 62)["view"].luck_button.callback(opened))
        buy = it(ALICE, message=SimpleNamespace(flags=SimpleNamespace(ephemeral=True)))
        buy.response.edit_message = AsyncMock(side_effect=TimeoutError())
        self.arun(opened.response.calls[0][2]["view"].option_buttons[0].callback(buy))
        _, args, flags = buy.response.calls[0]
        self.assertTrue(flags["ephemeral"])
        self.assertIn("private reply", args[0])
        self.assertIn("62 → **60**", public.edits[-1]["embed"].description)
        self.assertIs(delivery.record(buy).status, delivery.Status.PARTIAL)

    def test_push_from_history_links_the_original_card(self):
        from unittest.mock import AsyncMock
        from tests.fakes import set_input
        made, first, private = it(ALICE), FakeMessage(), FakeMessage()
        first.id = 666
        private.id, private.flags = 998, SimpleNamespace(ephemeral=True)
        made.original_response = AsyncMock(return_value=first)
        d100(62)
        self.arun(self.bot.tree.get_command("check").callback(made, "STR", 0, None))
        opened = it(ALICE, message=private)
        self.arun(self.rolls_cmd(ALICE, 1)[2]["view"].push_button.callback(opened))
        modal = opened.response.calls[0][1][0]
        set_input(modal.line, "I lift again")
        submission = it(ALICE, message=private)
        submission.channel = SimpleNamespace(id=LOUNGE, get_partial_message={666: first}.__getitem__)
        d100(30)
        self.arun(modal.on_submit(submission))
        self.assertFalse(private.edits)
        self.assertEqual(submission.response.calls[0][0], "edit_message")
        self.assertIn("the second attempt is roll #2", submission.response.calls[0][2]["embed"].description)
        self.assertIn("#2", first.edits[0]["embed"].description)

    def join_lounge(self):
        from cocbot.campaigns.service import CampaignService
        with self.conn() as tx:
            campaigns = CampaignService(tx)
            camp = campaigns.create(KEEPER, "Masks", channel_id=LOUNGE, guild_id=GUILD)
            campaigns.invite(KEEPER, camp.id, ALICE)
            campaigns.join(ALICE, camp.id, self.ada_id)
        return camp.id

    def interrupted(self, *, accepted=False):
        from unittest.mock import AsyncMock, patch
        from apps.discord_bot.play.rolls import offer_posts
        from tests.fakes import set_input

        campaign = self.join_lounge()
        first = FakeMessage()
        first.id, first.flags = 465, SimpleNamespace(ephemeral=False)
        opened = it(ALICE, message=first)
        self.arun(self.check(ALICE, "STR", 81)["view"].push_button.callback(opened))
        form = opened.response.calls[0][1][0]
        set_input(form.line, "Through the window")
        submit = it(ALICE, message=first, interaction_id=97002)
        channel = readable(SimpleNamespace(id=LOUNGE, send=AsyncMock(), get_partial_message={465: first}.__getitem__))
        bot = SimpleNamespace(db_path=self.db, get_channel=lambda _: channel, user=channel.guild.me)
        submit.client, submit.channel = bot, channel
        d100(90)
        if accepted:
            submit.response.send_message = AsyncMock(side_effect=SystemExit)
            with self.assertRaises(SystemExit):
                self.arun(form.on_submit(submit))
            # A private notification warning may follow an interrupted public send.
            public, = [call for call in submit.response.send_message.await_args_list
                       if not call.kwargs.get("ephemeral")]
            channel.accepted = public.kwargs["content"]
        else:
            with patch.object(offer_posts.CheckPost, "post", side_effect=SystemExit), self.assertRaises(SystemExit):
                self.arun(form.on_submit(submit))
        return campaign, first, channel, bot

    def check_withheld(self, first, channel, bot):
        from apps.discord_bot.play.rolls import push_delivery
        self.arun(push_delivery.sweep(bot))
        self.arun(push_delivery.sweep(bot))
        channel.send.assert_not_awaited()
        self.assertFalse(first.edits)
        self.assertFalse(push_delivery.pending(self.db))
        self.assertFalse(push_delivery.pending(self.db, it(BOB), 1))
        retry = it(ALICE)
        retry.client, retry.channel = bot, channel
        self.arun(self.bot.tree.get_command("rolls").callback(retry, 1))
        (args, flags), = retry.followup.calls
        self.assertTrue(flags["ephemeral"])
        self.assertIn("/rolls roll:2", args[0])
        self.assertFalse(push_delivery.pending(self.db, retry, 1))
        with self.conn() as tx:
            self.assertEqual([r[0] for r in tx.execute("SELECT natural FROM rolls ORDER BY roll_id")], [81, 90])

    def test_relink_during_history(self):
        from cocbot.campaigns.service import CampaignService
        campaign, first, channel, bot = self.interrupted()

        async def history(**kwargs):
            with self.conn() as tx:
                campaigns = CampaignService(tx)
                campaigns.unlink_channel(KEEPER, campaign, LOUNGE)
                campaigns.create(KEEPER, "Lamp", channel_id=LOUNGE, guild_id=GUILD)
            if False:
                yield

        channel.history = history
        self.check_withheld(first, channel, bot)
        from engine.storage.channel_links import linked_channel
        with self.conn() as tx:
            self.assertNotEqual(linked_channel(tx, LOUNGE)[0], campaign)

    def test_leave_before_delivery(self):
        from cocbot.campaigns.service import CampaignService
        campaign, first, channel, bot = self.interrupted()
        with self.conn() as tx:
            CampaignService(tx).leave(ALICE, campaign)
        self.check_withheld(first, channel, bot)

    def test_no_history_after_accepted_send(self):
        _, first, channel, bot = self.interrupted(accepted=True)
        channel.permissions_for = lambda member: SimpleNamespace(read_message_history=False)
        self.check_withheld(first, channel, bot)

    def test_unconfirmed_send_is_not_repeated(self):
        _, first, channel, bot = self.interrupted(accepted=True)
        other = SimpleNamespace(author=bot.user, content=channel.accepted, id=470,
                                interaction_metadata=SimpleNamespace(id=99999))
        self.check_withheld(first, readable(channel, [other]), bot)

    def test_recover_noaddress_on_original(self):
        from engine.discord import action_groups, controls
        from apps.discord_bot.play.rolls import push_delivery
        from tests.fakes import set_input
        self.join_lounge()
        card = self.check(ALICE, "STR", 81)
        public, copy = FakeMessage(), FakeMessage()
        public.id, public.flags, public.embeds = 465, SimpleNamespace(ephemeral=False), [card["embed"]]
        copy.id, copy.flags = 469, SimpleNamespace(ephemeral=True)
        opened = it(ALICE, message=copy)
        self.arun(self.rolls_cmd(ALICE, 1)[2]["view"].push_button.callback(opened))
        form = opened.response.calls[0][1][0]
        set_input(form.line, "Try the window")
        d100(90)
        self.arun(form.on_submit(it(ALICE, message=copy)))
        self.assertTrue(push_delivery.pending(self.db))
        for source in (copy, FakeMessage(), public):
            retry = it(ALICE, message=source)
            retry.client, retry.channel = self.bot, SimpleNamespace(id=LOUNGE)
            self.arun(action_groups.press(retry, controls.bare(card["view"].push_button.custom_id)))
            if source is not public:
                self.assertFalse(source.edits)
                self.assertTrue(push_delivery.pending(self.db))
        self.assertEqual(len(public.edits), 1)
        self.assertIn("second attempt is roll #2", public.edits[0]["embed"].description)
        self.assertFalse(push_delivery.pending(self.db))

    def test_interrupted_push_finishes_once_after_restart(self):
        self.join_lounge()
        from unittest.mock import patch
        from engine.discord import action_groups, controls
        from apps.discord_bot import coc_commands
        from apps.discord_bot.play.rolls import offer_posts
        from tests.fakes import set_input

        first = FakeMessage()
        first.id, first.flags = 465, SimpleNamespace(ephemeral=False)
        check = self.check(ALICE, "STR", 81)["view"]
        opened = it(ALICE, message=first)
        self.arun(check.push_button.callback(opened))
        form = opened.response.calls[0][1][0]
        set_input(form.line, "Look under the rug")
        submit = it(ALICE, message=first, interaction_id=97002)
        d100(90)
        with patch.object(offer_posts.CheckPost, "post", side_effect=SystemExit), self.assertRaises(SystemExit):
            self.arun(form.on_submit(submit))
        sent = []

        async def publish(**kwargs):
            sent.append(kwargs)
            return SimpleNamespace(id=466, channel=channel)

        channel = SimpleNamespace(id=LOUNGE, send=publish, get_partial_message={465: first}.__getitem__)
        bot = SimpleNamespace(db_path=self.db, get_channel=lambda _: readable(channel))
        # A second stop after the child was sent must leave only the edit outstanding.
        with patch.object(first, "edit", side_effect=SystemExit), self.assertRaises(SystemExit):
            self.arun(coc_commands.sweep(bot))
        self.arun(coc_commands.sweep(bot))
        self.arun(coc_commands.sweep(bot))
        self.assertEqual(len(sent), 1)
        self.assertIn("Look under the rug", sent[0]["content"])
        self.assertIn("Keeper", str(sent[0]["embed"].to_dict()))
        self.assertEqual(len(first.edits), 1)
        self.assertIn("second attempt is roll #2", first.edits[0]["embed"].description)
        with self.conn() as tx:
            self.assertIsNone(tx.execute("SELECT json_extract(outcome,'$.delivery') FROM receipts "
                                         "WHERE request='97002'").fetchone()[0])
        repeat = it(ALICE, message=first, interaction_id=97002)
        repeat.client = bot
        self.arun(action_groups.press(repeat, controls.bare(check.push_button.custom_id), line="Look"))
        self.assertIn("roll #2", repeat.response.calls[0][1][0])
        self.assertEqual(len(first.edits), 1)

    def test_push_reconciles_an_accepted_send_before_resending(self):
        self.join_lounge()
        from tests.fakes import set_input
        from apps.discord_bot.play.rolls import push_delivery
        from unittest.mock import AsyncMock
        first = FakeMessage()
        first.id, first.flags = 764, SimpleNamespace(ephemeral=False)
        opened = it(ALICE, message=first)
        self.arun(self.check(ALICE, "STR", 81)["view"].push_button.callback(opened))
        form = opened.response.calls[0][1][0]
        set_input(form.line, "Lift")
        submit = it(ALICE, message=first)
        posted = []

        async def history(**kw):
            for msg in posted:
                yield msg

        async def accepted(**kw):
            posted.append(SimpleNamespace(id=765, content=kw["content"], author=bot.user,
                                          interaction_metadata=SimpleNamespace(id=submit.id), channel=channel))
            raise SystemExit()

        channel = SimpleNamespace(id=LOUNGE, history=history, send=AsyncMock(),
                                  get_partial_message={764: first}.__getitem__)
        bot = SimpleNamespace(db_path=self.db, get_channel=lambda _: channel, user=SimpleNamespace(id=40))
        submit.response.send_message = accepted
        submit.channel = readable(channel, posted)
        d100(90)
        with self.assertRaises(SystemExit):
            self.arun(form.on_submit(submit))
        self.arun(push_delivery.sweep(bot))
        channel.send.assert_not_awaited()
        self.assertEqual(len(first.edits), 1)
        self.assertFalse(push_delivery.pending(self.db))

    def test_push_two_details_and_failed_send(self):
        import discord
        self.join_lounge()
        from tests.fakes import set_input
        from apps.discord_bot.play.rolls import push_delivery
        self.check(ALICE, "Spot Hidden", 89)
        cards = [FakeMessage(), FakeMessage()]
        forms = []
        for n, message in enumerate(cards, 400):
            message.id, message.flags = n, SimpleNamespace(ephemeral=True)
            open_it = it(ALICE, message=message)
            self.arun(self.rolls_cmd(ALICE, 1)[2]["view"].push_button.callback(open_it))
            forms.append(open_it.response.calls[0][1][0])
        self.assertNotEqual(forms[0].custom_id, forms[1].custom_id)
        set_input(forms[0].line, "Again")
        submit = it(ALICE, message=cards[0])
        send = submit.followup.send

        async def fail_public(*a, **kw):
            if not kw.get("ephemeral"):
                raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Post refused")
            return await send(*a, **kw)

        submit.followup.send = fail_public
        d100(11)
        self.arun(forms[0].on_submit(submit))
        self.assertEqual(submit.response.calls[0][0], "edit_message")
        self.assertIn("second attempt", submit.response.calls[0][2]["embed"].description)
        self.assertTrue(submit.followup.calls[0][1]["ephemeral"])
        self.assertIn("/rolls", submit.followup.calls[0][0][0])
        self.assertTrue(push_delivery.pending(self.db))
        first = FakeMessage()
        first.id = 888
        from engine.discord import roll_address
        roll_address.remember(self.db, LOUNGE, 1, first)
        reopen = it(ALICE)
        reopen.channel = readable(SimpleNamespace(id=LOUNGE, get_partial_message={888: first}.__getitem__))
        self.arun(self.bot.tree.get_command("rolls").callback(reopen, 1))
        self.assertEqual(len(first.edits), 1)
        self.assertIn("pushes roll #1", reopen.followup.calls[0][1]["content"])
        self.assertFalse(push_delivery.pending(self.db))

    def test_restart_spends_from_private_copy_on_the_original_post(self):
        from engine.table import results
        post = FakeMessage()
        post.id = 813
        made = it(ALICE)

        async def original():
            with self.conn() as db:
                self.assertIsNone(results.post_id(db, 1, str(LOUNGE)))
            return post

        made.original_response = original
        d100(62)
        self.arun(self.bot.tree.get_command("check").callback(made, "STR", 0, None))
        with self.conn() as db:
            self.assertEqual(tuple(db.execute("SELECT permanent, post FROM tests").fetchone()), (1, None))
            self.assertEqual(results.post_id(db, 1, str(LOUNGE)), "813")
        self.arun(self.bot.close())
        self.bot = GameBot(db_path=self.db)
        register_commands(self.bot)
        copy = self.rolls_cmd(ALICE, 1)[2]["view"]
        private = FakeMessage()
        private.id, private.flags = 814, SimpleNamespace(ephemeral=True)
        opened = it(ALICE, message=private)
        self.arun(copy.luck_button.callback(opened))
        spend = it(ALICE, message=private)
        spend.channel = SimpleNamespace(id=LOUNGE, get_partial_message={813: post}.__getitem__)
        self.arun(opened.response.calls[0][2]["view"].option_buttons[0].callback(spend))
        self.assertIn("62 → **60**", post.edits[0]["embed"].description)
        self.assertEqual(opened.response.calls[0][0], "edit_message")
        self.assertIn("60", str(spend.response.calls[0][2]["embed"].to_dict()))
        self.assertFalse(private.edits or spend.followup.calls)
        with self.conn() as db:
            self.assertEqual(results.post_id(db, 1, str(LOUNGE)), "813")

    def test_missing_address_reports_partial_and_runs_all_followups(self):
        from unittest.mock import AsyncMock, patch
        from engine.discord import delivery
        from apps.discord_bot.play.rolls import check_command, roll_actions
        made = it(ALICE)
        made.original_response = AsyncMock(return_value=SimpleNamespace(id=927))
        d100(62)
        steps = {name: AsyncMock() for name in ("after_check", "after_read", "after_augment")}
        with patch.multiple(check_command, **steps), patch.object(roll_actions, "remember", side_effect=OSError()):
            self.arun(self.bot.tree.get_command("check").callback(made, "STR", 0, None))
        for step in steps.values():
            step.assert_awaited_once()
        self.assertIs(delivery.record(made).status, delivery.Status.PARTIAL)
        (args, flags), = made.followup.calls
        self.assertTrue(flags["ephemeral"])
        self.assertIn("message address", args[0])

    def test_missing_private_original_gives_only_the_saved_roll_route(self):
        from unittest.mock import AsyncMock
        from apps.discord_bot.play.rolls.roll_actions import sent_roll
        from tests.helpers import old_private_roll
        d100(55)
        with self.conn() as db:
            stored = old_private_roll(db, ALICE, GUILD, TABLE, "STR").roll
        for private, visibility in ((True, "private"), (False, "concealed")):
            made = it(ALICE)
            made.original_response = AsyncMock(side_effect=OSError())
            roll = SimpleNamespace(id=stored.id, private=private, visibility=visibility)
            self.arun(sent_roll(made, self.db, roll, None, None))
            _, args, flags = made.response.calls[0]
            self.assertTrue(flags["ephemeral"])
            self.assertEqual(args[0], f"Saved. See /rolls code:{stored.shown}.")

    def test_saved_send_and_partial_delivery_give_private_receipts(self):
        from engine.discord import announcer, delivery
        made = it(ALICE)
        send = made.response.send_message

        async def refuse_public(*args, **kw):
            if not kw.get("ephemeral"):
                raise PermissionError()
            return await send(*args, **kw)

        made.response.send_message = refuse_public
        d100(62)
        self.arun(self.bot.tree.get_command("check").callback(made, "STR", 0, None))
        self.assertIs(delivery.record(made).status, delivery.Status.SAVED)
        self.assertIn("/rolls roll:1", made.response.calls[0][1][0])
        self.assertIn("couldn’t deliver the result", made.response.calls[0][1][0])
        self.assertTrue(made.response.calls[0][2]["ephemeral"])
        with self.conn() as db:
            self.assertFalse(db.execute("SELECT 1 FROM posts").fetchone())
            self.assertEqual(db.execute("SELECT natural FROM rolls").fetchone()[0], 62)
        press = it(ALICE)
        followup = press.followup.send

        async def refuse_second(*args, **kw):
            if not kw.get("ephemeral"):
                raise OSError()
            return await followup(*args, **kw)

        press.followup.send = refuse_second
        status = self.arun(announcer.post(press, "line\n" * 500))
        self.assertIs(status, delivery.Status.PARTIAL)
        (notice, flags), = press.followup.calls
        self.assertTrue(flags["ephemeral"])
        self.assertIn("Only part", notice[0])
        from engine.discord import replies
        self.assertIs(self.arun(replies.delivery_problem(press, 1)), delivery.Status.PARTIAL)
        denied = it(ALICE)
        send = denied.response.send_message
        denied.response.send_message = refuse_public
        self.arun(announcer.post(denied, "Posted result", announcer.View()))
        _, args, kw = denied.response.calls[0]
        self.assertTrue(kw["ephemeral"])
        self.assertIsNone(kw.get("view"))
        self.assertIn("Posted result", args[0])

    def test_old_roll_buttons_preserve_closed_reasons(self):
        import discord
        from apps.discord_bot.recovery.roll_controls import old_offer
        from cocbot.campaigns import questions
        from cocbot.db import question_records
        from cocbot.rolls import push
        from cocbot.rolls.service import RollService
        self.check(ALICE, "STR", 83)
        with self.conn() as tx:
            key = questions.ask(tx, "push", dict(data=dict(version=0)), "opener", roll=1, user=ALICE,
                                investigator=self.ada_id)
            question_records.finish(tx, key, "answered", ALICE, "push")
            tx.commit()
            d100(11)
            push.push(RollService(tx), ALICE, 1, "Lift")
            settled = questions.get(tx, key)
            key = questions.ask(tx, "tick", dict(data=dict(version=0)), "opener", roll=2, user=ALICE,
                                investigator=self.ada_id)
            question_records.finish(tx, key, "stale", ALICE, "rejoin")
            tx.commit()
            returned = questions.get(tx, key)
        for row, reason in ((settled, "roll #2"), (returned, "closed on return")):
            press = it(ALICE, message=FakeMessage())
            press.type = discord.InteractionType.component
            press.data = dict(component_type=2)
            self.arun(old_offer(self.db, press, "", None, row, "en"))
            self.assertTrue(press.response.calls[0][2]["ephemeral"])
            self.assertIn(reason, press.response.calls[0][1][0])

    def test_stale_button_after_a_newer_roll(self):
        kw = self.check(ALICE, "STR", 62)
        self.check(ALICE, "DEX", 90)
        click = it(ALICE, message=FakeMessage())
        self.arun(kw["view"].luck_button.callback(click))
        self.assertIn("latest roll", click.response.calls[0][1][0])

    def test_no_button_for_luck_san_numeric_or_fumble(self):
        for text, natural in (("luck", 80), ("SAN", 80), ("45", 80), ("STR", 100)):
            with self.subTest(text=text):
                self.assertNotIn("view", self.check(ALICE, text, natural))

    def test_private_campaign_roll_and_cancel(self):
        """An old row: a participant's private roll stored before keeps its private Luck flow."""
        from apps.discord_bot.play.rolls.roll_views import RollActionsView
        from cocbot.campaigns.service import CampaignService
        from tests.helpers import old_private_roll, roll_message
        with self.conn() as c:
            svc = CampaignService(c)
            camp = svc.create(KEEPER, "Masks", channel_id=TABLE, guild_id=GUILD)
            svc.invite(KEEPER, camp.id, ALICE)
            svc.join(ALICE, camp.id, self.ada_id)
        interaction = with_edits(it(KEEPER, TABLE))
        cmd = self.keeper_cog.app_command.get_command("rules")
        self.arun(cmd.callback(self.keeper_cog, interaction, None, None, None, True))
        self.assertIn("Luck spending on", visible_reply(interaction)[1][0])

        d100(62)
        with self.conn() as c:
            kw = roll_message(self.db, old_private_roll(c, ALICE, GUILD, TABLE, "STR").roll)
        self.assertTrue(kw["ephemeral"])
        self.assertIn("Masks · rules v2", kw["embed"].footer.text)
        view = kw["view"]
        from engine.discord import action_groups, controls
        import discord
        public = SimpleNamespace(id=501, flags=SimpleNamespace(ephemeral=False), components=[], embeds=[])
        forged = it(ALICE, TABLE, message=public)
        forged.client, forged.type = self.bot, discord.InteractionType.component
        raw = controls.bare(view.luck_button.custom_id)
        forged.data = dict(custom_id=raw, component_type=2)
        self.arun(action_groups.restore(forged, raw))
        kind, _, refusal = forged.response.calls[0]
        self.assertEqual(kind, "send_message")
        self.assertTrue(refusal["ephemeral"])
        self.assertNotIn("view", refusal)
        private = SimpleNamespace(id=502, flags=SimpleNamespace(ephemeral=True))
        click = it(ALICE, TABLE, message=private)
        self.arun(view.luck_button.callback(click))
        kind, _, pkw = click.response.calls[0]
        self.assertEqual(kind, "edit_message")                  # the private message itself becomes the prompt
        self.assertIn("Luck in **Masks**", pkw["embed"].description)
        cancel = it(ALICE, TABLE, message=private)
        self.arun(pkw["view"].cancel_button.callback(cancel))
        ckw = cancel.response.calls[0][2]
        self.assertIsInstance(ckw["view"], RollActionsView)
        self.assertIn("Cancelled", ckw["content"])

        click = it(ALICE, TABLE, message=private)
        self.arun(ckw["view"].luck_button.callback(click))
        press = it(ALICE, TABLE, message=private)
        self.arun(click.response.calls[0][2]["view"].option_buttons[0].callback(press))
        kind, _, done = press.response.calls[0]
        self.assertEqual(kind, "edit_message")
        self.assertIn("62 → **60**", done["embed"].description)
        with self.conn() as c:
            svc = CampaignService(c)
            self.assertEqual(svc.participant_luck(camp.id, self.ada_id, ALICE), 48)
            kinds = [e.kind for e in svc.history(KEEPER, camp.id)]
        self.assertEqual(self.luck(), 48)                      # one set of values
        self.assertIn("luck_spend", kinds)
        self.assertEqual(kinds.count("roll"), 1)

    def test_rolls_detail_shows_improvement_check(self):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Spot Hidden", 60)
        self.check(ALICE, "Spot Hidden", 40)
        _, _, kw = self.rolls_cmd(ALICE, 1)
        imp = next(f.value for f in kw["embed"].fields if f.name == "📈")
        self.assertIn(f"/character tick investigator:{self.ada_id} skill:Spot Hidden", imp)

    def test_rolls_command_is_private_and_owner_only(self):
        self.check(ALICE, "STR", 62, difficulty="hard")
        kind, _, kw = self.rolls_cmd(ALICE)
        self.assertTrue(kw["ephemeral"])
        self.assertIn("#1", kw["embed"].description)
        self.assertIn("(Hard)", kw["embed"].description)
        kind, _, kw = self.rolls_cmd(ALICE, 1)
        names = [f.name for f in kw["embed"].fields]
        self.assertIn("Dice", names)
        self.assertIn("can be spent", kw["embed"].fields[-1].value)
        self.assertNotIn("📈", names)                          # STR is a characteristic: no improvement checks
        kind, args, kw = self.rolls_cmd(BOB, 1)
        self.assertIn("No such roll", args[0])
        kind, _, kw = self.rolls_cmd(BOB)
        self.assertIn("no recorded rolls", kw["embed"].description)


if __name__ == "__main__":
    unittest.main()
