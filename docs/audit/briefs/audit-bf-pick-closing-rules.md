# Closing review B of lane Tk2: the rules, the record and the tests

## What you are reviewing

A Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset (Python 3.12, discord.py
2.7.1, SQLite, pytest running unittest-style tests). A round of work, "lane Tk" (for three talents
whose effect "the Keeper decides", the player names the talent before the roll, a Keeper or
assistant presses the effect on a public request, and the roller then rolls with it, rolls without
the talent, or cancels), was built, reviewed once by two reviewers, and repaired in a fix round,
"Tk2". This is the CLOSING review of the repaired code. You are a fresh reviewer: you did not
write either earlier review. Work ONLY in `<scratch>/rv14`:
- `src/`: a frozen copy of the code after the fix round (commit fa4a367; not a git repository);
- `papers/lane-brief.md`: what lane Tk was asked to build (K1-K6, invariants 1-11);
- `papers/review-a.md`, `papers/review-b.md`: the first reviews;
- `papers/fix-brief.md`: what the fix round was asked to do (Z1-Z8). Where it differs from the
  lane brief (a request is pinned to its campaign and investigator; the window is counted from
  posting), the fix brief rules;
- `papers/lane-tk2.diff`: the fix round's change; `papers/lane-tk-whole.diff`: the whole of lane
  Tk against the commit before it (e2236ea);
- `work-b/`: yours, for scripts, scratch copies and logs. Write nowhere else.
The fix builder's report is deliberately not given to you. Do not read the real repository or any
other folder under <home> (running the Python interpreter named below is fine).

## Rules

- Do not change anything under `src/` or `papers/`. To plant a mistake, copy `src` into your work
  folder first. Set PYTHONDONTWRITEBYTECODE=1 for your runs.
- Python: `<venv>/Scripts/python.exe`, with `src` (or your
  copy) as the working directory (tests: `-m pytest -q -p no:cacheprovider <file>`; the whole suite
  takes about 105 s). Scripts go in files, never through a heredoc or standard input.
- Never read, list or print any `.env` file. Never start the bot or connect to Discord: drive
  commands and views the way the tests do (fake interactions; see tests/test_lane_tk.py).
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- No single command or wait longer than 4 minutes 30 seconds (timeout 270000 ms or less).
- Do not check or estimate the time to pace yourself. The scope below is the bound.
- No rulebook text in your report.

## The verdict asked of you

This is a closing review after a fix round, so the bar is stated: the gate PASSES when (1) every
finding of the first reviews in your lens is closed when its own sequence is replayed, (2) nothing
that the first reviews found working is broken, and (3) no new BLOCKER or MAJOR is found. A BLOCKER
or MAJOR is something that gives a wrong roll, loses or duplicates a roll, lets the wrong person
act, rolls for the wrong investigator or campaign, shows a hidden result to the table, or stops
play. A newly imagined edge case that does none of those is a MINOR or a NOTE and does not fail
the gate; say so plainly and do not inflate it.

## Report (your final message, plain text)

Start with the line `AUDIT TK2-B`. Then `THE GATE: PASSED` or `THE GATE: FAILED`
with the reason in one line; a table of the first-round findings in your lens, each CLOSED / NOT
CLOSED / NOT COVERED with what you ran and what came out; new findings ranked BLOCKER / MAJOR /
MINOR / NOTE, each with file:line, the exact sequence, what you ran and what each person would see
("by reading" where you could not run it); what you did not cover; every denial. Do not propose
designs; say what is wrong.

## Your lens (run your own scripts in your work folder; quote what came out)

1. REPLAY REVIEW A: its Minors 2 and 3 and Notes 1, 2, 4, 5, by its own sequences; and plant again
   the two mistakes it showed surviving (a raw-string difficulty ignored by the declare list; the
   Keeper's pick accepted without checking it is among the possible effects): name the test that
   now fails.
2. NOTHING REOPENED, by your own table driven through the real command: the three two-effect parts
   x difficulty (regular, hard, extreme) x net dice (-5, 0, +4, +5) x who rolls (participant under
   the keeper rule; under the player rule; a Keeper's own hero in their campaign's channel;
   outside a campaign; a direct message) x hidden (false, true) x campaign visibility (public,
   private): rolls with which effect, refuses with which message, or starts a request. Compare
   with the lane brief's K3. No button after the roll for the three parts anywhere; one-effect
   parts and the Luck-paid declared part exactly as before the lane (reconstruct from
   `papers/lane-tk-whole.diff`).
3. THE ROLL MADE THROUGH A REQUEST equals the roll `/check declare:talent:part:effect` makes under
   the player rule, with fixed dice, for both effects at net -2, 0 and +4, public and private: the
   `rolls` row, the `roll_talents` rows, the message, the Keeper's history line for a private roll.
4. THE FIX ROUND'S CODE, each rule tried for a hole in the service and the view code:
   - the pin (`run_check` with its pin and picker arguments): every path into a roll from a
     request passes through it; what it compares; whether an ordinary `/check` (no request) is
     changed in any way by the new arguments; whether a refused pin leaves a transaction open or
     anything written (dump the database before and after);
   - the lock: where it is taken and released, on every exit including exceptions; whether a
     raised error inside it can leave a request permanently locked or permanently open;
   - the window: the clock used, what is compared, the boundary;
   - the idempotency: "Roll with it" pressed twice, "Roll without" twice, with then without, a
     press replayed after the request closed itself; the request id used and whether it can
     collide with or replay another roll.
5. THE DATA AND STRINGS CHANGED. `data/pulp/talents.json` changed three part texts: confirm only
   the texts changed (no key, id, mode, `on`, `apply` value), the data validator and every data
   test pass, and `docs/PULP.md` "Talents in play" still agrees row for row. The rules summary
   change (each language once): `/keeper rules`, `/campaign info` and the Keeper panel footer in
   English, Chinese and both, for a 7e and a Pulp campaign, against the text before the lane
   (from the diff) in English: nothing lost.
6. THE BOT-WIDE MENTIONS DEFAULT (`apps/discord_bot/main.py`): what it changes for every message
   the bot sends; search the code for any place that relies on a mention notifying someone, or
   that passes its own allowed-mentions value; say what you find.
7. THE TESTS. In tests/test_lane_tk.py: any expected value taken from the code under test; the
   overlap tests (do they really interleave two presses, or run them in sequence?); the clock
   test. Plant ten mistakes of your own in the fix round's code and report which survive.
8. tests/test_lane_r.py whole, and the whole suite on `src`: counts. Then `src/docs/PULP.md` (the
   talent sections and section 7) and `src/docs/CAMPAIGNS.md` (the rule's row) against what you
   ran: any statement the code contradicts.
