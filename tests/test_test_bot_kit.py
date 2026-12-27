"""Offline checks for the separate Discord test application."""
import asyncio
import os
import subprocess
import sys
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
    def test_only_one_launcher_per_file(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "test-file"
            path.touch()
            with kit.exclusive(path):
                with self.assertRaisesRegex(SystemExit, "other test copy"), kit.exclusive(path):
                    self.fail("A second launcher claimed the file")
            with kit.exclusive(path):
                pass  # A stopped test can restart.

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

    def test_later_game_requires_an_independent_test_id(self):
        # Each launch needs a fresh choice of game and import of settings.
        probe = """
import sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path.cwd()))
from scripts import run_test_bot as kit
root = Path(sys.argv[1])
with patch.object(kit.runpy, "run_module") as start:
    try:
        kit.launch(kit.GAMES["im"], root / "settings", root / "data")
    except SystemExit:
        start.assert_not_called()
        raise
    start.assert_called_once_with("apps.im_bot.main", run_name="__main__")
    print("launch stub reached")
"""
        env = {k: v for k, v in os.environ.items() if not k.startswith(("COC_", "IM_", "DISCORD_"))}
        with TemporaryDirectory() as folder:
            path = Path(folder) / "settings"
            path.write_text("DISCORD_TOKEN=offline\nIM_APPLICATION_ID=123\nIM_TEST_BOT_ID=123\n", encoding="utf-8")
            for expected, refusal in (("", "Set IM_TEST_BOT_ID"), ("456", "IM_APPLICATION_ID in the test settings"),
                                      ("123", "")):
                with self.subTest(expected=expected):
                    launch_env = dict(env, IM_TEST_BOT_ID=expected) if expected else env
                    result = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-c", probe, folder],
                                            cwd=kit.ROOT, env=launch_env, capture_output=True,
                                            encoding="utf-8", timeout=15)
                    self.assertEqual(result.returncode, 1 if refusal else 0)
                    if refusal:
                        self.assertTrue(result.stderr.startswith(refusal))
                    else:
                        self.assertEqual(result.stdout.strip(), "launch stub reached")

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
