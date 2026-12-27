"""Exercise each launch order in a fresh interpreter, before tests/__init__.py can offer a game."""
import asyncio
import logging
import os
import pickle
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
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


def test_launch_orders():
    # Independent processes can load Discord concurrently without sharing a game.
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(_run, ("universal", "choose", "promote")))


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
    from engine.discord import controls
    from engine.game import Game

    raises = TestCase().assertRaises
    assert controls.active is None  # Imported before the launcher chooses a mode.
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
        _discord(first, second)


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


def _logging(first):
    from cocbot.coc import LOGGERS
    from engine import launch

    def wrapper():
        log.warning("through a wrapper", stacklevel=2)

    module = "engine.discord.bot"
    log = launch.logger(module)
    warn = log.warning
    with TestCase().assertLogs(module, "WARNING") as fallback:
        warn("outside a request")
        with launch.using(first), TestCase().assertLogs("cocbot", "INFO") as mapped:
            assert log.isEnabledFor(logging.INFO) and log.getEffectiveLevel() == logging.INFO
            line = sys._getframe().f_lineno + 1
            warn("inside a request")
            assert mapped.records[-1].lineno == line
            try:
                raise ValueError("example")
            except ValueError:
                log.exception("caught")
            assert mapped.records[-1].exc_info[0] is ValueError
            wrapper()
            assert [r.levelno for r in mapped.records] == [logging.WARNING, logging.ERROR, logging.WARNING]
            assert all(r.pathname == __file__ and r.funcName == "_logging" for r in mapped.records)
            for invalid in (None, 42):
                with patch.dict(LOGGERS, {module: invalid}):
                    assert not log.isEnabledFor(logging.INFO) and log.getEffectiveLevel() == logging.WARNING
                    warn("invalid mapping")
        assert [r.name for r in fallback.records] == [module] * 3


def _discord(first, second):
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from unittest.mock import Mock

    import discord

    from engine import launch
    from engine.storage.generation import Generation
    from moshbot.game import GAME as third

    raises = TestCase().assertRaises
    bot = SimpleNamespace(sheet_changes=set())
    with launch.using(second):
        # The first import must not give this game ownership of the engine askers.
        from engine.discord import confirm, controls, decisions, open_build, picker, recovery, registry, sections, sheets
        from apps.im_bot import extended
        assert confirm.lookup("extended").again is extended.again
        sheets.register_change(bot, "session")
        assert "session" in registry.sheet_changes(bot)
        controls.install(Generation("second", 2, datetime.now(timezone.utc)))
        press = SimpleNamespace(type=discord.InteractionType.component,
                                data={"custom_id": controls.stamped("x"), "component_type": 2})
        assert recovery.admit(press, gateway=True)
        assert "!02" in repr(controls.active)
        with TestCase().assertRaisesRegex(ValueError, "shared=True"):
            confirm.asks("unmarked", "sheet_view", confirm.lookup("sheet").again)

    assert "no game" in repr(controls.active)
    _logging(first)
    with raises(launch.NoGame):
        confirm.asks("outside", "sheet_view", extended.again)
    with raises(launch.NoGame):
        confirm.lookup("sheet")
    with raises(ValueError):
        confirm.asks("extended", "sheet_view", extended.again, shared=True)

    # The same stored name has different handlers. Load only the providers under
    # test, without importing both games' command trees for legacy button IDs.
    from engine.discord import campaign_confirmations
    for game, provider, callback in (
        (second, "apps.im_bot.extended:campaign_decisions", extended.publish_archive),
        (first, "engine.discord.campaign_confirmations:decision_kinds", None),
    ):
        assert provider in game.commands.decisions
        sample = replace(game, commands=replace(game.commands, decisions=(provider,)))
        with launch.using(sample), patch.object(campaign_confirmations, "screen", return_value=SimpleNamespace(legacy=None)):
            assert decisions.kinds()["campaign.end"].complete is callback

    with launch.using(first):
        from apps.discord_bot.sheet import weapon_list_views
        from apps.discord_bot.recovery import dead_buttons
        assert picker.hosts()["weapons"].take is weapon_list_views._take
        assert sections._links()["reload"] is weapon_list_views._reload
        assert any(c.mine is dead_buttons._issued for c in recovery.claims())
        assert confirm.lookup("extended") is None and "session" not in registry.sheet_changes(bot)
        with raises(ValueError):
            confirm.asks("sheet", "sheet_view", extended.again)
        assert not controls.active
        assert getattr(controls.active, "stamp", None) is None and not hasattr(controls.active, "stamp")
        assert "no generation" in repr(controls.active)
        controls.install(Generation("first", 1, datetime.now(timezone.utc)))
        assert controls.stamped("x") == "!01x"
        assert recovery.route("jbuild:x").screen == "sheet_edit"

    for game in (first, second, third):
        with launch.using(game):
            for name in ("roll", "sheet", "section_remove", "editor"):
                assert confirm.lookup(name) is not None
    with launch.using(second):
        assert not picker.hosts() and not sections._links() and not recovery.claims()
        assert decisions.kinds()["campaign.end"].complete is extended.publish_archive
        assert controls.active.stamp == "!02"
        assert recovery.route("jbuild:x") is None

    it = SimpleNamespace(type=discord.InteractionType.component, data={"custom_id": "jbuild:x"})
    for game, handler in ((first, open_build.expired), (second, recovery._newer)):
        with launch.using(game), patch.object(recovery, "_recover", new=Mock()) as recover, \
                patch.object(recovery, "_schedule"):
            assert recovery.catch(bot, it)
            assert recover.call_args.args[1] is handler

    steps = replace(second, operations=("steps",), commands=replace(second.commands, open_draft="present"))
    with launch.using(steps):
        assert recovery.route("jbuild:x").screen == "steps"


def _separate_discord():
    from types import SimpleNamespace
    from engine.discord import (
        announcer, bot, channels, confirm, controls, decisions, picker, post_views, recovery, replies, sections,
    )

    assert controls.active is None
    assert bot.log is logging.getLogger("cocbot")
    for module in (announcer, post_views, replies):
        assert module.log is logging.getLogger("apps.discord_bot.posts." + module.__name__.split(".")[-1])
    it = SimpleNamespace(channel_id=1, guild_id=2, channel=SimpleNamespace(type=channels.THREADS[0]), client=object())
    with patch.object(channels, "_resolve", side_effect=PermissionError), \
            TestCase().assertLogs("apps.discord_bot.posts.channels", "WARNING"):
        asyncio.run(channels.channel_scope(it))
    assert picker.hosts() is picker.HOSTS and sections._links() is sections._LINKS
    assert recovery.claims() is recovery.CLAIMS and confirm.lookup("sheet") is confirm.ASKERS["sheet"]
    with patch.object(decisions, "_KINDS", {}):
        assert decisions.kinds() is decisions._KINDS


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
    if case == "choose":
        for module in ("bot", "announcer", "channels", "post_views", "replies"):
            name = "engine.discord." + module
            assert launch.logger(name) is logging.getLogger(name)
    else:
        _separate_discord()


if __name__ == "__main__":
    sys.path.insert(0, str(Path.cwd()))
    sys.modules["dotenv"] = None
    if sys.argv[1] == "universal":
        asyncio.run(_requests())
    else:
        _separate(sys.argv[1])
