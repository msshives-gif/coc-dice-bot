# Closing review B of lane Ha2: the rules, the storage and the tests

## What you are reviewing

A Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset (Python 3.12, discord.py,
SQLite, pytest running unittest-style tests). A round of work, "lane Ha" (a campaign choice at
character creation and a cap on starting skill values), was built, reviewed once by two reviewers,
and then repaired in a fix round, "Ha2". This is the CLOSING review of the repaired code. You are a
fresh reviewer: you did not write either earlier review. Work ONLY in `<scratch>/rv11`:
- `src/`: a frozen copy of the code after the fix round (commit 2b65852; not a git repository);
- `papers/lane-brief.md`: what lane Ha was asked to build (H1-H8, invariants 1-10);
- `papers/review-a.md`, `papers/review-b.md`: the first reviews (review B's findings were made by
  reading, its sandbox could not run the screens);
- `papers/fix-brief.md`: what the fix round was asked to do (items Z1-Z8);
- `papers/lane-ha2.diff`: the fix round's change; `papers/lane-ha-whole.diff`: the whole of lane Ha
  against the commit before it (a44feb6);
- `work-b/`: yours, for scripts, scratch copies and logs. Write nowhere else.
The fix builder's own report is deliberately not given to you. Do not read the real repository or
any other folder under <home> (running the Python interpreter named below is fine).

## Rules

- Do not change anything under `src/` or `papers/`. To plant a mistake, copy `src` into your work
  folder first.
- Run Python with `<venv>/Scripts/python.exe`, with `src` (or
  your copy) as the working directory (tests: `-m pytest -q -p no:cacheprovider <file>`; the whole
  suite takes about 90 s). Scripts go in files, never through a heredoc or standard input.
- Never read, list or print any `.env` file. Never start the bot (apps/discord_bot/main.py) or
  connect to Discord: drive commands and screens the way the tests do (fake interactions; see
  tests/test_lane_ha.py DiscordTests and tests/test_lane_r.py ScreenTests for the pattern).
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- No single command or wait longer than 4 minutes 30 seconds (timeout 270000 ms or less); anything
  longer runs in the background with a log, polled, and is reported.
- Do not check or estimate the time to pace yourself. The scope below is the bound: each item
  examined whole, or listed as not covered with the reason.
- No rulebook text in your report.

## The verdict asked of you

This is a closing review after a fix round, so the bar is stated: the gate PASSES when (1) every
finding of the first reviews in your lens is closed when its own sequence is replayed, (2) nothing
that worked before the fix round is broken, and (3) no new BLOCKER or MAJOR is found. A newly
imagined edge case that would not stop play at the table is a MINOR or a NOTE and does not fail the
gate; say so plainly and do not inflate it.

## Report (your final message, plain text)

Start with the line `AUDIT HA2-B`. Then: `THE GATE: PASSED` or `THE GATE:
FAILED` with the reason in one line; a table of the first-round findings in your lens, each CLOSED
/ NOT CLOSED / NOT COVERED with what you ran and what came out; new findings ranked BLOCKER / MAJOR
/ MINOR / NOTE, each with file:line, the exact sequence, what you ran and what the player or Keeper
would see ("by reading" where you could not run it); then what you did not cover, and every denial.
Do not propose designs; say what is wrong.

## Your lens (run your own scripts in your work folder; quote what came out)

1. REPLAY REVIEW A. Its Major 1: plant each of its nine surviving mistakes again in a copy and show
   whether a test now fails (name the test). Its Minor 2 and Notes 5, 6, 7, 8: the sequence, on
   `src`.
2. NOTHING REOPENED. The cap at the doors: for 7e and Pulp, cap 80: base 20 + 60 accepted, + 61
   refused at entry and an error at Review; a base of 85 with no points accepted; with one point
   refused; Credit Rating 90 accepted; archetype points count; a specialization the same; cap 0 and
   no campaign as before at 99 / 200; lowering accepted, raising refused, through the batch forms,
   `/character allocate`, the single-skill edit and the archetype form. Converting a hand-entered
   value over the cap (the fix removed a branch in `allocation_error`: show by running that nothing
   reachable changed). The Keeper's change of cap or talent number read live, the investigator's
   revision untouched.
3. THE NEW RULES OF THE FIX ROUND, each tried for a hole:
   - Z1 "a set that adds nothing is always accepted": through the service, can it be used to hold
     more talents than the number in force after a removal, to change one talent for another, to
     drop a talent the archetype requires and still Finish, or to write for a finished hero or
     another player's? Does it still raise the investigator's revision and refuse a stale one?
   - Z2 the one bounded list: read `over_cap_list` and `fit_over_cap_list` and try the edges (0, 1,
     8, 9 skills; a hard length too small for one name; names with Chinese text; both languages
     together). Is any message about skills over a cap still built elsewhere without them?
   - Z3 a finished hero's talent number; Z6 the typed campaign name (two campaigns whose names
     differ only by case; a name that is also a number; leading "#"), the campaign closed before
     the form returns (does the draft exist, with no campaign, and is the revision rule kept).
   - The Campaign button's rule (`campaign_control_shown`): it reads the database when a screen is
     built. Does it open a transaction, hold a lock, or fail when the campaign row is gone?
4. STORAGE. Migration 107 on a database built from files 001-106 with rows in it, twice; a real
   delete of a campaign row with foreign keys on; `CampaignRules`: an old row reads 80, 0 is off,
   the default profile serialises exactly as before (compare with the pinned string in
   tests/test_pulp_fixes.py), what roll snapshots carry.
5. THE OUT-OF-DATE-SCREENS RULE. tests/test_lane_r.py passes whole; its authored lists match what
   the code now does for every function the two diffs touch that writes an investigator's rows.
6. THE TESTS. In tests/test_lane_ha.py: any expected value taken from the code under test (look
   hard at the helper `listed()` and at anything that renders a message and compares it with a
   render of the same message). Plant eight mistakes of your own choosing in the fix round's code
   (not review A's nine) and report which survive.
7. The whole suite on `src`: counts. Then the files `src/docs/PULP.md` (section on making a
   character for a campaign, and section 7) and `src/docs/CAMPAIGNS.md` against what you ran: any
   statement the code contradicts.
