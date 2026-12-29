"""Set a live Discord bot token without putting it on the command line."""
from __future__ import annotations

import argparse
import getpass
from importlib import import_module
from io import StringIO
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
import warnings

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from dotenv.parser import parse_stream
from engine.launch import same_file, token_bot_id, valid_id
from tools.packages import GAMES


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse normally repeats unexpected arguments, including an accidental paste.
        self.exit(2, self.format_usage())


def read_token(stdin):
    if not sys.stdin.isatty():
        if not stdin:
            raise SystemExit("Use a terminal for hidden input or pass --stdin for a password manager pipe.")
        return sys.stdin.read().strip()
    with warnings.catch_warnings():
        # getpass can otherwise fall back to reading with echo enabled.
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass("Live bot token (hidden): ").strip()


def check_live(path):
    tests = [ROOT / ".env.test", ROOT / "bot.test.settings", *(ROOT / f"{key}.test.settings" for key in GAMES)]
    named = os.getenv("COC_ENV_FILE", "").strip()
    if named:
        tests.append(Path(named))
    if (path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1))
            or any(same_file(path, test) for test in tests)):
        raise SystemExit("Use a regular live settings file separate from all test files and links.")


def updated_settings(path, field, token, bot_id):
    if field == "BOT_APPLICATION_ID" and not path.exists():
        raise SystemExit("Set BOT_APPLICATION_ID in bot.settings first.")
    if not path.exists():
        return ("# Fill in the live application ID from its Discord Developer Portal page.\n"
                f"# {field}=\nDISCORD_TOKEN={token}\n")
    # Keep original newlines, comments, blank lines and multiline values. Use the
    # same grammar as startup, including quoted keys and 'export' assignments.
    text = path.read_bytes().decode("utf-8")
    body = text.removeprefix("\ufeff")
    parts = [text[:len(text) - len(body)]]
    newline = "\r\n" if "\r\n" in body else "\n"
    matched = False
    replaced = False
    for binding in parse_stream(StringIO(body)):
        if binding.error:
            raise SystemExit("Fix the invalid line in the live settings file before setting the token.")
        if binding.key == field:
            if not valid_id(binding.value or ""):
                raise SystemExit(f"Set {field} to the numeric live application ID.")
            matched = True
            if binding.value != bot_id:
                raise SystemExit("Bot ID and application ID differ. Check the live application and token.")
        raw = binding.original.string
        if binding.key != "DISCORD_TOKEN":
            parts.append(raw)
            continue
        # A binding can include leading blank lines.
        parts.append(raw[:len(raw) - len(raw.lstrip())].rstrip(" \t"))
        if not replaced:
            ending = raw[len(raw.rstrip("\r\n")):]
            parts.append(f"DISCORD_TOKEN={token}{ending}")
            replaced = True
    if field == "BOT_APPLICATION_ID" and not matched:
        raise SystemExit("Set BOT_APPLICATION_ID in bot.settings first.")
    if not replaced:
        if body and not body.endswith(("\r", "\n")):
            parts.append(newline)
        parts.append(f"DISCORD_TOKEN={token}{newline}")
    return "".join(parts)


def install(path, text):
    # The temporary file is private from creation and matches the settings ignore rule.
    temp = None
    try:
        with NamedTemporaryFile(dir=path.parent, suffix=".settings", delete=False) as stream:
            temp = Path(stream.name)
            if os.name == "posix":
                os.fchmod(stream.fileno(), 0o600)
            stream.write(text.encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    except BaseException as exc:
        # A signal may arrive just after the OS has completed the rename.
        if isinstance(exc, KeyboardInterrupt) and temp is not None and not temp.exists():
            raise SystemExit("Interrupted during replacement. Verify the live settings before restarting.") from None
        if temp is not None:
            temp.unlink(missing_ok=True)
        if isinstance(exc, KeyboardInterrupt):
            raise SystemExit("Write interrupted. The previous live settings file is intact.") from None
        raise


def main(argv=None):
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("game", choices=(*GAMES, "universal"))
    parser.add_argument("--stdin", action="store_true", help="read from a password manager pipe")
    args = parser.parse_args(argv)
    if args.game == "universal":
        if not valid_id(os.environ.get("BOT_TEST_BOT_ID", "")):
            raise SystemExit("Set BOT_TEST_BOT_ID first to exclude the test application.")
        field, path = "BOT_APPLICATION_ID", ROOT / "bot.settings"
    else:
        game = GAMES[args.game]
        field = import_module(game.description).GAME.env_prefix + "APPLICATION_ID"
        path = ROOT / game.settings
    try:
        check_live(path)
        token = read_token(args.stdin)
        bot_id = token_bot_id(token)
        if not bot_id or not re.fullmatch(r"[A-Za-z0-9_-]+={0,2}\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", token):
            raise SystemExit("Enter the complete Discord bot token from the live application's Bot page.")
        if any(name.endswith("_TEST_BOT_ID") and os.environ[name].strip() == bot_id for name in os.environ):
            raise SystemExit("This token belongs to a test bot. Use the live application's bot token.")
        check_live(path)
        install(path, updated_settings(path, field, token, bot_id))
    except (EOFError, KeyboardInterrupt, getpass.GetPassWarning):
        raise SystemExit("Token input cancelled or hidden input unavailable. Use a terminal or --stdin.") from None
    except (OSError, ValueError, RuntimeError):
        raise SystemExit("Could not read input or update live settings. Check permissions and UTF-8 encoding.") from None
    print(f"Restart the {args.game} service.")


if __name__ == "__main__":
    main()
