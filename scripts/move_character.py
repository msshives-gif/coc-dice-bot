"""Offline recovery for a player who cannot sign in to the former account."""
import argparse
from collections import Counter
from contextlib import closing
from importlib import import_module
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine import launch
from tools.packages import GAMES


def check(conn):
    from engine.storage.migrate import check_database

    try:
        identified = check_database(conn)
    except SystemExit:
        raise SystemExit("Wrong game or invalid migration ledger.") from None
    if not identified or not conn.execute(
            "SELECT 1 FROM schema_migrations WHERE version=22 AND name='022_archive.sql'").fetchone():
        raise SystemExit("Use an existing database upgraded through migration 022.")


def move(args):
    from engine import config, instance
    from engine.storage.connection import connect, connect_read_only
    from engine.storage.one_tx import one_tx
    from engine.table.transfer import host_move

    path = Path(config.database_path(str(args.db)))
    with instance.hold(path, "move_character", ROOT, database=True):
        with closing(connect_read_only(path)) as conn:
            check(conn)
        with closing(connect(path)) as conn, one_tx(conn, dry=args.dry_run) as tx:
            check(tx)
            game = launch.current()
            if game.load_content and not game.first_install:
                try:
                    game.resolve_target("load_content", game.load_content)(tx, config.settings, None)
                except SystemExit:
                    raise SystemExit("Check the installed game content and database versions.") from None
            return host_move(path, tx, args.character, args.to, close=args.close_open_work,
                             abandon=args.abandon_open_work)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", choices=GAMES, required=True)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--character", type=int, required=True)
    parser.add_argument("--to", required=True, help="Verified human member's numeric Discord ID")
    parser.add_argument("--dry-run", action="store_true", help="Roll back the transaction after rehearsal")
    parser.add_argument("--close-open-work", action="store_true",
                        help="Allow listed cancellations and releases. Blocking work still stops the move.")
    parser.add_argument("--abandon-open-work", action="store_true",
                        help="End listed untimed work, including campaign combat, and record it in History. Timed work still blocks.")
    args = parser.parse_args()
    if not launch.valid_id(args.to) or int(args.to) >= 2**64 or not 0 < args.character < 2**63:
        parser.error("Check the character number and numeric Discord ID.")
    args.db = args.db.absolute()
    name = args.db.name.lower()
    if name.startswith(".env") or name.endswith(".settings") or not args.db.is_file():
        parser.error("Supply an existing game database.")
    launch.universal()
    from engine import config, instance
    game = import_module(GAMES[args.game].description).GAME
    config.configure_universal({game.env_prefix + "DB_PATH": str(args.db)})
    try:
        with launch.using(game):
            problems, counts = move(args)
            reasons = Counter(safe_reason(p) for p in problems)
    except instance.Held:
        raise SystemExit("Database in use. Stop the bot and retry.") from None
    except (sqlite3.Error, OSError, config.ConfigurationError):
        raise SystemExit("Check the database location, identity and installed migrations.") from None
    # Never print stored names, account IDs, question payloads or channel numbers.
    for problem, count in reasons.items():
        print(f"{count} x {problem}", file=sys.stderr)
    if counts:
        print(" ".join(f"{key}={value}" for key, value in counts.items()))
    if not args.dry_run and not problems and counts.get("abandoned_fumble"):
        print("Each listed Fumble is recorded as abandoned on transfer, including any awaiting No answer.")
    return int(bool(problems))


def safe_reason(problem):
    from engine.table.recovery import Item, NEVER

    # Only static kind names. Neither a translated message nor its stored arguments are safe here.
    if isinstance(problem, Item):
        return problem.kind + (" (requires --abandon-open-work)" if problem.until is NEVER else " (wait for expiry)")
    if problem.code == "give_operator_close":
        return "cancellations require --close-open-work"
    labels = {"give_block": "open question", "give_hidden": "sealed roll", "give_match": "contest",
              "give_window": "roll window", "give_run": "talent run", "give_hold": "reservation"}
    return labels.get(problem.code, problem.code.removeprefix("give_").replace("_", " "))


if __name__ == "__main__":
    sys.exit(main())
