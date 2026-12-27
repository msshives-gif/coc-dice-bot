"""Start the separate Discord test application. See docs/TEST_BOT.md."""
from __future__ import annotations

import argparse
from dataclasses import replace
from importlib import import_module
import os
import runpy
import sqlite3
import sys
from contextlib import closing, contextmanager, ExitStack
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from tools.packages import DEFAULT, FIRST, GAMES
from engine.launch import RESERVED, names_original, os_path, same_file, token_bot_id, valid_id  # noqa: E402

TEST_DATABASE_ID = 0x434F4354  # "COCT" in SQLite's application_id header field
LOCK_REFUSAL = "Cannot lock the test settings. Stop the other test copy first."
TEST_ENCODING = "Check that .env.test or the file named by COC_ENV_FILE is readable UTF-8."


def render(key, **values):
    # The original kit's translated messages require its game to be selected.
    from engine.text.i18n import render as message
    return message(key, **values)


def test_file() -> Path:
    return os_path(Path(os.getenv("COC_ENV_FILE", "").strip() or ROOT / ".env.test")).absolute()


def check_file(path: Path, *, missing=None) -> None:
    path = os_path(path)
    try:
        if any(names_original(path, ROOT / game.settings) or same_file(path, ROOT / game.settings)
               for game in GAMES.values()):
            if missing is not None:
                raise SystemExit("Use a separate test file, never a live settings file.")
            raise SystemExit(render("kit_live_file"))
        if path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1:
            return
    except (OSError, RuntimeError, ValueError):
        pass
    raise SystemExit(missing or render("kit_missing"))


def safe_token(token):
    # Never hand control characters or non-ASCII data to an HTTP header.
    return token.isascii() and token.isprintable() and not any(c.isspace() for c in token)


def check_settings(settings) -> None:
    if not settings.has_discord_token:
        raise SystemExit(render("kit_token"))
    expected = os.getenv("COC_TEST_BOT_ID", "")
    if not valid_id(expected):
        raise SystemExit(render("kit_id"))
    actual = token_bot_id(settings.DISCORD_TOKEN)
    if actual is None:
        raise SystemExit("Cannot read the bot ID from DISCORD_TOKEN. Check .env.test or the file named by COC_ENV_FILE.")
    if not safe_token(settings.DISCORD_TOKEN):
        raise SystemExit("Use a single-line Discord test bot token without spaces.")
    if actual != expected:
        raise SystemExit(render("sfc_token_other_bot", actual=actual, expected=expected))
    path = settings.DB_PATH
    if not os.getenv("COC_DB_PATH", "").strip() or str(path).lower().startswith(("file:", ":memory:")):
        raise SystemExit(render("kit_db"))
    try:
        if any(same_file(path, ROOT / RESERVED.data_dir / name)
               for name in ("coc_bot.sqlite3", "coc_journal.sqlite3")):
            raise SystemExit(render("kit_db"))
        prepare_database(path)
    except (OSError, RuntimeError, sqlite3.Error):
        raise SystemExit(render("kit_db")) from None


def prepare_database(path: Path) -> None:
    """A live DB can have a custom name in .env, which we never load. Only tag files we create."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.touch(mode=0o600, exist_ok=False)
    except FileExistsError:
        # No journal recovery or side files, even if this is an active production database.
        uri = path.resolve().as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            if db.execute("PRAGMA application_id").fetchone()[0] != TEST_DATABASE_ID:
                raise SystemExit(render("kit_unmarked"))
    else:
        with closing(sqlite3.connect(path)) as db:
            db.execute(f"PRAGMA application_id = {TEST_DATABASE_ID}")


@contextmanager
def exclusive(path):
    """Hold an OS lock until the launcher exits, including on a crash."""
    with path.open(encoding="utf-8") as stream:
        try:
            if os.name == "nt":
                import msvcrt
                # Windows locks block reads. Lock one byte well beyond the settings.
                stream.seek(1 << 30)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                stream.seek(0)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SystemExit(LOCK_REFUSAL) from None
        yield stream


@contextmanager
def application_lock():
    # Keep one stable inode even when a settings file is absent or replaced.
    # The OS releases the lock on exit. Never unlink it between launches.
    path = ROOT / ".test-bot.lock"
    if path.is_symlink():  # A dangling link would otherwise be created through on Windows.
        raise SystemExit("Use a regular, unlinked .test-bot.lock in the test checkout.")
    try:
        path.touch(mode=0o600, exist_ok=False)
    except FileExistsError:
        if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
            raise SystemExit("Use a regular, unlinked .test-bot.lock in the test checkout.")
    except OSError:
        raise SystemExit("Allow the test launcher to create .test-bot.lock in the test checkout.") from None
    with exclusive(path):
        yield


def shared_token(path, locks, expected=None):
    # Config has already required python-dotenv. Never load other settings or expand variables.
    from dotenv import dotenv_values

    missing = ("Create .env.test or point COC_ENV_FILE at a regular, unlinked test file "
               "containing the test bot's DISCORD_TOKEN.")
    check_file(path, missing=missing)
    try:
        stream = locks.enter_context(exclusive(path))
        check_file(path, missing=missing)
        if not os.path.samestat(os.fstat(stream.fileno()), path.stat()):
            raise SystemExit("The shared test file changed. Stop editing it and try again.")
        token = dotenv_values(stream=stream, interpolate=False).get("DISCORD_TOKEN")
    except (OSError, UnicodeError, ValueError):
        raise SystemExit(TEST_ENCODING) from None
    if not token or not token.strip():
        raise SystemExit("Set DISCORD_TOKEN to the test bot's token in .env.test or the file named by COC_ENV_FILE.")
    actual = token_bot_id(token)
    if "${" in token or not safe_token(token) or actual is None:
        raise SystemExit("Set DISCORD_TOKEN directly to a valid test bot token in .env.test "
                         "or the file named by COC_ENV_FILE.")
    if expected is not None and actual != expected:
        raise SystemExit("Use a test token that matches the environment's test bot ID. "
                         "Check DISCORD_TOKEN in .env.test or the file named by COC_ENV_FILE.")
    return token


def original(path):
    # An inherited path would win over the test file and also be used by a normal launch.
    if "COC_DB_PATH" in os.environ:
        raise SystemExit(render("kit_inherited_db"))
    os.environ["COC_ENV_FILE"] = str(path.resolve())
    os.chdir(ROOT)
    # Config loads the file at import. Nothing importing config may run before the checks above.
    try:
        from engine.config import settings
    except UnicodeError:
        raise SystemExit(TEST_ENCODING) from None
    check_settings(settings)
    os.environ["COC_NEW_DATABASE"] = str(settings.DB_PATH.resolve())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", choices=GAMES, default=DEFAULT)
    launch(parser.parse_args().game)


def launch(key):
    with application_lock():
        _launch(key)


def _launch(key):
    game = GAMES[key]
    if game == FIRST:
        game.choose()
        path = test_file()
        check_file(path)
        data = None
    else:
        path = ROOT / f"{key}.test.settings"
        data = ROOT / f"{key}-test-data"
        check_file(path, missing=f"Create a separate test settings file at {path}.")
        if data.resolve() != data:
            raise SystemExit(f"Use a separate test data directory at {data}.")
    if "DISCORD_TOKEN" in os.environ:
        raise SystemExit("Clear DISCORD_TOKEN from the environment before launching a test bot.")
    with exclusive(path), ExitStack() as locks:
        if game == FIRST:
            original(path)
        else:
            shared = test_file()  # Resolve a relative override before changing directories.
            os.chdir(ROOT)
            description = import_module(game.description)
            prefix = description.GAME.env_prefix
            field = prefix + "TEST_BOT_ID"
            expected = os.getenv(field, "")
            if not valid_id(expected):
                raise SystemExit(f"Set {field} in the environment to the test application's numeric bot ID.")
            # Check the same settings the launcher will use. Config validates the
            # file's application ID against the token and confines the database.
            description.GAME = replace(description.GAME, env_file=str(path), data_dir=str(data),
                                       test_token=lambda: shared_token(shared, locks, expected),
                                       db_default=str(data / "test.sqlite3"))
            game.choose()
            from engine.config import database_path, settings
            if settings.APPLICATION_ID != expected:
                raise SystemExit(f"{prefix}APPLICATION_ID in the test settings does not match {field}.")
            if not safe_token(settings.DISCORD_TOKEN):
                raise SystemExit("Use a single-line Discord test bot token without spaces.")
            database_path(str(settings.DB_PATH))
        runpy.run_module(game.launcher, run_name="__main__")


if __name__ == "__main__":
    main()
