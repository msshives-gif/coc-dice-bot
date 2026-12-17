# Review brief: lane Q, the test suite's speed (one reviewer, GPT)

You are reviewing a small change to the TEST INFRASTRUCTURE of a Python 3.12 Discord dice bot
(SQLite, discord.py, pytest running unittest-style tests). The working copy is the current
directory, at commit d6e1024 plus the uncommitted change in the diff file
<scratch>/lane-q.diff (four files: AGENTS.md, tests/helpers.py, tests/conftest.py,
tests/test_helpers_db.py). No production code changed.

## What changed and why
The suite took about 272 s for 971 tests. Measured causes: (1) every commit on a test database
file waits for the disk, and (2) most tests build a database from nothing (22 migrations and two
occupation catalogues). The change:
- tests/conftest.py replaces sqlite3.connect for the test process with a wrapper that runs
  PRAGMA synchronous = OFF on each new connection, and prints time by test file and a wall-time
  budget at the end of the run;
- tests/helpers.py fresh_db() returns a copy of one bootstrapped database (serialize once per
  pair of catalogue files, deserialize for memory, write bytes for a new file); a path that already
  holds a database is opened and bootstrapped for real;
- tests/test_helpers_db.py compares a copy with a database bootstrapped from nothing.
The dispatcher's runs: 977 passed, 9383 subtests in 83 s; before the change 971 passed, 9376
subtests in 272 s (the six new tests and seven subtests are the new file).

## The question
Can this change make a test pass that would have failed before, or hide a defect in the bot, or
make tests depend on each other? Find concrete cases, with the test or code path named. In
particular:
1. Any test in tests/ whose meaning depends on the disk wait, on a statement trace or authorizer
   that could now see the extra PRAGMA, on sqlite3.connect being the original function (identity
   checks, mocks, subclass factories, keyword arguments such as factory= or uri=), or on
   isolation_level/autocommit behaviour that the wrapper could alter.
2. Any test that calls fresh_db() after changing something bootstrap depends on, other than the
   two catalogue files (for example a patched migrations directory, patched catalogue functions,
   another environment variable, patched cocbot.config settings), and would now get a stale copy.
   Read cocbot/db/bootstrap.py, cocbot/db/migrate.py and cocbot/occupations/catalogue.py to
   list everything bootstrap reads, then compare with the template's key in tests/helpers.py.
3. Whether a copy differs from a real bootstrap in a way iterdump() does not show (page size,
   user_version, application_id, journal mode, encoding, auto_vacuum, sqlite_sequence, indexes or
   triggers that iterdump orders differently, the row factory, foreign keys setting, an open
   transaction). Run your own comparison if you can.
4. Whether a test can change the shared template (the bytes object, or the dict) and so affect a
   later test.
5. Whether tests/test_helpers_db.py takes any expected value from the code it checks, and whether
   each test would fail on the mistake it is there to catch. The dispatcher planted five mistakes
   (template loses a row; key ignores the settings; an existing file overwritten by a copy; the
   memory copy opened without the project's connection settings; the PRAGMA removed) and each made
   the file fail; say which further mistake would pass.
6. The conftest timing hooks: anything that can raise or mislead (xdist is not installed).

## Rules
- Read-only. Do not edit files in the working copy. You may write scratch scripts only if your
  sandbox allows a scratch location; otherwise reason from reading and say so.
- Never read, list or print any .env file. Do not start the bot (apps/discord_bot).
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- No single command or wait longer than 4 minutes 30 seconds. Run test files singly if you run
  any. Do not pace yourself by the clock; the scope above is the bound.
- Python: <repo>/.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider <file>

## Report
Findings ranked blocker / major / minor / note, each with file and line, the concrete sequence,
and what you ran. Then: what you did not cover, and every denial. Plain text.
