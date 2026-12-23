# Call of Cthulhu migrations

`001_coc.sql` creates the game tables and seeds the skill catalogue. Its filename identifies
this database. The old filename `001_core_schema.sql` is permanently reserved for the archive.
Use [the release procedure](../../docs/code/release.md) to move an existing game.

Keep released files unchanged. Add `NNN_description.sql` or `NNN_description.py` here starting
at 100. The engine owns 002 through 099 in `engine/schema/`, including preferences and the
journal. Startup and `python scripts/apply_sql.py` apply missing versions in number order
across both folders except for pairs in `Schema.apply_with`. CoC defers 013 until 102, 014 until 103 and 015 until 104.
A fresh install and an upgrade from 011 run 012 and 100 together, then Python migration
101 alone, then 013, 102, 014, 103, 015 and 104 together. Files in subdirectories do not run.

For a single migration, start a transaction and leave it open for the runner to record the
version and commit. Consecutive pending SQL files starting with the exact first line
`-- atomic batch` instead contain statements only. The runner runs them together under
one write lock with foreign keys suspended and records the versions before committing.
Only new foreign key violations fail the batch. A migration that renames a table must
translate existing violations in `temp.migration_orphans` to their new child and parent
names, as in migration 100. A failure rolls back the entire group. Use this for paired changes
like engine 012 and game 100.
For a table rebuild in `upgrade(conn)`, disable foreign keys before starting and raise on
any result from `PRAGMA foreign_key_check` before returning. Compare a fresh installation
with an upgraded copy. New engine migrations can precede an older game migration on a
fresh installation and follow it on an existing one.

To verify the original consolidation, use `python tools/coc_schema.py OLD` in the release
that introduced this file. OLD is a trusted checkout at migration 195 (commit `fd6811b`).
The tool can also reproduce the initial SQL with `--generate OUTPUT`. Never regenerate a
released migration in place.
