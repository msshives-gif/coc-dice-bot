"""Checked installation files and a bounded, one-shot form reader and filler."""
from contextlib import contextmanager
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import subprocess
import sys
from threading import BoundedSemaphore, Lock

from engine.errors import InvalidState
from engine.forms import worker


@dataclass(frozen=True)
class Omission:
    field: str
    value: str
    reason: str


@dataclass(frozen=True)
class Limits:
    seconds: int = 4
    memory: int = 192 * 1024 * 1024
    objects: int = 1024
    object_streams: int = 4
    streams: int = 256
    length: int = 2048
    entries: int = 256
    extra: str = ""
    exact: bool = True
    other: tuple = ()
    report_groups: bool = False
    presets: tuple = ()
    radios: tuple = ()
    nested: bool = False


def precheck(size, maximum, data=None):
    if size > maximum:
        return "size"
    if data is not None and b"%PDF-" not in data[:1024]:
        return "type"


class Slots:
    """Bound downloads on the event loop and running jobs independently of caller cancellation."""
    def __init__(self, uploads=2, exports=2, wait=10):
        self.uploads = BoundedSemaphore(uploads)
        self.exports = BoundedSemaphore(exports)
        self.active = set()
        self.count = uploads
        self.wait = wait

    @contextmanager
    def download(self, key, busy):
        from engine.text.i18n import Msg  # The operator check runs without a game.
        if key in self.active or len(self.active) >= self.count:
            raise InvalidState(Msg(busy))
        self.active.add(key)
        request = None

        def hold(task):
            nonlocal request
            request = task

        try:
            yield hold
        finally:
            # Keep both the scope and the total slot while a late read owns the file.
            if request is not None and not request.done():
                request.add_done_callback(lambda _: self.active.remove(key))
            else:
                self.active.remove(key)

    @contextmanager
    def job(self, action, *, busy=None):
        slot = self.exports if action == "fill" else self.uploads
        acquired = slot.acquire(timeout=self.wait) if action == "fill" else slot.acquire(blocking=False)
        if not acquired:
            if busy:
                from engine.text.i18n import Msg  # The operator check runs without a game.
                raise InvalidState(Msg(busy))
            raise Failure("busy")
        try:
            yield
        finally:
            slot.release()


def operator_path(root, folder, filename):
    """Check the operator's offline copy without selecting or loading an installation."""
    path = folder / filename
    if (folder.resolve().is_relative_to((root / "data").resolve()) or path.is_symlink()
            or not path.resolve().is_relative_to(folder.resolve()) or path.stat().st_nlink != 1):
        raise Failure("location")
    return path


class InstalledBlank:
    """Resolve per request. Cache only bytes that passed the game's check."""
    def __init__(self, setting, filename, missing, *, library=None, failed=None):
        self.setting = setting
        self.filename = filename
        self.missing = missing
        self.library = library or missing
        self.failed = failed or missing
        self.lock = Lock()
        self.checked = None

    def folder(self):
        from engine.config import settings  # Resolve the selected installation at use time.
        return Path(getattr(settings, self.setting))

    def path(self, folder=None):
        from engine.config import private_path  # Do not load settings in the standalone helper.
        return private_path(Path(folder or self.folder()) / self.filename)

    def problem(self, libraries, path):
        """Lightweight readiness check. Configuration and filesystem errors propagate."""
        from engine.text.i18n import Msg  # Load texts only in the selected game.
        if missing := libraries():
            return Msg(self.library, packages=", ".join(missing))
        blank = path()
        if not blank.is_file():
            return Msg(self.missing, file=self.filename, folder=str(blank.parent))

    def get(self, log, check, *, identity=None, filename=None, unavailable=None):
        """Read and check under one lock. A game can supply its own diagnostic and refusal."""
        from engine.text.i18n import Msg  # Load texts only in the selected game.
        from engine.config import private_path  # Resolve inside the request.
        path = self.folder() / (self.filename if filename is None else filename)
        with self.lock:
            try:
                path = private_path(path)
                stat = path.stat()
                key = (path, stat.st_size, stat.st_mtime_ns, identity)
                if self.checked and self.checked[0] == key:
                    return self.checked[1]
                raw = path.read_bytes()
            except (OSError, RuntimeError, SystemExit) as exc:
                error = exc
            else:
                try:
                    check(raw)
                except Failure as exc:
                    error = exc
                else:
                    self.checked = key, raw
                    return raw
            if unavailable:
                raise unavailable(path, error) from None
            log.warning("Cannot use form %s (%s)", path, error if isinstance(error, Failure) else type(error).__name__)
            reason = self.failed if isinstance(error, Failure) else self.missing
            raise InvalidState(Msg(reason, file=path.name, folder=path.parent.name)) from None


HELPER = {
    "start": "PDF helper could not start",
    "limit": "PDF helper could not set its memory limit",
    "pypdf": "PDF helper could not load pypdf 7.4 or later in the 7.x series",
    "timeout": "PDF helper ran out of time",
    "memory": "PDF helper ran out of memory",
    "exit": "PDF helper stopped without a valid reply",
}


class Failure(Exception):
    """Only fixed protocol reasons and expected field names, never library diagnostics."""

    def __init__(self, reason, field=None):
        self.reason = reason
        self.field = field
        message = HELPER.get(reason, f"Form error ({reason})")
        super().__init__(message)


def run(action, data, kinds, fields=None, *, limits=Limits()):
    # Pipe only. Font and parser warnings can contain private text.
    request = json.dumps([action, kinds, fields, asdict(limits)]).encode() + b"\n" + data
    try:
        result = subprocess.run([sys.executable, "-I", worker.__file__, str(limits.memory)], input=request,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=limits.seconds,
                                check=True)
        header, _, binary = result.stdout.partition(b"\n")
        error, value = json.loads(header)
    except subprocess.TimeoutExpired:
        raise Failure("timeout") from None
    except OSError:
        raise Failure("start") from None
    except (subprocess.SubprocessError, ValueError, TypeError):
        raise Failure("exit") from None
    if error:
        raise Failure(*error)
    return (binary, value) if action == "fill" else value
