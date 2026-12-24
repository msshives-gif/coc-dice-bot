"""Discord layer: /check difficulty, the Spend Luck flow and /rolls (mocked interactions)."""
import asyncio
import itertools
import random
import unittest
from types import SimpleNamespace

from engine.rolling import dice
from tests.helpers import SeqRandom
from tests.fakes import HAVE_DISCORD, FakeFollowup, FakeResponse, check_controls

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
        for footer in (kw["embed"].footer.text, footer_text(Footer("检定者 Ada", "", 1), "zh"),
                       footer_text(Footer("Check by Roll #8", "x" * 3000, 1), "en")):       # cut, never the number
            self.assertEqual(_roll_number(SimpleNamespace(embeds=[SimpleNamespace(footer=SimpleNamespace(text=footer))])),
                             "1", footer)

    def test_regular_checks_look_as_before(self):
        kw = self.check(ALICE, "STR", 10)
        self.assertNotIn("Required", kw["embed"].description)
        self.assertNotIn("view", kw)                    # Extreme success: nothing left to buy
        self.assertNotIn("ephemeral", kw)

    def test_spend_luck_on_public_roll(self):
        from apps.discord_bot.play.rolls.roll_views import RollActionsView
        from apps.discord_bot.play.rolls.luck_views import LuckConfirmView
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
        self.assertIsInstance(confirm, LuckConfirmView)
        self.assertIn("Your Luck: 50", pkw["embed"].description)
        self.assertEqual([b.label for b in confirm.option_buttons],
                         ["Regular: −2 Luck", "Hard: −32 Luck", "Extreme: −50 Luck"])
        self.assertFalse(self.arun(confirm.interaction_check(it(BOB))))

        press = it(ALICE)
        self.arun(confirm.option_buttons[0].callback(press))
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
        self.assertIn("Spent 2 Luck", replay.response.calls[0][2]["content"])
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
        buy = it(ALICE)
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
        push = it(ALICE)
        push.channel = SimpleNamespace(id=LOUNGE, get_partial_message={666: first}.__getitem__)
        d100(30)
        self.arun(modal.on_submit(push))
        self.assertFalse(private.edits)
        self.assertIn("#2", first.edits[0]["embed"].description)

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
        self.assertFalse(private.edits or spend.followup.calls)
        with self.conn() as db:
            self.assertEqual(results.post_id(db, 1, str(LOUNGE)), "813")

    def test_missing_address_reports_partial_and_runs_all_followups(self):
        from unittest.mock import AsyncMock, patch
        from engine.discord import delivery
        from engine.discord import roll_posts
        from apps.discord_bot.play.rolls import check_command
        made = it(ALICE)
        made.original_response = AsyncMock(return_value=SimpleNamespace(id=927))
        d100(62)
        steps = {name: AsyncMock() for name in ("after_check", "after_read", "after_augment")}
        with patch.multiple(check_command, **steps), patch.object(roll_posts, "remember", side_effect=OSError()):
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
        for private, visibility in ((True, "private"), (False, "concealed")):
            made = it(ALICE)
            made.original_response = AsyncMock(side_effect=OSError())
            roll = SimpleNamespace(id=41, private=private, visibility=visibility)
            self.arun(sent_roll(made, self.db, roll, None, None))
            _, args, flags = made.response.calls[0]
            self.assertTrue(flags["ephemeral"])
            self.assertEqual(args[0], "Saved. See /rolls roll:41.")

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
        interaction = it(KEEPER, TABLE)
        cmd = self.keeper_cog.app_command.get_command("rules")
        self.arun(cmd.callback(self.keeper_cog, interaction, None, None, None, True))
        self.assertIn("Luck spending on", interaction.response.calls[0][1][0])

        d100(62)
        with self.conn() as c:
            kw = roll_message(self.db, old_private_roll(c, ALICE, GUILD, TABLE, "STR").roll)
        self.assertTrue(kw["ephemeral"])
        self.assertIn("Masks · rules v2", kw["embed"].footer.text)
        view = kw["view"]
        click = it(ALICE, TABLE)
        self.arun(view.luck_button.callback(click))
        kind, _, pkw = click.response.calls[0]
        self.assertEqual(kind, "edit_message")                  # the private message itself becomes the prompt
        self.assertIn("Luck in **Masks**", pkw["embed"].description)
        cancel = it(ALICE, TABLE)
        self.arun(pkw["view"].cancel_button.callback(cancel))
        ckw = cancel.response.calls[0][2]
        self.assertIsInstance(ckw["view"], RollActionsView)
        self.assertIn("Cancelled", ckw["content"])

        click = it(ALICE, TABLE)
        self.arun(ckw["view"].luck_button.callback(click))
        press = it(ALICE, TABLE)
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
        self.assertIn("Improvement check: earned", imp)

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
