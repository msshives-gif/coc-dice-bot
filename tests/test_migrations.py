import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from engine.storage import migrate as runner
from engine.storage.connection import connect
from cocbot.db.legacy_import import import_legacy_characters
from engine.storage.migrate import MIGRATIONS_DIR, applied_versions, discover, migrate
from scripts import apply_sql, db_shell, import_legacy_characters as legacy_script, reports

def _tables(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


class MigrationTests(unittest.TestCase):
    def test_lowest_recorded_name_is_the_only_ownership_marker(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "book.db"
            with closing(connect(path)) as conn:
                conn.executescript("CREATE TABLE other_table(x); INSERT INTO other_table VALUES(1);"
                                   "CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, name TEXT);"
                                   "INSERT INTO schema_migrations VALUES(8,'001_core_schema.sql');")
                runner.check_database(conn)  # Neither the number nor extra tables signal another game.
                conn.execute("INSERT INTO schema_migrations VALUES(2,'002_foreign.sql')")
                conn.commit()
                before = path.read_bytes()
                conn.execute("INSERT INTO other_table VALUES(2)")
                with self.assertRaisesRegex(SystemExit, "Wrong database.*002_foreign"):
                    migrate(conn)
                self.assertTrue(conn.in_transaction)
            for script, args in [(apply_sql, []), (legacy_script, ["--owner", "123"]),
                                 (db_shell, ["DROP TABLE other_table"]), (reports, ["list"])]:
                with self.subTest(script=script.__name__), patch.object(sys, "argv", ["script", "--db", str(path), *args]):
                    with self.assertRaisesRegex(SystemExit, "Wrong database"):
                        script.main()
            self.assertEqual(before, path.read_bytes())

    def test_resume_interrupted_install_with_partial_legacy_tables(self):
        with closing(connect(":memory:")) as conn:
            runner._ensure_table(conn)
            conn.executescript("CREATE TABLE skill_categories(category_key TEXT PRIMARY KEY);"
                               "CREATE TABLE characters(id INTEGER PRIMARY KEY, user_id TEXT, name TEXT);"
                               "INSERT INTO characters VALUES(7, '555', 'Survivor');"
                               "CREATE VIEW names AS SELECT name FROM characters;")
            migrate(conn)
            self.assertEqual(conn.execute("SELECT name FROM investigators").fetchone()[0], "Survivor")
            self.assertEqual(conn.execute("SELECT name FROM names").fetchone()[0], "Survivor")

    def test_overlapping_migration_folders_stop_before_ledger_creation(self):
        other = replace(runner.GAME, first_install=False, first_migration="001_other.sql")
        for first, second in (("a", "b"), ("b", "a")):
            with self.subTest(first=first), tempfile.TemporaryDirectory() as folder, closing(connect(":memory:")) as conn:
                own, extra = Path(folder) / first, Path(folder) / second
                own.mkdir()
                extra.mkdir()
                (own / "001_other.sql").touch()
                (extra / "001_extra.sql").touch()
                with patch.object(runner, "GAME", other), patch.object(runner, "_FOLDERS", (own, extra)):
                    with self.assertRaisesRegex(RuntimeError, "Duplicate migration version 1"):
                        migrate(conn)
                self.assertFalse(_tables(conn))

    def test_fresh_database(self):
        conn = connect(":memory:")
        applied = migrate(conn)
        self.assertEqual([m.name for m in discover()], applied)
        self.assertTrue({"investigators", "investigator_skills", "active_investigators", "skill_defs"} <= _tables(conn))
        self.assertGreaterEqual(conn.execute("SELECT COUNT(*) FROM skill_defs").fetchone()[0], 91)
        self.assertEqual(migrate(conn), [])  # idempotent
        conn.close()

    def test_versions_unique_and_ordered(self):
        versions = [m.version for m in discover()]
        self.assertEqual(versions, sorted(set(versions)))

    def test_upgrade_database_created_by_old_apply_sql(self):
        """Old apply_sql.py ran 001-005 without tracking. Data must survive."""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "old.sqlite3")
            raw = sqlite3.connect(path)
            for p in sorted(Path(MIGRATIONS_DIR).glob("00[1-5]_*.sql")):
                raw.executescript(p.read_text(encoding="utf-8"))
            # a user customisation that must not be lost
            raw.execute(
                "INSERT INTO skill_def_aliases(lang, alias, skill_id) "
                "SELECT 'en', 'sh', skill_id FROM skill_defs WHERE key='spot_hidden'"
            )
            raw.commit()
            raw.close()

            conn = connect(path)
            migrate(conn)
            self.assertEqual(applied_versions(conn), {m.version for m in discover()})
            self.assertGreaterEqual(conn.execute("SELECT COUNT(*) FROM skill_defs").fetchone()[0], 91)
            self.assertIsNotNone(conn.execute("SELECT 1 FROM skill_def_aliases WHERE alias='sh'").fetchone())
            conn.close()

    def test_legacy_tables_imported_and_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "legacy.sqlite3")
            raw = sqlite3.connect(path)
            raw.executescript(
                """
                CREATE TABLE guild_settings (guild_id TEXT PRIMARY KEY, active_character_id INTEGER);
                CREATE TABLE characters (id INTEGER PRIMARY KEY, guild_id TEXT, user_id TEXT, name TEXT,
                                         hp INTEGER, san INTEGER, mp INTEGER);
                CREATE TABLE attributes (character_id INTEGER PRIMARY KEY, str INT, con INT, siz INT, dex INT,
                                         app INT, int INT, pow INT, edu INT);
                INSERT INTO characters VALUES (1, 'g1', '555', 'Old Timer', 9, 50, 8);
                INSERT INTO attributes VALUES (1, 50, 50, 50, 50, 50, 50, 50, 50);
                INSERT INTO attributes VALUES (2, 40, 40, 40, 40, 40, 40, 40, 40);  -- no owner known
                INSERT INTO guild_settings VALUES ('g1', 1);
                """
            )
            raw.commit()
            raw.close()

            conn = connect(path)
            migrate(conn)
            rows = conn.execute("SELECT * FROM investigators").fetchall()
            self.assertEqual(len(rows), 1)
            self.assertEqual((rows[0]["owner_user_id"], rows[0]["name"], rows[0]["char_pow"], rows[0]["hp_current"]),
                             ("555", "Old Timer", 50, 9))
            # legacy tables untouched
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM attributes").fetchone()[0], 2)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM guild_settings").fetchone()[0], 1)

            # operator assigns the orphan; re-running is idempotent
            report = import_legacy_characters(conn, default_owner="777")
            conn.commit()
            self.assertEqual(report.imported, [2])
            self.assertEqual(report.already_imported, [1])
            again = import_legacy_characters(conn, default_owner="777")
            self.assertEqual(again.imported, [])
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM investigators").fetchone()[0], 2)
            conn.close()


if __name__ == "__main__":
    unittest.main()
