"""Replay a tape with distinct higher starting numbers in the private fixture."""
import argparse
import asyncio
from functools import partial
from pathlib import Path
import re
import sys

import play


def shifted_fixture(seed, uniform_width):
    def shifted(db):
        if db.execute("PRAGMA database_list").fetchone()[2]:
            raise ValueError("expected an in-memory fixture")
        tables = dict(db.execute("SELECT name,sql FROM sqlite_master WHERE type='table' ORDER BY name"))
        # Ordinary rowid allocators lack a sequence. Recreate only these empty
        # tables and their indexes before seeding, keeping all constraints.
        decisions = "question_records" if "question_records" in tables else "questions"
        for table in (decisions, "bug_reports", "sheet_outbox"):
            if "AUTOINCREMENT" in tables[table].upper():
                continue
            if db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                raise ValueError(f"expected empty {table}")
            objects = list(db.execute("SELECT sql FROM sqlite_master WHERE tbl_name=? AND type!='table' "
                                      "AND sql IS NOT NULL", (table,)))
            tables[table], count = re.subn(r"INTEGER PRIMARY KEY\b", "INTEGER PRIMARY KEY AUTOINCREMENT",
                                           tables[table], flags=re.I)
            if count != 1:
                raise ValueError(f"no unique allocator for {table}")
            db.execute(f"DROP TABLE {table}")
            db.execute(tables[table])
            for sql, in objects:
                db.execute(sql)

        numbered = [name for name, sql in tables.items() if "AUTOINCREMENT" in sql.upper()]
        db.execute("BEGIN")
        db.execute("PRAGMA defer_foreign_keys=ON")
        for i, name in enumerate(numbered, 1):
            amount = 1000 * i + 37
            # Blast receipts iterate JSON keys in decimal string order.
            # Keep the fixture's 9/10 digit boundary at 9999/10000 for the
            # identity-only check. Also support probing the display change.
            if name in ("investigators", "characters") and not uniform_width:
                amount = 9990
            key, = [c[1] for c in db.execute(f'PRAGMA table_info("{name}")') if c[5]]
            if db.execute(f'SELECT 1 FROM "{name}" LIMIT 1').fetchone():
                if name not in ("skill_defs", "occupations"):
                    raise ValueError(f"unexpected seed rows in {name}")
                db.execute(f'UPDATE "{name}" SET {key}={key}+?', (amount,))
                if name == "skill_defs":
                    for child in ("skill_def_aliases", "skill_def_i18n"):
                        db.execute(f"UPDATE {child} SET skill_id=skill_id+?", (amount,))
            if not db.execute("UPDATE sqlite_sequence SET seq=seq+? WHERE name=?", (amount, name)).rowcount:
                db.execute("INSERT INTO sqlite_sequence VALUES(?,?)", (name, amount))
        db.commit()
        print(f"Shifted {len(numbered)} tables", *numbered, flush=True)
        return seed(db)

    return shifted


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path)
    parser.add_argument("tape", type=Path)
    parser.add_argument("--only")
    parser.add_argument("--skip", type=int, default=0)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--uniform-width", action="store_true",
                        help="also change the decimal ordering of the fixture heroes")
    args = parser.parse_args()
    shift = partial(shifted_fixture, uniform_width=args.uniform_width)
    sys.exit(asyncio.run(play.run(args.tree.resolve(), args.tape.resolve(), [], args.only, shift,
                                  args.skip, args.limit)))
