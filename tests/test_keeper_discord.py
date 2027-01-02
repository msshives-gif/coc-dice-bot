"""Discord layer: /campaign, /keeper, Keeper Console views, campaign-aware /check and sheets.

Mocked interactions against a real temporary database (skipped without discord.py).
"""
import asyncio
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from tests.rules_screen import options, press as press_rule
from tests.fakes import HAVE_DISCORD, visible_reply, with_edits, FakeFollowup, FakeResponse, on_private_button, set_input
from engine import launch
from engine.discord.controls import bare, stamped
from engine.table import contracts

if HAVE_DISCORD:
    from engine.discord.bot import register_commands

KEEPER, ASSIST, ALICE, BOB, EVE = 300000000000000001, 300000000000000002, 111111111111111111, \
    222222222222222222, 666666666666666666
GUILD, TABLE, LOUNGE = 900000000000000001, 700000000000000001, 700000000000000099
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}


def it(user_id, channel_id=TABLE, guild_id=GUILD, name="User"):
    return with_edits(SimpleNamespace(user=SimpleNamespace(id=user_id, display_name=name), guild_id=guild_id,
                           channel_id=channel_id, response=FakeResponse(), followup=FakeFollowup(), locale=None))


def user(uid):
    return SimpleNamespace(id=uid, mention=f"<@{uid}>")


def different_order(tx, character, key, viewer, place):
    pages = ("sheet", "extra", "backstory") if place == "channel" else ("sheet", "backstory")
    return contracts.Page(key or "sheet", (), (), "", pages, tone="ready")


def redirect_to_list(tx, key, hint, viewer, place):
    return contracts.Screen("list", {})


def _ada(conn):
    from cocbot.characters.service import InvestigatorService
    svc = InvestigatorService(conn)
    ada = svc.create(ALICE, "Ada")
    svc.set_characteristics(ALICE, ada.id, FULL)
    ada_id = svc.finalize(ALICE, ada.id).id
    svc.select(ALICE, ada_id, GUILD)
    return ada_id


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class KeeperDiscordTests(unittest.TestCase):
    def setUp(self):
        from apps.discord_bot.campaigns.campaign_cog import CampaignCog
        from apps.discord_bot.keeper.keeper_cog import KeeperCog
        from apps.discord_bot.sheet.characters_cog import CharacterCog

        from tests.helpers import play_bot, prepared_db
        self.db, self.ada_id = self.enterContext(prepared_db(_ada, in_memory=True))
        self.loop = asyncio.new_event_loop()
        self.bot = play_bot(self.db)
        self.characters = CharacterCog(self.bot, self.db)
        self.campaign_cog = CampaignCog(self.bot, self.db)
        self.keeper_cog = KeeperCog(self.bot, self.db)
        for cog in (self.characters, self.campaign_cog, self.keeper_cog):
            self.arun(self.bot.add_cog(cog))
        register_commands(self.bot)

    def tearDown(self):
        try:
            self.loop.run_until_complete(self.bot.close())
        except Exception:
            pass
        self.loop.close()

    # --- helpers -------------------------------------------------------------------------
    def arun(self, coro):
        return self.loop.run_until_complete(coro)

    def call(self, cog, name, interaction, *args, **kwargs):
        cmd = cog.app_command.get_command(name)
        interaction.client = getattr(interaction, "client", self.bot)     # as Discord gives it
        self.arun(cmd.callback(cog, interaction, *args, **kwargs))
        return interaction.response.calls[0]

    def text_of(self, call):
        kind, args, kw = call
        return args[0] if args else kw.get("content") or ""

    def check(self, uid, text, channel=TABLE):
        interaction = it(uid, channel)
        self.arun(self.bot.tree.get_command("check").callback(interaction, text, 0))
        return interaction.response.calls[0]

    def setup_campaign(self):
        self.call(self.campaign_cog, "create", it(KEEPER), "Masks")
        self.call(self.keeper_cog, "invite", it(KEEPER), user(ALICE))
        kind, args, _ = self.call(self.campaign_cog, "join", it(ALICE), str(self.ada_id))
        self.assertIn("joined", args[0])
        with self.conn() as conn:
            return conn.execute("SELECT campaign_id FROM campaigns").fetchone()[0]

    def conn(self):
        from engine.storage.connection import get_conn
        return get_conn(self.db)

    def campaign_hp(self, cid):
        with self.conn() as conn:
            return conn.execute("SELECT hp_current FROM investigators WHERE investigator_id=?",
                                (self.ada_id,)).fetchone()[0]

    def panel(self, uid=KEEPER):
        kind, args, kw = self.call(self.keeper_cog, "panel", it(uid))
        return kw.get("embed"), kw.get("view"), kw

    # --- tests -------------------------------------------------------------------------------
    def test_create_invite_join_and_panel_roster(self):
        cid = self.setup_campaign()
        embed, view, kw = self.panel()
        self.assertTrue(kw["ephemeral"])
        self.assertIn("Masks", embed.title)
        self.assertIn("Ada", embed.description)
        self.assertIn("HP 12/12", embed.description)
        self.assertIsNotNone(cid)

    def test_waiting_range_checks_the_viewer_and_keeps_public_links(self):
        from apps.discord_bot.posts.questions import Decision, posted
        from cocbot.campaigns import questions, waiting
        from engine.storage.requests import request
        cid = self.setup_campaign()
        self.call(self.keeper_cog, "assistant", it(KEEPER), user(ASSIST), True)
        # Seven items, newest first. Exercise private delivery on the second page.
        offer = Decision(SimpleNamespace()).ask(self.db, "int", "either", user=ALICE, campaign=cid,
                                               investigator=self.ada_id, channel=TABLE)
        for message in range(101, 107):
            public = Decision(SimpleNamespace()).ask(self.db, "int", "either", user=ALICE, campaign=cid,
                                                    investigator=self.ada_id, channel=TABLE)
            posted(public, SimpleNamespace(id=message, flags=SimpleNamespace(ephemeral=False)))
        with self.conn() as db:
            self.assertFalse(waiting.keeper_waiting(db, cid, keeper=ALICE))
        # A private delivery must never claim the jump target, even for a normally public kind.

        def seventh(who):
            press = self.press_tab(who, self.panel(who)[1], "Show items 7–7")
            return press.response.calls[0][2]["embed"].description

        private = SimpleNamespace(id=999, flags=SimpleNamespace(ephemeral=True))
        posted(offer, private)  # A private delivery outside a request has no known recipient.
        unknown = seventh(KEEPER)
        self.assertIn("Check privately with the person asked.", unknown)
        self.assertNotIn("https:", unknown)
        with request(KEEPER, TABLE, "en"):
            posted(offer, private)
        self.assertIn("Review the prompt shown privately to you.", seventh(KEEPER))
        self.assertIn("Check privately with the person asked.", seventh(ASSIST))
        with self.conn() as db:
            self.assertIsNone(questions.get(db, offer.question_id)["message_id"])
        posted(offer, SimpleNamespace(id=107, flags=SimpleNamespace(ephemeral=False)))
        card, view, _ = self.panel(ASSIST)
        prefix = f"https://discord.com/channels/{GUILD}/{TABLE}/"
        self.assertIn(prefix + "106", card.description)
        self.assertNotIn(prefix + "107", card.description)
        last = self.press_tab(ASSIST, view, "Show items 7–7")
        text = last.response.calls[0][2]["embed"].description
        self.assertIn(prefix + "107", text)
        self.assertNotIn(prefix + "101", text)
        self.call(self.keeper_cog, "assistant", it(KEEPER), user(ASSIST), False)
        denied = self.press_tab(ASSIST, view, "Show items 7–7").response.calls[0]
        self.assertTrue(denied[2]["ephemeral"])
        self.assertNotIn("embed", denied[2])
        self.assertIn("Only active members of this campaign", self.text_of(denied))
        # Moving the pointer without a new receipt cannot transfer proof of publicity.
        from cocbot.db import question_records
        from engine.storage.one_tx import one_tx
        with self.conn() as db, one_tx(db) as tx:
            question_records.move(tx, offer.question_id, 108)
        self.assertNotIn("https:", seventh(KEEPER))

    def test_waiting_old_message_id_alone_cannot_identify_a_public_post(self):
        from cocbot.campaigns import questions
        from engine.storage.one_tx import one_tx
        cid = self.setup_campaign()
        with self.conn() as db, one_tx(db) as tx:
            questions.ask(tx, "int", {"data": {}, "prompt": "secret"}, "either", user=ALICE,
                          campaign=cid, investigator=self.ada_id, channel=TABLE, message=10004)
        text = self.panel()[0].description
        self.assertIn("roll INT", text)
        self.assertIn(f"<#{TABLE}>", text)
        for forbidden in ("https:", "secret", "privately"):
            self.assertNotIn(forbidden, text)

    def test_waiting_bad_group_cannot_hide_one_or_all_entries(self):
        from apps.discord_bot.keeper import roster_views
        from engine.table.console_text import Waiting
        self.setup_campaign()
        good = Waiting("int", "wl_int", name="Ada")
        for rows in ([replace(good, player_roll=None)], [good, replace(good, player_roll="yes")]):
            with self.subTest(rows=rows), patch.object(roster_views, "waiting_feed", return_value=rows):
                text = self.panel()[0].description
                self.assertIn("The waiting list is unavailable.", text)
                self.assertNotIn("roll INT", text)
                self.assertIn("Ada", text)

    def test_waiting_empty_missing_label_and_failed_feed_are_distinct(self):
        from apps.discord_bot.keeper import roster_views
        from cocbot.campaigns import questions
        from engine.storage.one_tx import one_tx
        cid = self.setup_campaign()
        self.assertNotIn("waiting list", self.panel()[0].description)
        with self.conn() as db, one_tx(db) as tx:
            questions.ask(tx, "unknown.kind", {"data": {"text": "secret"}}, "keeper",
                          campaign=cid, investigator=self.ada_id, channel=TABLE, message=301)
        card = self.panel()[0].description
        self.assertIn("Pending decision", card)
        self.assertIn(f"<#{TABLE}>", card)
        self.assertNotIn("secret", card)
        self.assertNotIn("https:", card)
        with patch.object(roster_views, "waiting_feed", side_effect=RuntimeError("secret")):
            failed = self.panel()[0].description
        self.assertIn("The waiting list is unavailable.", failed)
        self.assertIn("Ada", failed)
        self.assertNotIn("secret", failed)

    def test_non_keepers_cannot_open_the_console(self):
        self.setup_campaign()
        for uid in (ALICE, EVE):
            kind, args, kw = self.call(self.keeper_cog, "panel", it(uid))
            self.assertTrue(kw.get("ephemeral"))
            self.assertNotIn("embed", kw)
            self.assertIn("⚠️", args[0])

    def test_adjust_decrease_needs_confirmation(self):
        from apps.discord_bot.keeper.keeper_views import AdjustModal, DetailView
        from apps.discord_bot.posts.panels import ConfirmView
        cid = self.setup_campaign()
        _, roster, _ = self.panel()
        roster.pick._values = [str(self.ada_id)]
        click = it(KEEPER)
        self.arun(roster.pick.callback(click))
        detail = click.response.calls[0][2]["view"]
        self.assertIsInstance(detail, DetailView)

        click = it(KEEPER)
        self.arun(detail._adjust(click))
        modal = click.response.calls[0][1][0]
        self.assertIsInstance(modal, AdjustModal)
        for f, v in (("hp", "-5"), ("mp", ""), ("san", ""), ("luck", "")):
            set_input(modal.inputs[f], v)
        set_input(modal.reason, "Ghoul bite")
        submit = it(KEEPER)
        self.arun(modal.on_submit(submit))
        kind, _, kw = submit.response.calls[0]
        self.assertIsInstance(kw["view"], ConfirmView)
        self.assertIn("12 → 7", kw["embed"].description)
        self.assertEqual(self.campaign_hp(cid), 12)                       # nothing saved before Confirm

        confirm = it(KEEPER)
        self.arun(kw["view"].confirm_button.callback(confirm))
        self.assertEqual(self.campaign_hp(cid), 7)
        self.assertIn("Saved", confirm.response.calls[0][2]["content"])

    def test_cancel_changes_nothing(self):
        from apps.discord_bot.keeper.keeper_views import AdjustModal, render_detail
        from apps.discord_bot.posts.panels import Ctx
        cid = self.setup_campaign()
        _, detail = self.build(lambda: render_detail(Ctx(self.db, KEEPER, GUILD), cid, self.ada_id))
        click = it(KEEPER)
        self.arun(detail._adjust(click))
        modal: AdjustModal = click.response.calls[0][1][0]
        for f, v in (("hp", "0"), ("mp", ""), ("san", ""), ("luck", "")):
            set_input(modal.inputs[f], v)
        set_input(modal.reason, "")
        submit = it(KEEPER)
        self.arun(modal.on_submit(submit))
        view = submit.response.calls[0][2]["view"]
        self.assertIn("reaches 0", submit.response.calls[0][2]["embed"].description)
        cancel = it(KEEPER)
        self.arun(view.cancel_button.callback(cancel))
        self.assertEqual(self.campaign_hp(cid), 12)

    def build(self, factory):
        async def _make():
            return factory()
        return self.arun(_make())

    def test_other_users_cannot_press_a_keeper_panel(self):
        self.setup_campaign()
        _, roster, _ = self.panel()
        intruder = it(EVE)
        self.assertFalse(self.arun(roster.interaction_check(intruder)))

    def test_revoked_assistant_is_refused_on_the_next_click(self):
        from apps.discord_bot.keeper.keeper_views import render_detail
        from apps.discord_bot.posts.panels import Ctx
        cid = self.setup_campaign()
        self.call(self.keeper_cog, "assistant", it(KEEPER), user(ASSIST), True)
        _, detail = self.build(lambda: render_detail(Ctx(self.db, ASSIST, GUILD), cid, self.ada_id))
        self.call(self.keeper_cog, "assistant", it(KEEPER), user(ASSIST), False)
        click = it(ASSIST)
        self.arun(detail._adjust(click))
        kind, args, kw = click.response.calls[0]
        self.assertEqual(kind, "send_message")
        self.assertTrue(kw["ephemeral"])
        self.assertIn("⚠️", args[0])

    def test_a_stored_private_rule_makes_checks_public_and_unlogged(self):
        """A rules version saying private (stored before; the Rules screen no longer offers it) is read as
        public: the participant's check is posted in the channel and no "private roll" line is written."""
        from cocbot.campaigns.service import CampaignService
        from cocbot.campaigns.rules import CampaignRules
        from tests.helpers import store_rules
        cid = self.setup_campaign()
        _, args, _ = options(self, it(KEEPER), critical_max=5)
        self.assertIn("v2", args[0])
        with self.conn() as conn:
            self.assertEqual(store_rules(conn, cid, KEEPER, roll_visibility="private"), 3)
        _, _, kw = self.check(ALICE, "spot hidden")
        self.assertNotIn("ephemeral", kw)
        self.assertIn("critical 01-05", kw["embed"].footer.text)
        with self.conn() as conn:
            svc = CampaignService(conn)
            self.assertEqual(svc.rules(KEEPER, cid)[1], CampaignRules(critical_max=5, roll_visibility="private"))
            self.assertNotIn("roll", [e.kind for e in svc.history(KEEPER, cid)])
            self.assertEqual([r[0] for r in conn.execute("SELECT visibility FROM rolls")], ["public"])

    def test_players_cannot_change_rules(self):
        cid = self.setup_campaign()
        draft = options(self, it(KEEPER), critical_max=5, creation_log=False, save=False)
        refused = press_rule(self, it(ALICE), draft, "Save")
        self.assertIn("⚠", self.text_of(refused))
        options(self, it(KEEPER), critical_max=3)
        refreshed = press_rule(self, it(KEEPER), draft, "Save")
        self.assertIn("You changed critical range on another copy.", self.text_of(refreshed))
        self.assertIn("Your unsaved 5 was replaced by 3.", self.text_of(refreshed))
        self.assertIn("critical range: 3", self.text_of(refreshed))
        self.assertIn("creation log: Off", self.text_of(refreshed))
        from cocbot.campaigns.service import CampaignService
        with self.conn() as conn:
            self.assertTrue(CampaignService(conn).channel_rules(cid)[1].creation_log)
        press_rule(self, it(KEEPER), refreshed, "Save")
        with self.conn() as conn:
            version, rules = CampaignService(conn).channel_rules(cid)
            self.assertEqual((version, rules.critical_max, rules.creation_log), (3, 3, False))

    def test_numbers_opens_on_the_first_press_after_another_copy_saves(self):
        from engine.discord import campaign_rules
        from engine.discord.campaign_screen import Context

        cid = self.setup_campaign()
        ctx = Context(self.db, KEEPER, GUILD, "zh", TABLE)
        copies = []
        for accepted in (False, True):
            open_it = it(KEEPER)
            open_it.client = self.bot
            self.arun(campaign_rules.show(open_it, ctx, cid))
            page = visible_reply(open_it)
            box = press_rule(self, it(KEEPER), page, "数值…")[1][0]
            set_input(box.raw, "大成功范围: 5" + ("" if accepted else "\n?"))
            submit = it(KEEPER)
            submit.client = self.bot
            self.arun(box.on_submit(submit))
            copies.append(visible_reply(submit) if accepted else page)

        options(self, it(KEEPER), critical_max=3)
        for page, value, notice in zip(copies, (5, 3), ("你填的 5 仍在「数值…」里", "未保存的 5 已被 3 替换")):
            press = it(KEEPER)
            kind, args, _ = press_rule(self, press, page, "数值…")
            self.assertEqual(kind, "send_modal")
            self.assertIn(f"大成功范围: {value}", args[0].raw.default)
            self.assertIn(notice, press.edited[0]["content"])
            self.assertIs(press.edited[0]["view"], args[0].page)

    def test_history_revert_with_confirmation(self):
        from engine.discord import decisions, history
        from cocbot.campaigns.service import CampaignService
        cid = self.setup_campaign()
        with self.conn() as conn:
            CampaignService(conn).adjust(KEEPER, cid, self.ada_id, {"hp": 3}, confirmed=True)
        # A recovered offset beyond the remaining entries reopens the first range.
        place = history.Place(KEEPER, TABLE, cid, self.ada_id, 99)
        card, view = self.build(lambda: history.panel(self.db, place, "en"))
        self.assertIn("HP 12 → 3", card.description)
        for values in ([], ["0"]):
            view.revert_select._values = values
            click = it(KEEPER)
            self.arun(view.revert_select.callback(click))
            self.assertTrue(click.response.calls[0][2]["ephemeral"])
            self.assertIsNone(click.response.calls[0][2].get("view"))
        resource_event = next(o.value for o in view.revert_select.options if "12 → 3" in o.label)
        view.revert_select._values = [resource_event]
        # The deadline applies before the next startup sweep.
        pick = it(KEEPER)
        self.arun(view.revert_select.callback(pick))
        button = pick.response.calls[0][2]["view"].confirm_button
        with self.conn() as conn:
            conn.execute("UPDATE question_records SET asked_at='2001-01-01T00:00:00.000Z' WHERE kind='console'")
            conn.commit()
        late = on_private_button(it(KEEPER), button)
        self.arun(button.callback(late))
        self.assertIn("expired", self.text_of(late.response.calls[0]))
        self.assertEqual(self.campaign_hp(cid), 3)

        click = it(KEEPER)
        self.arun(view.revert_select.callback(click))
        confirm_view = click.response.calls[0][2]["view"]
        self.assertEqual(self.campaign_hp(cid), 3)
        # A second copy wins. A recovered Confirm must name that reversal and leave the later change alone.
        other = it(KEEPER)
        self.arun(view.revert_select.callback(other))
        button = other.response.calls[0][2]["view"].confirm_button
        self.arun(button.callback(on_private_button(it(KEEPER), button)))
        self.assertEqual(self.campaign_hp(cid), 12)
        stale = self.history_pick(view, resource_event)
        self.assertIn("Check the new details", self.text_of(stale))
        self.assertIn("reverted", stale[2]["embed"].description)
        self.assertTrue(stale[2]["ephemeral"])
        button = confirm_view.confirm_button
        confirm = on_private_button(it(KEEPER), button)
        confirm.client = self.bot
        self.arun(decisions.restore(confirm, bare(button.custom_id)))
        self.assertIn("already", self.text_of(confirm.response.calls[0]))
        self.assertTrue(confirm.response.calls[0][2]["ephemeral"])
        self.assertEqual(self.campaign_hp(cid), 12)
        with self.conn() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM event_reversals WHERE event_id=?",
                                          (resource_event,)).fetchone()[0], 1)

    def history_page(self, cid, start=0):
        from engine.discord import history
        place = history.Place(KEEPER, TABLE, cid, self.ada_id, start)
        return self.build(lambda: history.panel(self.db, place, "en")[1])

    def history_pick(self, view, value=None):
        view.revert_select._values = [value or view.revert_select.options[0].value]
        pick = it(KEEPER)
        self.arun(view.revert_select.callback(pick))
        return pick.response.calls[0]

    def history_press(self, button, number=881):
        click = on_private_button(it(KEEPER), button)
        click.id, click.client = number, self.bot

        return click

    def test_shifted_pick(self):
        from cocbot.campaigns.service import CampaignService
        cid = self.setup_campaign()
        with self.conn() as db:
            for value in range(20, 40):
                CampaignService(db).adjust(KEEPER, cid, self.ada_id, {"luck": value}, confirmed=True)
        page = self.history_page(cid)
        last = page.revert_select.options[-1].value
        with self.conn() as db:
            CampaignService(db).adjust(KEEPER, cid, self.ada_id, {"hp": 5}, confirmed=True)
        picked = self.history_pick(page, last)[2]
        self.assertIn("#" + last, picked["embed"].description)

    def test_archived_history(self):
        from cocbot.campaigns import lifecycle
        cid = self.setup_campaign()
        confirm = self.history_hp(cid)
        page = self.history_page(cid)
        with self.conn() as db:
            lifecycle.end(db, KEEPER, cid)
        for button in (confirm, confirm.view.cancel_button):
            press = self.history_press(button)
            self.arun(button.callback(press))
            self.assertIn("ended", self.text_of(press.response.calls[0]))
        self.assertFalse(hasattr(self.history_page(cid), "revert_select"))
        self.assertIn("ended", self.text_of(self.history_pick(page)))
        with self.conn() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM questions WHERE kind='console'").fetchone()[0], 1)

    def test_deep_history_acknowledged_before_reconstruction(self):
        from engine.discord import history
        from cocbot.campaigns.service import CampaignService
        cid = self.setup_campaign()
        with self.conn() as db:
            for value in range(1, 48):
                CampaignService(db).adjust(KEEPER, cid, self.ada_id, {"luck": value}, confirmed=True)
        view = self.history_page(cid, 30)
        for item in (view.newer_button, view.older_button, view.children[1], view.revert_select):
            click = it(KEEPER)
            click.client = self.bot
            click.data = dict(component_type=3 if item is view.revert_select else 2,
                              values=[view.revert_select.options[0].value])
            self.arun(history.restore(click, bare(item.custom_id)))
            self.assertEqual(click.response.calls[0][0], "defer")
            self.assertIsNotNone(click.followup.calls[-1][1]["view"])

    def test_history_menu_has_a_new_id_on_every_draw(self):
        """A client keeps a menu's pick while its id is unchanged and sends nothing when that row is picked again, so
        each draw gives the row menu a new id, within the id limit even at its largest. A press on it, and on the
        hexadecimal `p` id panels drew before it, asks about the row."""
        from engine.discord import history
        from engine.storage.generation import BARE_LIMIT
        cid = self.setup_campaign()
        with self.conn() as db:
            from cocbot.campaigns.service import CampaignService
            CampaignService(db).adjust(KEEPER, cid, self.ada_id, {"hp": 9}, confirmed=True)
        first, second = (self.history_page(cid) for _ in range(2))
        drawn = [bare(view.revert_select.custom_id) for view in (first, second)]
        self.assertNotEqual(*drawn)
        largest = history.Place(*[2**63 - 1] * 5)
        self.assertLessEqual(len(largest.menu()), BARE_LIMIT)
        with self.assertRaises(ValueError):         # a negative number refused, not an endless loop
            history.Place(KEEPER, TABLE, cid, None, -1).menu()
        value = first.revert_select.options[0].value
        for custom in (drawn[0], first.place.address("p")):
            click = it(KEEPER)
            click.client = self.bot
            click.data = dict(component_type=3, values=[value])
            self.arun(history.restore(click, custom))
            self.assertIn("#" + value, click.response.calls[0][2]["embed"].description, custom)

    def first_aid(self, quiet=False):
        from cocbot.campaigns.quick_adjust import keeper_adjust
        from cocbot.pulp.states_std import healing
        cid = self.setup_campaign()
        with self.conn() as db:
            for _ in range(2):
                keeper_adjust(db, KEEPER, cid, self.ada_id, {"hp": "-6"})
            with healing("first_aid"):
                keeper_adjust(db, KEEPER, cid, self.ada_id, {"hp": "+1"}, quiet=quiet)
        page = self.history_page(cid)
        removal = next(o for o in page.revert_select.options if "removed condition Dying" in o.label)
        return cid, page, removal

    def test_warned_removal_after_upgrade(self):
        from cocbot.campaigns.quick_adjust import keeper_adjust
        from cocbot.campaigns.service import CampaignService
        cid, page, removal = self.first_aid()
        picked = self.history_pick(page, removal.value)[2]
        self.assertIn("1 back to 0", picked["embed"].description)
        button = picked["view"].confirm_button
        with self.conn() as db:
            # A decision drawn by the earlier release kept the warning in the prompt alone.
            db.execute("UPDATE question_records SET snapshot=json_remove(snapshot,'$.data.hp_event') "
                       "WHERE kind='console'")
            db.commit()
            keeper_adjust(db, KEEPER, cid, self.ada_id, {"hp": "-1"})
            mark = db.execute("SELECT max(condition_id) FROM campaign_conditions WHERE state_key='dying'").fetchone()[0]
            CampaignService(db).remove_condition(KEEPER, cid, mark)
        click = self.history_press(button)
        self.arun(button.callback(click))
        self.assertIn("Pick the entry again", self.text_of(click.response.calls[0]))
        with self.conn() as db:
            self.assertFalse(db.execute("SELECT 1 FROM event_reversals WHERE event_id=?", (removal.value,)).fetchone())

        with patch("engine.discord.replies.language", return_value="both"):
            fresh = self.history_pick(self.history_page(cid), removal.value)[2]["view"].confirm_button
            press = self.history_press(fresh, 882)
            self.arun(fresh.callback(press))
            self.assertIn("Change reverted", self.text_of(press.response.calls[0]))

    def interrupt_history(self, button):
        from engine.discord import announcer, decisions
        kinds = decisions.kinds()
        press = self.history_press(button)
        # Simulate process loss after commit, before the redraw and the handler's ordinary final drain.
        with patch.dict(kinds, console=replace(kinds["console"], complete=AsyncMock())):
            self.arun(announcer.run(press, button.callback, press, announce=False))

    def assert_history_refresh_only_redraws(self, page):
        refresh = next(item for item in page.children if getattr(item, "label", "") == "Refresh")
        press = self.history_press(refresh, 884)
        self.arun(refresh.callback(press))
        (kind, _, edit), = press.response.calls
        self.assertEqual(kind, "edit_message")
        self.assertIsNotNone(edit["embed"])
        self.assertFalse(press.followup.calls)

    def test_posted_reversal_only_reminds_on_repeat_confirm(self):
        cid = self.setup_campaign()
        button = self.history_hp(cid)
        first = self.history_press(button)
        self.arun(button.callback(first))
        (args, kw), = first.followup.calls
        self.assertFalse(kw["ephemeral"])
        self.assertIn("Reverted #", args[0])
        self.assertIn(f"<@{KEEPER}>", args[0])
        self.assert_history_refresh_only_redraws(self.history_page(cid))

        repeat = self.history_press(button, 885)
        self.arun(button.callback(repeat))
        call, = repeat.response.calls
        self.assertTrue(call[2]["ephemeral"])
        self.assertIsNone(call[2].get("view"))
        self.assertEqual(self.text_of(call), "This was already saved.\n" + args[0].removeprefix(f"<@{ALICE}>\n"))
        self.assertFalse(repeat.followup.calls)

    def test_interrupted_history_reports_open_question_without_reposting(self):
        from engine.discord import announcer
        from cocbot.campaigns.quick_adjust import keeper_adjust
        from cocbot.pulp.states_std import healing
        cid, page, removal = self.first_aid()
        button = self.history_pick(page, removal.value)[2]["view"].confirm_button
        self.interrupt_history(button)
        with self.conn() as db:
            self.assertEqual({r[0] for r in db.execute(
                "SELECT delivery FROM sheet_outbox WHERE interaction_id='881'")}, {"private"})
            key, = db.execute("SELECT question_id FROM questions WHERE kind='con.standard' AND status='open'").fetchone()
        for index, item in enumerate((button.view.cancel_button, button)):
            press = self.history_press(item, 882 + index)
            self.arun(item.callback(press))
            call, = press.response.calls
            self.assertTrue(call[2]["ephemeral"])
            self.assertIsNone(call[2].get("view"))
            self.assertFalse(press.followup.calls)
        text = self.text_of(call)
        for word in ("This was already saved.", f"Reverted #{removal.value}", f"<@{KEEPER}>", "HP 1 → 0",
                     "It may not have been posted to the table.", f"Question #{key}", "dying", "/check CON"):
            self.assertIn(word, text)
        self.assertNotIn("below", text)
        self.assert_history_refresh_only_redraws(page)

        channel = SimpleNamespace(send=AsyncMock())
        for _ in range(2):
            self.arun(announcer.sweep(self.db, bot=SimpleNamespace(get_channel=lambda _: channel)))
        channel.send.assert_not_awaited()
        with self.conn() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM event_reversals WHERE event_id=?",
                                        (removal.value,)).fetchone()[0], 1)
            with healing("first_aid"):
                keeper_adjust(db, KEEPER, cid, self.ada_id, {"hp": "+1"})
        press = self.history_press(button, 885)
        self.arun(button.callback(press))
        self.assertNotIn("/check CON", self.text_of(press.response.calls[0]))

    def test_refused_reversal_gives_the_player_route_without_a_view(self):
        _, page, removal = self.first_aid()
        button = self.history_pick(page, removal.value)[2]["view"].confirm_button
        press = self.history_press(button)
        send = press.followup.send

        async def refuse_public(*args, **kw):
            if not kw.get("ephemeral"):
                raise discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Post refused")
            return await send(*args, **kw)

        press.followup.send = refuse_public
        self.arun(button.callback(press))
        (args, kw), = press.followup.calls
        self.assertTrue(kw["ephemeral"])
        self.assertIsNone(kw.get("view"))
        self.assertIn("/check CON", args[0])
        self.assertIn(f"<@{ALICE}>", args[0])
        self.assertNotIn("below", args[0])

    def test_interrupted_quiet_history_stays_private(self):
        cid, page, _ = self.first_aid(quiet=True)
        hp = next(o for o in page.revert_select.options if "HP 0" in o.label)
        button = self.history_pick(page, hp.value)[2]["view"].confirm_button
        self.interrupt_history(button)
        press = self.history_press(button, 882)
        self.arun(button.callback(press))
        call, = press.response.calls
        self.assertTrue(call[2]["ephemeral"])
        self.assertIn("saved privately", self.text_of(call))
        self.assertIn("/check CON", self.text_of(call))
        self.assertFalse(press.followup.calls)
        self.assertEqual(self.campaign_hp(cid), 0)

    def test_revert_without_sheet_receipt_is_signed(self):
        from cocbot.campaigns import hits
        from cocbot.campaigns.service import CampaignService
        from engine.storage.one_tx import one_tx
        cid = self.setup_campaign()
        with self.conn() as db, one_tx(db) as tx:
            svc = CampaignService(tx)
            hits.apply(svc, cid, svc.roster(KEEPER, cid)[0].investigator, KEEPER, "attack", 2, expected={}, armour=5)
        button = self.history_pick(self.history_page(cid))[2]["view"].confirm_button
        press = self.history_press(button)
        with patch("engine.discord.replies.language", return_value="both"):
            self.arun(button.callback(press))
        (args, kw), = press.followup.calls
        self.assertFalse(kw["ephemeral"])
        self.assertEqual(args[0].count(f"<@{KEEPER}>"), 1)
        self.assertEqual(args[0].count("Reverted #"), 1)
        self.assertEqual(args[0].count("已撤销 #"), 1)
        self.assertEqual(kw["allowed_mentions"].to_dict(), {"parse": []})

    def history_hp(self, cid):
        from cocbot.campaigns.service import CampaignService
        with self.conn() as db:
            CampaignService(db).adjust(KEEPER, cid, self.ada_id, {"hp": 9}, confirmed=True)
        return self.history_pick(self.history_page(cid))[2]["view"].confirm_button

    def test_interrupted_history_never_sweeps_to_another_campaign(self):
        from cocbot.campaigns.service import CampaignService
        from engine.discord import announcer
        cid = self.setup_campaign()
        self.interrupt_history(self.history_hp(cid))
        with self.conn() as db:
            svc = CampaignService(db)
            svc.unlink_channel(KEEPER, cid, TABLE)
            svc.create(KEEPER, "Other", TABLE, GUILD)
        channel = SimpleNamespace(send=AsyncMock())
        self.arun(announcer.sweep(self.db, bot=SimpleNamespace(get_channel=lambda _: channel)))
        channel.send.assert_not_awaited()

    def test_revert_rechecks_link_after_private_redraw(self):
        from cocbot.campaigns.service import CampaignService
        cid = self.setup_campaign()
        button = self.history_hp(cid)
        press = self.history_press(button)
        edit = press.response.edit_message

        async def relink(**kw):
            with self.conn() as db:
                svc = CampaignService(db)
                svc.unlink_channel(KEEPER, cid, TABLE)
                svc.create(KEEPER, "Other", TABLE, GUILD)
            return await edit(**kw)

        press.response.edit_message = relink
        self.arun(button.callback(press))
        self.assertEqual(self.campaign_hp(cid), 12)
        self.assertTrue(press.followup.calls)
        self.assertTrue(all(kw["ephemeral"] for _, kw in press.followup.calls))
        with self.conn() as db:
            self.assertFalse(db.execute("SELECT 1 FROM sheet_outbox WHERE delivery='pending'").fetchone())

    def test_history_pages_reach_and_revert_every_line(self):
        """History showed the newest 15 lines only, so an older line could be neither seen nor reverted."""
        from apps.discord_bot.keeper.history_posts import render_history
        from apps.discord_bot.posts.panels import Ctx
        from cocbot.campaigns.service import CampaignService
        cid = self.setup_campaign()
        with self.conn() as conn:
            svc = CampaignService(conn)
            svc.add_condition(KEEPER, cid, self.ada_id, "Shaken")
            for luck in range(20, 40):
                svc.adjust(KEEPER, cid, self.ada_id, {"luck": luck}, confirmed=True)
        for who in (self.ada_id, None):                 # the investigator's History and the campaign's
            embed, view = self.build(lambda: render_history(Ctx(self.db, KEEPER, GUILD, channel_id=TABLE), cid, who))
            self.assertNotIn("Shaken", embed.description)
            self.assertTrue(view.newer_button.disabled)
            click = it(KEEPER)
            self.arun(view.older_button.callback(click))
            embed, view = click.response.calls[0][2]["embed"], click.response.calls[0][2]["view"]
            self.assertIn("Shaken", embed.description)
            self.assertIn("lines 16–", embed.description)
            self.assertTrue(view.older_button.disabled)
        view.revert_select._values = [next(o.value for o in view.revert_select.options if "Shaken" in o.label)]
        click = it(KEEPER)
        self.arun(view.revert_select.callback(click))
        confirm = it(KEEPER)
        button = click.response.calls[0][2]["view"].confirm_button
        self.arun(button.callback(on_private_button(confirm, button)))
        self.assertIn("lines 16–", confirm.response.calls[0][2]["embed"].description)
        with self.conn() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM campaign_conditions WHERE removed_at IS NULL"
                                          ).fetchone()[0], 0)

    def test_history_pages_skip_no_line_with_long_reasons(self):
        """A page cut by the message's length while Older stepped by 15 skipped lines."""
        from apps.discord_bot.keeper.history_posts import render_history
        from apps.discord_bot.posts.panels import Ctx
        from cocbot.campaigns.service import CampaignService
        cid = self.setup_campaign()
        with self.conn() as conn:
            for luck in range(20, 36):
                CampaignService(conn).adjust(KEEPER, cid, self.ada_id, {"luck": luck}, reason="r" * 199, confirmed=True)
        embed, view = self.build(lambda: render_history(Ctx(self.db, KEEPER, GUILD, channel_id=TABLE), cid, self.ada_id))
        seen = []
        while True:
            ids = [int(line.split(" · ")[0][1:]) for line in embed.description.split("\n") if line.startswith("#")]
            self.assertIn(f"lines {len(seen) + 1}–{len(seen) + len(ids)}", embed.description)
            seen += ids
            if view.older_button.disabled:
                break
            click = it(KEEPER)
            self.arun(view.older_button.callback(click))
            embed, view = click.response.calls[0][2]["embed"], click.response.calls[0][2]["view"]
        self.assertEqual(seen, sorted(set(seen), reverse=True))
        with self.conn() as conn:
            self.assertEqual(seen, [e.id for e in CampaignService(conn).history(KEEPER, cid, self.ada_id, limit=99)])

    def test_conditions_add_and_remove(self):
        from apps.discord_bot.keeper.keeper_views import ConditionModal, render_detail
        from apps.discord_bot.posts.panels import Ctx
        cid = self.setup_campaign()
        ctx = Ctx(self.db, KEEPER, GUILD)
        _, detail = self.build(lambda: render_detail(ctx, cid, self.ada_id))
        click = it(KEEPER)
        self.arun(detail._add_condition(click))
        modal: ConditionModal = click.response.calls[0][1][0]
        set_input(modal.label_input, "Shaken")
        set_input(modal.reason, "")
        submit = it(KEEPER)
        self.arun(modal.on_submit(submit))
        detail = submit.response.calls[0][2]["view"]
        self.assertIn("Shaken", submit.response.calls[0][2]["embed"].fields[1].value)
        detail.remove_select._values = [detail.remove_select.options[0].value]
        click = it(KEEPER)
        self.arun(detail.remove_select.callback(click))
        confirm = it(KEEPER)
        self.arun(click.response.calls[0][2]["view"].confirm_button.callback(confirm))
        self.assertIn("none", confirm.response.calls[0][2]["embed"].fields[1].value)

    def test_join_note_audiences(self):
        from cocbot.campaigns.service import CampaignService
        from engine.text.i18n import Msg
        zero = Msg("sw_p_join_san_zero", name="Ada", label="Permanent")
        blaze = Msg("fx18z_blaze")
        hp = Msg("cs_k_join_low_hp", name="Ada", hp=24, campaign="Masks")
        experience = Msg("xp_join_note", name="Ada", package="Example")
        # The last private warning must still arrive when the first message is full.
        marks = Msg("b14m_join_note", lines="Carried mark " * 110 + "end")
        imported = Msg("b16i_join_note", name="Ada", n=4)
        notes = (zero, blaze, hp, experience, marks, imported)
        public = [zero, hp, experience, marks]

        def check_messages(press, reader):
            call = press.response.calls[0]
            kind, _, kw = call
            self.assertEqual(press.user.id, reader)
            if kind == "edit_message":
                self.assertTrue(press.message.flags.ephemeral)
            else:
                self.assertTrue(kw["ephemeral"])
            private = [self.text_of(call)]
            posts = []
            for args, kw in press.followup.calls:
                (private if kw.get("ephemeral") else posts).append(args[0])
            self.assertEqual("\n".join(private).split("\n• ")[1:], list(notes))
            self.assertEqual("\n".join(posts).split("\n• ")[1:], public)

        self.call(self.campaign_cog, "create", it(KEEPER), "Masks")
        self.call(self.keeper_cog, "assistant", it(KEEPER), user(ASSIST), True)
        with self.conn() as db:
            cid = db.execute("SELECT campaign_id FROM campaigns").fetchone()[0]
        for route in ("join", "invite", "approve"):
            with self.subTest(route=route), patch.object(CampaignService, "join_warnings", return_value=notes):
                if route == "join":
                    self.call(self.keeper_cog, "invite", it(KEEPER), user(ALICE))
                player = it(ALICE)
                self.call(self.campaign_cog, "join", player, str(self.ada_id))
                if route == "join":
                    for viewer in (KEEPER, ASSIST):
                        _, roster, options = self.panel(viewer)
                        self.assertTrue(options["ephemeral"])
                        roster.pick._values = [str(self.ada_id)]
                        click = it(viewer)
                        self.arun(roster.pick.callback(click))
                        detail = click.response.calls[0][2]["embed"].description
                        self.assertEqual(detail.split("\n• ")[1:], [blaze, imported])
                else:
                    keeper = it(KEEPER)
                    if route == "invite":
                        self.call(self.keeper_cog, "invite", keeper, user(ALICE))
                    else:
                        roster = self.panel()[1]
                        roster.requests._values = [str(ALICE)]
                        click = it(KEEPER)
                        self.arun(roster.requests.callback(click))
                        request = click.response.calls[0][2]["view"]
                        on_private_button(keeper, request.children[0])
                        self.arun(request._approve(keeper))
                    check_messages(keeper, KEEPER)
                check_messages(player, ALICE)
            with self.conn() as db:
                CampaignService(db).leave(ALICE, cid)

    def test_join_request_flow_through_panel(self):
        self.call(self.campaign_cog, "create", it(KEEPER), "Masks")
        _, args, _ = self.call(self.campaign_cog, "join", it(ALICE), str(self.ada_id))
        self.assertIn("Request sent", args[0])
        embed, roster, _ = self.panel()
        # A mention cannot render in a menu: the applicant is named above it, the menu carries number and sheet.
        self.assertEqual(embed.fields[0].value, f"1. <@{ALICE}> wants to join with **Ada**.")
        self.assertEqual([(o.label, o.description) for o in roster.requests.options], [("1. Ada", None)])
        roster.requests._values = [str(ALICE)]
        click = it(KEEPER)
        self.arun(roster.requests.callback(click))
        request_view = click.response.calls[0][2]["view"]
        approve = it(KEEPER)
        self.arun(request_view._approve(approve))
        self.assertIn("Ada", approve.response.calls[0][2]["embed"].description)

    def test_join_requests_survive_a_long_roster_and_a_full_waiting_list(self):
        """The request block is the first embed field: the waiting list adds its overflow after it and shortens
        from the end, so on the final Console the count and the applicant stay."""
        from datetime import datetime, timezone
        from types import SimpleNamespace as N
        from apps.discord_bot.keeper import roster_views
        from cocbot.campaigns.service import CampaignService
        from cocbot.ui import keeper_text
        from engine.discord.limits import preflight
        from engine.table.console_text import Waiting

        def reminders(tx, campaign, character, viewer, lang):
            for i in range(16):
                yield Waiting("check", "kp_roster_empty", {}, None, datetime(2026, 12, 1, tzinfo=timezone.utc),
                              "N" * 40, "S" * 28, i % 2 == 1, str(GUILD), str(LOUNGE), str(10**18 + i), 100 + i)

        self.call(self.campaign_cog, "create", it(KEEPER), "Masks")
        self.call(self.campaign_cog, "join", it(ALICE), str(self.ada_id))
        roster = [N(investigator=N(name=f"Investigator {i}", id=i)) for i in range(30)]
        with patch.object(CampaignService, "roster", lambda *a: roster), \
                patch.object(keeper_text, "roster_line", lambda e, lang: f"**{e.investigator.name}** " + "x" * 190), \
                patch.object(roster_views, "_resources_short", lambda e: ""), \
                patch.object(roster_views, "waiting_feed", reminders):
            embed, view, _ = self.panel()
        preflight({"embeds": [embed.to_dict()], "components": view.to_components()})
        self.assertEqual(embed.fields[0].name, "⏳ Join requests: 1")
        self.assertEqual(embed.fields[0].value, f"1. <@{ALICE}> wants to join with **Ada**.")

    def test_bare_character_commands_follow_play_then_selection(self):
        from unittest.mock import patch
        from cocbot.characters.service import InvestigatorService
        from cocbot.rolls.improvement import ticked
        self.setup_campaign()
        with self.conn() as conn:
            zoe = InvestigatorService(conn).copy(ALICE, self.ada_id, "Zoe")

        async def pdf(interaction, db_path, lang, load):
            with self.conn() as conn:
                shown, _ = load(conn)
            await interaction.response.send_message(shown.name)

        chosen = self.call(self.characters, "select", it(ALICE), "Zoe")
        self.assertIn("Ada", self.text_of(chosen))
        for channel, name, iid, value in ((TABLE, "Ada", self.ada_id, 51), (LOUNGE, "Zoe", zoe.id, 62)):
            def command(action, *args):
                return self.call(self.characters, action, it(ALICE, channel), *args)

            self.assertIn(name, command("view")[2]["embed"].title)
            self.assertIn(name, command("edit")[2]["embed"].title)
            with patch("apps.discord_bot.sheet.sheet_pdf_command.send_pdf", pdf):
                self.assertEqual(self.text_of(command("pdf")), name)
            self.assertIn(name, self.text_of(command("skill", "Listen", value)))
            self.assertIn(name, self.text_of(command("tick", "Listen")))
            with self.conn() as conn:
                self.assertEqual(InvestigatorService(conn).get(ALICE, iid).skills["listen"], value)
                self.assertIn("listen", ticked(conn, iid))
            self.assertIn(name, self.text_of(command("copy")))
            result = self.text_of(command("development"))
            self.assertIn(name, result)
            if channel == TABLE:
                self.assertIn("/keeper development", result)
        with self.conn() as conn:
            self.assertIn("listen", ticked(conn, self.ada_id))
            self.assertFalse(ticked(conn, zoe.id))
        self.assertNotIn("Active here", self.call(self.characters, "view", it(ALICE), "Zoe")[2]["embed"].description)
        self.assertIn("Ada", self.text_of(self.call(self.characters, "unselect", it(ALICE))))
        self.assertIn("Ada", self.call(self.characters, "view", it(ALICE))[2]["embed"].title)

    def test_list_and_select_in_a_campaign_channel_say_why_and_how_to_change(self):
        """In Masks' channel /check uses Ada, the hero she joined with; the list and select say so, that select and
        unselect do not change it, and where each selection applies instead (outside campaign channels: in another
        campaign's channels its own hero is rolled) and how to change it, even when a selection names Ada herself.
        Outside a campaign the list's summary is in the reader's language."""
        from cocbot.characters.service import InvestigatorService
        from engine.text.preferences import set_language
        self.setup_campaign()
        with self.conn() as conn:
            InvestigatorService(conn).copy(ALICE, self.ada_id, "Zoe")
        why = ("`/check` here uses **Ada**: in **Masks**'s channels you roll the investigator you joined with, and "
               "`/character select` or `unselect` does not change that.")
        def listing(channel=TABLE):
            from tests.fakes import checked_edit
            command = it(ALICE, channel)
            edited = []
            command.edit_original_response = checked_edit(edited)
            kind, _, options = self.call(self.characters, "list", command, False)
            self.assertEqual(kind, "defer")
            self.assertTrue(options["ephemeral"])
            return edited[0]["content"]

        self.call(self.characters, "select", it(ALICE, LOUNGE), "Zoe")
        listed = listing()
        self.assertIn(why, listed)
        self.assertIn("Outside campaign channels in this server, your rolls use **Zoe**, your choice for this server: "
                      "change it with `/character select`.", listed)
        chosen = self.text_of(self.call(self.characters, "select", it(ALICE), "Ada", True))
        self.assertIn("**Ada** is your default: outside campaign channels, your rolls use it in DMs and in every "
                      "server where you have not chosen someone else.", chosen)
        self.assertIn("Server choice **Zoe** still applies in this server outside campaign channels.", chosen)
        self.assertIn(why, chosen)
        self.assertIn(why, self.text_of(self.call(self.characters, "unselect", it(ALICE))))
        # unselect cleared the server choice; the default names Ada, the campaign hero: still shown, with its scope
        listed = listing()
        self.assertIn("Outside campaign channels, your rolls use **Ada**, your default", listed)
        with self.conn() as conn:
            set_language(conn, ALICE, "zh")
            conn.commit()
        listed = listing(LOUNGE)
        self.assertIn("**此处使用：** Ada — 你的默认调查员", listed)
        self.assertNotIn("Active here", listed)

    def test_creation_uses_named_draft_and_its_campaign_catalogue(self):
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.service import CreationService
        from tests.helpers import store_rules
        cid = self.setup_campaign()
        with self.conn() as conn:
            store_rules(conn, cid, KEEPER, ruleset="pulp", allow_other_ruleset=True)
            svc = InvestigatorService(conn)
            draft = svc.create(ALICE, "Bea", ruleset="coc7e", creation_campaign_id=cid)
            svc.set_characteristics(ALICE, draft.id, FULL)
            CreationService(conn).set_occupation(ALICE, draft.id, "accountant")
            svc.select(ALICE, draft.id, GUILD)
            svc.set_skill(ALICE, self.ada_id, "Custom skill (Italian)", 41, base=1)
        cog = self.characters
        self.assertTrue(self.arun(cog.skill_autocomplete(it(ALICE), "Italian")))
        self.assertTrue(self.arun(cog.allocation_autocomplete(it(ALICE), "Italian")))
        named = it(ALICE)
        named.namespace = SimpleNamespace(investigator="Bea")
        self.assertFalse(self.arun(cog.allocation_autocomplete(named, "Italian")))
        self.assertFalse(self.arun(cog.occupation_autocomplete(it(ALICE, LOUNGE), "Beat Cop")))
        cop, = self.arun(cog.occupation_autocomplete(named, "Beat Cop"))
        for action, args in (("occupation", (cop.value,)), ("allocate", ("Listen", None, 5))):
            view = self.call(cog, action, it(ALICE), *args, investigator="Bea")[2]["view"]
            self.assertEqual(view.investigator_id, draft.id)
        card = self.call(cog, "occupation", it(ALICE), "Beat Cop", investigator="Bea")[2]
        self.assertTrue(card["view"].take_button.disabled)
        self.assertIn("Switch this draft to Pulp", card["embed"].description)
        self.arun(card["view"].take_button.callback(it(ALICE)))
        with self.conn() as conn:
            inv = InvestigatorService(conn).get(ALICE, draft.id)
            self.assertEqual(CreationService(conn).occupation_of(inv).key, "accountant")
        reporter = self.call(cog, "occupation", it(ALICE), "Reporter", investigator="Bea")[2]["view"]
        self.assertFalse(reporter.take_button.disabled)
        with self.conn() as conn:
            from cocbot.occupations import catalogue
            self.assertNotEqual(catalogue.get(conn, reporter.occupation_id).era, catalogue.PULP_ERA)

    def test_pulp_draft_can_take_beat_cop_in_a_standard_campaign(self):
        from cocbot.characters.service import InvestigatorService
        from cocbot.occupations.service import CreationService
        from tests.helpers import store_rules
        cid = self.setup_campaign()
        with self.conn() as conn:
            store_rules(conn, cid, KEEPER, ruleset="coc7e", allow_other_ruleset=True)
            svc = InvestigatorService(conn)
            draft = svc.create(ALICE, "Bea", ruleset="pulp", creation_campaign_id=cid)
            svc.set_characteristics(ALICE, draft.id, FULL)
            svc.select(ALICE, draft.id, GUILD)
        named = it(ALICE)
        named.namespace = SimpleNamespace(investigator="Bea")
        cop, = self.arun(self.characters.occupation_autocomplete(named, "Beat Cop"))
        card = self.call(self.characters, "occupation", it(ALICE), cop.value, investigator="Bea")[2]["view"]
        self.assertFalse(card.take_button.disabled)
        self.arun(card.take_button.callback(it(ALICE)))
        with self.conn() as conn:
            inv = InvestigatorService(conn).get(ALICE, draft.id)
            self.assertEqual(CreationService(conn).occupation_of(inv).name_en, "Beat Cop")

    def test_keeper_sheet_includes_active_conditions(self):
        from cocbot.campaigns.service import CampaignService
        cid = self.setup_campaign()
        with self.conn() as conn:
            CampaignService(conn).add_condition(KEEPER, cid, self.ada_id, "Gloat")
        sheet = self.call(self.keeper_cog, "sheet", it(KEEPER), "Ada")[2]["embed"]
        self.assertIn("Conditions: Gloat", sheet.description)

    # The two shapes of a sheet page posted before the sheet moved onto the shared sheet (docs/code/stored-names.md).
    OLD_VIEW = "screen:view:{channel}:{iid}:sheet:" + "cd" * 16
    OLD_KEEPER = "screen:keeper_sheet:0:{iid}:{cid}:" + "ab" * 16

    def message(self, private, *buttons):
        """A message as Discord delivers it with a press: private or not, and its own buttons (custom ID, label)."""
        return SimpleNamespace(flags=SimpleNamespace(ephemeral=private), embeds=[], components=[SimpleNamespace(
            children=[SimpleNamespace(custom_id=stamped(custom), label=label) for custom, label in buttons])])

    def buttons(self, view):
        from engine.discord.controls import bare
        return [(bare(b.custom_id), b.label) for b in view.children]

    def press_tab(self, uid, view, label, *, channel=TABLE, private=True, message=None):
        """A press on a labelled button, as Discord delivers it; returns the interaction."""
        press = it(uid, channel)
        press.client = self.bot
        press.message = message or SimpleNamespace(flags=SimpleNamespace(ephemeral=private), embeds=[])
        tab, = [b for b in view.children if getattr(b, "label", None) == label]
        press.data = {"component_type": 2, "custom_id": bare(tab.custom_id)}
        if self.arun(view.interaction_check(press)):
            self.arun(tab.callback(press))
        return press

    def restored(self, uid, custom, message, channel=TABLE):
        """A press after a restart on a shared sheet ID, as the router hands it on (bare)."""
        from engine.discord import sheet_open
        press = it(uid, channel)
        press.client, press.message = self.bot, message
        press.type, press.data = discord.InteractionType.component, {"component_type": 2, "custom_id": custom}
        self.arun(sheet_open.restore(press, custom))
        return press

    def old(self, uid, custom, message, channel=TABLE):
        """A press after a restart on an older sheet page's ID, through the old-ID reader."""
        from apps.discord_bot.recovery import sheet_ids
        press = it(uid, channel)
        press.client, press.message = self.bot, message
        press.type = discord.InteractionType.component
        press.data = {"component_type": 2, "custom_id": custom}
        self.assertTrue(self.arun(sheet_ids.answer(self.bot, press, custom.split(":"))))
        return press

    def test_an_older_list_never_shows_the_original_players_sheets_to_a_stranger(self):
        custom = f"screen:list:{TABLE}:0:archived:abc"
        message = self.message(True, (custom, "Next"))
        message.interaction_metadata = SimpleNamespace(user=user(ALICE))
        method, args, options = self.old(BOB, custom, message).response.calls[0]
        self.assertEqual((method, options["ephemeral"]), ("send_message", True))
        self.assertIn("Only the person", args[0])
        self.assertNotIn("Ada", args[0])
        # Older posts may have no author metadata. Open only the presser's own private list.
        del message.interaction_metadata
        method, args, options = self.old(BOB, custom, message).response.calls[0]
        self.assertEqual((method, options["ephemeral"]), ("send_message", True))
        self.assertIn("Your investigators", args[0])
        self.assertTrue(args[0].startswith("This screen timed out or the bot restarted. Nothing was saved by this press.\nScreen reopened. Your choice wasn’t applied. Choose again."))
        self.assertNotIn("Ada", args[0])

    def test_keeper_sheet_is_read_only_and_who_sees_it_is_asked_at_every_press(self):
        cid = self.setup_campaign()
        self.call(self.keeper_cog, "assistant", it(KEEPER), user(ASSIST), True)
        _, args, kw = self.call(self.keeper_cog, "sheet", it(ASSIST), "Ada")
        self.assertEqual(args[0], "Only you see this sheet; it cannot be changed from here.")
        page = kw["view"]
        self.assertEqual([(b.label, b.disabled) for b in page.children],
                         [("Sheet", True), ("Backstory", False), ("Gear and weapons", False)])   # the tabs, no writer
        self.assertTrue(all(custom.endswith(f".{cid}") or f".{cid}:" in custom for custom, _ in self.buttons(page)))
        self.assertEqual(kw["embed"].fields[0].name, "🧠 Sanity today")                         # the Keeper's page
        turned = self.press_tab(ASSIST, page, "Backstory")
        (kind, _, edit), = turned.response.calls
        self.assertEqual((kind, edit["content"]), ("edit_message", args[0]))
        self.assertEqual([b.disabled for b in edit["view"].children], [False, True, False])
        # someone else's private page; then the assistant, no longer one, on the live page and after a restart
        self.assertEqual(self.press_tab(ALICE, page, "Backstory").response.calls[0][1][0],
                         "⚠️ Only the person who opened this can use it.")
        self.call(self.keeper_cog, "assistant", it(KEEPER), user(ASSIST), False)
        told = "⚠️ Only a current Keeper or assistant of this campaign can use this."
        self.assertEqual(self.press_tab(ASSIST, page, "Backstory").response.calls[0][1][0], told)
        story = next(custom for custom, label in self.buttons(page) if label == "Gear and weapons")
        self.assertEqual(self.restored(ASSIST, story, self.message(True)).response.calls[0][1][0], told)

    def test_sheet_access_is_for_the_campaign_a_page_was_opened_for(self):
        from cocbot.campaigns.lifecycle import end
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        from engine.storage import campaigns
        from engine.table.audience import EDIT, VIEW, sheet_access, sheet_lost
        cid = self.setup_campaign()
        self.call(self.keeper_cog, "assistant", it(KEEPER), user(ASSIST), True)
        with self.conn() as conn:
            svc = CampaignService(conn)
            london = svc.create(BOB, "London", channel_id=LOUNGE, guild_id=GUILD).id
            svc.set_assistant(BOB, london, ASSIST, True)       # a role elsewhere, kept when Masks's ends
            with conn:
                campaigns.set_person(conn, cid, EVE, "player", "active")
        ada = self.ada_id

        def access(who, campaign=cid):
            return sheet_access(self.db, who, ada, campaign)

        self.assertEqual([access(ALICE), access(ALICE, None)], [(EDIT, None)] * 2)       # the owner, anywhere
        self.assertEqual([access(KEEPER), access(ASSIST)], [(VIEW, cid)] * 2)
        self.assertEqual([access(KEEPER, None), access(BOB), access(BOB, london), access(EVE), access(888)],
                         [None] * 5)    # no campaign named; another campaign's GM, here or there; a player; anyone
        self.assertIsNone(sheet_lost(self.db, BOB, ada, cid))                 # never this page's: nothing to tell
        self.call(self.keeper_cog, "assistant", it(KEEPER), user(ASSIST), False)
        self.assertEqual((access(ASSIST), sheet_lost(self.db, ASSIST, ada, cid)), (None, ("no_longer_gm", {})))
        with self.conn() as conn:                                         # the hero leaves for London
            svc = CampaignService(conn)
            svc.leave(ALICE, cid)
            svc.invite(BOB, london, ALICE)
            svc.join(ALICE, london, ada)
        self.assertEqual((access(KEEPER), sheet_lost(self.db, KEEPER, ada, cid)), (None, ("not_playing", {})))
        self.assertEqual([access(BOB, london), access(KEEPER, london)], [(VIEW, london), None])
        with self.conn() as conn:
            end(conn, KEEPER, cid)
        self.assertEqual((access(KEEPER), sheet_lost(self.db, KEEPER, ada, cid)),
                         (None, ("ended", {"campaign": "Masks"})))
        self.assertEqual(access(ALICE), (EDIT, None))
        with self.conn() as conn:
            CampaignService(conn).leave(ALICE, london)
            svc = InvestigatorService(conn)
            svc.archive(ALICE, ada)
            svc.delete(ALICE, ada)
        self.assertEqual([access(ALICE), access(KEEPER), sheet_lost(self.db, KEEPER, ada, cid)], [None] * 3)

    def test_a_public_post_turns_only_for_its_owner_and_by_its_own_buttons(self):
        cid = self.setup_campaign()
        _, _, kw = self.call(self.characters, "view", it(ALICE), None, True)
        post, card = kw["view"], kw["embed"]
        on_post = self.message(False, *self.buttons(post))
        # the owner's own button: the post turns, and the view pressed stops (its time can no longer strip the post)
        turned = self.press_tab(ALICE, post, "Backstory", message=on_post)
        (kind, _, edit), = turned.response.calls
        self.assertEqual((kind, edit["embed"].title), ("edit_message", "Ada — Backstory"))
        self.assertTrue(post.is_finished())
        self.assertFalse(edit["view"].is_finished())
        backstory = next(custom for custom, label in self.buttons(post) if label == "Backstory")
        # The same stamped tab still belongs to the owner's post after a restart.
        (kind, _, result), = self.restored(ALICE, backstory, on_post).response.calls
        self.assertEqual((kind, result["embed"].title), ("edit_message", "Ada — Backstory"))
        for who, channel in ((BOB, TABLE), (ALICE, LOUNGE)):
            (kind, _, denial), = self.restored(who, backstory, on_post, channel).response.calls
            self.assertEqual((kind, denial["ephemeral"]), ("send_message", True))
            self.assertNotIn("embed", denial)
        private = self.message(True, *self.buttons(post))
        private.interaction_metadata = SimpleNamespace(user=user(BOB))
        (kind, _, result), = self.restored(ALICE, backstory, private).response.calls
        self.assertEqual((kind, result["ephemeral"]), ("send_message", True))
        sent = []
        for who, custom in ((KEEPER, f"screen:jtab:{TABLE}:{self.ada_id}:{KEEPER}.0.{cid}:abcd"),   # a Keeper's
                            (ALICE, f"screen:jtab:{TABLE}:{self.ada_id}:{ALICE}.1:abcd")):           # not on the post
            (kind, args, options), = self.restored(who, custom, on_post).response.calls
            sent.append((kind, options.get("ephemeral"), options["embed"].title, args[0] if args else ""))
        self.assertEqual(sent, [("send_message", True, "Ada", "Only you see this sheet; it cannot be changed from here."),
                                ("send_message", True, "Ada — Backstory", "")])
        old = self.old(KEEPER, self.OLD_KEEPER.format(iid=self.ada_id, cid=cid), on_post)
        self.assertEqual(old.response.calls, [("send_message", ("This is no longer available.",), {"ephemeral": True})])

    def test_overlapping_public_turns_leave_only_the_last_view(self):
        from engine.discord.post_views import hold
        view = self.call(self.characters, "view", it(ALICE), None, True)[2]["view"]
        msg = self.message(False, *self.buttons(view))
        msg.id, msg.edit = 568, AsyncMock()
        store = self.bot._connection

        async def turns():
            hold(view, msg)
            store.store_view(view, msg.id)
            pending = asyncio.Event()
            first_done = asyncio.Event()

            async def turn(page, tab, n):
                press = it(ALICE)
                press.id, press.client, press.message = 49001 + n, self.bot, msg
                press.data = {"component_type": 2, "custom_id": bare(page.children[tab].custom_id)}
                send = press.response.edit_message

                async def edit(**kw):
                    store.prevent_view_updates_for(msg.id)
                    if n == 0:
                        await pending.wait()
                    if n == 1:
                        pending.set()
                        await first_done.wait()
                    if n == 3:
                        raise discord.HTTPException(SimpleNamespace(status=403, reason="Forbidden"), "refused")
                    sent = await send(**kw)
                    store.store_view(kw["view"], msg.id)
                    return sent

                press.response.edit_message = edit
                self.assertTrue(await page.interaction_check(press))
                await page.children[tab].callback(press)
                first_done.set()
                return press.response.calls[0]

            a, b = await asyncio.gather(turn(view, 1, 0), turn(view, 2, 1))
            first, second = a[2]["view"], b[2]["view"]
            msg.components = self.message(False, *self.buttons(second)).components
            latest = (await turn(second, 0, 2))[2]["view"]
            msg.components = self.message(False, *self.buttons(latest)).components
            await first.on_timeout()
            msg.edit.assert_not_awaited()
            self.assertTrue(first.is_finished() and second.is_finished())
            self.assertEqual((await turn(first, 2, 4))[0], "send_message")
            self.assertEqual((await turn(latest, 1, 3))[0], "send_message")
            self.assertFalse(latest.is_finished())
            self.assertEqual({item.view for item in store._view_store._views[msg.id].values()}, {latest})
            final = await turn(latest, 1, 5)
            self.assertEqual((final[0], final[2]["embed"].title), ("edit_message", "Ada — Backstory"))

        try:
            self.arun(turns())
        finally:
            for item in list(store._view_store._views.get(msg.id, {}).values()):
                item.view.stop()

    def test_a_former_assistant_cannot_identify_a_later_arrival(self):
        from cocbot.campaigns.lifecycle import end
        from cocbot.campaigns.service import CampaignService
        with self.conn() as conn:
            svc = CampaignService(conn)
            cid = svc.create(KEEPER, "Masks", channel_id=TABLE, guild_id=GUILD).id
            for visit in range(2):
                for enabled in (True, False):
                    svc.set_assistant(KEEPER, cid, ASSIST, enabled)
                svc.invite(KEEPER, cid, ALICE)
                svc.join(ALICE, cid, self.ada_id)
                if not visit:
                    svc.leave(ALICE, cid)
        for ended in (False, True):
            if ended:
                with self.conn() as conn:
                    end(conn, KEEPER, cid)
            for number in (self.ada_id, 999):
                for custom in (self.OLD_KEEPER.format(iid=number, cid=cid),
                               *(f"screen:j{kind}:{TABLE}:{number}:{ASSIST}.1.{cid}:abcd" for kind in ("page", "tab")),
                               self.OLD_VIEW.format(channel=TABLE, iid=number)):
                    restore = self.restored if custom.startswith("screen:j") else self.old
                    result = restore(ASSIST, custom, self.message(True, (custom, "Backstory")))
                    self.assertEqual(result.response.calls, [
                        ("send_message", ("This is no longer available.",), {"ephemeral": True})])

    def test_a_turn_requires_the_stamp_on_the_post(self):
        from engine.discord import controls
        from engine.storage.generation import raise_generation
        page = self.call(self.characters, "view", it(ALICE), None, True)[2]["view"]
        tab = self.buttons(page)[1][0]
        old = self.OLD_VIEW.format(channel=TABLE, iid=self.ada_id)
        messages = [self.message(False, (key, "Backstory")) for key in (tab, old)]
        with self.conn() as conn, conn:
            generation = raise_generation(conn)
        with patch.object(controls, "active", generation):
            for restore, key, msg in zip((self.restored, self.old), (tab, old), messages):
                kind, _, fields = restore(ALICE, key, msg).response.calls[0]
                self.assertEqual((kind, fields.get("ephemeral")), ("send_message", True))

    def test_a_keeper_address_cannot_open_an_owner_view_or_hint(self):
        cid = self.setup_campaign()
        for custom in (self.OLD_KEEPER.format(iid=self.ada_id, cid=cid),
                       f"screen:jtab:{TABLE}:{self.ada_id}:{ALICE}.1.{cid+1}:abcd"):
            restore = self.old if "keeper_sheet" in custom else self.restored
            for label in ("Backstory", "cut"):
                result = restore(ALICE, custom, self.message(True, (custom, label)))
                self.assertEqual(result.response.calls, [
                    ("send_message", ("This is no longer available.",), {"ephemeral": True})])

    def test_a_sheet_edit_replaces_the_card_on_the_first_part(self):
        from engine.discord import replies, sheets
        card = discord.Embed(title="Before")

        def component():
            press = it(ALICE)
            press.client, press.type, press.message = self.bot, discord.InteractionType.component, self.message(True)
            press.message.embeds = [card]
            return press

        missing = component()
        self.arun(sheets.show(missing, 999))
        self.assertIsNone(missing.response.calls[0][2]["embed"])
        for after in (None, discord.Embed(title="After")):
            press = component()
            view = sheets.Controls(press)
            view.card = after
            self.arun(replies.edit_private(press, "line " * 500, view))
            first, last = press.response.calls[0][2], press.followup.calls[-1][1]
            self.assertIsNone(first["embed"])
            self.assertIsNone(first["view"])
            self.assertIs(last["view"], view)
            self.assertIs(last.get("embed"), after)
        prompt = component()
        self.arun(replies.edit_private(prompt, "Question"))
        self.assertNotIn("embed", prompt.response.calls[0][2])

    def test_named_public_pages_use_channel_order_and_restore_only_pages(self):
        from engine.discord import sheet_open
        old = self.OLD_VIEW.format(channel=TABLE, iid=self.ada_id)
        game = replace(launch.current(), sheet_view=f"{__name__}:different_order")
        with patch.object(launch, "_game", game):
            owner = it(ALICE)
            owner.client = self.bot
            self.arun(sheet_open.open_page(owner, self.ada_id, page="backstory", public=True))
            self.assertEqual(owner.response.calls[0][2]["embed"].title, "backstory")
            msg = self.message(False, (old, "Backstory"))
            self.assertEqual(self.old(ALICE, old, msg).response.calls[0][2]["embed"].title, "backstory")
            fallback = it(ALICE)
            fallback.client, fallback.message, fallback.data = self.bot, msg, {"custom_id": old}
            fallback.response.edit_message = AsyncMock(side_effect=discord.HTTPException(
                SimpleNamespace(status=403, reason="Forbidden"), "refused"))
            self.arun(sheet_open.reopen(fallback, self.ada_id, "backstory"))
            _, _, sent = fallback.response.calls[0]
            self.assertEqual((sent["ephemeral"], sent["embed"].title), (True, "backstory"))
        with patch.object(launch, "_game", replace(game, restore_screen=f"{__name__}:redirect_to_list")):
            self.assertEqual(self.old(ALICE, old, msg).response.calls[0][0], "send_message")
            self.assertEqual(self.old(ALICE, old, self.message(True, (old, "Backstory"))).response.calls[0][1],
                             ("This is no longer available.",))

    def test_sheet_card_fits_blank_text_and_checks_saved_portraits(self):
        from cocbot.characters.sheet_edit import SheetRestService
        from engine.discord import sheet_page
        from engine.discord.limits import preflight
        from engine.table.contracts import Page
        card = sheet_page.card(Page("T", ((" ", " " * 1100 + "after"),), (), "", ("a",), tone="ready"), [])
        preflight({"embeds": [card.to_dict()]})
        self.assertEqual(card.fields[0].value, "—")
        good = "HTTPS://example.org/a.jpg"
        for url in (good, "https://a.example:bad/a.jpg", "https://bad..example/a.jpg", "https://[broken"):
            with self.conn() as conn:
                SheetRestService(conn).set_look(ALICE, self.ada_id, url, "")
            embed = self.call(self.characters, "view", it(ALICE), None, True)[2]["embed"]
            self.assertEqual(embed.thumbnail.url, good if url == good else None)

    def test_a_deleted_sheet_leaves_its_public_post_as_it_was(self):
        from cocbot.characters.service import InvestigatorService
        _, _, kw = self.call(self.characters, "view", it(ALICE), None, True)
        post = kw["view"]
        on_post = self.message(False, *self.buttons(post))
        with self.conn() as conn:
            svc = InvestigatorService(conn)
            svc.archive(ALICE, self.ada_id)
            svc.delete(ALICE, self.ada_id)
        backstory = next(custom for custom, label in self.buttons(post) if label == "Backstory")
        gone = [("send_message", ("This is no longer available.",), {"ephemeral": True})]
        self.assertEqual(self.press_tab(ALICE, post, "Backstory", message=on_post).response.calls, gone)
        self.assertEqual(self.restored(ALICE, backstory, on_post).response.calls, gone)
        self.assertFalse(post.is_finished())

    def test_a_keepers_open_copy_stays_in_its_campaign(self):
        from cocbot.campaigns.service import CampaignService
        cid = self.setup_campaign()
        with self.conn() as conn:
            svc = CampaignService(conn)
            london = svc.create(BOB, "London", channel_id=LOUNGE, guild_id=GUILD).id
            svc.set_assistant(BOB, london, KEEPER, True)
        _, _, kw = self.call(self.keeper_cog, "sheet", it(KEEPER), "Ada")
        page = kw["view"]
        with self.conn() as conn:
            svc = CampaignService(conn)
            svc.leave(ALICE, cid)
            svc.invite(BOB, london, ALICE)
            svc.join(ALICE, london, self.ada_id)
        left = "⚠️ That investigator is not participating in this campaign."
        self.assertEqual(self.press_tab(KEEPER, page, "Backstory").response.calls[0][1][0], left)
        story = next(custom for custom, label in self.buttons(page) if label == "Gear and weapons")
        self.assertEqual(self.restored(KEEPER, story, self.message(True)).response.calls[0][1][0], left)
        _, args, kw = self.call(self.keeper_cog, "sheet", it(KEEPER, LOUNGE), "Ada", str(london))
        self.assertTrue(all(f".{london}" in custom for custom, _ in self.buttons(kw["view"])))   # London's own copy

    def test_a_keeper_is_told_the_campaign_ended(self):
        from cocbot.campaigns.lifecycle import end
        cid = self.setup_campaign()
        _, _, kw = self.call(self.keeper_cog, "sheet", it(KEEPER), "Ada")
        with self.conn() as conn:
            end(conn, KEEPER, cid)
        self.assertEqual(self.press_tab(KEEPER, kw["view"], "Backstory").response.calls[0][1][0],
                         "⚠️ **Masks** has ended: nothing in it can be changed any more (its history stays readable).")

    def test_older_sheet_pages_answer_through_the_shared_sheet(self):
        cid = self.setup_campaign()
        view = self.OLD_VIEW.format(channel=TABLE, iid=self.ada_id)
        keeper = self.OLD_KEEPER.format(iid=self.ada_id, cid=cid)
        # a tab read by its one label opens in place; a label cut, unknown or shared says how to reopen
        (kind, _, edit), = self.old(ALICE, view, self.message(True, (view, "Backstory"))).response.calls
        self.assertEqual((kind, edit["embed"].title), ("edit_message", "Ada — Backstory"))
        reopen = f"Reopen the sheet with `/character view investigator:{self.ada_id}`."
        for buttons in (((view, "Backst"),), ((view, "Backstory"), ("other", "Backstory")), ()):
            self.assertEqual(self.old(ALICE, view, self.message(True, *buttons)).response.calls[0][1][0], reopen)
        (kind, _, edit), = self.old(KEEPER, keeper, self.message(True, (keeper, "背景故事"))).response.calls
        self.assertEqual((kind, edit["content"]), ("edit_message", "Only you see this sheet; it cannot be changed from here."))
        self.assertEqual(self.old(KEEPER, keeper, self.message(True, (keeper, "Back"))).response.calls[0][1][0],
                         f"Reopen this participant with `/keeper sheet investigator:{self.ada_id}`.")
        # someone else, and a number that names no sheet: the same answer; another channel is refused as such
        gone = self.old(BOB, view, self.message(False, (view, "Backstory"))).response.calls
        nothing = self.old(BOB, self.OLD_VIEW.format(channel=TABLE, iid=999), self.message(False)).response.calls
        self.assertEqual(gone, nothing)
        self.assertEqual(self.old(ALICE, view, self.message(True), LOUNGE).response.calls[0][1][0],
                         "⚠️ Reopen this screen in its original channel.")

    def test_a_shared_sheet_id_with_no_claim_says_the_same_as_one_naming_nothing(self):
        self.setup_campaign()
        answers = [self.restored(BOB, f"screen:jtab:{TABLE}:{number}:{BOB}.1:abcd", self.message(True)).response.calls
                   for number in (self.ada_id, 999)]
        self.assertEqual(answers[0], answers[1])
        self.assertEqual(answers[0], [("send_message", ("This is no longer available.",), {"ephemeral": True})])

    def test_sheet_in_campaign_channel_shows_campaign_values(self):
        from apps.discord_bot.posts.panels import Ctx
        from apps.discord_bot.sheet.editor import render_panel
        from cocbot.campaigns.service import CampaignService
        cid = self.setup_campaign()
        with self.conn() as conn:
            CampaignService(conn).adjust(KEEPER, cid, self.ada_id, {"hp": 4}, confirmed=True)
        _, _, kw = self.call(self.characters, "view", it(ALICE))
        names = [f.name for f in kw["embed"].fields]
        self.assertTrue(any("Masks" in n for n in names))
        _, _, kw = self.call(self.characters, "view", it(ALICE, channel_id=LOUNGE))
        self.assertFalse(any("Masks" in f.name for f in kw["embed"].fields))
        _, editor = self.build(lambda: render_panel(Ctx(self.db, ALICE, GUILD, channel_id=TABLE), self.ada_id))
        self.assertTrue(editor.resources_button.disabled)
        _, editor = self.build(lambda: render_panel(Ctx(self.db, ALICE, GUILD, channel_id=LOUNGE), self.ada_id))
        self.assertTrue(editor.resources_button.disabled)          # changed only in the campaign's channel

    def test_remove_player_requires_confirmation(self):
        self.setup_campaign()
        kind, args, kw = self.call(self.keeper_cog, "remove", it(KEEPER), user(ALICE), "left the group")
        self.assertIn("Remove", args[0])
        _, roster, _ = self.panel()
        self.assertIn("Ada", self.panel()[0].description)        # still there until confirmed
        confirm = on_private_button(it(KEEPER), kw["view"].confirm_button)
        self.arun(kw["view"].confirm_button.callback(confirm))
        self.assertIn("removed", confirm.response.calls[0][2]["content"])
        self.assertNotIn("Ada", self.panel()[0].description)

    def test_campaign_autocomplete_lists_only_my_campaigns(self):
        self.setup_campaign()
        self.call(self.campaign_cog, "create", it(BOB, channel_id=LOUNGE), "Bob's game")
        cmd = self.keeper_cog.app_command.get_command("panel")
        choices = self.arun(cmd._params["campaign"].autocomplete(self.keeper_cog, it(KEEPER), ""))
        self.assertEqual([c.name for c in choices], ["Masks (#1)"])
        self.assertEqual(self.arun(cmd._params["campaign"].autocomplete(self.keeper_cog, it(ALICE), "")), [])

    def test_info_and_leave(self):
        from cocbot.campaigns.service import CampaignService
        cid = self.setup_campaign()
        with self.conn() as conn:
            CampaignService(conn).adjust(KEEPER, cid, self.ada_id, {"luck": 20}, confirmed=True)
        _, _, kw = self.call(self.campaign_cog, "info", it(ALICE))
        self.assertIn("Ada", kw["embed"].description)
        _, args, kw = self.call(self.campaign_cog, "leave", it(ALICE))
        confirm = on_private_button(it(ALICE), kw["view"].confirm_button)
        self.arun(kw["view"].confirm_button.callback(confirm))
        self.assertIn("left", confirm.response.calls[0][2]["content"])
        _, _, kw = self.check(ALICE, "luck")
        self.assertIn("`20`", kw["embed"].description)          # the same value once she has left

    def test_chinese_console(self):
        from engine.text.preferences import set_language
        self.setup_campaign()
        with self.conn() as conn:
            set_language(conn, KEEPER, "zh")
        embed, view, _ = self.panel()
        self.assertIn("守秘人控制台", embed.title)
        self.assertEqual("守秘人", embed.footer.text)
        self.assertIn("规则", [getattr(item, "label", None) for item in view.children])


if __name__ == "__main__":
    unittest.main()
