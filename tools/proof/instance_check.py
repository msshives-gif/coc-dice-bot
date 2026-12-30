"""Exercise the real launch path and SQLite recovery without a network or real settings."""
import asyncio
from contextlib import closing
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from engine import instance, launch
from tools.packages import DEFAULT, FIRST, GAMES


def offline(event, args):
    # asyncio creates a local socket pair on Windows.
    if event == "socket.connect" and args[1][0] in ("127.0.0.1", "::1"):
        return
    if event in ("socket.connect", "socket.getaddrinfo"):
        raise AssertionError("Unexpected network operation")


def installation(root):
    for key, game in GAMES.items():
        if key == DEFAULT:
            for name in FIRST.data_files:
                if name.endswith(".json"):
                    path = root / game.data / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes((ROOT / game.data / name).read_bytes())
        else:
            data = root / f"{key}-test-data"
            data.mkdir()
            (data / f"{key}-content.json").write_bytes((ROOT / f"tests/{key}_fixture.json").read_bytes())
    (root / ".env.test").write_text("DISCORD_TOKEN=NDMy.invented.demo\nCOC_DB_PATH=data/test.sqlite3\n")
    (root / "bot.test.settings").write_text("BOT_APPLICATION_ID=432\nBOT_LEGACY_GAME=mosh\n"
                                            "GAMES=coc,im,mosh,eote\n")


def paths(root):
    yield root / "bot-test-data/bot.sqlite3"
    for key in GAMES:
        yield root / (FIRST.data if key == DEFAULT else f"{key}-test-data") / "test.sqlite3"


async def membership(bot):
    """Join in the middle of reconciliation of two absent servers."""
    pub = bot.publisher
    await pub.stop()
    pub.states.update({"789": "pending", "790": "pending"})

    def joined():
        for key in (789, 790):
            bot._connection._guilds[key] = SimpleNamespace(id=key)
            pub.join(str(key))

    asyncio.get_running_loop().call_soon(joined)
    await pub.ready()
    for key in ("789", "790"):
        assert key in pub.queue and key not in pub.removed and key not in pub.deleting
        pub.stale(key)
        assert key in pub.signals
    await pub.stop()
    bot._connection._guilds.clear()
    print("Both joins queued", flush=True)


async def gateway(bot, root, mode):
    from engine.discord import controls
    from engine.table import prompts
    from engine.table.confirmation import Button
    from tests import test_launch_universal as wire

    expected = set(GAMES)
    if mode == "partial":
        expected.remove("im")
    assert set(bot.started) == expected
    await bot.on_ready()
    await asyncio.gather(*bot.ready_tasks.values())
    for key in sorted(expected):
        bot.server_games["81"] = {key}
        with wire._responses(bot) as calls:
            bot._connection.parse_interaction_create(wire._payload(None, 2, name="help"))
            await wire._drain()
        (owner, title, private), = calls
        assert owner is bot.started[key] and title and private
    print("help", len(expected), flush=True)
    if mode == "partial":
        return
    if mode == "terminate":
        await membership(bot)
        with closing(sqlite3.connect(bot.database_paths["im"])) as db, db:
            db.execute("INSERT INTO characters(owner,name,variant) VALUES ('7','unfinished','demo')")
            assert db.in_transaction
            # Windows os.kill(SIGTERM) terminates without dispatching handlers.
            if os.name == "nt":
                asyncio.get_running_loop().call_soon(signal.raise_signal, signal.SIGTERM)
            else:
                asyncio.get_running_loop().call_soon(os.kill, os.getpid(), signal.SIGTERM)
            try:
                await asyncio.Event().wait()
            finally:
                print("gateway unwound", flush=True)

    bot.server_games["81"] = {"mosh"}
    question = root / "question"
    if mode == "start":
        if (root / "established").exists():
            for key in expected:
                with closing(sqlite3.connect(bot.database_paths[key])) as db, db:
                    db.execute("UPDATE control_generation SET started_at=strftime('%Y-%m-%dT%H:%M:%fZ','now','-3 days')")
        with launch.using(bot.started["mosh"]):
            button = Button("start_test", None, "", None, "7", "82", int(time.time()) + 3600, bytes(12), 1)
            prompts.remember(bot.db_path, button, prompts.Asked("roll", {}, False))
            custom = controls.stamped("x" + button.encode()[1:])
            assert custom.startswith("!")
            question.write_text(custom)
        with closing(sqlite3.connect(bot.database_paths["im"])) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO characters(owner,name,variant) VALUES ('7','unfinished','demo')")
            assert db.in_transaction and db.execute("SELECT count(*) FROM characters").fetchone() == (1,)
            (root / "holder").write_text(str(os.getpid()))
            (root / "ready").touch()
            await asyncio.to_thread(sys.stdin.buffer.read, 1)
        return

    for path in paths(root):
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            if path != bot.store.path:
                assert db.execute("SELECT count(*) FROM characters WHERE name='unfinished'").fetchone() == (0,)
    with wire._responses(bot) as calls:
        packet = wire._payload(question.read_text())
        packet["message"]["flags"] = 64
        bot._connection.parse_interaction_create(packet)
        await wire._drain()
    assert any(game is bot.started["mosh"] and "cancel" in (text or "").lower() for game, text, _ in calls)
    with closing(sqlite3.connect(bot.database_paths["mosh"])) as db:
        assert db.execute("SELECT status,answer FROM question_records").fetchall() == [("withdrawn", "cancel")]
    print("integrity 5, cancelled", flush=True)


def child(root, mode):
    sys.addaudithook(offline)
    if mode in ("separate", "other"):
        from cocbot.coc import GAME
        path = root / "fixture"
        if mode == "other":
            path.write_text(f"DISCORD_TOKEN=OTg3.invented.demo\nCOC_DB_PATH={root.as_posix()}/data/test.sqlite3\n")
        else:
            path.write_text("COC_APPLICATION_ID=987\nDISCORD_TOKEN=NDMy.invented.demo\n")
        os.environ["COC_ENV_FILE"] = str(path)
        launch.choose(GAME)
        from engine.discord import bot
        with patch.object(bot, "GameBot", side_effect=AssertionError("Unexpected second copy")):
            bot.main()
        raise AssertionError("Separate launch passed the lock")
    launch.universal()
    import discord
    from apps.universal import main
    from engine import config
    from engine.storage import migrate
    from scripts import run_test_bot as kit

    async def login(http, token):
        print("fake login", flush=True)
        return dict(id="434" if mode == "wrong" else "432", username="fixture", discriminator="0", avatar=None)

    async def application(client):
        return SimpleNamespace(id=435 if mode == "wrong-app" else 432, interactions_endpoint_url=None,
                               flags=discord.ApplicationFlags())

    connected = []

    async def connect(client, **kwargs):
        connected.append(client)
        await gateway(client, root, mode)

    # Keep migrations in the source checkout. Only the installation files live in the sandbox.
    assert migrate.repo_root() == ROOT
    config.repo_root = lambda: root
    kit.ROOT = root
    with patch.object(discord.http.HTTPClient, "static_login", login), \
            patch.object(discord.http.HTTPClient, "get_global_commands", return_value=[]), \
            patch.object(discord.Client, "application_info", application), \
            patch.object(discord.Client, "connect", connect):
        status = main.main(test=kit.TestInstallation())
        if mode == "terminate":
            client, = connected
            assert status == 0 and client.is_closed()
            with closing(sqlite3.connect(root / "im-test-data/test.sqlite3")) as db:
                assert db.execute("SELECT count(*) FROM characters WHERE name='unfinished'").fetchone() == (0,)
            print("no unfinished write")
        return status


def probes(root):
    from scripts.switch_services import lock_owner
    from scripts.switch_files import Stop, identity

    path = root / "holder-probe"
    path.touch()
    table = root / "locks-probe"
    table.touch()
    with patch.object(instance, "exclusive", side_effect=AssertionError("Probe acquired a lock")), \
            patch.object(os, "major", return_value=10, create=True), \
            patch.object(os, "minor", return_value=17, create=True):
        assert lock_owner(path, table) is None
        table.write_text(f"1: FLOCK ADVISORY WRITE 7 0a:11:{path.stat().st_ino} 0 EOF\n")
        assert lock_owner(path, table) == 7
    path.write_bytes(b"example")
    other = root / "other-name"
    os.link(path, other)
    with patch.dict(os.environ, BOT_LOCK_DIR=str(root / "probe-locks")):
        assert instance.database_lock(path) != instance.database_lock(other)
    try:
        identity(path)
    except Stop:
        pass
    else:
        raise AssertionError("Multiple links passed inventory")
    print("Passive probes distinguished open and held. Multiple database links refused.")


def run(root):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DISCORD_", "COC_"))}
    env.update(BOT_LOCK_DIR=str(root / "locks"), BOT_TEST_BOT_ID="432")
    args = [sys.executable, "-I", "-B", "-u", __file__, str(root)]

    def check(mode, status, *lines, login=True, **overrides):
        result = subprocess.run([*args, mode], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, env={**env, **overrides}, timeout=240)
        output = result.stdout.decode("utf8", "replace")
        if (result.returncode != status or ("fake login" in output) != login
                or not all(line in output for line in lines)):
            raise AssertionError(f"{mode} failed (exit {result.returncode})")
        if "invented.demo" in output or "432" in output.split():
            raise AssertionError("Unexpected identity in output")

        if mode != "restart" and "ended without a clean stop" in output:
            raise AssertionError("Unexpected stale lock")

    check("relative", instance.CONFIGURATION, "Use an absolute lock directory", login=False,
          BOT_LOCK_DIR="relative")
    (root / "file").touch()
    check("location", instance.CONFIGURATION, "lock directory must be a directory", login=False,
          BOT_LOCK_DIR=str(root / "file"))
    check("separate", instance.CONFIGURATION, "lock directory must be a directory", login=False,
          BOT_LOCK_DIR=str(root / "file"))
    print("Relative and unusable lock locations refused with exit 78.")
    for mode in ("wrong", "wrong-app"):
        check(mode, instance.CONFIGURATION, "Stopping before setup")
        assert not any(p.exists() for p in paths(root))
    print("Account and application mismatches stopped before any database opened.")
    with (root / "output").open("wb") as stream, subprocess.Popen(
            [*args, "start"], stdin=subprocess.PIPE, stdout=stream, stderr=subprocess.STDOUT, env=env) as first:
        pid = first.pid
        try:
            deadline = time.monotonic() + 240
            while not (root / "ready").exists():
                if first.poll() is not None or time.monotonic() >= deadline:
                    raise AssertionError("First start did not reach the open question")
                time.sleep(.1)
            # A Windows virtual environment can put a small launcher in front of the interpreter.
            pid = int((root / "holder").read_text())
            check("second", instance.SECOND_COPY, f"pid {pid}, started", "apps.universal.main",
                  "checkout", login=False)
            check("separate", instance.SECOND_COPY, "Using the login identity.", f"pid {pid}, started",
                  "apps.universal.main", login=False)
            check("other", instance.SECOND_COPY, f"pid {pid}, started", "apps.universal.main", login=False)
        finally:
            if first.poll() is None:
                os.kill(pid, signal.SIGTERM if os.name == "nt" else signal.SIGKILL)
            first.communicate(timeout=240)
    output = (root / "output").read_bytes()
    assert b"fake login" in output and b"help 4" in output
    print("Four games reached ready and answered /help.")
    print("Separate and universal second copies reported the holder before login.")
    check("restart", 0, f"The previous copy (pid {pid}, started", "ended without a clean stop.",
          "integrity 5, cancelled")
    print("Restart warned, five integrity checks passed, uncommitted write absent, earlier Cancel answered.")
    check("terminate", 0, "gateway unwound", "no unfinished write", "Both joins queued")
    with patch.dict(os.environ, BOT_LOCK_DIR=env["BOT_LOCK_DIR"]):
        databases = list(paths(root))[1:]
        locks = [instance.application_lock("432"), *(instance.database_lock(p) for p in databases)]
        assert all(lock.read_text().endswith("clean\n") for lock in locks)
        with instance.hold("987", "separate", root), instance.databases(databases[:1], "separate", root):
            check("reverse", instance.SECOND_COPY, "launcher separate", login=False)
    print("Different applications excluded each other on one file in both directions.")
    print("Both joins survived READY. Termination unwound the gateway, rolled back and marked a clean stop.")
    (root / "im-test-data/im-content.json").write_text("{")
    check("partial", 0, "help 3", "Failed: im.")
    print("One unreadable input left three games answering.")
    for key in ("mosh", "eote"):
        (root / f"{key}-test-data/{key}-content.json").write_text("{")
    (root / FIRST.data / "occupations/occupations.json").write_text("{")
    check("none", 1, "Stopping before login", login=False)
    print("All inputs unreadable, restartable exit before login.")


if __name__ == "__main__":
    if len(sys.argv) == 3:
        raise SystemExit(child(Path(sys.argv[1]), sys.argv[2]))
    with TemporaryDirectory() as directory:
        folder = Path(directory).resolve()
        if "--established" in sys.argv:
            (folder / "established").touch()
        probes(folder)
        installation(folder)
        run(folder)
