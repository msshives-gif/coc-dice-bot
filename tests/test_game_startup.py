"""Game selection must precede import-time labels and settings in a new interpreter."""
import asyncio
import logging
import os
import sqlite3
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest

from engine.discord import bot as main, post_views
from cocbot import coc
from engine import config
from engine.bootstrap import bootstrap
from engine.game import Commands, Game, Schema, Texts
from cocbot.bug_reports import issue_link
from engine.storage import connection, migrate as runner
from engine.storage.connection import connect
from engine import launch
from tests.helpers import fresh_db

GREETINGS = {"hello": ("Welcome",)}


@pytest.fixture
def tmp_path():
    """A folder of this test's own, as the other test files make theirs (not pytest's shared temporary root)."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        yield Path(folder).resolve()


@pytest.mark.parametrize("isolated", [True, False], ids=["engine-only", "with-package-offer"])
def test_separate_game(tmp_path, isolated):
    db = tmp_path / "table.db"
    settings = tmp_path / "settings"
    (tmp_path / "experience_packages.json").write_text('{"schema":1,"packages":[]}', encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("COC_", "GREET_", "DISCORD_"))}
    env.update(COC_ENV_FILE=str(tmp_path / "must-not-load"), PYTHONIOENCODING="utf-8",
               DISCORD_GUILD_ID="888", GREET_DISCORD_GUILD_ID="777", GREET_APPLICATION_ID="456",
               GREET_DB_PATH=str(tmp_path / "inherited.db"), GREET_DEFAULT_RULESET="inherited",
               GREET_SHEETS_DIR=str(tmp_path / "inherited"), GREET_ISSUES_URL="inherited")

    settings.write_text(f"GREET_DB_PATH={db}\nGREET_DISCORD_GUILD_ID=987\n"
                        "GREET_APPLICATION_ID=123\nDISCORD_TOKEN=offline\n", encoding="utf-8")
    (tmp_path / "001_greetings.sql").write_text("CREATE TABLE greetings(message TEXT)", encoding="utf-8")
    # Running the file directly bypasses tests/__init__.py and its offer of the first game.
    launcher = ["-I", "tests/startup_game.py"] if isolated else ["-m", "tests.startup_game"]
    run = subprocess.run([sys.executable, "-B", *launcher, str(tmp_path)],
                         cwd=Path(__file__).resolve().parents[1], env=env,
                         capture_output=True, encoding="utf-8", timeout=30)
    assert run.returncode == 0, run.stderr
    before = db.read_bytes()
    with closing(connect(db)) as conn, pytest.raises(SystemExit, match="Wrong database for Call of Cthulhu"):
        bootstrap(conn)
    assert db.read_bytes() == before


@pytest.fixture
def game(monkeypatch, tmp_path):
    game = Game(key="greetings", title="Greetings", env_prefix="GREET_", env_file=str(tmp_path / "settings"),
                data_dir=str(tmp_path), db_default=str(tmp_path / "book.db"), first_migration="001_greetings.sql",
                variants={"plain": "hello"}, default_variant="plain", roles={}, adjust_digits=2,
                schema=Schema((str(tmp_path),)), load_content=None, commands=Commands((), ()),
                texts=Texts({"xx": "Table"}, f"{__name__}:GREETINGS"))
    monkeypatch.setattr(config, "RESERVED", launch.RESERVED._replace(env_file="original.settings"))
    monkeypatch.setattr(config, "GAME", game)
    monkeypatch.setattr(config, "PREFIX", game.env_prefix)
    monkeypatch.delenv("DISCORD_TOKEN", raising=False)
    monkeypatch.delenv("COC_DB_PATH", raising=False)
    return game


def test_kept_button_without_questions(game, monkeypatch):
    monkeypatch.setattr(post_views, "GAME", game)
    button = SimpleNamespace(disabled=False, keep_on_timeout=lambda: True)
    view = SimpleNamespace(children=[button], message=SimpleNamespace(edit=AsyncMock()))
    asyncio.run(post_views.drop_buttons(view))
    view.message.edit.assert_not_awaited()
    button.disabled = True
    asyncio.run(post_views.drop_buttons(view))
    view.message.edit.assert_awaited_once_with(view=None)


def test_first_install_owns_reserved_names(game, monkeypatch):
    owner = coc.GAME
    assert owner.first_install
    packages = (owner.texts.entries.split(".")[0], ".".join(owner.commands.groups[0].split(".")[:2]))
    assert launch.RESERVED == (owner.env_file, owner.data_dir, owner.env_prefix, owner.first_migration, packages)
    monkeypatch.setattr(launch, "_game", None)
    for select in (launch.choose, launch.offer):
        with pytest.raises(SystemExit, match="first installation"):
            select(replace(owner, key=game.key))
    with pytest.raises(SystemExit, match="settings prefix"):
        launch.choose(replace(game, env_prefix=owner.env_prefix))
    with pytest.raises(SystemExit, match="distinct first migration"):
        launch.choose(replace(game, first_migration=owner.first_migration.upper()))
    for name in ("folder/001_other.sql", r"folder\001_other.sql", "001_core_schema.sql."):
        with pytest.raises(SystemExit, match="plain first migration filename"):
            launch.choose(replace(game, first_migration=name))
    assert launch.current() is owner
    with pytest.raises(RuntimeError, match="Choose the game before importing"):
        launch.choose(game)


def test_reserved_targets_before_choice(game, monkeypatch):
    monkeypatch.setattr(launch, "_game", None)
    for field, value, broken in (
        ("texts.entries", "cocbot:entries", replace(game, texts=replace(game.texts, entries="cocbot:entries"))),
        ("commands.free[1]", "apps.discord_bot.extra:register", replace(game, commands=Commands(
            (), ("other:register", "apps.discord_bot.extra:register")))),
        ("loggers", "cocbot.coc:LOGGERS", replace(game, loggers="cocbot.coc:LOGGERS")),
    ):
        with pytest.raises(SystemExit) as stop:
            launch.choose(broken)
        assert str(stop.value) == f"Greetings field {field} = {value!r} names a first-installation package."
    # Choosing inspects module boundaries without importing another game's code.
    launch.choose(replace(game, issue_link="cocbot_extra:link", loggers="apps.discord_bot_extra:logs"))


def test_choose_once_before_imports(game, monkeypatch):
    monkeypatch.setattr(launch, "_game", None)
    monkeypatch.setattr(launch, "_offered", None)
    with pytest.raises(SystemExit, match="No game chosen"):
        launch.current()
    launch.offer(coc.GAME)
    launch.offer(coc.GAME)
    with pytest.raises(SystemExit, match=r"Greetings must call choose\(game\)"):
        launch.offer(game)
    launch.choose(game)
    launch.choose(game)
    launch.offer(coc.GAME)
    with pytest.raises(RuntimeError, match="Choose the game before importing"):
        launch.choose(coc.GAME)
    assert launch.current() is game


def test_first_read_during_choice(game, monkeypatch):
    monkeypatch.setattr(launch, "_game", None)
    launch.offer(coc.GAME)
    checking, read_done = Event(), Event()

    class Prefix(str):
        def casefold(self):
            # Give a concurrent reader a chance to take the offer during validation.
            checking.set()
            read_done.wait(0.05)
            return super().casefold()

    game = replace(game, env_prefix=Prefix(game.env_prefix))
    with ThreadPoolExecutor(max_workers=1) as worker:
        choice = worker.submit(launch.choose, game)
        assert checking.wait(2)
        first = launch.current()
        read_done.set()
        choice.result()
    assert first is launch.current() is game


def test_settings_are_private(game, tmp_path, monkeypatch):
    path = Path(game.env_file)
    with pytest.raises(SystemExit, match="settings file is missing"):
        config._load_dotenv()
    monkeypatch.setenv("COC_ENV_FILE", str(path))
    with pytest.raises(SystemExit, match="needs its own settings file"):
        config._load_dotenv()
    monkeypatch.delenv("COC_ENV_FILE")
    monkeypatch.setattr(config, "GAME", replace(game, env_file=str(tmp_path / "original.settings")))
    with pytest.raises(SystemExit, match="needs its own settings file"):
        config._load_dotenv()
    monkeypatch.setattr(config, "GAME", game)
    path.touch()
    (tmp_path / "linked").hardlink_to(path)
    with pytest.raises(SystemExit, match="needs its own settings file"):
        config._load_dotenv()


def test_settings_and_database_cannot_trade_places(game, tmp_path, monkeypatch):
    path = Path(game.env_file)
    path.write_text("DISCORD_TOKEN=offline\nGREET_APPLICATION_ID=123\n", encoding="utf-8")
    monkeypatch.setenv("COC_DB_PATH", str(path))
    with pytest.raises(SystemExit, match="needs its own settings file"):
        config._load_dotenv()
    monkeypatch.delenv("COC_DB_PATH")
    db = tmp_path / "book.db"
    monkeypatch.setenv("COC_ENV_FILE", str(db))
    with pytest.raises(SystemExit, match="needs its own database path"):
        connect(db)
    assert not db.exists()
    monkeypatch.setattr(config, "RESERVED", config.RESERVED._replace(data_dir=str(tmp_path)))
    with pytest.raises(SystemExit, match="needs its own settings file"):
        config._load_dotenv()


def test_credentials_come_from_the_file(game, monkeypatch):
    path = Path(game.env_file)
    monkeypatch.setenv("GREET_APPLICATION_ID", "123")
    path.write_text("DISCORD_TOKEN=offline\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="Set GREET_APPLICATION_ID"):
        config._load_dotenv()
    monkeypatch.setenv("DISCORD_TOKEN", "inherited")
    with pytest.raises(SystemExit, match="Set DISCORD_TOKEN directly"):
        config._load_dotenv()
    monkeypatch.delenv("DISCORD_TOKEN")
    for value in ("", "${OTHER}"):
        path.write_text(f"DISCORD_TOKEN={value}\nGREET_APPLICATION_ID=123\n", encoding="utf-8")
        with pytest.raises(SystemExit, match="Set DISCORD_TOKEN directly"):
            config._load_dotenv()
    path.write_text("DISCORD_TOKEN=NDU2.opaque\nGREET_APPLICATION_ID=123\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="identifies bot 456, expected 123"):
        config._load_dotenv()


def test_private_data_and_database(game, tmp_path, monkeypatch):
    original = tmp_path / "original"
    monkeypatch.setattr(config, "RESERVED", config.RESERVED._replace(data_dir=str(original)))
    for folder in (tmp_path, original, original / "nested"):
        monkeypatch.setattr(config, "GAME", replace(game, data_dir=str(folder)))
        with pytest.raises(SystemExit, match="separate data directory"):
            config._data_dir()
    root = tmp_path / "private"
    root.mkdir()
    monkeypatch.setattr(config, "GAME", replace(game, data_dir=str(root), env_file=str(root / "settings")))
    db = root / "book.db"
    monkeypatch.setenv("COC_DB_PATH", str(db))
    for path in (root, db, root / "settings"):
        with pytest.raises(SystemExit, match="own database path"):
            config.database_path(str(path))
    db.touch()
    link = root / "linked"
    link.hardlink_to(db)
    for path in (root / ".." / "outside", link):
        with pytest.raises(SystemExit, match="Use a separate file"):
            config.database_path(str(path))


def test_symbolic_links(game, tmp_path):
    # Windows may require elevated rights to create a symbolic link.
    with patch.object(Path, "is_symlink", return_value=True):
        with pytest.raises(SystemExit, match="needs its own settings file"):
            config._load_dotenv()
        with pytest.raises(SystemExit, match="Use a separate file"):
            config.database_path(str(tmp_path / "linked"))


def test_sidecars_before_first_open_only(game, tmp_path):
    for suffix in ("-journal", "-wal", "-shm"):
        db = tmp_path / ("new" + suffix[1:])
        sidecar = Path(str(db) + suffix)
        sidecar.write_bytes(b"keep")
        with pytest.raises(SystemExit, match="sidecar already exists"):
            connect(db)
        assert not db.exists() and sidecar.read_bytes() == b"keep"
        db.touch()
        assert config.database_path(str(db)) == str(db.resolve())


def test_wrong_account_before_database_and_commands(game, tmp_path, monkeypatch):
    monkeypatch.setattr(main, "GAME", game)
    monkeypatch.setattr(main, "settings", replace(main.settings, APPLICATION_ID="123"))
    path = tmp_path / "book.db"
    bot = SimpleNamespace(db_path=str(path), user=SimpleNamespace(id=456), close=AsyncMock(),
                          add_cog=AsyncMock(), tree=Mock())
    with patch.object(main, "get_conn") as opened, patch.object(main, "register_commands") as registered:
        for exists in (False, True):
            if exists:
                path.write_bytes(b"keep")
            with pytest.raises(SystemExit, match="Logged in as 456, expected 123"):
                asyncio.run(main.GameBot.setup_hook(bot))
            assert path.exists() == exists
            if exists:
                assert path.read_bytes() == b"keep"
        opened.assert_not_called()
        registered.assert_not_called()
        bot.add_cog.assert_not_called()
        assert not bot.tree.mock_calls
        assert bot.close.await_count == 2


def test_other_game_refuses_partial_or_foreign_database(game, tmp_path, monkeypatch):
    db = tmp_path / "book.db"
    fresh_db(str(db)).close()
    monkeypatch.setattr(runner, "GAME", game)
    before = db.read_bytes()
    with closing(connect(db)) as conn, pytest.raises(SystemExit, match="Wrong database for Greetings"):
        runner.migrate(conn)
    assert db.read_bytes() == before
    with closing(connect(":memory:")) as conn:
        conn.executescript("CREATE TABLE other(x); INSERT INTO other VALUES(1);")
        before = conn.serialize()
        with pytest.raises(SystemExit, match="No migration ledger"):
            runner.migrate(conn)
        assert conn.serialize() == before
        runner._ensure_table(conn)
        with pytest.raises(SystemExit, match="Empty migration ledger"):
            runner.migrate(conn)
    with closing(connect(":memory:")) as conn:
        conn.execute("CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, name TEXT, applied_at TEXT)")
        with pytest.raises(SystemExit, match="Empty migration ledger"):
            runner.migrate(conn)


def test_failed_setup_never_discards_another_writers_data(game, tmp_path, monkeypatch):
    path = tmp_path / "first.db"
    monkeypatch.setattr(connection, "GAME", game)
    monkeypatch.setattr(main, "GAME", game)
    monkeypatch.setattr(main, "settings", replace(main.settings, APPLICATION_ID="123"))
    bot = SimpleNamespace(db_path=str(path), user=SimpleNamespace(id=123))

    def fail(conn, log):
        with closing(connect(path)) as writer:
            writer.executescript("CREATE TABLE saved(x); INSERT INTO saved VALUES(1);")
        raise RuntimeError("setup failed")

    with patch.object(main, "bootstrap", fail), pytest.raises(RuntimeError, match="setup failed"):
        asyncio.run(main.GameBot.setup_hook(bot))
    assert path.exists()
    with closing(connect(path)) as conn:
        assert conn.execute("SELECT x FROM saved").fetchone()[0] == 1


def test_retry_empty_ledger_and_lock_through_first_script(game, tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "GAME", game)
    db = tmp_path / "retry.db"
    script = tmp_path / game.first_migration
    with closing(connect(db)) as conn:
        with pytest.raises(SystemExit, match="Missing first migration"):
            runner.migrate(conn, tmp_path)
        script.write_text("BROKEN;", encoding="utf-8")
        with pytest.raises(sqlite3.OperationalError):
            runner.migrate(conn, tmp_path)
        assert conn.execute("SELECT * FROM schema_migrations").fetchall() == []
    with closing(connect(db)) as conn, closing(sqlite3.connect(db, timeout=0)) as rival:
        def compete():
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                rival.execute("CREATE TABLE competing(x)")
            return 1

        conn.create_function("compete", 0, compete)
        script.write_text("SELECT compete(); CREATE TABLE greetings(x);", encoding="utf-8")
        assert runner.migrate(conn, tmp_path) == [game.first_migration]
        assert rival.execute("SELECT name FROM schema_migrations").fetchone()[0] == game.first_migration


def test_recheck_after_discovery(game, tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "GAME", game)
    db = tmp_path / "race.db"
    (tmp_path / game.first_migration).write_text("CREATE TABLE greetings(x);", encoding="utf-8")
    discover = runner.discover

    def competing_start(folder):
        with closing(connect(db)) as rival:
            runner._ensure_table(rival)
            rival.executescript("CREATE TABLE other(x); INSERT INTO schema_migrations(version,name) "
                                "VALUES(1,'001_core_schema.sql');")
        return discover(folder)

    monkeypatch.setattr(runner, "discover", competing_start)
    with closing(connect(db)) as conn, pytest.raises(SystemExit, match="Wrong database for Greetings"):
        runner.migrate(conn, tmp_path)


def test_broken_installation_before_run(tmp_path, monkeypatch):
    game = main.GAME
    missing = "apps.discord_bot.missing:thing"
    monkeypatch.setattr(main, "settings", replace(main.settings, DISCORD_TOKEN="offline", DB_PATH=tmp_path / "db"))
    with patch.object(main.GameBot, "run") as run, patch.object(main, "get_conn") as opened:
        for broken in (replace(game, load_content=missing), replace(game, schema=replace(game.schema, functions=(missing,))),
                       replace(game, texts=replace(game.texts, entries=missing)),
                       replace(game, texts=replace(game.texts, names=missing)), replace(game, dice_terms=missing),
                       replace(game, texts=replace(game.texts, defaults=missing)), replace(game, issue_link=missing),
                       *(replace(game, commands=replace(game.commands, **{attr: (missing,)}))
                         for attr in ("groups", "free", "after_ready")),
                       *(replace(game, commands=replace(game.commands, **{attr: missing}))
                         for attr in ("dead_press", "posted", "has_open_question")),
                       replace(game, sheet_lines=missing), replace(game, mark_changes=missing),
                       replace(game, loggers=missing)):
            monkeypatch.setattr(main, "GAME", broken)
            with pytest.raises(SystemExit) as stop:
                main.main()
            assert game.title in str(stop.value) and missing in str(stop.value)
            assert len(str(stop.value).splitlines()) == 1
        run.assert_not_called()
        opened.assert_not_called()


def test_target_errors_name_the_field(game):
    for value in ("missing_separator", "builtins:missing_name", "builtins:None"):
        broken = replace(game, commands=Commands((), (value,)))
        with pytest.raises(SystemExit) as stop:
            broken.resolve_startup()
        assert str(stop.value).startswith(f"Greetings field commands.free[0] = {value!r} ")
    broken = replace(game, loggers="builtins:len")
    for check in (broken.resolve_startup, lambda: broken.logger_name("example")):
        with pytest.raises(SystemExit) as stop:
            check()
        assert str(stop.value) == "Greetings field loggers = 'builtins:len' must name a mapping."
    with pytest.raises(SystemExit) as stop:     # a forgotten comma makes a tuple of names one string
        replace(game, commands=Commands((), "builtins:len")).resolve_startup()
    assert str(stop.value) == "Greetings field commands.free = 'builtins:len' must be a tuple of names."
    with pytest.raises(SystemExit) as stop:     # the log says what was missing, not only where it was named
        replace(game, load_content="missing_greetings_module:thing").resolve_startup()
    assert "No module named 'missing_greetings_module'" in str(stop.value) and len(str(stop.value).splitlines()) == 1


def test_issue_log_before_first_group_and_silent_registration(tmp_path, caplog):
    path = tmp_path / "bot.db"
    caplog.set_level(logging.INFO, logger="cocbot")
    bot = main.GameBot(str(path))
    caplog.clear()
    main.register_commands(bot)
    assert caplog.messages == []
    bot.add_cog = AsyncMock(side_effect=RuntimeError("group failed"))

    with patch.object(main, "bootstrap", return_value=[]), pytest.raises(RuntimeError, match="group failed"):
        asyncio.run(bot.setup_hook())
    assert caplog.messages == [f"Database ready at {path} (0 migration(s) applied)",
                               issue_link(main.settings.ISSUES_URL)[1]]
    asyncio.run(bot.close())
