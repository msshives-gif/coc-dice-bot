# Audit AA: closing read of the skills panel and the point forms

You are reviewing an uncommitted change in this repository (a Discord dice bot for Call of Cthulhu 7e
with a Pulp Cthulhu ruleset). Base: HEAD (5b348d8). The change is the working tree: `git status --short`,
`git diff HEAD`, plus new untracked files `cocbot/ui/skills_panel.py`, `tests/test_skills_panel.py`
and papers under `docs/audit/`. The first-round brief is `docs/audit/briefs/audit-z-skills-panel.md`.

## Since the first round (claims to check, not facts)

Round Z found (GPT report: `docs/audit/reports/audit-z2-gpt.md`): a talent's starting value (Mythos
Knowledge, Cthulhu Mythos 10) shown as 0 in the full list; the toggle label and the Key misdescribing
the list; ordinary rows up to 40 characters wide; "Max 99 per skill" shown to Pulp heroes; fixed
reserves cutting the list short while the embed had room; skills with an unknown derived base silently
left out; `pack` returning a dash instead of a count when nothing fits; no test of the embed-room
arithmetic; in Chinese and bilingual mode the occupation mark looking like the no-mark dot.

Fixes: untouched skills show the stored value (`current=inv.skills`) or the base; "Show fewer
skills"; tighter rows (`20+30o+10i`) and the Credit Rating range in the name column as
`Credit (10-40)` in the English table; a Pulp help text without the cap; the panel is packed after
every other field is in the embed (inserted before them), up to three continuation fields on the Skill
points step and five fields on Review; unknown bases shown as `?`; `pack` never drops lines
silently; a long bilingual test of the arithmetic; distinct marks (▶ ■ ▫) outside English.

The owner then reported, from using the live bot: "it doesn't seem like the two modes are working
correctly" and "stuff keeps showing up as zero when opened with a second spending category". The
dispatcher reproduced: (1) the Archetype points form ignored the mode: in add mode, +10 on a skill
holding 20 archetype points left it at 10; (2) every form field was labelled "{skill} · now N (base B)"
where N is that budget's points, so a skill at 51 with no interest points read "now 0" on the Interest
form; (3) the mode button named the current mode and read like an action; "set totals" read like the
skill's value.

Fixes: `ArchetypePointsModal` and `ArchetypePointsView.submit` follow the mode
(`apps/discord_bot/pulp_creation_views.py`); field labels are built by `points_field_label`
("Archaeology = 51 · interest 0": the skill's value, then that budget's points) for the occupation,
interest and archetype forms; "Edit one skill" titles carry the value; the mode button reads "Forms
set points · switch to add/remove" / "Forms add/remove points · switch to set"; help texts and
placeholders reworded (`cocbot/i18n.py`: `alloc_how_set`, `alloc_how_add`, `field_ph_set`,
`field_ph_add`, `btn_mode_set`, `btn_mode_add`, `pc_ap_intro`, `interest_modal_label_set`).

## Your lens

Two reviewers, one lens each.

### AA1 (Opus)

(a) For each round-Z item above: is its class closed in the code now? Construct your own variants.
(b) The point forms in both modes, all three budgets, plus "Edit one skill", the Interest skills
    screen and the interest picker: does every form do what its label, placeholder, title and the
    help text say, for set and for add/remove? Is any path left that still treats input in the other
    mode, shows a stale value, or lets the archetype budget be overspent or go negative through the
    add mode? Does a refused form leave everything unchanged?
(c) The embed arithmetic after the change (`_allocation_step`, `_review_step`, `insert_field_at`
    order, PANEL_FIELDS, EMBED_ROOM): any real combination over Discord's limits, any field out of
    order, any list cut while there is room.
(d) Regression in anything else the changed strings are used by (search for each changed i18n key).
(e) Tests: any expected value rebuilt from the code under test, any test that cannot fail, any
    important behaviour of this round with no test.

### AA2 (GPT)

As a player building a character, and as an adversarial tester.
(a) Drive the Skill points screens yourself with a script of your own outside the repository (mocked
    interactions, an in-memory or temporary database): spend occupation, interest and archetype points
    in both modes, move points between skills, overspend, remove more than a skill holds, type junk,
    switch modes mid-way, page, toggle the full list, use "Edit one skill" and the Interest skills
    screen. After every step compare what the panel and the form labels say with what is stored. Report
    anything a player would call wrong or confusing, in English, Chinese and bilingual mode.
(b) Is every label, placeholder, title, button and help text true for what the code does? Do the
    English and Chinese versions of the changed strings say the same thing?
(c) Discord limits on everything you render: 6000 characters per embed, 4096 description, 1024 per
    field, 25 fields, 5 rows, 5 buttons per row, a select alone on its row, 100-character option text,
    80-character button labels, 45-character form titles and field labels, 100-character placeholders,
    5 inputs per form.
(d) Whether README.md and docs/PULP.md describe what the code does.
(e) Anything else this change broke.

## What to report

Findings ranked blocker / major / minor / note with file:line evidence and a concrete scenario; what
you checked and found sound; what you did not check. No style preferences. A newly imagined edge case
that would not stop play at the table is a note at most.

## Working rules

- Read-only: change no file in the repository. Do not start the bot and do not read, print or list
  any `.env` file. Throwaway scripts go outside the repository (your temp directory).
- Tests: `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_skills_panel.py`
  (seconds); whole suite `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider` (about 105
  seconds; 691 passed at the time of writing).
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout. Do
  not check or estimate the clock to pace yourself; the work is bounded by this scope.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything destructive
  or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure
  which: treat it as access. List every denial in your report.
