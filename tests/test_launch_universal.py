"""Exercise each launch order in a fresh interpreter, before tests/__init__.py can offer a game."""
import asyncio
import os
import pickle
import sqlite3
import subprocess
import sys
from contextlib import closing, ExitStack
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

EMPTY = {}


def _run(case):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("COC_", "DISCORD_"))}
    subprocess.run([sys.executable, "-I", "-B", __file__, case], cwd=Path(__file__).resolve().parents[1],
                   env=env, check=True, timeout=15)


def test_universal_requests():
    _run("universal")


def test_offer_then_choose():
    _run("choose")


def test_first_read_takes_offer():
    _run("promote")


def _texts(first, second):
    from engine import launch
    from engine.text import i18n, neutral, preferences
    from engine.text.i18n import CATALOG, LANGS, render
    from moshbot.game import GAME as third

    wording = {}
    for game in (first, second, third):
        expected = i18n._build_texts(game).catalogue
        with launch.using(game):
            assert CATALOG == expected, game.key
            if game is not third:
                wording[game.key] = render("help_wounds")
                assert wording[game.key] == expected["help_wounds"][0], game.key
    assert wording[first.key] != wording[second.key]

    with launch.using(first):
        assert preferences.language_from_locale("zh-CN") == "zh"
    with launch.using(second):
        assert preferences.language_from_locale("zh-CN") == "en"

    # A replacement keeps the key, but its default language and schema can differ.
    standalone = replace(second, schema=replace(second.schema, folders=()),
                         texts=replace(second.texts, languages={"zh": "中文"}))
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE user_preferences(user_id TEXT PRIMARY KEY, language TEXT, updated_at TEXT)")
        with launch.using(second):
            preferences.set_language(db, "player", "en")
        with launch.using(standalone):
            assert preferences.get_language(db, "player") == i18n.DEFAULT_LANG == "zh"
            assert render("browse_search") == i18n.Msg("browse_search") == neutral.CHINESE["browse_search"]
            with TestCase().assertRaises(ValueError):
                preferences.set_language(db, "player", "zh")
        with launch.using(second):
            assert preferences.has_language(db, "player")
            assert db.execute("SELECT language FROM user_preferences").fetchone() == ("en",)

    empty = replace(second.texts, languages={}, entries="__main__:EMPTY", replaces={})
    with TestCase().assertRaises(IndexError):
        i18n._load_texts(replace(second, texts=empty))
    with launch.using(first):
        assert LANGS[:2] == ("en", "zh") and render("browse_search") == neutral.ENGLISH["browse_search"]
    with TestCase().assertRaises(launch.NoGame):
        render("browse_search")


async def _requests():
    from engine import launch
    from engine.game import Game

    raises = TestCase().assertRaises
    launch.universal()
    with raises(launch.NoGame):
        launch.current()
    import apps.discord_bot
    from cocbot.coc import GAME as first
    from imbot.game import GAME as second

    assert launch.peek() is None
    with raises(launch.NoGame):
        launch.current()
    with raises(SystemExit):
        launch.offer(replace(first))
    with raises(RuntimeError):
        launch.choose(second)

    _texts(first, second)
    with launch.using(first):
        from engine.config import GAME
        assert GAME.key == "coc"

    for invalid in (GAME, None):
        with TestCase().assertRaisesRegex(TypeError, type(invalid).__name__):
            with launch.using(invalid):
                pass

    async def read():
        return launch.current()

    outside = asyncio.create_task(read())
    with raises(ValueError):
        with launch.using(second):
            with launch.using(second):
                assert launch.peek() is second
            with raises(RuntimeError):
                with launch.using(first):
                    pass
            assert launch.current() is second
            assert GAME.key == "im" and GAME == second and first != GAME
            assert isinstance(GAME, Game)
            assert replace(GAME, title="Table") == replace(second, title="Table")
            with raises(TypeError):
                pickle.dumps(GAME)
            inside = asyncio.create_task(read())
            raise ValueError("abort the request")

    assert launch.peek() is None
    with raises(launch.NoGame):
        _ = GAME.key
    assert await inside is second
    with raises(launch.NoGame):
        await outside
    with launch.using(second):
        assert await asyncio.to_thread(launch.current) is second
    with TemporaryDirectory() as folder:
        _storage(first, second, Path(folder).resolve())


def _storage_refusals(first, second, first_db, second_db):
    """These failures occur in the universal request task. SystemExit would kill the loop."""
    from engine import config, launch

    root = first_db.parent
    refused = TestCase().assertRaisesRegex
    with launch.using(first), refused(RuntimeError, "Supply universal settings before loading games"):
        _ = config.settings.DB_PATH
    os.environ.update(COC_DB_PATH="ignored", DISCORD_TOKEN="inherited")
    config.configure_universal(dict(COC_DB_PATH=str(first_db), IM_DB_PATH=str(second_db),
                                    COC_SHEETS_DIR=str(root / "blanks"), IM_CONTENT_FILE="alternate",
                                    IM_ISSUES_URL=None, BAD_SHEETS_DIR=str(root / "outside"),
                                    DISCORD_TOKEN="invented", BOT_APPLICATION_ID="432"))
    broken = replace(second, key="bad", title="Broken", env_prefix="BAD_", db_default=str(second_db))
    with launch.using(broken), refused(RuntimeError, "Use a separate file under .* for Broken"):
        _ = config.settings.SHEETS_DIR
    with launch.using(first):
        from engine.storage import connection

        for opener in (connection.connect, connection.connect_read_only, connection.connect_for_recovery):
            with refused(RuntimeError, first.title + ".*selected game's database"):
                opener(second_db)
        assert not second_db.parent.exists()
        sidecar = root / "first.db-wal"
        sidecar.touch()
        with refused(RuntimeError, first.title + ".*sidecar already exists"):
            connection.connect()
        assert not first_db.exists()
        sidecar.unlink()
        with patch.object(Path, "is_symlink", return_value=True), refused(RuntimeError, "symbolic"):
            connection.connect()

    with launch.using(second):
        assert config.settings.ISSUES_URL == second.issues_url
        if os.name == "nt":
            # The snapshot predates a restore that changed the spelling on disk.
            second_db.parent.mkdir()
            restored = second_db.with_name("TABLE.DB")
            restored.touch()
            with closing(connection.connect(restored)):
                pass
    with refused(SystemExit, "bot store") as collision:
        config.check_distinct([first, second], bot_store=second_db.with_name("table.db-journal"))
    assert second.title + " database sidecar" in str(collision.exception)
    assert "table.db-journal" in str(collision.exception)


def _storage(first, second, root):
    from engine import config, launch
    from engine.config import settings

    raises = TestCase().assertRaises
    second = replace(second, data_dir=str(root / "second"))
    first_db, second_db = root / "first.db", root / "second/table.db"
    _storage_refusals(first, second, first_db, second_db)
    with raises(launch.NoGame):
        _ = settings.DB_PATH
    other = config.settings_for(second)
    assert other.DB_PATH == second_db and launch.peek() is None
    with launch.using(first):
        from engine import bootstrap
        from engine.storage import connection, migrate
        from engine.storage.one_tx import one_tx
        from cocbot import combat, weapon_list
        from cocbot.characters import experience
        from cocbot.export import sheet_pdf
        from cocbot.occupations import catalogue
        from cocbot.pulp import data

        own = config.settings_for(first)
        assert settings.DB_PATH == first_db and settings.DISCORD_TOKEN == "invented"
        assert settings.APPLICATION_ID == "432" and config.setting("IM_CONTENT_FILE") == ""
        assert "invented" not in repr(settings) and str(root) not in repr(settings)
        with raises(TypeError):
            pickle.dumps(settings)
        with raises(TypeError):
            vars(settings)
        assert catalogue.ENV_PATH == "COC_OCCUPATIONS_PATH"
        assert catalogue.CATALOGUE_PATH == own.DATA_DIR / "occupations/occupations.json"
        assert catalogue.PULP_CATALOGUE_PATH == data.occupations_path() == own.DATA_DIR / "pulp/occupations.json"
        assert combat._WEAPONS_FILE == own.DATA_DIR / "combat_weapons.json"
        assert weapon_list._FILE == own.DATA_DIR / "combat_weapon_list.json"
        assert experience.settings.DATA_DIR == own.DATA_DIR and sheet_pdf.sheets_dir() == root / "blanks"
        assert migrate.MIGRATIONS_DIR == own.ROOT / "data/sql"
        assert next(m for m in migrate.discover() if m.version == 16).step == 105
        with raises(RuntimeError):
            connection.connect(":memory:")

    config.check_distinct([first, second])
    with raises(SystemExit):
        config.check_distinct([first, second], content_files=[first_db])
    with raises(SystemExit):
        config.check_distinct([first, second], bot_store=second_db)
    with raises(SystemExit):
        config.check_distinct([first, second], live_paths=[root / "second/alternate"])
    with raises(SystemExit):
        config.check_distinct([first, second], test_paths=[own.ROOT / second.env_file])

    with ExitStack() as stack:
        with launch.using(first):
            db = stack.enter_context(closing(connection.connect()))
            db.execute("PRAGMA user_version = 17")
            for opener in (connection.connect_read_only, connection.connect_for_recovery):
                with closing(opener(first_db)) as check:
                    assert check.execute("PRAGMA user_version").fetchone()[0] == 17
            with one_tx(db) as tx, connection.using_connection(first_db, tx):
                with connection.get_conn(root / "nested/../first.db") as same:
                    assert same is tx
            stack.enter_context(connection.using_connection(first_db, db))
        with launch.using(second):
            from imbot import content, patron_pdf

            assert config.PREFIX == "IM_" and patron_pdf.settings.DATA_DIR == root / "second"
            assert content.content_path(settings) == root / "second/alternate"
            assert settings.DB_PATH == second_db and config.settings_for(second) is other
            assert migrate._FOLDERS[0] == other.ROOT / "imbot/schema"
            assert migrate.discover()[0].name == "001_im_sheet.sql"
            with raises(RuntimeError):
                with connection.get_conn(first_db):
                    pass
            with raises(RuntimeError):
                with connection.using_connection(second_db, db):
                    pass
            with connection.get_conn() as fresh, patch.object(bootstrap, "resolve") as resolve:
                assert fresh is not db
                fresh.execute("PRAGMA synchronous = OFF")
                bootstrap.bootstrap(fresh)
                assert resolve.return_value.call_args.args[1] is other
        with launch.using(first):
            with connection.get_conn() as same:
                assert same is db
    alias = root / "alias"
    alias.hardlink_to(first_db)
    with launch.using(first), TestCase().assertRaisesRegex(RuntimeError, "hard links"):
        connection.connect()
    with raises(SystemExit):
        config.check_distinct([first, second], test_paths=[alias])


def _separate(case):
    from engine import launch

    raises = TestCase().assertRaises
    with raises(SystemExit):
        launch.current()
    from cocbot.coc import GAME as first
    from imbot.game import GAME as second

    assert launch.peek() is None
    if case == "choose":
        with raises(RuntimeError):
            launch.universal()
        launch.choose(second)
        assert launch.current() is second
        with raises(RuntimeError):
            with launch.using(first):
                pass
    else:
        assert launch.current() is first
        with raises(RuntimeError):
            launch.choose(second)
    with raises(RuntimeError):
        launch.universal()


if __name__ == "__main__":
    sys.path.insert(0, str(Path.cwd()))
    sys.modules["dotenv"] = None
    if sys.argv[1] == "universal":
        asyncio.run(_requests())
    else:
        _separate(sys.argv[1])
