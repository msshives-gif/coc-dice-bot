"""Private files shared by the switch, its rehearsal and the way back."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
from tempfile import NamedTemporaryFile, TemporaryDirectory

from engine import launch
from tools.packages import DEFAULT, GAMES

FIRST, SECOND = KEYS = (DEFAULT, "im")
ACTOR = "switch"
STORE = Path("bot-data/bot.sqlite3")
SETTINGS = "bot.settings"


class Stop(Exception):
    """Only fixed diagnostics, never exception details from libraries."""


def require(ok, message="Check the private switch inputs."):
    if not ok:
        raise Stop(message)


@contextmanager
def checking(label):
    """Only stable check labels cross the CLI boundary, even on parser and operating system errors."""
    try:
        yield
    except Stop as exc:
        if str(exc) != "Check the private switch inputs.":
            raise
        raise Stop(f"{label} check failed.") from None
    except (Exception, SystemExit):
        raise Stop(f"{label} check failed.") from None


def now():
    return datetime.now(timezone.utc).isoformat()


def release(root):
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root,
                                   stderr=subprocess.DEVNULL, text=True).strip()


def unlinked(path):
    return (path.absolute() == path.resolve() and not path.is_symlink()
            and not any(p.is_symlink() for p in path.parents))


def private(path, *, directory=False):
    info = path.stat()
    require(unlinked(path) and (path.is_dir() if directory else path.is_file() and info.st_nlink == 1),
            "Use regular private files and directories without links.")
    if os.name == "posix":
        require(info.st_uid == os.getuid() and info.st_mode & 0o077 == 0,
                "Use owner-only permissions.")
    return path


def workspace(path, root):
    path = path.absolute()
    require(unlinked(path) and not path.is_relative_to(root.resolve())
            and not any(os.path.lexists(p / ".git") for p in (path, *path.parents)),
            "Choose an unlinked work directory outside every checkout.")
    path.mkdir(mode=0o700, exist_ok=True)
    return private(path, directory=True)


def sync_dir(path):
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def publish(stage, path):
    """A single rename, including for a prepared directory. Never replace an entry."""
    if os.name == "nt":
        os.rename(stage, path)
    else:
        import ctypes
        # Linux renameat2(AT_FDCWD, ..., RENAME_NOREPLACE). No check-then-replace fallback.
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.renameat2(-100, os.fsencode(stage), -100, os.fsencode(path), 1):
            raise OSError(ctypes.get_errno(), "Private publication failed.")
    sync_dir(path.parent)


def output(path, data):
    with NamedTemporaryFile(dir=path.parent, prefix=".switch-", delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            publish(temp, path)
        finally:
            stream.close()
            temp.unlink(missing_ok=True)


def save(path, data):
    output(path, (json.dumps(data, sort_keys=True) + "\n").encode())


def read(path):
    return json.loads(private(path).read_text(encoding="utf8"))


def operator_file(path):
    name = path.name.lower()
    require(not name.startswith(".env") and not name.endswith(".settings"),
            "Supply a separate private operator file.")
    return private(path)


def identity(path):
    s = path.stat()
    require(path.is_file() and s.st_nlink == 1 and s.st_size and not path.is_symlink(),
            "Expected a populated, unlinked database.")
    return [s.st_dev, s.st_ino]


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1048576), b""):
            h.update(block)
    return h.hexdigest()


def backup(source, target):
    """Only the online backup API touches the source. Use the project's rollback journals."""
    stamp = identity(source)
    require(not any(os.path.lexists(str(source) + s) for s in ("-wal", "-shm")),
            "WAL files require a separate backup procedure.")
    require(not any(os.path.lexists(str(target) + s) for s in ("-journal", "-wal", "-shm")))
    uri = source.resolve().as_uri() + "?mode=ro"
    # A closed WAL database may have neither companion. Even mode=ro can create
    # them. Inspect *only* the persistent format on a disposable, no-lock backup.
    # Its data may be inconsistent during play. Never use it as the snapshot.
    with TemporaryDirectory(dir=target.parent) as folder:
        probe = Path(folder) / "format.sqlite3"
        output(probe, b"")
        with closing(sqlite3.connect(uri + "&immutable=1", uri=True)) as live, \
                closing(sqlite3.connect(probe)) as db:
            live.backup(db, pages=256)
        with probe.open("rb") as stream:
            require(stream.read(20)[18:20] == b"\x01\x01", "Expected a rollback journal database.")
    require(identity(source) == stamp)
    output(target, b"")
    with closing(sqlite3.connect(uri, uri=True)) as live, closing(sqlite3.connect(target)) as copy:
        live.backup(copy, pages=256)
        require(copy.execute("PRAGMA integrity_check").fetchall() == [("ok",)],
                "Backup integrity check failed.")
    require(identity(source) == stamp, "Database changed identity during backup.")
    return stamp


def snapshot(work, key):
    return work / (key + ".sqlite3")


@checking("Inventory integrity")
def checked_inventory(work):
    rows = read(work / "inventory.json")
    require(rows.keys() == set(KEYS))
    for key, row in rows.items():
        require(not row["pending"] and not row["unknown"], "Resolve the migration ledger first.")
        require(identity(Path(row["path"])) == row["identity"], "Database identity changed.")
        require(digest(private(snapshot(work, key))) == row["hash"], "Backup changed.")
    return rows


def description(key):
    from engine.game import resolve
    return resolve(GAMES[key].description + ":GAME")


@checking("First settings")
def first_login(root):
    """Use the first launcher's dotenv precedence without passing its environment to universal."""
    from unittest.mock import patch
    from engine import config

    path = Path(os.getenv("COC_ENV_FILE", "").strip() or root / GAMES[FIRST].settings)
    require(path.is_absolute() and path.is_file() and "DISCORD_TOKEN" not in os.environ,
            "Use the first service file and clear the inherited credential.")
    other = root / GAMES[SECOND].settings
    require(not other.exists() or not path.samefile(other))
    game = description(FIRST)
    with patch.dict(os.environ), launch.using(game):
        config._load_dotenv()
        token = os.environ.get("DISCORD_TOKEN", "")
        decoded = launch.token_bot_id(token)
        expected = os.getenv(game.env_prefix + "APPLICATION_ID") or decoded
        require(decoded and expected == decoded and expected != os.getenv("BOT_TEST_BOT_ID", "").strip()
                and not os.getenv(game.env_prefix + "TEST_BOT_ID", "").strip(),
                "Check the first service identity.")
        values = {}
        for suffix in suffixes(FIRST):
            key = game.env_prefix + suffix
            source = suffix if suffix == "DISCORD_GUILD_ID" else key
            if source in os.environ:
                value = os.environ[source]
                require(token not in value and "\0" not in value and "\n" not in value and "\r" not in value,
                        "Unsafe first service option.")
                values[key] = value
        guild = values.get(game.env_prefix + "DISCORD_GUILD_ID", "").strip()
        require(not guild.isdigit() or int(guild) == 0,
                "Development server cleanup enabled. Clear DISCORD_GUILD_ID before the switch.")
        return expected, token, values


def suffixes(key):
    common = ("DB_PATH", "DISCORD_GUILD_ID", "DISCORD_GIVE", "ISSUES_URL", "DEFAULT_RULESET", "SHEETS_DIR", "CONTENT_FILE")
    # A new external option must be reviewed before the second file can supply it.
    return common if key == SECOND else common + GAMES[key].external_paths


@checking("Second settings")
def second_options(root):
    """Only called after explicit authorization. Match the separate parser without expansion."""
    from dotenv.parser import parse_stream

    prefix = description(SECOND).env_prefix
    permitted = {prefix + suffix for suffix in suffixes(SECOND)}
    excluded = {"DISCORD_TOKEN", prefix + "APPLICATION_ID"}
    seen, values = set(), {}
    path = private(root / GAMES[SECOND].settings)
    with path.open(encoding="utf8") as stream:
        for binding in parse_stream(stream):
            name = binding.key
            require(not binding.error, "Second options: invalid syntax.")
            if name is None:
                continue
            require(name in permitted | excluded and name not in seen,
                    "Second options: unknown or duplicate key.")
            seen.add(name)
            if name in permitted and binding.value is not None:
                values[name] = binding.value
            elif name == "DISCORD_TOKEN":
                secret = binding.value
    require(excluded <= seen and secret and all(secret not in value for value in values.values()),
            "Second options: unsafe or incomplete file.")
    print("second options", len(values), *sorted(values))
    return values
