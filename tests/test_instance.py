"""Offline lifetime, setup and restart policy checks."""
from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import subprocess
import sys

import pytest

from engine import instance
from scripts import set_token, unit
from tests.test_test_bot_kit import invented


def test_copy_and_stop(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("BOT_LOCK_DIR", str(tmp_path))
    application = "829104732"
    with instance.hold(application, "apps.universal.main", tmp_path):
        with pytest.raises(instance.Held) as conflict:
            with instance.hold(application, "separate", tmp_path.parent):
                pytest.fail("Second copy admitted")
        line = str(conflict.value)
        assert all(s in line for s in (f"pid {os.getpid()}", "started", "apps.universal.main", str(tmp_path)))
        assert application not in line and conflict.value.code == instance.SECOND_COPY
        lock, = tmp_path.iterdir()
        assert application not in lock.name and application not in lock.read_text()
        # An ordinary child alive after the parent unlocks must not retain the descriptor.
        child = subprocess.Popen([sys.executable, "-I", "-c", "import sys; sys.stdin.read()"],
                                 close_fds=False, stdin=subprocess.PIPE)
    try:
        assert child.poll() is None and lock.read_text().endswith("clean\n")
        with instance.hold(application, "separate", tmp_path), instance.hold("933244", "other", tmp_path):
            assert not caplog.records
    finally:
        child.communicate()


def test_abrupt_stop(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("BOT_LOCK_DIR", str(tmp_path))
    script = """
import os, sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from engine import instance
with instance.hold("10001", "helper", Path.cwd()):
    assert "discord" not in sys.modules
    os._exit(4)
"""
    stopped = subprocess.run([sys.executable, "-I", "-B", "-c", script])
    assert stopped.returncode == 4
    with instance.hold("10001", "other", tmp_path):
        warning, = caplog.messages
        assert warning.startswith("The previous copy (pid ") and "started" in warning
        assert warning.endswith("ended without a clean stop.")
    with instance.hold("10001", "other", tmp_path):
        assert len(caplog.messages) == 1


def test_unit(tmp_path):
    test = unit.render(tmp_path, True)
    live = unit.render(tmp_path, False)
    assert "scripts/run_test_bot.py --universal" in test
    assert "-m apps.universal.main" in live
    for text in (live, test):
        assert "Restart=on-failure" in text and "KillSignal=SIGINT" in text
        assert f"RestartPreventExitStatus={instance.SECOND_COPY} {instance.CONFIGURATION}" in text
        assert "StartLimitIntervalSec=0" in text and "RestartMaxDelaySec=3min" in text
        assert "TOKEN" not in text and ".settings" not in text
    with pytest.raises(ValueError):
        unit.render(tmp_path / "x%p", True)


def test_universal_rotation(tmp_path, monkeypatch):
    monkeypatch.setattr(set_token, "ROOT", tmp_path)
    monkeypatch.setenv("BOT_TEST_BOT_ID", "75301")
    path = tmp_path / "bot.settings"
    original = "BOT_APPLICATION_ID=75302\nGAMES=mosh\n"
    output = StringIO()
    with redirect_stdout(output):
        for text, value in (("GAMES=mosh\n", "75302"), (original, "75303"),
                            (original.replace("75302", "75301"), "75301")):
            path.write_text(text)
            monkeypatch.setattr(sys, "stdin", StringIO(invented(value)))
            with pytest.raises(SystemExit):
                set_token.main(["universal", "--stdin"])
            assert path.read_text() == text
        path.write_text(original)
        monkeypatch.setattr(sys, "stdin", StringIO(invented("75302")))
        set_token.main(["universal", "--stdin"])
    assert path.read_text() == original + "DISCORD_TOKEN=" + invented("75302") + "\n"
    assert list(tmp_path.iterdir()) == [path]
    assert output.getvalue() == "Restart the universal service.\n"


def test_launcher_boundary(tmp_path, monkeypatch, capsys):
    from dataclasses import replace
    from unittest.mock import patch
    from apps.universal import main
    from engine import config, launch
    from engine.discord import bot
    from scripts import run_test_bot as kit

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BOT_LOCK_DIR", str(tmp_path / "locks"))
    monkeypatch.setenv("BOT_TEST_BOT_ID", "75431")
    for name in ("COC_DB_PATH", "DISCORD_TOKEN", "COC_ENV_FILE", "COC_APPLICATION_ID"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(kit, "ROOT", tmp_path)
    monkeypatch.setattr(config, "repo_root", lambda: tmp_path)
    monkeypatch.setattr(bot, "settings", replace(bot.settings, DISCORD_TOKEN=invented("75431"), ROOT=tmp_path))
    with instance.hold("75431", "apps.universal.main", tmp_path), patch.object(bot, "GameBot") as factory:
        with pytest.raises(SystemExit) as refused:
            bot.main()
        assert refused.value.code == instance.SECOND_COPY
        assert "launcher apps.universal.main" in capsys.readouterr().err
        factory.assert_not_called()

    monkeypatch.setattr(launch, "_universal", True)
    monkeypatch.setattr(launch, "_game", None)
    monkeypatch.setattr(launch, "_offered", None)
    settings = tmp_path / "bot.test.settings"
    shared = tmp_path / ".env.test"
    ok = "GAMES=coc,im,mosh,eote\nBOT_APPLICATION_ID=75431\nBOT_LEGACY_GAME=mosh\n"
    for text, identity, path, reason in (
        (ok, "75432", "data/test.db", "Use a test token that matches"),
        (ok.replace("75431", "75433"), "75431", "data/test.db", "DISCORD_TOKEN does not match"),
        (ok + "DISCORD_TOKEN=unexpected\n", "75431", "data/test.db", "Keep the shared test token out"),
        (ok, "75431", "data/coc_journal.sqlite3", "Use separate test paths."),
        (ok, "75431", "bot-data/bot.sqlite3", "Use separate test paths."),
        (ok, "75431", "mosh-test-data/test.sqlite3-wal", "Choose the first game's test database."),
        (ok, "75431", "mosh-test-data/test.sqlite3", "Use separate test paths."),
    ):
        settings.write_text(text)
        shared.write_text(f"DISCORD_TOKEN={invented(identity)}\nCOC_DB_PATH={path}\n")
        with patch.object(main, "run") as run:
            assert main.main(test=kit.TestInstallation()) == instance.CONFIGURATION
            run.assert_not_called()
        line, = capsys.readouterr().err.splitlines()
        assert line.startswith(reason) and identity not in line and "unexpected" not in line
        assert settings.read_text() == text
        assert not list(tmp_path.rglob("*.sqlite3"))

    class Failure:
        def start(self, run):
            raise RuntimeError("hidden detail")

    assert main.main(test=Failure()) == 1
    log = capsys.readouterr().err
    assert "test_instance.py" in log and "in start" in log and log.endswith("RuntimeError\n")
    assert "hidden detail" not in log

    with patch.object(instance, "exclusive", side_effect=PermissionError):
        assert main.main(test=kit.TestInstallation()) == instance.CONFIGURATION
    assert capsys.readouterr().err == "The lock directory and file must be readable and writable.\n"
