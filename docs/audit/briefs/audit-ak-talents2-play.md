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

## Your lens: play it and try to break it

play it and try to break it. Drive the real commands, buttons and forms with simulated
interactions, in English, Chinese and bilingual mode, personal and in a campaign (public and private
roll visibility, as the player, as the Keeper, as an outsider):
1. For every talent part that can be declared and every part that has a button: declare it or press
   it in each situation where it should work and each where it should be refused (wrong subject,
   effect impossible, at the dice limit, not enough Luck, standard-rules campaign, Luck already spent
   on the roll, roll no longer the latest, older than thirty minutes, already replaced, another
   user pressing). Record the message before and after, the buttons offered, and what is stored.
   Find: a button that does nothing or errors; a refusal with no reason or the wrong reason; a
   message that claims an effect the stored roll does not have, or the reverse; an automatic or
   manual tag on the wrong line; a manual line that tells the player to press a button that is not
   there, or to declare something that cannot be declared; the consequence of a failed insane-talent
   roll shown when it should not be or missing when it should be.
2. A whole scene for one hero with many talents (for example four shooting talents, an insane
   talent, Master of Disguise and Scary): several rolls in a row with declares, applies and Luck
   spends mixed, then `/rolls` and each roll's detail. Is the history readable and true; do the
   messages stay within Discord's limits (content 2000; embed description 4096, field 1024, 25
   fields, 6000 total; button label 80; 25 components, 5 rows of 5; autocomplete name and value 100,
   25 choices); does the autocomplete of the declare option offer the right things for a typed
   subject, a subject not yet typed, and a hero with no talents.
3. The fix round as a player: replay GPT T-M1, T-M2, T-M3 and T-m1 to T-m5 and say what happens
   now; the Mythos Knowledge receipt in a campaign and outside; `/pulp wound`, `/pulp sanity`,
   `/pulp talents` (ten talents, all fifty-nine), the random and insane talent tables, the Keeper's
   history. Any line showing a talent's effect with no tag; any line naming the wrong person to
   apply a change.
4. What should not have changed: a hero with no talents and a standard 7e hero roll, spend Luck and
   read `/rolls` exactly as in the before copy (compare outputs).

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
