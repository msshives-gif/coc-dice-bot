"""Game selection must precede import-time labels and settings in a new interpreter."""
import asyncio
from importlib import import_module
import json
import logging
import multiprocessing
import sqlite3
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

from engine.discord import bot as main, controls, post_views
from cocbot import coc
from engine import bootstrap, config
from engine.game import Commands, Game, Schema, Texts
from engine.discord import help
from engine.discord.help import Help, Page, Start, Topic
from engine.discord.report import issue_link
from cocbot.db.startup import check_destination
from engine.storage import connection, migrate as runner
from engine.storage.connection import connect
from engine.storage.generation import read_generation
from engine import launch
from scripts import apply_sql
from tests import early
from tests.helpers import fresh_db, _write_until_killed
from tools.packages import DEFAULT, GAMES


def test_installation_paths():
    """Tool paths must match startup, stay private and belong to a single installation."""
    used = set()
    for key, packages in GAMES.items():
        game = import_module(packages.description).GAME
        assert (game.key, game.env_file, game.data_dir) == (key, packages.settings, packages.data)
        assert game.first_install == (key == DEFAULT)
        assert game.test_token is None
        if not game.first_install:
            assert game.env_file == f"{key}.settings" and game.data_dir == f"{key}-data"
        for name in (game.env_file, game.data_dir, game.env_prefix, game.first_migration):
            assert name.casefold() not in used, name
            used.add(name.casefold())


GREETINGS = {"hello": ("Welcome",)}


@pytest.fixture
def tmp_path():
    """A folder of this test's own, as the other test files make theirs (not pytest's shared temporary root)."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        yield Path(folder).resolve()


def _separate_game(isolated, env):
    """The child's run, started ahead (tests/early.py); the test reads its database in the main thread."""
    tmp_path = early.folder()
    db = tmp_path / "table.db"
    settings = tmp_path / "settings"
    (tmp_path / "experience_packages.json").write_text('{"schema":1,"packages":[]}', encoding="utf-8")
    env.update(COC_ENV_FILE=str(tmp_path / "must-not-load"), PYTHONIOENCODING="utf-8",
               DISCORD_GUILD_ID="888", GREET_DISCORD_GUILD_ID="777", GREET_APPLICATION_ID="456",
               GREET_DB_PATH=str(tmp_path / "inherited.db"), GREET_DEFAULT_RULESET="inherited",
               GREET_SHEETS_DIR=str(tmp_path / "inherited"), GREET_ISSUES_URL="inherited")

    settings.write_text(f"GREET_DB_PATH={db}\nGREET_DISCORD_GUILD_ID=987\n"
                        "GREET_APPLICATION_ID=123\nDISCORD_TOKEN=offline\n", encoding="utf-8")
    (tmp_path / "001_greetings.sql").write_text("CREATE TABLE greetings(message TEXT)", encoding="utf-8")
    # Running the file directly bypasses tests/__init__.py and its offer of the first game.
    launcher = ["-I", "tests/startup_game.py"] if isolated else ["-m", "tests.startup_game"]
    run = early.run([sys.executable, "-B", *launcher, str(tmp_path)],
                    cwd=Path(__file__).resolve().parents[1], env=env, encoding="utf-8", timeout=30)
    return tmp_path, run


def _start_separate_game(isolated):
    env = {k: v for k, v in early.environ().items() if not k.startswith(("COC_", "GREET_", "DISCORD_"))}
    return early.start(("separate game", isolated), _separate_game, isolated, env)


@early.ahead(_start_separate_game)
@pytest.mark.parametrize("isolated", [True, False], ids=["engine-only", "with-package-offer"])
def test_separate_game(isolated):
    tmp_path, run = _start_separate_game(isolated).result()  # the session removes tmp_path at its end
    assert run.returncode == 0, run.stdout + run.stderr
    with closing(connect(tmp_path / "table.db")) as conn:
        assert read_generation(conn).number == 0
        assert runner.applied_versions(conn) == {1}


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
    with pytest.raises(SystemExit, match="distinct first migration"):
        launch.choose(replace(game, first_migration="001_CORE_SCHEMA.sql"))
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
    launch.choose(replace(game, help="cocbot_extra:link", loggers="apps.discord_bot_extra:logs"))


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
    with pytest.raises(SystemExit, match="does not match the configured application"):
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
            with pytest.raises(SystemExit, match="Logged-in account differs"):
                asyncio.run(main.GameBot.setup_hook(bot))
            assert path.exists() == exists
            if exists:
                assert path.read_bytes() == b"keep"
        opened.assert_not_called()
        registered.assert_not_called()
        bot.add_cog.assert_not_called()
        assert not bot.tree.mock_calls
        assert bot.close.await_count == 2


# The original installation has a separate occupation catalogue, without a private JSON fixture.
@pytest.mark.parametrize("key", [key for key in GAMES if key != DEFAULT])
def test_content_rejects_duplicate_member_before_validation(key, tmp_path):
    game = import_module(GAMES[key].description).GAME
    reader = import_module(game.load_content.partition(":")[0]).read_file
    fixture = Path(__file__).with_name(f"{key}_fixture.json")
    data = json.loads(fixture.read_text(encoding="utf8"))
    path = tmp_path / "content.json"
    field = next(iter(data))
    path.write_text("{" + json.dumps(field) + ": null," + json.dumps(data)[1:], encoding="utf8")
    with pytest.raises(SystemExit) as error:
        reader(path)
    assert f"root.{field} — duplicate JSON field" in str(error.value)

    if key == "im":
        # Patron member names are private even in diagnostics.
        raw = json.dumps(data).replace('"patrons": {', '"patrons": {"private label": 1, "private label": 2,', 1)
        path.write_text(raw, encoding="utf8")
        with pytest.raises(SystemExit) as error:
            reader(path)
        assert "root.patrons[1] — duplicate JSON field" in str(error.value)
        assert "private label" not in str(error.value)


@pytest.mark.parametrize("key, other", [(a, b) for a in GAMES for b in GAMES if a != b])
def test_bootstrap_refuses_foreign_database(key, other, tmp_path, monkeypatch):
    game = import_module(GAMES[key].description).GAME
    foreign = import_module(GAMES[other].description).GAME
    db = tmp_path / "book.db"
    with closing(connect(db)) as conn, conn:
        runner._ensure_table(conn)
        conn.execute("INSERT INTO schema_migrations(version,name) VALUES(1,?)", (foreign.first_migration,))
        conn.executescript("CREATE TABLE kept(x); INSERT INTO kept VALUES(1);")
    before = db.read_bytes()
    monkeypatch.setattr(bootstrap, "GAME", game)
    monkeypatch.setattr(runner, "GAME", game)
    with closing(connect(db)) as conn, pytest.raises(SystemExit) as error:
        bootstrap.bootstrap(conn)
    assert f"Wrong database for {game.title}. Expected first migration {game.first_migration}" in str(error.value)
    assert db.read_bytes() == before


def test_other_game_refuses_partial_database(game, monkeypatch):
    monkeypatch.setattr(runner, "GAME", game)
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


def test_deferred_migration_waits_for_its_game_batch(game, tmp_path, monkeypatch):
    schema = replace(game.schema, apply_with={100: 102})
    monkeypatch.setattr(runner, "GAME", replace(game, schema=schema))
    monkeypatch.setattr(runner, "_FOLDERS", (tmp_path,))
    (tmp_path / game.first_migration).write_text("CREATE TABLE greetings(message TEXT)")
    (tmp_path / "100_tags.sql").write_text("-- atomic batch\nCREATE TABLE tags(id INTEGER);")
    (tmp_path / "101_title.sql").write_text("ALTER TABLE greetings ADD COLUMN title TEXT;")
    (tmp_path / "102_fill.sql").write_text("-- atomic batch\nINSERT INTO tags VALUES (1);")
    with closing(connect(":memory:")) as db:
        runner.migrate(db, through=101)
        assert db.execute("SELECT title FROM greetings").fetchall() == []
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='tags'").fetchone()
        runner.migrate(db)
        assert db.execute("SELECT id FROM tags").fetchone()[0] == 1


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
    monkeypatch.setenv("BOT_LOCK_DIR", str(tmp_path / "locks"))
    monkeypatch.setattr(main, "settings", replace(main.settings, DISCORD_TOKEN="NDMy.demo", DB_PATH=tmp_path / "db"))
    with patch.object(main.GameBot, "run") as run, patch.object(main, "get_conn") as opened:
        for broken in (replace(game, load_content=missing), replace(game, schema=replace(game.schema, functions=(missing,))),
                       replace(game, texts=replace(game.texts, entries=missing)),
                       replace(game, texts=replace(game.texts, names=missing)), replace(game, dice_terms=missing),
                       replace(game, texts=replace(game.texts, defaults=missing)), replace(game, help=missing),
                       replace(game, reports=replace(game.reports, snapshot=missing)),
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
        # A guide that resolves but could not answer as declared stops at the same place: before login, before the
        # database is opened or migrated (engine/discord/bot.py::GameBot).
        monkeypatch.setattr(main, "GAME", replace(game, help=f"{__name__}:misdeclared_guide"))
        with pytest.raises(SystemExit, match="different keys"):
            main.main()
        run.assert_not_called()
        opened.assert_not_called()


def _help_start(conn, asker):
    return Start("help_title")


_TOPIC = Topic("topic", "help_title", (Page("help_title"),))


def misdeclared_guide():
    return Help("help_command", "help_title", 0, _help_start, (_TOPIC, _TOPIC))


@pytest.mark.parametrize("player, gms", [("manager", ()), ("foreman", ("manager", "foreman")), ("guest", ())])
def test_campaign_player_must_be_declared_and_cannot_be_a_gm(game, player, gms):
    campaign = replace(game, roles={"manager": "boss", "foreman": "lead", "worker": "hand"},
                       campaign_gm_role="manager", gm_roles=gms, campaign_player_role=player)
    with pytest.raises(SystemExit, match="campaign_player_role"):
        campaign.resolve_startup()


@pytest.mark.parametrize("primary, assistant, gms", [
    (None, "foreman", ("foreman",)),
    ("manager", "manager", ("manager",)),
    ("manager", "foreman", ("manager",)),
])
def test_campaign_assistant_must_be_a_second_gm(game, primary, assistant, gms):
    campaign = replace(game, roles={"manager": "boss", "foreman": "lead", "worker": "hand"},
                       campaign_gm_role=primary, campaign_assistant_role=assistant, gm_roles=gms,
                       campaign_player_role="worker")
    with pytest.raises(SystemExit, match="campaign_assistant_role"):
        campaign.resolve_startup()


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
    with pytest.raises(SystemExit, match="field reports must be a Reports"):    # a name where the type belongs
        replace(game, reports="cocbot.bug_reports:save").resolve_startup()


def test_help_must_redraw_after_startup(monkeypatch):
    game = main.GAME
    for broken in (replace(game, help=None), replace(game, operations=tuple(x for x in game.operations if x != "help"))):
        with pytest.raises(SystemExit, match="help operation"):
            broken.resolve_startup()
    guide = Help("help_command", "help_title", 0, _help_start, (_TOPIC,))
    with pytest.raises(SystemExit, match="different keys"):
        help.check(replace(guide, topics=(_TOPIC, _TOPIC)))
    monkeypatch.setitem(help.CATALOG, "blank", (" ", "标题"))
    with pytest.raises(SystemExit, match="blank title"):
        help.check(replace(guide, title="blank"))
    monkeypatch.setitem(help.CATALOG, "incomplete", ("English only",))
    monkeypatch.setitem(help.CATALOG, "long", ("x" * 3000, "字" * 2000))
    for topic, why in ((replace(_TOPIC, when="Not a flag"), "unreadable rule"),
                       (replace(_TOPIC, when="gm"), "for everyone"),
                       (replace(_TOPIC, heading="absent_heading"), "heading"),
                       (replace(_TOPIC, pages=(Page("incomplete"),)), "incomplete"),
                       (replace(_TOPIC, pages=(Page("long"),)), "4096"),
                       (replace(_TOPIC, pages=_TOPIC.pages * 1001), "1000")):
        with pytest.raises(SystemExit, match=why):
            help.check(replace(guide, topics=(topic,)))


@pytest.fixture(scope="module", params=["delete", "wal"])
def crashed_journal(request):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "journal.db"
        fresh_db(str(path)).close()
        ctx = multiprocessing.get_context("spawn")
        ready = ctx.Event()
        writer = ctx.Process(target=_write_until_killed, args=(path, request.param, ready))
        writer.start()
        try:
            assert ready.wait(15) and writer.is_alive()
        finally:
            if writer.is_alive():
                writer.kill()
            writer.join(10)
        assert not writer.is_alive()
        suffix = "-journal" if request.param == "delete" else "-wal"
        sidecar = Path(str(path) + suffix).read_bytes()
        assert len(sidecar) > 512
        return path.read_bytes(), suffix, sidecar


@pytest.mark.parametrize("entry", ["setup_hook", "apply_sql"])
def test_start_recovers_interrupted_write(tmp_path, crashed_journal, entry, monkeypatch):
    # Give both entry points independent copies of the same interrupted write.
    image, suffix, sidecar = crashed_journal
    path = tmp_path / "journal.db"
    path.write_bytes(image)
    Path(str(path) + suffix).write_bytes(sidecar)
    monkeypatch.delenv("COC_NEW_DATABASE", raising=False)
    if entry == "setup_hook":
        monkeypatch.setattr(controls, "active", None)
        bot = main.GameBot(str(path))
        bot.tree.sync = AsyncMock()
        try:
            asyncio.run(bot.setup_hook())
            bot.tree.sync.assert_any_await()
            assert bot.tree.get_commands() and controls.active.number == 1
        finally:
            asyncio.run(bot.close())
    else:
        with patch.object(sys, "argv", ["apply_sql.py", "--db", str(path)]):
            apply_sql.main()
    with closing(connect(path)) as db:
        assert read_generation(db).number == 1
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='unfinished'").fetchone()
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


@pytest.mark.parametrize("filename", ["other.db", "coc_bot.sqlite3"])
def test_unreadable_neighbour_only_blocks_the_old_default(tmp_path, caplog, filename):
    target = tmp_path / "new.db"
    damaged = tmp_path / filename
    damaged.write_bytes(b"SQLite format 3\x00" + b"x" * 512)
    if filename == "coc_bot.sqlite3":
        with pytest.raises(SystemExit) as stop:
            check_destination(target, tmp_path)
        assert str(damaged) in str(stop.value)
    else:
        check_destination(target, tmp_path)
        assert len(caplog.records) == 1 and caplog.records[0].levelno == logging.WARNING
        assert str(damaged) in caplog.messages[0]
    assert not target.exists()


def test_premature_start_preserves_archive_and_registers_nothing(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    archive = data / "renamed.backup"
    with closing(sqlite3.connect(archive)) as db, db:
        runner._ensure_table(db)
        db.execute("INSERT INTO schema_migrations(version,name) VALUES(1,'001_core_schema.sql')")
    original = archive.read_bytes()
    target = tmp_path / "mistyped" / "new.db"
    monkeypatch.setattr(main, "settings", replace(main.settings, DATA_DIR=data))
    monkeypatch.delenv("COC_NEW_DATABASE", raising=False)
    bot = main.GameBot(str(target))
    bot.tree.sync = AsyncMock()
    try:
        with pytest.raises(SystemExit) as stop:
            asyncio.run(bot.setup_hook())
        assert all(part in str(stop.value) for part in (str(archive), str(target), "scripts/copy_coc.py"))
        assert "move the existing destination" not in str(stop.value)
        assert not target.parent.exists()
        target.parent.mkdir()
        target.touch()
        for populated in (False, True):
            if populated:
                fresh_db(str(target)).close()
            created = target.read_bytes()
            with pytest.raises(SystemExit, match="move the existing destination aside first.*copy_coc"):
                asyncio.run(bot.setup_hook())
            assert archive.read_bytes() == original and target.read_bytes() == created
        assert not bot.tree.get_commands() and not bot.cogs
        bot.tree.sync.assert_not_awaited()
    finally:
        asyncio.run(bot.close())


def test_issue_log_before_first_group_and_silent_registration(tmp_path, caplog, monkeypatch):
    path = tmp_path / "bot.db"
    monkeypatch.setenv("COC_NEW_DATABASE", str(path))
    fresh_db(str(path)).close()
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
