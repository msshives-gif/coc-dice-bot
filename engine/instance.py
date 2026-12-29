"""Process lifetime locks for applications and the database files they serve."""
from contextlib import contextmanager, ExitStack
from contextvars import ContextVar
from datetime import datetime, timezone
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import signal
import sys
import threading

from engine import launch

SECOND_COPY = 73
CONFIGURATION = 78
log = logging.getLogger(__name__)
_test = ContextVar("test_launch", default=None)


@contextmanager
def test_launch(module, prepare=None):
    """Defer test file creation until the application lock is held in the separate launcher."""
    token = _test.set((module, prepare))
    try:
        yield
    finally:
        _test.reset(token)


def prepare_test():
    kit = _test.get()
    if kit and kit[1]:
        kit[1]()


class LockFailure(SystemExit):
    status = CONFIGURATION

    def __init__(self, message):
        super().__init__(message)
        self.code = self.status


class Held(LockFailure):
    status = SECOND_COPY


@contextmanager
def exclusive(path, *, writable=False):
    """The descriptor owns the lock. Never replace or unlink its inode."""
    with path.open("r+" if writable else "r", encoding="utf-8") as stream:
        os.set_inheritable(stream.fileno(), False)
        try:
            if os.name == "nt":
                import msvcrt
                # Windows excludes readers as well. Keep the locked byte beyond the record.
                stream.seek(1 << 30)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                stream.seek(0)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Held("Cannot lock this file. Stop the other copy first.") from None
        except PermissionError:
            if os.name != "nt":
                raise
            raise Held("Cannot lock this file. Stop the other copy first.") from None
        yield stream


def _record(stream):
    try:
        data = json.loads(stream.readline(16384))
        if (type(data["pid"]) is int and all(isinstance(data[k], str) and data[k].isprintable()
                                            for k in ("started", "launcher", "checkout"))):
            return data
    except (TypeError, KeyError, ValueError):
        pass
    return None


def _holder(path):
    with path.open(encoding="utf8") as stream:
        if record := _record(stream):
            return ("Another copy is running (pid {pid}, started {started}, "
                    "launcher {launcher}, checkout {checkout}).").format_map(record)
    return "Another copy holds the application lock. Its start record is unavailable."


def application_lock(application):
    if not launch.valid_id(application or ""):
        raise LockFailure("A numeric application ID is required.")
    return _location(application)


def database_lock(database):
    canonical = launch.os_path(Path(database)).resolve()
    return _location(os.path.normcase(str(canonical)))


def _location(key):
    root = Path(os.environ.get("BOT_LOCK_DIR") or Path.home() / ".local/state/tabletop/locks")
    if not root.is_absolute():
        raise LockFailure("Use an absolute lock directory for BOT_LOCK_DIR.")
    return root / (sha256(os.fsencode(key)).hexdigest() + ".lock")


def _create(path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        path.touch(mode=0o600, exist_ok=False)
    except FileExistsError:
        if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
            raise LockFailure("The lock needs a regular, unlinked file.")


def _acquire(stack, key, launcher, checkout, database):
    try:
        path = database_lock(key) if database else application_lock(key)
        _create(path)
        try:
            stream = stack.enter_context(exclusive(path, writable=True))
        except Held:
            raise Held(_holder(path)) from None
        if not os.path.samestat(os.fstat(stream.fileno()), path.stat()):
            raise LockFailure("Lock changed while opening.")
        previous = _record(stream)
        if previous and stream.readline() != "clean\n":
            if database:
                log.warning("The previous database lock has no clean stop mark.")
            else:
                log.warning("The previous copy (pid %d, started %s) ended without a clean stop.",
                            previous["pid"], previous["started"])
        record = dict(pid=os.getpid(), started=datetime.now(timezone.utc).isoformat(),
                      launcher=launcher, checkout=str(checkout.resolve()))
        stream.seek(0)
        stream.write(json.dumps(record) + "\n")
        stream.truncate()
        stream.flush()
        return stream
    except (FileExistsError, NotADirectoryError):
        raise LockFailure("The lock directory must be a directory.") from None
    except PermissionError:
        raise LockFailure("The lock directory and file must be readable and writable.") from None
    except (OSError, RuntimeError, ValueError):
        raise LockFailure("Cannot open or write the application lock. Check the lock directory.") from None


def _terminate(signum, frame):
    # asyncio.run installs its cancellation handler after we take the lock.
    interrupt = signal.getsignal(signal.SIGINT)
    handler = interrupt if callable(interrupt) else signal.default_int_handler
    handler(signal.SIGINT, frame)


@contextmanager
def hold(application, launcher, checkout, *, database=False):
    with ExitStack() as stack:
        stream = _acquire(stack, application, launcher, checkout, database)
        log.info("Database lock acquired." if database else "Application lock acquired.")
        if not database and threading.current_thread() is threading.main_thread():
            previous = signal.signal(signal.SIGTERM, _terminate)
            stack.callback(signal.signal, signal.SIGTERM, previous)
        try:
            yield
        except KeyboardInterrupt:
            stream.write("clean\n")
            stream.flush()
            raise
        except SystemExit as stop:
            if stop.code not in (0, None, CONFIGURATION, SECOND_COPY) and not isinstance(stop.code, str):
                raise
            stream.write("clean\n")
            stream.flush()
            raise
        else:
            stream.write("clean\n")
            stream.flush()


@contextmanager
def databases(paths, launcher, checkout):
    with ExitStack() as stack:
        for path in paths:
            stack.enter_context(hold(path, launcher, checkout, database=True))
        yield


def module():
    if kit := _test.get():
        return kit[0]
    spec = getattr(sys.modules["__main__"], "__spec__", None)
    return spec.name if spec else "separate"
