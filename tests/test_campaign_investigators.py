"""One set of HP, MP, Sanity and Luck per investigator (docs/CAMPAIGNS.md section 3)."""
import asyncio
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

from cocbot.campaigns.checks import plan_check
from cocbot.campaigns.quick_adjust import player_adjust
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import InvestigatorService
from engine.errors import InvalidState
from cocbot.characters.errors import Conflict
from engine.rolling import dice
from cocbot.pulp.service import PulpService
from cocbot.rolls.service import RollService
from tests.helpers import SeqRandom, fresh_db

KEEPER, KEEPER2, ALICE = "100", "200", "1001"
GUILD, CH, CH2, LOUNGE = 42, 5001, 5002, 5999
# Pulp HP (55+65)/5 = 24, MP 9, SAN 45, Luck 50
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}


def d100(value):
    dice.set_rng(SeqRandom([value % 10, value // 10]))


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()
        self.inv = InvestigatorService(self.conn)
        self.camps = CampaignService(self.conn)
        ada = self.inv.create(ALICE, "Ada", ruleset="pulp")
        self.inv.set_characteristics(ALICE, ada.id, FULL)
        self.ada = self.inv.finalize(ALICE, ada.id)
        self.inv.select(ALICE, self.ada.id, everywhere=True)
        self.camp = self.campaign(KEEPER, "Masks", CH)
        self.camps.invite(KEEPER, self.camp.id, ALICE)
        self.camps.join(ALICE, self.camp.id, self.ada.id)

    def tearDown(self):
        dice.set_rng(__import__("random").Random())
        self.conn.close()

    def campaign(self, keeper, name, channel):
        camp = self.camps.create(keeper, name, channel_id=channel, guild_id=GUILD)
        self.camps.set_rules(keeper, camp.id, ruleset="pulp")          # Luck spending on
        return camp

    def values(self):
        """(HP, MP, SAN, Luck) as the sheet shows them outside the campaign and in its channel; they must agree."""
        own = self.inv.get(ALICE, self.ada.id)
        ctx = self.camps.context(ALICE, CH)
        if ctx is not None:
            here = ctx.investigator
            self.assertEqual((here.hp, here.mp, here.san, here.luck), (own.hp, own.mp, own.san, own.luck))
        return own.hp, own.mp, own.san, own.luck


class PlayThroughTests(Base):
    def test_roster_keeps_player_order_when_join_times_tie(self):
        other = "1000"
        hero = self.inv.create(other, "Jo", ruleset="pulp")
        self.inv.set_characteristics(other, hero.id, FULL)
        self.inv.finalize(other, hero.id)
        self.camps.invite(KEEPER, self.camp.id, other)
        self.camps.join(other, self.camp.id, hero.id)
        self.conn.execute("UPDATE campaign_cast SET joined_at='2026-01-15T12:00:00Z'")
        roster = self.camps.roster(KEEPER, self.camp.id)
        self.assertEqual([e.investigator.name for e in roster], ["Jo", "Ada"])

    def test_one_set_of_numbers_from_joining_to_leaving(self):
        self.assertEqual(self.values(), (24, 9, 45, 50))
        self.camps.adjust(KEEPER, self.camp.id, self.ada.id, {"hp": 20}, confirmed=True)
        self.assertEqual(self.values(), (20, 9, 45, 50))
        player_adjust(self.conn, ALICE, CH, {"san": "-5"})
        self.assertEqual(self.values(), (20, 9, 40, 50))
        d100(62)
        roll = RollService(self.conn).roll_check(plan_check(self.conn, ALICE, GUILD, CH, "STR"), ALICE,
                                                 guild_id=GUILD, channel_id=CH)
        RollService(self.conn).spend_luck(ALICE, roll.id, "regular")         # 62 -> 60 costs 2
        self.assertEqual(self.values(), (20, 9, 40, 48))
        PulpService(self.conn).ignore_fumble(ALICE, guild_id=GUILD, channel_id=CH)
        self.assertEqual(self.values(), (20, 9, 40, 38))
        kinds = [e.kind for e in self.camps.history(KEEPER, self.camp.id, limit=50)]
        for kind in ("resource", "luck_spend", "pulp_ignore_fumble"):
            self.assertIn(kind, kinds)
        self.camps.leave(ALICE, self.camp.id)
        self.assertEqual(self.values(), (20, 9, 40, 38))
        self.inv.set_resources(ALICE, self.ada.id, hp=22)                  # in no campaign: the editor again
        self.assertEqual(self.values()[0], 22)


class OneCampaignTests(Base):
    def test_joining_a_second_campaign_is_refused(self):
        other = self.campaign(KEEPER2, "Orient", CH2)
        self.camps.invite(KEEPER2, other.id, ALICE)
        with self.assertRaises(InvalidState) as cm:
            self.camps.join(ALICE, other.id, self.ada.id)
        self.assertIn("Masks", str(cm.exception))
        self.camps.leave(ALICE, self.camp.id)
        self.assertEqual(self.camps.join(ALICE, other.id, self.ada.id), "active")


class CampaignInvestigatorsResourcesTests(Base):
    """Resource changes in inactive campaigns and after the maximum falls."""
    def test_a_campaign_that_is_not_active_writes_nothing(self):
        from cocbot.campaigns.quick_adjust import keeper_adjust
        self.conn.execute("UPDATE campaign_records SET status='archived' WHERE campaign_id=?", (self.camp.id,))
        self.conn.commit()
        other = self.campaign(KEEPER2, "Other", CH2)                     # Ada joins elsewhere since
        self.camps.invite(KEEPER2, other.id, ALICE)
        self.camps.join(ALICE, other.id, self.ada.id)
        with self.assertRaises(InvalidState):
            keeper_adjust(self.conn, KEEPER, self.camp.id, self.ada.id, {"hp": "-4"})
        with self.assertRaises(InvalidState):
            self.camps.adjust(KEEPER, self.camp.id, self.ada.id, {"hp": 20}, confirmed=True)
        self.assertEqual(self.values(), (24, 9, 45, 50))
        self.assertFalse([e for e in self.camps.history(KEEPER, self.camp.id, limit=50) if e.kind == "resource"])

    def test_revert_after_a_lowered_maximum_stores_the_maximum(self):
        self.camps.adjust(KEEPER, self.camp.id, self.ada.id, {"hp": 10}, confirmed=True)
        ev = next(e for e in self.camps.history(KEEPER, self.camp.id) if e.kind == "resource")
        self.inv.set_characteristics(ALICE, self.ada.id, {"CON": 35})     # HP maximum (35+65)/5 = 20
        back = self.camps.revert(KEEPER, self.camp.id, ev.id)
        self.assertEqual(self.values()[0], 20)
        self.assertEqual(back.new_value, "20")


class OutsideTheCampaignTests(Base):
    def test_a_participants_numbers_do_not_change_outside_its_campaign(self):
        rolls = RollService(self.conn)
        d100(62)
        roll = rolls.roll_check(plan_check(self.conn, ALICE, GUILD, LOUNGE, "STR"), ALICE,
                                guild_id=GUILD, channel_id=LOUNGE)               # a check is still allowed
        before = self.values()
        self.assertEqual(rolls.luck_status(ALICE, roll.id).reason, "un_luck_in_campaign")
        with self.assertRaises(InvalidState):
            rolls.spend_luck(ALICE, roll.id, "regular")
        with self.assertRaises(InvalidState) as cm:
            PulpService(self.conn).ignore_fumble(ALICE, guild_id=GUILD, channel_id=LOUNGE)
        self.assertIn("/adjust", str(cm.exception))
        with self.assertRaises(InvalidState):
            self.inv.set_resources(ALICE, self.ada.id, hp=3)                   # the HP·MP·SAN form
        with self.assertRaises(InvalidState):
            self.inv.set_characteristics(ALICE, self.ada.id, {"INT": 80, "POW": 45, "EDU": 75, "LUCK": 10})
        self.inv.set_characteristics(ALICE, self.ada.id, {"INT": 85, "LUCK": 50})   # Luck unchanged: allowed
        self.assertEqual(self.values(), before)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM pulp_events").fetchone()[0], 0)
        self.assertEqual(rolls.get(ALICE, roll.id).luck_spent, 0)


class ConcreteValueTests(unittest.TestCase):
    def test_raising_pow_on_a_finished_sheet_no_longer_raises_sanity(self):
        conn = fresh_db()
        try:
            inv = InvestigatorService(conn)
            ada = inv.create(ALICE, "Ada")
            inv.set_characteristics(ALICE, ada.id, FULL)
            ada = inv.finalize(ALICE, ada.id)
            self.assertEqual((ada.hp_current, ada.mp_current, ada.san_current, ada.luck), (12, 9, 45, 50))
            ada = inv.set_characteristics(ALICE, ada.id, {"POW": 80, "CON": 75})
            self.assertEqual((ada.san, ada.mp, ada.hp), (45, 9, 12))
            ada = inv.set_characteristics(ALICE, ada.id, {"CON": 25})          # a lower maximum still lowers HP
            self.assertEqual(ada.hp, 9)
        finally:
            conn.close()


class CopyTests(unittest.TestCase):
    """Copies of an investigator."""

    def setUp(self):
        self.conn = fresh_db()
        self.inv = InvestigatorService(self.conn)

    def tearDown(self):
        self.conn.close()

    def draft(self, name="Ada"):
        ada = self.inv.create(ALICE, name, ruleset="pulp")
        self.inv.set_characteristics(ALICE, ada.id, FULL)
        self.inv.set_skill(ALICE, ada.id, "spot_hidden", 60)
        from cocbot.db import repo_investigators as repo
        for key in ("keen_vision", "hardened"):
            repo.add_talent(self.conn, ada.id, key, "pulp")
        self.conn.commit()
        return ada

    def test_finish_keeps_one_archived_copy_as_created(self):
        ada = self.draft()
        done = self.inv.finalize(ALICE, ada.id)
        copy = self.inv.finish_copy
        self.assertTrue(done.talents)
        self.assertEqual((copy.name, copy.status, copy.status_before_archive), ("Ada (as created)", "archived", "ready"))
        self.assertEqual(copy.characteristics, done.characteristics)
        self.assertEqual(copy.skills, done.skills)
        self.assertEqual(copy.talents, done.talents)
        self.assertEqual((copy.hp, copy.mp, copy.san, copy.luck), (done.hp, done.mp, done.san, done.luck))
        self.assertNotIn(copy.id, [i.id for i in self.inv.list(ALICE)])           # not among the live ones
        self.inv.set_skill(ALICE, done.id, "spot_hidden", 75)
        self.inv.set_resources(ALICE, done.id, hp=3)
        again = self.inv.get(ALICE, copy.id)
        self.assertEqual((again.skills["spot_hidden"], again.hp), (60, done.hp))
        self.inv.finalize(ALICE, done.id)                                          # already finished: no second copy
        self.assertIsNone(self.inv.finish_copy)
        self.assertEqual(len([i for i in self.inv.list(ALICE, include_archived=True) if "as created" in i.name]), 1)

    def test_copy_command_makes_a_separate_live_investigator(self):
        ada = self.inv.finalize(ALICE, self.draft().id)
        self.inv.select(ALICE, ada.id, everywhere=True)
        twin = self.inv.copy(ALICE, ada.id)
        self.assertEqual((twin.name, twin.status), ("Ada (copy)", "ready"))
        self.assertEqual((twin.skills, twin.talents), (ada.skills, ada.talents))
        self.assertEqual(self.inv.active(ALICE).id, ada.id)                         # not made the active one
        self.inv.set_resources(ALICE, twin.id, hp=5)
        self.assertEqual(self.inv.get(ALICE, ada.id).hp, ada.hp)
        with self.assertRaises(Conflict):
            self.inv.copy(ALICE, ada.id, "ada")                                     # a live name
        with mock.patch("cocbot.characters.collection.MAX_LIVE_INVESTIGATORS", 2):
            with self.assertRaises(Conflict):
                self.inv.copy(ALICE, ada.id, "Ada three")


class JoinAtFinishTests(unittest.TestCase):
    def test_the_join_button_at_finish_joins_the_channels_campaign(self):
        from apps.discord_bot.posts.panels import Ctx
        import discord
        from apps.discord_bot.campaigns.join_views import finish_offer
        from engine.storage.connection import get_conn
        from apps.discord_bot.sheet.editor import render_panel
        from tests.fakes import fake_interaction, visible_reply
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "bot.sqlite3")
            conn = fresh_db(db)
            camps = CampaignService(conn)
            camp = camps.create(KEEPER, "Masks", channel_id=CH, guild_id=GUILD)
            camps.invite(KEEPER, camp.id, ALICE)
            inv = InvestigatorService(conn)
            ada = inv.create(ALICE, "Ada")
            inv.set_characteristics(ALICE, ada.id, FULL)
            conn.close()
            ctx = Ctx(db, int(ALICE), GUILD, "en", channel_id=CH)
            loop = asyncio.new_event_loop()
            try:
                async def finish():
                    panel = render_panel(ctx, ada.id)[1]
                    first = fake_interaction(int(ALICE))
                    from tests.fakes import editor_press
                    await panel.finish_button.callback(editor_press(first, panel.finish_button.callback, db, CH))
                    second = fake_interaction(int(ALICE))
                    yes = visible_reply(first)[2]["view"].children[0].callback
                    await yes(editor_press(second, yes, db, CH))
                    return second
                done = loop.run_until_complete(finish())
                self.assertIn("Ada (as created)", visible_reply(done)[2]["content"])
                view = visible_reply(done)[2]["view"]
                self.assertIn("**Join Masks**", visible_reply(done)[2]["content"])
                button, = [b for b in view.children if getattr(b, "style", None) == discord.ButtonStyle.success]
                self.assertEqual(button.label, "Join Masks")
                self.assertEqual([b.label for b in view.children if (getattr(b, "label", "") or "").startswith("Join ")],
                                 ["Join Masks"])
                # Simulate a capacity refusal between Finish and Join. The same offer must still work.
                full = on_private_button(fake_interaction(int(ALICE)), button)
                with mock.patch("apps.discord_bot.campaigns.join_views.join_action",
                                side_effect=InvalidState("Campaign full")):
                    loop.run_until_complete(button.callback(full))
                kind, args, fields = full.response.calls[0]
                self.assertEqual(kind, "send_message")
                self.assertTrue(fields["ephemeral"])
                self.assertIn("Campaign full", args[0] if args else fields["content"])
                press = fake_interaction(int(ALICE))
                loop.run_until_complete(button.callback(press))
                self.assertIn("joined", press.response.calls[0][2]["content"])
                # A second investigator can't take Ada's seat, but the campaign
                # they were made for is still a valid destination.
                with get_conn(db) as conn:
                    other = CampaignService(conn).create(KEEPER, "Other")
                    inv = InvestigatorService(conn)
                    second = inv.create(ALICE, "Opal", creation_campaign_id=other.id)
                    inv.set_characteristics(ALICE, second.id, FULL)
                    inv.finalize(ALICE, second.id)
                follow = fake_interaction(int(ALICE))
                async def redo():
                    panel = render_panel(ctx, second.id)[1]
                    return finish_offer(follow, second.id, panel, ctx=ctx), panel
                text, panel = loop.run_until_complete(redo())
                self.assertEqual([b.label for b in panel.children if getattr(b, "style", None)
                                  == discord.ButtonStyle.success], ["Join Other"])
                self.assertEqual([b.label for b in panel.children if (getattr(b, "label", "") or "").startswith("Join ")],
                                 ["Join Other"])
                self.assertIn("already play", text)
                self.assertNotIn(f"campaign:{camp.id}`", text)
                self.assertIn(f"campaign:{other.id}`", text)
            finally:
                loop.close()
            conn = sqlite3.connect(db)
            try:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM campaign_investigators WHERE campaign_id=? "
                                              "AND investigator_id=? AND status='active'", (camp.id, ada.id)).fetchone()[0], 1)
            finally:
                conn.close()



# --- membership says what happened; the panel posts ---------------------------------------------------

from tests import test_pulp_discord_play as play            # noqa: E402
from tests.fakes import HAVE_DISCORD, on_private_button, set_input  # noqa: E402

if HAVE_DISCORD:
    from engine.discord import replies


class _Channel:
    def __init__(self, fail=False):
        self.id = play.TABLE
        self.sent, self.fail = [], fail
        self.allowed_mentions = None

    async def send(self, text, *, allowed_mentions=None):
        if self.fail:
            raise RuntimeError("Missing Permissions")
        self.sent.append(text)
        self.allowed_mentions = allowed_mentions


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class CampaignInvestigatorsMembershipTests(unittest.TestCase):
    setUp, tearDown = play.PulpDiscordTests.setUp, play.PulpDiscordTests.tearDown

    @staticmethod
    async def _make(factory):
        return factory()

    def it(self, uid, channel, client_channel=None):
        from types import SimpleNamespace
        i = play.it(uid, channel)
        if client_channel is not None:
            i.client = SimpleNamespace(get_channel=lambda cid: client_channel if cid == play.TABLE else None)
        return i

    def test_a_non_participants_check_is_not_a_campaign_roll(self):
        self.campaign()
        kw = self.check(play.BOB, "STR", 0, 3, channel=play.TABLE)           # Bob plays in no campaign
        text = kw["embed"].description
        self.assertIn("ℹ️ **Bob** is not in **Masks**, so this is not a campaign roll. To play in it, use "
                      "`/campaign join`.", text)
        self.assertNotIn("Masks ·", kw["embed"].footer.text)
        self.assertNotIn("Luck spending on", kw["embed"].footer.text)
        kw = self.check(play.ALICE, "STR", 0, 3, channel=play.TABLE)         # the participant: a campaign roll
        self.assertIn("Masks ·", kw["embed"].footer.text)
        self.assertNotIn("is not in", kw["embed"].description)

    def test_join_notifies_keeper_when_the_private_receipt_fails_partway(self):
        from types import SimpleNamespace
        import discord

        cid = self.campaign(pulp=False)
        table = _Channel()
        i = self.it(play.BOB, play.TABLE, table)
        expired = discord.NotFound(SimpleNamespace(status=404, reason="expired"), "Unknown interaction")
        i.followup.send = mock.AsyncMock(side_effect=expired)
        with mock.patch.object(CampaignService, "join_warnings", return_value=["x" * 2001]), \
                self.assertLogs(replies.log, "ERROR"):
            self.arun(self.campaign_cog.join.callback(self.campaign_cog, i, "Bob"))
        with self.conn() as conn:
            self.assertEqual(CampaignService(conn).member(cid, play.BOB).status, "requested")
        failed, = i.followup.send.await_args_list
        self.assertTrue(failed.kwargs["ephemeral"])
        announcement, = table.sent
        self.assertIn(f"<@{play.KEEPER}>", announcement)

    def test_request_approve_leave_each_post_a_line(self):
        from engine.discord.campaign_requests import render_request
        from apps.discord_bot.posts.panels import Ctx
        from cocbot.campaigns.service import CampaignService
        cid = self.campaign(pulp=False)
        keeper, bob = f"<@{play.KEEPER}>", f"<@{play.BOB}>"

        def join_by_name(name):
            attempt = self.it(play.BOB, play.LOUNGE)
            self.arun(self.campaign_cog.join.callback(self.campaign_cog, attempt, "Bob", name))
            return attempt.response.calls[0][1][0]

        # A leading hash is part of a name here. It cannot file a request by number.
        self.assertIn("Keeper", join_by_name(f"#{cid}"))
        with self.conn() as c:
            self.assertIsNone(CampaignService(c).member(cid, play.BOB))
        # the request, in the campaign's channel: the line there names the Keeper
        table = _Channel()
        i = self.it(play.BOB, play.TABLE, table)
        self.arun(self.campaign_cog.app_command.get_command("join").callback(self.campaign_cog, i, "Bob"))
        self.assertTrue(i.response.calls[0][2]["ephemeral"])
        self.assertFalse(i.followup.calls)
        self.assertEqual(table.sent, [f"⏳ {bob} asks to join **Masks** with **Bob**. {keeper}: review it in "
                                      "`/keeper panel`."])
        # approved from the panel opened in another channel: posted in the campaign's channel, naming the player
        table = _Channel()
        ctx = Ctx(self.db, play.KEEPER, play.GUILD, channel_id=play.LOUNGE)
        _, view = self.arun(self._make(lambda: render_request(ctx, cid, str(play.BOB))))
        i = self.it(play.KEEPER, play.LOUNGE, table)
        self.arun(view._approve(i))
        self.assertEqual(table.sent, [f"✅ {bob}: **Bob** joined **Masks**; the request was approved."])
        self.assertEqual(table.allowed_mentions.to_dict(), {"parse": [], "users": [play.BOB]})
        self.assertEqual(i.followup.calls, [])
        # Bob leaves from elsewhere; the line cannot be posted: he has still left, and is told the Keeper was not
        i = self.it(play.BOB, play.LOUNGE)
        self.arun(self.campaign_cog.app_command.get_command("leave").callback(self.campaign_cog, i, None))
        press = self.it(play.BOB, play.LOUNGE, _Channel(fail=True))
        button = i.response.calls[0][2]["view"].confirm_button
        self.arun(button.callback(on_private_button(press, button)))
        self.assertIn("You left **Masks**", press.response.calls[0][2]["content"])
        ((args, kw),) = press.followup.calls
        self.assertTrue(args[0].startswith("⚠️ Done, but the bot could not post it"), args[0])
        self.assertTrue(kw.get("ephemeral"))
        with self.conn() as c:
            self.assertIsNone(CampaignService(c).seat(cid, play.BOB))
        # the same leave line, when it can be posted
        with self.conn() as c:
            svc = CampaignService(c)
            svc.invite(play.KEEPER, cid, play.BOB)
            literal = svc.create(play.KEEPER, "Masks (#7)")
            svc.invite(play.KEEPER, literal.id, play.BOB)
        for name in ("Unknown", "Masks (#7)"):
            choices = join_by_name(name)
            self.assertIn(f"Masks (#{cid})", choices)
            self.assertIn(f"Masks (#7) (#{literal.id})", choices)
        with self.conn() as c:
            for campaign in (cid, literal.id):
                self.assertEqual(CampaignService(c).member(campaign, play.BOB).status, "invited")
        # a number that is not the campaign's own never joins by the name alone
        for name in ("  mAsKs (#999)  ", f"Masks(#{literal.id})"):
            self.assertIn(f"Masks (#{cid})", join_by_name(name))
        with self.conn() as c:
            for campaign in (cid, literal.id):
                self.assertEqual(CampaignService(c).member(campaign, play.BOB).status, "invited")
        self.assertIn("joined", join_by_name(f"  mAsKs (#{cid})  "))
        i = self.it(play.BOB, play.TABLE)
        self.arun(self.campaign_cog.app_command.get_command("leave").callback(self.campaign_cog, i, None))
        table = _Channel()
        press = self.it(play.BOB, play.TABLE, table)
        button = i.response.calls[0][2]["view"].confirm_button
        self.arun(button.callback(on_private_button(press, button)))
        leave, = table.sent
        self.assertNotIn(keeper, leave)

    def test_the_panels_adjust_posts(self):
        from apps.discord_bot.keeper.keeper_views import render_detail
        from apps.discord_bot.posts.panels import Ctx
        from cocbot.campaigns.service import CampaignService
        cid = self.campaign()
        with self.conn() as c:
            CampaignService(c).adjust(play.KEEPER, cid, self.ada_id, {"hp": 20}, confirmed=True)
        _, detail = self.arun(self._make(lambda: render_detail(Ctx(self.db, play.KEEPER, play.GUILD), cid,
                                                               self.ada_id)))
        click = self.it(play.KEEPER, play.TABLE)
        self.arun(detail._adjust(click))
        modal = click.response.calls[0][1][0]
        for f in ("hp", "mp", "san", "luck"):
            set_input(modal.inputs[f], "+2" if f == "hp" else "")
        set_input(modal.reason, "First *aid*")
        submit = self.it(play.KEEPER, play.TABLE)
        self.arun(modal.on_submit(submit))
        self.assertIn("Saved", submit.response.calls[0][2]["content"])
        ((args, kw),) = submit.followup.calls
        self.assertEqual(args[0], f"<@{play.ALICE}>\n**Ada** · HP 20 → 22 of 24 (+2) — _First \\*aid\\*_ · by <@{play.KEEPER}>")
        self.assertEqual(kw["allowed_mentions"].to_dict(), {"parse": [], "users": [play.ALICE]})
        self.assertFalse(kw.get("ephemeral"))


    def test_history_revert_keeps_the_original_visibility(self):
        from tests.fakes import on_private_button
        from apps.discord_bot.keeper.history_posts import render_history
        from apps.discord_bot.posts.panels import Ctx
        from cocbot.campaigns.quick_adjust import keeper_adjust
        cid = self.campaign()

        def change_and_revert(quiet):
            with self.conn() as c:
                keeper_adjust(c, play.KEEPER, cid, self.ada_id, {"hp": "-2"}, quiet=quiet)
            _, view = self.arun(self._make(lambda: render_history(Ctx(self.db, play.KEEPER, play.GUILD, channel_id=play.TABLE), cid, None)))
            view.revert_select._values = [view.revert_select.options[0].value]
            click = self.it(play.KEEPER, play.TABLE)
            self.arun(view.revert_select.callback(click))
            press = self.it(play.KEEPER, play.TABLE)
            button = click.response.calls[0][2]["view"].confirm_button
            self.arun(button.callback(on_private_button(press, button)))
            self.assertIn("reverted", str(press.response.calls[0]))
            return [args[0] for args, kw in press.followup.calls if not kw.get("ephemeral")]

        self.assertEqual(change_and_revert(quiet=True), [])
        posted = change_and_revert(quiet=False)
        self.assertEqual(len(posted), 1)
        self.assertIn("**Ada** · HP 22 → 24", posted[0])
        self.assertTrue(posted[0].endswith(f"by <@{play.KEEPER}>"))


for _name in ("arun", "conn", "keeper_cmd", "campaign", "check"):
    setattr(CampaignInvestigatorsMembershipTests, _name, getattr(play.PulpDiscordTests, _name))


if __name__ == "__main__":
    unittest.main()
