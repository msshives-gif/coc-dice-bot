# Closing review A of lane Tk2: the request as several people, by running it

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
- `work-a/`: yours, for scripts, scratch copies and logs. Write nowhere else.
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

Start with the line `AUDIT TK2-A`. Then `THE GATE: PASSED` or `THE GATE: FAILED`
with the reason in one line; a table of the first-round findings in your lens, each CLOSED / NOT
CLOSED / NOT COVERED with what you ran and what came out; new findings ranked BLOCKER / MAJOR /
MINOR / NOTE, each with file:line, the exact sequence, what you ran and what each person would see
("by reading" where you could not run it); what you did not cover; every denial. Do not propose
designs; say what is wrong.

## Your lens (fake interactions for a player, a second player, the Keeper, an assistant, a Keeper
of another campaign; quote text exactly as shown)

1. REPLAY REVIEW B, each finding by its own sequence on `src`: Major 1 (the channel unlinked, and
   relinked to another campaign, with a request open; also its "private escape"), Major 2 (the
   roller leaves and rejoins with another hero holding the talent, both roll buttons), Major 3
   (a change of pick overlapping the roller's press, in both orders, with a response made to
   wait), Minors 1-3 and 5-6, Notes 2-3. For each: what is rolled or refused, what each person
   sees, and that nothing is written when nothing is rolled.
2. REPLAY REVIEW A's Minor 1 (the picking assistant demoted before the roll) and Note 3 (the dice
   asked for shown in the request).
3. THE PIN, tried for a hole. A request rolls only for the campaign and investigator it was made
   for. Try to make it roll for anything else, or to leave it stuck open: the roller's active
   investigator switched to another of their heroes in the same campaign; the hero archived; the
   campaign archived then nothing else; the channel relinked to a second campaign in which the
   same hero also plays; the roller removed by the Keeper; the rule switched to player, the
   visibility switched, the ruleset switched; the picker removed from the campaign entirely; the
   primary Keeper as picker. After a request closes itself, every button refuses and no message
   edit lands.
4. ONE PRESS AT A TIME. Overlap every pair of presses you can (pick/pick, pick/roll, roll/roll,
   roll/cancel, cancel/pick, a bystander's refused press with a roll) with a response made to
   wait: one roll at most, the roll's effect is what the roller's own button carried, the final
   message is the result or a closing line. Two different requests by the same roller overlapping
   do not block or corrupt each other.
5. THE WINDOW. With the clock the code reads under your control: presses by everyone at minutes
   0, 28, 29:59, 30 and 31; that a refused press does not extend it; what each person is told.
6. NAMES CANNOT PING. The fix sets one default for the whole bot. Show what discord.py puts in
   the outgoing payload (allowed mentions) for: the request, the pick line, the closing lines, a
   public Pulp post that carries a hero's name, a talent-change announcement, and one message
   that carries a mention on purpose (an invite or a Keeper line): no notification possible, and
   the mention still renders as a name.
7. THE WHOLE ORDINARY FLOW still right for Scary, Shadow and Handy on a Hard roll, in English,
   Chinese and both: request (with and without dice asked for), pick, change of pick, roll with
   it; roll without; cancel; a Regular roll (nobody asked); the player rule; outside a campaign.
   Within Discord's limits; each language once per line in bilingual mode.
8. THE MANUAL. Follow the talent sections of `src/docs/MANUAL_TESTING.md` that the two diffs
   changed, including the two-account section from its first step to its last in order, through
   the fake-interaction layer; report every step where the bot does something else.
9. The whole suite on `src`: counts.
