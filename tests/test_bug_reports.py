"""Exercise the registered command against a local campaign, including a stranded announcement."""
import json
import re
import time
from types import SimpleNamespace
import sqlite3
import tempfile
import unittest
from tests import early
from tests.test_event_kinds import record_event
from contextlib import closing, nullcontext
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, unquote_plus, urlsplit

from cocbot.campaigns import concealed, lifecycle, questions
from cocbot.campaigns.checks import plan_check
from cocbot.campaigns.quick_adjust import keeper_adjust
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import InvestigatorService
from cocbot.characters.sheet_edit import SheetRestService
from engine.config import settings
from engine.rolling import dice
from engine.storage.connection import get_conn
from engine.storage.requests import request
from engine.version import bot_version
from engine.text.preferences import set_language
from engine.text.i18n import render
from cocbot.catalogue import CATALOG
from engine.config import GAME
from engine.table import audience
from engine.game import resolve
from cocbot.pulp.con_checks import con_roll_due
from cocbot.rolls.service import RollService
from tests.helpers import SeqRandom, fresh_db, old_private_roll, prepared_db
from tests.fakes import HAVE_DISCORD, visible_reply
from tests.test_pulp_discord_play import ALICE, BOB, FULL, GUILD, KEEPER, LOUNGE, TABLE, heroes, it, masks
from cocbot.pulp.service import PulpService

if HAVE_DISCORD:
    from tests.help_names import help_check_guide
    from engine.discord.bot import GameBot, register_commands
    from engine.discord import controls, help, recovery
    from engine.text import limits
    from engine.discord.report import file as report
    from apps.discord_bot.coc_commands import help_page

SHA = "0123456789abcdef" * 2 + "deadbeef"
HERO, CAMPAIGN = "JuniperQuill", "GlassObelisk"
ASSISTANT, VISITOR = 333333333333333333, 444444444444444444
TEXT = "  Roll CON (after healing) did nothing & I can't retry.  "


def _fight(conn):
    iid, _ = heroes(conn)
    InvestigatorService(conn).update_bio(ALICE, iid, name=HERO)
    cid = masks(conn, iid)
    lifecycle.rename(conn, KEEPER, cid, CAMPAIGN, GUILD)
    svc = CampaignService(conn)
    with request(KEEPER, TABLE, None):
        svc.adjust(KEEPER, cid, iid, {"hp": 17}, reason="private reason", confirmed=True)
    plan = plan_check(conn, ALICE, GUILD, TABLE, "CON")
    roll = RollService(conn).roll_check(plan, ALICE, guild_id=GUILD, channel_id=TABLE)
    with conn:
        questions.ask(conn, "damage.post", {"data": "private payload"}, "keeper",
                      campaign=cid, investigator=iid, roll=roll.id)
    return iid, cid, roll.id, svc.entry(KEEPER, cid, iid).investigator.rev


def _table(conn):
    iid, cid, _, _ = _fight(conn)
    svc = CampaignService(conn)
    bob = InvestigatorService(conn).active(BOB, GUILD).id
    svc.set_rules(KEEPER, cid, allow_other_ruleset=True)
    svc.invite(KEEPER, cid, BOB)
    svc.join(BOB, cid, bob)
    svc.set_assistant(KEEPER, cid, ASSISTANT, True)
    svc.add_condition(KEEPER, cid, iid, "GhostOrchid")
    with request(ALICE, TABLE, None):
        SheetRestService(conn).set_backstory(ALICE, iid, {"people": "CinderFox"})
    with conn:
        plan = plan_check(conn, ALICE, GUILD, TABLE, "Language (OpalSwan)")
        RollService(conn).roll_check(plan, ALICE, guild_id=GUILD, channel_id=TABLE)
    posted = concealed.concealed_check(conn, KEEPER, cid, iid, "INT", channel_id=TABLE)
    concealed.post_concealed(conn, KEEPER, posted.id)
    return iid, cid, bob


def _secrets(conn, iid, cid, bob):
    concealed.concealed_check(conn, KEEPER, cid, iid, "STR", channel_id=TABLE)
    old_private_roll(conn, BOB, GUILD, TABLE, "POW")
    with request(KEEPER, TABLE, None):
        keeper_adjust(conn, KEEPER, cid, bob, {"mp": "2"}, "MicaGrove", quiet=True)
    with conn:
        for _ in range(32):
            questions.ask(conn, "console", {}, "opener_keeper", campaign=cid, channel=TABLE, user=KEEPER)


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class ReportTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):

        path, (self.iid, self.cid, self.roll, self.rev) = self.enterContext(prepared_db(_fight))
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / ".git").mkdir()
        (root / ".git" / "HEAD").write_text(SHA)
        self.enterContext(patch("engine.discord.report.settings", replace(
            settings, ROOT=root, ISSUES_URL="https://github.com/example/project/issues/new")))
        bot = GameBot(db_path=path)
        self.addAsyncCleanup(bot.close)
        register_commands(bot)
        self.interaction = it(ALICE, TABLE)
        self.interaction.client = bot
        await bot.tree.get_command("report").callback(self.interaction, TEXT, self.roll)
        with get_conn(path) as conn:
            self.row = conn.execute("SELECT * FROM bug_reports").fetchone()
            self.assertEqual(InvestigatorService(conn).get(ALICE, self.iid).rev, self.rev)
        (_, (self.reply,), self.options), = self.interaction.response.calls

    def test_private_snapshot_even_with_pending_delivery(self):
        self.assertTrue(self.options["ephemeral"])
        self.assertFalse(self.interaction.followup.calls)
        self.assertIn("Report #1 saved.", self.reply)
        row = self.row
        self.assertEqual((row["text"], row["version"], row["roll_id"]), (TEXT, SHA, self.roll))
        self.assertEqual((row["campaign_id"], row["investigator_id"], row["sheet_rev"]),
                         (self.cid, self.iid, self.rev))
        context = json.loads(row["context_json"])
        self.assertEqual(context["investigator"]["hp"], 17)
        self.assertIn("Pulp", context["rules"])
        self.assertEqual(context["rolls"][0]["roll_id"], self.roll)
        self.assertTrue(any(e["field"] == "hp" and e["new"] == "17" for e in context["history"]))
        self.assertEqual(context["questions"][0]["kind"], "damage.post")
        self.assertEqual(context["announcer"][0]["delivery"], "pending")
        self.assertNotIn("private reason", row["context_json"])
        self.assertNotIn("private payload", row["context_json"])

    def test_issue_excludes_database_identifiers_and_names(self):
        self.assertIn("Check your text for private details before opening", self.reply)
        self.assertIn("[issue form]", self.reply)
        url = self.reply.split("](", 1)[1].split(")", 1)[0]
        params = parse_qs(urlsplit(url).query)
        self.assertEqual(set(params), {"title", "body"})
        self.assertEqual(params["body"], [
            f"{TEXT}\n\nVersion: {SHA}\nRuleset: pulp\nLanguage: en\nPlace: campaign channel\n"
            "Attach report-1.txt from the bot's reply."])
        for secret in (HERO, CAMPAIGN, str(ALICE), str(KEEPER), str(GUILD), str(TABLE)):
            self.assertNotIn(secret, unquote_plus(url))

    def _freeze_time(self, conn):
        # Hold the report time fixed so even the relative ages must match.
        clock = self.enterContext(closing(sqlite3.connect(":memory:")))

        def fixed(fmt, value):
            instant = "2030-01-01T00:00:00Z" if value == "now" else value
            return clock.execute("SELECT strftime(?,?)", (fmt, instant)).fetchone()[0]

        conn.create_function("strftime", 2, fixed)

    def test_recorded_story_keeps_both_versions_out_of_reports(self):
        with closing(fresh_db()) as conn:
            iid, cid, *_ = _fight(conn)
            record_event(conn, cid, iid, "sheet_story", field="people", old="OldSecret", new="NewSecret")
            body = report(conn, KEEPER, GUILD, TABLE, None, TEXT).body
            context = conn.execute("SELECT context_json FROM bug_reports").fetchone()[0]
            for text in (body, context):
                self.assertIn("sheet_story", text)
                self.assertNotIn("OldSecret", text)
                self.assertNotIn("NewSecret", text)

    def test_private_activity_cannot_displace_or_count_against_visible_entries(self):
        from engine.storage import questions as stored
        path, ids = self.enterContext(prepared_db(_table))
        with get_conn(path) as conn:
            now = int(time.time())
            self.enterContext(patch("time.time", return_value=now))
            with conn:
                questions.ask(conn, "sheet.roll", {}, "opener", user=ALICE, channel=TABLE)
                for deadline in (now - 1, now):
                    stored.ask(conn, "confirm", json.dumps({"until": deadline}), "actor",
                               user=str(ALICE), channel=str(TABLE))
            before = conn.serialize()
            self._freeze_time(conn)
            clean = report(conn, ALICE, GUILD, TABLE, None, TEXT).body
            self.assertIn("sheet.roll", clean)
            self.assertEqual(clean.count(" confirm ·"), 1)
            conn.deserialize(before)
            _secrets(conn, *ids)
            self.assertEqual(clean, report(conn, ALICE, GUILD, TABLE, None, TEXT).body)

    def test_private_activity_before_a_wound_cannot_shift_its_references(self):
        path, (iid, cid, bob) = self.enterContext(prepared_db(_table))
        with get_conn(path) as conn:
            self._freeze_time(conn)

            def wounded():
                with request(KEEPER, TABLE, None):
                    CampaignService(conn).adjust(KEEPER, cid, iid, {"hp": 4}, confirmed=True)
                hit = con_roll_due(conn, cid, iid)
                with conn:
                    conn.execute("UPDATE sheet_outbox SET delivery='public' WHERE history_id=?", (hit,))
                    questions.ask(conn, "con.wound", {"data": {"hit": [cid, iid, hit]}}, "either",
                                  user=ALICE, campaign=cid, channel=TABLE, investigator=iid, event=hit)
                return report(conn, ALICE, GUILD, TABLE, None, TEXT).body

            before = conn.serialize()
            clean = wounded()
            self.assertIn("question 1 con.wound · waiting on you / keeper · answerable yes · change 1", clean)
            conn.deserialize(before)
            _secrets(conn, iid, cid, bob)
            self.assertEqual(clean, wounded())

    def test_a_players_file_holds_another_persons_roll_only_with_a_recorded_post(self):
        # Alice's two public rolls were stored but never posted, as when Discord refuses the send. Only a
        # concealed roll's reveal records its post.
        path, (iid, cid, bob) = self.enterContext(prepared_db(_table))
        with get_conn(path) as conn:
            _secrets(conn, iid, cid, bob)
            con, typed = (r[0] for r in conn.execute(
                "SELECT roll_id FROM rolls WHERE user_id=? AND visibility='public' ORDER BY roll_id", (str(ALICE),)))
            with conn:
                questions.ask(conn, "luck.spend", {}, "member", campaign=cid, channel=TABLE, roll=typed)
            files = {who: report(conn, who, GUILD, TABLE, None, TEXT).body for who in (ALICE, BOB, KEEPER)}
            self.assertNotIn(f"#{con} public", files[BOB])
            self.assertNotIn(f"#{typed} public", files[BOB])
            self.assertNotIn("luck.spend", files[BOB])
            for seen in ("posted", "hidden "):          # the revealed concealed roll; Bob's own hidden roll
                self.assertIn(seen, files[BOB])
            self.assertNotIn("concealed ", files[BOB])
            for who in (ALICE, KEEPER):
                self.assertIn(f"#{con} public", files[who])
                self.assertIn("luck.spend", files[who])
            self.assertNotIn("players haven't seen", files[ALICE])
            self.assertIn("players haven't seen", files[KEEPER].splitlines()[0])
            for kept in ("concealed ", "hidden ", "posted"):
                self.assertIn(kept, files[KEEPER])

    def test_saved_report_survives_sqlite_full_on_attachment(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "limited.sqlite3"
        with closing(fresh_db(path)) as conn:
            # The empty report table has room. The attachment needs overflow pages.
            conn.execute("PRAGMA page_size=4096")
            conn.execute("VACUUM")
            pages = conn.execute("PRAGMA page_count").fetchone()[0]
            conn.execute(f"PRAGMA max_page_count={pages}")
            with patch("cocbot.report_context.share_text", return_value="x" * 12000):
                reply = report(conn, ALICE, None, TABLE, None, TEXT)
            self.assertIn("Report #1 saved.", reply.text)
            self.assertIsNone(reply.body)
        with get_conn(path) as conn:
            self.assertEqual(conn.execute("SELECT text FROM bug_reports WHERE report_id=1").fetchone()[0], TEXT)
            self.assertIsNone(conn.execute("SELECT 1 FROM bug_report_shares").fetchone())

    async def test_no_identifiers_or_typed_labels_for_any_role(self):
        path, ids = self.enterContext(prepared_db(_table))
        bot = self.interaction.client
        bot.db_path = path
        with get_conn(path) as conn:
            _secrets(conn, *ids)
        actors = (KEEPER, ASSISTANT, ALICE, BOB, VISITOR)
        for actor in actors:
            interaction = it(actor, TABLE)
            await bot.tree.get_command("report").callback(interaction, "字" * 1000)
            body = interaction.response.calls[0][2]["file"].fp.read().decode()
            reply = interaction.response.calls[0][1][0]
            self.assertLessEqual(len(reply), 2000)
            for line in (reply, body.splitlines()[0]):
                self.assertEqual("players haven't seen" in line, actor in (KEEPER, ASSISTANT))
            for secret in (*actors, GUILD, TABLE, HERO, CAMPAIGN, "GhostOrchid", "CinderFox", "OpalSwan",
                           "MicaGrove", "private reason", "private payload"):
                self.assertNotIn(str(secret).casefold(), body.casefold())
            # Alice's typed roll was never posted: only she and the Keepers hold it.
            self.assertEqual("typed specialisation of Language" in body, actor in (KEEPER, ASSISTANT, ALICE))
            self.assertIn("posted", body)
            self.assertEqual("[history]" in body, actor in (KEEPER, ASSISTANT))
            self.assertEqual("concealed " in body, actor == KEEPER)
            self.assertEqual("hidden " in body, actor in (KEEPER, ASSISTANT, BOB))
            self.assertEqual("quiet" in body, actor in (KEEPER, ASSISTANT))

    async def test_attachment_and_saved_reply_when_upload_fails(self):
        file = self.options["file"]
        self.assertEqual(file.filename, "report-1.txt")
        bot = self.interaction.client
        with get_conn(bot.db_path) as conn:
            body = conn.execute("SELECT body FROM bug_report_shares WHERE report_id=1").fetchone()[0]
        self.assertEqual(file.fp.read(), body.encode())
        self.assertIn(f"#{self.roll} public", next(line for line in body.splitlines() if "reported roll" in line))
        interaction = it(BOB, TABLE)
        send = interaction.response.send_message
        attempted = []

        async def refuse_upload(*args, **kwargs):
            if "file" in kwargs:
                attempted.append(kwargs["file"].filename)
                raise PermissionError
            await send(*args, **kwargs)

        interaction.response.send_message = refuse_upload
        await bot.tree.get_command("report").callback(interaction, TEXT)
        self.assertEqual(attempted, ["report-2.txt"])
        (_, (reply,), options), = interaction.response.calls
        self.assertTrue(options["ephemeral"])
        self.assertIn("Report #2 saved.", reply)
        self.assertNotIn(".txt", reply)
        with get_conn(bot.db_path) as conn:
            self.assertEqual(conn.execute("SELECT text FROM bug_reports WHERE report_id=2").fetchone()[0], TEXT)

    async def test_only_the_keepers_can_name_another_players_roll(self):
        bot = self.interaction.client
        with get_conn(bot.db_path) as conn, conn:
            CampaignService(conn)._set_member(self.cid, BOB, "player", "active")
        for actor in (KEEPER, BOB):
            await bot.tree.get_command("report").callback(it(actor, TABLE), TEXT, self.roll)
        with get_conn(bot.db_path) as conn:
            rows = dict(conn.execute("SELECT reporter_id, roll_id FROM bug_reports"))
        self.assertEqual(rows[str(KEEPER)], self.roll)
        self.assertIsNone(rows[str(BOB)])

    async def _help(self, actor, channel=TABLE, topic=None, page=0, custom=None, *, menu_id=False):
        """One /help (or, with ``custom``, a press on an expired panel routed by its id): (card, its menu, buttons),
        and with ``menu_id`` the id the panel's menu was drawn with."""
        interaction = it(actor, channel)
        interaction.client = self.interaction.client
        if custom is None:
            await interaction.client.tree.get_command("help").callback(interaction)
        else:
            menu = custom.startswith(help.PREFIX + "m")
            interaction.data = {"component_type": 3 if menu else 2, "values": [topic]}
            await recovery.route(custom).answer(interaction, custom)
        (_, _, options), = interaction.response.calls
        self.assertTrue(options["ephemeral"])
        card, view = options["embed"], options["view"]
        self.assertLessEqual(len(card.description), limits.DESCRIPTION)
        menu, *buttons = view.children
        shown = card, [o.label for o in menu.options], [(b.label, b.disabled) for b in buttons]
        return (*shown, controls.bare(menu.custom_id)) if menu_id else shown

    async def test_help_menu_has_a_new_id_on_every_draw(self):
        """A client keeps a menu's pick while its id is unchanged and sends nothing when that entry is picked again,
        so every draw of the help panel gives the topic menu a new id. A press on such an id, and on the ids drawn
        before this (the menu as ``m`` alone, the page and Back buttons), still opens the page it names."""
        drawn = [(await self._help(KEEPER, menu_id=True))[3] for _ in range(2)]
        drawn.append((await self._help(KEEPER, topic="keeper", custom=drawn[0], menu_id=True))[3])
        self.assertEqual(len(set(drawn)), 3, drawn)
        for custom in (drawn[0], help.PREFIX + "m"):
            card = (await self._help(KEEPER, topic="keeper", custom=custom))[0]
            self.assertEqual(card.title, "Keeper tools · Setting up")
        card = (await self._help(KEEPER, custom=help.PREFIX + "p:keeper:1"))[0]
        self.assertEqual(card.footer.text.split("/")[0], "2")
        self.assertIn(HERO, (await self._help(ALICE, custom=help.PREFIX + "s"))[0].description)

    async def test_help_starts_from_the_askers_situation(self):
        """/help is a short private card for the asker's situation here, with the topics they need one pick away: Pulp
        where a Pulp hero or campaign is, the Keeper's tools for a Keeper or assistant of any active campaign. A topic
        of several pages has ◀ ▶ (greyed at either end) and has Back; a press on an expired panel draws the page
        its id names for the presser, and a topic the presser does not see gives way to the starting card."""
        bot = self.interaction.client
        with get_conn(bot.db_path) as conn, conn:
            set_language(conn, BOB, "zh")
        card, topics, buttons = await self._help(ALICE)
        self.assertIn(f"for {HERO} in {CAMPAIGN}.", card.description)
        self.assertIn("Pulp heroes", topics)
        self.assertNotIn("Keeper tools", topics)
        self.assertEqual(buttons, [])
        card, topics, _ = await self._help(KEEPER)
        self.assertIn(f"`/keeper panel` for the {CAMPAIGN}", card.description)
        self.assertEqual(topics[-2:], ["Keeper tools", "When something looks wrong"])
        self.assertIn("in your campaign channel", (await self._help(KEEPER, LOUNGE))[0].description)
        card, topics, _ = await self._help(BOB, LOUNGE)
        self.assertIn("选中 Bob", card.description)
        self.assertNotIn("低俗英雄", topics)
        # Bob's standard investigator cannot join this Pulp campaign.
        blocked = (await self._help(BOB))[0].description
        self.assertIn(CAMPAIGN, blocked)
        self.assertNotIn("/campaign join", blocked)
        self.assertIn("/character create", (await self._help(VISITOR, LOUNGE))[0].description)
        card, _, buttons = await self._help(KEEPER, topic="keeper", custom=help.PREFIX + "m")
        self.assertEqual(card.title, "Keeper tools · Setting up")
        self.assertTrue(card.footer.text.startswith("1/"))
        self.assertEqual(buttons, [("Previous", True), ("Next", False), ("Back to the start", False)])
        card, _, buttons = await self._help(KEEPER, custom=help.PREFIX + "p:keeper:999")
        self.assertEqual((card.title, buttons[1]), ("Keeper tools · Awards and the end of a session", ("Next", True)))
        card, _, buttons = await self._help(ALICE, custom=help.PREFIX + "p:keeper:999")
        self.assertIn(HERO, card.description)
        self.assertEqual(buttons, [])
        card, _, buttons = await self._help(ALICE, custom=help.PREFIX + "p:sheet:0")
        self.assertEqual((card.title, card.footer.text, buttons), ("Your sheet", None, [("Back to the start", False)]))
        self.assertIn(HERO, (await self._help(ALICE, custom=help.PREFIX + "s"))[0].description)
        with get_conn(bot.db_path) as conn:
            lifecycle.end(conn, KEEPER, self.cid)
        card, topics, _ = await self._help(KEEPER, custom=help.PREFIX + "p:keeper:0")
        self.assertNotIn("Keeper tools", topics)
        self.assertIn("/character create", card.description)

    async def _with_groups(self):
        bot = self.interaction.client
        for group in GAME.commands.groups:
            await bot.add_cog(resolve(group)(bot, bot.db_path))
        return bot

    async def _follow(self, actor, channel):
        """Run the examples on the actual card, including its extra line. Keep spaces inside option values."""
        bot = self.interaction.client
        card = (await self._help(actor, channel))[0].description
        replies = {}
        for example in re.findall(r"`/([^`]+)`", card):
            name, *options = re.split(r" (?=[a-z_]+:)", example)
            group, _, sub = name.partition(" ")
            command = bot.tree.get_command(group)
            if sub:
                command = command.get_command(sub)
            interaction = it(actor, channel)
            interaction.client = bot
            args = [command.binding] if command.binding else []
            await command.callback(*args, interaction, **dict(o.split(":", 1) for o in options))
            replies[name] = visible_reply(interaction)
        return replies

    async def test_help_opens_the_named_draft(self):
        bot = await self._with_groups()

        async def opens(actor, draft, *, editor):
            answers = await self._follow(actor, TABLE)
            for name, (_, args, fields) in answers.items():
                view = fields.get("view")
                if name in ("check", "character view"):
                    self.assertIn(HERO, str(fields["embed"].to_dict()))
                else:
                    self.assertIsNotNone(view, (name, args))
                    enabled = [c for c in view.children if not c.disabled]
                    if editor:
                        self.assertIn(render("editor_roll", "en"), [getattr(c, "label", None) for c in enabled])
                    else:
                        self.assertTrue(enabled, (name, args))
                    self.assertEqual(view.viewer.character if editor else view.investigator_id, draft.id)
            self.assertIn("character edit" if editor else "character creation", answers)

        with get_conn(bot.db_path) as conn:
            svc = InvestigatorService(conn)
            # The main card, then the extra line while playing someone else.
            ev = svc.create(VISITOR, "Ev Help", ruleset="coc7e")
            await opens(VISITOR, ev, editor=True)
            svc.set_characteristics(VISITOR, ev.id, FULL)
            await opens(VISITOR, ev, editor=False)
            other = svc.create(ALICE, "Other", ruleset="coc7e")
            svc.set_characteristics(ALICE, other.id, dict(FULL, LUCK=None))
            await opens(ALICE, other, editor=True)
            svc.set_characteristics(ALICE, other.id, {"LUCK": 50})
            await opens(ALICE, other, editor=False)
            hero = svc.create(VISITOR, "Hero", ruleset="pulp")
            await opens(VISITOR, hero, editor=False)  # Archetype comes first
            PulpService(conn).set_archetype(VISITOR, hero.id, "beefcake")
            await opens(VISITOR, hero, editor=True)

    async def test_help_ready_join_and_play(self):
        bot = await self._with_groups()
        with get_conn(bot.db_path) as conn:
            svc = CampaignService(conn)
            svc.set_rules(KEEPER, self.cid, allow_other_ruleset=True)
            ready = await self._follow(BOB, LOUNGE)
            self.assertIn("Bob", ready["character select"][1][0])
            self.assertIn("Bob", str(ready["check"][2]["embed"].to_dict()))
            svc.invite(KEEPER, self.cid, BOB)
            await self._follow(BOB, TABLE)
            self.assertEqual(svc.role_of(self.cid, BOB), "player")
            # The same affordable miss with spending on and explicitly off, even in a Pulp campaign.
            self.addCleanup(dice.set_rng, dice.current_rng())
            for spending in (True, False):
                svc.set_rules(KEEPER, self.cid, luck_spending=spending)
                card = (await self._help(BOB))[0].description
                self.assertEqual("Spend Luck" in card, spending)
                dice.set_rng(SeqRandom([0, 3]))
                play = await self._follow(BOB, TABLE)
                for name in ("character view", "check"):
                    self.assertIn("Bob", str(play[name][2]["embed"].to_dict()))
                buttons = play["check"][2]["view"].children
                self.assertEqual(any(b.label.startswith("Spend Luck") for b in buttons), spending)

    async def test_investigator_suggestions_by_number(self):
        bot = await self._with_groups()

        async def suggestions(name, query, actor=ALICE):
            group, sub = name.split()
            command = bot.tree.get_command(group).get_command(sub)
            interaction = it(actor, TABLE)
            interaction.client = bot
            interaction.namespace.investigator = query
            interaction.response.autocomplete = AsyncMock()
            await command._invoke_autocomplete(interaction, "investigator", interaction.namespace)
            choices = interaction.response.autocomplete.await_args.args[0]
            for choice in choices:
                if name in ("keeper sheet", "pulp table"):
                    self.assertIn(f"(#{self.iid})", choice.name)
            return [c.value for c in choices]

        number = str(self.iid)
        self.assertEqual(await suggestions("character edit", "iPeR"), [number])
        for query in (number, "#" + number):
            self.assertEqual(await suggestions("character creation", query), [number])
            self.assertEqual(await suggestions("character edit", query, BOB), [])
            self.assertEqual(await suggestions("character restore", query), [])
            self.assertEqual(await suggestions("campaign join", query), [number])
            self.assertEqual(await suggestions("keeper sheet", query, KEEPER), [number])
            self.assertEqual(await suggestions("keeper sheet", query), [])
            self.assertEqual(await suggestions("pulp table", query), [number])

    async def test_help_names_only_what_the_bot_has(self):
        """The help cannot drift from the bot: every command and subcommand a card or page names in backticks is in
        the command tree; every option it names is on the command it follows, with a value of the option's kind;
        every caption in bold is the caption of a control, in that language: a catalogue key a button, menu or form
        is labelled with (tests/help_names.py), whole or up to its first {name}, … or ·."""
        bot = await self._with_groups()
        help_check_guide(self, bot.tree, help_keys(help_page()), control_captions())

    async def test_help_answers_a_busy_database_at_once(self):
        """A locked database costs /help no more than its short wait: Discord's language, a card saying the Keeper's
        tools could not be checked, and the topics for everyone. With announce=False nothing else waits on the
        database (the outbox delivery after a command would wait its full ten seconds)."""
        bot = self.interaction.client
        # The test harness's own PRAGMA on every new connection (tests/conftest.py) would wait on the lock itself,
        # so /help's connection is opened before another one takes the database.
        opened = self.enterContext(get_conn(bot.db_path))
        locker = sqlite3.connect(bot.db_path)
        self.addCleanup(locker.close)
        locker.execute("BEGIN EXCLUSIVE")
        started = time.monotonic()
        with patch.object(help, "get_conn", return_value=nullcontext(opened)):
            card, topics, _ = await self._help(KEEPER)
        locker.rollback()
        self.assertLess(time.monotonic() - started, 2)
        self.assertIn("leaves out the Keeper's tools", card.description)
        self.assertIn("Rolling", topics)
        self.assertNotIn("Keeper tools", topics)
        self.assertNotIn("Pulp heroes", topics)

    async def test_refusal_returns_the_unsaved_draft_privately(self):
        bot = self.interaction.client
        again = it(ALICE, TABLE)
        draft = "my second report\n" + "字" * 983
        await bot.tree.get_command("report").callback(again, draft)
        (_, (reply,), options), = again.response.calls
        self.assertTrue(options["ephemeral"])
        self.assertIn("NOT saved", reply)
        self.assertTrue(reply.endswith("\n" + draft))
        with get_conn(bot.db_path) as conn:
            self.assertEqual([r[0] for r in conn.execute("SELECT text FROM bug_reports")], [TEXT])


class VersionTests(unittest.TestCase):
    def test_checkout_loose_packed_and_absent(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.assertEqual(bot_version(root), "unknown")
        git = root / ".git"
        ref = git / "refs/heads/main"
        ref.parent.mkdir(parents=True)
        (git / "HEAD").write_text("ref: refs/heads/main\n")
        (git / "packed-refs").write_text(f"# pack-refs\n{'a' * 40} refs/heads/domain\n{SHA} refs/heads/main\n")
        self.assertEqual(bot_version(root), SHA)
        ref.write_text("b" * 40 + "\n")
        self.assertEqual(bot_version(root), "b" * 40)


def _report_list(key, game, env):
    import sys
    root = Path(__file__).resolve().parents[1]
    # Explicit paths still have to be inside each journal game's data directory.
    directory = root / game.data_dir
    directory.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory) as folder:
        path = Path(folder) / "queue.db"
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, name TEXT, applied_at TEXT)")
            db.execute("INSERT INTO schema_migrations VALUES(1, ?, 'now')", (game.first_migration,))
            db.execute("CREATE TABLE bug_reports(report_id, created_at, status, guild_id, channel_id, "
                       "campaign_id, reporter_id, text)")
            db.execute("INSERT INTO bug_reports VALUES(7, '2026-01-15T00:00:00Z', 'open', 2, 3, NULL, 4, ?)",
                       ("Invented draft " + key,))
        return early.run([sys.executable, "scripts/reports.py", "--game", key, "--db", str(path), "list"],
                         cwd=root, env=env, timeout=30)


def _report_processes():
    from importlib import import_module
    from tools.packages import GAMES
    return {k: early.start(("report list", k), _report_list, k, import_module(p.description).GAME, early.environ())
            for k, p in GAMES.items()}


class ScriptTests(unittest.TestCase):
    @early.ahead(_report_processes)
    def test_report_list_from_a_fresh_interpreter(self):
        for key, child in _report_processes().items():
            with self.subTest(game=key):
                run = child.result()
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertIn("Invented draft " + key, run.stdout)

    def test_every_script_loads(self):
        """A script is not imported by the bot or by any other test, so a helper it borrows can vanish unnoticed."""
        import importlib.util
        from datetime import datetime, timedelta, timezone
        loaded = {}
        for path in sorted((Path(__file__).resolve().parents[1] / "scripts").glob("*.py")):
            spec = importlib.util.spec_from_file_location("script_" + path.stem, path)
            module = importlib.util.module_from_spec(spec)
            try:
                spec.loader.exec_module(module)
            except ModuleNotFoundError as error:
                if (error.name or "").split(".")[0] in ("cocbot", "apps", "engine", "tests", "tools", "scripts"):
                    raise
                continue                    # an optional third-party package of one import script
            loaded[path.stem] = module
        now = datetime(2026, 1, 2, tzinfo=timezone.utc)
        self.assertIn("5", loaded["reports"]._age(now - timedelta(minutes=5), now, "en"))




# The calls that caption a control: i18n's capped label, and the app's button helpers built on it.
CAPTIONERS = ("label", "_label", "btn", "_btn", "_button")


def control_captions() -> dict:
    """The captions of the bot's controls, by language: every catalogue key that a captioning call (CAPTIONERS: the
    label of a button, menu, option or form) is given in apps/ and engine/discord/, directly or through a variable of
    the function that makes the call, or supplied as the label of a check offer."""
    import ast
    root = Path(__file__).resolve().parents[1]
    keys = set()
    for path in [*root.glob("apps/**/*.py"), *root.glob("engine/discord/*.py"), root / "cocbot/rolls/offers.py"]:
        tree = ast.parse(path.read_text(encoding="utf8"))
        for function in ast.walk(tree):
            if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            # One traversal supplies the calls and all possible values for a variable caption.
            literals = set()
            variable = False
            for call in ast.walk(function):
                if isinstance(call, ast.Constant) and call.value in CATALOG:
                    literals.add(call.value)
                if not isinstance(call, ast.Call):
                    continue
                name = getattr(call.func, "id", getattr(call.func, "attr", None))
                if name == "Offer" and len(call.args) > 4:
                    caption = call.args[4]
                    if isinstance(caption, ast.Call) and getattr(caption.func, "id", None) == "Msg":
                        if caption.args and isinstance(caption.args[0], ast.Constant):
                            keys.add(caption.args[0].value)
                if name in CAPTIONERS:
                    for arg in call.args:
                        if isinstance(arg, ast.Constant) and arg.value in CATALOG:
                            keys.add(arg.value)
                        elif isinstance(arg, ast.Name):
                            variable = True
            if variable:
                keys |= literals
    captions = {"en": set(), "zh": set()}
    for key in keys - {k for k in CATALOG if k.startswith("help_")}:
        for lang, value in zip(("en", "zh"), CATALOG[key]):
            if isinstance(value, str):
                captions[lang] |= {value, re.split(r"\{|…| · |：|: ", value)[0].rstrip()}
    return captions


def help_keys(declared):
    """Every text key /help can show: its starting cards and their lines (help_start_*, help_also_*), and its pages."""
    return [*(k for k in CATALOG if k.startswith(("help_start_", "help_also_"))),
            *(page.body for topic in declared.topics for page in topic.pages)]


class JournalQueueTests(unittest.TestCase):
    def test_host_actions_and_attachment_failure_in_each_game(self):
        from scripts.reports import _execute
        root = Path(__file__).resolve().parents[1]
        for script in ("imbot/schema/118_reports.sql", "moshbot/schema/110_reports.sql",
                       "eotebot/schema/100_reports.sql"):
            with self.subTest(script=script), closing(sqlite3.connect(":memory:")) as db:
                db.row_factory = sqlite3.Row
                db.executescript((root / script).read_text("utf8"))
                with db:
                    db.execute("""INSERT INTO bug_reports
                        (reporter_id, text, version, variant, language, context_json)
                        VALUES ('7', 'Wrong button', 'build', 'game', 'en', '{}')""")
                with self.assertRaises(sqlite3.IntegrityError), db:
                    db.execute("INSERT INTO bug_report_shares VALUES (1,?)", ("字" * 4097,))

                def run(action):
                    return _execute(db, SimpleNamespace(action=action, number=1, all=False, note="Done"))

                self.assertIsNone(run("share")["body"])
                self.assertEqual(run("list")[0]["text"], "Wrong button")
                db.execute("INSERT INTO bug_report_shares VALUES (1, 'Public view')")
                run("close")
                self.assertFalse(run("list"))
                self.assertEqual(run("show")["closing_note"], "Done")
                run("reopen")
                self.assertIsNone(run("show")["closed_at"])
                self.assertEqual(run("share")["body"], "Public view")
