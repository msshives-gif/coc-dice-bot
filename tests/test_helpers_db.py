"""The test suite's own database helper: a copy must be what a real bootstrap makes.

``tests.helpers.fresh_db`` hands each test a copy of one bootstrapped database, to save time. The
authority here is ``cocbot.db.bootstrap.bootstrap`` run from nothing; the copy is compared with
it, table by table and row by row.
"""
from __future__ import annotations

import os
import re
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

from cocbot.db.bootstrap import bootstrap
from cocbot.db.connection import connect
from cocbot.occupations.catalogue import ENV_PATH, ENV_PULP_PATH
from tests import helpers
from tests.helpers import fresh_db

STAMP = re.compile(r"\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d(\.\d+)?")


def dump(conn: sqlite3.Connection) -> list:
    """Every statement that rebuilds the database, with the times of day taken out."""
    return [STAMP.sub("<time>", line) for line in conn.iterdump()]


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
        want = dump(authority)
        settings, isolation = file_settings(authority), authority.isolation_level
        self.assertGreater(len(want), 500, "the real database looks empty")
        self.assertEqual(bootstrap(authority), [])
        again = dump(authority)  # a real database after a restart (the catalogue sync runs again)
        self.made += 1
        for label, conn in (("memory", fresh_db()), ("file", fresh_db(self.path("copy%d.sqlite3" % self.made)))):
            with self.subTest(copy=label):
                self.keep(conn)
                self.assertEqual(dump(conn), want)
                self.assertEqual(file_settings(conn), settings)
                self.assertEqual(conn.isolation_level, isolation)
                self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
                self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
                self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertIs(conn.row_factory, sqlite3.Row)
                self.assertFalse(conn.in_transaction)
                self.assertEqual(bootstrap(conn), [], "a copy still had migrations to apply")
                self.assertEqual(dump(conn), again, "a copy restarts differently from a real one")

    def test_a_copy_equals_a_database_bootstrapped_from_nothing(self) -> None:
        self.assert_same_as_real()

    def count(self) -> int:
        return self.keep(fresh_db()).execute("SELECT COUNT(*) FROM occupations").fetchone()[0]

    def test_the_same_holds_when_either_catalogue_is_switched_off(self) -> None:
        both = self.count()
        seen = {}
        settings = {"standard only": {ENV_PULP_PATH: "none"},
                    "pulp only": {ENV_PATH: "none", ENV_PULP_PATH: "bundled"},
                    "neither": {ENV_PATH: "none", ENV_PULP_PATH: "none"}}
        for name, env in settings.items():
            with self.subTest(catalogues=name), mock.patch.dict(os.environ, env):
                self.assert_same_as_real()
                seen[name] = self.count()
                self.assertLess(seen[name], both, "the setting did not reach the copy")
        self.assertEqual(seen["neither"], 0)
        self.assertEqual(seen["standard only"] + seen["pulp only"], both)
        self.assertEqual(self.count(), both, "a switched-off copy leaked into the default")

    def test_each_copy_is_private(self) -> None:
        a, b = self.keep(fresh_db()), self.keep(fresh_db())
        fa, fb = self.keep(fresh_db(self.path("a.sqlite3"))), self.keep(fresh_db(self.path("b.sqlite3")))
        before = dump(b)
        for conn in (a, fa):
            conn.execute("DELETE FROM occupations")
            conn.commit()
        self.assertEqual(dump(b), before)
        self.assertEqual(dump(fb), before)
        self.assertEqual(dump(self.keep(fresh_db())), before, "a test's writes reached the template")

    def test_an_existing_file_is_bootstrapped_for_real(self) -> None:
        path = self.path("restart.sqlite3")
        self.keep(fresh_db())  # the template exists before the spy counts anything
        with mock.patch("cocbot.db.bootstrap.bootstrap", wraps=bootstrap) as spy:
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

    def test_the_template_is_built_once_per_setting(self) -> None:
        self.keep(fresh_db())
        built = len(helpers._TEMPLATES)
        with mock.patch("cocbot.db.bootstrap.bootstrap", wraps=bootstrap) as spy:
            for _ in range(3):
                self.keep(fresh_db())
                self.keep(fresh_db(self.path("n%d.sqlite3" % len(self.opened))))
            self.assertEqual(spy.call_count, 0)
        self.assertEqual(len(helpers._TEMPLATES), built)


@unittest.skipUnless("pytest" in sys.modules, "the disk-wait setting is applied by tests/conftest.py")
class NoDiskWaitsUnderPytestTests(unittest.TestCase):
    def test_every_way_of_opening_a_database_file_skips_the_disk_wait(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            for label, conn in (("connect", connect(os.path.join(d, "a.sqlite3"))),
                                ("raw", sqlite3.connect(os.path.join(d, "b.sqlite3"))),
                                ("copy", fresh_db(os.path.join(d, "c.sqlite3")))):
                with self.subTest(opened_by=label):
                    try:
                        self.assertEqual(conn.execute("PRAGMA synchronous").fetchone()[0], 0)
                    finally:
                        conn.close()


if __name__ == "__main__":
    unittest.main()
