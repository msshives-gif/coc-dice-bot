"""Generate once or check the CoC baseline against a trusted checkout at migration 195.

python tools/coc_schema.py OLD [--generate NEW_FILE]
Runs the old and current migration runners in separate offline interpreters.
"""
import argparse
from contextlib import closing
from datetime import datetime
from hashlib import sha256
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.coc_archive import LEDGER, ledger

JOURNAL = ((1, "001_coc.sql"), (2, "002_preferences.sql"), (10, "010_journal.sql"),
           (11, "011_control_generation.sql"))
# This engine migration has no counterpart in the reference release. Pin its LF text.
GENERATION_SQL = "587266454411b47dcfebb38153e6311d48a03ad2e8b9a230a0163b4cf63380da"

if __name__ == "__main__" and sys.argv[1:2] == ["--worker"]:
    sys.path.insert(0, str(Path.cwd()))
    sys.modules["dotenv"] = None
    os.environ.pop("COC_ENV_FILE", None)
    import cocbot
    from engine.storage.connection import connect
    from engine.storage.migrate import migrate

DROPPED = {"legacy_character_map", "combat_soak"}
COUNTERS = {"questions", "sheet_outbox", "bug_reports"}
CUTOFF = "CREATE TABLE weapon_pick_cutoff (started_at TEXT PRIMARY KEY NOT NULL)"
REMOVED = {"campaign_investigators": ("hp", "mp", "san", "luck"),
           "investigator_skills": ("improvement_mark",)}


def worker(path, refuse):
    with closing(connect(path)) as db:
        try:
            if Path.cwd().resolve() == ROOT:
                migrate(db, through=11)
            else:
                migrate(db)
        except SystemExit as exc:
            if refuse and "Wrong database" in str(exc):
                return
            raise
        if refuse:
            raise AssertionError("Foreign database accepted")


def run(root, path, refuse=False):
    subprocess.run([sys.executable, "-IB", str(Path(__file__).resolve()), "--worker", str(path),
                    "refuse" if refuse else "build"], cwd=root, check=True, timeout=120)


def generate(db):
    yield "-- Call of Cthulhu schema and skill data. The migration runner commits.\nBEGIN IMMEDIATE;"
    for table, sql in db.execute("SELECT tbl_name,sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY rowid"):
        if table in DROPPED | {"user_preferences", "schema_migrations", "sqlite_sequence"}:
            continue
        if sql.startswith("CREATE TABLE"):
            if table in COUNTERS:
                sql = sql.replace("INTEGER PRIMARY KEY,", "INTEGER PRIMARY KEY AUTOINCREMENT,", 1)
            for field in REMOVED.get(table, ()):
                sql = re.sub(rf"^  {field} +INTEGER .*\n", "", sql, flags=re.M)
        yield sql + ";"
    yield CUTOFF + ";"
    # The order and IDs matter for lookups. Keep gaps as well as values.
    for table, in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY rowid"):
        if table in DROPPED | {"schema_migrations", "user_preferences"}:
            continue
        if table == "sqlite_sequence":
            continue
        columns = [row[1] for row in db.execute(f"PRAGMA table_info({table})")]
        quoted = ",".join(f'quote("{name}")' for name in columns)
        for values in db.execute(f"SELECT {quoted} FROM {table} ORDER BY rowid"):
            yield f"INSERT INTO {table} VALUES ({', '.join(values)});"
    yield "DELETE FROM sqlite_sequence;"
    for name, seq in db.execute("SELECT quote(name),seq FROM sqlite_sequence ORDER BY rowid"):
        yield f"INSERT INTO sqlite_sequence VALUES ({name}, {seq});"


def schema(db):
    return {(kind, name): (owner, sql) for kind, name, owner, sql in
            db.execute("SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY rowid")}


def initial_lineage(db):
    rows = db.execute("SELECT singleton,lineage,generation,started_at FROM control_generation").fetchall()
    if len(rows) != 1:
        raise AssertionError("Expected exactly one control generation")
    singleton, lineage, generation, started = rows[0]
    if (singleton, generation) != (1, 0) or not re.fullmatch("[0-9a-f]{32}", lineage):
        raise AssertionError("Invalid initial control generation")
    datetime.strptime(started, "%Y-%m-%dT%H:%M:%S.%fZ")
    return lineage


def check(old, new, reference):
    # Transform a reference with SQLite's ALTER, independently of the generator.
    if ledger(old) != LEDGER or ledger(new) != JOURNAL:
        raise ValueError("Migration ledger differs from the frozen version and filename pairs")
    expected = schema(old)
    actual = schema(new)
    triggers = "SELECT name FROM sqlite_master WHERE type='trigger' ORDER BY rowid"
    if old.execute(triggers).fetchall() != new.execute(triggers).fetchall():
        raise AssertionError("Trigger creation order differs")
    for table in sorted(DROPPED):
        old.execute(f"DROP TABLE {table}")
        print("-", table)
    for table, fields in REMOVED.items():
        for field in fields:
            old.execute(f"ALTER TABLE {table} DROP COLUMN {field}")
            print("-", table + "." + field)
    # Keep the original preference rows, columns and index. Allow only the removal
    # of the three-language constraint and changes to indentation/alignment.
    key = ("table", "user_preferences")
    owner, original = expected[key]
    constraint = " CHECK (language IN ('en', 'zh', 'both'))"
    if original.count(constraint) != 1:
        raise AssertionError("Unexpected original language constraint")
    allowed = original.replace(constraint, "")
    if (owner, " ".join(allowed.split())) != (actual[key][0], " ".join(actual[key][1].split())):
        raise AssertionError("Unexpected change to user_preferences")
    actual[key] = expected[key]
    old.executescript((reference / "engine/schema/010_journal.sql").read_text(encoding="utf8"))
    old.commit()
    generation = (ROOT / "engine/schema/011_control_generation.sql").read_text(encoding="utf8")
    if sha256(generation.encode()).hexdigest() != GENERATION_SQL:
        raise AssertionError("Control generation migration differs from the reviewed file")
    old.executescript(generation)
    old.commit()
    old.execute(CUTOFF)
    print("+ weapon_pick_cutoff")
    print("- user_preferences.language CHECK (language IN ('en', 'zh', 'both')) now enforced by the writer")
    after = schema(old)
    print("+ engine tables", ", ".join(sorted(name for kind, name in after.keys() - expected.keys()
                                               if kind == "table" and name != "weapon_pick_cutoff")))
    if initial_lineage(old) == initial_lineage(new):
        raise AssertionError("Independent installations share a lineage")
    print("+ control_generation: one fresh lineage at !00 per installation")
    for table in sorted(COUNTERS):
        key = ("table", table)
        owner, sql = actual[key]
        if sql.count(" AUTOINCREMENT") != 1:
            raise AssertionError(table)
        actual[key] = owner, sql.replace(" AUTOINCREMENT", "")
        print("~", table, "AUTOINCREMENT")
    differences = after.items() ^ actual.items()
    if differences:
        raise AssertionError(differences)
    count = 0
    for kind, table in after:
        if kind not in ("view", "table"):
            continue
        query = f'PRAGMA table_xinfo("{table}")'
        if old.execute(query).fetchall() != new.execute(query).fetchall():
            raise AssertionError(table)
        if table in ("schema_migrations", "control_generation") or kind == "view":
            continue
        query = f'SELECT rowid,* FROM "{table}" ORDER BY rowid'
        rows = old.execute(query).fetchall()
        if rows != new.execute(query).fetchall():
            raise AssertionError(f"seed rows: {table}")
        if table != "sqlite_sequence":
            count += len(rows)
    if new.execute("PRAGMA foreign_key_check").fetchall():
        raise AssertionError("foreign keys")
    print(f"OK: {count} seed rows, sequences, columns, definitions, trigger order and both ledgers match. "
          "Both runners refused the other file.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old", type=Path)
    parser.add_argument("--generate", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        old, new = Path(folder, "old.db"), Path(folder, "new.db")
        run(args.old, old)
        with closing(sqlite3.connect(old)) as db:
            if args.generate:
                if ledger(db) != LEDGER:
                    raise ValueError("Expected migration 195")
                with args.generate.open("x", encoding="utf8", newline="\n") as out:
                    out.write("\n\n".join(generate(db)) + "\n")
                return
            run(ROOT, new)
            run(ROOT, old, refuse=True)
            run(args.old, new, refuse=True)
            with closing(sqlite3.connect(new)) as installed:
                check(db, installed, args.old)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        worker(sys.argv[2], sys.argv[3] == "refuse")
    else:
        main()
