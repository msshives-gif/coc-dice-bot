"""Inspect the local bug report queue. No Discord connection required."""
from __future__ import annotations

import argparse
import getpass
import json
import locale
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cocbot.bug_reports import place
from cocbot.config import settings
from cocbot.db.connection import connect
from cocbot.i18n import render
from cocbot.preferences import language_from_locale
from cocbot.ui.keeper_text import _age


def main():
    lang = language_from_locale(locale.getlocale()[0])
    parser = argparse.ArgumentParser(description=render("rep_cli", lang))
    parser.add_argument("--db", type=Path, default=settings.DB_PATH, help=render("rep_db", lang))
    commands = parser.add_subparsers(dest="action", required=True)
    listing = commands.add_parser("list", help=render("rep_list", lang))
    listing.add_argument("--all", action="store_true", help=render("rep_all", lang))
    for action in ("show", "close", "reopen"):
        sub = commands.add_parser(action, help=render("rep_" + action, lang))
        sub.add_argument("number", type=int)
        if action == "close":
            sub.add_argument("--note", required=True, help=render("rep_note", lang))
    args = parser.parse_args()
    if not args.db.is_file():
        sys.exit(render("rep_missing_db", lang, path=args.db))
    try:
        with closing(connect(args.db)) as conn, conn:
            if args.action == "list":
                rows = conn.execute("SELECT report_id, created_at, status, guild_id, channel_id, campaign_id, "
                                    "reporter_id, text FROM bug_reports WHERE status='open' OR ? "
                                    "ORDER BY report_id DESC", (args.all,))
                now = datetime.now(timezone.utc)
                found = False
                for row in rows:
                    found = True
                    when = datetime.fromisoformat(row["created_at"].replace("Z", "+00:00"))
                    kind = render(place(row["guild_id"], row["campaign_id"]), lang)
                    first = json.dumps(row["text"].splitlines()[0], ensure_ascii=False)
                    status = render("rep_" + row["status"], lang)
                    print(f"#{row['report_id']}  {status}  {_age(when, now, lang)}  "
                          f"{kind} {row['channel_id']}  {row['reporter_id']}  {first}")
                if not found:
                    print(render("rep_none", lang))
                return
            if args.action == "close":
                conn.execute("UPDATE bug_reports SET status='closed', closed_by=?, "
                             "closed_at=strftime('%Y-%m-%dT%H:%M:%fZ','now'), closing_note=? "
                             "WHERE report_id=? AND status='open'", (getpass.getuser(), args.note, args.number))
            elif args.action == "reopen":
                conn.execute("UPDATE bug_reports SET status='open', closed_by=NULL, closed_at=NULL, "
                             "closing_note=NULL WHERE report_id=? AND status='closed'", (args.number,))
            row = conn.execute("SELECT * FROM bug_reports WHERE report_id=?", (args.number,)).fetchone()
            if not row:
                sys.exit(render("rep_missing", lang, id=args.number))
            if args.action == "show":
                data = dict(row)
                data["context"] = json.loads(data.pop("context_json"))
                print(json.dumps(data, ensure_ascii=False, indent=2))
                return
        print(render("rep_status", lang, id=args.number, status=render("rep_" + row["status"], lang)))
    except (sqlite3.Error, OverflowError) as error:
        sys.exit(render("rep_error", lang, error=error))


if __name__ == "__main__":
    main()
