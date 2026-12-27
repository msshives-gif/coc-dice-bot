"""Run SQL on the bot database by hand, the way the bot itself opens it.

Usage:
    python scripts/db_shell.py                      # a prompt; uses COC_DB_PATH or data/coc_journal.sqlite3
    python scripts/db_shell.py --db PATH
    python scripts/db_shell.py "UPDATE ...;" "SELECT ...;"   # run these and save if all succeed

A plain SQLite tool cannot change a finished investigator: the database records every sheet
change through functions that only the bot's own connection provides. This shell opens that
connection, so ordinary statements work. A change made here is recorded as made outside Discord and
is never posted to a channel.

At the prompt a statement ends with a semicolon. Nothing is saved until .commit, a CREATE, DROP
or ALTER included; .rollback drops what was changed since the last save; .tables lists tables;
.quit leaves (unsaved changes are dropped). Saving is done with these commands only: BEGIN,
COMMIT and ROLLBACK typed as SQL are refused. Every statement runs inside the shell's own
transaction, so the two that cannot (VACUUM, and switching PRAGMA foreign_keys) are refused too.

WHILE A CHANGE WAITS FOR .commit THE BOT CANNOT WRITE: its commands fail after about ten seconds.
Save or drop promptly, or stop the bot first for a long repair. Reading holds nothing.
Take a backup first.
"""
from __future__ import annotations

import argparse
import re
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.packages import DEFAULT, GAMES

_CONTROL = ("begin", "commit", "end", "rollback", "savepoint", "release")
_COMMENTS = re.compile(r"\A(?:\s+|--[^\n]*(?:\n|\Z)|/\*.*?(?:\*/|\Z))*", re.S)
_HELD = "the bot cannot write until .commit or .rollback"


def run(conn: sqlite3.Connection, sql: str, out=print) -> str:
    """One statement: "rows" for a query, "wrote" for a change, "" for a failure (reported; the session stays usable)."""
    body = _COMMENTS.sub("", sql, count=1).lower()
    first = re.match(r"[a-z]+", body)
    if first and first[0] in _CONTROL:
        out("error: save with .commit and drop with .rollback (transaction statements are not taken here)")
        return ""
    if first and (first[0] == "vacuum" or re.match(r"pragma\s+foreign_keys\s*[=(]", body)):
        out("error: this cannot run inside the shell's transaction, so it is not taken here")
        return ""
    try:
        if not conn.in_transaction:
            conn.execute("BEGIN")       # so that CREATE, DROP and ALTER wait for the save as well
        before = conn.total_changes
        cur = conn.execute(sql)
        rows = cur.fetchall() if cur.description else None
    except sqlite3.Error as exc:
        out(f"error: {exc}")
        return ""
    if rows is not None:
        out(" | ".join(col[0] for col in cur.description))
        for row in rows:
            out(" | ".join("NULL" if v is None else str(v) for v in row))
        out(f"({len(rows)} row(s))")
        if conn.total_changes == before:
            return "rows"
        out(f"changed, not saved yet: {_HELD}")     # a change that RETURNs rows
        return "wrote"
    out((f"{cur.rowcount} row(s) changed" if cur.rowcount >= 0 else "done") + f", not saved yet: {_HELD}")
    return "wrote"


def session(conn: sqlite3.Connection, lines, out=print, state=None) -> None:
    """The prompt's loop, fed any iterable of lines. ``state["pending"]`` tells the prompt a statement is unfinished."""
    state = {} if state is None else state
    pending, unsaved = "", False
    for line in lines:
        text = line.strip()
        if text.startswith("."):
            if pending:
                out("unfinished statement dropped")
                pending = ""
            if text in (".quit", ".exit"):
                break
            if text == ".commit":
                conn.commit()
                unsaved = False
                out("saved")
            elif text == ".rollback":
                conn.rollback()
                unsaved = False
                out("dropped")
            elif text == ".tables":
                run(conn, "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name;", out)
            else:
                out("commands: .commit  .rollback  .tables  .quit")
        else:
            pending = (pending + "\n" + line).strip()
            if not pending.strip("; \n\t"):
                pending = ""
            elif sqlite3.complete_statement(pending):
                unsaved = run(conn, pending, out) == "wrote" or unsaved
                pending = ""
                if unsaved and not conn.in_transaction:     # only a statement that got past the refusal can do this
                    unsaved = False
                    out("warning: that statement ended the transaction itself; look at what is on disk before going on")
        if not unsaved and conn.in_transaction:
            conn.rollback()             # a read must not hold the database against the bot
        state["pending"] = bool(pending)
    if conn.in_transaction:
        conn.rollback()
    if unsaved:
        out("unsaved changes dropped")


def _prompt(state):
    while True:
        try:
            yield input("...> " if state.get("pending") else "sql> ")
        except EOFError:
            return


def open_database(path: Path):
    """Probe without write access. A renamed archive is still an archive."""
    from engine.config import GAME, database_path
    from engine.launch import RETIRED_MIGRATION
    from engine.storage.connection import connect, install_functions
    from engine.storage.migrate import check_database

    path = Path(database_path(str(path)))
    probe = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        if probe.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'").fetchone():
            first = probe.execute("SELECT name FROM schema_migrations ORDER BY version LIMIT 1").fetchone()
            if GAME.first_install and first == (RETIRED_MIGRATION,):
                probe.row_factory = sqlite3.Row
                install_functions(probe, str(path))
                print("Original database opened read-only.")
                return probe
        check_database(probe)
    except BaseException:
        probe.close()
        raise
    probe.close()
    return connect(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--game", choices=GAMES, default=DEFAULT)
    parser.add_argument("--db", help="SQLite database path")
    parser.add_argument("sql", nargs="*", help="statements to run and save; none opens a prompt")
    args = parser.parse_args()
    GAMES[args.game].choose()
    from engine.config import settings

    if args.db is None:
        args.db = str(settings.DB_PATH)
    if not Path(args.db).is_file():
        print(f"error: no database at {args.db}")
        return 1
    conn = open_database(Path(args.db))
    try:
        if args.sql:
            results = []
            for statement in args.sql:
                results.append(run(conn, statement))
                if not results[-1]:
                    break
            if all(results):
                conn.commit()
                print("saved" if "wrote" in results else "nothing to save")
                return 0
            conn.rollback()
            print("nothing saved")
            return 1
        print(f"{args.db}: statements end with ';'. Nothing is saved until .commit, and while a change waits "
              f"{_HELD}. (.quit leaves)")
        state = {}
        session(conn, _prompt(state), state=state)
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
