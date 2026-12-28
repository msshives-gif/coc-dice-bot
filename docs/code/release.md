# Shipping a change to the live bot

For whoever ships a finished batch of work to the one live copy of the bot.

The live bot runs as a service on a server, from its own clone of this repository, against its
own database. It is never run from a working clone, and a second copy with the same token must
never be started (`AGENTS.md`, "One running copy"). Shipping is: check the change, push it, then
on the server back up, pull and restart.

## Before the push

1. **The review.** One review of the batch by two reviewers from two model families, asked what
   would go wrong at the table, then one fix run (`AGENTS.md`, "Pace and tests"). The suite and
   the replay below run once, after the fix run.
2. **The suite.** Run the whole suite once for the batch:
   `python -m pytest -q` from the project's virtual environment. It ends with its wall time
   against the budget (`BUDGET_SECONDS` in `tests/conftest.py`). Every test passes, and the run
   is under budget. GitHub runs the same suite on every push (`.github/workflows/tests.yml`), on
   Python 3.10, 3.12 and 3.13, so code that only works on 3.12 fails there.
3. **The replay.** Record the batch's code and the code it replaces with
   `python tools/replay/replay.py <source dir> <output file>`, then compare the two with
   `python tools/replay/diff.py a b` (what the table sees) and `python tools/replay/cmp_tables.py a b`
   (what the database holds). A refactoring leaves the recording identical. A behaviour change
   explains every difference. See [CONTRIBUTING.md](../../CONTRIBUTING.md), "The replay".
4. **A new migration, rehearsed on a copy.** For the switch from the original
   database follow the separate procedure below. For later changes to `data/sql/` or `engine/schema/` take a
   copy of the live database (step 6 below says how). Before migration 102 run
   `python scripts/check_campaigns.py <the copy>` on that copy. It reads only. Errors identify links
   or ownership rows that block startup. Warnings flag possible ordering differences and multiple
   active campaigns for one hero. Then run
   `python scripts/apply_sql.py --db <the copy>` on it with the new code. It must finish with
   `[DONE] Applied N migration(s).` and the new schema version. Then open the copy with
   `python scripts/db_shell.py --db <the copy>` (see `docs/ARCHITECTURE.md`, "Hand repairs") and look at what
   the migration changed. Rehearse it on a copy of the live data, not on a fresh database: old
   rows are where a migration fails. Compare the upgraded schema with a fresh installation. Engine versions run
   from 002 through 099. Game additions start at 100. Keep applied files unchanged (`AGENTS.md`, "Migrations").
5. **The push.** The fork is public. Push to `main` as `AGENTS.md`, "Pushing", says, and never
   rewrite a pushed commit.

## On the server

**Rolling back after migration 020.** Stop both writers before switching versions.
On each migrated database, run `SELECT count(*) FROM tests WHERE shown_id IS NOT NULL`.
Only a zero count permits running the older build. Once a roll has a stored reference,
older code can display the wrong number or open the wrong roll. Repair forward or
restore the pre-upgrade backup. Restoring discards play saved since that backup.

For the first move to the journal, **replace steps 6–9** with
[the switch procedure](#moving-from-the-original-database).

For Imperium Maledictum, back up its own database before upgrading. Its first
startup with migration 011 retires older controls once. Pressing one gets
“This button predates an update and no longer works. Use `/rolls` to review a roll, `/answer` to join a contest or `/sheet` to open your sheets.”
Imperium Maledictum has no restore tool and restoring its backup keeps the same generation,
so the bot still accepts buttons posted after that backup.

6. **Back up the database.** With the service still running, take SQLite's online backup (the
   `sqlite3` tool's `.backup` command, or Python's `sqlite3.Connection.backup`). A plain file copy
   is safe only with the service stopped. Keep the copy beside the date and the commit it was
   taken under.
7. **Pull.** In the service's clone: `git pull --ff-only`. If it refuses, the server's clone has
   changes of its own: stop and find out why. Do not force it.
8. **Install requirements** if `requirements.txt` changed:
   `pip install -r requirements.txt` in the service's environment.
9. **Restart the service.** The bot applies pending migrations at start-up, before any command
   can run (`engine/discord/bot.py::GameBot.setup_hook`).

## What the journal must show

Read the service's log from the restart on. In order:

- `[migrate] applied <file>` once for each new migration.
- `[catalogue] … occupations from …` for the standard and Pulp catalogues (or the line saying a
  catalogue is disabled, if that is the configuration).
- `Database ready at <path> (N migration(s) applied)` with the N you expect (0 when the batch
  has no migration).
- `Issue link on (<host>).` for `/report`, or `Issue link off.` with the reason.
- `Synced commands globally`. If it says `Discord REFUSED the command upload` instead, the bot
  is running with the commands of the last accepted upload: the new commands are not there.
  Fix the cause (often a description or a choice over Discord's limits;
  `tests/test_command_limits.py` checks the known ones) and ship again.
- `Logged in as <bot> (id=…)`. This comes after the start-up sweep of questions and pending
  sheet changes ([restart.md](restart.md)).
- No traceback.

Then try one command in a channel where it is harmless, for example `/rolls`.

## Moving from the original database

Rehearse first with an online backup at migration 195 and a disposable destination.
Never serve a rehearsal copy. Run the copier as the service user on the server's
own disk. It publishes by hard link so that it cannot overwrite an existing file.
If that file system cannot create hard links, use a local disk that can.
Compare three sheets, a campaign's History and its Console with the originals. Check
that each version refuses the other's database with [the schema check](../../data/sql/README.md).
For replay comparisons omit only the retired participation scores and skill mark from
old rows and use the same PDF templates on both sides.

1. Stop the service and disable automatic restarts until the verified file is in
   place. Record the release and the database path it was serving.
2. Take a final SQLite backup of that file using `.backup` or `sqlite3.Connection.backup`.
   Keep the original read-only. Pull the new release and install requirements as in steps 7–8.
3. For the first switch run `python scripts/copy_coc.py BACKUP data/coc_journal.sqlite3`
   with **that final backup** and an unused destination. For a second switch follow
   the additional rule below. The copier opens the backup read-only,
   builds the new database and checks every transferred table. In one transaction it closes
   open questions, marks pending sheet notices offline and advances the generation from
   `!00` to `!01` on the first switch. Equality checks cover the supplied snapshot.
   They cannot detect writes made after the backup. If the copier is killed, check
   beside the destination for its temporary folder containing `journal.db`.
   Once you have identified the copier's folder, delete it and its partial copy
   of private data.
4. The copier publishes the completed file at the destination. Verify the paths,
   counts and generation. Give the Keeper the closed-question lines privately,
   grouped by campaign if needed. Discord renders the channel references as names
   when pasted into the server. Keep the rest of the output private.
   Point the service at the verified file. The default is now `data/coc_journal.sqlite3`
   in the checkout. Clear or update any `COC_DB_PATH` pointing elsewhere. The service
   environment takes precedence over the file selected by `COC_ENV_FILE` (default `.env`).
   Point the scheduled backup job at the same new database and keep the final
   backups of the original database outside the job's rotation.
5. Start the service, restore its restart policy and check the log above, especially the path and zero pending migrations.
   Run the backup job once. On the resulting backup, check that
   `SELECT name FROM schema_migrations ORDER BY version LIMIT 1` returns `001_coc.sql`.
   Have players open new menus. Review unfinished choices with the Keeper. Membership
   requests survive and can be approved with `/keeper invite`.

If startup or `scripts/apply_sql.py` finds an original database in the target folder
or the checkout's data folder, it refuses a missing, empty or generation-zero
destination. Preserve both files if an early start created one. Check for play
before choosing which file to continue from. Never bypass this warning on the
live service. `COC_NEW_DATABASE` is for a deliberately independent new game only.
Set it to that game's exact absolute database path while an archive remains nearby.

### Returning to the original release

**Only before the journal has accepted play**, stop the service, prevent restarts
and preserve its last served journal. Restore the previous release with a push as
`AGENTS.md`, "Pushing", allows, the original path and write access. Restart only the old service.
Discard controls from the withdrawn release. The old code cannot check stamps.

After any play, keep the service stopped, back up the journal and repair forward
on that journal. The original database could issue the same roll, investigator
and report numbers for different records. If unsure whether play occurred,
treat the journal as having accepted play.

**Every second or subsequent switch** from the original release requires
`python scripts/copy_coc.py --served LAST_JOURNAL BACKUP NEW_PATH` at step 3.
Use the journal last served to this Discord application and a new final backup
of the original database. The copier advances the generation and reserves numbers
past that journal. Keep the service stopped if the last served file is unavailable.

## Restoring a journal backup

Stop the service, disable automatic restarts and preserve the journal being
abandoned. Never reopen a previous journal directly. To return to a compatible
journal backup, reserve the numbers used since that backup by running

```sh
python scripts/copy_coc.py --after-restore ABANDONED RESTORED
```

Use the last served journal as `ABANDONED` and a separate working copy of a backup
of that same installation as `RESTORED`. Leave the backup itself intact. Without the
last served file, keep the service stopped. The backup cannot tell you the latest
generation or the numbers issued since it was taken. The tool reserves those numbers
and raises the generation beyond both files in one transaction. Check the printed
paths, generations and counters. A refusal about swapped files or numbers already
reserved requires checking which file was served. Do not reverse the arguments
just to make the command succeed.

Point the service at the verified restored file, restart and restore the restart
policy. Tell the group to reopen menus and that play after the backup is lost.
If two restores were made from the same abandoned journal, once either is served,
never serve its sibling. They can have identical stamps. There is no separate
record outside the files to tell the tool which journal the application served last.
