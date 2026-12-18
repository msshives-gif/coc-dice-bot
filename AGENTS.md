# Agent instructions

This is a fork of `Asurazpr/coc-dice-bot` that adds Pulp Cthulhu. What the Pulp support does and
which readings of the rules it takes: `docs/PULP.md`. Why the code is the way it is (briefs, reviews,
fix rounds): `docs/audit/`.

## Rules that are easy to break

- **No rulebook text.** Game data, docs, tests, strings and commit messages carry names, numbers,
  page references and summaries in our own words only. Never paste or paraphrase closely from a
  Chaosium book, and never commit extracted book text.
- **Migrations.** Upstream owns `data/sql/` numbers below 100; this fork's start at 100.
  `100_pulp.sql` has been applied to a live database: never edit it. New schema changes go in a new
  file, 101 and up.
- **`pulp_events` is append-only** and every Pulp action is idempotent by request id. Keep both.
- **Secrets.** `.env` holds the bot token. Do not read, print, copy or commit it.
- **One running copy.** The live bot runs as a service on the owner's server, not from a working
  clone. Never start a second copy with the same token: both would answer every command, each
  against its own database. Test with the suite, or with a separate test application and token.
- **Pushing.** The fork is public. Commit to `main`; push only when the owner approves that push;
  never rewrite pushed commits. Deploying is a push followed by `git pull --ff-only` and a service
  restart on the server.
- **Local working papers.** The owner's clone may hold a git-excluded `docs/pulp/` folder (plan and
  unscrubbed review papers with local paths). Never commit it; the public copy is `docs/audit/`.

## Pace and tests

The owner (2026-12-18) pointed this project at the charter he wrote for another of his projects:
"I'm worried that excessive testing and ritual is creeping back in, I want better efficiency", and
"Your instinct generally should be to cut these kind of records and tests. We're building a game
quickly, not writing like critical infrastructure". Here that means:

- **Kept:** one review by two reviewers from two model families for each batch of work; no rulebook
  text; the suite's time budget.
- **A feature gets a few tests:** the ordinary paths a player and a Keeper take, and one for each
  real defect found. No table of every combination, no test per refusal, no count that only
  restates the length of a list, no planted-mistake runs, no statement before editing, no separate
  review of a test-only change, unless a real defect in the last few rounds calls for it.
- **The instinct is to cut:** a test, count or record that restates what the bot produces and gets
  in the way is deleted, not repaired; the commit says what stopped being checked.
- **Batches:** three or four pieces of work, then one review, one fix run, one push and restart.

## Working in the code

- Tests: `python -m pytest -q` from the project's virtual environment. A builder runs the test
  files its change touched; the whole suite runs once per batch of work, before a push (some tests
  read the docs).
- Suite time: the run ends with its wall time against a budget (`BUDGET_SECONDS` in
  `tests/conftest.py`) and the slowest test files. Over budget means tests to cut or set-up to
  share. Tests get their database from `tests.helpers.fresh_db`, which copies one bootstrapped
  database.
- Every user-facing string lives in `cocbot/i18n.py` in English and Chinese.
- Do not keep an old look or behaviour only because it is familiar; when a change makes a command clearer or more
  useful, apply it everywhere it fits (the owner, 2026-12-18: "don't bias toward keeping things familiar").
- Keep changes to upstream's files small so upstream can still be merged; Pulp code lives in
  `cocbot/pulp/`, `cocbot/rulesets.py`, `cocbot/ui/pulp_text.py`, `apps/discord_bot/pulp_*.py` and
  `data/pulp/`. The remote for upstream is named `upstream`.
- A rule question is settled from the owner's copy of the book, then recorded in `docs/PULP.md`
  with its page number. Readings the book does not settle are marked there as ours.
- Accepted limits are listed in `docs/PULP.md` section 7. A newly imagined edge case goes on that
  list unless it would stop play at the table.
