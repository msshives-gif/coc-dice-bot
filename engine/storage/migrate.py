"""Versioned, non-destructive schema migrations.

Migrations in the game's folders are named ``NNN_description.sql`` or
``NNN_description.py``. Each one is applied exactly once and recorded in the
``schema_migrations`` table.

SQL scripts begin a transaction. Python migrations expose upgrade(conn).
Leave the commit to this runner so the ledger entry is atomic with the change.
"""
from __future__ import annotations

import importlib.util
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional

from engine.config import GAME, repo_root
from engine.game import check_migration, is_engine_schema

_FOLDERS: tuple[Path, ...]
_NAME_RE = re.compile(r"^(\d{3})_[\w\-]+\.(sql|py)$")


def _folders() -> tuple[Path, ...]:
    if "_FOLDERS" in globals():  # An explicit fixture override still wins.
        return _FOLDERS
    return tuple(repo_root() / folder for folder in GAME.schema.folders)


def __getattr__(name):
    if name == "_FOLDERS":
        return _folders()
    if name == "MIGRATIONS_DIR":  # tools and old-version fixtures use this path
        return _folders()[0]
    raise AttributeError(name)


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    path: Path

    @property
    def step(self) -> int:
        """A shared migration can wait for the game migration that fills its tables."""
        # 019 and 020 must follow 016 and its import partner, including when their steps tie.
        # Fresh installs run later contiguous batch SQL before this tail. Future
        # rebuilds must preserve the widened check and test both upgrade orders.
        if self.version == 22:  # archive triggers require both the cast and question tables
            return max(self.version, *(GAME.schema.apply_with.get(i, i) for i in (13, 15)))
        if self.version in (19, 20):
            return max(self.version, GAME.schema.apply_with.get(16, 16))
        return GAME.schema.apply_with.get(self.version, self.version)


def discover(directory: Path | None = None) -> List[Migration]:
    found: List[Migration] = []
    seen = {}
    folders = _folders() if directory is None else (directory,)
    for p in sorted(file for folder in folders for file in folder.iterdir()):
        check_migration(p.name, is_engine_schema(str(p.parent)))
        m = _NAME_RE.match(p.name)
        if not m:
            continue
        version = int(m.group(1))
        if version in seen:
            raise RuntimeError(f"Duplicate migration version {version}: {seen[version].name} and {p.name}")
        seen[version] = p
        found.append(Migration(version=version, name=p.name, path=p))
    for version, partner in GAME.schema.apply_with.items():
        if directory is not None:
            continue
        if (version >= partner or version not in seen or partner not in seen or partner in GAME.schema.apply_with
                or not all(_batch_script(seen[n]) for n in (version, partner))):
            raise RuntimeError(f"Invalid migration pair {version} and {partner}")
    return sorted(found, key=lambda m: (m.step, m.version in (19, 20), m.version))


def _batch_script(path: Path) -> bool:
    if path.suffix != ".sql":
        return False
    with path.open(encoding="utf-8") as script:
        return script.readline() == "-- atomic batch\n"


def check_database(conn: sqlite3.Connection) -> bool:
    """Inspect only. Return whether the first migration is already recorded."""
    objects = conn.execute("SELECT type, lower(name) FROM main.sqlite_master "
                           "WHERE name NOT GLOB 'sqlite_*'").fetchall()
    if not objects:
        return False
    tables = {name for kind, name in objects if kind == "table"}
    if "schema_migrations" not in tables:
        raise SystemExit(f"Cannot identify this nonempty database for {GAME.title}. No migration ledger.")

    columns = {row[1].lower(): row for row in conn.execute("PRAGMA main.table_info(schema_migrations)")}
    if (not {"version", "name", "applied_at"} <= columns.keys() or columns["version"][5] != 1):
        raise SystemExit(f"Invalid migration ledger for {GAME.title}.")
    first = conn.execute("SELECT version, name FROM main.schema_migrations ORDER BY version LIMIT 1").fetchone()
    if first is None:
        # A failed first migration can leave just the runner's empty ledger.
        if (len(objects) == 1 and len(columns) == 3 and columns["version"][2] == "INTEGER"
                and columns["name"][2:4] == ("TEXT", 1) and columns["applied_at"][2:4] == ("TEXT", 1)
                and columns["applied_at"][4] is not None):
            return False
        raise SystemExit(f"Empty migration ledger for {GAME.title}. Refusing a partial database.")
    if first[1] != GAME.first_migration:
        raise SystemExit(f"Wrong database for {GAME.title}. Expected first migration {GAME.first_migration}, "
                         f"found {first[1]!r}.")
    if (first[0] != int(GAME.first_migration[:3]) or tables == {"schema_migrations"}):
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
    *, through: int | None = None,
) -> List[str]:
    """Apply all pending migrations. Returns the names that were applied."""
    log = log or (lambda _msg: None)
    initialized = check_database(conn)
    migrations = discover(directory)
    if through is not None:  # Import into a known historical layout before upgrading.
        migrations = [m for m in migrations if m.step <= through]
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


def _atomic_batch(conn, sql):
    # Capture the old violations under the same write lock. A migration that
    # renames a table also translates its names in this temporary inventory.
    conn.executescript("""PRAGMA foreign_keys=OFF;
        BEGIN IMMEDIATE;
        CREATE TEMP TABLE migration_orphans AS
            SELECT "table" AS child, rowid AS child_row, parent, fkid FROM pragma_foreign_key_check;
    """ + sql)
    before = Counter(map(tuple, conn.execute("SELECT * FROM temp.migration_orphans")))
    conn.execute("DROP TABLE temp.migration_orphans")
    # WITHOUT ROWID tables can have several violations with identical tuples.
    added = Counter(map(tuple, conn.execute("PRAGMA foreign_key_check"))) - before
    if added:
        sample = ", ".join(f"{table} rowid={row} -> {parent}" for table, row, parent, _ in list(added)[:5])
        raise RuntimeError(f"Foreign key check failed during migration: {sample}")


def _apply(conn, migrations, done, log):
    applied: List[str] = []
    pending = [m for m in migrations if m.version not in done]
    for mig in pending:
        if mig.version in GAME.schema.apply_with and mig.step in done:
            raise RuntimeError(f"Migration {mig.step} recorded without prerequisite {mig.version}")
    while pending:
        mig = pending.pop(0)
        batch = [mig]
        try:
            if mig.path.suffix == ".sql":
                sql = mig.path.read_text(encoding="utf-8")
                # Contiguous opt-in scripts supply statements only. One executescript
                # avoids Python's implicit commit between the shared and game DDL.
                if sql.startswith("-- atomic batch\n"):
                    # Keep old contiguous batches atomic. The constraint rebuild can
                    # run on their final schema under the same lock, before the ledger.
                    # SQL depending on the new shape needs a separate batch after 019.
                    tails = []
                    while pending:
                        if pending[0].name == "019_sealed.py":
                            tails.append(pending.pop(0))
                            continue
                        if not _batch_script(pending[0].path):
                            break
                        batch.append(pending.pop(0))
                        sql += "\n" + batch[-1].path.read_text(encoding="utf-8")
                    _atomic_batch(conn, sql)
                    for tail in tails:
                        _run_python(conn, tail.path)
                    batch.extend(tails)
                else:
                    conn.executescript(sql)
            else:
                _run_python(conn, mig.path)
            conn.executemany(
                "INSERT INTO schema_migrations(version, name) VALUES (?, ?)",
                [(m.version, m.name) for m in batch],
            )
            conn.commit()
        except BaseException as error:
            # Older SQLite versions require literal RAISE messages. A batch can
            # leave detailed diagnostics in a temporary table before it stops.
            try:
                if (isinstance(error, sqlite3.IntegrityError) and conn.in_transaction
                        and conn.execute("SELECT 1 FROM sqlite_temp_master WHERE name='migration_errors'").fetchone()):
                    messages = [message for message, in conn.execute("SELECT message FROM temp.migration_errors")]
                    if messages:
                        raise RuntimeError("\n".join(messages)) from None
            finally:
                conn.rollback()
            raise
        finally:
            conn.execute("PRAGMA foreign_keys = ON;")
        for m in batch:
            applied.append(m.name)
            log(f"[migrate] applied {m.name}")
    return applied


def reconcile_posts(conn: sqlite3.Connection) -> None:
    """Backfill addresses recorded during rollback without replacing a newer target."""
    from engine.storage.one_tx import one_tx
    with one_tx(conn) as tx:
        tx.execute("""
            INSERT OR IGNORE INTO posts(about_kind, about_id, side, destination, part, message_id, private)
            SELECT 'test',test_id,0,channel,0,post,0 FROM tests WHERE post IS NOT NULL AND channel IS NOT NULL
            UNION ALL SELECT 'contest',contest_id,1,channel,0,first_post,0 FROM contests
              WHERE first_post IS NOT NULL AND channel IS NOT NULL
            UNION ALL SELECT 'contest',contest_id,2,channel,0,second_post,0 FROM contests
              WHERE second_post IS NOT NULL AND channel IS NOT NULL
        """)
