"""Opposed rolls (docs/ROLLS.md, "Opposed rolls"). Mocked interactions, a real temporary database.

Ada (ALICE): STR 60, Spot Hidden at its base 25. Bob (BOB): the same characteristics but DEX 70. By hand: 10 on
Spot Hidden 25 is a Hard success (12 or less); 40 on DEX 70 a Regular one (hard is 35 or less); 50 on STR 60 and on
DEX 70 Regular; 45 on STR 60 Regular.
"""
import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests.fakes import HAVE_DISCORD, set_input
from tests import test_roll_discord as base
from tests.test_roll_discord import ALICE, BOB, FULL, GUILD, KEEPER, LOUNGE, TABLE, FakeMessage, d100, it
from engine.discord.controls import bare

if HAVE_DISCORD:
    from engine.discord.bot import GameBot, register_commands


def _message(number, *, private=False):
    from discord.utils import utcnow
    message = FakeMessage()
    message.id, message.created_at = number, utcnow()
    message.flags = SimpleNamespace(ephemeral=private)
    message.channel = SimpleNamespace(id=LOUNGE)
    return message


async def _missing_message(**kw):
    import discord
    raise discord.NotFound(SimpleNamespace(status=404, reason="Unknown Message"),
                           {"code": 10008, "message": "Unknown Message"})


def _opponents(conn):
    from cocbot.characters.service import InvestigatorService
    ada_id = base._ada(conn)
    svc = InvestigatorService(conn)
    bob = svc.create(BOB, "Bob")
    svc.set_characteristics(BOB, bob.id, dict(FULL, DEX=70))
    svc.select(BOB, svc.finalize(BOB, bob.id).id, GUILD)
    return ada_id


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class OpposedRollsTests(unittest.TestCase):
    tearDown = base.RollDiscordTests.tearDown
    arun = base.RollDiscordTests.arun
    conn = base.RollDiscordTests.conn

    def setUp(self):
        # A real file for the restart tests: they must still meet SQLite's file locks (a read left open while
        # another connection commits fails on a file and passes on the named in-memory copy). The rest drive
        # commands one after another and take the in-memory copy (tests/helpers.py::prepared_db).
        restart = self._testMethodName.startswith("test_restart_")
        base.RollDiscordTests.setUp(self, in_memory=not restart, seed=_opponents)

    def start(self, uid, text, natural, channel=LOUNGE, weapon=None):
        d100(natural)
        interaction = it(uid, channel)
        interaction.client = self.bot
        post = FakeMessage()
        post.id = 845

        async def original():
            return post
        interaction.original_response = original
        self.arun(self.bot.tree.get_command("check").callback(interaction, text, 0, None, opposed=True,
                                                              **({"weapon": weapon} if weapon else {})))
        return interaction.response.calls[0][2]

    def against(self, view, uid, subject, natural, channel=LOUNGE, dice="0", weapon="unarmed"):
        """Press Roll against, fill the form, submit it with the dice given; (the reply's kwargs, the first message).
        A weapon skill asks its weapon first, answered with ``weapon`` (a select value); the
        comparison is then that answer's first follow-up (``self.submitted``: the follow-ups after it)."""
        msg = FakeMessage()
        press = it(uid, channel, message=msg)
        self.arun(view.against_button.callback(press))
        kind, (modal,), _ = press.response.calls[0]
        self.assertEqual(kind, "send_modal")
        set_input(modal.subject, subject)
        set_input(modal.dice, dice)
        d100(natural)
        submit = it(uid, channel)
        self.arun(modal.on_submit(submit))
        self.submitted = submit
        from engine.discord.attacks import OptionView
        pick = submit.response.calls[0][2].get("view")
        if isinstance(pick, OptionView):
            pick.select._values = [weapon]
            answer = it(uid, channel)
            self.arun(pick.select.callback(answer))
            (a, k), rest = answer.followup.calls[0], answer.followup.calls[1:]
            from types import SimpleNamespace
            self.submitted = SimpleNamespace(followup=SimpleNamespace(calls=rest))
            return dict(k, content=a[0]), msg
        return submit.response.calls[0][2], msg

    def rows(self):
        with self.conn() as c:
            return [tuple(r) for r in c.execute("SELECT roll_id, opposed_of FROM rolls ORDER BY roll_id")]

    def restart(self):
        self.arun(self.bot.close())
        self.bot = GameBot(db_path=self.db)
        register_commands(self.bot)

    def detail(self, uid, number, channel=LOUNGE):
        request = it(uid, channel)
        self.arun(self.bot.tree.get_command("rolls").callback(request, number))
        return request.response.calls[0][2].get("view")

    def dead(self, uid, item, message=None):
        import discord
        from apps.discord_bot.recovery.dead_buttons import reply
        press = it(uid, message=message)
        press.type = (discord.InteractionType.modal_submit if isinstance(item, discord.ui.Modal)
                      else discord.InteractionType.component)
        press.data = {"custom_id": bare(item.custom_id)}
        self.arun(reply(self.bot, press))
        return press.response.calls[0][2]["view"]

    def comparison(self, skill="Brawl", natural=11, answer="Brawl", other=20):
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_edit import SheetRestService
        weapon = None
        if skill == "Brawl":
            weapon = "Club"
            with self.conn() as c:
                InvestigatorService(c).set_skill(ALICE, self.ada_id, skill, 60)
                SheetRestService(c).add_weapon(ALICE, self.ada_id, name=weapon, skill=skill, damage="1D6+DB")
        first = self.start(ALICE, skill, natural, weapon=weapon)["view"]
        press = it(BOB, message=_message(845))
        self.arun(first.against_button.callback(press))
        form = press.response.calls[0][1][0]
        set_input(form.subject, answer)
        d100(other)
        submit = it(BOB)
        submit.client = self.bot
        old = _message(846)
        if weapon:
            self.arun(form.on_submit(submit))
            pick = submit.response.calls[0][2]["view"]
            pick.select._values = ["unarmed"]
            choice = it(BOB, message=_message(999, private=True))
            choice.client = self.bot
            posts = []

            async def send(*args, **kw):
                posts.append(kw)
                return old if len(posts) == 1 else _message(847)

            choice.followup.send = send
            self.arun(pick.select.callback(choice))
            return old, posts[0]["view"]
        send = submit.response.send_message

        async def response(*args, **kw):
            await send(*args, **kw)
            return SimpleNamespace(resource=old)

        submit.response.send_message = response
        self.arun(form.on_submit(submit))
        return old, submit.response.calls[0][2]["view"]

    def price(self, old, view, user=BOB, index=-1, option=0):
        open_menu = it(user, message=old)
        self.arun(view.side_luck_buttons[index].callback(open_menu))
        return open_menu.response.calls[0][2]["view"].option_buttons[option]

    def test_swap_during_damage_send(self):
        from cocbot.rolls import opposed
        from cocbot.rolls.service import RollService
        old, view = self.comparison()
        price = self.price(old, view)
        spend, swap = it(BOB, message=_message(850, private=True)), it(ALICE, message=_message(848))
        spend.client = swap.client = self.bot
        swap.edit_original_response = swap.message.edit

        async def run():
            started, release = asyncio.Event(), asyncio.Event()
            posts = []

            async def send(*args, **kw):
                posts.append(kw)
                if len(posts) == 1:
                    return swap.message
                started.set()
                await release.wait()
                return _message(849)

            spend.followup.send = send
            buying = asyncio.create_task(price.callback(spend))
            try:
                await asyncio.wait_for(started.wait(), 3)
                pressing = asyncio.create_task(posts[0]["view"].swap_button.callback(swap))
                await asyncio.sleep(0)
                acknowledged = swap.response.calls[0][0]
            finally:
                release.set()
                await buying
            await pressing
            self.assertEqual(acknowledged, "defer")

        self.arun(run())
        with self.conn() as c:
            self.assertEqual(opposed.answered(RollService(c), 1).attacker_id, 2)

    def test_failed_second_publication_retires_wrong_winner(self):
        from engine.table import results
        from cocbot.rolls import opposed
        from cocbot.rolls.service import RollService
        old, view = self.comparison("STR", 41, "DEX", 21)
        alice = self.price(old, view, ALICE, 0, -1)
        bob = self.price(old, view, option=-1)
        a, b = it(ALICE, message=_message(851, private=True)), it(BOB, message=_message(852, private=True))
        a.client = b.client = self.bot
        latest = _message(847)

        async def run():
            started, release = asyncio.Event(), asyncio.Event()

            async def hold_first(*args, **kw):
                started.set()
                await release.wait()
                return latest

            async def drop(*args, **kw):
                if "Opposed roll" in kw.get("content", ""):
                    raise OSError("refused")
                return _message(853)

            a.followup.send, b.followup.send = hold_first, drop
            first = asyncio.create_task(alice.callback(a))
            await asyncio.wait_for(started.wait(), 3)
            second = asyncio.create_task(bob.callback(b))
            await asyncio.sleep(0)
            release.set()
            await asyncio.gather(first, second)

        self.arun(run())
        with self.conn() as c:
            self.assertEqual(opposed.answered(RollService(c), 1).winner.id, 2)
            self.assertEqual(c.execute("SELECT count(*) FROM payments").fetchone()[0], 2)
            self.assertFalse(results.post_context(c, 2, str(LOUNGE)).get("swap"))
        self.assertNotIn("content", latest.edits[-1])
        self.assertIsNone(latest.edits[-1]["view"])
        for word in ("#1", "#2", "/rolls roll:2"):
            self.assertIn(word, latest.edits[-1]["embed"].description)

    def test_restart_deleted_comparison_reposts_damage(self):
        from engine.table import results
        old, view = self.comparison(natural=42)
        price = self.price(old, view)
        lower = view.below.message
        self.restart()
        menu = self.dead(BOB, price)
        spend = it(BOB, message=_message(850, private=True))
        spend.client = self.bot
        old.edit = _missing_message
        spend.channel = SimpleNamespace(id=LOUNGE, get_partial_message={846: old, 847: lower}.get)
        posts = []

        async def send(*args, **kw):
            posts.append(kw)
            return _message(847 + len(posts))

        spend.followup.send = send
        self.arun(menu.option_buttons[0].callback(spend))
        self.assertEqual(sum("Opposed roll" in p.get("content", "") for p in posts), 1)
        damage, = [p["view"] for p in posts if getattr(p.get("view"), "damage_buttons", None)]
        self.assertEqual(damage.roll_id, 2)
        self.assertFalse(posts[0].get("ephemeral"))
        self.assertIsNone(lower.edits[-1]["view"])
        with self.conn() as c:
            self.assertEqual(results.post_id(c, 2, str(LOUNGE)), "848")
            self.assertNotIn("lower", results.post_context(c, 2, str(LOUNGE)))
            self.assertEqual(c.execute("SELECT count(*) FROM payments").fetchone()[0], 1)

    def test_deleted_upper_acknowledges_before_lower(self):
        old, view = self.comparison()
        swap = it(BOB, message=old)
        swap.client = self.bot
        swap.response.edit_message = _missing_message
        seen = []

        async def lower(**kw):
            seen.append(swap.response.is_done())

        view.below.message.edit = lower
        self.arun(view.swap_button.callback(swap))
        self.assertEqual(seen, [True])
        self.assertIn("Opposed roll", str(swap.followup.calls))

    def test_restart_obsolete_tick_after_refused_cleanup(self):
        import discord
        from apps.discord_bot.recovery.dead_buttons import reply
        old, view = self.comparison("Spot Hidden", 3, "DEX", 80)
        tick = view.buttons[1]
        old.components = [discord.ActionRow(row) for row in view.to_components()]

        async def refuse(**kw):
            raise OSError("edit refused")

        async def send(*args, **kw):
            return _message(847)

        old.edit = refuse
        spend = it(BOB, message=_message(850, private=True))
        spend.client, spend.followup.send = self.bot, send
        self.arun(self.price(old, view).callback(spend))
        self.restart()
        press = it(ALICE, message=old)
        press.type = discord.InteractionType.component
        press.data = dict(custom_id=bare(tick.custom_id), component_type=2)
        self.arun(reply(self.bot, press))
        _, args, kw = press.response.calls[0]
        self.assertTrue(kw["ephemeral"])
        self.assertIsNone(kw.get("view"))
        self.assertIn("anymore", args[0])
        live = it(ALICE, message=old)
        self.arun(tick.callback(live))
        self.assertTrue(live.response.calls[0][2]["ephemeral"])
        with self.conn() as c:
            self.assertIsNone(c.execute("SELECT 1 FROM investigator_ticks").fetchone())

    def test_restart_invitation_relinked(self):
        import discord
        from apps.discord_bot.recovery.dead_buttons import reply
        from cocbot.campaigns.service import CampaignService
        first = self.start(ALICE, "STR", 41)["view"]
        press = it(BOB, message=_message(845))
        self.arun(first.against_button.callback(press))
        form = press.response.calls[0][1][0]
        set_input(form.subject, "DEX")
        with self.conn() as c:
            CampaignService(c).create(KEEPER, "Masks", channel_id=LOUNGE, guild_id=GUILD)
        submit, live, member, dead = [it(user, message=_message(845)) for user in (BOB, BOB, KEEPER, BOB)]
        self.arun(form.on_submit(submit))
        self.arun(first.against_button.callback(live))
        self.arun(first.against_button.callback(member))
        self.restart()
        dead.type = discord.InteractionType.component
        dead.data = dict(custom_id=bare(first.against_button.custom_id), component_type=2)
        dead.message.components = [discord.ActionRow(row) for row in first.to_components()]
        self.arun(reply(self.bot, dead))
        for interaction in (live, submit, dead, member):
            _, args, kw = interaction.response.calls[0]
            self.assertTrue(kw.get("ephemeral"))
            self.assertIn("channel" if interaction is member else "Only members", args[0])
        self.assertEqual(self.rows(), [(1, 1)])

    def test_campaign_outsider_with_a_sheet_never_gets_the_form(self):
        from cocbot.campaigns.service import CampaignService
        with self.conn() as c:
            svc = CampaignService(c)
            camp = svc.create(KEEPER, "Masks", channel_id=TABLE, guild_id=GUILD)
            svc.invite(KEEPER, camp.id, ALICE)
            svc.join(ALICE, camp.id, self.ada_id)
        first = self.start(ALICE, "STR", 41, TABLE)["view"]
        for user, channel, words in [(BOB, TABLE, "Only members of this campaign"), (KEEPER, LOUNGE, "channel")]:
            press = it(user, channel)
            self.arun(first.against_button.callback(press))
            kind, args, kw = press.response.calls[0]
            self.assertEqual(kind, "send_message")
            self.assertTrue(kw["ephemeral"])
            self.assertIn(words, args[0])
        with self.conn() as c:
            CampaignService(c).leave(ALICE, camp.id)
        press = it(ALICE, TABLE)
        self.arun(first.against_button.callback(press))
        _, args, kw = press.response.calls[0]
        self.assertTrue(kw["ephemeral"])
        self.assertTrue(args[0].startswith("⚠️ **Ada** no longer plays"))

    def test_only_the_granted_answer_can_commit(self):
        from dataclasses import replace
        from cocbot.rolls import opposed
        from cocbot.rolls.service import RollService
        from cocbot.campaigns.checks import plan_check
        from engine.errors import InvalidState
        from engine.table.test_sets import TestSet
        first = self.start(ALICE, "STR", 41)["view"]
        self.start(ALICE, "DEX", 36)

        def another(tx):
            RollService(tx).roll_check(plan_check(tx, ALICE, GUILD, LOUNGE, "DEX"), ALICE,
                                       guild_id=GUILD, channel_id=LOUNGE)
            return plan_check(tx, BOB, GUILD, LOUNGE, "DEX")

        with self.conn() as c:
            svc = RollService(c)
            ada = plan_check(c, ALICE, GUILD, LOUNGE, "DEX")
            for plan in (lambda tx: ada, another):
                d100(21, 24)
                with self.assertRaises(InvalidState):
                    opposed.answer(svc, 1, BOB, plan, guild_id=GUILD, channel_id=LOUNGE)
            with self.assertRaises(InvalidState):
                opposed.start(svc, replace(ada, concealed=True), ALICE, guild_id=GUILD, channel_id=LOUNGE)
        join = TestSet.join
        with patch.object(TestSet, "join", lambda batch, first, test: join(batch, 2, test)):
            self.against(first, BOB, "DEX", 21)
        _, args, kw = self.submitted.response.calls[0]
        self.assertTrue(kw["ephemeral"])
        self.assertIn("Nothing changed", args[0])
        self.assertEqual(self.rows(), [(1, 1), (2, 2)])

    def prices(self, first, message):
        press = it(ALICE, message=message)
        self.arun(first.callback(press))
        return press.response.calls[0][2]["view"].option_buttons[-1]

    def test_side_payment_cannot_change_another_contest(self):
        from cocbot.rolls import offers
        self.start(BOB, "STR", 49)
        answer, _ = self.against(self.start(ALICE, "STR", 41)["view"], BOB, "DEX", 21)
        price = self.prices(answer["view"].side_luck_buttons[0], _message(846))
        settle = offers.settle

        def extra(tx, *args, **kw):
            result = settle(tx, *args, **kw)
            tx.execute("UPDATE contests SET until=1 WHERE contest_id=1")
            return result

        pay = it(ALICE, message=_message(851, private=True))
        with patch.object(offers, "settle", extra):
            self.arun(price.callback(pay))
        self.assertIn("Nothing changed", str(pay.response.calls))
        self.assertTrue(pay.response.calls[0][2]["ephemeral"])
        with self.conn() as c:
            self.assertGreater(c.execute("SELECT until FROM contests WHERE contest_id=1").fetchone()[0], 1)
            self.assertEqual(c.execute("SELECT luck FROM investigators WHERE investigator_id=?",
                                       (self.ada_id,)).fetchone()[0], 50)

    def test_held_price_and_lost_confirmation(self):
        answer, _ = self.against(self.start(ALICE, "STR", 41)["view"], BOB, "DEX", 21)
        button = answer["view"].side_luck_buttons[0]
        price = self.prices(button, _message(846))
        with self.conn() as c:
            c.execute("UPDATE coc_sheets SET luck=15 WHERE investigator_id=?", (self.ada_id,))
            c.commit()
        low = it(ALICE, message=_message(851, private=True))
        self.arun(price.callback(low))
        self.assertIn("Not enough Luck", str((low.response.calls, low.followup.calls)))
        cheaper = self.prices(button, _message(846))
        pay = it(ALICE, message=_message(852, private=True))
        send = pay.followup.send
        received = []

        async def drop(*args, **kw):
            if "Opposed roll" in kw.get("content", ""):
                received.append(kw["content"])
                raise OSError("lost confirmation")
            return await send(*args, **kw)
        pay.followup.send = drop
        self.arun(cheaper.callback(pay))
        self.assertEqual(len(received), 1)
        self.assertIn("could not be confirmed", str(pay.followup.calls))
        self.assertTrue(pay.followup.calls[0][1]["ephemeral"])
        with self.conn() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM payments").fetchone()[0], 1)

    def test_a_private_ruling_acknowledges_before_waiting(self):
        from engine.discord import delivery
        first = self.start(ALICE, "Throw", 15, weapon="Rock")["view"]
        reply, _ = self.against(first, KEEPER, "15", 11)
        dodge = next(b for b in reply["view"].children if b.label == "Dodged")
        copy = self.dead(KEEPER, dodge)
        press = it(KEEPER, message=_message(880, private=True))
        press.client = self.bot
        from tests.fakes import checked_edit
        edits = []
        press.edit_original_response = checked_edit(edits)

        async def run():
            async with delivery.edit_lock(self.db, LOUNGE, 880):
                task = asyncio.create_task(copy.children[0].callback(press))
                await asyncio.sleep(0)
                self.assertEqual(press.response.calls[0][0], "defer")
            await task
        self.arun(run())
        self.assertIsNone(edits[0]["view"])
        self.assertFalse(press.message.edits)
        self.assertIn("dodges", str(press.followup.calls))

    def test_luck_during_the_answer_send_replaces_the_late_arrival(self):
        from engine.table import results
        first = self.start(ALICE, "STR", 41)["view"]
        start = _message(845)
        price = self.prices(first.luck_button, start)
        outsider = it(KEEPER, message=start)
        self.arun(first.against_button.callback(outsider))
        late = outsider.response.calls[0][1][0]
        set_input(late.subject, "45")
        press = it(BOB, message=start)
        self.arun(first.against_button.callback(press))
        modal = press.response.calls[0][1][0]
        set_input(modal.subject, "DEX")
        d100(21)
        submit, spend = it(BOB), it(ALICE, message=_message(852, private=True))
        spend.client = submit.client = self.bot
        posts = []

        async def run():
            gate, waiting = asyncio.Event(), asyncio.Event()

            async def block(*args, **kw):
                waiting.set()
                await gate.wait()
                submit.response._done = True
                posts.append((_message(846), kw))
                return SimpleNamespace(resource=posts[-1][0])

            async def follow(*args, **kw):
                posts.append((_message(847), kw))
                return posts[-1][0]

            submit.response.send_message, spend.followup.send = block, follow
            answer = asyncio.create_task(modal.on_submit(submit))
            await asyncio.wait_for(waiting.wait(), 3)
            second = it(KEEPER)
            await late.on_submit(second)
            self.assertIn("already been answered", second.response.calls[0][1][0])
            self.assertTrue(second.response.calls[0][2]["ephemeral"])
            pay = asyncio.create_task(price.callback(spend))
            await asyncio.sleep(0)
            gate.set()
            await asyncio.gather(answer, pay)
        self.arun(run())
        self.assertIn("Extreme success beats Hard success", posts[-1][1]["content"])
        self.assertFalse(posts[-1][1].get("ephemeral"))
        self.assertIsNone(posts[0][0].edits[-1]["view"])
        with self.conn() as c:
            self.assertEqual(results.post_id(c, 2, str(LOUNGE)), "847")

    def test_ruling_rereads_the_winner_after_the_pressed_card_edit(self):
        from cocbot.rolls.service import RollService
        first = self.start(ALICE, "Throw", 15, weapon="Rock")["view"]
        reply, _ = self.against(first, KEEPER, "15", 11)
        dodge = next(b for b in reply["view"].children if b.label == "Dodged")
        press = it(KEEPER, message=_message(880))
        edit = press.response.edit_message

        async def change(**kw):
            await edit(**kw)
            with self.conn() as c:
                RollService(c).spend_luck(ALICE, 1, "hard")
        press.response.edit_message = change
        self.arun(dodge.callback(press))
        self.assertIn("hits: Hard success beats NPC", press.followup.calls[0][1]["content"])

    def test_deleted_invitation_does_not_make_a_delivered_answer_fail(self):
        import discord
        first = self.start(ALICE, "STR", 41)["view"]
        press = it(BOB, message=_message(845))
        self.arun(first.against_button.callback(press))
        form = press.response.calls[0][1][0]
        set_input(form.subject, "DEX")

        async def missing(**kw):
            raise discord.NotFound(SimpleNamespace(status=404, reason="Unknown Message"), "gone")
        press.message.edit = missing
        submit = it(BOB)
        d100(21)
        self.arun(form.on_submit(submit))
        self.assertIn("Opposed roll #1 against roll #2", submit.response.calls[0][2]["content"])
        self.assertFalse(submit.followup.calls)

    def test_restart_after_failed_answer_send_recovers_both_addresses(self):
        import discord
        from apps.discord_bot.recovery.dead_buttons import reply
        first = self.start(ALICE, "STR", 41)["view"]
        press = it(BOB, message=_message(845))
        self.arun(first.against_button.callback(press))
        form = press.response.calls[0][1][0]
        set_input(form.subject, "DEX")
        d100(21)
        submit = it(BOB)

        async def fail(*args, **kw):
            if not kw.get("ephemeral"):
                raise OSError("refused")
            await submit.response._record("send_message", *args, **kw)
        submit.response.send_message = fail
        self.arun(form.on_submit(submit))
        self.restart()
        for control, kind in [(first.against_button, discord.InteractionType.component),
                              (form, discord.InteractionType.modal_submit)]:
            retry = it(BOB, message=press.message, interaction_id=submit.id)
            retry.type = kind
            retry.data = dict(custom_id=bare(control.custom_id), component_type=2,
                              components=[dict(type=1, components=[dict(type=4, custom_id="subject", value="DEX")])])
            self.arun(reply(self.bot, retry))
            _, args, kw = retry.response.calls[0]
            self.assertTrue(kw["ephemeral"])
            self.assertIn("/rolls roll:2", args[0])
            self.assertNotIn("without saving", args[0])
        self.assertEqual(self.rows(), [(1, 1), (2, 1)])

    def test_restart_with_answer_form_open_and_another_responder(self):
        first = self.start(ALICE, "STR", 41)["view"]
        press = it(BOB)
        self.arun(first.against_button.callback(press))
        form = press.response.calls[0][1][0]
        self.restart()
        self.assertIsNone(self.detail(BOB, 1, TABLE))
        other = self.detail(KEEPER, 1)
        reopened = self.dead(BOB, form)
        result, _ = self.against(reopened, BOB, "DEX", 21)
        self.assertIn("rolled 41", result["content"])
        self.assertIn("rolled 21", result["content"])
        late = it(KEEPER)
        self.arun(other.against_button.callback(late))
        self.assertIn("already been answered", late.response.calls[0][1][0])
        self.assertEqual(self.rows(), [(1, 1), (2, 1)])

    def test_restart_on_comparison_each_player_can_spend_only_on_their_own_side(self):
        from discord.utils import utcnow
        first = self.start(ALICE, "Spot Hidden", 10)["view"]
        result, _ = self.against(first, BOB, "DEX", 40)
        comparison = FakeMessage()
        comparison.created_at = utcnow()
        self.restart()
        self.assertIsNotNone(self.detail(ALICE, 1).luck_button)
        self.assertIsNone(self.detail(BOB, 1))
        live = self.dead(BOB, result["view"].side_luck_buttons[1], comparison)
        opened = it(BOB)
        self.arun(live.luck_button.callback(opened))
        menu = opened.response.calls[0][2]["view"]
        self.arun(menu.option_buttons[-1].callback(it(BOB)))
        self.assertIn("wins: Extreme success beats Hard success", comparison.edits[-1]["content"])
        self.assertFalse(getattr(self.detail(BOB, 2), "luck_button", None))
        self.start(ALICE, "STR", 31)
        self.assertFalse(getattr(self.detail(ALICE, 1), "luck_button", None))

    def test_restart_after_luck_turns_a_dodge_into_a_hit(self):
        from discord.utils import utcnow
        from apps.discord_bot.posts.questions import posted
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_edit import SheetRestService
        from tests import test_pulp_discord_play as play
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Brawl", 60)
            SheetRestService(c).add_weapon(ALICE, self.ada_id, name="Club", skill="Brawl", damage="1D6+DB")
        first = self.start(ALICE, "Brawl", 34, weapon="Club")["view"]
        self.assertIsNone(self.detail(ALICE, 1))
        result, _ = self.against(first, BOB, "Dodge", 15)
        post = FakeMessage()
        post.id, post.created_at, post.content = 846, utcnow(), result["content"]
        posted(result["view"], post)
        self.restart()
        luck = self.dead(ALICE, result["view"].side_luck_buttons[0], post)
        opened = it(ALICE)
        self.arun(luck.luck_button.callback(opened))
        self.arun(opened.response.calls[0][2]["view"].option_buttons[-1].callback(it(ALICE)))
        change = post.edits[-1]
        self.assertIn("hits", change["content"])
        self.restart()
        button = change["view"].damage_buttons[0]
        first, other = (self.dead(ALICE, button, post) for _ in range(2))
        play.feed(3, 2)
        hit, repeat = it(ALICE), it(ALICE)
        self.arun(first.damage_buttons[0].callback(hit))
        self.arun(other.damage_buttons[0].callback(repeat))
        self.assertIn("Club", play.text_of(hit.response.calls[0]))
        self.assertIn("already rolled", play.text_of(repeat.response.calls[0]))

    def test_restart_after_opening_luck_reverses_public_winner_and_withdraws_tick(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, Mock
        import discord
        from apps.discord_bot.posts.questions import posted
        from cocbot.characters.service import InvestigatorService
        with self.conn() as conn:
            svc = InvestigatorService(conn)
            for uid in (ALICE, BOB):
                svc.set_skill(uid, svc.active(uid, GUILD).id, "Spot Hidden", 60)
        first = self.start(ALICE, "Spot Hidden", 41)["view"]
        result, _ = self.against(first, BOB, "Spot Hidden", 21)
        view = result["view"]
        posted(view, SimpleNamespace(id=846))
        self.arun(view.buttons[2].callback(it(BOB, message=FakeMessage())))
        opened = it(ALICE, message=FakeMessage())
        self.arun(view.side_luck_buttons[0].callback(opened))
        option = opened.response.calls[0][2]["view"].option_buttons[-1]
        self.restart()
        menu = self.dead(ALICE, option)
        spend = it(ALICE)
        # An ambiguous edit failure leaves the stored verdict and one private pointer.
        gone = OSError("connection dropped")
        missing = SimpleNamespace(edit=AsyncMock(side_effect=gone))
        from engine.table.results import note_post
        note_post(self.db, 1, 2, str(LOUNGE), "846")
        spend.channel = SimpleNamespace(id=LOUNGE, get_partial_message=Mock(return_value=missing))
        self.arun(menu.option_buttons[-1].callback(spend))
        spend.channel.get_partial_message.assert_called_once_with(846)
        self.assertEqual(missing.edit.await_count, 2)  # edit and neutral cleanup only
        # The public sheet balance notice travels independently of the failed card.
        self.assertNotIn("Opposed roll", str(spend.followup.calls))
        self.assertFalse(any(k.get("view") for _, k in spend.followup.calls))
        (notice, private), = [(a, k) for a, k in spend.followup.calls if "/rolls roll:1" in str(a)]
        self.assertTrue(private["ephemeral"])
        self.assertIn("/rolls roll:1", notice[0])
        from cocbot.rolls import opposed
        from cocbot.rolls.service import RollService
        with self.conn() as conn:
            winner = opposed.answered(RollService(conn), 1).winner
            self.assertEqual((winner.user_id, winner.effective), (str(ALICE), 12))
        duplicate = it(ALICE, interaction_id=spend.id)
        self.arun(menu.option_buttons[-1].callback(duplicate))
        self.assertFalse(duplicate.followup.calls)
        self.assertTrue(duplicate.response.calls[0][2]["ephemeral"])
        with self.conn() as conn:
            self.assertIsNone(conn.execute("SELECT 1 FROM investigator_ticks").fetchone())
            self.assertEqual(21, conn.execute("SELECT luck FROM investigators WHERE investigator_id=?",
                                              (self.ada_id,)).fetchone()[0])

    def test_skill_against_characteristic_the_better_level_wins_once(self):
        kw = self.start(ALICE, "Spot Hidden", 10)
        view = kw["view"]
        self.assertIn("Roll against", kw["embed"].description)
        self.assertIn("Each player can spend Luck on their own roll", kw["embed"].description)
        self.assertFalse(hasattr(view, "push_button"))
        self.assertIsNotNone(view.luck_button)                       # the starter's, before the answer
        own = it(ALICE)
        self.arun(view.against_button.callback(own))
        self.assertIn("You started this. Someone else must answer it.", own.response.calls[0][1][0])
        reply, first_msg = self.against(view, BOB, "DEX", 40)
        text = reply["content"]
        self.assertIn("Opposed roll #1 against roll #2", text)
        self.assertIn("**Ada · User**: Spot Hidden (base) 25, rolled 10 → **Hard success**", text)
        self.assertIn("**Bob · User**: DEX (characteristic) 70, rolled 40 → **Regular success**", text)
        self.assertIn("🏆 **Ada · User** wins: Hard success beats Regular success.", text)
        self.assertEqual(self.rows(), [(1, 1), (2, 1)])
        self.assertIsNone(first_msg.edits[-1]["view"])
        self.assertIn("See the latest comparison with #2", first_msg.edits[-1]["embed"].title)
        again = it(KEEPER)                                            # a second answer: the stored result
        self.arun(view.against_button.callback(again))
        self.assertIn("already been answered", again.response.calls[0][1][0])
        self.assertIn("wins: Hard success beats Regular success", again.response.calls[0][1][0])
        self.assertEqual(len(self.rows()), 2)
        from cocbot.rolls import history as roll_history
        from engine.discord import cards
        self.assertIn("opposed, answered by #2", cards.draw(roll_history.recent(self.db, ALICE, "en"), "en").description)
        self.assertIn("opposes #1", cards.draw(roll_history.recent(self.db, BOB, "en"), "en").description)
        # (Keeper Rulebook p. 99, Pulp Cthulhu p. 60): Bob buys his 40 up to Extreme (14) for 26 Luck
        # on the comparison: judged again and posted again, the old comparison's buttons gone
        side = next(b for b in reply["view"].side_luck_buttons if "Bob" in b.label)
        opened = it(BOB, LOUNGE, message=FakeMessage())
        self.arun(side.callback(opened))
        spend = it(BOB, LOUNGE)
        self.arun(opened.response.calls[0][2]["view"].option_buttons[-1].callback(spend))
        again = "\n".join(k.get("content") or "" for _, k in spend.followup.calls)
        self.assertIn("**Bob** spent 26 Luck on roll #2: 40 → 14, now Extreme success", again)
        self.assertIn("**Bob · User**: DEX (characteristic) 70, rolled 40 → 14 🍀26 → **Extreme success**", again)
        self.assertIn("🏆 **Bob · User** wins: Extreme success beats Hard success.", again)
        self.assertIsNone(opened.message.edits[-1]["view"])

    def test_answer_form_and_price_survive_only_their_own_changes(self):
        from engine.table import results
        from engine.table.records import About
        first = self.start(ALICE, "STR", 41)["view"]
        opened = it(ALICE)
        self.arun(first.luck_button.callback(opened))
        price = opened.response.calls[0][2]["view"].option_buttons[0]
        press = it(BOB)
        self.arun(first.against_button.callback(press))
        modal = press.response.calls[0][1][0]
        set_input(modal.subject, "DEX")
        wrong = it(KEEPER)
        self.arun(modal.on_submit(wrong))
        self.assertTrue(wrong.response.calls[0][2]["ephemeral"])
        self.assertEqual(self.rows(), [(1, 1)])
        d100(21)
        self.arun(modal.on_submit(it(BOB)))
        self.arun(price.callback(it(ALICE)))
        self.arun(price.callback(it(ALICE)))
        with self.conn() as conn:
            verdict = results.position(conn, About("contest", 1), 0).comparison
            self.assertIsNone(verdict.margin)
            self.assertEqual(verdict.winner, "second")
            self.assertFalse(verdict.sides[0].counts_as_failed)
            self.assertEqual(verdict.detail.first.luck_spent, 11)
            self.assertEqual(conn.execute("SELECT count(*) FROM payments").fetchone()[0], 1)

    def test_tick_keeps_the_no_weapon_line(self):
        from tests.helpers import posted
        start = it(ALICE)
        d100(3)
        self.arun(self.bot.tree.get_command("check").callback(start, "Brawl", 0, None, opposed=True))
        view = posted(self.arun, start, lambda: it(ALICE))[2]["view"]
        reply, _ = self.against(view, BOB, "Dodge", 80)
        self.assertIn("no damage is offered", reply["content"])
        tick = it(ALICE, message=FakeMessage())
        self.arun(reply["view"].buttons[1].callback(tick))
        edited = tick.response.calls[0][2]["content"]
        self.assertIn("no damage is offered", edited)
        self.assertNotIn("/character tick", edited)

    def test_tick_keeps_the_other_players_luck_receipt(self):
        first = self.start(ALICE, "Spot Hidden", 3)["view"]
        reply, _ = self.against(first, BOB, "DEX", 80)
        side = next(b for b in reply["view"].side_luck_buttons if "Bob" in b.label)
        opened = it(BOB, LOUNGE, message=FakeMessage())
        self.arun(side.callback(opened))
        spend = it(BOB, LOUNGE)
        self.arun(opened.response.calls[0][2]["view"].option_buttons[0].callback(spend))
        posted = next(k for _, k in spend.followup.calls if getattr(k.get("view"), "buttons", None))
        self.assertIn("**Bob** · Luck 50 → 40", posted["content"])
        tick = it(ALICE, LOUNGE, message=FakeMessage())
        self.arun(posted["view"].buttons[1].callback(tick))
        self.assertIn("**Bob** · Luck 50 → 40", tick.response.calls[0][2]["content"])

    def test_same_level_higher_value_wins_equal_value_is_an_impasse(self):
        view = self.start(ALICE, "STR", 50)["view"]
        text = self.against(view, BOB, "DEX", 50)[0]["content"]
        self.assertIn("🏆 **Bob · User** wins: both Regular success, and the higher value wins (70 against 60).", text)
        view = self.start(ALICE, "STR", 50)["view"]
        text = self.against(view, BOB, "STR", 45)[0]["content"]
        self.assertIn("Impasse: both Regular success with the same value (60)", text)

    def test_a_fumble_against_a_failure_names_each_side_s_level(self):
        view = self.start(ALICE, "Spot Hidden", 100)["view"]           # 100 on 25: a fumble
        text = self.against(view, BOB, "DEX", 80)[0]["content"]        # 80 on 70: a failure
        outcome = next(line for line in text.splitlines() if "🏆" in line)
        self.assertIn("**Bob · User** wins: Failure and Fumble count alike, and the higher value wins (70 against 25).",
                      outcome)
        self.assertNotIn("both", outcome)

    def test_keeper_answers_with_a_number_for_a_non_player_character(self):
        from cocbot.campaigns.service import CampaignService
        with self.conn() as c:
            svc = CampaignService(c)
            camp = svc.create(KEEPER, "Masks", channel_id=TABLE, guild_id=GUILD)
            svc.invite(KEEPER, camp.id, ALICE)
            svc.join(ALICE, camp.id, self.ada_id)
        view = self.start(ALICE, "STR", 70, TABLE)["view"]
        text = self.against(view, KEEPER, "50", 20, TABLE)[0]["content"]
        self.assertIn("**NPC**: Value 50, rolled 20 → **Hard success**", text)
        self.assertIn("🏆 **NPC** wins: Hard success beats Failure.", text)
        with self.conn() as c:
            self.assertEqual([tuple(r) for r in c.execute("SELECT campaign_id, opposed_of FROM rolls")],
                             [(camp.id, 1), (camp.id, 1)])

    def test_the_winner_of_an_opposed_combat_roll_gets_damage_buttons(self):
        """The comparison gave `/roll` text without the damage bonus, one a `/roll` could not read, and left out a
        fourth weapon; it now carries the Roll damage button of an ordinary success, below it when a Tick is there
        (the one weapon picked before the roll)."""
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_edit import SheetRestService
        from tests import test_pulp_discord_play as play
        with self.conn() as c:
            iid = c.execute("SELECT investigator_id FROM investigators WHERE owner_user_id=? ORDER BY investigator_id",
                            (str(ALICE),)).fetchone()[0]
            InvestigatorService(c).set_skill(ALICE, iid, "Brawl", 60)
            for name, damage in (("Club", "1D6+DB"), ("Scatter", "2D6/1D6/1D3"), ("Half", "1D6+DB/2"), ("Odd", "x")):
                SheetRestService(c).add_weapon(ALICE, iid, name=name, skill="Brawl", damage=damage)
        kw = self.start(ALICE, "Brawl", 41, weapon="Club")
        msg = FakeMessage()
        press = it(BOB, LOUNGE, message=msg)
        self.arun(kw["view"].against_button.callback(press))
        modal = press.response.calls[0][1][0]
        set_input(modal.subject, "Dodge")
        set_input(modal.dice, "0")
        d100(80)
        submit = it(BOB, LOUNGE)
        self.arun(modal.on_submit(submit))
        (_, below), = submit.followup.calls                           # the comparison carries the Tick
        view = below["view"]
        self.assertEqual([b.label for b in view.damage_buttons], ["Roll damage: Club"])
        other = it(BOB, LOUNGE)
        self.arun(view.damage_buttons[0].callback(other))
        self.assertIn("Only the person who rolled", other.response.calls[0][1][0])
        play.feed(3, 2)
        mine = it(ALICE, LOUNGE)
        self.arun(view.damage_buttons[0].callback(mine))
        self.assertIn("1D6 [3] + DB", play.text_of(mine.response.calls[0]))
        other = it(ALICE, LOUNGE)                                     # one damage per comparison
        self.arun(view.damage_buttons[0].callback(other))
        self.assertIn("already rolled", play.text_of(other.response.calls[0]))

    def test_an_attack_is_judged_by_the_dodge_and_fight_back_tie_rules(self):
        """An attack against a Dodge went to the higher skill on a tie, and two failures named a winner, who
        then got damage buttons (Keeper Rulebook p. 103: a dodge wins a tie, the attacker wins a tie against fighting
        back, two failures hit no one)."""
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_edit import SheetRestService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Brawl", 60)
            SheetRestService(c).add_weapon(ALICE, self.ada_id, name="Club", skill="Brawl", damage="1D6+DB")

        def run(subject, first, second):
            reply, _ = self.against(self.start(ALICE, "Brawl", first, weapon="Club")["view"], BOB, subject, second)
            view = reply.get("view")
            return reply["content"], getattr(view, "damage_buttons", None)
        # 42 on Brawl 60 against 28 on Dodge 35: both Regular, the dodge wins; no damage
        line, buttons = run("Dodge", 42, 28)
        self.assertIn("**Bob · User** dodges", line)
        self.assertIsNone(buttons)
        # 42 on Brawl 60 against 20 on Brawl 25 (fighting back): both Regular, the attacker hits
        line, _ = run("Brawl", 42, 20)
        self.assertIn("**Ada · User** hits", line)
        # 90 against 80: both fail, no one is hit and nothing to roll
        line, buttons = run("Brawl", 90, 80)
        self.assertIn("no one is hit", line)
        self.assertIsNone(buttons)

    def test_a_typed_dodge_beats_a_throw_of_the_same_level(self):
        # Throw 20 against 15, both Regular. The higher skill used to win before the defence was known.
        start = self.start(ALICE, "Throw", 15, weapon="Rock")
        reply, _ = self.against(start["view"], KEEPER, "15", 11)
        press = it(KEEPER, message=FakeMessage())
        dodge = next(b for b in reply["view"].children if b.label == "Dodged")
        self.arun(dodge.callback(press))
        self.assertEqual(press.response.calls[0][0], "edit_message")
        self.assertIsNone(press.response.calls[0][2]["view"])
        self.assertIn("dodges", press.followup.calls[0][1]["content"])

    def test_a_shot_is_not_opposed_and_a_keeper_can_swap_the_attacker(self):
        """Handgun against Dodge was judged as an ordinary opposed roll (the higher value "won", damage on
        a tie), and Fighting against Fighting always took the starter as the attacker, unsaid and uncorrectable."""
        from cocbot.characters.service import InvestigatorService
        from cocbot.characters.sheet_edit import SheetRestService
        with self.conn() as c:
            InvestigatorService(c).set_skill(ALICE, self.ada_id, "Brawl", 60)
            SheetRestService(c).add_weapon(ALICE, self.ada_id, name="Club", skill="Brawl", damage="1D6+DB")
            SheetRestService(c).add_weapon(ALICE, self.ada_id, name=".38", skill="Handgun", damage="1D10")
        # a firearm is refused at the door, starting or answering: nothing rolled, no round taken
        d100(10)
        shot = it(ALICE, LOUNGE)
        self.arun(self.bot.tree.get_command("check").callback(shot, "Handgun", 0, None, opposed=True, weapon=".38"))
        self.assertIn("never one side of an opposed roll", shot.response.calls[0][1][0])
        self.against(self.start(ALICE, "Brawl", 42, weapon="Club")["view"], BOB, "Handgun", 10)
        self.assertIn("never one side of an opposed roll", self.submitted.response.calls[0][1][0])
        with self.conn() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM rolls").fetchone()[0], 1)    # the Brawl start only
        # 42 on Brawl 60 against 20 on Brawl 25: both Regular; Ada assumed the attacker, then Bob
        reply, _ = self.against(self.start(ALICE, "Brawl", 42, weapon="Club")["view"], BOB, "Brawl", 20)
        self.assertIn("Either roller, if **Ada · User** was defending", reply["content"])
        swap, ada_damage = reply["view"].swap_button, self.submitted.followup.calls[0][1]["view"].damage_buttons[0]
        (tick,) = reply["view"].buttons.values()                       # Tick keeps the swap
        ticked = it(ALICE, LOUNGE)
        self.arun(tick.callback(ticked))
        self.assertIn(swap, ticked.response.calls[0][2]["view"].children)
        press = it(KEEPER, LOUNGE, message=FakeMessage())             # outside a campaign: only the two rollers
        self.arun(swap.callback(press))
        self.assertIn("Only the two sides of this contest", press.response.calls[0][1][0])
        import discord
        below = self.submitted.followup.calls[0][1]["view"]
        below.message = _message(881)

        async def deleted(**kw):
            raise discord.NotFound(SimpleNamespace(status=404, reason="Unknown Message"), "gone")
        below.message.edit = deleted
        press = it(BOB, LOUNGE, message=FakeMessage())
        self.arun(swap.callback(press))
        text = press.followup.calls[0][1]["content"]
        self.assertIn("🏆 **Bob · User** hits", text)
        self.assertIn("Attacker corrected to **Bob · User**", text)
        self.assertIsNone(press.response.calls[0][2]["view"])
        self.assertTrue(press.followup.calls[-1][1]["ephemeral"])
        self.assertIn("/rolls roll:3", str(press.followup.calls[-1]))
        self.assertTrue(press.followup.calls[1][1]["view"].damage_buttons)
        late = it(ALICE, LOUNGE)                                       # a press already on its way
        self.arun(ada_damage.callback(late))
        self.assertIn("no longer wins the opposed roll", late.response.calls[0][1][0])


if __name__ == "__main__":
    unittest.main()
