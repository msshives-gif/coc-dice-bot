"""Switch gates with invented files, no gateway or service manager."""
import asyncio
from contextlib import closing
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

import pytest

from engine import instance
from engine.storage.bot_store import BotStore
from scripts import switch_commands as registration
from scripts import switch_services
from scripts.switch import arguments
from scripts.switch_files import FIRST, KEYS, SECOND, Stop, backup, digest, private, save, workspace
from scripts.switch_prepare import plan, seed
from scripts.switch_services import previous, validate_units


def test_uninspectable_peers(tmp_path, monkeypatch):
    root = tmp_path / "checkout"
    table = tmp_path / "proc"
    proc = table / "17"
    fd = proc / "fd" / "0"
    fd.parent.mkdir(parents=True)
    fd.touch()
    cmd = proc / "cmdline"
    monkeypatch.setattr(switch_services, "PROC", table)
    monkeypatch.setattr(os, "getuid", lambda: proc.stat().st_uid, raising=False)
    stat = Path.stat

    def denied(path, *args, **kwargs):
        if path == fd:
            raise PermissionError
        return stat(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "stat", denied)
        cmd.write_bytes(b"/usr/lib/systemd/systemd\0--user\0")
        assert switch_services.unused([], root) == 1
        with pytest.raises(PermissionError):
            switch_services.discovered(17, root)
        for argv in ([root / ".venv/bin/python", "-m", "apps.universal.main"],
                     ["/usr/bin/python3.12"], ["wrapper", root / "scripts/switch.py"]):
            cmd.write_bytes(b"\0".join(map(os.fsencode, argv)))
            with pytest.raises(Stop, match="Python or checkout process"):
                switch_services.unused([], root)
        cmd.write_bytes(b"")
        with pytest.raises(Stop, match="read the command line"):
            switch_services.unused([], root)
        cmd.unlink()
        with pytest.raises(Stop, match="read the command line"):
            switch_services.unused([], root)
    with pytest.raises(Stop, match="A file is still open."):
        switch_services.unused([fd], root)


def test_different_applications(tmp_path, monkeypatch):
    monkeypatch.setenv("BOT_LOCK_DIR", str(tmp_path / "locks"))
    path = tmp_path / "live.db"
    other = tmp_path / "other.db"
    with instance.hold("321", "one", tmp_path), instance.databases([path], "one", tmp_path):
        with instance.hold("456", "two", tmp_path), instance.databases([other], "two", tmp_path):
            with pytest.raises(instance.Held) as error:
                with instance.databases([tmp_path / "child/../live.db"], "two", tmp_path):
                    pytest.fail("Overlapping writers")
            assert error.value.code == 73 and "launcher one" in str(error.value)
            assert instance.database_lock(path).name not in str(error.value)
    assert not path.exists() and not other.exists()


@pytest.fixture
def outside_checkout():
    # pytest's --basetemp can be inside the real checkout. Only the invented repo should be inside Git.
    with TemporaryDirectory() as folder:
        yield Path(folder).resolve()


def test_private_backup(outside_checkout):
    checkout = outside_checkout / "repo"
    (checkout / ".git").mkdir(parents=True)
    with pytest.raises(Stop):
        workspace(checkout / "inside", outside_checkout / "different")
    assert not (checkout / "inside").exists()
    work = workspace(outside_checkout / "outside", checkout)
    if os.name == "posix":
        work.chmod(0o755)
        with pytest.raises(Stop):
            workspace(work, checkout)
        work.chmod(0o700)
    source = checkout / "game.db"
    with closing(sqlite3.connect(source)) as db:
        db.execute("CREATE TABLE facts(fact TEXT)")
        db.execute("INSERT INTO facts VALUES('saved')")
        db.commit()
        before = digest(source)
        target = work / "backup.db"
        backup(source, target)
        with pytest.raises(FileExistsError):
            backup(source, target)
    with closing(sqlite3.connect(private(target))) as db:
        assert db.execute("SELECT fact FROM facts").fetchall() == [("saved",)]
    assert digest(source) == before and list(work.iterdir()) == [target]
    assert set(checkout.iterdir()) == {checkout / ".git", source}
    with closing(sqlite3.connect(source)) as db:
        assert db.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
    with pytest.raises(Stop):
        backup(source, work / "wal.db")
    assert list(work.iterdir()) == [target] and set(checkout.iterdir()) == {checkout / ".git", source}


def test_channel_choices(tmp_path):
    rows = {
        FIRST: dict(locations={"31": "18", "32": "18", "33": "18"}, channels=["31", "32", "33"], links={}),
        SECOND: dict(locations={"34": "19"}, channels=["32", "34", "35"], links={"33": 1}),
    }
    games, chosen, left = plan(rows, {"18"}, {"18", "19"}, {})
    store = BotStore(tmp_path / "store")
    asyncio.run(seed(store, games, chosen, "321", "lineage"))
    enabled, channels, defaults, legacy, _, _ = store.load("321")
    assert enabled == {"18": set(KEYS), "19": {SECOND}}
    assert left == 3 and channels == {"31": FIRST, "34": SECOND} and not defaults
    assert legacy == (FIRST, "lineage")


def test_rate_and_permission(capsys):
    delays, calls = [], []

    def transport(token, verb, route):
        calls.append(verb)
        if len(calls) == 1:
            return 429, {"retry_after": 2.5}
        if len(calls) == 4:
            return 403, {"message": "private"}
        return 200, []

    api = registration.Registration("NDMy.invented.example", "432", transport, delays.append)
    assert api.commands(clear=True) == []
    assert calls == ["PUT", "PUT", "GET"] and delays == [2.5]
    with pytest.raises(Stop, match="Permission refused"):
        api.commands("123")
    assert not capsys.readouterr().out


def test_refuse_unrecorded_and_other_application(tmp_path, capsys):
    with pytest.raises(FileNotFoundError):
        previous(tmp_path, tmp_path, "revision", [])
    with pytest.raises(Stop):
        validate_units(["one.service", "one.service", "shared.service"])
    with pytest.raises(SystemExit):
        arguments(["commands", "clear-globals", "--application", "second", "--work", "849271653"])
    out = capsys.readouterr()
    assert "849271653" not in out.err and not out.out and not list(tmp_path.iterdir())


def test_sync_failure_never_publishes_manifest(tmp_path, monkeypatch):
    def fail(fd):
        raise OSError("write failed")

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", fail)
        with pytest.raises(OSError):
            save(tmp_path / "manifest", {})
    assert not list(tmp_path.iterdir())
    save(tmp_path / "manifest", {"ready": True})
    with pytest.raises(FileExistsError):
        save(tmp_path / "manifest", {})
    assert (tmp_path / "manifest").read_text().strip() == '{"ready": true}'


def test_overlapping_active_links_hold_preparation():
    rows = {key: dict(links={"31": 1}) for key in KEYS}
    with pytest.raises(Stop, match="Overlapping link"):
        plan(rows, {"18"}, {"18"}, {})


def test_command_defaults_preserve_effective_constraints():
    declared = dict(name="name", description="choose", nsfw=False, integration_types=None,
                    default_member_permissions=None, options=[dict(name="input", type=3, required=False)])
    fetched = dict(id="1", name="name", description="choose", type=1, contexts=[0], default_permission=True,
                   options=[dict(type=3, name="input", autocomplete=False, choices=[])])
    assert registration.structure(declared) == registration.structure(fetched)
    assert registration.structure(declared) != registration.structure(dict(fetched, default_member_permissions="0"))
    fetched["options"][0]["max_length"] = 1
    assert registration.structure(declared) != registration.structure(fetched)


def test_reverify_before_each_rate_limited_clear():
    events = []

    def request(token, method, route):
        events.append(method)
        if events.count("PUT") == 1:
            return 429, {"retry_after": 0}
        pytest.fail("Changed serving process must prevent another PUT")

    def verify():
        events.append("check")
        if "wait" in events:
            raise Stop("Process changed")

    api = registration.Registration("NDMy.invented.example", "432", request, lambda _: events.append("wait"))
    api.before_clear = verify
    with pytest.raises(Stop, match="Process changed"):
        api.commands(clear=True)
    assert events == ["check", "PUT", "wait", "check"]
