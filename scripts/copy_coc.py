"""Move a stopped installation's SQLite backup to a new file, or reserve IDs after a restore."""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing, contextmanager
from itertools import zip_longest
import os
from pathlib import Path
import sqlite3
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cocbot
from cocbot.db import question_records
from cocbot.occupations import catalogue
from engine.config import settings
from engine.storage.connection import connect_read_only, get_conn
from engine.storage.generation import raise_generation, read_generation
from engine.storage.migrate import check_database, migrate
from engine.storage.one_tx import one_tx
from scripts.coc_archive import LEDGER, ledger

# This is a closed inventory of the source. Do not infer it from the destination.
REPLACE = ("skill_categories", "skill_defs", "skill_def_i18n", "skill_def_aliases", "occupations")
COPY = (
    "investigators", "investigator_skills", "active_investigators", "investigator_occupation_picks",
    "investigator_skill_points", "user_preferences", "campaigns", "campaign_channels", "campaign_members",
    "campaign_investigators", "campaign_conditions", "campaign_events", "campaign_rules", "rolls",
    "roll_events", "investigator_talents", "pulp_events", "roll_talents", "investigator_weapons",
    "investigator_ticks", "combat_ranges", "combat_damage", "combat_defence", "carried_marks",
    "combat_picks", "tough_guy_uses", "roll_combined", "talent_runs", "talent_run_rolls",
    "investigator_quick_values", "developed_rolls", "talent_run_ends", "talent_run_choices",
    "insane_failures", "insane_injuries", "fatal_rulings", "augmented_rolls", "hit_choices",
    "battered_applications", "luck_pow_checks", "zero_hit_answers", "understanding_uses",
    "keeper_talent_changes", "development_roll_order", "questions", "sheet_outbox", "sheet_quiet_events",
    "bug_reports", "bug_report_shares",
)
DROP = ("combat_soak", "legacy_character_map")
SKIP = ("schema_migrations",)
OMIT = {"campaign_investigators": {"hp", "mp", "san", "luck"},
        "investigator_skills": {"improvement_mark"}}
STOP = "Stop the bot and prevent automatic restarts. Keep it stopped until the verified destination is in place."


@contextmanager
def read_only(path):
    # Keep one deferred read snapshot across inspection, transfer and verification.
    with closing(connect_read_only(path)) as db, one_tx(db, dry=True) as snapshot:
        yield snapshot


def source_date(db):
    tables = {row[0] for row in db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT GLOB 'sqlite_*'")}
    expected = set(REPLACE + COPY + DROP + SKIP)
    if expected != tables:
        raise ValueError(f"Unexpected tables {sorted(tables - expected)}, missing {sorted(expected - tables)}")
    views = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='view'")}
    if views != {"campaign_score_history"}:
        raise ValueError(f"Unexpected view inventory {sorted(views)}")
    if ledger(db) != LEDGER:
        raise ValueError("Expected the original database upgraded through migration 195")
    return db.execute("SELECT applied_at FROM schema_migrations WHERE version=130").fetchone()[0]


def counters(db):
    return dict(db.execute("SELECT name,seq FROM sqlite_sequence"))


def set_counter(db, table, mark):
    if not db.execute("UPDATE sqlite_sequence SET seq=? WHERE name=?", (mark, table)).rowcount:
        db.execute("INSERT INTO sqlite_sequence(name,seq) VALUES (?,?)", (table, mark))


def carry_counters(source, db):
    # Explicit primary keys have already set the destination maxima, including
    # questions and reports. A purged outbox has no recoverable watermark.
    issued = counters(source)
    current = counters(db)
    for table, mark in issued.items():
        if table not in COPY + REPLACE:
            raise ValueError(f"Unexpected sequence {table}")
        set_counter(db, table, max(current.get(table, 0), mark))
    set_counter(db, "sheet_outbox", current.get("sheet_outbox", 0) + 1_000_000)


def check_rows(source, db, table, query):
    # Matching ordered streams detect missing, additional and duplicate rows.
    count = 0
    for left, right in zip_longest(source.execute(query), db.execute(query)):
        if left is None or right is None or left != tuple(right):
            raise ValueError(f"{table} differs at row {count + 1}")
        count += 1
    return count


def copy_rows(source, conn, date):
    triggers = conn.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger' ORDER BY rowid").fetchall()
    conn.execute("PRAGMA foreign_keys=OFF")
    checks = {}
    try:
        with one_tx(conn) as db:
            for name, _ in triggers:
                db.execute(f'DROP TRIGGER "{name}"')
            for table in REPLACE:
                db.execute(f"DELETE FROM {table}")
            for table in REPLACE + COPY:
                columns = [r[1] for r in db.execute(f'PRAGMA table_info("{table}")')]
                original = {r[1] for r in source.execute(f'PRAGMA table_info("{table}")')}
                if original != set(columns) | OMIT.get(table, set()):
                    raise ValueError(f"Unexpected columns in {table}")
                # Keep hidden rowids too. Channel and talent order depend on them.
                fields = ", ".join(["rowid", *(f'"{c}"' for c in columns)])
                query = f'SELECT {fields} FROM "{table}" ORDER BY rowid'
                placeholders = ",".join("?" for _ in range(len(columns) + 1))
                db.executemany(f'INSERT INTO "{table}" ({fields}) VALUES ({placeholders})', source.execute(query))
                checks[table] = query
            for _, sql in triggers:
                db.execute(sql)
            db.execute("INSERT INTO weapon_pick_cutoff VALUES (?)", (date,))
            carry_counters(source, db)
            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("Foreign key check failed")
            for table, query in checks.items():
                print(f"{table}: {check_rows(source, db, table, query)} equal")
            # The score view is the only derived relation in the old schema.
            query = "SELECT * FROM campaign_score_history ORDER BY event_id, field, old_value, new_value"
            check_rows(source, db, "campaign_score_history", query)
    finally:
        conn.execute("PRAGMA foreign_keys=ON")


def journal(db, path, role):
    if not check_database(db):
        raise ValueError(f"Expected an initialized journal at {path}")
    generation, marks = read_generation(db), counters(db)
    # Compare the same logical allocator across a change of table name.
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='rolls' AND type='table'").fetchone():
        # A migrated backup already has a contest counter for the same openers.
        opener, = db.execute("SELECT coalesce(max(roll_id),0) FROM rolls WHERE opposed_of=roll_id").fetchone()
        if opener:
            marks["contests"] = max(marks.get("contests", 0), opener)
    for old, new in (("rolls", "tests"), ("roll_events", "payments")):
        if old in marks:
            marks[new] = max(marks.pop(old), marks.get(new, 0))
    if "campaign_events" in marks:
        marks["events"] = max(marks.pop("campaign_events"), marks.get("events", 0))
    if "campaigns" in marks:
        marks["campaign_records"] = max(marks.pop("campaigns"), marks.get("campaign_records", 0))
    if "investigators" in marks:
        marks["characters"] = max(marks.pop("investigators"), marks.get("characters", 0))
    if "questions" in marks:
        marks["question_records"] = max(marks.pop("questions"), marks.get("question_records", 0))
    display = dict(marks)
    if "question_records" in display:
        display["questions"] = display.pop("question_records")
    if "campaign_records" in display:
        display["campaigns"] = display.pop("campaign_records")
    if "characters" in display:
        display["investigators"] = display.pop("characters")
    print(f"{role} {path.resolve()}  {generation.stamp}  counters {dict(sorted(display.items()))}", flush=True)
    return generation, marks


def last_served(db, path):
    try:
        return journal(db, path, "Last served")
    except sqlite3.OperationalError as exc:
        # Python 3.10 only supplies the SQLite message.
        name = getattr(exc, "sqlite_errorname", "")
        if not name.startswith("SQLITE_READONLY") and "readonly" not in str(exc).lower():
            raise
        raise ValueError(
            'The last served journal may need SQLite recovery — keep the bot stopped, run '
            f'python scripts/apply_sql.py --db "{path.resolve()}" once and retry after it succeeds.'
        ) from exc


def reserve(db, previous):
    if previous is None:
        return raise_generation(db)
    served, issued = previous
    current = counters(db)
    for table, mark in issued.items():
        if table in ("tests", "payments") and db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='rolls' AND type='table'").fetchone():
            table = "rolls" if table == "tests" else "roll_events"
        if table == "characters" and not db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='coc_sheets'").fetchone():
            table = "investigators"
        if table == "campaign_records" and not db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='campaign_records'").fetchone():
            table = "campaigns"
        if table == "events" and db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='campaign_events' AND type='table'").fetchone():
            table = "campaign_events"
        if table == "question_records" and not db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='question_records'").fetchone():
            table = "questions"
        if mark >= current.get(table, 0):
            set_counter(db, table, mark + 1)
    return raise_generation(db, abandoned=served.number)


def subject(name, number, fallback):
    if number is None:
        return fallback
    # Keep each item pasteable on one line without pinging anyone.
    label = " ".join((name or fallback).split()).replace("@", "@\u200b")
    return f"{label} (#{number})"


def close_open(conn, previous=None):
    with one_tx(conn) as db:
        questions = db.execute(
            "SELECT q.question_id, q.kind, c.name, q.campaign_id, i.name, q.investigator_id, q.channel_id "
            "FROM questions q LEFT JOIN campaigns c ON c.campaign_id=q.campaign_id "
            "LEFT JOIN characters i ON i.character_id=q.investigator_id "
            "WHERE q.status='open' ORDER BY q.question_id").fetchall()
        kinds = Counter(row[1] for row in questions)
        question_records.retire_for_switch(db)
        offline = db.execute("UPDATE sheet_outbox SET delivery='offline' WHERE delivery='pending'").rowcount
        before = read_generation(db)
        current = reserve(db, previous)
    lines = []
    for number, kind, campaign, cid, hero, iid, channel in questions:
        where = f"<#{channel}>" if channel else "no channel recorded"
        lines.append(f"Closed #{number} | {subject(campaign, cid, 'No campaign')} | "
                     f"{subject(hero, iid, 'No individual hero')} | {kind} | {where}")
    lines.append(f"Closed {len(questions)} questions {dict(sorted(kinds.items()))}. "
                 f"Marked {offline} sheet change(s) offline. Generation {before.stamp} -> {current.stamp}.")
    return "\n".join(lines)


def copy_database(backup: Path, target: Path, *, served: Path | None = None):
    print(STOP, flush=True)
    for suffix in ("", "-journal", "-wal", "-shm"):
        if os.path.lexists(str(target) + suffix):
            raise FileExistsError(f"Destination already exists: {target}{suffix}")
    with read_only(backup) as source:
        date = source_date(source)
        print(f"Archive {backup.resolve()}  no generation  counters {dict(sorted(counters(source).items()))}")
        print(f"New destination {target.resolve()}  not yet created", flush=True)
        previous = None
        if served is not None:
            with read_only(served) as old:
                previous = last_served(old, served)
        # Publish only the verified, closed file. A concurrent creator wins
        # without either run overwriting the other's database.
        with tempfile.TemporaryDirectory(dir=target.parent) as folder:
            staging = Path(folder, "journal.db")
            staging.touch(mode=0o600)
            with get_conn(staging) as db:
                # Transfer and verify in the frozen import layout, then upgrade normally.
                migrate(db, through=11)
                # Validate before publishing and reserve the IDs bootstrap would have issued.
                catalogue.load_content(db, settings, None)
                copy_rows(source, db, date)
                migrate(db)
                summary = close_open(db, previous)
            try:
                os.link(staging, target)
            except FileExistsError:
                raise
            except OSError as exc:
                raise OSError("Could not publish the database by hard link. Check permissions and use a local "
                              f"disk that supports hard links. {exc}") from exc
    print(summary)


RESTORE_HELP = ("Keep the bot stopped. Supply the last served journal and a separate restored backup "
                "as --after-restore ABANDONED RESTORED. The backup alone cannot identify the last "
                "generation or numbers used.")


def after_restore(abandoned: Path, restored: Path):
    print(STOP, flush=True)
    if not abandoned.is_file() or not restored.is_file():
        raise ValueError(RESTORE_HELP)
    if abandoned.samefile(restored):
        raise ValueError(RESTORE_HELP)
    with read_only(abandoned) as old, get_conn(restored) as conn, one_tx(conn) as db:
        served, issued = last_served(old, abandoned)
        backup, current = journal(db, restored, "Restore target")
        if served.lineage != backup.lineage:
            raise ValueError("Different journal lineages. Restore a backup of the last served installation.")
        if backup.number == served.number + 1 and current == {k: v + 1 for k, v in issued.items()}:
            raise ValueError("Numbers already reserved or the files look swapped. Check the last served path.")
        if backup.number > served.number or any(mark > issued.get(k, 0) for k, mark in current.items()):
            raise ValueError("The files look swapped. Supply the last served journal first, then its older backup.")
        advanced = reserve(db, (served, issued))
    print(f"Reserved numbers from the abandoned database. Last served {served.stamp}. "
          f"Generation {backup.stamp} -> {advanced.stamp}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--after-restore", action="store_true",
                      help="Use the abandoned journal as source and the restored backup as target")
    mode.add_argument("--served", type=Path, metavar="LAST_JOURNAL",
                      help="Required for another switch after this application has served a journal")
    parser.add_argument("source", type=Path, nargs="?")
    parser.add_argument("target", type=Path, nargs="?")
    args = parser.parse_args()
    if args.target is None:
        parser.error(RESTORE_HELP if args.after_restore else "Supply both BACKUP and a new destination path.")
    try:
        if args.after_restore:
            after_restore(args.source, args.target)
        else:
            copy_database(args.source, args.target, served=args.served)
    except (ValueError, RuntimeError, sqlite3.Error, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
