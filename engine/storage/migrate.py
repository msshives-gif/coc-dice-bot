"""Versioned, non-destructive schema migrations.

Migrations in the game's folders are named ``NNN_description.sql`` or
``NNN_description.py``. Each one is applied exactly once and recorded in the
``schema_migrations`` table.

* ``.sql`` files are run with ``executescript``. They manage their own
  ``BEGIN``/``COMMIT`` (the original seed files already do).
* ``.py`` files expose ``upgrade(conn)`` and run inside a transaction that the
  runner commits, so data migrations can inspect the database first.

Databases created by the old ``apply_sql.py`` (no ``schema_migrations``
table) are handled transparently: migrations 001-005 are idempotent
(``IF NOT EXISTS`` / ``INSERT OR IGNORE`` / ``ON CONFLICT``), so replaying
them is safe and they are then recorded.

Migrations never drop user data. One exception to "never rebuild a table":
``015_rolls_target_range.py`` rebuilds ``rolls`` (copying every row) on
databases that applied the first version of 014, because SQLite cannot alter
a CHECK constraint in place; it manages its own transaction to do so.
"""
from __future__ import annotations

import importlib.util
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional

from engine.config import GAME, repo_root
from engine.game import check_migration, is_engine_schema

_FOLDERS = tuple(repo_root() / folder for folder in GAME.schema.folders)
MIGRATIONS_DIR = _FOLDERS[0]  # tools and old-version fixtures use this path
_NAME_RE = re.compile(r"^(\d{3})_[\w\-]+\.(sql|py)$")


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    path: Path


def discover(directory: Path | None = None) -> List[Migration]:
    found: List[Migration] = []
    seen = {}
    folders = _FOLDERS if directory is None else (directory,)
    for p in sorted(file for folder in folders for file in folder.iterdir()):
        if not GAME.first_install:
            check_migration(p.name, is_engine_schema(str(p.parent)))
        m = _NAME_RE.match(p.name)
        if not m:
            continue
        version = int(m.group(1))
        if version in seen:
            raise RuntimeError(f"Duplicate migration version {version}: {seen[version]} and {p.name}")
        seen[version] = p.name
        found.append(Migration(version=version, name=p.name, path=p))
    return sorted(found, key=lambda m: m.version)


def check_database(conn: sqlite3.Connection) -> bool:
    """Inspect only. Return whether the first migration is already recorded."""
    objects = conn.execute("SELECT type, lower(name) FROM main.sqlite_master "
                           "WHERE name NOT GLOB 'sqlite_*'").fetchall()
    if not objects:
        return False
    tables = {name for kind, name in objects if kind == "table"}
    if "schema_migrations" not in tables:
        if GAME.first_install:  # Old installers and hand-built character tables have no ledger.
            return False
        raise SystemExit(f"Cannot identify this nonempty database for {GAME.title}. No migration ledger.")

    columns = {row[1].lower(): row for row in conn.execute("PRAGMA main.table_info(schema_migrations)")}
    if GAME.first_install:
        # Leave partial layouts to the original migrator, including its handling of malformed tables.
        if not {"version", "name"} <= columns.keys():
            return False
    elif (not {"version", "name", "applied_at"} <= columns.keys() or columns["version"][5] != 1):
        raise SystemExit(f"Invalid migration ledger for {GAME.title}.")
    first = conn.execute("SELECT version, name FROM main.schema_migrations ORDER BY version LIMIT 1").fetchone()
    if first is None:
        if GAME.first_install:
            return False
        # A failed first migration can leave just the runner's empty ledger.
        if (len(objects) == 1 and len(columns) == 3 and columns["version"][2] == "INTEGER"
                and columns["name"][2:4] == ("TEXT", 1) and columns["applied_at"][2:4] == ("TEXT", 1)
                and columns["applied_at"][4] is not None):
            return False
        raise SystemExit(f"Empty migration ledger for {GAME.title}. Refusing a partial database.")
    if first[1] != GAME.first_migration:
        raise SystemExit(f"Wrong database for {GAME.title}. Expected first migration {GAME.first_migration}, "
                         f"found {first[1]!r}.")
    if not GAME.first_install and (first[0] != int(GAME.first_migration[:3]) or tables == {"schema_migrations"}):
        raise SystemExit(f"Incomplete first migration for {GAME.title}.")
    return True


def _ensure_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
          version    INTEGER PRIMARY KEY,
          name       TEXT NOT NULL,
          applied_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        )
        """
    )
    conn.commit()


def applied_versions(conn: sqlite3.Connection) -> set[int]:
    if not conn.execute("SELECT 1 FROM main.sqlite_master WHERE name='schema_migrations' COLLATE NOCASE").fetchone():
        return set()
    return {int(r[0]) for r in conn.execute("SELECT version FROM main.schema_migrations")}


def _run_python(conn: sqlite3.Connection, path: Path) -> None:
    spec = importlib.util.spec_from_file_location(f"engine_migration_{path.stem}", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load migration {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    upgrade: Callable[[sqlite3.Connection], None] = module.upgrade
    upgrade(conn)


def migrate(
    conn: sqlite3.Connection,
    directory: Path | None = None,
    log: Optional[Callable[[str], None]] = None,
) -> List[str]:
    """Apply all pending migrations. Returns the names that were applied."""
    log = log or (lambda _msg: None)
    initialized = check_database(conn)
    if GAME.first_install:
        _ensure_table(conn)
        done = applied_versions(conn)
        return _apply(conn, discover(directory), done, log)

    migrations = discover(directory)
    if not migrations or migrations[0].version != 1 or migrations[0].name != GAME.first_migration:
        raise SystemExit(f"Missing first migration for {GAME.title}. Expected {GAME.first_migration}.")
    if initialized:
        return _apply(conn, migrations, applied_versions(conn), log)

    # Keep the write lock across the ledger commit and SQL scripts' own transactions.
    conn.execute("PRAGMA main.locking_mode=EXCLUSIVE")
    try:
        conn.execute("BEGIN EXCLUSIVE")
        with conn:
            check_database(conn)
            _ensure_table(conn)
        return _apply(conn, migrations, applied_versions(conn), log)
    finally:
        conn.execute("PRAGMA main.locking_mode=NORMAL")
        conn.execute("SELECT count(*) FROM main.sqlite_master").fetchone()  # release on next access


def _apply(conn, migrations, done, log):
    applied: List[str] = []
    for mig in migrations:
        if mig.version in done:
            continue
        try:
            if mig.path.suffix == ".sql":
                conn.executescript(mig.path.read_text(encoding="utf-8"))
            else:
                _run_python(conn, mig.path)
            conn.execute(
                "INSERT INTO schema_migrations(version, name) VALUES (?, ?)",
                (mig.version, mig.name),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        # executescript can leave foreign_keys toggled by the script; restore.
        conn.execute("PRAGMA foreign_keys = ON;")
        applied.append(mig.name)
        log(f"[migrate] applied {mig.name}")
    return applied
