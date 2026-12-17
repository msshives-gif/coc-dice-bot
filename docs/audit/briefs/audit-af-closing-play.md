# Closing review of a fix round, and first review of talent marking, on a Discord dice bot

You are reviewing a Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset (Python 3.12,
discord.py, SQLite). Work ONLY in these frozen copies (exports, not git repositories; other agents are
editing the real repository, so do not read that):

- Code under review: `<scratch>/rv2-src` (export of commit 4dd6adc).
- Before both changes: `<scratch>/rv2-base` (export of commit 4c78718).
- The two changes as diffs: `<scratch>/rv2-lane-f.diff` (lane F, a fix round) and
  `<scratch>/rv2-lane-t1.diff` (lane T1, talent marking).

Python with the bot's dependencies: `<repo>/.venv/Scripts/python.exe`
(run it with the frozen copy as the working directory; `-p no:cacheprovider` for pytest;
PYTHONDONTWRITEBYTECODE=1). Existing tests show how to drive commands and screens with simulated
interactions against a temporary database (`tests/test_lane_f.py`, `tests/test_pulp_talent_parts.py`,
`tests/test_pulp_discord_play.py`, `tests/test_specializations.py`).

## What changed, and the papers (claims to check, not truth)

All in `docs/audit` (the only files you may read
outside the frozen copies, the Python environment, and the book text named below):

- Lane F fixed the findings of two reviews of skill specializations and the creation screens:
  `reports/audit-ac-spec-substrate.md` and `reports/audit-ad2-gpt.md` (the findings), `briefs/lane-f-spec-fix.md` (items F1 to F12
  with their invariants), `reports/lane-f-spec-fix.md` (what the builder says it did, its choices, and what it
  left UNCOVERED, including a stale-confirmation case on the interest screen's "Confirm remove").
- Lane T1 split every pulp and insane talent into parts in the data and put an automatic or manual
  tag on every line that shows a talent's effect in play: `reports/audit-ai1-talents.md` and `reports/audit-ai2-gpt.md`
  (the audit that started it), `briefs/lane-t1-talent-tags.md` (items T1 to T7), `reports/lane-t1-talent-tags.md` (the
  builder's report: 86 parts, the merges it made, its choices, T6 not done, UNCOVERED).
  The owner's requirement, in his words: "check that all the talents are really wired into the bot
  to work mechanically during play, clearly showing an automatic tag during play, or if they should
  not be, that the talent text is available to the player during play with a manual tag ... a manual
  and automatic part ... should be flagged separately."
- The book is the authority for what a talent does: Pulp Cthulhu text from the owner's copy at
  `<book-text>` (pages
  separated by `=====PDFPAGE n=====`; printed page = n minus 1; talents pp. 24 to 26, insane talents
  pp. 77 to 79, Luck p. 62, gadgets p. 86).
- Not built yet, so not a finding: apply buttons on the roll message, a declare-before-rolling option
  on `/check`, talent attribution in roll history (stage 2).

## Your lens: play it and try to break it

play it and try to break it.

1. Lane T1 as a player and a Keeper: for every pulp talent and every insane talent, give a finished
   Pulp hero that talent and drive every moment through the real commands with simulated interactions
   (`/check` on each subject it names, with talents on and off, at the bonus-dice limit, passing and
   failing, hidden, in a campaign channel and outside one; `/check SAN`; `/pulp talent_luck` confirm
   and receipt; `/pulp wound`; `/pulp sanity`; `/pulp heal`; `/pulp recover` and the Keeper's Luck
   recovery; adding a talent after creation; `/pulp talents`; the sheet), in English, Chinese and
   bilingual mode. Record what is shown. Find: any line that shows a talent's effect with no tag; an
   automatic tag on something the bot did not do, or a manual tag on something it did (compare the
   stored roll and the sheet before and after); a part that matters at a moment and is not shown
   there; text that would mislead a player about what to do next; any message over Discord's limits
   (content 2000; embed title 256, description 4096, field value 1024, 25 fields, 6000 total).
   Several talents held at once (for example four shooting talents on one handgun roll, or a hero
   with ten talents) must still fit and read clearly.
2. Lane F as a player: replay the screen reproductions from the two original reviews (GPT M1 to M4,
   m1 to m7; Opus M1, m1, m2) and say what happens now. Then play one standard 7e and one Pulp
   creation end to end with named specializations (from the suggestions and typed, including awkward
   names: accents, Chinese, mixed scripts, invisible characters, a name equal to another skill),
   change choices after spending, rename, leave naming screens part-way, use two panels at once,
   finish, then `/character skill` to add a new language and `/check` it by several spellings. Check
   every screen you pass against Discord's limits (button label 80, select label and value 100, 25
   options, 5 rows of 5, modal title and input label 45, custom id 100 and unique).
3. Things the changes should NOT have altered: a creation with no family skill and a hero with no
   talents behave as in the before copy (compare outputs).
4. The builder of lane F left one case of the stale-confirmation class unfixed (the interest
   screen's "Confirm remove"): reproduce it or show it is harmless.

## Report

1. Findings ranked blocker / major / minor / note. For each: the class of defect (not only the one
   example), the invariant it breaks, file:line, exact steps or a script that reproduces it, and what
   the player or Keeper would see. Say for each lane F item whether it is CLOSED, PARTLY CLOSED or
   REOPENED something.
2. What you ran (commands, counts, result lines) and what each run proves.
3. What you did not cover, and every denial.

A finding needs evidence from the code or from a run; say plainly when something is a suspicion you
could not reproduce. Do not pad: no finding is a valid result for a part you checked. A newly imagined
edge case that would not stop play at the table is a note, not a major.

## Working rules

- Read-only: change no file in the frozen copies or anywhere in `<home>`. Scripts
  and databases go in your own temp directory or in memory. Do not start the bot (`run-bot.cmd`, entry
  points under `apps/`), do not connect to Discord, do not read, print or list any `.env` file.
- No rulebook text in your report beyond a few words to identify a rule; cite printed pages.
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout. The
  full test suite takes about 150 seconds; run single test files unless you need all of it. Do not
  check or estimate the clock to pace yourself; the work is bounded by this scope.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything destructive
  or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure
  which: treat it as access. List every denial in your report.
