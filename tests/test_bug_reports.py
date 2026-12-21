"""Exercise the registered command against a local campaign, including a stranded announcement."""
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, unquote_plus, urlsplit

from cocbot.bug_reports import bot_version
from cocbot.campaigns import lifecycle, questions
from cocbot.campaigns.checks import plan_check
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import InvestigatorService
from cocbot.config import settings
from cocbot.db.connection import get_conn
from cocbot.db.migrate import MIGRATIONS_DIR
from cocbot.db.sheet_outbox import request
from cocbot.rolls.service import RollService
from tests.helpers import prepared_db
from tests.test_discord_layer import HAVE_DISCORD
from tests.test_pulp_discord_play import ALICE, BOB, GUILD, KEEPER, TABLE, heroes, it, masks

SHA = "0123456789abcdef" * 2 + "deadbeef"
HERO, CAMPAIGN = "JuniperQuill", "GlassObelisk"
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


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class ReportTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from apps.discord_bot.main import CocBot, register_commands

        path, (self.iid, self.cid, self.roll, self.rev) = self.enterContext(prepared_db(_fight))
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / ".git").mkdir()
        (root / ".git" / "HEAD").write_text(SHA)
        self.enterContext(patch("cocbot.bug_reports.settings", replace(
            settings, ROOT=root, ISSUES_URL="https://github.com/example/project/issues/new")))
        bot = CocBot(db_path=path)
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
            f"{TEXT}\n\nVersion: {SHA}\nRuleset: pulp\nLanguage: en\nPlace: campaign channel"])
        for secret in (HERO, CAMPAIGN, str(ALICE), str(KEEPER), str(GUILD), str(TABLE)):
            self.assertNotIn(secret, unquote_plus(url))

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

    def test_replaying_migration_preserves_the_report(self):
        sql = (MIGRATIONS_DIR / "193_bug_reports.sql").read_text(encoding="utf-8")
        with get_conn(self.interaction.client.db_path) as conn:
            conn.executescript(sql)  # bootstrap already ran it once
            self.assertEqual(conn.execute("SELECT text FROM bug_reports").fetchone()[0], TEXT)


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
