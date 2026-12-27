import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from dataclasses import replace
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from cocbot.db import repo_investigators as repo
from cocbot.occupations import catalogue
from engine.bootstrap import bootstrap
from engine.storage import migrate as runner
from engine.storage.connection import connect
from engine.storage.generation import raise_generation, read_generation
from engine.storage import campaigns
from engine.storage.migrate import migrate
from scripts import apply_sql, coc_archive, copy_coc, db_shell, reports
from tests.helpers import check_orphan_upgrade, fresh_db


def _tables(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _archive(path):
    """Build the old transfer shape without shipping a second migration chain."""
    with closing(connect(path)) as db, db:
        migrate(db, through=11)
        db.execute("PRAGMA foreign_keys=OFF")
        for name in ("control_generation", "weapon_pick_cutoff", "characters", "tests", "test_versions",
                     "contests", "events", "event_causes", "receipts"):
            db.execute(f"DROP TABLE {name}")
        db.execute("CREATE TABLE combat_soak(id)")
        db.execute("CREATE TABLE legacy_character_map(id)")
        db.execute("ALTER TABLE investigator_skills ADD COLUMN improvement_mark INTEGER DEFAULT 0")
        for name in ("hp", "mp", "san", "luck"):
            db.execute(f"ALTER TABLE campaign_investigators ADD COLUMN {name} INTEGER")
        db.execute("DELETE FROM schema_migrations")
        db.executemany("INSERT INTO schema_migrations(version,name) VALUES(?,?)", coc_archive.LEDGER)
        db.execute("INSERT INTO campaigns(name,created_by) VALUES('Lamp','4')")
        db.execute("INSERT INTO campaign_channels(rowid,channel_id,campaign_id,added_by) VALUES(39,'73',1,'4')")
        db.executemany("INSERT INTO investigators(investigator_id,owner_user_id,name) VALUES(?,'8',?)",
                       [(5, "Ada"), (12, "Deleted")])
        db.execute("DELETE FROM investigators WHERE investigator_id=12")
        db.executemany(
            "INSERT INTO rolls (roll_id, user_id, luck_scope, subject_kind, subject_label, target, dice_json, "
            "natural, natural_level, rules_json, visibility, effective, effective_level, sanity_loss_json, "
            "psychic_cost_json) VALUES (?, '8', 'none', 'numeric', '30', 30, '{}', 40, 'FAIL', '{}', "
            "'public', 40, 'FAIL', ?, ?)",
            [(7, '{"loss": 0, "dice": []}', None), (12, None, '{"con": "pending", "cost": 6}')])
        db.execute("INSERT INTO questions(kind,campaign_id,investigator_id,channel_id,audience,snapshot) "
                   "VALUES('party',1,5,'73','opener','{}')")
        db.execute("INSERT INTO sheet_outbox(actor_id,investigator_id,name,field,delivery) "
                   "VALUES('4',5,'Ada','hp','pending')")
        db.execute("DELETE FROM sqlite_sequence WHERE name IN ('questions','sheet_outbox','bug_reports')")


class MigrationTests(unittest.TestCase):
    def test_visibility_upgrade_preserves_the_old_installation(self):
        def schema(db):
            return set(map(tuple, db.execute("SELECT type,name,tbl_name,sql FROM sqlite_master")))

        def contents(db):
            return {name: sorted(map(tuple, db.execute(f'SELECT * FROM "{name}"')), key=repr)
                    for name in _tables(db)}

        with closing(connect(":memory:")) as db, closing(connect(":memory:")) as fresh:
            migrate(fresh)
            old = [m for m in runner.discover() if m.version != 19]
            with patch.object(runner, "discover", return_value=old):
                migrate(db)
            with db:
                db.executemany("""INSERT INTO tests(test_id,request,roller,typed_name,subject,label,channel,
                               rules_version,created_at,visibility,permanent)
                               VALUES(?,?,'22','Ada','numeric','A','999',1,1,?,1)""",
                               [(2, "a", "public"), (6, "b", "private"), (7, "c", "concealed")])
                db.execute("UPDATE sqlite_sequence SET seq=51 WHERE name='tests'")
                db.execute("""CREATE TEMP TRIGGER halt BEFORE INSERT ON schema_migrations WHEN NEW.version=19
                              BEGIN SELECT RAISE(ABORT,'interrupted'); END""")
            before, rows = schema(db), contents(db)
            with self.assertRaisesRegex(sqlite3.IntegrityError, "interrupted"):
                migrate(db)
            self.assertEqual(schema(db), before)
            self.assertEqual(contents(db), rows)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            db.execute("DROP TRIGGER halt")
            migrate(db)
            self.assertEqual(schema(db), schema(fresh))
            after = contents(db)
            ledger = after["schema_migrations"]
            added, = [r for r in ledger if r[0] == 19]
            self.assertEqual(added[1], "019_sealed.py")
            ledger.remove(added)
            self.assertEqual(after, rows)

    def test_draft_guard_before_late_game_migration(self):
        with closing(connect(":memory:")) as db, tempfile.TemporaryDirectory() as tmp:
            migrations = [m for m in runner.discover() if m.version <= 107 and m.version != 106]
            with patch.object(runner, "discover", return_value=migrations):
                migrate(db, through=105)
                self.assertIn("107_draft_builds.sql", migrate(db, through=107))
            late = Path(tmp) / "106_late.sql"
            late.write_text("CREATE TABLE late_106(id INTEGER);", encoding="utf8")
            migrations.append(runner.Migration(106, late.name, late))
            with patch.object(runner, "discover", return_value=sorted(migrations, key=lambda m: m.step)):
                self.assertEqual(migrate(db), [late.name])
                self.assertIn("late_106", _tables(db))
                self.assertEqual(migrate(db), [])

    def test_post_upgrade_is_atomic_and_preserves_addresses(self):
        with closing(connect(":memory:")) as db:
            migrate(db, through=16)
            with db:
                for n, post in enumerate(("001", None, None, None), 1):
                    db.execute("""INSERT INTO tests(test_id,request,roller,typed_name,subject,label,channel,
                                  rules_version,created_at,post) VALUES(?,?,'22','name','numeric','A','999',1,1,?)""",
                               (n, str(n), post))
                db.execute("""INSERT INTO contests(contest_id,version,state,first_test_id,second_test_id,starter,
                              channel,may,until,first_post,second_post) VALUES
                              (9,2,'answered',2,3,'22','999','others',3,'82','83'),
                              (10,1,'open',4,NULL,'22','999','others',3,'84',NULL)""")
            db.execute("""CREATE TEMP TRIGGER halt BEFORE INSERT ON schema_migrations WHEN NEW.version=17
                          BEGIN SELECT RAISE(ABORT,'interrupted'); END""")
            with self.assertRaisesRegex(sqlite3.IntegrityError, "interrupted"):
                migrate(db, through=17)
            self.assertNotIn("posts", _tables(db))
            db.execute("DROP TRIGGER halt")
            self.assertEqual(migrate(db, through=17), ["017_posts.sql"])
            self.assertEqual(migrate(db, through=17), [])
            self.assertCountEqual(list(map(tuple, db.execute("SELECT about_kind,about_id,side,destination,part,message_id,private FROM posts"))), [
                ("test", 1, 0, "999", 0, "001", 0), ("contest", 9, 1, "999", 0, "82", 0),
                ("contest", 9, 2, "999", 0, "83", 0), ("contest", 10, 1, "999", 0, "84", 0)])

            # Model a pre-existing import with legacy addresses but no destination.
            from engine.storage.migrate import reconcile_posts
            db.execute("CREATE TEMP VIEW contests AS SELECT 11 AS contest_id, NULL AS channel, "
                       "'85' AS first_post, '86' AS second_post")
            reconcile_posts(db)
            reconcile_posts(db)
            self.assertFalse(db.execute("SELECT 1 FROM posts WHERE destination IS NULL").fetchone())

    def test_old_orphan_does_not_block_roll_detail_upgrade(self):
        with closing(connect(":memory:")) as db:
            migrate(db, through=100)
            db.execute("PRAGMA foreign_keys=OFF")
            with db:
                db.execute("INSERT INTO roll_events(roll_id,actor_user_id,kind) VALUES(9999,'8','luck_spent')")
            db.execute("PRAGMA foreign_keys=ON")
            migrate(db)
            self.assertIn("coc_roll_details", {r[0] for r in db.execute("SELECT name FROM sqlite_master")})
            self.assertEqual([r[0] for r in db.execute("PRAGMA foreign_key_check")], ["payments"])

    def test_transfer_reserves_catalogue_ids_and_refuses_invalid_content(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(StringIO()):
            old, new, path = (Path(folder, name) for name in ("old", "new", "catalogue.json"))
            _archive(old)
            with closing(connect(old)) as db, db:
                copy_coc.set_counter(db, "occupations", 1)
            with patch.dict("os.environ", {catalogue.ENV_PATH: str(path), catalogue.ENV_PULP_PATH: "none"}):
                path.write_text('{"schema": 2}', encoding="utf8")
                with self.assertRaises(catalogue.CatalogueError):
                    copy_coc.copy_database(old, new)
                self.assertFalse(new.exists())

                entries = json.loads(catalogue.CATALOGUE_PATH.read_text(encoding="utf8"))["occupations"][:2]
                path.write_text(json.dumps({"schema": 1, "occupations": entries}), encoding="utf8")
                copy_coc.copy_database(old, new)
                with closing(connect(new)) as db:
                    self.assertIsNone(db.execute("SELECT 1 FROM occupations").fetchone())
                    bootstrap(db)
                    self.assertEqual(catalogue.find(db, "8", "3").key, entries[0]["key"])

    def test_old_orphan_follows_renamed_parent_but_new_one_blocks_startup(self):
        check_orphan_upgrade(self, "INSERT INTO investigator_skills(investigator_id,skill_key,value) "
                                   "VALUES({},'brawl',1)", "investigator_skills rowid=2 -> coc_sheets", through=100)

    def test_campaign_upgrade_can_retry_after_last_ledger_write_fails(self):
        with closing(connect(":memory:")) as db:
            migrate(db, through=11)
            with db:
                db.execute("INSERT INTO investigators(owner_user_id,name) VALUES ('8','Ada'), ('8','Retired')")
                db.execute("DELETE FROM investigators WHERE investigator_id=2")
                db.execute("INSERT INTO events(request,kind,actor,authority,reason,lines,reads,created_at) "
                           "VALUES('r','k','a','x','','[]','[]',0)")
                db.execute("INSERT INTO campaigns(name,created_by) VALUES ('Lamp','8')")
                db.execute("INSERT INTO campaign_channels(channel_id,campaign_id,added_by) VALUES(NULL,1,'8')")
                db.execute("INSERT INTO campaign_investigators(campaign_id,investigator_id,user_id) VALUES(1,1,'8')")
                db.execute("UPDATE campaign_investigators SET user_id='9'")
            # The independent sheet and roll upgrades commit before the campaign batch.
            db.execute("""CREATE TEMP TRIGGER stop_sheet BEFORE INSERT ON schema_migrations
                          WHEN NEW.version=100 BEGIN SELECT RAISE(ABORT,'sheet'); END""")
            before = db.serialize()
            with self.assertRaisesRegex(sqlite3.IntegrityError, "sheet"):
                migrate(db)
            self.assertEqual(db.serialize(), before)
            db.execute("DROP TRIGGER stop_sheet")
            migrate(db, through=101)
            self.assertIn("coc_sanity_losses", _tables(db))
            self.assertNotIn("campaign_records", _tables(db))
            before = db.serialize()
            with self.assertRaises(RuntimeError) as stop:
                migrate(db)
            self.assertIn("campaign_channels rowid=1 campaign=1 channel=NULL added_by=8", str(stop.exception))
            self.assertIn("campaign_investigators campaign=1 hero=1 user=9 owner=8", str(stop.exception))
            self.assertIn("The bot was not changed.", str(stop.exception))
            self.assertEqual(db.serialize(), before)
            with db:
                db.execute("UPDATE campaign_channels SET channel_id='7'")
                db.execute("UPDATE campaign_investigators SET user_id='8'")
                db.execute("""CREATE TRIGGER interrupt BEFORE INSERT ON schema_migrations
                              WHEN NEW.version=102 BEGIN SELECT RAISE(ABORT,'interrupted'); END""")
            before = db.serialize()
            with self.assertRaisesRegex(sqlite3.IntegrityError, "interrupted"):
                migrate(db, through=102)
            self.assertEqual(db.serialize(), before)
            self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            db.execute("DROP TRIGGER interrupt")
            migrate(db, through=102)
            with self.assertRaisesRegex(sqlite3.IntegrityError, "occupied"):
                migrate(db)
            self.assertEqual(db.execute("SELECT request FROM events").fetchone()[0], "r")
            self.assertEqual(repo.insert(db, "8", {"name": "Next"}), 3)

    def test_open_question_keeps_its_number_and_snapshot_across_restart(self):
        with closing(connect(":memory:")) as db:
            migrate(db, through=102)
            with db:
                db.execute("INSERT INTO questions(question_id,kind,audience,snapshot,condition_id) "
                           "VALUES(8,'wake','keeper','{  }',72), (99,'loss','keeper','{}',NULL)")
                db.execute("DELETE FROM questions WHERE question_id=99")
            before = read_generation(db)
            migrate(db)
            self.assertEqual(read_generation(db), before)
            self.assertEqual(tuple(db.execute("SELECT question_id,status,snapshot,condition_id FROM questions").fetchone()),
                             (8, "open", "{  }", 72))
            self.assertEqual(db.execute("INSERT INTO question_records(kind,audience,snapshot) "
                                        "VALUES('loss','keeper','{}')").lastrowid, 100)

    def test_switch_preserves_identity_and_retires_unfinished_work(self):
        with tempfile.TemporaryDirectory() as folder:
            old, new, later = (Path(folder, name) for name in ("old", "new", "later"))
            _archive(old)
            original = old.read_bytes()
            with redirect_stdout(StringIO()) as out:
                copy_coc.copy_database(old, new)
            self.assertEqual(old.read_bytes(), original)
            self.assertIn("Lamp (#1) | Ada (#5) | party | <#73>", out.getvalue())
            with closing(connect(new)) as db, db:
                first = read_generation(db)
                self.assertEqual(first.number, 1)
                self.assertEqual(tuple(db.execute("SELECT investigator_id,name FROM investigators").fetchone()), (5, "Ada"))
                self.assertEqual(db.execute("SELECT link_order FROM campaign_links").fetchone()[0], 39)
                self.assertEqual(list(map(tuple, db.execute(
                    "SELECT roll_id, sanity_loss_json, psychic_cost_json FROM coc_roll_details ORDER BY roll_id"))),
                    [(7, '{"loss": 0, "dice": []}', None), (12, None, '{"con": "pending", "cost": 6}')])
                self.assertEqual(tuple(db.execute("SELECT status,answer FROM questions").fetchone()), ("stale", "new database"))
                self.assertEqual(db.execute("SELECT delivery FROM sheet_outbox").fetchone()[0], "offline")
                self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
                self.assertEqual(copy_coc.counters(db)["sheet_outbox"], 1000001)
                issued = repo.insert(db, "8", {"name": "Later"})
                self.assertEqual(issued, 13)
            copy_coc.copy_database(old, later, served=new)
            with closing(connect(later)) as db:
                self.assertNotEqual(read_generation(db).lineage, first.lineage)
                self.assertEqual(read_generation(db).number, 2)
                self.assertGreater(copy_coc.counters(db)["characters"], issued)

    def test_restoring_with_swapped_paths_does_not_change_either_file(self):
        with tempfile.TemporaryDirectory() as folder:
            served, backup = Path(folder, "served"), Path(folder, "backup")
            with closing(fresh_db(str(served))) as db, db:
                with closing(sqlite3.connect(backup)) as other:
                    db.backup(other)
                repo.insert(db, "8", {"name": "Later"})
            before = served.read_bytes(), backup.read_bytes()
            with self.assertRaisesRegex(ValueError, "look swapped"):
                copy_coc.after_restore(backup, served)
            self.assertEqual((served.read_bytes(), backup.read_bytes()), before)

    def test_archive_refused_by_startup_and_read_only_in_shell(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "renamed.db"
            with closing(connect(path)) as conn, conn:
                runner._ensure_table(conn)
                conn.executescript("CREATE TABLE kept(x); INSERT INTO kept VALUES(1);"
                                   "INSERT INTO schema_migrations(version,name) VALUES(1,'001_core_schema.sql');")
            before = path.read_bytes()
            for script, args in [(apply_sql, []), (reports, ["list"])]:
                with patch.object(sys, "argv", ["script", "--db", str(path), *args]):
                    with self.assertRaisesRegex(SystemExit, "Wrong database"):
                        script.main()
            with closing(db_shell.open_database(path)) as conn:
                self.assertEqual(conn.execute("SELECT x FROM kept").fetchone()[0], 1)
                with self.assertRaisesRegex(sqlite3.OperationalError, "readonly"):
                    conn.execute("DELETE FROM kept")
            self.assertEqual(before, path.read_bytes())

    def test_old_first_migration_refuses_journal(self):
        with closing(connect(":memory:")) as db:
            migrate(db)
            original = replace(runner.GAME, first_migration="001_core_schema.sql")
            with patch.object(runner, "GAME", original), self.assertRaisesRegex(SystemExit, "found '001_coc.sql'"):
                runner.check_database(db)

    def test_other_database_refused_by_shell(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "book.db"
            with closing(connect(path)) as conn, conn:
                runner._ensure_table(conn)
                conn.executescript("CREATE TABLE other_table(x);"
                                   "INSERT INTO schema_migrations(version,name) VALUES(1,'001_other.sql');")
            with self.assertRaisesRegex(SystemExit, "Wrong database"):
                db_shell.open_database(path)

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

    def test_restoring_an_upgraded_backup_recognizes_the_original_opener(self):
        with tempfile.TemporaryDirectory() as folder:
            served, backup = Path(folder, "served"), Path(folder, "backup")
            with closing(connect(served)) as db:
                migrate(db, through=104)
                with db:
                    db.execute("INSERT INTO rolls(roll_id,user_id,luck_scope,subject_kind,subject_label,target,"
                               "dice_json,natural,natural_level,rules_json,visibility,effective,effective_level,"
                               "opposed_of) VALUES(7,'8','none','numeric','30',30,'{}',40,'FAIL','{}','public',"
                               "40,'FAIL',7)")
                with closing(connect(backup)) as other:
                    db.backup(other)
                    migrate(other)
                with db:
                    copy_coc.set_counter(db, "rolls", 20)
                    copy_coc.set_counter(db, "roll_events", 30)
            copy_coc.after_restore(served, backup)
            with closing(connect(backup)) as db:
                marks = copy_coc.counters(db)
                self.assertGreater(marks["tests"], 20)
                self.assertGreater(marks["payments"], 30)
                self.assertEqual(db.execute("SELECT first_test_id FROM contests").fetchone()[0], 7)

    def test_restore_does_not_reissue_a_deleted_number(self):
        with tempfile.TemporaryDirectory() as folder:
            abandoned, restored = Path(folder, "later.db"), Path(folder, "backup.db")
            with closing(connect(abandoned)) as db, db:
                migrate(db, through=11)
                with closing(sqlite3.connect(restored)) as backup:
                    db.backup(backup)
                migrate(db)
                served = raise_generation(db)
                lost = repo.insert(db, "7", {"name": "Ada"})
                repo.delete(db, lost, "7")
                number = campaigns.create(db, "Gone", "7")
                db.execute("DELETE FROM campaign_records WHERE campaign_id=?", (number,))
            copy_coc.after_restore(abandoned, restored)
            with self.assertRaisesRegex(ValueError, "already reserved"):
                copy_coc.after_restore(abandoned, restored)
            with closing(connect(restored)) as db:
                migrate(db)
                self.assertEqual(read_generation(db).lineage, served.lineage)
                self.assertEqual(read_generation(db).number, 2)
                self.assertGreater(repo.insert(db, "7", {"name": "Ada"}), lost)
                self.assertGreater(campaigns.create(db, "Next", "7"), number)
                # Neither installation has ever issued a question.
                self.assertEqual(db.execute("INSERT INTO question_records(kind,audience,snapshot) "
                                            "VALUES ('test','owner','{}')").lastrowid, 1)

    def test_fresh_database(self):
        with closing(connect(":memory:")) as conn:
            migrate(conn)
            self.assertTrue({"coc_sheets", "characters", "tests", "user_preferences"} <= _tables(conn))
            self.assertEqual(migrate(conn), [])

if __name__ == "__main__":
    unittest.main()
