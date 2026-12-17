# Trace: mechanics baseline for the roll message lifecycle (read-only)

You are tracing, not designing and not reviewing. Produce a map of how the existing code works so a
builder can be briefed against facts. Work ONLY in the frozen copy `<scratch>/roll-trace-src`
(export of commit 4c78718 of a Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset;
Python 3.12, discord.py, SQLite; not a git repository). Do not read the real repository.

## What will be built on this map (context only; do not design it)

- "Apply" buttons on the message of a finished `/check` roll: a held talent whose effect depends on
  the situation can be applied to that same roll after the fact (add one bonus die, waive one penalty
  die, or judge the roll one difficulty level easier), with the message and the stored roll updated
  and the talent named.
- A new option on `/check` to declare, before rolling, a talent that has a cost or a risk (it may
  spend Luck, add a die, and make the roll earn no improvement check; on a failure it shows a
  consequence).
- Roll history (`/rolls`) naming the talent that supplied or changed dice.

## What to trace, each as numbered entries with file:line

A. `/check` end to end: the command and its options (`apps/discord_bot/main.py`), `plan_check` and
   the check plan (what it carries about the subject, the typed text, the difficulty, the rules),
   `RollService.roll_check` (how dice are rolled and in what order they are stored, how bonus and
   penalty dice are netted and capped, how the result and level are derived), the talent lookup
   (`check_talents`, `check_modifiers`, `check_talent_lines`) and how the talent lines reach the
   message (`extra_lines` or equivalent).
B. The stored roll: the `rolls` table and every related table (CREATE and every ALTER, with file
   names), each column's meaning, which are written at roll time and which later; the `Roll` model;
   whether a roll record is ever updated or only appended to, and by what; idempotency keys.
C. The roll message: `roll_embed`, `roll_text` and helpers; what each line is built from; how many
   components the message view holds today and how much room is left; the view's timeout and what
   happens to the buttons after it or after a restart (persistent views or not).
D. Spending Luck on a roll: `LuckButtonView`, `LuckConfirmView`, the service call, what changes in
   the database (roll record, Luck, events), how the message is re-rendered and whether the talent
   lines survive, who may press (owner, Keeper, others) and how that is enforced, eligibility rules
   (`luck_eligibility`, `luck_options`, `upgrade_targets`), and the order constraints between
   spending Luck, pushing a roll, and anything else that follows a roll.
E. Pushed rolls and any other follow-up to a roll (re-rolls, opposed rolls): how a second roll is
   linked to the first, if at all.
F. Improvement checks: `improvement_check_earned`, `improvement_eligible`, where the result is
   shown and stored, and exactly how Luck spent on a roll withholds it under each ruleset.
G. Visibility and campaigns: hidden rolls, campaign roll visibility settings, what the Keeper sees and
   where (roll log, console), how a campaign's rules version is attached to a roll, and how Luck and
   other resources differ between personal and campaign play (who holds them, who may change them).
H. Roll history: `recent_embed`, `detail_embed`, `/rolls`: what is shown and from which columns.
I. Pulp Luck payments outside a roll: `/pulp talent_luck` (view, confirm, service, events,
   idempotency by request id) and how a fixed-cost talent's payment is recorded.
J. Test conventions for this area: the test files that drive `/check`, the Luck button and `/rolls`
   with simulated interactions, and how they fix the dice.

## Format (binding)

- Numbered entries per section (A1, A2, ...), each ending with a status: `[v file:line]` when you
  read the code there, or `[c]` when it is inferred and needs verifying.
- A who-writes-what table for: the roll record, Luck (personal and campaign), the roll message.
- A final UNKNOWNS section listing what you did not trace.
- No narrative, no design ideas, no recommendations, no rulebook text.

## Delivery

Write the baseline to `<scratch>/baseline-rolls.md` (that one file in the scratchpad is the only thing you may create
outside your own temp directory; write it with a short Python script or shell redirection; avoid
backslash-u escapes in script text). Your final message is at most 25 lines: the path, the section
sizes, the five facts a builder is most likely to get wrong, and every denial.

## Working rules

- Read-only apart from that one file: change nothing in the frozen copy or anywhere in
  `<home>`. Do not start the bot, do not connect to Discord, do not read, print or
  list any `.env` file.
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout. Do
  not check or estimate the clock to pace yourself; the work is bounded by this scope.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything destructive
  or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure
  which: treat it as access. List every denial in your report.
