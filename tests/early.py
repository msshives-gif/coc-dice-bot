"""Child interpreters started when the run begins, so they work while the in-process tests run.

A test whose work happens in a separate interpreter used to wait for it in turn; the suite runs one test at a
time, so those waits added up to about a quarter of the whole run. A test marked with `ahead` names a starter;
once collection is done (`tests/conftest.py`), the starter of every selected test is called, in the order the
tests will run, and hands its children to a small pool. The test itself calls the same starter, gets the same
futures and checks their results: the checks, the children and their arguments are what they were, only the
moment each child starts moves. Run without the hook (a single test under another runner), a starter starts its
work when the test asks for it.

The pool, the results and the folders belong to one pytest session: `begin` at the session's start, `end` at its
finish. A second session in the same interpreter (`pytest.main()` called twice) starts its children again and
never sees the first one's results.

A child started with `run` writes its stdout and stderr to two files in a folder of its own, never to pipes, so
whatever it wrote before it failed, timed out or was stopped is read back from those files, and nothing it
started can hold the read up. Only the worker thread that started a child ever stops it, through its own Popen
handle: when its timeout passes, or when the session has ended. `end` only asks: it drops the children not yet
started, flags the running ones and waits a bounded time for their workers; it never signals a process itself.
Then every folder handed out by `folder` is removed.

Every wait is bounded. A test waits for its future at most its child's timeout plus `MARGIN` seconds from the
moment that child started; a future with no such child (still queued, or doing its work some other way) is waited
for at most `PATIENCE` seconds. `end` waits at most `END_WAIT` seconds and returns the workers it gave up on.

Known limits. A process a child starts is left alone when the child stops, exactly as `subprocess.run` with a
timeout left it: it runs on until it finishes by itself, and on Windows a file it still holds open in the child's
folder keeps that folder from being removed. A session created outside pytest (a starter called under another
runner) is never ended, so its children finish within their own timeouts.

Children take what they need from the arguments they are given, never from `os.environ` at the moment they
start: an in-process test may be patching the environment while a child is being started in the background, so
a starter copies the environment in the main thread, when it is called.
"""
from __future__ import annotations

from concurrent.futures import CancelledError, Future, ThreadPoolExecutor, wait
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time

# Few enough to leave the machine to the in-process tests; enough that every child is done long before its test.
WORKERS = 6
# After a child's own timeout: the kill, the wait for the killed child (KILLED_WAIT) and reading its two files.
MARGIN = 30
KILLED_WAIT = 10
# A future without a child to time it: still queued (each worker ahead of it is bounded by its own child) or a
# starter that does its work some other way. Longer than the longest child timeout in the suite (120 s).
PATIENCE = 300
# At the end of a session the running workers see the flag within POLL, stop their child and wait KILLED_WAIT.
END_WAIT = 20
POLL = 0.1

_lock = threading.Lock()
_session: _Session | None = None
_here = threading.local()


class _Session:
    def __init__(self):
        self.pool = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="early-child")
        self.lock = threading.Lock()
        self.started: dict = {}
        self.folders: list = []
        self.ended = threading.Event()

    def end(self) -> list:
        self.ended.set()
        with self.lock:
            futures = list(self.started.values())
        for future in futures:
            future.cancel()  # only the ones not yet running
        self.pool.shutdown(wait=False, cancel_futures=True)
        wait([future for future in futures if not future.cancelled()], timeout=END_WAIT)
        given_up = [future.what for future in futures if not future.done()]
        for folder in self.folders:
            shutil.rmtree(folder, ignore_errors=True)
        return given_up


class _Result(Future):
    """A child's future whose wait is bounded, can be interrupted (Ctrl-C) and names a child the session never ran."""

    def __init__(self, key):
        super().__init__()
        self.what = repr(key)
        self.deadline = None  # set when the work starts, and again when its child starts

    def result(self, timeout=None):
        if timeout is None:
            queued_until = time.monotonic() + PATIENCE
            while not self.done():
                wait([self], timeout=0.2)
                deadline = self.deadline if self.deadline is not None else queued_until
                if not self.done() and time.monotonic() > deadline:
                    state = "running" if self.running() else "not started"
                    raise AssertionError(f"gave up waiting for {self.what} ({state}): its wait has no time left")
        try:
            return super().result(timeout)
        except CancelledError:
            raise AssertionError(f"the test session ended before this child started: {self.what}") from None


def begin() -> None:
    """A new session: nothing from an earlier one is kept."""
    global _session
    end()
    with _lock:
        _session = _Session()


def end() -> list:
    """Drop children not yet started, have the running ones stopped and remove the folders; returns, as text, the
    workers still running when the wait for them ran out."""
    global _session
    with _lock:
        session, _session = _session, None
    return session.end() if session is not None else []


def _current() -> _Session:
    global _session
    with _lock:
        if _session is None:  # first use outside a pytest session
            _session = _Session()
        return _session


def environ() -> dict:
    """The environment as it is now, for a child started later."""
    return dict(os.environ)


def start(key, fn, *args) -> Future:
    """`fn(*args)` in the session's pool, once per session: every caller with the same key gets the same future."""
    session = _current()
    with session.lock:
        if key not in session.started:
            future = session.started[key] = _Result(key)
            session.pool.submit(_work, session, future, fn, args)
        return session.started[key]


def _work(session, future, fn, args):
    if not future.set_running_or_notify_cancel():
        return
    future.deadline = time.monotonic() + PATIENCE
    _here.session, _here.future = session, future
    try:
        result = fn(*args)
    except BaseException as error:
        future.set_exception(error)
    else:
        future.set_result(result)
    finally:
        _here.session = _here.future = None


def _owner() -> _Session:
    session = getattr(_here, "session", None)
    return session if session is not None else _current()


def folder() -> Path:
    """A new folder for a child, removed when the session ends."""
    session = _owner()
    with session.lock:
        if session.ended.is_set():
            raise AssertionError("the test session ended before this child started")
        path = Path(tempfile.mkdtemp()).resolve()
        session.folders.append(path)
    return path


def run(args, *, timeout, encoding="utf8", errors="strict", **options) -> subprocess.CompletedProcess:
    """Like `subprocess.run` with both streams captured as text, except that the streams go to two files in a
    folder of the child's own and a child that times out, or is still running when the session ends, fails with
    an AssertionError carrying what it wrote to either stream."""
    session = _owner()
    where = folder()
    out_file, err_file = where / "stdout.txt", where / "stderr.txt"
    with open(out_file, "wb") as out, open(err_file, "wb") as err:
        child = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=out, stderr=err, **options)
    future = getattr(_here, "future", None)
    if future is not None:
        future.what = repr(args)
        future.deadline = time.monotonic() + timeout + MARGIN
    stopped = None
    give_up = time.monotonic() + timeout
    while stopped is None:
        try:
            child.wait(timeout=POLL)
            break
        except subprocess.TimeoutExpired:
            if session.ended.is_set():
                stopped = "stopped at the end of the test session"
            elif time.monotonic() > give_up:
                stopped = f"timed out after {timeout} s"
    if stopped is not None:
        child.kill()  # only this thread waits on the child, so it cannot have been reaped behind our back
        try:
            child.wait(timeout=KILLED_WAIT)
        except subprocess.TimeoutExpired:
            stopped += f" (still running {KILLED_WAIT} s after the kill)"
    replace = stopped is not None or child.returncode != 0
    text = [_read(path, encoding, "replace" if replace else errors) for path in (out_file, err_file)]
    if stopped is not None:
        raise AssertionError(f"{stopped}: {args}\n--- stdout ---\n{text[0]}\n--- stderr ---\n{text[1]}")
    return subprocess.CompletedProcess(args, child.returncode, *text)


def _read(path, encoding, errors) -> str:
    """What the child wrote, decoded as `subprocess.run(..., encoding=...)` would (universal newlines)."""
    with open(path, encoding=encoding, errors=errors) as stream:
        return stream.read()


def ahead(starter):
    """Mark a test whose children `starter` starts; it is called with the test's parameters, if any."""
    def mark(test):
        test.early_starter = starter
        return test
    return mark


def start_selected(items) -> None:
    for item in items:
        starter = getattr(getattr(item, "obj", None), "early_starter", None)
        if starter is not None:
            callspec = getattr(item, "callspec", None)
            starter(**(callspec.params if callspec else {}))
