"""Offline checks for the separate Discord test application."""
import asyncio
import os
import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from scripts import run_test_bot as kit

if find_spec("discord"):
    from engine.discord.bot import GameBot


class TestBotKit(unittest.TestCase):
    def test_launcher_refuses_unsafe_settings(self):
        with TemporaryDirectory() as folder, patch.object(kit, "ROOT", Path(folder)):
            with self.assertRaisesRegex(SystemExit, "existing test file"):
                kit.check_file(kit.ROOT / "missing-test-config")
            with self.assertRaisesRegex(SystemExit, "live bot"):
                kit.check_file(kit.ROOT / ".env")

            live = kit.ROOT / "data" / ".." / "data" / "coc_bot.sqlite3"
            settings = SimpleNamespace(has_discord_token=True, DISCORD_TOKEN="not-a-real-token", DB_PATH=live)
            with patch.dict(os.environ, {"COC_DB_PATH": str(live)}):
                os.environ.pop("COC_TEST_BOT_ID", None)
                with self.assertRaisesRegex(SystemExit, "COC_TEST_BOT_ID"):
                    kit.check_settings(settings)
                os.environ["COC_TEST_BOT_ID"] = "123"
                for target in (live, live.with_name("coc_journal.sqlite3")):
                    settings.DB_PATH = target
                    os.environ["COC_DB_PATH"] = str(target)
                    with self.assertRaisesRegex(SystemExit, "COC_DB_PATH"):
                        kit.check_settings(settings)

    @unittest.skipUnless(find_spec("discord"), "discord.py not installed")
    def test_wrong_account_closes_before_database_or_sync(self):

        bot = SimpleNamespace(user=SimpleNamespace(id=456), close=AsyncMock(),
                              tree=SimpleNamespace(sync=AsyncMock()))
        with patch.dict(os.environ, {"COC_TEST_BOT_ID": "123"}), self.assertLogs("cocbot", "ERROR") as logs:
            asyncio.run(GameBot.setup_hook(bot))
        bot.close.assert_awaited_once()
        bot.tree.sync.assert_not_called()
        self.assertEqual(len(logs.output), 1)
        self.assertIn("456", logs.output[0])
        self.assertIn("123", logs.output[0])
