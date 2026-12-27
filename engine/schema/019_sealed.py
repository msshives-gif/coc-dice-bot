"""Widen the roll visibility check, retaining installation-specific indexes and triggers."""
from collections import Counter


def upgrade(conn):
    # SQLite has no ALTER CHECK. Rebuild under the migration runner's transaction
    # protocol, without renaming the live table (other objects refer to it).
    if not conn.in_transaction:
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("BEGIN IMMEDIATE")
    elif conn.execute("PRAGMA foreign_keys").fetchone()[0]:
        raise RuntimeError("Rebuilding rolls requires the schema migration lock")
    ddl, = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='tests'").fetchone()
    old = "CHECK(visibility IN ('public','private','concealed'))"
    new = "CHECK(visibility IN ('public','private','concealed','sealed'))"
    if new in ddl:
        return
    if ddl.count(old) != 1:
        raise RuntimeError("Unexpected roll visibility constraint")
    orphans = Counter(map(tuple, conn.execute("PRAGMA foreign_key_check")))
    objects = conn.execute("SELECT sql FROM sqlite_master WHERE tbl_name='tests' "
                           "AND type IN ('index','trigger') AND sql IS NOT NULL ORDER BY rowid").fetchall()
    marks = conn.execute("SELECT seq FROM sqlite_sequence WHERE name='tests'").fetchall()
    conn.execute("CREATE TEMP TABLE saved_rolls AS SELECT * FROM tests")
    conn.execute("DROP TABLE tests")
    conn.execute(ddl.replace(old, new))
    conn.execute("INSERT INTO tests SELECT * FROM temp.saved_rolls")
    conn.execute("DROP TABLE temp.saved_rolls")
    conn.execute("DELETE FROM sqlite_sequence WHERE name='tests'")
    conn.executemany("INSERT INTO sqlite_sequence(name,seq) VALUES ('tests',?)", marks)
    for sql, in objects:
        conn.execute(sql)
    if Counter(map(tuple, conn.execute("PRAGMA foreign_key_check"))) != orphans:
        raise RuntimeError("Foreign keys changed while widening roll visibility")
