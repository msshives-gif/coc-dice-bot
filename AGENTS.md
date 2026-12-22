# Agent instructions

This is a fork of `Asurazpr/coc-dice-bot` that adds Pulp Cthulhu. What the Pulp support does and
which readings of the rules it takes: `docs/PULP.md`. Why the code is the way it is (briefs, reviews,
fix rounds): `docs/audit/`.

## Rules that are easy to break

- **No rulebook text.** Game data, docs, tests, strings and commit messages carry names, numbers,
  page references and summaries in our own words only. Never paste or paraphrase closely from a
  Chaosium book, and never commit extracted book text. One narrow exception, decided by the owner: a
  short list of single words or short phrases that the game data needs as printed (an archetype's
  suggested traits) may be copied. Prose and rules text may not.
- **Rules come from the book.** Before a rule is coded, documented or put in a brief, confirm it in
  the rulebook text itself and cite the page. An earlier summary, survey, note or another agent's
  reading is a pointer to where to look, never the source.
- **Migrations.** Keep `data/sql/001_coc.sql` and every released migration unchanged. The first
  filename identifies the game. Reserve 002 through 099 for `engine/schema/` and use 100 and up
  for new game migrations. Never reuse `001_core_schema.sql`, which identifies the old database.
- **`pulp_events` is append-only** and every Pulp action is idempotent by request id. Keep both.
- **Secrets.** `.env` holds the bot token. Do not read, print, copy or commit it.
- **One running copy.** The live bot runs as a service on the owner's server, not from a working
  clone. Never start a second copy with the same token: both would answer every command, each
  against its own database. Test with the suite, or with a separate test application and token.
  Start the test instance only through `scripts/run_test_bot.py`.
- **Pushing.** The fork is public. Commit to `main`; push only when the owner approves that push;
  never rewrite pushed commits. Deploying is a push followed by `git pull --ff-only` and a service
  restart on the server.
- **Local working papers.** The owner's clone may hold a git-excluded `docs/pulp/` folder (plan and
  unscrubbed review papers with local paths). Never commit it; the public copy is `docs/audit/`.

## Pace and tests

This is a hobby game bot built quickly, not critical infrastructure, so process is kept light:

- **Batches:** three or four pieces of work, then one review by two reviewers from two model
  families (asked what would go wrong at the table), one fix run, one push and restart.
- **Verify, and test only where it pays:** every change is run and seen to work before it lands.
  A committed test is written when it guards behaviour that later work is likely to break, or
  replaces a check that would otherwise be repeated by hand; a defect that already happened is
  the usual case. No table of every combination, no test per refusal, no count that restates the
  length of a list, no planted-mistake runs, no statement before editing, no separate review of a
  test-only change.
- **The instinct is to cut:** a test, count or record that restates what the bot produces is
  deleted, not repaired, once it is clear the bot itself is not wrong; the commit says what
  stopped being checked.
- **Always kept:** no rulebook text; the suite's time budget.

## Working in the code

- Read `CONTRIBUTING.md` first: where each moment of play lives, the pages for changing the code
  (`docs/code/`), and the conventions for new code (names, text keys, imports, layers).
- Tests: `python -m pytest -q` from the project's virtual environment. A builder runs the test
  files its change touched; the whole suite runs once per batch of work, before a push.
  `tests/test_docs.py` checks the docs' links, paths and `file.py::name` references, so moving or
  renaming code, or editing a doc, needs it too.
- Suite time: the run ends with its wall time against a budget (`BUDGET_SECONDS` in
  `tests/conftest.py`) and the slowest test files. Over budget means tests to cut or set-up to
  share. Tests get their database from `tests.helpers.fresh_db`, which copies one bootstrapped
  database.
- Put new user-facing text in `cocbot/catalogue.py` in English and Chinese. For existing command text,
  list and editor controls, English check labels, game data and error fallbacks, see `docs/code/text-keys.md`.
- Do not keep an old look or behaviour only because it is familiar: when a change makes a command
  clearer or more useful, apply it everywhere it fits.
- This fork no longer tries to stay mergeable with upstream: put code where a reader would look
  for it (`CONTRIBUTING.md`), not where it keeps upstream's files small. The remote for upstream
  is named `upstream`; a fix from there is taken by hand, one change at a time.
- A rule question is settled from the owner's copy of the book, then recorded in `docs/PULP.md`
  with its page number. Readings the book does not settle are marked there as ours.
- Accepted limits are listed in `docs/PULP.md` section 7. A newly imagined edge case goes on that
  list unless it would stop play at the table.
