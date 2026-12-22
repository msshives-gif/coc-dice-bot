"""The test suite's own database helper: a copy must be what a real bootstrap makes.

``tests.helpers.fresh_db`` hands each test a copy of one bootstrapped database, to save time. The
authority here is ``engine.bootstrap.bootstrap`` run from nothing; the copy is compared with
it, table by table and row by row.
"""
from __future__ import annotations

import os
import re
import sqlite3
import tempfile
import unittest
from unittest import mock

from engine.bootstrap import bootstrap
from engine.storage.connection import connect
from engine.storage.generation import read_generation
from tests.helpers import fresh_db

STAMP = re.compile(r"\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d(\.\d+)?")


def dump(conn: sqlite3.Connection) -> list:
    """Compare everything except the time of day and each bootstrap's random name."""
    lineage = read_generation(conn).lineage
    return [STAMP.sub("<time>", line.replace(lineage, "<lineage>")) for line in conn.iterdump()]


# Settings of the database file itself, which a dump does not show.
FILE_SETTINGS = ("user_version", "application_id", "page_size", "encoding", "auto_vacuum",
                 "schema_version", "page_count")


def file_settings(conn: sqlite3.Connection) -> dict:
    return {name: conn.execute("PRAGMA " + name).fetchone()[0] for name in FILE_SETTINGS}


def real(path: str = ":memory:") -> sqlite3.Connection:
    conn = connect(path)
    bootstrap(conn)
    return conn


class CopyIsARealDatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.opened = []
        self.made = 0
        self.addCleanup(lambda: [c.close() for c in self.opened])

    def keep(self, conn):
        self.opened.append(conn)
        return conn

    def path(self, name: str) -> str:
        return os.path.join(self.tmp.name, name)

    def assert_same_as_real(self) -> None:
        authority = self.keep(real())
        original = read_generation(authority)
        want = dump(authority)
        settings, isolation = file_settings(authority), authority.isolation_level
        self.assertGreater(len(want), 500, "the real database looks empty")
        self.assertEqual(bootstrap(authority), [])
        self.assertEqual(read_generation(authority), original)
        again = dump(authority)  # a real database after a restart (the catalogue sync runs again)
        self.made += 1
        for label, conn in (("memory", fresh_db()), ("file", fresh_db(self.path("copy%d.sqlite3" % self.made)))):
            with self.subTest(copy=label):
                self.keep(conn)
                copied = read_generation(conn)
                self.assertRegex(copied.lineage, r"^[0-9a-f]{32}$")
                self.assertNotEqual(copied.lineage, original.lineage)
                self.assertEqual(dump(conn), want)
                self.assertEqual(file_settings(conn), settings)
                self.assertEqual(conn.isolation_level, isolation)
                self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
                self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
                self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertIs(conn.row_factory, sqlite3.Row)
                self.assertFalse(conn.in_transaction)
                self.assertEqual(bootstrap(conn), [], "a copy still had migrations to apply")
                self.assertEqual(read_generation(conn), copied)
                self.assertEqual(dump(conn), again, "a copy restarts differently from a real one")

    def test_a_copy_equals_a_database_bootstrapped_from_nothing(self) -> None:
        self.assert_same_as_real()

    def count(self) -> int:
        return self.keep(fresh_db()).execute("SELECT COUNT(*) FROM occupations").fetchone()[0]


    def test_an_existing_file_is_bootstrapped_for_real(self) -> None:
        path = self.path("restart.sqlite3")
        self.keep(fresh_db())  # the template exists before the spy counts anything
        with mock.patch("engine.bootstrap.bootstrap", wraps=bootstrap) as spy:
            first = self.keep(fresh_db(path))
            self.assertEqual(spy.call_count, 0, "a new file should be a copy")
            first.execute("CREATE TABLE kept_by_the_test (word TEXT)")
            first.execute("INSERT INTO kept_by_the_test VALUES ('still here')")
            first.commit()
            first.close()
            second = self.keep(fresh_db(path))
            self.assertEqual(spy.call_count, 1, "an existing file was not bootstrapped")
        self.assertIs(second.row_factory, sqlite3.Row)
        self.assertEqual([r[0] for r in second.execute("SELECT word FROM kept_by_the_test")],
                         ["still here"], "the existing file was replaced")


if __name__ == "__main__":
    unittest.main()
