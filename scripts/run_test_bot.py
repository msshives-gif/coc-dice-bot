"""Start the separate Discord test application. See docs/TEST_BOT.md."""
from __future__ import annotations

import argparse
from dataclasses import replace
from functools import partial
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
from engine import instance
from engine.instance import exclusive
from engine.launch import RESERVED, names_original, os_path, same_file, token_bot_id, valid_id  # noqa: E402

TEST_DATABASE_ID = 0x434F4354  # "COCT" in SQLite's application_id header field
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
        live = [ROOT / item.settings for item in GAMES.values()] + [ROOT / "bot.settings"]
        if any(names_original(path, other) or same_file(path, other) for other in live):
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


def check_settings(settings, *, prepare=True) -> None:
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
        raise SystemExit("Use a test token that matches the test application.")
    path = settings.DB_PATH
    if not os.getenv("COC_DB_PATH", "").strip() or str(path).lower().startswith(("file:", ":memory:")):
        raise SystemExit(render("kit_db"))
    try:
        if any(same_file(path, ROOT / RESERVED.data_dir / name)
               for name in ("coc_bot.sqlite3", "coc_journal.sqlite3")):
            raise SystemExit(render("kit_db"))
        if prepare:
            prepare_database(path)
    except (OSError, RuntimeError, sqlite3.Error):
        raise SystemExit(render("kit_db")) from None


def prepare_database(path: Path, *, unmarked=None) -> None:
    """A live DB can have a custom name in .env, which we never load. Only tag files we create."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.touch(mode=0o600, exist_ok=False)
    except FileExistsError:
        # No journal recovery or side files, even if this is an active production database.
        uri = path.resolve().as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            if db.execute("PRAGMA application_id").fetchone()[0] != TEST_DATABASE_ID:
                raise SystemExit(unmarked or render("kit_unmarked"))
    else:
        with closing(sqlite3.connect(path)) as db:
            db.execute(f"PRAGMA application_id = {TEST_DATABASE_ID}")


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


def shared_token(path, locks, expected=None, *, database=None):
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
        values = dotenv_values(stream=stream, interpolate=False)
        token = values.get("DISCORD_TOKEN")
        if database is not None:
            database["COC_DB_PATH"] = values.get("COC_DB_PATH") or ""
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
    check_settings(settings, prepare=False)
    os.environ["COC_NEW_DATABASE"] = str(settings.DB_PATH.resolve())
    return partial(check_settings, settings)


TEST_ID = "BOT_TEST_BOT_ID"
TEST_LEGACY = "mosh"
TEST_STORE = "bot-test-data/bot.sqlite3"


def check_separate(application):
    """Look only in this checkout, under the test launch lock, without creating a store."""
    store = ROOT / TEST_STORE
    try:
        if store.resolve() != store or store.is_symlink():
            raise SystemExit("Use an unlinked test bot store before starting a separate game.")
        if store.exists():
            if not store.is_file() or store.stat().st_nlink != 1:
                raise SystemExit("Use an unlinked test bot store before starting a separate game.")
            with closing(sqlite3.connect(store.as_uri() + "?mode=ro", uri=True, timeout=0.2)) as db:
                version, = db.execute("PRAGMA user_version").fetchone()
                marked = db.execute("PRAGMA application_id").fetchone() == (TEST_DATABASE_ID,)
                # A failed legacy game need not have recorded its controls.
                # Even a pending or removed publication identifies this application.
                if version == 0 and marked and not db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
                    tables = ()  # Interrupted between marking the test file and creating the schema.
                elif version in (1, 2):
                    tables = ("legacy",) if version == 1 else ("legacy", "published", "known_roots")
                else:
                    raise SystemExit("Unexpected test bot store. Check the installation before a separate start.")
                if any(db.execute(f"SELECT 1 FROM {table} WHERE application_id=? LIMIT 1",
                                  (application,)).fetchone() for table in tables):
                    raise SystemExit("This test application has run as a universal bot. A separate start "
                                     "would restore global commands and cause duplicates. "
                                     "Use scripts/run_test_bot.py --universal instead.")
    except (OSError, RuntimeError, sqlite3.Error):
        raise SystemExit("Cannot check the test bot store. Check the installation before a separate start. "
                         "Use scripts/run_test_bot.py --universal for a universal bot.") from None
    print("WARNING: This checkout cannot rule out a universal start elsewhere. A separate start uploads "
          "global commands and can cause duplicates. For a universal test application use "
          "scripts/run_test_bot.py --universal instead.", file=sys.stderr, flush=True)


class TestInstallation:
    def start(self, run):
        from engine import config

        expected = os.getenv(TEST_ID, "")
        if not valid_id(expected) or "DISCORD_TOKEN" in os.environ or "COC_DB_PATH" in os.environ:
            raise SystemExit("Set the test application ID and clear inherited settings.")
        shared = test_file()
        os.chdir(ROOT)
        path = ROOT / "bot.test.settings"
        store = ROOT / TEST_STORE
        with instance.hold(expected, "apps.universal.main", ROOT), application_lock(), ExitStack() as locks:
            check_file(path, missing="Create bot.test.settings.")
            stream = locks.enter_context(exclusive(path))
            database = {}
            token = shared_token(shared, locks, expected, database=database)
            values = config.read_universal(path, test_token=token)
            if (not os.path.samestat(os.fstat(stream.fileno()), path.stat())
                    or values["BOT_APPLICATION_ID"] != expected or values.get("BOT_LEGACY_GAME") != TEST_LEGACY):
                raise SystemExit("Check the test identity and legacy game.")
            if values.keys() - {"BOT_APPLICATION_ID", "BOT_LEGACY_GAME", "GAMES", "DISCORD_TOKEN",
                                "BOT_AUTOCOMPLETE_TYPES"}:
                raise SystemExit("Only test installation keys are allowed.")
            self.shared = shared
            self.paths = {k: ROOT / f"{k}-test-data/test.sqlite3" for k in GAMES if k != DEFAULT}
            first = database["COC_DB_PATH"]
            if (not first.strip() or first.lower().startswith(("file:", ":memory:"))
                    or first.lower().endswith(config._SIDECARS)):
                raise SystemExit("Choose the first game's test database.")
            self.paths[DEFAULT] = os_path(ROOT / first)
            for key, target in self.paths.items():
                values[key.upper() + "_DB_PATH"] = str(target)
            self._paths(store)
            return run(values, path, store, test=self)

    def _paths(self, store):
        from engine import config

        self.live = [ROOT / "bot.settings", ROOT / "bot-data/bot.sqlite3", ROOT / "data/coc_bot.sqlite3"]
        for item in GAMES.values():
            self.live.append(ROOT / item.data / item.data_files[0])
        # A first-game override must never use another game's file or its journal,
        # including when that game is absent or fails preflight.
        taken = set()
        for path in (store, *self.paths.values()):
            if path != store and any(names_original(path, live) for live in self.live):
                raise SystemExit("Use separate test paths.")
            for suffix in ("", *config._SIDECARS):
                member = Path(str(path) + suffix)
                if member in taken or any(same_file(member, live) for live in self.live):
                    raise SystemExit("Use separate test paths.")
                taken.add(member)
                if (member.resolve() != member or member.is_symlink()
                        or (member.exists() and (not member.is_file() or member.stat().st_nlink != 1))):
                    raise SystemExit("Use unlinked test paths.")
        if any(self.paths[DEFAULT].is_relative_to(ROOT / folder)
               for folder in ("bot-data", *(g.data for g in GAMES.values() if g != FIRST))):
            raise SystemExit("Keep the first test database out of live data folders.")

    def descriptions(self, loads):
        def load(key):
            game = loads[key]()
            if key == DEFAULT:
                return game
            return replace(game, data_dir=str(self.paths[key].parent), db_default=str(self.paths[key]))

        return {k: partial(load, k) for k in loads}

    def check(self, bot, path):
        from engine import config

        games = [item.game for item in bot._prepared.values()]
        config.check_distinct(games, bot_settings=path, bot_store=bot.store.path,
                              game_settings={k: ROOT / g.settings for k, g in GAMES.items()},
                              live_paths=self.live, test_paths=[self.shared],
                              content_files=[p for item in bot._prepared.values() for p in item.content])

        def mark():
            if DEFAULT in bot._prepared:
                prepare_database(self.paths[DEFAULT], unmarked="Use the marked first-game test database.")
                os.environ["COC_NEW_DATABASE"] = str(self.paths[DEFAULT])
            prepare_database(bot.store.path, unmarked="Use a marked test bot store.")

        return mark


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--game", choices=GAMES, default=DEFAULT)
    group.add_argument("--universal", action="store_true")
    args = parser.parse_args()
    if args.universal:
        from apps.universal import main as universal
        raise SystemExit(universal.main(test=TestInstallation()))
    try:
        launch(args.game)
    except instance.Held as error:
        print(error, file=sys.stderr)
        raise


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
            prepare = original(path)
            expected = os.environ["COC_TEST_BOT_ID"]
        else:
            prepare = None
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
        check_separate(expected)
        with instance.test_launch(game.launcher, prepare):
            runpy.run_module(game.launcher, run_name="__main__")


if __name__ == "__main__":
    main()
