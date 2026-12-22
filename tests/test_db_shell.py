"""The hand-repair shell reaches a finished sheet, which a plain SQLite connection cannot."""
import importlib.util
import sqlite3
from contextlib import closing
from pathlib import Path

from engine.storage.connection import connect
from tests.helpers import prepared_db
from tests.test_pulp_discord_play import heroes

_spec = importlib.util.spec_from_file_location("db_shell", Path(__file__).resolve().parents[1] / "scripts" / "db_shell.py")
db_shell = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(db_shell)


def test_hand_repair_saves_only_on_commit_and_is_never_announced():
    with prepared_db(heroes) as (path, ids):
        ada = ids[0]
        change = f"UPDATE investigators SET luck=luck-5 WHERE investigator_id={ada};"
        luck = "SELECT luck FROM investigators WHERE investigator_id=?"
        with closing(sqlite3.connect(path)) as plain:
            try:
                plain.execute(change)
                refused = False
            except sqlite3.OperationalError:
                refused = True
        assert refused      # the reason the shell exists; if this stops failing, the shell is no longer needed

        def bot_can_write():
            with closing(sqlite3.connect(path, timeout=0.2)) as other:
                other.execute("CREATE TABLE IF NOT EXISTS probe(x)")
                other.execute("INSERT INTO probe VALUES (1)")
                other.commit()
            return True

        def reading_then_leaving():
            yield "SELECT name FROM investigators;"
            assert bot_can_write()      # a query left on the screen holds nothing
            yield "UPDATE investigators"
            yield f"SET luck=luck-5 WHERE investigator_id={ada};  -- two lines and a comment"
            yield "DROP TABLE sheet_quiet_events;"
            yield "COMMIT;"
            yield ".quit"

        said = []
        with closing(connect(path)) as conn:
            before = conn.execute(luck, (ada,)).fetchone()[0]
            conn.rollback()
            db_shell.session(conn, reading_then_leaving(), said.append)
        with closing(connect(path)) as conn:
            assert conn.execute(luck, (ada,)).fetchone()[0] == before            # left without .commit: nothing kept,
            assert conn.execute("SELECT count(*) FROM sheet_quiet_events").fetchone()[0] == 0   # the DROP neither,
            assert any("transaction statements" in s for s in said)             # and a typed COMMIT saved nothing
            conn.rollback()
            db_shell.session(conn, [change.replace(";", " RETURNING luck;"), ".commit", "SELECT nope;"], said.append)
        with closing(connect(path)) as conn:
            assert conn.execute(luck, (ada,)).fetchone()[0] == before - 5     # a change that returns rows is a change
            deliveries = {r[0] for r in conn.execute("SELECT delivery FROM sheet_outbox WHERE investigator_id=? AND field='luck'", (ada,))}
        assert deliveries == {"offline"}
        assert "unsaved changes dropped" in said and "saved" in said and any(s.startswith("error: no such") for s in said)
