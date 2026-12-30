# Agent instructions

A public fork of `Asurazpr/coc-dice-bot` holding several tabletop games on one shared engine.
Where things live and the conventions for new code: `CONTRIBUTING.md`. Adding or extending a
game: `docs/adding-a-game.md`.

## What this codebase is for

- **One engine, one package per game.** `engine/` holds what every game shares (records, saving,
  restarts, the common screens) in generic tabletop words. Each game has its own separate package
  for its rules and content. Frequently, shared code or other items between games is an indication
  that the shared items may belong in the engine instead.
- **The direction is one universal bot:** games enabled per server, chosen per channel, each
  with its own database. Until it replaces them, every change keeps the separately launched bots
  working and their recordings unchanged.
- **Screens behave the same way in every game;** the conventions are in `docs/adding-a-game.md`,
  section 3 ("Controls").
- **An unacceptable defect class is** the bot silently not acting where a player or GM would expect
  it to.
- **Do not silently deviate from this vision.** If you see a better way forward, do raise it
  explicitly with whoever dispatched you or with the owner, and wait for the answer before building
  the deviation.

## Rules that are easy to break

- **No rulebook text** in code, data, tests, docs, strings or commit messages: names, numbers,
  page references and summaries in our own words only. The one exception: short lists of single
  words or phrases the game data needs as printed (an archetype's suggested traits).
- **Private files stay out.** A game's private content (`<key>-data/`, `private/`) and anything
  git ignores or excludes are never committed, and nothing from them reaches a public file, test,
  recording or report. Public tests use the invented fixtures.
- **Never bypass the commit hooks** (`--no-verify`, a changed `core.hooksPath`). If one refuses,
  fix the cause or report it.
- **Rules come from the book.** Confirm a rule in the book's text, with its page, before coding,
  documenting or briefing it; a summary or another agent's reading only says where to look.
  Readings and accepted limits are settled and recorded as `docs/adding-a-game.md`, section 4,
  says (`docs/PULP.md` for Call of Cthulhu). A newly imagined edge case joins the accepted limits
  unless it would stop play at the table.
- **Migrations.** A released migration never changes. A game's `001` file identifies it, its
  later files are 100 and up, and 002 through 099 belong to `engine/schema/`. Never reuse
  `001_core_schema.sql`, which identifies the old database. Before a migration runs on a live
  database, it is rehearsed on a copy and the database is backed up (`docs/code/release.md`).
- **One running copy.** The live bots run as services on the owner's server, never from a
  working clone: a second copy with a live token answers every command against its own database.
  Test offline, or on the test application through `scripts/run_test_bot.py --universal`
  (`--game <key>` only on an application that has never run the universal bot).
- **Pushing.** The fork is public. Commit to `main`; never rewrite a pushed commit. The owner's
  standing permission: reviewed work may be pushed to the fork, and the live bots restarted,
  without asking each time. A force push always asks. Restart the live bots only when a landing
  changes their behaviour. Deploying is back up, `git pull --ff-only`, restart
  (`docs/code/release.md`).

## Pace and tests

- **Process: normal**, in batches of three or four pieces of work, one review, one fix run.
  **Process: intense** only for a migration that rebuilds or rewrites stored data.
- Add repeating tests only where it pays: a committed test guards behaviour later work is likely to
  break, usually a defect that already happened. A test that restates what the bot produces should
  be deleted, not repaired, once the bot is shown not to be wrong.
- The replays and the whole suite run once per batch, after the fix run. A second review happens
  only when the first found something that blocks, and then only of the fix.
- Briefs, reviews and audit reports are working papers and stay out of the repository.

## Working in the code

- **Tests:** `python -m pytest -q` in the project's virtual environment. Run the files your
  change touches; run the whole suite once per batch, with `python tools/selfcheck.py`.
- **Budget:** a whole run stays within 150 seconds on the owner's machine (`BUDGET_SECONDS` in
  `tests/conftest.py`; the run prints its time). Over budget blocks adding tests: cut tests or
  share set-up first.
- **Landing check:** every game's reference recording replays on the new code with no difference
  the ledger does not declare: `python tools/proof/play.py . <reference tape> --game <key>`. The
  rest of a batch's checks: `docs/adding-a-game.md`, section 6.
- **Size:** at the 700-line cap `tests/test_layers.py` enforces, split the file by subject.
  Never squeeze lines or add a `LARGE` entry to make a change fit.
- New player-facing text goes in the game's own catalogue: `cocbot/catalogue.py` in English and
  Chinese, other games in English.
- When a change makes a command clearer, apply it everywhere it fits, in every game; do not keep
  an old look only because it is familiar.
- The fork no longer stays mergeable with upstream: put code where a reader would look for it.
