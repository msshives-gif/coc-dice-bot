# Closing review A of lanes Kv2 and Hr: the code, the record and the tests

## What you are reviewing

A Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset (Python 3.12, discord.py
2.7.1, SQLite, pytest running unittest-style tests). Two pieces of work, in one frozen copy:
- "Lane Kv": a player with an active investigator in a campaign (a participant) can no longer hide
  a `/check` in that campaign's channels; the campaign rule that made rolls private is retired;
  `/pulp heal` is posted for participants; and after a roll's commit nothing may read as a refusal.
  It was built, reviewed once by two reviewers, and repaired in a fix round, "Kv2". This is the
  CLOSING review of the repaired code.
- "Lane Kv3", small and not yet reviewed: after the first reviews the owner decided that
  `/roll hidden:true` (the plain dice roller) by a participant in a campaign's channel is refused
  too, by the same decision as `/check`.
- "Lane Hr", small and not yet reviewed: at `/character create`, a `ruleset` option the chosen
  campaign does not accept no longer refuses; the investigator is made with the campaign's ruleset
  and the message after creation says so.
You are a fresh reviewer: you wrote neither earlier review. Work ONLY in `<scratch>/rv19`:
- `src/`: a frozen copy of the code (commit f080ccb; not a git repository);
- `papers/lane-brief.md`: what lane Kv was asked to build; `papers/review-a.md`,
  `papers/review-b.md`: the first reviews; `papers/fix-brief.md`: what the fix round was asked to
  do (Z1-Z5); `papers/hr-brief.md`: what lane Hr was asked to build (H1-H3); `papers/kv3-brief.md`: what
  lane Kv3 was asked to build (R1-R2);
- `papers/kv2.diff`: the fix round's change; `papers/hr.diff`: lane Hr's change; `papers/kv3.diff`: lane Kv3's change;
  `papers/kv-whole.diff`: everything since the commit before lane Kv (5afbf6a): lanes Kv, Kv2, Hr and
  Kv3 together;
- `work-a/`: yours, for scripts, scratch copies and logs. Write nowhere else.
The builders' reports are deliberately not given to you. Do not read the real repository or any
other folder under <home> (running the Python interpreter named below is fine).

## Rules

- Do not change anything under `src/` or `papers/`. To plant a mistake, copy `src` into your work
  folder first. Set PYTHONDONTWRITEBYTECODE=1 for your runs.
- Python: `<venv>/Scripts/python.exe`, with `src` (or your
  copy) as the working directory (tests: `-m pytest -q -p no:cacheprovider <file>`; the whole suite
  takes about 135 s). Scripts go in files, never through a heredoc or standard input.
- Never read, list or print any `.env` file. Never start the bot or connect to Discord: drive
  commands and views the way the tests do (fake interactions; see tests/test_lane_kv.py,
  tests/test_lane_hr.py and tests/helpers.py).
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- No single command or wait longer than 4 minutes 30 seconds (timeout 270000 ms or less).
- Do not check or estimate the time to pace yourself. The scope below is the bound.
- No rulebook text in your report.

## The verdict asked of you

This is a closing review after a fix round, so the bar is stated. THE GATE PASSES when (1) every
finding of the first reviews in your lens is closed when its own sequence is replayed, (2) nothing
that the first reviews found working is broken, and (3) no new BLOCKER or MAJOR is found in the
work under review (lane Kv with its fix round; lane Kv3; lane Hr). A BLOCKER or MAJOR is something that:
lets a participant's `/check`, `/roll` or Pulp action in a campaign's channel be shown only to the
player;
refuses, exposes or changes a Keeper's or assistant's own hidden roll or a hidden roll outside a
campaign; breaks a roll stored private before the change; gives a wrong roll, loses or duplicates
a roll; makes an investigator with a ruleset other than the one the rules above give, or refuses a
creation that should open; or stops play.
Bounds, decided and not yours to reopen:
- One older behaviour both first reviews raised is decided by the owner and will be built later,
  so it is OUT of scope: a participant's private edits to their sheet (`/character skill`, the
  sheet editor). Do not report it again. (The other one they raised, `/roll hidden:true`, is lane
  Kv3 and IS in scope.)
- Failures after a roll's commit are judged against the written fault model at the top of
  `tests/test_lane_tk.py` (F1-F4). A failure inside that model that breaks an invariant is a
  finding; one that needs something outside the model is a NOTE.
- What a real Discord client displays, and whether Discord ever delivers one interaction twice,
  cannot be seen from here: NOTE at most.
A newly imagined edge case that does none of the BLOCKER or MAJOR things is a MINOR or a NOTE and
does not fail the gate; say so plainly and do not inflate it.

## Report (your final message, plain text)

Start with the line `AUDIT KV2-A`. Then `THE GATE: PASSED` or `THE GATE: FAILED` with the reason
in one line; a table of the first-round findings in your lens, each CLOSED / NOT CLOSED / NOT
COVERED with what you ran and what came out; new findings ranked BLOCKER / MAJOR / MINOR / NOTE,
each with file:line, the exact sequence, what you ran and what each person would see ("by reading"
where you could not run it); what you did not cover; every denial. Do not propose designs; say
what is wrong.

## Your lens (run your own scripts in your work folder; quote what came out)

1. REPLAY REVIEW B's MAJOR 2 by its own sequence on `src` (a pick, the roller's first press held at
   its acknowledgement, a second press queued, an error raised once at the read after the commit):
   for `CheckTargetError`, a `CharacterError` subclass, `sqlite3.OperationalError`, a plain
   `RuntimeError` and one class of your own choice, for both roll buttons: one roll, the request
   closed, what the roller is told, the queued press refused. Then the same error BEFORE the
   commit: nothing written, the request still open (or closed with nothing rolled where the brief's
   rules say an unexpected failure closes it: say which and whether `src/docs/PULP.md` agrees).
   Enumerate every statement after each commit in `cocbot/pulp/roll_talents.py` and every handler
   in `apps/discord_bot/` that could catch what leaves: can anything after a commit still read as
   "refused, nothing written" to any caller?
2. REPLAY REVIEW B's MINOR 1: an ordinary `/check` and the after-roll talent button with the
   failure planted at the read after the commit: the answer (who sees it; English, Chinese, both),
   the rows stored. Does either caller now swallow an error it should not (a failure BEFORE the
   commit must still surface as it did)?
3. REPLAY REVIEW B's MINOR 2: plant its three surviving mistakes again, one copy each; name the
   test that fails. Then plant ten mistakes of your own across the fix round's code and lane Hr's
   code and report which survive the whole suite.
4. THE CENSUS in tests/test_lane_tk.py: for each hand-written count the fix round changed, derive
   the number yourself from the code and say whether it is right; any still-existing path whose
   coverage was dropped. In tests/test_lane_kv.py and tests/test_lane_hr.py: any expected value
   taken from the code under test; any test that cannot fail.
5. NOTHING REOPENED: review B's lens 2 and lens 3 results, re-run by your own script (every path
   into a stored roll passes the refusal; the stored format round-trips "private"; an explicit
   private is refused; a rule change keeps the stored value; old rows read). tests/test_lane_kv.py,
   test_lane_tk.py, test_lane_r.py, test_lane_ha.py, test_lane_hr.py each whole; the whole suite:
   counts and seconds.
6. LANE HR, the decision: `plan_creation` in `cocbot/campaigns/creation.py`. Your own table,
   written from `papers/hr-brief.md` before reading tests/test_lane_hr.py: the campaign's ruleset
   x other rulesets (off, on) x the option (none, 7e, Pulp, and a value in another letter case) x
   where the campaign comes from (option by number, by name, the channel, the only campaign, "none",
   no campaign at all, a direct message): the ruleset stored, the campaign stored, the note or no
   note. Is there still exactly one condition at the decision point? Does anything else that
   called `plan_creation` or caught its old refusal now behave differently? The test the lane
   removed from tests/test_lane_ha.py: is everything it pinned that is still true pinned elsewhere?
7. LANE KV3, the one decision. Where is "is this caller refused a hidden roll here" answered, and
   do `plan_check` and `/roll` both use that one place? Plant a mistake there and show it changes
   both. By your own script: `/roll` with and without `hidden` for a participant (in two channels
   linked to the campaign), the Keeper, an assistant, a member with no active hero, an outsider,
   outside a campaign, a direct message: posted, shown only to the caller, or refused; that a
   refusal rolls no dice and writes nothing; a bad expression with `hidden:true`. Did anything
   about `/check`'s refusal change (replay review B's lens 2)?
8. STRINGS of the three changes: every catalogue key added, changed or removed: used, English and
   Chinese, placeholders equal, within Discord's limits with the longest campaign name; no removed
   key still referenced; the `ruleset` option's description true and at most 100 characters.
9. DOCS AGAINST CODE: any sentence left anywhere under `src/docs`, in `src/README.md` or in the
   catalogue that says `/roll hidden` works everywhere or for a participant; and the lines the fix brief's Z4 and Z5 name in `src/docs/ROADMAP.md`,
   `src/docs/ROLLS.md`, `src/docs/PULP.md` (Talents in play; section 7, every limit the two diffs
   added: run each limit and say whether it is true), and `src/docs/PULP.md` "Making a character
   for a campaign" against lane Hr.
