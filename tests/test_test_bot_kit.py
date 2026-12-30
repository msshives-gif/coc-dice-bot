"""Offline checks for the separate Discord test application."""
import asyncio
import base64
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from io import StringIO
import os
import subprocess
import sys
import time
import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from scripts import run_test_bot as kit, set_token

if find_spec("discord"):
    from engine.discord.bot import GameBot


def invented(bot):
    return base64.urlsafe_b64encode(bot.encode()).decode().rstrip("=") + ".fake00." + "x" * 38


class TestBotKit(unittest.TestCase):
    def test_one_test_application_across_games_and_token_sources(self):
        # The holder loads synthetic settings in a fresh interpreter. Only
        # its Discord entry point is stubbed. Closing stdin releases it immediately.
        holder = """
import sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from scripts import run_test_bot as kit
kit.ROOT = Path(sys.argv[1])
def hold(module, run_name):
    (kit.ROOT / "ready").touch()
    sys.stdin.read(1)
kit.runpy.run_module = hold
kit.launch(sys.argv[2])
"""
        modes = [("coc", "first"), ("im", "shared"), ("mosh", "shared"), ("im", "own"), ("mosh", "own")]
        token_line = f"DISCORD_TOKEN={invented('123')}\n"

        def configure(root, key, source):
            if key != "coc":
                text = f"{key.upper()}_APPLICATION_ID=123\n" + (token_line if source == "own" else "")
                (root / f"{key}.test.settings").write_text(text, encoding="utf-8")

        for first in modes:
            with self.subTest(holder=first), TemporaryDirectory() as folder:
                root = Path(folder).resolve()
                shared = root / "shared"
                shared.write_text(token_line + "COC_TEST_BOT_ID=123\nCOC_DB_PATH=test.db\n", encoding="utf-8")
                configure(root, *first)
                env = {k: v for k, v in os.environ.items() if not k.startswith(("COC_", "IM_", "MOSH_", "DISCORD_"))}
                env.update(COC_ENV_FILE=str(shared), IM_TEST_BOT_ID="123", MOSH_TEST_BOT_ID="123")
                args = [sys.executable, "-I", "-B", "-X", "utf8", "-c", holder, str(root), first[0]]
                with subprocess.Popen(args, cwd=kit.ROOT, env=env, stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as child:
                    try:
                        deadline = time.monotonic() + 10
                        while not (root / "ready").exists():
                            self.assertIsNone(child.poll(), "holder stopped before reaching the stub")
                            self.assertLess(time.monotonic(), deadline, "holder never reached the stub")
                            time.sleep(0.01)
                        with patch.object(kit, "ROOT", root), patch.dict(os.environ, env, clear=True), \
                                patch.object(kit.runpy, "run_module") as start:
                            for second in modes:
                                if first[0] == second[0] and first != second:
                                    continue  # A running game's own settings stay in place.
                                with self.subTest(contender=second):
                                    if first != second:
                                        configure(root, *second)
                                    with self.assertRaisesRegex(SystemExit, "Stop the other copy first"):
                                        kit.launch(second[0])
                                    start.assert_not_called()
                    finally:
                        try:
                            output, _ = child.communicate(timeout=5)
                        except subprocess.TimeoutExpired:
                            child.kill()
                            child.wait(timeout=5)
                            raise
                self.assertEqual(child.returncode, 0)
                self.assertNotIn(b"fake00", output)

    def test_only_one_launcher_per_file(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "test-file"
            path.touch()
            with kit.exclusive(path):
                with self.assertRaisesRegex(SystemExit, "other copy"), kit.exclusive(path):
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
            settings = SimpleNamespace(has_discord_token=True, DISCORD_TOKEN=invented("123"), DB_PATH=live)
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

    def probe(self, root, expected="123", refusal="", shared="shared"):
        # Each launch needs a fresh choice of game and import of settings.
        probe = """
import sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from scripts import run_test_bot as kit
root = Path(sys.argv[1])
kit.ROOT = root
sys.argv = ["run_test_bot.py", "--game", "im"]

def start(module, run_name):
    assert (module, run_name) == ("apps.im_bot.main", "__main__")
    from engine.config import settings
    from engine.launch import token_bot_id
    assert token_bot_id(settings.DISCORD_TOKEN) == "123"
    assert settings.DB_PATH == root / "im-test-data" / "test.sqlite3"
    if "DISCORD_TOKEN" not in (root / "im.test.settings").read_text(encoding="utf-8"):
        try:
            with kit.exclusive(root / "shared"):
                raise AssertionError("shared test token was not locked")
        except SystemExit as exc:
            assert "other copy" in str(exc)
    print("launch stub reached")

kit.runpy.run_module = start
kit.main()
"""
        env = {k: v for k, v in os.environ.items() if not k.startswith(("COC_", "IM_", "DISCORD_"))}
        env["COC_ENV_FILE"] = str(root / shared)
        if expected:
            env["IM_TEST_BOT_ID"] = expected
        result = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-c", probe, str(root)],
                                cwd=kit.ROOT, env=env, capture_output=True, encoding="utf-8", timeout=15)
        self.assertNotIn("fake00", result.stdout + result.stderr)
        self.assertEqual(result.returncode, 1 if refusal else 0, result.stderr)
        if refusal:
            self.assertEqual(result.stdout, "")
            self.assertTrue(result.stderr.startswith(refusal), result.stderr)
        else:
            self.assertEqual(result.stdout.strip(), "launch stub reached")

    def test_later_game_requires_an_independent_test_id(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "im.test.settings"
            path.write_text(f"DISCORD_TOKEN={invented('123')}\nIM_APPLICATION_ID=123\nIM_TEST_BOT_ID=123\n", encoding="utf-8")
            for expected, refusal in (("", "Set IM_TEST_BOT_ID"), ("456", "IM_APPLICATION_ID in the test settings"),
                                      ("123", "")):
                with self.subTest(expected=expected):
                    self.probe(path.parent, expected, refusal)

    def test_only_the_token_is_shared(self):
        from engine.storage.bot_store import BotStore

        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            local = root / "im.test.settings"
            local.write_bytes(b"IM_APPLICATION_ID=123\n")
            (root / "shared").write_text(f"DISCORD_TOKEN={invented('123')}\nIM_DB_PATH=wrong\n", encoding="utf-8")
            self.probe(root)
            self.assertEqual(local.read_bytes(), b"IM_APPLICATION_ID=123\n")
            store = BotStore(root / kit.TEST_STORE)
            kit.prepare_database(store.path)
            with patch.object(kit, "ROOT", root), redirect_stderr(StringIO()) as warning:
                kit.check_separate("123")
            self.assertIn("--universal", warning.getvalue())
            store.initialize()
            store.record_legacy("123", "mosh", "fixture")
            self.probe(root, refusal="This test application has run as a universal bot")
            with patch.object(kit, "ROOT", root), redirect_stderr(StringIO()) as warning:
                kit.check_separate("456")
            self.assertIn("--universal", warning.getvalue())

    def test_local_token_wins(self):
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root / "im.test.settings").write_text(f"IM_APPLICATION_ID=123\nDISCORD_TOKEN={invented('123')}\n",
                                                   encoding="utf-8")
            (root / "shared").write_text(f"DISCORD_TOKEN={invented('456')}\n", encoding="utf-8")
            self.probe(root)

    def test_live_settings_cannot_supply_a_shared_token(self):
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root / "im.test.settings").write_text("IM_APPLICATION_ID=123\n", encoding="utf-8")
            (root / "mosh.settings").write_text(f"DISCORD_TOKEN={invented('123')}\n", encoding="utf-8")
            self.probe(root, shared="mosh.settings", refusal="Use a separate test file")

    def test_refusals_keep_tokens_private(self):
        with TemporaryDirectory() as folder, patch.object(set_token, "ROOT", Path(folder)):
            root = Path(folder).resolve()
            (root / "im.test.settings").write_text("IM_APPLICATION_ID=123\n", encoding="utf-8")
            shared = root / "shared"
            with ExitStack() as locks, self.assertRaisesRegex(SystemExit, "Create .env.test"):
                kit.shared_token(shared, locks)
            shared.write_text("COC_TEST_BOT_ID=123\n", encoding="utf-8")
            with ExitStack() as locks, self.assertRaisesRegex(SystemExit, "Set DISCORD_TOKEN"):
                kit.shared_token(shared, locks)
            shared.write_text(f"DISCORD_TOKEN={invented('456')}\n", encoding="utf-8")
            self.probe(root, refusal="Use a test token")
            live = root / "im.settings"
            live.write_bytes(b"IM_APPLICATION_ID=123\n")
            output = StringIO()
            with redirect_stdout(output), redirect_stderr(output), patch.object(sys, "stdin", StringIO(invented("456"))):
                with self.assertRaisesRegex(SystemExit, "differ") as refusal:
                    set_token.main(["im", "--stdin"])
            self.assertNotIn("fake00", output.getvalue() + str(refusal.exception))
            self.assertEqual(live.read_bytes(), b"IM_APPLICATION_ID=123\n")

    def test_live_setup_refuses_another_games_test_identity(self):
        with TemporaryDirectory() as folder, patch.object(set_token, "ROOT", Path(folder)), \
                patch.dict(os.environ, {"MOSH_TEST_BOT_ID": "123"}), \
                patch.object(sys, "stdin", StringIO(invented("123"))):
            output = StringIO()
            with redirect_stdout(output), redirect_stderr(output), self.assertRaisesRegex(SystemExit, "test bot") as refusal:
                set_token.main(["im", "--stdin"])
            self.assertNotIn("fake00", output.getvalue() + str(refusal.exception))
            self.assertFalse((Path(folder) / "im.settings").exists())

    def test_live_rotation_is_atomic_and_keeps_other_lines(self):
        with TemporaryDirectory() as folder, patch.object(set_token, "ROOT", Path(folder)):
            live = Path(folder) / "mosh.settings"
            before = b"# installation\r\nMOSH_APPLICATION_ID=123\r\n"
            after = b"\r\nMOSH_CONTENT_FILE=local"
            old = invented("123").replace("x", "y")
            live.write_bytes(before + f"DISCORD_TOKEN={old}\r\n".encode() + after)
            original = live.read_bytes()
            output = StringIO()
            with redirect_stdout(output), redirect_stderr(output):
                with patch.object(sys, "stdin", StringIO(invented("123"))), patch.object(os, "replace", side_effect=OSError):
                    with self.assertRaises(SystemExit):
                        set_token.main(["mosh", "--stdin"])
                self.assertEqual(live.read_bytes(), original)
                self.assertEqual(list(live.parent.iterdir()), [live])
                with patch.object(sys, "stdin", StringIO(" " + invented("123") + "\n")):
                    set_token.main(["mosh", "--stdin"])
            self.assertEqual(live.read_bytes(), before + f"DISCORD_TOKEN={invented('123')}\r\n".encode() + after)
            self.assertNotIn("123", output.getvalue())
            self.assertNotIn("fake00", output.getvalue())
            if os.name == "posix":
                self.assertEqual(live.stat().st_mode & 0o777, 0o600)

    @unittest.skipUnless(find_spec("discord"), "discord.py not installed")
    def test_wrong_account_closes_before_database_or_sync(self):

        bot = SimpleNamespace(user=SimpleNamespace(id=456), close=AsyncMock(),
                              tree=SimpleNamespace(sync=AsyncMock()))
        with patch.dict(os.environ, {"COC_TEST_BOT_ID": "123"}), self.assertLogs("cocbot", "ERROR") as logs:
            asyncio.run(GameBot.setup_hook(bot))
        bot.close.assert_awaited_once()
        bot.tree.sync.assert_not_called()
        self.assertEqual(len(logs.output), 1)
        self.assertIn("differs from the test application", logs.output[0])
        self.assertNotIn("456", logs.output[0])
        self.assertNotIn("123", logs.output[0])
