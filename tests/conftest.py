"""Suite-wide set-up for pytest (the tests themselves stay plain unittest).

Test databases do not wait for the disk. SQLite normally asks the operating system to flush every
commit to the disk, which on the owner's machine was about 70% of the suite's time (measured at
d6e1024: 6.4 s of commits and 6.3 s of migration scripts in a 17.8 s run of two test files). No
test checks what survives a power cut, so every connection opened during the tests gets
``PRAGMA synchronous = OFF``. Nothing else about a connection changes: the same SQL runs, in the
same transactions, against the same files. The bot itself is not touched; this file is only
loaded by pytest.

A folder that is already there is not asked for again. The bot makes sure of its database's folder on
every connection (about 25,000 times in a run); on Windows a refused ``mkdir`` costs twenty times
the look that shows the folder is there. With the default mode the outcome of ``Path.mkdir`` is the
same; any other mode goes to the real one.

The suite also prints where its time went, by test file, so growth is seen when it happens.
"""
from __future__ import annotations

import os
import sqlite3
import time
from collections import defaultdict
from pathlib import Path

_real_connect = sqlite3.connect
_real_mkdir = Path.mkdir


def _connect_without_disk_waits(*args, **kwargs):
    conn = _real_connect(*args, **kwargs)
    try:
        conn.execute("PRAGMA synchronous = OFF")
    except sqlite3.OperationalError:
        pass  # a connection opened already inside a transaction keeps SQLite's own setting
    return conn


def _mkdir_unless_there(self, mode=0o777, parents=False, exist_ok=False):
    if exist_ok and mode == 0o777 and os.path.isdir(self):
        return
    _real_mkdir(self, mode, parents, exist_ok)


def pytest_configure(config):
    sqlite3.connect = _connect_without_disk_waits
    Path.mkdir = _mkdir_unless_there


def pytest_unconfigure(config):
    sqlite3.connect = _real_connect
    Path.mkdir = _real_mkdir


# Wall-clock budget for the whole suite on the owner's machine, in seconds. Over it, the summary
# says so; see AGENTS.md ("Working in the code"). A run of a few files is measured against the
# same number, so it only means something for a whole run.
BUDGET_SECONDS = 150

_started = time.perf_counter()
_by_file: dict = defaultdict(float)


def pytest_sessionstart(session):
    global _started
    _started = time.perf_counter()
    _by_file.clear()


def pytest_runtest_logreport(report):
    _by_file[report.nodeid.split("::", 1)[0]] += report.duration


def pytest_terminal_summary(terminalreporter):
    wall = time.perf_counter() - _started
    slowest = sorted(_by_file.items(), key=lambda kv: -kv[1])[:8]
    terminalreporter.write_line("")
    terminalreporter.write_line("time by test file (slowest eight): " + ", ".join(
        f"{name.rsplit('/', 1)[-1]} {secs:.0f}s" for name, secs in slowest))
    state = "within" if wall <= BUDGET_SECONDS else "OVER"
    terminalreporter.write_line(
        f"this run took {wall:.1f}s, {state} the whole suite's budget of {BUDGET_SECONDS}s")
