# Review A of lane Ha: the rules and the storage (independent reconstruction)

## What you are reviewing

A Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset (Python 3.12, discord.py,
SQLite, pytest running unittest-style tests). One round of work, "lane Ha", was just built by
another agent and has NOT been reviewed. Work ONLY in:
- `<scratch>/rv10-src`: a frozen copy of the code after the work (commit 0113735; not a git repository);
- `<scratch>/rv10-papers/lane-ha.diff`: the change against the commit before it (a44feb6);
- `<scratch>/rv10-papers/lane-brief.md`: the brief the builder was given (the requirements; its
  sections H1-H8 and invariants 1-10). The brief names a "map" file: you do not have it and do not
  need it.
Do not read the real repository or any other folder under <home>

What the work is meant to do, in short: `/character create` takes a campaign choice (with "No
campaign"); the draft is stored as made for that campaign and follows its rules live; a new campaign
rule caps starting skill values (on at 80 by default, 0 = off) for skills that have points, with
Credit Rating and a skill with no points exempt, lowering always accepted, Review blocking Finish;
for Pulp the number of talents comes from the campaign; joining a campaign only notes skills over
its cap. With no campaign everything must behave exactly as before.

The builder's own report is deliberately not given to you. The builder did state that NO test
reaches these claims; treat them as priority targets:
- the lowering exception in `allocation_error` (said to be reachable only through reconcile);
- the join note on the approve path (only a direct join is tested);
- `/pulp table random_talents` using the campaign's talent number;
- the talent number written at Finish on the path with an occupation;
- the ruleset-mismatch warning kept in the notes at Finish;
- the "unlisted" line on the Campaign screen; autocomplete past 24 campaigns;
- a real ON DELETE SET NULL (the test simulates a gone campaign);
- the Campaign button on the Pulp options panel for a finished hero.

## Rules

- Read-only: change nothing in rv10-src. Write your own scripts and scratch copies only under
  `<scratch>/audit-ha-a` (create it), if your sandbox allows; otherwise reason from reading and say
  so.
- Run Python with `<venv>/Scripts/python.exe` and the frozen
  copy as the working directory (tests: `-m pytest -q -p no:cacheprovider <file>`; the whole suite
  takes about 90 s). Scripts go in files, never through a heredoc or standard input.
- Never read, list or print any `.env` file. Never start the bot (apps/discord_bot/main.py) or
  connect to Discord: drive screens the way the tests do (fake interactions).
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- No single command or wait longer than 4 minutes 30 seconds (pass a timeout of 270000 ms or less);
  anything longer runs in the background with a log, polled, and is reported.
- Do not check or estimate the time to pace yourself. The scope below is the bound: each item
  examined whole, or listed as not covered with the reason.
- No rulebook text in your report.

## Report (your final message, plain text)

Start with the line `AUDIT HA-A`. Then: a one-line verdict; findings ranked
BLOCKER / MAJOR / MINOR / NOTE, each with file:line, the exact sequence that shows it, what you ran
and what came out, and what the player or Keeper would see; then what you ran overall, what you did
not cover, and every denial. A finding you could not reproduce by running something is labelled
"by reading". Do not propose designs; say what is wrong.

## Your lens

You reconstruct the mechanism from the source yourself; do not take the brief's or the code
comments' word for where things happen.
1. THE CAP AT EVERY DOOR. From the source, list every way an investigator's skill points or skill
   values can change or be judged during creation, in both rulesets (forms, `/character allocate`,
   the single-skill edit, interest and archetype screens, the specialization naming screens,
   reconcile and convert of hand-entered values, occupation / archetype / characteristic / ruleset
   changes, rerolls and rearranging, Review, Finish on both paths, homebrew occupations). For each,
   run it with a campaign whose cap is 80 and show whether a skill WITH points can end above 80, or
   Finish can complete with one above it. Then the exemptions: Credit Rating; a skill with no
   points; Cthulhu Mythos; a talent that sets a starting value. Then lowering: with a skill already
   over a lowered cap, every door must accept an edit that lowers it and refuse one that raises it.
   A door that ignores the cap, or that newly refuses something it accepted at a44feb6 for a hero
   with NO campaign, is the finding of most interest.
2. NO CAMPAIGN = BEFORE. Find any behaviour change for an investigator with no campaign, or for a
   campaign whose cap is off, against the diff (messages, codes, limits 99 and 200, the Talents
   step, Finish). Run the tests that existed before the change; list which existing tests the diff
   edited and judge each edit.
3. THE RULE'S STORAGE. `skill_cap`: a rules row written before the field existed; 0; out-of-range
   and wrong types; what `/keeper rules` writes and what the roll snapshots (`rolls.rules_json`)
   and the standalone profile now carry; that nothing in play reads the cap. Migration 107: apply
   it to a database built from the files 001-106 only with rows in it, and again (a restart);
   foreign keys; what happens to investigators when a campaign row is really deleted with foreign
   keys on; whether any existing INSERT or SELECT of investigators breaks on the new column.
4. LIVE READS AND WHO MAY READ. The draft reads its campaign's rules at use: confirm no copy is
   kept. What a player who is NOT a member can now learn about a campaign, and whether any campaign
   outside "this server's campaigns plus my memberships" can be chosen or read by passing an id.
   Archived or deleted campaigns. Two servers.
5. THE OUT-OF-DATE-SCREENS RULE. The new writer (`set_creation_campaign`): it raises the
   investigator's revision first, refuses a stale revision writing nothing and leaving no open
   transaction, refuses finished investigators and other people's. Is every other new write of an
   investigator's rows covered (create storing the campaign; Finish writing the talent number)?
   Do the authored lists in tests/test_lane_r.py match what the code does?
6. TALENTS. The number in force for a Pulp draft: every reader (the step, the setter, Review,
   Finish, the random-talents command) uses the same function; a campaign number lower than the
   talents already chosen; 0; a 7e campaign with a Pulp draft and the reverse; what Finish stores.
7. JOIN. The note at a direct join, at a request, at approve and at invite; what is recorded in the
   campaign history; that it never blocks; a hero made for campaign X joining campaign Y.
8. THE TESTS. In tests/test_lane_ha.py: any expected value taken from the code under test; for each
   of the brief's invariants 1-10 say whether a wrong implementation would pass, and plant at least
   six mistakes of your own choosing in a scratch copy to show it.
