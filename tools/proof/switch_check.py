"""An invented installation, a complete switch and the way back. No service or network access."""
import asyncio
from contextlib import closing, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from engine import instance, launch
from scripts import switch, switch_commands, switch_files, switch_prepare, switch_services
from scripts.switch_files import FIRST, KEYS, SECOND, SETTINGS, STORE, Stop, digest, output, read, save
from scripts.switch_prepare import encode
from tools.packages import GAMES
from tools.proof.instance_check import offline
from tools.proof.switch_host import add_post

APP = "849271653"
TOKEN = "ODQ5MjcxNjUz.proof.only"
GUILD, OTHER = "852346778", "862346778"
UNITS = ["alpha.service", "beta.service", "shared.service"]


def build(root, established):
    from engine import config
    from engine.bootstrap import bootstrap
    from engine.storage.connection import get_conn
    from engine.table import prompts
    from engine.table.confirmation import Button
    from scripts.switch_files import description

    config.configure_universal({"COC_DEFAULT_RULESET": "pulp"})
    for key, room in zip(KEYS, ("82", "83")):
        item = GAMES[key]
        data = root / item.data
        data.mkdir()
        for name in item.data_files:
            if name.endswith(".json"):
                source = ROOT / item.data / name if key == FIRST else ROOT / "tests/im_fixture.json"
                (data / name).parent.mkdir(parents=True, exist_ok=True)
                output(data / name, source.read_bytes())
        with launch.using(description(key)):
            path = config.settings.DB_PATH
            with get_conn(path) as conn, conn:
                bootstrap(conn)
                conn.execute("UPDATE control_generation SET generation=2")
                if established:
                    conn.execute("UPDATE control_generation SET started_at=strftime('%Y-%m-%dT%H:%M:%fZ','now','-2 days')")
                conn.execute("INSERT INTO campaign_records(name,created_by) VALUES('invented','7')")
                conn.execute("INSERT INTO campaign_links(channel_id,campaign_id,guild_id,added_by) VALUES(?,1,?,'7')",
                             (room, GUILD))
                conn.execute("""INSERT INTO sheet_outbox(interaction_id,channel_id,actor_id,investigator_id,
                             name,field,delivery) VALUES('101',?,'7',1,'sample','name','pending')""", (room,))
                conn.execute("UPDATE sheet_outbox SET old_value='before', new_value='after'")
                add_post(conn, "85", "77" if key == FIRST else "78")
                add_post(conn, room, "76" if key == FIRST else "79")
                if key == SECOND:
                    conn.execute("""INSERT INTO im_patrons VALUES(1,1,'party',
                                    '{"post":["83","88"],"boons":[]}','{"liabilities":[]}')""")
                    conn.execute("INSERT INTO campaign_links(channel_id,campaign_id,guild_id,added_by) "
                                 "VALUES('87',1,?,'7')", (OTHER,))
            button = Button("start_test", None, "", None, "7", room, int(time.time()) + 3600, bytes(12), 1)
            prompts.remember(path, button, prompts.Asked("roll", {}, False))
    output(root / ".env", encode(dict(DISCORD_TOKEN=TOKEN)))
    output(root / GAMES[SECOND].settings, encode(dict(DISCORD_TOKEN="fixture.other.only", IM_APPLICATION_ID="123",
                                                    IM_ISSUES_URL="https://invalid.example/path")))


class Units:
    def __init__(self, root, paths):
        self.state, self.locks, self.calls = {}, {}, []
        for i, name in enumerate(UNITS):
            fragment = Path.home() / ".config/systemd/user" / name
            fragment.parent.mkdir(parents=True, exist_ok=True)
            module = GAMES[KEYS[i]].launcher if i < 2 else "apps.universal.main"
            args = f"{root.as_posix()}/.venv/bin/python -m {module}"
            content = "[Service]\nExecStart=" + args + "\n"
            output(fragment, (content if i < 2 else switch_services.render(root, False)).encode())
            self.state[name] = dict(Id=name, LoadState="loaded", WorkingDirectory=str(root), NeedDaemonReload="no",
                                    InvocationID=f"{i+1:032x}", ExecStart="{ argv[]=" + args + " ; }",
                                    FragmentPath=str(fragment), DropInPaths="", UnitFileState="disabled",
                                    ActiveState="inactive", MainPID="0")
        self.dropin = fragment.parent / "launch.conf"
        output(self.dropin, b"[Service]\nUMask=0077\n")
        self.state[UNITS[0]]["DropInPaths"] = self.dropin.as_posix()
        self.state[UNITS[0]]["UnitFileState"] = "enabled"
        self.no_enable = False
        a, b = [instance.database_lock(p) for p in paths]
        app = instance.application_lock(APP)
        self.locks = [[app, a], [instance.application_lock("123"), b], [app, a, b]]
        self.pids = {}
        with instance.hold(APP, "one", root), instance.hold("123", "two", root), \
                instance.databases(paths, "separate", root):
            pass
        for name in UNITS[:2]:
            self("start", name)

    def __call__(self, action, name, *args):
        self.calls.append((action, name))
        if action == "disable":
            assert name == "--now"
            name, = args
        state = self.state[name]
        if action == "show":
            return state[args[0].split("=")[1]]
        if action == "disable":
            self.pids.pop(int(state["MainPID"]), None)
            state.update(UnitFileState="disabled", ActiveState="inactive", MainPID="0")
        elif action in ("restart", "start"):
            index = UNITS.index(name)
            state.update(ActiveState="active", MainPID=str(index + 10))
            self.pids[index + 10] = self.locks[index]
        else:
            assert action == "enable"
            if not self.no_enable:
                state["UnitFileState"] = "enabled"

    def owner(self, path):
        return next((pid for pid, paths in self.pids.items() if path in paths), None)


class Transport:
    def __init__(self):
        self.roots = {"global": [{"name": "legacy"}]}
        self.servers = [GUILD]
        self.block = None
        self.puts = []
        self.on_read = None

    def __call__(self, token, method, route):
        assert token == TOKEN
        if route.startswith("/users/"):
            return 200, [dict(id=g) for g in self.servers]
        key = route.split("/")[-2] if "/guilds/" in route else "global"
        if self.block == key:
            return 403, None
        if method == "PUT":
            self.puts.append(key)
            self.roots[key] = []
        elif self.on_read:
            if self.on_read(key):
                return 429, {"retry_after": 0}
        return 200, self.roots[key]


def wire():
    """Exercise the REST adapter itself under the same connection guard."""
    with patch.object(switch_commands, "HTTPSConnection") as connection:
        client = connection.return_value
        reply = client.getresponse.return_value
        reply.status = 200
        reply.read.return_value = b"[]"
        api = switch_commands.Registration(TOKEN, APP)
        assert api.commands(GUILD, clear=True) == []
        connection.assert_called_with("discord.com", timeout=30)
        route = f"/api/v10/applications/{APP}/guilds/{GUILD}/commands"
        assert [(method, url, body) for (method, url, body, headers), _ in client.request.call_args_list] == [
            ("PUT", route, b"[]"), ("GET", route + "?with_localizations=true", None)]
        assert all(call.args[3]["Authorization"] == "Bot " + TOKEN for call in client.request.call_args_list)
        assert client.close.call_count == 2
    print("Registration transport checked with two offline requests.")


def published(root, data, transport):
    from engine.discord.publication import digest as fingerprint
    from engine.storage.bot_store import BotStore, Published

    store = BotStore(root / STORE)
    for guild, expected in data["sets"].items():
        transport.roots[guild] = deepcopy(expected["payload"])
        row = Published(fingerprint(expected["payload"]), expected["owners"], "published", "day", len(expected["owners"]))
        with closing(sqlite3.connect(root / STORE)) as db:
            store.record(db, APP, guild, row, {})


def rejected_changes(call, final, root, units, transport, record):
    for field, bound in (("default_member_permissions", "8"), ("name_localizations", {"zh-CN": "other"}),
                         ("contexts", [1]), ("nsfw", True)):
        with patch.dict(transport.roots[GUILD][0], {field: bound}):
            call(final, "commands", "clear-globals", refused="fetched")
    check = next(cmd for cmd in transport.roots[GUILD] if cmd["name"] == "check")
    option = next(o for o in check["options"] if o["name"] == "bullets")
    for field, bound in (("max_value", 1), ("min_value", 9), ("min_length", 4), ("max_length", 9),
                         ("channel_types", [1]), ("choices", [{"name": "other", "value": 7}])):
        with patch.dict(option, {field: bound}):
            call(final, "commands", "clear-globals", refused="fetched")

    def invalidate(key):
        if key == OTHER:
            with closing(sqlite3.connect(root / STORE)) as db, db:
                db.execute("UPDATE published SET digest=''")

    transport.on_read = invalidate
    call(final, "commands", "clear-globals", refused="stale")
    published(root, record, transport)
    for limited in (False, True):
        def restart(key):
            if key == OTHER:
                transport.on_read = None
                units.state[UNITS[2]]["InvocationID"] = ("a" if limited else "b") * 32
                return limited

        transport.on_read = restart
        call(final, "commands", "clear-globals", refused="invocation")
        call(final, "commands", "clear-globals", refused="invocation")
        call(final, "active")
    assert not transport.puts and transport.roots["global"]
    print("Ten changed declarations, stale receipts and two changed invocations blocked before PUT.")


def missing_evidence(call, work, established):
    """Disturb only the disposable rehearsal after the restart has verified both writes."""
    run = subprocess.run
    label = "campaign count" if established else "concealed code"

    def omit(args, **options):
        if args[-1] == SECOND and str(args[-2]).endswith("switch_host.py"):
            copy = Path(options["cwd"])
            record = copy / "writes.json"
            rows = read(record)
            if established:
                game = GAMES[SECOND]
                with closing(sqlite3.connect(copy / game.data / game.data_files[0])) as db, db:
                    changed = db.execute("DELETE FROM campaign_counts WHERE campaign_id=?",
                                         (rows[SECOND]["campaign"],))
                    assert changed.rowcount == 1
            else:
                rows[SECOND]["secret"][2] = None
                record.write_text(json.dumps(rows), encoding="utf8")
        return run(args, **options)

    with patch.object(subprocess, "run", omit):
        call(work, "rehearse", refused=f"Offline {SECOND} check failed: {label}.")
    assert not (work / "rehearsed.json").exists()
    print("Missing", label, "blocked the separate return.")


def exercise(tmp, established):
    from engine import config
    from engine.storage import migrate
    assert migrate.repo_root() == ROOT
    root = tmp / "checkout"
    root.mkdir()
    os.chdir(root)
    config.repo_root = lambda: root
    os.environ.update(COC_ENV_FILE=str(root / ".env"), COC_DEFAULT_RULESET="pulp", BOT_LOCK_DIR=str(tmp / "locks"))
    build(root, established)
    paths = [root / GAMES[k].data / GAMES[k].data_files[0] for k in KEYS]
    units = Units(root, paths)
    transport = Transport()
    services = switch_services.Services(root, units)
    before = {p: digest(p) for p in root.rglob("*") if p.is_file()}
    prior, final = tmp / "running", tmp / "final"
    options = tmp / "options"
    save(options, {"IM_ISSUES_URL": "https://invalid.example/path"})

    def call(work, action, *args, refused=False):
        command = switch.arguments([action, "--work", str(work), *map(str, args)])
        launch.reset_for_offline_proof()
        out = StringIO()
        with redirect_stdout(out):
            try:
                switch.dispatch(command, root, "release", services, transport)
            except Stop as error:
                assert not re.search(r"\d{7}|proof.only|ODQ5|pulp|fixture.other|invalid.example", str(error))
                if isinstance(refused, str):
                    assert refused in str(error)
                if not refused:
                    raise
            else:
                assert not refused
        result = out.getvalue()
        assert not re.search(r"\d{7}|proof.only|ODQ5|pulp|fixture.other|invalid.example", result)
        return result

    def scan(work):
        result = call(work, "inventory", "--db", f"{FIRST}={paths[0]}", "--db", f"{SECOND}={paths[1]}")
        assert result.count("questions 1 pending 1") == 2 and "both activity 1" in result and "board 1" in result

    def command_line(pid):
        name = UNITS[pid - 10]
        import shlex
        return shlex.split(units.state[name]["ExecStart"].split("argv[]=")[1].split(" ;")[0])

    with patch.object(switch_services, "command_line", command_line), \
            patch.object(switch_services, "synced", return_value=True) as synced, \
            patch.object(switch_services, "discovered", lambda pid, folder: units.pids[pid]), \
            patch.object(switch_services, "lock_owner", units.owner), patch.object(switch_services, "unused", return_value=0):
        deploy = ["--units", *UNITS, "--db", f"{FIRST}={paths[0]}", "--db", f"{SECOND}={paths[1]}"]
        with patch.dict(os.environ, DISCORD_GUILD_ID=GUILD):
            call(prior, "deployment", "baseline", *deploy, refused="Development server cleanup")
        call(prior, "deployment", "baseline", *deploy)
        with patch.dict(units.state[UNITS[1]], ExecStart="wrong"):
            call(prior, "deployment", "first", *deploy, refused="launcher")
        with patch.object(switch_services, "discovered", return_value=[]):
            call(prior, "deployment", "first", *deploy, refused="locks")
        assert not any(op == "restart" for op, _ in units.calls)
        call(prior, "deployment", "first", *deploy)
        call(prior, "deployment", "second", *deploy)
        scan(prior)
        print("Two backups checked, two questions, two pending deliveries, one board and one shared channel.")
        call(prior, "servers", "--second-count", 1, refused="server count")
        with patch.dict(os.environ, BOT_TEST_BOT_ID=APP):
            call(prior, "servers", "--second-count", 2, refused=True)
        assert not (prior / "servers.json").exists()
        assert "second only 1" in call(prior, "servers", "--second-count", 2)
        print("First membership fetched, one invitation needed.")
        args = ["--units", *UNITS, "--approved-second-options"]
        second_file = root / GAMES[SECOND].settings
        call(prior, "prepare", "--units", *UNITS, "--options", second_file, refused="operator file")
        source = second_file.read_bytes()
        second_file.write_bytes(source + b"IM_UNKNOWN=private\n")
        call(prior, "prepare", *args, refused="unknown")
        assert not (prior / "prepared").exists()
        second_file.write_bytes(source)
        with patch.object(switch_prepare, "validate", side_effect=Stop("Projection refused")):
            call(prior, "prepare", *args, refused="Projection")
        assert not (prior / "prepared").exists()
        result = call(prior, "prepare", *args)
        assert "Running services" in result and "IM_ISSUES_URL" in result
        draft = (prior / "prepared" / SETTINGS).read_bytes()
        assert b"fixture.other" not in draft and b"IM_APPLICATION_ID" not in draft and b"invalid.example" in draft
        print("Both units verified before restart. Development cleanup and unknown second options refused.")
        assert b"DISCORD_TOKEN" not in (prior / "prepared" / SETTINGS).read_bytes() and b"pulp" in (prior / "prepared" / SETTINGS).read_bytes()
        print("Running preparation kept the environment override and omitted credentials.")
        call(prior, "stop", refused="Running rehearsal")
        missing_evidence(call, prior, established)
        rehearsal = call(prior, "rehearse")
        assert "concealed codes answered after return 1" in rehearsal
        assert "campaign counts read after return 1" in rehearsal
        print(rehearsal, end="")
        call(prior, "install", refused=True)
        dropin = units.dropin.read_bytes()
        units.dropin.write_bytes(dropin + b"# change\n")
        call(prior, "stop", refused="Recorded unit differs")
        assert not any(op == "disable" for op, _ in units.calls)
        units.dropin.write_bytes(dropin)
        call(prior, "stop")
        assert call(prior, "stopped").endswith("stopped 2 free locks 4\nuninspectable other processes 0\n")
        scan(final)
        output(tmp / "first", (GUILD + "\n").encode())
        assert "second only 1" in call(final, "servers", "--from", tmp / "first", "--second-count", 2)
        with patch.object(switch, "second_options", side_effect=AssertionError("Missing authorization")):
            call(final, "prepare", "--units", *UNITS, "--options", options, "--previous", prior)
        print(call(final, "rehearse"), end="")
        with patch.object(switch_prepare, "validate", side_effect=Stop("Changed projection")):
            call(final, "install", refused="projection")
        assert not (root / STORE).exists() and not (root / SETTINGS).exists()
        def interrupt(path, data):
            if path == root / SETTINGS:
                raise OSError
            output(path, data)

        with patch.object(switch_prepare, "output", interrupt):
            call(final, "install", refused=True)
        assert (root / STORE).exists() and not (root / SETTINGS).exists()
        call(final, "installed", refused=True)
        call(final, "install", refused=True)
        call(final, "install", "--resume")
        call(final, "installed")
        print("Failed projection published nothing. Partial pair detected and resumed.")
        call(final, "install", refused=True)
        assert all(digest(p) == h for p, h in before.items())
        assert {p.relative_to(root) for p in root.rglob("*") if p.is_file() and p not in before} == {STORE, Path(SETTINGS)}
        with closing(sqlite3.connect(root / STORE)) as db:
            assert dict(db.execute("SELECT channel_id,game FROM channel_games")) == {"82": FIRST, "83": SECOND, "87": SECOND}
            assert db.execute("SELECT count(*) FROM server_default").fetchone() == (0,)
        print("Private lists, final preparation and exclusive installation checked. Live hashes unchanged.")
        with (root / SETTINGS).open("ab") as stream:
            stream.write(encode({"DISCORD_TOKEN": TOKEN}))
        units("start", UNITS[2])
        transport.servers.append(OTHER)
        call(final, "commands", "clear-globals", refused="invocation")
        call(final, "active")
        call(final, "commands", "clear-globals", refused="stale")
        record = read(final / "prepared/switch.json")
        published(root, record, transport)
        rejected_changes(call, final, root, units, transport, record)
        call(final, "commands", "clear-globals")
        assert "globals 0" in call(final, "commands", "count")
        print("Global removal waited for two verified sets.")
        call(final, "back", "--units", *reversed(UNITS), refused=True)
        unit = Path(units.state[UNITS[0]]["FragmentPath"])
        original_unit = unit.read_bytes()
        unit.write_bytes(original_unit + b"# changed\n")
        call(final, "back", refused="Recorded unit differs")
        assert units.state[UNITS[2]]["ActiveState"] == "active"
        unit.write_bytes(original_unit)
        units.state[UNITS[1]]["ActiveState"] = "failed"
        if established:
            units.no_enable = True
            call(final, "back", refused="enablement")
            assert units.state[UNITS[0]]["UnitFileState"] == "disabled"
            units.no_enable = False
            units("enable", UNITS[0])
            print("A missed enablement was reported.")
        else:
            assert "failed separate unit without process" in call(final, "back")
        assert [units.state[u]["UnitFileState"] for u in UNITS] == ["enabled", "disabled", "disabled"]
        assert (root / SETTINGS).exists() and (root / STORE).exists()
        print("The way back restored both starts and one enablement.")
        transport.roots["global"] = [dict(name="old")]
        call(final, "commands", "clear-guilds", refused=True)
        synced.return_value = False
        call(final, "commands", "clear-guilds", "--global-uploads-seen", refused=True)
        assert transport.puts == ["global"]
        synced.return_value = True
        transport.block = OTHER
        assert "servers left 1" in call(final, "commands", "clear-guilds", "--global-uploads-seen", refused=True)
        transport.block = None
        assert "servers left 0" in call(final, "commands", "clear-guilds", "--global-uploads-seen")
        print("Confirmed guild removal, partial permission refusal and retry checked.")


if __name__ == "__main__":
    sys.addaudithook(offline)
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    launch.universal()
    wire()
    original = Path.cwd()
    for key in list(os.environ):
        if key.startswith(("DISCORD_", "COC_", "IM_", "BOT_")):
            del os.environ[key]
    with TemporaryDirectory() as folder, patch.object(Path, "home", return_value=Path(folder).resolve()):
        try:
            exercise(Path(folder).resolve(), len(sys.argv) > 1)
        finally:
            os.chdir(original)
