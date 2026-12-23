"""Discord layer: /campaign, /keeper, Keeper Console views, campaign-aware /check and sheets.

Mocked interactions against a real temporary database (skipped without discord.py).
"""
import asyncio
import unittest
from types import SimpleNamespace

from tests.fakes import HAVE_DISCORD, FakeFollowup, FakeResponse, set_input
from engine.discord.controls import bare

if HAVE_DISCORD:
    from engine.discord.bot import GameBot, register_commands

KEEPER, ASSIST, ALICE, BOB, EVE = 300000000000000001, 300000000000000002, 111111111111111111, \
    222222222222222222, 666666666666666666
GUILD, TABLE, LOUNGE = 900000000000000001, 700000000000000001, 700000000000000099
FULL = {"STR": 60, "CON": 55, "SIZ": 65, "DEX": 70, "APP": 50, "INT": 80, "POW": 45, "EDU": 75, "LUCK": 50}


def it(user_id, channel_id=TABLE, guild_id=GUILD, name="User"):
    return SimpleNamespace(user=SimpleNamespace(id=user_id, display_name=name), guild_id=guild_id,
                           channel_id=channel_id, response=FakeResponse(), followup=FakeFollowup(), locale=None)


def user(uid):
    return SimpleNamespace(id=uid, mention=f"<@{uid}>")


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

        from tests.helpers import prepared_db
        self.db, self.ada_id = self.enterContext(prepared_db(_ada, in_memory=True))
        self.loop = asyncio.new_event_loop()
        self.bot = GameBot(db_path=self.db)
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
        """A rules version saying private (stored before; /keeper rules no longer offers it) is read as
        public: the participant's check is posted in the channel and no "private roll" line is written."""
        from cocbot.campaigns.service import CampaignService
        from cocbot.campaigns.rules import CampaignRules
        from tests.helpers import store_rules
        cid = self.setup_campaign()
        _, args, _ = self.call(self.keeper_cog, "rules", it(KEEPER), 5)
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
        self.setup_campaign()
        _, args, kw = self.call(self.keeper_cog, "rules", it(ALICE), 5, None, None)
        self.assertIn("⚠️", args[0])

    def test_history_revert_with_confirmation(self):
        from apps.discord_bot.recovery.question_recovery import recover
        from apps.discord_bot.keeper.console_history import render_history
        from apps.discord_bot.posts.panels import Ctx
        from cocbot.campaigns.service import CampaignService
        cid = self.setup_campaign()
        with self.conn() as conn:
            CampaignService(conn).adjust(KEEPER, cid, self.ada_id, {"hp": 3}, confirmed=True)
        embed, view = self.build(lambda: render_history(Ctx(self.db, KEEPER, GUILD), cid, self.ada_id))
        self.assertIn("HP 12 → 3", embed.description)
        resource_event = next(o.value for o in view.revert_select.options if "12 → 3" in o.label)
        view.revert_select._values = [resource_event]
        click = it(KEEPER)
        self.arun(view.revert_select.callback(click))
        confirm_view = click.response.calls[0][2]["view"]
        self.assertEqual(self.campaign_hp(cid), 3)
        recovered, _ = self.build(lambda: recover(self.db, KEEPER, TABLE, "en",
                                                   custom=bare(confirm_view.confirm_button.custom_id)))
        resume = it(KEEPER)
        self.arun(recovered.children[0].callback(resume))
        self.assertIn("HP 12 → 3", resume.response.calls[0][2]["embed"].description)
        confirm = it(KEEPER)
        self.arun(confirm_view.confirm_button.callback(confirm))
        self.assertEqual(self.campaign_hp(cid), 12)

    def test_history_pages_reach_and_revert_every_line(self):
        """History showed the newest 15 lines only, so an older line could be neither seen nor reverted."""
        from apps.discord_bot.keeper.console_history import render_history
        from apps.discord_bot.posts.panels import Ctx
        from cocbot.campaigns.service import CampaignService
        cid = self.setup_campaign()
        with self.conn() as conn:
            svc = CampaignService(conn)
            svc.add_condition(KEEPER, cid, self.ada_id, "Shaken")
            for luck in range(20, 40):
                svc.adjust(KEEPER, cid, self.ada_id, {"luck": luck}, confirmed=True)
        for who in (self.ada_id, None):                 # the investigator's History and the campaign's
            embed, view = self.build(lambda: render_history(Ctx(self.db, KEEPER, GUILD), cid, who))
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
        self.arun(click.response.calls[0][2]["view"].confirm_button.callback(confirm))
        with self.conn() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM campaign_conditions WHERE removed_at IS NULL"
                                          ).fetchone()[0], 0)

    def test_history_pages_skip_no_line_with_long_reasons(self):
        """A page cut by the message's length while Older stepped by 15 skipped lines."""
        from apps.discord_bot.keeper.console_history import render_history
        from apps.discord_bot.posts.panels import Ctx
        from cocbot.campaigns.service import CampaignService
        cid = self.setup_campaign()
        with self.conn() as conn:
            for luck in range(20, 36):
                CampaignService(conn).adjust(KEEPER, cid, self.ada_id, {"luck": luck}, reason="r" * 199, confirmed=True)
        embed, view = self.build(lambda: render_history(Ctx(self.db, KEEPER, GUILD), cid, self.ada_id))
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

    def test_join_request_flow_through_panel(self):
        self.call(self.campaign_cog, "create", it(KEEPER), "Masks")
        _, args, _ = self.call(self.campaign_cog, "join", it(ALICE), str(self.ada_id))
        self.assertIn("Request sent", args[0])
        _, roster, _ = self.panel()
        roster.requests._values = [str(ALICE)]
        click = it(KEEPER)
        self.arun(roster.requests.callback(click))
        request_view = click.response.calls[0][2]["view"]
        approve = it(KEEPER)
        self.arun(request_view._approve(approve))
        self.assertIn("Ada", approve.response.calls[0][2]["embed"].description)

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
        self.call(self.characters, "select", it(ALICE, LOUNGE), "Zoe")
        listed = self.call(self.characters, "list", it(ALICE), False)[2]["embed"].description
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
        listed = self.call(self.characters, "list", it(ALICE), False)[2]["embed"].description
        self.assertIn("Outside campaign channels, your rolls use **Ada**, your default", listed)
        with self.conn() as conn:
            set_language(conn, ALICE, "zh")
            conn.commit()
        listed = self.call(self.characters, "list", it(ALICE, LOUNGE), False)[2]["embed"].description
        self.assertIn("**此处使用：** Ada — 你的默认调查员", listed)
        self.assertNotIn("Active here", listed)

    def test_creation_uses_selected_draft_and_its_campaign_catalogue(self):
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
        self.assertFalse(self.arun(cog.allocation_autocomplete(it(ALICE), "Italian")))
        self.assertFalse(self.arun(cog.occupation_autocomplete(it(ALICE, LOUNGE), "Beat Cop")))
        cop, = self.arun(cog.occupation_autocomplete(it(ALICE), "Beat Cop"))
        for action, args in (("creation", ()), ("occupation", (cop.value,)), ("allocate", ("Listen", None, 5))):
            view = self.call(cog, action, it(ALICE), *args)[2]["view"]
            self.assertEqual(view.investigator_id, draft.id)
        card = self.call(cog, "occupation", it(ALICE), "Beat Cop")[2]
        self.assertTrue(card["view"].take_button.disabled)
        self.assertIn("Switch this draft to Pulp", card["embed"].description)
        self.arun(card["view"].take_button.callback(it(ALICE)))
        with self.conn() as conn:
            inv = InvestigatorService(conn).get(ALICE, draft.id)
            self.assertEqual(CreationService(conn).occupation_of(inv).key, "accountant")
        reporter = self.call(cog, "occupation", it(ALICE), "Reporter")[2]["view"]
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
        cop, = self.arun(self.characters.occupation_autocomplete(it(ALICE), "Beat Cop"))
        card = self.call(self.characters, "occupation", it(ALICE), cop.value)[2]["view"]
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

    def test_sheet_in_campaign_channel_shows_campaign_values(self):
        from apps.discord_bot.posts.panels import Ctx
        from apps.discord_bot.sheet.editor_views import render_panel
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
        confirm = it(KEEPER)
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
        confirm = it(ALICE)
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
        self.assertIn("规则", embed.footer.text)


if __name__ == "__main__":
    unittest.main()
