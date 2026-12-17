# Audit Z: the skills panel on the creation screens

You are reviewing an uncommitted change in this repository (a Discord dice bot for Call of Cthulhu 7e
with a Pulp Cthulhu ruleset). Base: HEAD (5b348d8). The change is the working tree: `git status --short`,
`git diff HEAD`, plus two new untracked files: `cocbot/ui/skills_panel.py`, `tests/test_skills_panel.py`.

## What the owner asked for

He found the Skill points screen showed occupation skills five at a time, left out skills holding only
archetype points, and did not show the Credit Rating range. He asked whether it could be rendered "more
like a full character sheet skills panel, like you were using pen and paper", "without losing useful
features of the current interface", and chose this design: one alphabetical list of every occupation
skill and every skill holding points (value, base and where the points came from), a mark on occupation
skills, the Credit Rating range on that row, and a toggle between that list and every skill. All
existing buttons, forms and menus stay. Players use phones as well as desktops.

## What was built (claims to check, not facts)

1. `cocbot/ui/skills_panel.py`: `panel_rows` (which rows, alphabetical), `panel_lines` (English: a
   fixed-width table inside a code block; other languages: a plain list), `pack` (lines into text blocks
   within Discord's limits, with a "… and N more skills not shown" note if they do not fit).
2. `apps/discord_bot/creation_views.py`: the Skill points step puts the panel in the embed description
   under the budgets (overflow into one field), with a Key field; marks `»` on the occupation skills the
   point forms open on the current page and `•` on the other occupation skills; a "Show all skills" /
   "Only skills with points" button whose state is kept per player in memory (`_SHOW_ALL`); the Review
   step uses the same panel in fields (it used to stop at 15 rows); the "Edit one skill…" menu shows
   archetype points for a Pulp hero and counts them in the total.
3. Strings `sp_*` and `edit_one_desc_pulp` in `cocbot/i18n.py` (English and Chinese); a README bullet;
   two entries in docs/PULP.md section 7.
4. `rows_table` and `allocation_pages` in `cocbot/ui/creation_text.py` are unchanged; `rows_table`
   is no longer used by these two steps.

## Your lens

Two reviewers, one lens each.

### Z1 (Opus)

Correctness and regression.
(a) Does the panel show the right numbers for every row in both rulesets: base, each kind of points,
    total, marks, the Credit Rating range? Compare against the creation check
    (`CreationService.check_for`) and `skill_bases`. Skills with hand-entered ("manual") values,
    derived bases (Dodge, Language (Own)) when a characteristic is missing, Pulp-only skills for a
    standard 7e investigator, a homebrew occupation, an occupation with a formula choice (the extra
    select and field), an occupation with no skills on a page.
(b) Did anything the old screens offered disappear or change meaning (fields, buttons, the forms'
    five skills per page, the "Other skills" information, the Review step's content and its Finish
    logic)? Compare the two steps at HEAD and now.
(c) Embed size: can any real combination (bilingual mode, show-all, long review errors and notes,
    the formula field, the manual-values field, the Pulp hero field) exceed Discord's limits (6000
    characters per embed, 4096 description, 1024 per field, 25 fields)? Is the arithmetic in
    `_allocation_step` and `_review_step` (EMBED_ROOM, the reserves) right, and does `pack` honour
    its limits and never lose a line silently?
(d) The in-memory per-player toggle: any way it shows one player's choice to another, or breaks when
    two screens are open.
(e) Tests in tests/test_skills_panel.py: any expected value rebuilt from the code under test, any
    test that cannot fail, any important behaviour with no test.

### Z2 (GPT)

General, with fresh eyes, as a player and as an adversarial tester.
(a) Render the Skill points and Review screens yourself for several investigators (standard 7e and
    Pulp, few and many skills with points, show-all on and off, English, Chinese and bilingual) with a
    script of your own outside the repository, and read them as a player on a phone about 35 characters
    wide would: is anything wrong, missing, misleading, misaligned or duplicated? Is the Key accurate
    for what is shown in each language? Does the list really contain everything the old screens showed?
(b) Discord limits on every rendering: 6000 characters per embed, 4096 description, 1024 per field,
    25 fields, 5 rows, 5 buttons per row, a select alone on its row, 100-character option text,
    80-character button labels. Try to construct an investigator whose screen breaks a limit.
(c) Interactions: the new button and every existing button, form and menu on the Skill points screen
    still answer exactly once and return to the right page and mode; the toggle survives a form
    submission and paging.
(d) Whether README.md and docs/PULP.md describe what the code does.
(e) Anything else this change broke.

## What to report

Findings ranked by severity (blocker / major / minor / note), each with file:line evidence and a
concrete scenario (inputs and what goes wrong). Say plainly what you checked and found sound, and what
you did not check. Do not report style preferences. A newly imagined edge case that would not stop
play at the table is a note at most.

## Working rules

- Read-only: change no file in the repository. Do not start the bot and do not read, print or list
  any `.env` file. Throwaway scripts go outside the repository (your temp directory).
- You may run the tests: `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_skills_panel.py`
  (seconds) or the whole suite `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider` (about 100
  seconds; 684 passed at the time of writing).
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout. Do
  not check or estimate the clock to pace yourself; the work is bounded by this scope.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything destructive
  or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure
  which: treat it as access. List every denial in your report.
