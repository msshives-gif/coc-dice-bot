# Review A of lane Tk: the rules, the record and the tests (independent reconstruction)

## What you are reviewing

A Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset (Python 3.12, discord.py,
SQLite, pytest running unittest-style tests). One round of work, "lane Tk", was just built by
another agent and has NOT been reviewed. Work ONLY in `<scratch>/rv13`:
- `src/`: a frozen copy of the code after the work (commit 5c21b9b; not a git repository);
- `papers/lane-tk.diff`: the change against the commit before it (e2236ea), 16 files;
- `papers/lane-brief.md`: the brief the builder was given (items K1-K6, invariants 1-11). It names
  a "map" file: you do not have it and do not need it;
- `work-a/`: yours, for scripts, scratch copies and logs. Write nowhere else.
The builder's report is deliberately not given to you. Do not read the real repository or any other
folder under <home> (running the Python interpreter named below is fine).

What the work is meant to do, in short: three Pulp talents (Scary, Shadow, Handy) give one of two
effects "as the Keeper decides". They no longer get a button after the roll. In a campaign's
channel a participant names the talent in `/check ... declare:` and the bot posts a public request;
a Keeper or assistant presses the effect; the roller then rolls with it, rolls without the talent,
or cancels; nothing is written before the roll. A campaign rule (`talent_pick`: keeper by default,
or player) can hand the pick to players. Outside a campaign, under the player rule, or on the
roller's own hidden roll, the player names the effect. Where only one effect is possible, nobody is
asked. Talent parts with ONE effect, and parts paid with Luck, must behave exactly as before.

The builder stated that NO test reaches these; treat them as priority targets:
- a `/check` in a direct message (no server channel);
- the autocomplete's reading of the other options when Discord passes a raw value and not a choice
  object;
- a skill whose label is a named specialization shown in the request text in bilingual mode;
- "Roll without the talent" pressed twice (it has no request id to replay; only an in-memory flag);
- what a real Discord client does (cannot be covered here; say what the code assumes).

## Rules

- Do not change anything under `src/` or `papers/`. To plant a mistake, copy `src` into your work
  folder first. Set PYTHONDONTWRITEBYTECODE=1 for your runs.
- Python: `<venv>/Scripts/python.exe`, with `src` (or your
  copy) as the working directory (tests: `-m pytest -q -p no:cacheprovider <file>`; the whole suite
  takes about 100 s). Scripts go in files, never through a heredoc or standard input.
- Never read, list or print any `.env` file. Never start the bot (apps/discord_bot/main.py as a
  program) or connect to Discord: drive commands and views the way the tests do (fake
  interactions; see tests/test_lane_tk.py and tests/test_pulp_roll_talents.py for the pattern).
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- No single command or wait longer than 4 minutes 30 seconds (timeout 270000 ms or less).
- Do not check or estimate the time to pace yourself. The scope below is the bound: each item
  examined whole, or listed as not covered with the reason.
- No rulebook text in your report.

## Report (your final message, plain text)

Start with the line `AUDIT TK-A`. Then: a one-line verdict; findings ranked
BLOCKER / MAJOR / MINOR / NOTE, each with file:line, the exact sequence that shows it, what you ran
and what came out, and what the player or Keeper would see ("by reading" where you could not run
it); then what you ran overall, what you did not cover, and every denial. Rank honestly: a BLOCKER
or MAJOR is something that gives a wrong roll, loses or duplicates a roll, lets the wrong person
act, shows a hidden result to the table, or stops play. Do not propose designs; say what is wrong.

## Your lens

Reconstruct the mechanism from the source yourself; do not take the brief's word for where things
happen.
1. WHO SETTLES. From the source, write your own table of: part (the three two-effect parts, and
   for contrast three one-effect parts and one Luck-paid part) x difficulty x net dice (-5, 0, +4,
   +5) x who rolls (participant under the keeper rule, under the player rule, a Keeper or assistant
   rolling in their own campaign's channel, someone outside any campaign, a direct message) x
   hidden (false, true) x campaign visibility (public, private): what `/check` does (rolls with
   which effect, refuses with which message, or starts a request). Run it and compare with the
   brief's K3. Any cell where a roll is made with an effect nobody chose, or a request starts where
   no Keeper can answer it, is the finding of most interest.
2. NO BUTTON, NO BACK DOOR. For the three parts: no button on any roll message (declared or not,
   public or private, after a Luck spend, on a replaced roll), and every service entry that could
   apply the effect after the roll refuses and writes nothing. For every OTHER part in the data,
   the button and its effect are as at e2236ea: reconstruct the before-behaviour from the diff and
   compare across all difficulties and net dice.
3. THE ROLL IS RIGHT. For each of the two effects on a Hard roll with fixed dice: the roll made
   through the request equals the roll `/check declare:talent:part:effect` makes under the player
   rule (dice, difficulty, level, the talent row, the improvement-check rule, the Keeper's history
   line for a private roll). Automatic parts and penalty dice in the same roll. A Luck-paid declared
   part in the same command must not be affected.
4. ONE ROLL, NOTHING BEFORE IT. A request writes nothing (compare a dump of the database before
   and after). Rolling with it twice, rolling without it twice, rolling with it then without it,
   two requests open at once by the same roller, the same request pressed by two views after a
   redraw: count the rows in `rolls` and `roll_talents`. The request id used: can it collide with,
   or replay, another roll (the same player's next `/check`, another player's)?
5. FRESH AT THE PRESS. Between the request and the press: the hero loses the talent; the hero
   leaves the campaign; the campaign's rule changes to player; its visibility changes; its ruleset
   changes; the skill's value changes; the campaign is archived; the picking Keeper is demoted.
   Each: what is rolled or refused, and nothing half-written.
6. THE RULE'S STORAGE. `talent_pick`: a rules row from before the field reads keeper; player
   stores and reads; wrong values and types are refused; the default profile serialises exactly as
   before (compare with the pinned strings in tests/test_pulp_fixes.py); the roll's own snapshot of
   the rules; who may change it.
7. THE OUT-OF-DATE-SCREENS TESTS. tests/test_lane_r.py whole; its authored lists against every
   function the diff touches or adds that writes an investigator's rows (the scan finds writers by
   the names of the functions they call: check whether a new caller should be listed).
8. THE TESTS. tests/test_lane_tk.py and every existing test the diff edited: any expected value
   taken from the code under test; for each edit of an existing test, whether it weakens what that
   test pinned for parts OTHER than the three. Plant at least ten mistakes of your own in a copy
   and report which survive.
9. The whole suite on `src`: counts.
