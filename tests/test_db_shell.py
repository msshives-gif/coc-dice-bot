"""The hand-repair shell reaches a finished sheet, which a plain SQLite connection cannot."""
import importlib.util
import sqlite3
from contextlib import closing
from pathlib import Path

from cocbot.db.connection import connect
from tests.helpers import prepared_db
from tests.test_pulp_discord_play import heroes

_spec = importlib.util.spec_from_file_location("db_shell", Path(__file__).resolve().parents[1] / "scripts" / "db_shell.py")
db_shell = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(db_shell)


def test_hand_repair_saves_only_on_commit_and_is_never_announced():
    with prepared_db(heroes) as (path, ids):
        ada = ids[0]
        change = f"UPDATE investigators SET luck=luck-5 WHERE investigator_id={ada};"
        with closing(sqlite3.connect(path)) as plain:
            try:
                plain.execute(change)
                refused = False
            except sqlite3.OperationalError:
                refused = True
        assert refused      # the reason the shell exists; if this stops failing, the shell is no longer needed

        said = []
        with closing(connect(path)) as conn:
            before = conn.execute("SELECT luck FROM investigators WHERE investigator_id=?", (ada,)).fetchone()[0]
            db_shell.session(conn, ["UPDATE investigators", f"SET luck=luck-5 WHERE investigator_id={ada};", ".quit"], said.append)
        with closing(connect(path)) as conn:
            assert conn.execute("SELECT luck FROM investigators WHERE investigator_id=?", (ada,)).fetchone()[0] == before
            db_shell.session(conn, [change, ".commit", "SELECT nope;"], said.append)
        with closing(connect(path)) as conn:
            assert conn.execute("SELECT luck FROM investigators WHERE investigator_id=?", (ada,)).fetchone()[0] == before - 5
            deliveries = {r[0] for r in conn.execute("SELECT delivery FROM sheet_outbox WHERE investigator_id=? AND field='luck'", (ada,))}
        assert deliveries == {"offline"}
        assert "unsaved changes dropped" in said and "saved" in said and any(s.startswith("error:") for s in said)
