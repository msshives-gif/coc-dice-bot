# Lane Ha2: fix round after the first review of the campaign choice and the skill cap

You are the builder. Work in the git worktree `<repo>` (branch
`lane-r`, head 0113735, clean). Read `AGENTS.md` there first. Do NOT commit, push, or start the bot.
The dispatcher runs the final suite, commits, and sends your work to a closing review.

## Papers (read-only; never commit them or name their folder in any repo file)

In `docs/audit`:
- `briefs/lane-ha-campaign-cap.md`: what lane Ha was asked to build (H1-H8, invariants 1-10). Still in force.
- `reports/lane-ha-campaign-cap.md`: the first builder's report.
- `reports/audit-aw-cap-rules.md` (review A: ran the code; rules and storage) and `reports/audit-ax2-gpt.md` (review B:
  the screens; its findings are BY READING, its sandbox could not run the screens). Findings are
  claims: reproduce each one by running it before you fix it. A finding you cannot reproduce is
  reported as such with what you ran, not fixed on trust.

Both reviews agree the cap itself works at every door. The defects are at the edges. Repair the
CLASS behind each finding, not the reviewer's example.

## Items (each whole, or untouched and reported)

### Z1. Taking away is always possible (B Major 1)
Class: a campaign number lowered by the Keeper leaves the player unable to come down to it.
Rule: in `set_creation_talents` and on the Talents step, a new set that adds nothing to the creation
talents already held (a pure removal) is accepted whatever the number in force; a set that adds
anything is judged as today. The step's lists stay usable for removal while the hero holds more
talents than the number in force, including when the number is 0. This is the same principle as
"a lowering edit is always accepted" for skill points.
Pin: number 3, three talents held, Keeper sets 1: removing one at a time through the step works
(3 -> 2 -> 1), adding at 2 is refused, Review's warning goes when 1 is reached; the same at 0.

### Z2. Lists of skills over a cap are bounded (B Majors 2, 3, 4)
Class: a message that lists every skill over a cap has no bound, so it is cut silently (campaign
history, 200 characters) or overflows Discord's limits (the Keeper's request screen, the Finish
refusal, Review).
Rule, in ONE place that every such message uses: name at most 8 skills, then "and N more" (counted,
in the reader's language). Where the place has a hard length (the join event's reason), compose the
text to fit: as many names as fit, then the count of the rest; never a cut-off word, never silence
about what is missing.
- Join note: the player's reply, the request screen, the approve and invite replies, the history.
- Review: the skills over the cap become ONE error naming the cap, the campaign and up to 8 skills
  with their values, "and N more", and what to do. It still blocks Finish. The Finish refusal is
  therefore bounded too.
Pins (authored numbers): 60 named Language specializations at 85 on a hero, cap 80, an 80-character
campaign name, bilingual mode: the request screen passes `check_embed_limits`, the join replies are
within 2000 characters, the history reason is within 200 and ends by saying how many more; a draft
with 20 skills over a lowered cap: Review passes the limits and shows the cap error, and the Finish
refusal is within 2000 characters. 9 skills -> 8 named "and 1 more"; 8 skills -> all 8, no "more".

### Z3. A finished hero is not governed by creation rules (A Minor 2, A Minor 4 = B Minor 6)
- The talent number in force for a finished hero is the hero's own stored number, whatever the
  campaign says now (`talents_in_force` and so `/pulp table random_talents`). When that command's
  number is 0 it says so, not just a heading.
- The ruleset-mismatch warning kept in the notes at Finish is stored in a wording that names no
  control only a draft has.
Pins: finished hero built with 3, Keeper sets 1 -> still 3 for the command; the stored note of a
finished hero contains neither "Rules" nor "Campaign" as a control to use.

### Z4. The instructions say the number in force (B Minor 1)
The message after creating a Pulp hero and the archetype preview say how many talents THIS draft
takes (campaign number or own), in both languages, including 0 and 1 (singular).

### Z5. The Campaign control (B Minors 2, 3, 4; B Note 1; A Minor 3; A Note 9)
- The Choices step keeps the campaign line like every other step.
- The select always contains the draft's current campaign, preselected, even when the list is
  longer than Discord's 25 options; when the list is cut, the screen says how many are not shown.
- Back from the Campaign screen goes to the sheet editor when the place it was opened from no
  longer exists for this draft (for example after a ruleset switch elsewhere).
- A player who has no campaign to choose, on a draft with no campaign, sees NO Campaign button on
  the editor or the Pulp options panel: for them every screen is as it was at a44feb6. Restore the
  original expectation of the layout test in `tests/test_creation_flow_ui.py` for that case, and
  add an authored expectation for the case with a campaign (Campaign before Archive in row 2,
  Finish last: the first builder's placement stands, the dispatcher accepts it).
- `/character create campaign:` typed as a name and not picked from the list: an exact,
  case-insensitive match of exactly one choosable campaign's name is accepted.

### Z6. Small rules
- The join note leaves out Cthulhu Mythos as well as Credit Rating (A Note 5).
- A campaign that is gone or archived by the time the creation form is submitted: the draft is
  created with no campaign and the message says so; no "name already used" error (A Note 6,
  B Note 2).
- `allocation_error`'s lowering exception cannot be reached (A Note 8, confirmed by the first
  builder): remove it and its parameter. Converting a hand-entered value over the cap stays refused.
- `/character allocate` in Chinese mode with two errors at once answers in English (B Minor 5).
  Reproduce it at a44feb6-style input too (two errors that do not involve the cap). If the cause is
  local to how that command joins its errors, make each error render in the reader's language. If
  it is deeper than that command, do not fix it: report it and add it to `docs/PULP.md` section 7.

### Z7. Tests for what the first review showed untested (A Major 1)
Each of these mistakes passed the whole of `tests/test_lane_ha.py`; add a test with a hand-written
expectation that fails on each, and show it failing on the planted mistake in a scratch copy:
the join note dropped on the approve path and on the invite path; `random_talents` reading the
hero's own number for a DRAFT made for a campaign; Finish WITH an occupation not storing the talent
number; the ruleset warning dropped from the notes at Finish; the "unlisted" line never shown;
Review ignoring archetype points when deciding "has points"; the join note listing a skill that is
over the cap only through its base; `ON DELETE SET NULL` removed from migration 107 (delete a real
campaign row with foreign keys on; note migrations 100-106 and the file 107 itself: 107 is not yet
live, so its text may still be corrected if a test shows a fault, but do not edit 100-106).

### Z8. Docs
`docs/PULP.md` (the section on making a character for a campaign, and section 7),
`docs/CAMPAIGNS.md`, `docs/MANUAL_TESTING.md` follow the changes above. In the manual, every step
that views or edits an investigator names it, so a tester with another active investigator gets the
stated result (B Minor 7). Section 7 gains one line: once a Keeper sets a cap other than 80, the
code before this change cannot read that campaign's rules, so going back to an older version needs
those rules reset first (A Note 7). No rulebook wording.

## Checks

- Every item's pin is a test with hand-written expected values in `tests/test_lane_ha.py` (lane R
  lists if a writer or screen changes). No expected value is computed by the code under test.
- For every item Z1-Z7, a planted mistake in a scratch copy that makes its pin fail: report what
  you planted and the failing count. A pin that does not fail is not a pin.
- The out-of-date-screens rule holds for anything you touch (`tests/test_lane_r.py` green; a new
  writer, screen or form goes into its lists).
- The whole suite passes. List every existing test you changed and why. The suite takes about 90 s:
  `<venv>/Scripts/python.exe -m pytest -q -p no:cacheprovider`
  from the worktree.

## Stop and report (do not improvise past these)

- A fix needs a second condition at a decision point this brief or `briefs/lane-ha-campaign-cap.md` already
  defines, or reopens something the reviews found working (the cap at any door, the live reads, the
  writer, migration 107 applying cleanly).
- An item needs a mechanism not named here (a new table or column, a new command, a change to how
  play reads rules).
- You are about to add a check, helper or tool nobody asked for.

## Working rules

- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- Never read, print, copy or list any `.env` file. Never start the bot or connect to Discord.
- No single command or wait longer than 4 minutes 30 seconds (timeout 270000 ms or less). Anything
  longer runs in the background with a log, polled, and is reported.
- Do not check or estimate the time to pace yourself; the item list is the bound.
- Python scripts go in files, not through a heredoc or standard input. Scratch copies go under
  `<scratch>/ha2-pins`.
- Do not commit. Do not edit anything outside the worktree and that scratch folder.

## Report (your FINAL MESSAGE; start it with the line `REPORT LANE HA2`)

1. Per item Z1-Z8: the repair statement in one or two lines (class, rule, where), done / partly /
   not done, files and functions; for each reviewer finding, whether you reproduced it and how.
2. Pins and planted mistakes per item (test names, what was planted, failing count).
3. Existing tests changed, each with the reason. The suite result: counts and seconds.
4. Anything stopped on, UNCOVERED claims, limits written to docs, long-running jobs, every denial.
