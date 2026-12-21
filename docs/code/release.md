# Shipping a change to the live bot

For whoever ships a finished batch of work to the one live copy of the bot.

The live bot runs as a service on a server, from its own clone of this repository, against its
own database. It is never run from a working clone, and a second copy with the same token must
never be started (`AGENTS.md`, "One running copy"). Shipping is: check the change, push it, then
on the server back up, pull and restart.

## Before the push

1. **The suite.** Run the whole suite once for the batch:
   `python -m pytest -q` from the project's virtual environment. It ends with its wall time
   against the budget (`BUDGET_SECONDS` in `tests/conftest.py`). Every test passes, and the run
   is under budget. GitHub runs the same suite on every push (`.github/workflows/tests.yml`), on
   Python 3.10, 3.12 and 3.13, so code that only works on 3.12 fails there.
2. **The replay.** Record the batch's code and the code it replaces with
   `python tools/replay/replay.py <source dir> <output file>`, then compare the two with
   `python tools/replay/diff.py a b` (what the table sees) and `python tools/replay/cmp_tables.py a b`
   (what the database holds). A refactoring leaves the recording identical. A behaviour change
   explains every difference. See [CONTRIBUTING.md](../../CONTRIBUTING.md), "The replay".
3. **A new migration, rehearsed on a copy.** If the batch adds a file to `data/sql/`, take a
   copy of the live database (step 6 below says how), and run
   `python scripts/apply_sql.py --db <the copy>` on it with the new code. It must finish with
   `[DONE] Applied N migration(s).` and the new schema version. Then open the copy with
   `python scripts/db_shell.py` (see `docs/ARCHITECTURE.md`, "Hand repairs") and look at what
   the migration changed. Rehearse it on a copy of the live data, not on a fresh database: old
   rows are where a migration fails. New migrations are numbered 101 and up, and an applied
   one is never edited (`AGENTS.md`, "Migrations").
4. **The review.** One review of the batch by two reviewers from two model families, asked what
   would go wrong at the table, then one fix run (`AGENTS.md`, "Pace and tests"). After the fix
   run, run the test files it touched, or the whole suite again if it touched shared code.
5. **The push.** The fork is public: push to `main` only when the owner approves that push, and
   never rewrite a pushed commit (`AGENTS.md`, "Pushing").

## On the server

6. **Back up the database.** With the service still running, take SQLite's online backup (the
   `sqlite3` tool's `.backup` command, or Python's `sqlite3.Connection.backup`). A plain file copy
   is safe only with the service stopped. Keep the copy beside the date and the commit it was
   taken under.
7. **Pull.** In the service's clone: `git pull --ff-only`. If it refuses, the server's clone has
   changes of its own: stop and find out why. Do not force it.
8. **Install requirements** if `requirements.txt` changed:
   `pip install -r requirements.txt` in the service's environment.
9. **Restart the service.** The bot applies pending migrations at start-up, before any command
   can run (`apps/discord_bot/main.py::CocBot.setup_hook`).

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

## Rollback

Migration 195 changes stored History rows. To roll it back, restore the pre-restart backup from step 6.

- **Code only.** Make a commit that reverts the change, push it (with approval), pull on the
  server and restart. Do not reset the server's clone to an older commit: the next
  `git pull --ff-only` would then have to carry it forward again, and the clone no longer says
  which code is running.
- **A migration ran.** Old code does not undo a migration. It starts on the newer schema without
  complaint, because the runner only applies versions it has not recorded. That is safe when the
  migration only added things. If it changed or moved data, or added triggers that call functions
  the old code does not register, restore the backup from step 6, and accept that everything
  written since the backup is lost. Say so to the table.
