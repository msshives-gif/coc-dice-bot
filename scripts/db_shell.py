"""Run SQL on the bot database by hand, the way the bot itself opens it.

Usage:
    python scripts/db_shell.py                      # a prompt; uses COC_DB_PATH or data/coc_bot.sqlite3
    python scripts/db_shell.py --db PATH
    python scripts/db_shell.py "UPDATE ...;" "SELECT ...;"   # run these and save if all succeed

A plain SQLite tool cannot change a finished investigator: the database records every sheet
change through functions that only the bot's own connection provides. This shell opens that
connection, so any statement works. A change made here is recorded as made outside Discord and
is never posted to a channel.

At the prompt a statement ends with a semicolon. Nothing is saved until .commit;
.rollback drops what was changed since the last save; .tables lists tables; .quit leaves
(unsaved changes are dropped). Take a backup first.
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cocbot.config import settings  # noqa: E402
from cocbot.db.connection import connect  # noqa: E402


def run(conn: sqlite3.Connection, sql: str, out=print) -> bool:
    """One statement. Rows are printed; a failure is reported and leaves the session usable."""
    try:
        cur = conn.execute(sql)
    except sqlite3.Error as exc:
        out(f"error: {exc}")
        return False
    if cur.description:
        out(" | ".join(col[0] for col in cur.description))
        rows = cur.fetchall()
        for row in rows:
            out(" | ".join("NULL" if v is None else str(v) for v in row))
        out(f"({len(rows)} row(s))")
    elif cur.rowcount >= 0:
        out(f"{cur.rowcount} row(s) changed, not saved yet")
    return True


def session(conn: sqlite3.Connection, lines, out=print) -> None:
    """The prompt's loop, fed any iterable of lines."""
    pending = ""
    for line in lines:
        text = line.strip()
        if not pending and text.startswith("."):
            if text in (".quit", ".exit"):
                break
            if text == ".commit":
                conn.commit()
                out("saved")
            elif text == ".rollback":
                conn.rollback()
                out("dropped")
            elif text == ".tables":
                run(conn, "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name", out)
            else:
                out("commands: .commit  .rollback  .tables  .quit")
            continue
        pending = (pending + "\n" + line).strip()
        if pending.endswith(";") and sqlite3.complete_statement(pending):
            run(conn, pending, out)
            pending = ""
    if conn.in_transaction:
        conn.rollback()
        out("unsaved changes dropped")


def _prompt():
    while True:
        try:
            yield input("sql> ")
        except EOFError:
            return


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", default=str(settings.DB_PATH), help="SQLite database path")
    parser.add_argument("sql", nargs="*", help="statements to run and save; none opens a prompt")
    args = parser.parse_args()
    if not Path(args.db).is_file():
        print(f"error: no database at {args.db}")
        return 1
    conn = connect(args.db)
    try:
        if args.sql:
            if all(run(conn, statement) for statement in args.sql):
                conn.commit()
                print("saved")
                return 0
            conn.rollback()
            print("nothing saved")
            return 1
        print(f"{args.db}: statements end with ';'. Nothing is saved until .commit (.quit leaves)")
        session(conn, _prompt())
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
