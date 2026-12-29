"""Inspect the local bug report queue. No Discord connection required."""
from __future__ import annotations

import argparse
import getpass
import json
import locale
import re
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from importlib import import_module
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.packages import DEFAULT, GAMES


def _age(asked: datetime, now: datetime, lang: str) -> str:
    from engine.text.i18n import render

    minutes = int((now - asked).total_seconds() // 60)
    days = minutes // (24 * 60)
    if minutes < 1:
        return render("wl_now", lang)
    if minutes < 60:
        return render("wl_minutes", lang, n=minutes)
    if days == 0:
        return render("wl_hours", lang, n=minutes // 60)
    return render("wl_yesterday", lang) if days == 1 else render("wl_days", lang, n=days)


def _preview(text):
    line = next((s for s in re.split(r"[\r\n]", text) if s.strip()), "")
    # Keep each escape intact, including C0, C1 and Unicode bidi controls.
    parts = []
    size = 0
    for index, char in enumerate(line):
        if re.match(r"[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]", char):
            part = f"\\u{ord(char):04x}"
        else:
            part = "\\" + char if char in '"\\' else char
        size += len(part)
        if size > 100 or (size == 100 and index + 1 < len(line)):
            parts.append("…")
            break
        parts.append(part)
    return '"' + "".join(parts) + '"'


def _execute(conn, args):
    if args.action == "list":
        return conn.execute("SELECT report_id, created_at, status, guild_id, channel_id, campaign_id, "
                            "reporter_id, text FROM bug_reports WHERE status='open' OR ? "
                            "ORDER BY report_id DESC", (args.all,)).fetchall()
    if args.action == "show":
        return conn.execute("SELECT * FROM bug_reports WHERE report_id=?", (args.number,)).fetchone()
    if args.action == "share":
        return conn.execute("SELECT body FROM bug_reports LEFT JOIN bug_report_shares USING (report_id) "
                            "WHERE report_id=?", (args.number,)).fetchone()
    if args.action == "close":
        try:
            account = getpass.getuser()
        except (KeyError, OSError, ImportError):
            account = "unknown"
        changed = conn.execute("UPDATE bug_reports SET status='closed', closed_by=?, "
                               "closed_at=strftime('%Y-%m-%dT%H:%M:%fZ','now'), closing_note=? "
                               "WHERE report_id=? AND status='open'", (account, args.note, args.number))
    else:
        changed = conn.execute("UPDATE bug_reports SET status='open', closed_by=NULL, closed_at=NULL, "
                               "closing_note=NULL WHERE report_id=? AND status='closed'", (args.number,))
    if not changed.rowcount:
        if not conn.execute("SELECT 1 FROM bug_reports WHERE report_id=?", (args.number,)).fetchone():
            return None
        if args.action == "close":
            return "rep_already_closed"
    return "rep_closed" if args.action == "close" else "rep_open"


def main():
    choice = argparse.ArgumentParser(add_help=False)
    choice.add_argument("--game", choices=GAMES, default=DEFAULT)
    choice.add_argument("--db", type=Path, help="Explicit game database (no launcher settings)")
    selection, _ = choice.parse_known_args()
    from engine import launch

    package = GAMES[selection.game]
    if selection.db is None or launch.peek() is not None:
        # An embedded invocation must keep the already chosen installation.
        package.choose()
        return _run(choice)

    # Use the universal path checks with just this path. No credential file is needed.
    launch.universal()
    game = import_module(package.description).GAME
    with launch.using(game):
        from engine.config import ConfigurationError, configure_universal
        configure_universal({game.env_prefix + "DB_PATH": str(selection.db)})
        try:
            return _run(choice)
        except ConfigurationError as error:
            sys.exit(str(error))


def _run(choice):
    from engine.text.i18n import render
    from engine.text.preferences import language_from_locale

    lang = language_from_locale(locale.getlocale()[0])
    parser = argparse.ArgumentParser(parents=[choice], description=render("rep_cli", lang))
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("im-unrevealed", help="Count unrevealed secret tests in an IM database (read only).")
    listing = commands.add_parser("list", help=render("rep_list", lang))
    listing.add_argument("--all", action="store_true", help=render("rep_all", lang))
    for action in ("show", "share", "close", "reopen"):
        sub = commands.add_parser(action, help=render("rep_" + action, lang))
        sub.add_argument("number", type=int)
        if action == "close":
            sub.add_argument("--note", required=True, help=render("rep_note", lang))
    args = parser.parse_args()
    from engine.config import settings
    from engine.storage.connection import connect, connect_read_only
    from engine.storage.migrate import check_database
    from engine.table.reports import place

    if args.db is None:
        args.db = settings.DB_PATH
    if not args.db.is_file():
        sys.exit(render("rep_missing_db", lang, path=args.db))
    try:
        if args.action == "im-unrevealed":
            from imbot.game import GAME as im
            with closing(connect_read_only(args.db)) as conn:
                first = conn.execute("SELECT name FROM schema_migrations ORDER BY version LIMIT 1").fetchone()
                if first != (im.first_migration,):
                    sys.exit("Expected an Imperium Maledictum database.")
                count, = conn.execute("""
                    SELECT count(*) FROM tests WHERE visibility='concealed' AND NOT EXISTS (
                        SELECT 1 FROM posts WHERE about_kind='reveal' AND about_id=tests.test_id
                        AND side=0 AND part=0 AND private=0)
                """).fetchone()
            print(count)
            return
        with closing(connect(args.db)) as conn, conn:
            check_database(conn)
            result = _execute(conn, args)
    except (sqlite3.Error, OverflowError) as error:
        sys.exit(render("rep_error", lang, error=error))

    # A pager or a full pipe can block indefinitely. Release SQLite before any output.
    if args.action == "list":
        now = datetime.now(timezone.utc)
        for row in result:
            when = datetime.fromisoformat(row["created_at"].replace("Z", "+00:00"))
            kind = render(place(row["guild_id"], row["campaign_id"]), lang)
            status = render("rep_" + row["status"], lang)
            print(f"#{row['report_id']}  {status}  {_age(when, now, lang)}  "
                  f"{kind} {row['channel_id']}  {row['reporter_id']}  {_preview(row['text'])}")
        if not result:
            print(render("rep_none", lang))
    elif result is None:
        sys.exit(render("rep_missing", lang, id=args.number))
    elif args.action == "share":
        if result["body"] is None:
            sys.exit(render("rep_unavailable", lang, id=args.number))
        sys.stdout.buffer.write(result["body"].encode("utf-8"))
    elif args.action == "show":
        data = dict(result)
        data["context"] = json.loads(data.pop("context_json"))
        print(json.dumps(data, ensure_ascii=False, indent=2))
    elif result == "rep_already_closed":
        print(render("rep_already_closed", lang, id=args.number))
    else:
        print(render("rep_status", lang, id=args.number, status=render(result, lang)))


if __name__ == "__main__":
    main()
