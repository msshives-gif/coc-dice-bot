# First review of talent stage 2 and the talent fix round, on a Discord dice bot

You are reviewing a Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset (Python 3.12,
discord.py, SQLite). Work ONLY in these frozen copies (exports, not git repositories; other agents are
editing the real repository, so do not read that):

- Code under review: `<scratch>/rv4-src` (export of commit e7dcc9d).
- Before the change: `<scratch>/rv4-base` (export of commit 9f1126c).
- The change as a diff: `<scratch>/rv4-talents.diff` (two builds: stage 2 and a fix round).

Python with the bot's dependencies: `<repo>/.venv/Scripts/python.exe`
(run it with the frozen copy as the working directory; `-p no:cacheprovider` for pytest;
PYTHONDONTWRITEBYTECODE=1). `tests/test_pulp_roll_talents.py`, `tests/test_pulp_talents_t3.py`,
`tests/test_pulp_discord_play.py` and `tests/test_roll_discord.py` show how to drive commands, buttons
and `/rolls` with simulated interactions and fixed dice.

## What was built (claims to check, not truth)

Papers in `docs/audit` (with the book text below,
the only files you may read outside the frozen copies and the Python environment):
`briefs/lane-t2-declare-apply.md` (items U1 to U8), `reports/lane-t2-declare-apply.md`, `briefs/lane-t3-talent-fix.md` (items V1 to V13),
`reports/lane-t3-talent-fix.md`, `mechanics-baseline-rolls.md` (how rolls were stored before the change), and the
earlier reviews the fix round answers: `reports/audit-af2-gpt.md` (T-M1 to T-m5), `reports/audit-ae-closing-data.md`
(n5 to n10).

In short. Stage 2: a `declare` option on `/check` uses a talent part before the roll (pays its Luck,
applies its effect, records it, withholds the improvement check where the part says so, shows the
consequence of a failed roll for the Keeper); a button on the roll message applies a free
situational part after the roll by writing a NEW linked roll row (the old row cannot change) with
one more tens die, one penalty die fewer, or a required difficulty one step easier; migration 105
adds an append-only `roll_talents` table; the roll message, its re-render after Luck, and `/rolls`
read talent lines from it; Sharp Witted's die is automatic on INT and absent on Idea. Fix round:
the Mythos Knowledge receipt, Luck costs on manual lines, wider moments, declare without an effect,
tags on more surfaces, who applies a manual resource change, list splitting, rewording of part texts.

The owner's decisions: free situational talents get apply buttons; a talent with a cost or a risk is
declared before the roll (the book gives no timing: recorded as the project's reading). The book is
the authority for what a talent does: `<book-text>`
(printed page = PDFPAGE n minus 1; talents pp. 24 to 26, insane talents pp. 77 to 79, Luck p. 62).

## Your lens: the record and the rules

the record and the rules. Reconstruct from the new source how a roll and its talent rows are
written, read and replaced, then test it against these invariants:
1. Dice honesty. A roll made with a declared effect, and a roll replaced by an applied effect, have
   exactly the distribution of a roll made with that effect from the start; no path lets a player
   choose among outcomes (re-pressing, pressing after Luck, applying two effects that should exclude
   each other, declaring and also applying the same part, racing two presses, applying on an old
   roll, applying to another player's roll, using a part the hero does not hold or holds only as an
   insane talent). Enumerate exhaustively where the space is small; fix dice where it is not.
2. The record. The `rolls` and `roll_events` tables are exactly as before (schema and triggers);
   `roll_talents` is append-only; every automatic, declared and applied effect has its row; a chain
   of replaced rolls is linear; nothing is written when an action is refused; a Luck payment for a
   declared part is taken once, from the right place (personal or campaign), and is in the same
   transaction as the roll; migration 105 applies to a database at 104 with rolls in it, and twice.
3. The rules. Improvement checks: withheld exactly where the book and the data say (Luck spent in
   Pulp, a part marked no_improvement, a replaced roll), kept everywhere else, under both rulesets
   and in a campaign whose ruleset differs from the hero's. Luck on a roll after an apply follows
   the existing rules on the new roll and can never be spent on the old one. The automatic die, a
   declared effect and the five-dice limit combine as the docs say. Sharp Witted on INT and Idea.
4. The fix round's data: every changed part (moments, declare without apply, resource, the reworded
   texts) against the book, part by part; any part text that still copies the book's wording
   closely; the docs table against the data.
5. Standard 7e heroes and campaigns: nothing of this shows or acts for them.

## Report

1. Findings ranked blocker / major / minor / note. For each: the class of defect (not only the one
   example), the invariant it breaks, file:line, exact steps or a script that reproduces it, and what
   the player or Keeper would see.
2. For each item U1 to U8 and V1 to V13: done as claimed, partly, or not.
3. What you ran (commands, counts, result lines) and what each run proves.
4. What you did not cover, and every denial.

A finding needs evidence from the code or from a run; say plainly when something is a suspicion you
could not reproduce. Do not pad: no finding is a valid result. A newly imagined edge case that would
not stop play at the table is a note, not a major.

## Working rules

- Read-only: change no file in the frozen copies or anywhere in `<home>`. Scripts
  and databases go in your own temp directory or in memory. Do not start the bot, do not connect to
  Discord, do not read, print or list any `.env` file. In scripts, build unusual characters with
  chr() and not with backslash-u escapes.
- No rulebook text in your report beyond a few words to identify a rule; cite printed pages.
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout. The
  full suite takes about 165 seconds; run single test files unless you need all of it. Do not check
  or estimate the clock to pace yourself; the work is bounded by this scope.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything destructive
  or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure
  which: treat it as access. List every denial in your report.
