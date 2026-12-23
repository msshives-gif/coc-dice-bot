"""Exercise the registered command against a local campaign, including a stranded announcement."""
import json
import sqlite3
import tempfile
import unittest
from tests.test_event_kinds import record_event
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, unquote_plus, urlsplit

from cocbot.bug_reports import bot_version, report
from cocbot.campaigns import concealed, lifecycle, questions
from cocbot.campaigns.checks import plan_check
from cocbot.campaigns.quick_adjust import keeper_adjust
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import InvestigatorService
from cocbot.characters.sheet_edit import SheetRestService
from engine.config import settings
from engine.storage.connection import get_conn
from engine.storage.requests import request
from cocbot.pulp.con_checks import con_roll_due
from cocbot.rolls.service import RollService
from tests.helpers import fresh_db, old_private_roll, prepared_db
from tests.fakes import HAVE_DISCORD
from tests.test_pulp_discord_play import ALICE, BOB, GUILD, KEEPER, TABLE, heroes, it, masks

if HAVE_DISCORD:
    from engine.discord.bot import GameBot, register_commands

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
        self.enterContext(patch("cocbot.bug_reports.settings", replace(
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
        path, ids = self.enterContext(prepared_db(_table))
        with get_conn(path) as conn:
            with conn:
                questions.ask(conn, "sheet.roll", {}, "opener", user=ALICE, channel=TABLE)
            before = conn.serialize()
            self._freeze_time(conn)
            clean = report(conn, ALICE, GUILD, TABLE, None, TEXT).body
            self.assertIn("sheet.roll", clean)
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
            self.assertEqual("concealed " in body, actor in (KEEPER, ASSISTANT))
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


class ScriptTests(unittest.TestCase):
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

