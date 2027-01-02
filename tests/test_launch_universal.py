"""Exercise each launch order in a fresh interpreter, before tests/__init__.py can offer a game."""
import asyncio
import logging
import os
import pickle
import sqlite3
import sys
from contextlib import closing, contextmanager, ExitStack
from dataclasses import replace
from itertools import permutations
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

EMPTY = {}


def test_game_markers():
    from engine.storage.generation import valid_marker
    from tools.packages import GAMES

    markers = {key: item.marker for key, item in GAMES.items()}
    assert (markers["coc"], markers["im"], markers["mosh"], markers["eote"]) == ("%", "^", "~", "=")
    assert len(set(markers.values())) == len(markers)
    assert all(map(valid_marker, markers.values()))
    assert not any(map(valid_marker, ("", "ab", "!", ":", "x", "1", " ", "€", "§", "★")))


def _run(case, env):
    from tests import early

    args = [sys.executable, "-I", "-B", __file__, case]
    if case == "startup":
        args.append("prove-exit")
    child = early.run(args, cwd=Path(__file__).resolve().parents[1], env=env, timeout=60, errors="replace")
    output = f"--- stdout ---\n{child.stdout}\n--- stderr ---\n{child.stderr}"
    if case == "startup":
        assert child.returncode == 1 and child.stdout.strip().endswith("detached memory failure"), output
        assert "Traceback" not in child.stderr and "never retrieved" not in child.stderr, output
    else:
        assert child.returncode == 0, output


def _launches():
    # Keep the -I children free of tests/__init__.py and its default game.
    from tests import early

    env = {k: v for k, v in early.environ().items() if not k.startswith(("COC_", "DISCORD_"))}
    return {case: early.start(("launch order", case), _run, case, env)
            for case in ("universal", "choose", "promote", "startup")}


def test_launch_orders():
    failures = []
    for case, child in _launches().items():
        try:
            child.result()
        except Exception as error:
            failures.append(f"{case} ({type(error).__name__})\n{error}")
    if failures:
        raise AssertionError("\n\n".join(failures))


test_launch_orders.early_starter = _launches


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
    # Disabled games reserve their files from the inventory alone.
    from moshbot.game import GAME as third
    from tools.packages import GAMES
    for game in (first, second, third):
        item = GAMES[game.key]
        assert (item.settings, item.data, game.key.upper() + "_") == (game.env_file, game.data_dir, game.env_prefix)
        assert Path(game.db_default) in {Path(item.data) / name for name in item.data_files}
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
    log = launch.logger("engine.discord.bot")
    with TestCase().assertLogs(level="INFO") as logs:
        logging.getLogger().handlers[0].addFilter(launch.GameKey())
        log.info("outside")
        with launch.using(first):
            log.info("inside")
            await asyncio.get_running_loop().run_in_executor(None, log.info, "executor")
    assert [(r.game, r.name) for r in logs.records] == [
        ("-", "engine.discord.bot"), ("coc", "cocbot"), ("-", "engine.discord.bot")]
    with TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        first = replace(first, data_dir=str(root))
        second = replace(second, data_dir=str(root / "second"))
        _storage(first, second, root)
        _discord(first, second)
        (root / "alias").unlink()
        await _failed_games(first, second, root)


def _broken_group(client, path):
    raise TypeError("invented")


def _broken_free(target):
    raise SystemExit("invented registration failure")


def _oversize_free(target):
    # Both the name and part of the size (8432) coincide with installation values.
    @target.tree.command(name="pulp", description="x" * 8428)
    async def oversized(interaction):
        pass


def _collisions(first, second, root):
    from engine import config
    from engine.discord import universal
    from tools.packages import GAMES

    # Try the same collision with the owner disabled and with its settings broken.
    reserved = root / "second-input"
    inventory = dict(GAMES, im=GAMES["im"]._replace(settings=str(reserved)))
    for enabled in ({"coc": lambda: first}, {"coc": lambda: first, "im": lambda: second}):
        with patch.object(universal, "_attempted", False), patch.dict(config._settings, clear=True), \
                patch.dict(config._files, clear=True), patch.dict(config._universal_values,
                    COC_DB_PATH=str(reserved), IM_SHEETS_DIR=str(root / "outside")):
            client = universal.UniversalBot()
            with TestCase().assertRaisesRegex(SystemExit, "database.*im settings"):
                client.prepare(enabled, bot_settings=root / "installation", inventory=inventory)
            if "im" in enabled:
                assert "ConfigurationError" in client.failed["im"]
            with TestCase().assertRaises(RuntimeError):
                client.open_games()

    # The variant fails after settings have selected a new database. No store
    # may occupy that path, even before the game has managed a single start.
    target = root / "unopened.db"
    with patch.object(universal, "_attempted", False), patch.dict(config._settings, clear=True), \
            patch.dict(config._files, clear=True), patch.dict(config._universal_values,
                COC_DB_PATH=str(target), COC_DEFAULT_RULESET="invalid"):
        client = universal.UniversalBot(store=target)
        with TestCase().assertRaisesRegex(SystemExit, "bot store"):
            client.prepare({"coc": lambda: first}, bot_settings=root / "installation", inventory=GAMES)
        assert "default variant" in client.failed["coc"] and not target.exists()
        with TestCase().assertRaises(RuntimeError):
            client.open_games()


async def _contested(first, second, root):
    from engine.discord import universal
    from tools.packages import GAMES

    fourth = replace(second, key="fourth", env_file="fourth", env_prefix="FOURTH_")
    duplicate = GAMES["im"]._replace(marker="%", settings=fourth.env_file)
    for inventory in ({"fourth": duplicate, **GAMES}, dict(GAMES, fourth=duplicate)):
        for games in ((fourth,), (first, fourth)):
            client = universal.UniversalBot(store=root / "contested.db")
            client.store.initialize()
            with closing(sqlite3.connect(client.store.path)) as db, db:
                db.execute("INSERT OR IGNORE INTO server_games VALUES ('81','fourth','owner','then')")
            with patch.object(universal, "_attempted", False), TestCase().assertLogs(level="ERROR") as logs:
                client.prepare({g.key: lambda g=g: g for g in games}, bot_settings=root / "installation",
                               inventory=inventory)
                client.open_games()
            assert len(logs.records) == len(games) and not client.started
            assert all("%" in client.failed[g.key] and "coc, fourth" in client.failed[g.key] for g in games)
            assert "Unknown control" in await _press(client, "%00jd:123:confirm", None)
            await client.close()


async def _fatal(client, game, root):
    from engine import game as declarations, launch
    from engine.discord import bot, universal
    from tools.packages import GAMES

    raises = TestCase().assertRaises
    for error in (MemoryError, RecursionError):
        # resolve_target wraps the failing import with SystemExit from None.
        with patch.object(universal, "_attempted", False), \
                patch.object(declarations, "import_module", side_effect=error), raises(error):
            client.prepare({game.key: lambda: game}, bot_settings=root / "input", inventory=GAMES)
        with patch.object(bot, "before_open", side_effect=error), raises(error):
            client._open(client._prepared[game.key])
        with patch.object(bot, "ledger", side_effect=error), raises(error):
            universal._applied("unused", bot.Startup(before=set()))
        with launch.using(game), patch.object(bot, "after_ready", side_effect=error), raises(error):
            await client._game_ready(game.key)


async def _failed_games(first, second, root):
    from engine import bootstrap, config, launch
    from engine.discord import command_sets, controls, universal
    from engine.discord.universal import UniversalBot
    from engine.storage import migrate
    from eotebot.game import GAME as fourth
    from moshbot.game import GAME as third
    from tools.packages import GAMES

    _collisions(first, second, root)

    third = replace(third, data_dir=str(root / "third"), db_default=str(root / "third/table.db"))
    (root / "third").mkdir()
    (root / "third/mosh-content.json").write_bytes(Path("tests/mosh_fixture.json").read_bytes())
    fourth = replace(fourth, data_dir=str(root / "fourth"), db_default=str(root / "fourth/table.db"))
    (root / "fourth").mkdir()
    (root / "fourth/eote-content.json").write_bytes(Path("tests/eote_fixture.json").read_bytes())
    with closing(sqlite3.connect(root / "old.backup")) as db, db:
        db.execute("CREATE TABLE schema_migrations(version, name)")
        db.execute("INSERT INTO schema_migrations VALUES(1, '001_core_schema.sql')")
    bad = replace(second, key="bad", env_prefix="BAD_", db_default=str(root / "second/table.db"))
    missing = replace(second, key="missing", help="__main__:absent")
    partial = replace(second, key="partial", env_file="unused", env_prefix="PARTIAL_",
                      db_default=str(root / "second/partial.db"))
    cogs = replace(partial, key="cogs", env_file="groups", db_default=str(root / "second/groups.db"),
                   load_content=None, commands=replace(partial.commands, groups=("__main__:_broken_group",)))
    inventory = dict(GAMES, **{g.key: GAMES["im"]._replace(settings=g.key, content_paths=(), marker=m)
                               for g, m in zip((bad, missing, partial, cogs), "#$&+")})

    def fail_batch(conn, log):
        if launch.current() is partial:
            migrate.migrate(conn, through=1)
            raise launch.NoGame("invented")
        return migrate.migrate(conn, log=log)

    client = UniversalBot(store=root / "choices.db")
    client.store.path.touch()  # interrupted before the first schema commit
    client.store.initialize()
    _enable(client, "mosh", "im")
    with closing(sqlite3.connect(client.store.path)) as db, db:
        db.execute("INSERT INTO server_games VALUES ('91', 'eote', 'owner', 'then')")
        db.execute("INSERT INTO legacy VALUES ('432', 'im', 'unavailable', 'then')")
    enabled = {g.key: lambda g=g: g for g in (bad, missing, partial, cogs, first, second, third, fourth)}
    with TestCase().assertLogs("engine.discord.universal", "ERROR") as errors:
        passed = client.prepare(enabled, bot_settings=root / "installation", inventory=inventory)
        assert passed == ("partial", "cogs", "coc", "im", "mosh", "eote"), client.failed
        await _fatal(client, third, root)
        with patch.object(bootstrap, "migrate", fail_batch):
            client.open_games()
    assert tuple(client.started) == ("mosh", "eote"), client.failed
    with launch.using(fourth):
        from engine.text.i18n import render
        address = controls.stamped("screen:jhelp:s")
        unknown = [controls.stamped(code) for code in ("sp:1:unknown", "sp:0:good", "sp:9223372036854775808:bad")]
        newer = render("control_newer")
    assert address.startswith("=")
    assert await _press(client, address, fourth, guild=91) == fourth.title
    assert await _press(client, address, fourth, guild=91, reader="8") == fourth.title
    for custom in unknown:
        assert await _press(client, custom, fourth, guild=91) == newer
    shared = client.projection(["eote", "mosh"])
    assert shared.owners["test"] == ["eote", "mosh"]
    assert len(next(r for r in shared.payload if r["name"] == "test")["options"]) == 14
    assert len(errors.records) == 6
    assert client.is_started("mosh") and not client.is_started("cogs")
    with launch.using(cogs):
        assert "command groups failed (TypeError)" in client.failed["cogs"] and not controls.active
    assert any("Traceback" in line and "_broken_group" in line for line in errors.output)
    assert "settings failed (ConfigurationError)" in client.failed["bad"]
    assert "resolve_startup failed (SystemExit)" in client.failed["missing"] and "field help" in client.failed["missing"]
    assert "before_open failed (SystemExit)" in client.failed["coc"]
    assert "NoGame" in client.failed["partial"] and "001_im_sheet.sql" in client.failed["partial"]
    assert "bootstrap" in client.failed["im"] and "Migrations applied: none" in client.failed["im"]
    assert str(root / "second/alternate") in client.failed["im"]
    for record in errors.records:
        assert client.failed[record.game] in record.getMessage()
        assert "invented" not in record.getMessage() and "\n" not in client.failed[record.game]
    with launch.using(second):
        for name in ("db_path", "dead_press"):
            with TestCase().assertRaisesRegex(RuntimeError, "im"):
                getattr(client, name)
    projected = client.projection(["mosh", "im"])
    assert projected.included == ("mosh",) and projected.left_out == ("im",)
    assert projected.owners["vitals"] == "mosh" and set(projected.owners.values()) == {"mosh"}
    assert "patron" not in projected.owners
    mixed = client.projection(["mosh", "im", "coc"])
    assert mixed.left_out == ("coc", "im")
    for keys in permutations(("mosh", "im", "coc")):
        assert client.projection(keys + keys) == mixed
    with TestCase().assertRaisesRegex(ValueError, "unknown"):
        client.projection(["unknown"])
    empty = client.projection([])
    assert not (empty.roots or empty.owners or empty.included or empty.left_out or empty.payload)
    await _unavailable(client, second)
    assert "not available on this server" in await _press(
        client, None, None, 2, name="patron")
    with patch.dict(client.known_roots, im=[{"name": "patron"}]):
        assert second.title + " is off on this bot: its start-up failed" in await _request(
            client, None, name="patron")
    await _press(client, None, None, 4, name="patron")
    assert "start-up failed" in await _request(client, None)
    await client.close()

    free = replace(cogs, key="free", env_prefix="FREE_", env_file="free", db_default=str(root / "second/free.db"),
                   commands=replace(cogs.commands, groups=(), free=("__main__:_broken_free",)))
    large = replace(free, key="large", env_prefix="LARGE_", env_file="large", db_default=str(root / "second/pulp432.db"),
                    help=None, operations=tuple(op for op in free.operations if op != "help"),
                    commands=replace(free.commands, free=("__main__:_oversize_free",)))
    with patch.object(universal, "_attempted", False), patch.dict(config._universal_values, COC_DEFAULT_RULESET="pulp"), \
            TestCase().assertLogs("engine.discord.universal", "ERROR") as logs:
        client = UniversalBot()
        client.prepare({"free": lambda: free, "large": lambda: large}, bot_settings=root / "installation",
                       inventory=dict(GAMES, **{g.key: inventory["cogs"]._replace(settings=g.env_file, marker=m)
                                                for g, m in zip((free, large), "#$")}))
        client.open_games()
    with launch.using(free):
        assert not client.is_started("free") and not controls.active
    assert any("free commands failed (SystemExit)" in line for line in logs.output)
    with launch.using(large):
        assert not client.is_started("large") and not controls.active
    message, = [r.getMessage() for r in logs.records if r.game == "large"]
    assert "/pulp has 8432 characters (limit 8000). Database:" in message
    assert "pulp432.db" not in message
    with TestCase().assertRaisesRegex(RuntimeError, "No game started"):
        await client.login("offline")
    await client.close()
    await _contested(first, second, root)


def _enable(client, *games):
    with closing(sqlite3.connect(client.store.path)) as db, db:
        db.executemany("INSERT INTO server_games VALUES ('81', ?, 'owner', 'then')", [(g,) for g in games])


def _payload(custom, kind=3, *, guild=81, locale="en-US", name="check", options=(), channel=82, parent=None, reader=None):
    from datetime import timedelta
    from discord.utils import time_snowflake, utcnow

    now = utcnow()
    user = dict(id="7", username="player", discriminator="0", avatar=None)
    payload = dict(id=str(time_snowflake(now)), application_id="432", type=kind, token="offline", version=1,
                   locale=locale, attachment_size_limit=8388608, user=user)
    if guild:
        payload.update(guild_id=str(guild), channel_id=str(channel),
                       channel=dict(id=str(channel), type=0, name="table", position=0),
                       member=dict(user=user, roles=[], joined_at=now.isoformat(), deaf=False, mute=False, flags=0))
        if parent:
            payload["channel"].update(type=11, parent_id=str(parent), owner_id="7", message_count=0, member_count=1,
                                      thread_metadata=dict(archived=False, auto_archive_duration=60,
                                                           archive_timestamp=now.isoformat()))
    if kind == 3:
        old = now - timedelta(minutes=5)
        payload.update(data=dict(custom_id=custom, component_type=2),
                       message=dict(id=str(time_snowflake(old)), channel_id="82", author=dict(user, id="42", bot=True),
                                    content="", timestamp=old.isoformat(), edited_timestamp=None, type=0,
                                    mention_everyone=False, mentions=[], mention_roles=[], attachments=[], embeds=[],
                                    pinned=False, tts=False, flags=0, components=[dict(type=1, components=[
                                        dict(type=2, style=1, label="Open", custom_id=custom)])]))
        if reader:
            payload["message"].update(flags=64, interaction_metadata=dict(
                id="94", type=2, user=dict(user, id=reader), authorizing_integration_owners={}))
    elif kind == 5:
        payload.update(data=dict(custom_id=custom, components=[]))
    else:
        payload.update(data=dict(name=name, type=1, id="83", options=list(options)))
        if guild:
            payload["data"]["guild_id"] = str(guild)
    return payload


@contextmanager
def _responses(client):
    import discord
    from engine import launch

    state = client._connection
    state.user = discord.ClientUser(state=state, data=dict(id="42", username="bot", discriminator="0", avatar=None))
    calls = []

    async def record(sender, content=None, **kwargs):
        if isinstance(sender, discord.InteractionResponse):
            sender._response_type = discord.InteractionResponseType.channel_message
        if content is None and kwargs.get("embed"):
            content = kwargs["embed"].title
        calls.append((launch.peek(), content, kwargs.get("ephemeral")))
        return object()  # A successful send returns a receipt. None means delivery failed.

    with patch.object(discord.InteractionResponse, "send_message", record), \
            patch.object(discord.InteractionResponse, "edit_message", record), \
            patch.object(discord.InteractionResponse, "autocomplete", record), \
            patch.object(discord.Webhook, "send", record):
        yield calls


async def _press(client, custom, expected, kind=3, **options):
    from engine import launch
    from engine.discord import tasks

    previous = launch.peek()
    start = len(_opens)
    with _responses(client) as calls:
        client._connection.parse_interaction_create(_payload(custom, kind, **options))
        assert launch.peek() is previous
        pending = list(tasks.pending)
        if dead := sys.modules.get("apps.discord_bot.recovery.dead_buttons"):
            pending.extend(dead._TASKS)
        await asyncio.gather(*pending)
    if expected is None:
        assert len(_opens) == start, "a game-free refusal opened a database"
    else:
        allowed = Path(client.database_paths[expected.key])
        assert all(path in (str(allowed), allowed.as_uri() + "?mode=ro") for path in _opens[start:])
    assert calls and all(game is expected for game, _, _ in calls)
    if kind == 4:
        assert calls == [(expected, [], None)]
        return
    assert calls[-1][2] is True
    return calls[-1][1]


async def _unavailable(client, second):
    import discord
    from engine.discord import recovery, tasks

    assert second.title + " is off on this bot: its start-up failed" in await _press(client, "^00x", None)
    assert "earlier version" in await _press(client, "!00x", None)
    for custom in ("x", "?00x"):
        assert "Unknown control" in await _press(client, custom, None)
    with _responses(client) as calls:
        it = discord.Interaction(data=_payload("x", locale="zh-CN"), state=client._connection)
        recovery.refuse(it, "control_failed")
        await asyncio.gather(*tasks.pending)
        assert calls == [(None, "无法处理此请求，请联系负责运行此机器人的人。", True)]


def _snapshot(client):
    result = {}
    for key, filename in client.database_paths.items():
        path = Path(filename)
        result[key] = {p.name: p.read_bytes() for p in (path, *path.parent.glob(path.name + "-*"))}
    return result


def _campaign(client, key, name, *channels, role=None):
    with closing(sqlite3.connect(client.database_paths[key])) as db, db:
        campaign = db.execute("INSERT INTO campaign_records(name, created_by) VALUES (?, '7')", (name,)).lastrowid
        db.execute("INSERT INTO campaign_people(campaign_id, user_id, role, status) VALUES (?, '7', ?, 'active')",
                   (campaign, role or client.started[key].campaign_gm_role))
        db.executemany("INSERT INTO campaign_links(channel_id, campaign_id, guild_id, added_by) VALUES (?, ?, '81', '7')",
                       [(str(channel), campaign) for channel in channels])
        return campaign


async def _drain():
    from engine.discord import tasks

    while tasks.pending:
        await asyncio.gather(*tasks.pending)
        await asyncio.sleep(0)  # A completed gather need not run the queued discard callback.


async def _suspended_child():
    from engine.discord import tasks

    async def route():
        tasks.schedule(asyncio.sleep(0))

    tasks.schedule(route())
    await _drain()


async def _request(client, expected, *, name="help", kind=2, shared=True, **kwargs):
    """Separate resolver reads from handler reads at discord.py's invocation boundary."""
    from engine import launch

    start = len(_opens)
    calls_at_entry = []
    invoke = client.tree._call

    async def entered(it):
        calls_at_entry.append((launch.peek(), it.extras.get("routed_game"), len(_opens)))
        await invoke(it)

    with _responses(client) as calls, patch.object(client.tree, "_call", entered):
        client._connection.parse_interaction_create(_payload(None, kind, name=name, **kwargs))
        assert launch.peek() is None and len(_opens) == start
        await _drain()
    reads = [Path(client.database_paths[k]).as_uri() + "?mode=ro"
             for k, game in client.started.items() if game.campaign_gm_role] if shared else []
    assert sorted(_opens[start:start + len(reads)]) == sorted(reads)
    if expected is None:
        assert not calls_at_entry and len(_opens) == start + len(reads)
    else:
        assert calls_at_entry == [(expected, expected.key, start + len(reads))]
        path = Path(client.database_paths[expected.key])
        assert all(p in (str(path), path.as_uri() + "?mode=ro") for p in _opens[start + len(reads):])
    (game, result, private), = calls
    assert game is expected and private is (None if kind == 4 else True)
    return result


def _ranks():
    from engine.discord.resolver import Link, decide

    owners = ("coc", "im")
    keys = {"coc": "First", "im": "Second", "other": "Third"}
    link = Link("other", 3, "North")

    def choose(enabled=owners, started=keys, failed=(), links=None):
        return decide("1", "2", links=links or {}, preferences={"1": "other", "2": "im"},
                      default="coc", enabled=enabled, started=started, failed=failed, owners=owners)

    refusal = choose(links={"1": [link]})
    assert refusal.reason == "link_disabled" and refusal.links[0].name == "North"
    assert choose().reason == "disabled"
    missing = choose(keys)
    assert missing.reason == "not_here" and keys[missing.key] == "Third"
    assert choose(keys, owners, ("other",)).reason == "failed"
    linked = choose(keys, owners, ("other",), {"1": [Link("im", 5, "West")]})
    assert linked.key == "im" and linked.reason is None


async def _commands(client):
    from time import perf_counter
    from engine import launch
    from engine.discord import help, replies, routing
    from engine.discord.campaign_commands import CampaignCogBase

    _ranks()
    await _suspended_child()
    first, second = client.started["coc"], client.started["im"]
    a = _campaign(client, "coc", "North", 83, 85)
    b = _campaign(client, "im", "South", 82, 85, role="assistant")
    before = _snapshot(client)
    assert "display language" in await _request(client, first, name="language", channel=83)
    assert await _request(client, second) == "Imperium Maledictum"
    assert _snapshot(client) == before

    with patch.object(client, "fetch_channel", side_effect=AssertionError) as fetch:
        with _responses(client) as calls, TestCase().assertLogs(level="WARNING") as warnings:
            data = _payload(None, 2, name="help")
            del data["channel"]
            client._connection.parse_interaction_create(data)
            await _drain()
        assert len(warnings.records) == 1 and len(calls) == 1
        assert calls[0][0] is None and "couldn't route" in calls[0][1] and calls[0][2]
        assert await _request(client, second, channel=84, parent=82) == "Imperium Maledictum"
        with closing(sqlite3.connect(client.database_paths["coc"])) as db, db:
            db.execute("INSERT INTO campaign_links(channel_id, campaign_id, guild_id, added_by) "
                       "VALUES ('84', ?, '81', '7')", (a,))
        assert "How to use" in await _request(client, first, channel=84, parent=82)
        fetch.assert_not_called()

    before = _snapshot(client)
    assert "No game is chosen" in await _request(client, None, channel=87)
    assert "How to use" in await _request(client, first, channel=86)
    assert await _request(client, second, channel=88, guild=92) == "Imperium Maledictum"
    with TestCase().assertLogs(level="ERROR") as logs:
        line = await _request(client, None, channel=85)
    assert all(word in line for word in ("North", "South", first.title, second.title))
    log, = logs.output
    assert "coc" in log and "im" in log and "North" not in log and "South" not in log
    assert second.title + " is off on this server" in await _request(client, None, name="patron", guild=91, shared=False)
    assert "How to use" in await _request(client, first, guild=91, channel=89)
    assert "only in a server" in await _request(client, None, guild=False, shared=False)
    assert await _request(client, None, guild=False, kind=4, shared=False) == []

    # /campaign leave is shared. The common GM callback lives under the two games' own groups.
    focused = dict(name="campaign", type=3, value="", focused=True)
    leave = [dict(name="leave", type=1, options=[focused])]
    panel = [dict(name="panel", type=1, options=[focused])]
    for game, channel, group, choice in ((first, 83, "keeper", f"North (#{a})"), (second, 82, "gm", f"South (#{b})")):
        choices = await _request(client, game, channel=channel, name="campaign", kind=4, options=leave)
        assert [item.name for item in choices] == [choice]
        choices = await _request(client, game, name=group, kind=4, options=panel, channel=channel)
        assert [item.name for item in choices] == [choice]
    assert await _request(client, None, channel=87, name="campaign", kind=4, options=leave) == []
    for command, option in (("leave", "removed"), ("create", "name"), ("absent", "campaign")):
        stale = [dict(name=command, type=1, options=[dict(focused, name=option)])]
        assert await _request(client, None, name="campaign", kind=4, options=stale, shared=command != "absent") == []
    with patch.object(CampaignCogBase, "_campaign_choices", side_effect=LookupError), TestCase().assertLogs(level="ERROR"):
        assert await _request(client, second, name="campaign", kind=4, options=leave) == []

    assert _snapshot(client) == before
    await _concurrent(client)
    await _cached(client, second)
    for error, phrase in ((LookupError(), "Something went wrong"), (launch.NoGame(), "couldn't route")):
        with patch.object(help, "open_page", side_effect=error), TestCase().assertLogs(level="ERROR") as logs:
            assert phrase in await _request(client, second)
        assert len(logs.records) == 1
    with patch.object(help, "open_page", side_effect=RecursionError), TestCase().assertLogs(level="CRITICAL") as logs:
        assert "couldn't route" in await _request(client, second)
    assert len(logs.records) == 1 and "game im " in logs.output[0]
    with patch.object(help, "open_page", side_effect=LookupError), \
            patch.object(routing, "replies", wraps=replies) as renderer, TestCase().assertLogs(level="ERROR") as logs:
        renderer.reply_error.side_effect = ValueError
        assert "couldn't route" in await _request(client, second)
    assert "Error reply failed" in logs.output[0]
    absent = [dict(name="absent", type=1)]
    assert "not available on this server" in await _request(client, None, name="campaign", options=absent, shared=False)
    with closing(sqlite3.connect(client.database_paths["im"])) as db, TestCase().assertLogs(level="WARNING"):
        db.execute("BEGIN EXCLUSIVE")
        line = await _request(client, None, channel=87)
        assert line == "The database is busy. Please try again in a moment."
        # The same locked database cannot block a server where its game is off.
        with patch.dict(client.server_games, {"81": {"coc"}}):
            assert "display language" in await _request(client, first, name="language", channel=83)
        # Reserve half Discord's three seconds for travel and delivery, even after eight keystrokes.
        with _responses(client) as calls:
            burst = [_payload(None, 4, name="campaign", options=leave) for _ in range(8)]
            burst.append(_payload(None, 2, name="language"))
            start = perf_counter()
            for i, data in enumerate(burst):
                data["id"] = str(int(data["id"]) + i)
                client._connection.parse_interaction_create(data)
            await _drain()
            assert perf_counter() - start < 1.5
        assert calls.count((None, [], None)) == 8 and len(calls) == 9
        assert (None, "The database is busy. Please try again in a moment.", True) in calls


async def _concurrent(client):
    from engine import launch

    before = _snapshot(client)
    expected = {}
    seen = {}
    invoke = client.tree._call

    async def remember(it):
        seen[it.id] = launch.peek().key
        await invoke(it)

    with patch.object(client.tree, "_call", remember), _responses(client) as calls:
        for key, name, channel in [("im", "help", 82), ("coc", "help", 83), ("coc", "language", 83)] * 2:
            data = _payload(None, 2, name=name, channel=channel)
            data["id"] = str(int(data["id"]) + len(expected))
            expected[int(data["id"])] = key
            client._connection.parse_interaction_create(data)
        await _drain()
    assert seen == expected and _snapshot(client) == before
    assert len(calls) == len(expected)
    for game, line, private in calls:
        assert private and game is client.started["im" if line == "Imperium Maledictum" else "coc"]
        assert any(text in line for text in ("Imperium Maledictum", "How to use", "display language"))


async def _cached(client, game):
    import discord
    from engine.discord import help

    observed = []
    original = help.open_page

    async def inspect(it):
        observed.append((it.command, it.namespace))
        await original(it)

    with patch.object(help, "open_page", inspect), _responses(client) as calls:
        it = discord.Interaction(data=_payload(None, 2, name="help"), state=client._connection)
        assert it.command is None
        empty = it.namespace
        client.tree._from_interaction(it)
        await _drain()
        (root, namespace), = observed
        assert root is client.game_commands[game.key].roots["help"]
        assert namespace is not empty and isinstance(namespace, discord.app_commands.Namespace)
        assert calls[0][0] is game

    # A first read before _call must not be necessary, including on the shared route.
    entered = False
    invoke = client.tree._call

    async def mark(it):
        nonlocal entered
        entered = True
        await invoke(it)

    def guard(descriptor):
        def read(it):
            assert entered
            return descriptor.__get__(it, type(it))
        return property(read)

    cls = discord.Interaction
    with patch.object(cls, "command", guard(vars(cls)["command"])), \
            patch.object(cls, "namespace", guard(vars(cls)["namespace"])), \
            patch.object(client.tree, "_call", mark), _responses(client) as calls:
        client._connection.parse_interaction_create(_payload(None, 2, name="help"))
        await _drain()
        assert entered and calls[0][0] is game


async def _presses(client):
    import discord
    from engine import launch
    from engine.discord import announcer, bot, controls, recovery

    first, second = client.started["coc"], client.started["im"]

    def snapshot(game):
        path = Path(client.database_paths[game.key])
        return path.read_bytes(), sorted(path.parent.glob(path.name + "-*"))

    timed = asyncio.get_running_loop().create_future()

    class ShortView(discord.ui.View):
        async def on_timeout(self):
            timed.set_result(launch.peek())

    with launch.using(second):
        other = controls.stamped("corruption:open")
        assert other.startswith("^00")
        assert client.tree.get_command("check") is None
        client._connection.store_view(ShortView(timeout=0.01))
    assert await asyncio.wait_for(timed, 1) is second
    with launch.using(first), _responses(client):
        old = controls.stamped("old")
        assert old == "!00old"
        it = discord.Interaction(data=_payload(other), state=client._connection)
        assert not recovery.admit(it, gateway=True)
        plain = client.game_commands["coc"].roots["check"].extras["plain_check"]
        assert client.tree.get_command("check").extras["plain_check"] is plain
    assert not client.tree.get_commands() and not client.tree.fallback_to_global
    before = snapshot(second)
    assert "restart" in await _press(client, old, first)
    assert "/keeper panel" in await _press(client, "%00old", first)
    assert snapshot(second) == before
    before = snapshot(first)
    assert "/wound corruption" in await _press(client, other, second)
    assert "/wound corruption" in await _press(client, other, second, 5)
    assert snapshot(first) == before
    assert "only in a server" in await _press(client, other, None, guild=False)
    assert "not on this bot" in await _press(client, "~00x", None)
    assert "for /check" in await _request(client, None, name="check", channel=83)
    await _request(client, first, name="check", kind=4, channel=83)

    with _responses(client) as calls, launch.using(second), TestCase().assertLogs(level="ERROR") as errors:
        it.extras["routed_game"] = "coc"
        await announcer.run(it, TestCase().fail)
    assert len(errors.records) == 1 and str(it.id) in errors.output[0]
    assert len(calls) == 1 and "couldn't route" in calls[0][1] and calls[0][2]

    with patch.object(bot, "recovery", wraps=recovery) as admission, TestCase().assertLogs(level="CRITICAL") as logs:
        admission.admit.side_effect = RecursionError
        assert "couldn't route" in await _press(client, other, None)
    assert len(logs.records) == 1 and "game im " in logs.output[0]

    with launch.using(first):
        assert "couldn't route" in await _press(client, other, None)
    with launch.using(second):
        assert "/wound corruption" in await _press(client, other, second)
    with closing(sqlite3.connect(client.store.path)) as db:
        db.execute("BEGIN EXCLUSIVE")
        assert "/wound corruption" in await _press(client, other, second)
    # Simulate stage 10 publishing a committed change in this process.
    client.server_games["81"] = frozenset({"coc"})
    before = snapshot(second)
    refusal = await _press(client, other, None)
    assert second.title + " is off on this server" in refusal and "Manage Server" in refusal
    assert snapshot(second) == before


async def _pause(client):
    from engine import launch
    client.events.append(launch.current().key)
    await client.resume.wait()


async def _finish(client):
    from engine import launch
    client.events.append(launch.current().key + " done")


async def _fail(client):
    from engine import config
    refusal = " ".join(config._universal_values.values())
    if client.resume.is_set():
        raise TypeError(refusal)
    raise SystemExit(refusal)


async def _ready(client):
    client.events, client.resume = [], asyncio.Event()
    with TestCase().assertLogs("engine.discord.universal", "INFO") as logs:
        await client.on_ready()
        await client.ready_tasks["im"]
        await client.on_ready()
        client.resume.set()
        await asyncio.gather(*client.ready_tasks.values())
        assert client.events == ["coc", "coc done"]
        await client.on_ready()
        await asyncio.gather(*client.ready_tasks.values())
    assert client.events == ["coc", "coc done"] * 2
    assert any("Logged in as" in line for line in logs.output)
    assert any("Skipping READY for coc" in line for line in logs.output)
    assert any("failed for im" in line and "SystemExit" in line for line in logs.output)
    assert any("Traceback" in line and "TypeError" in line and "_fail" in line for line in logs.output)
    assert not any(value in line for line in logs.output for value in ("NDMy.test", "432", "918273645", "marker", "pulp"))


async def _startup(root):
    # A second fresh process is necessary: a failed game cannot be retried, and
    # the registry tests have already installed a sheet change under the same key.
    from apps.universal import main
    assert not any(m.startswith(("engine.config", "engine.text", "engine.discord")) for m in sys.modules)
    from engine import launch
    launch.universal()
    from engine import config
    from engine.discord import command_sets, controls, recovery, registry
    from engine.discord.universal import UniversalBot
    from engine.game import resolve
    from engine.storage import connection
    from tools.packages import GAMES, LAUNCHERS
    from types import SimpleNamespace
    import discord

    path = root / "installation"
    path.write_text("DISCORD_TOKEN=NDMy.test\nBOT_APPLICATION_ID=123\n", encoding="utf8")
    with TestCase().assertRaisesRegex(SystemExit, "BOT_APPLICATION_ID") as mismatch:
        config.read_universal(path)
    message = str(mismatch.exception).replace(str(path), "")
    assert all(value not in message for value in ("NDMy", "432", "123"))
    path.write_text("DISCORD_TOKEN=NDMy.test\nBOT_APPLICATION_ID=432\nGAMES=coc,im\nNO_VALUE\n"
                    "COC_ISSUES_URL=https://marker.invalid\nIM_DISCORD_GUILD_ID=918273645\n"
                    f"COC_DEFAULT_RULESET=pulp\nCOC_DB_PATH={root / 'one.db'}\nIM_DB_PATH={root / 'two.db'}\n"
                    f"IM_CONTENT_FILE={Path('tests/im_fixture.json').resolve()}\n", encoding="utf8")
    values = config.read_universal(path)
    assert "NO_VALUE" not in values
    config.configure_universal(values)
    actions = dict(coc=("__main__:_pause", "__main__:_finish"), im=("__main__:_fail", "__main__:_finish"))

    def local(load):
        game = load()
        return replace(game, data_dir=str(root), commands=replace(game.commands, after_ready=actions[game.key]))

    loads = main.descriptions(values, path, GAMES)
    client = UniversalBot(store=root / "choices.db")
    with closing(sqlite3.connect(root / "neighbour")) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE harmless(x)")
    with patch.object(sqlite3, "connect", side_effect=AssertionError), TestCase().assertLogs(level="ERROR"):
        enabled = {k: lambda f=f: local(f) for k, f in loads.items()}
        enabled["broken"] = loads["im"]
        inventory = dict(GAMES, broken=GAMES["im"]._replace(marker="★", settings="broken"))
        assert client.prepare(enabled, bot_settings=path, inventory=inventory) == ("coc", "im"), client.failed
        assert "Illegal game marker" in client.failed["broken"]
    from contextvars import copy_context
    from cocbot.db import startup
    inspect = startup.inspect_read_only
    handles = []

    def inspect_neighbour(file):
        with patch.object(Path, "is_symlink", return_value=True), TestCase().assertRaises(config.ConfigurationError):
            inspect(file)
        with TestCase().assertRaises(config.ConfigurationError):
            inspect(Path("tests/im_fixture.json"))
        db = inspect(file)
        handles.append((db, copy_context()))
        with TestCase().assertRaises(sqlite3.DatabaseError):
            db.execute("INSERT INTO harmless VALUES (1)")
        with TestCase().assertRaises(RuntimeError), connection.using_connection(None, db):
            pass
        return db

    client.store.initialize()
    _enable(client, "coc", "im")
    from engine.storage import migrate
    with launch.using(client._prepared["coc"].game), closing(connection.connect()) as db:
        migrate.migrate(db, through=11)
        original, = db.execute("SELECT lineage FROM control_generation").fetchone()
    with closing(sqlite3.connect(client.store.path)) as db, db:
        db.execute("INSERT INTO legacy VALUES ('432', 'im', ?, 'then')", (original,))
        db.executemany("INSERT INTO server_games VALUES (?, ?, 'owner', 'then')",
                       [("91", "coc"), ("92", "coc"), ("92", "im")])
        db.execute("INSERT INTO channel_games VALUES ('86', '81', 'coc', 'owner', 'then')")
        db.execute("INSERT INTO server_default VALUES ('92', 'im', 'owner', 'then')")
    with patch.object(startup, "inspect_read_only", inspect_neighbour), TestCase().assertLogs(level="WARNING"):
        client.open_games()
    assert "Unknown control" in await _press(client, "★00x", None)
    assert "earlier version" in await _press(client, "!00old", None)
    with TestCase().assertLogs(level="WARNING"):
        client._map_legacy("coc", "different")
    assert "earlier version" in await _press(client, "!00old", None)
    client._map_legacy("coc", original)
    assert handles
    assert not list(root.glob("neighbour-*"))
    for db, context in handles:
        with TestCase().assertRaises(sqlite3.ProgrammingError):
            db.execute("SELECT 1")
        with TestCase().assertRaises(RuntimeError):
            context.run(inspect, root / "neighbour")
    assert tuple(client.started) == ("coc", "im"), client.failed
    assert not any(m.startswith(("moshbot", "apps.mosh_bot")) for m in sys.modules)
    assert LAUNCHERS.intersection(sys.modules) == {main.__name__}
    assert not client.tree.get_commands() and not client.cogs and not hasattr(client, "sheet_changes")
    assert launch.peek() is None
    roots = client.game_commands["coc"].roots
    assert {"language", "report"} <= roots.keys() and callable(roots["check"].extras["plain_check"])
    assert "language" not in client.game_commands["im"].roots
    shared = client.projection(["coc", "im"])
    assert [n for n, keys in shared.owners.items() if keys == ["coc", "im"]] == [
        "campaign", "help", "report", "roll", "rolls"]
    with patch.dict(client.failed, offline="unavailable"):
        for keys in permutations(("im", "offline", "coc")):
            other = client.projection(keys + keys)
            assert other.payload == shared.payload and other.left_out == ("offline",)
        # Disjoint sets need no merged declarations.
        games = {}
        for key, name in (("coc", "report"), ("im", "patron")):
            game = client.game_commands[key]
            games[key] = replace(game, roots={name: game.roots[name]})
        with patch.dict(client.game_commands, games):
            expected = client.projection(["coc", "im", "offline"])
            assert expected.included == ("coc", "im") and expected.left_out == ("offline",)
            for keys in permutations(("coc", "im", "offline")):
                assert client.projection(keys + keys) == expected
    for name in ("db_path", "dead_press"):
        with TestCase().assertRaises(launch.NoGame):
            getattr(client, name)
    for key, game in client.started.items():
        with launch.using(game):
            assert client.db_path == str(config.settings_for(game).DB_PATH)
            assert client.dead_press is resolve(game.commands.dead_press)
            assert ("session" in registry.sheet_changes(client)) == (key == "im")
            with closing(connection.connect_read_only(Path(client.db_path))) as db:
                lineage, = db.execute("SELECT lineage FROM control_generation").fetchone()
            assert controls.active.lineage == lineage
            press = SimpleNamespace(type=discord.InteractionType.component,
                                    data={"custom_id": controls.stamped("x"), "component_type": 2})
            assert recovery.admit(press, gateway=True)
    with launch.using(client.started["coc"]):
        from cocbot.rulesets import default_ruleset
        assert default_ruleset() == "pulp"
        with TestCase().assertRaises(RuntimeError):
            connection.inspect_read_only(root / "neighbour")
    with TestCase().assertRaisesRegex(RuntimeError, "No game started"):
        await client.login("offline")
    await _commands(client)
    await _presses(client)
    await _ready(client)
    await client.close()
    if "prove-exit" in sys.argv:
        # Last action in this child. No gather may observe or propagate the callback's error.
        from engine.discord import help

        async def exhausted(*args):
            print("detached memory failure", flush=True)
            raise MemoryError

        with patch.object(help, "open_page", exhausted), _responses(client):
            client._connection.parse_interaction_create(_payload(None, 2, name="help", guild=92))
            await asyncio.sleep(0.5)
            raise AssertionError("The loop survived a detached MemoryError")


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
        from engine.discord import (
            confirm, controls, decisions, open_build, picker, recovery, registry, sections, sheet_questions,
        )
        from apps.im_bot import extended
        assert confirm.lookup("extended").again is extended.again
        sheet_questions.register_change(bot, "session")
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
    from engine.discord import campaign_confirmations, campaign_screen
    for game, provider, callback in (
        (second, "apps.im_bot.extended:campaign_decisions", extended.publish_archive),
        (first, "engine.discord.campaign_confirmations:decision_kinds", None),
    ):
        assert provider in game.commands.decisions
        sample = replace(game, commands=replace(game.commands, decisions=(provider,)))
        with launch.using(sample), patch.object(campaign_confirmations, "screen", return_value=campaign_screen.Screen()):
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
                patch.object(recovery, "tasks"):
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
    from datetime import datetime, timezone
    from engine.discord import controls
    from engine.storage.generation import Generation
    assert controls.bare("%00x") == "%00x" and Generation("test", 0, datetime.now(timezone.utc)).stamp == "!00"


_opens = []


def _audit(event, args):
    if event == "sqlite3.connect":
        _opens.append(str(args[0]))


if __name__ == "__main__":
    sys.addaudithook(_audit)
    sys.path.insert(0, str(Path.cwd()))
    if sys.argv[1] != "startup":
        sys.modules["dotenv"] = None
    if sys.argv[1] == "universal":
        asyncio.run(_requests())
    elif sys.argv[1] == "startup":
        with TemporaryDirectory() as folder:
            asyncio.run(_startup(Path(folder).resolve()))
    else:
        _separate(sys.argv[1])
