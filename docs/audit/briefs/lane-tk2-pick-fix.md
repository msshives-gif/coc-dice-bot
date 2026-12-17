# Lane Tk2: fix round after the first review of "the Keeper picks a talent's effect"

You are the builder. Work in the git worktree `<repo>` (branch
`lane-r`, head 5c21b9b, clean). Read `AGENTS.md` there first. Do NOT commit, push, or start the bot.
The dispatcher runs the final suite, commits, and sends your work to a closing review.

## Papers (read-only; never commit them or name their folder in any repo file)

In `docs/audit`:
- `briefs/lane-tk-keeper-pick.md`: what lane Tk was asked to build (K1-K6, invariants 1-11). Still in force
  except where this brief changes it.
- `reports/lane-tk-keeper-pick.md`: the first builder's report.
- `reports/audit-bc-pick-rules.md` (review A: rules, record, tests; 720 cells driven, 20 planted mistakes) and
  `reports/audit-bd2-gpt.md` (review B: the screens as several people; three MAJOR findings, each run).
Findings are claims: reproduce each one by running it before you fix it. One you cannot reproduce
is reported with what you ran, not fixed on trust. Repair the CLASS behind each finding, not the
reviewer's example.

Both reviews found the ordinary flow right: who settles, the roll made, nothing written before the
roll, no button after the roll. The defects are all in what a waiting request does when the world
changes under it. Review A read those cases as "the state at the press"; the dispatcher rules with
review B: a request is for one investigator in one campaign, and must never roll anything else.

## Items (each whole, or untouched and reported)

### Z1. A request is pinned to what it was made for (B Major 1, B Major 2, A Minor 1, A Note 5)
Class: the request re-plans at the press and takes whatever campaign, investigator and Keeper
authority exist then, while the message on screen still names the old ones.
Rule: a request remembers the campaign and the investigator it was made for. At either roll press
("Roll with it", "Roll without the talent") the fresh plan must be for that same campaign and that
same investigator; otherwise nothing is rolled, the roller is told why, and the request is closed
with a public line saying it no longer applies (a new `/check` starts afresh). This replaces lane
Tk's "state at the press" for these two things only: the hero's current values, the campaign's
current rules (the pick rule and the visibility) still apply at the press as before.
"Roll with it" also needs the person whose pick stands to still be a Keeper or assistant of that
campaign at the press; if not, nothing is rolled, the pick is cleared, and the request goes back
to waiting for a Keeper.
Pins (authored): the channel unlinked, relinked to another campaign, the campaign archived, the
roller left, the roller rejoined with another hero holding the same talent, the picking assistant
demoted: each for both roll buttons where it applies: no row written in any table, the stated
answer, and the request's state afterwards. Controls: the rule changed to player, the visibility
changed, the skill's value changed: the roll is made as lane Tk already pins.

### Z2. The roller rolls what the roller saw, one press at a time (B Major 3)
Class: two presses on one request interleave: a pick changes while a roll press is in flight, the
roll uses an effect the roller's screen did not show, and a late edit overwrites the result.
Rule: presses on one request are handled one at a time, in arrival order, each seeing the state
the previous one left. "Roll with it" carries the effect that was on the roller's own screen when
they pressed; if the pick now differs, nothing is rolled, the roller is told the pick changed, and
the request stays open showing the current pick. Once a request has been rolled, cancelled or
closed, no later press may edit its message.
Pin: with the fake response made to wait (review B describes how it reproduced this; build the
same in the test), a pick change and a roll press overlapping in both orders: the roll's effect
equals what the roller's press carried or no roll is made; the final message is the result or the
closing line, never the request again; one roll at most.

### Z3. The window is counted from when the request was posted (B Minor 1, A Minor 3)
A request ends 30 minutes after it was posted, whoever presses what in between: a press after that
is refused and writes nothing. The docs say exactly that. Pin with a clock the test controls: a
press by a bystander at minute 28 does not let the roller roll at minute 31.

### Z4. Names cannot ping (B Note 3, A Note 4)
Class: a public message whose plain text carries a name a user chose (investigator, display name,
campaign) and can therefore carry "@everyone" or a mention. The request and its later lines are
new instances; review A says older public Pulp posts carry names in plain text the same way.
First list every public message the bot sends that puts a user-chosen name in plain content, and
every message that carries a mention ON PURPOSE (report both lists). Then make it impossible for
any of them to notify anyone: one default for the whole bot if no message relies on a
notification, otherwise per message. Pin: a hero named with a user mention and "@everyone" in the
request, the pick line, the cancel line and the private-result line.

### Z5. What the messages say (B Minor 3, A Note 3)
- The line on a roll for a held two-effect part that was not declared must be true whoever would
  settle it (today it says the Keeper picks even where the player must name the effect).
- The request names the bonus or penalty dice the roller asked for, when not zero: the Keeper
  picks knowing them.

### Z6. The rules summary in bilingual mode (B Minor 2)
Class: a text already rendered in the reader's languages placed inside a message rendered per
language (the rules summary inside the `/keeper rules` and `/campaign info` replies and the Keeper
panel footer): every setting appears in both languages inside each language's block, and with the
new setting the bilingual `/keeper rules` reply can pass 2000 characters and be cut mid-word.
Rule: each language's block carries its own language once. Pin (authored): bilingual
`/keeper rules` and `/campaign info` name each setting once per language; with an 80-character
campaign name, switching to Pulp with every option changed at once, the bilingual reply is within
2000 characters and ends whole. `docs/PULP.md` section 7 has a line about this repetition for the
rules summary: correct it to what remains true.

### Z7. Tests the review showed missing (A Minor 2, A Notes 1 and 2)
- The `declare:` list when Discord passes the difficulty as a raw string and not a choice object
  (planted mistake: raw strings ignored; it passed every test).
- "Roll with it" with an effect that is no longer possible is refused (planted mistake: the pick
  accepted without checking it is among the possible effects; it passed every test).
- The comment in `tests/test_lane_r.py` that names the caller of `RollTalentService.check` is
  made true.

### Z8. Docs and manual (B Minors 5 and 6, B Note 2)
`docs/PULP.md`: the general talent text that still describes the old behaviour (review B lists the
lines), the request's rules as changed above, section 7. `docs/CAMPAIGNS.md`: the rule's row names
its exceptions. `docs/MANUAL_TESTING.md`: the handgun example's button count; the two-account
section made followable from its first step to its last in order (review B lists four breaks):
walk every step through the fake-interaction layer before writing it. No rulebook wording.

## Checks

- Every item's pin is a test with hand-written expected values in `tests/test_lane_tk.py`.
- For every item Z1-Z7, a planted mistake in a scratch copy that makes its pin fail: report what
  you planted and the failing count.
- `tests/test_lane_r.py` passes whole; the source scan of roll message edits (every edit passes
  content, embed and view) holds for every edit you add.
- The whole suite passes (about 100 s):
  `<venv>/Scripts/python.exe -m pytest -q -p no:cacheprovider`
  from the worktree. List every existing test you changed and why (lane Tk's own test of "the
  press follows the state at the press" changes for the cases Z1 now refuses).

## Stop and report (do not improvise past these)

- An item needs a mechanism not named here (a table, a persistent view, a lock outside the
  request's own view, a change to how rolls are stored or planned in `cocbot/`).
- A fix needs a second condition at a decision point this brief or `briefs/lane-tk-keeper-pick.md` defines
  (who settles; what a pinned request refuses), or changes a one-effect part or a Luck-paid part.
- You are about to add a check, helper or tool nobody asked for.

## Working rules

- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- Never read, print, copy or list any `.env` file. Never start the bot or connect to Discord.
- No single command or wait longer than 4 minutes 30 seconds (timeout 270000 ms or less).
- Do not check or estimate the time to pace yourself; the item list is the bound.
- Python scripts go in files, not through a heredoc or standard input. Scratch copies go under
  `<scratch>/tk2-pins`.
- Do not commit. Do not edit anything outside the worktree and that scratch folder.

## Report (your FINAL MESSAGE; start it with the line `REPORT LANE TK2`)

1. Per item Z1-Z8: the repair statement in one or two lines (class, rule, where), done / partly /
   not done, files and functions; for each reviewer finding, whether you reproduced it and how.
2. Pins and planted mistakes per item (test names, what was planted, failing count).
3. Z4's two lists (names in plain public content; mentions on purpose) and what you did.
4. Existing tests changed, each with the reason. The suite result: counts and seconds.
5. Anything stopped on, UNCOVERED claims, limits written to docs, long-running jobs, every denial.
