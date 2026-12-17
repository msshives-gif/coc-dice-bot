Verdict: one major finding, three minor findings, no blocker. I found no existing bot test that demonstrably passes incorrectly because of the optimization. I did reproduce a test-order dependency and several mistakes the new verification tests accept.

MAJOR

1. The restart test depends on another test having run first.

tests/test_helpers_db.py:92–99
tests/helpers.py:35–40, 65–66

With an empty template cache, the first fresh_db(path) builds the template. That calls bootstrap inside the spy, so the assertion at line 96 fails with “1 != 0”. With a warm cache, it passes.

I reproduced both outcomes using the actual test method with file operations simulated in memory. Normal alphabetical execution conceals this because test_a_copy_equals_a_database_bootstrapped_from_nothing runs first.

Warm the template before installing the spy. Also register first for cleanup before the assertion, so a failure cannot leave its connection open.

MINOR

2. The restart test does not establish that existing data survives.

tests/test_helpers_db.py:92–100

I simulated a helper that replaces an existing database with the template and then calls bootstrap on the replacement. All six new tests passed. The spy observes the expected call count, and the replacement has the correct row factory.

Insert and commit a distinctive row before closing first, then require it after reopening. Existing application tests provide independent protection, including tests/test_service.py:231–244 and tests/test_rolls.py:388–420.

3. The connection and cache checks have demonstrated blind spots.

tests/test_helpers_db.py:23–28, 51–79, 102–110, 115–124
tests/helpers.py:55–59

Each of these independent mutations passed all six tests in my simulated-file harness:

- Set user_version to 42 in the template.
- Replace every migration timestamp with 1900-01-01.
- Return copies with isolation_level=None.
- Ignore the standard catalogue path when constructing the cache key.

The last mutation survives because only the Pulp setting is varied. Ignoring the Pulp setting failed as expected.

There is also a real discrepancy today. On this interpreter, deserialize resets synchronous from 0 to 2. The disk-wait test checks three file connections and no memory connection. This has no disk-flush cost for an in-memory database, but the stated invariant is broader than the implementation.

4. Timing and connection replacement persist across embedded pytest runs.

tests/conftest.py:19–39, 42–49

I ran pytest.main twice in one interpreter. The second run retained the original start time, accumulated the earlier file durations, and left sqlite3.connect patched after pytest returned.

Ordinary separate command-line runs avoid this problem. The summary also labels partial runs as suite runs and rounds 150.25 seconds to “150s, OVER the budget of 150s”, which I reproduced.

NOTES

5. Existing SQLite callers appear compatible.

tests/conftest.py:22–28
tests/test_lane_r.py:395–423
tests/test_rolls.py:388–420

I examined all 48 Python files under tests, including nine direct sqlite3.connect calls and 74 fresh_db call sites across 23 files.

The lane R recorder installs its authorizer after the wrapped connect returns. It cannot see the additional PRAGMA. I found no trace callbacks, identity assertions, custom factories, URI arguments, or explicit transaction-mode arguments affected by this change.

The four-worker Luck test synchronizes with a barrier and checks committed outcomes. Its production operation uses BEGIN IMMEDIATE at cocbot/rolls/service.py:340. Faster commits can change scheduling, but I found no dependency on a disk wait.

I independently confirmed that autocommit=False raises OperationalError in the wrapper because SQLite already has a transaction open. No current caller supplies it.

6. Bootstrap inputs and template isolation.

cocbot/db/bootstrap.py:18–48
cocbot/db/migrate.py:33–56, 77–115
cocbot/occupations/catalogue.py:37–73, 150–161, 185–237
tests/helpers.py:10–43

Bootstrap reads the migration directory, migration names and contents, Python migration implementations, existing schema and rows, the two catalogue environment variables, resolved catalogue files and their JSON, validation and retirement rules, and SQLite-generated timestamps. Python migration 007 also calls legacy_import. Migration 015 examines the existing rolls schema.

The key covers the two configured paths, existence, size and modification time. It does not cover migration changes, patched implementations, or same-size catalogue changes with preserved timestamps.

I found no existing test that changes those unkeyed inputs before requesting a copy. Migration tests use explicit directories and real migrations. Catalogue configuration tests in tests/test_pulp_creation.py:83–139 and tests/test_occupations.py:483–496 invoke real bootstrap. COC_DEFAULT_RULESET does not determine bootstrap contents.

I confirmed that a warmed template bypasses a subsequently patched sync_all that makes real bootstrap raise. This is a future testing hazard.

The template is immutable bytes. Deleting every occupation from one copy left both another copy and a later copy at 181 rows. The dictionary is mutable, but no current test writes to it directly.

7. Independent database comparison.

tests/helpers.py:35–67
tests/test_helpers_db.py:51–67

Python 3.12.15, SQLite 3.53.1. Real memory bootstrap versus memory copy:

- Identical 853 normalized dump statements.
- Identical schema including rowids, 26 tables, 40 indexes and 17 triggers.
- Identical sqlite_sequence values, skill_defs 91 and occupations 181.
- Identical 4096-byte pages, 127 pages, schema_version 80, user_version 0, application_id 0, UTF-8, auto_vacuum 0 and memory journal mode.
- Identical row factories, foreign keys enabled, no open transaction, successful integrity and rollback checks.
- Different synchronous values, 0 versus 2.
- Different total_changes, 887 versus 0, and last_insert_rowid(), 181 versus 0.

The only test reading total_changes compares a before/after delta at tests/test_pulp_discord_integration.py:775–777. I found no dependence on the initial counters.

All four catalogue combinations matched independent real bootstraps, with occupation counts of 181, 113, 68 and 0.

The primary dump authority is independently bootstrapped. The isolation test legitimately uses another copy as a before-state, although the switched-setting count and cache-size assertions alone cannot establish correctness.

8. Timing hooks under the installed pytest.

tests/conftest.py:38–49

I confirmed pytest 9.2.0 reports zero duration for unittest subtests. The hook therefore does not double-count those subtests. I found no exception path in ordinary serial execution.

WHAT I RAN AND DID NOT COVER

Verified HEAD d6e1024 and all four changed file hashes against the supplied diff. Ran individual pytest files with cache and bytecode writes disabled and dotenv loading suppressed.

- test_pulp_actions.py — 25 passed, 2 subtests passed.
- test_pulp_creation.py — 22 passed, 8 subtests passed.
- Six helper tests — passed in an in-memory simulation of file operations, followed by the mutation checks above.

I did not run the complete suite, reproduce the dispatcher’s wall-time measurements, or independently compare physical disk databases. The simulated-file results do not establish physical file or locking behavior.

DENIALS

Git reported permission denied reading the global Git ignore file. The initial virtual-file probe encountered Windows access denial when the project connection helper attempted to create its simulated directories. I left filesystem access alone and completed the independent in-memory checks with directory creation simulated too.

No working-copy edits. No environment file accessed. No bot started.
