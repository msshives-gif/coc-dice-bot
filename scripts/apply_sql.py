"""Create or upgrade the bot database.

Usage:
    python scripts/apply_sql.py            # uses COC_DB_PATH or data/coc_journal.sqlite3
    python scripts/apply_sql.py --db PATH

Safe to run repeatedly: only pending migrations are applied. The bot also runs
this automatically at start-up.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.packages import DEFAULT, GAMES


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--game", choices=GAMES, default=DEFAULT)
    parser.add_argument("--db", help="SQLite database path")
    args = parser.parse_args()
    GAMES[args.game].choose()

    from engine.config import GAME, settings
    from engine.game import resolve
    from engine.storage.connection import get_conn
    from engine.bootstrap import bootstrap
    from engine.storage.migrate import applied_versions

    if args.db is None:
        args.db = str(settings.DB_PATH)
    if GAME.schema.before_open:
        resolve(GAME.schema.before_open)(args.db, settings.DATA_DIR)
    with get_conn(args.db) as conn:
        applied = bootstrap(conn, log=print)
        versions = sorted(applied_versions(conn))

    if not applied:
        print("[DONE] Database already up to date.")
    else:
        print(f"[DONE] Applied {len(applied)} migration(s).")
    print(f"       Database: {args.db}  (schema versions: {versions[0]:03d}-{versions[-1]:03d})")


if __name__ == "__main__":
    main()
