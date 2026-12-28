"""Check an upgrade on a disposable SQLite backup. No bot settings or connection needed."""
import argparse
from collections import Counter
from contextlib import closing
from importlib import import_module
from pathlib import Path
import re
import sqlite3
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine import launch

GAMES = {"coc": "cocbot.coc", "im": "imbot.game", "mosh": "moshbot.game", "eote": "eotebot.game"}


def check(ok, label):
    print("OK" if ok else "FAIL", label)
    if not ok:
        raise SystemExit(1)


def simulate(tx, game, visibility):
    from engine.table import shown_ids
    from engine.table.journal import Journal
    from engine.table.records import Action, Request
    from engine.table.test_sets import TestSet

    if game == "coc":
        from cocbot.rolls.service import _new

        batch = TestSet(tx, None, None)
        batch.begin()
        secret = visibility == "concealed"
        number = _new(batch, ("1", None, None, None, "2", None, "none", "numeric", None, "50", 50,
                              None, "regular", 0, "{}", 42, "SUCCESS", "{}", None,
                              "private" if secret else visibility), concealed=secret)
    else:
        req = Request("probe-" + visibility, "1", "2", Action("test", typed_name="50"))
        tx._journal_request = req
        number = Journal(tx, req, 1, 1).reserve("numeric", "50", visibility=visibility)
    return shown_ids.shown(tx, number)


def rehearse(db, game):
    from engine.storage.one_tx import one_tx
    from engine.storage.connection import install_functions
    from engine.storage.migrate import check_database, migrate

    install_functions(db)
    db.execute("PRAGMA foreign_keys=ON")
    check(check_database(db), "game and migration ledger")
    before = Counter(map(tuple, db.execute("PRAGMA foreign_key_check")))
    old = db.execute("SELECT count(*) FROM tests").fetchone()[0]
    migrate(db)
    check([r[0] for r in db.execute("PRAGMA integrity_check")] == ["ok"], "integrity")
    check(Counter(map(tuple, db.execute("PRAGMA foreign_key_check"))) == before, "foreign keys unchanged")
    check(db.execute("SELECT count(*) FROM tests WHERE shown_id IS NULL").fetchone()[0] == old
          and not db.execute("SELECT 1 FROM tests WHERE shown_id IS NOT NULL LIMIT 1").fetchone(),
          "existing rolls keep their numbers")
    (number, last), = db.execute("SELECT public_number, last_test FROM roll_counter")
    maximum, = db.execute("SELECT coalesce(max(test_id),0) FROM tests").fetchone()
    check(number == last and number >= maximum, "counter covers previous IDs")
    check(any(r[1] == "tests_shown_id" and r[2] for r in db.execute("PRAGMA index_list(tests)"))
          and [r[2] for r in db.execute("PRAGMA index_info(tests_shown_id)")] == ["shown_id"], "unique index")
    check(db.execute("SELECT 1 FROM sqlite_master WHERE type='trigger' AND name='tests_keep' "
                     "AND tbl_name='tests' AND sql LIKE '%NEW.shown_id IS NOT OLD.shown_id%'").fetchone(),
          "permanent roll trigger")
    with one_tx(db, dry=True) as tx:
        check(simulate(tx, game, "public") == str(number + 1), "next public number")
        code = simulate(tx, game, "concealed")
        check(re.fullmatch("[a-f0-9]{6}", code) and not code.isdecimal(), "secret code")
    check(db.execute("SELECT count(*) FROM tests").fetchone()[0] == old, "inserts rolled back")
    print(f"Existing rolls: {old}, prior foreign key violations: {sum(before.values())}, "
          "simulated inserts rolled back: 2")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game", choices=GAMES)
    parser.add_argument("database", type=Path)
    args = parser.parse_args()
    launch.universal()
    game = import_module(GAMES[args.game]).GAME
    with launch.using(game), TemporaryDirectory() as folder:
        with closing(sqlite3.connect(Path(folder) / "copy.db")) as db:
            db.row_factory = sqlite3.Row
            with closing(sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True)) as source:
                source.backup(db)
            try:
                rehearse(db, args.game)
            except SystemExit as error:
                # A migration refusal can quote the source ledger's first row.
                if isinstance(error.code, str):
                    sys.exit("FAIL game or migration ledger")
                raise


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # SQLite and migration errors can include values from the source.
        sys.exit(f"FAIL rehearsal ({type(error).__name__})")
