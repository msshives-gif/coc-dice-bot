# Audit AB: confirmation read of the last changes to the point forms

The change
under review is the uncommitted working tree against HEAD (5b348d8). Earlier rounds and their findings:
`docs/audit/briefs/audit-z-skills-panel.md`, `docs/audit/briefs/audit-aa-skills-panel-closing.md`,
`docs/audit/reports/audit-z2-gpt.md`, `docs/audit/reports/audit-aa2-gpt.md`.

## What changed after round AA (claims to check, not facts)

Round AA (two reviewers) found the round-Z fixes sound and left these, now addressed:

1. The single-skill interest form (`InterestPointsModal`, reached from Other skill and from the Interest
   skills screen) still read "now 0" with no skill value. Its title is now "{skill} = {value}", read
   through `skill_value` in `apps/discord_bot/creation_views.py`.
2. The forms' mode fell back to "set" whenever the Skill points screen was reached from another step
   (Review and back, the step menu), so "+10" typed afterwards became a total of 10. The mode is now
   remembered per database and player in memory (`point_mode`, `_MODE`); "Show all skills" is keyed the
   same way (`_player`).
3. A number typed with a sign while the forms set points is refused on every point form with
   `batch_signed_in_set` (`signed_in_set`), instead of being read as the new number of points. This
   changes upstream behaviour: "+10" in set mode used to be accepted as 10.
4. Where the panel shows `?` for an unknown base, the forms, titles and the "Edit one skill" menu now
   show `?` as well (`unknown` on `AllocationStepView`; the archetype screen).
5. The Archetype form's title names its mode (`pc_ap_modal`, `pc_ap_modal_add`).
6. Help text: the "checked as a whole" sentence is a separate string (`alloc_how_together`) shown only
   where forms hold several skills; "Other skill" says it excludes Cthulhu Mythos.
7. Docs: `docs/MANUAL_TESTING.md`, `docs/OCCUPATIONS.md`, `docs/PULP.md` section 7.
8. Tests added in `tests/test_skills_panel.py` for each of the above.

## Your task

(a) Items 1 to 6: is each done as claimed, on every path (all four point forms, both rulesets, both
    modes, English, Chinese and bilingual)? Construct your own variants.
(b) Did items 2 and 3 break anything: any caller of `_allocation_step`, `render_step` or `show` that
    relied on the default mode; any legitimate input the sign guard now refuses (a blank, "0", "-0",
    spaces, full-width digits); any way the remembered mode leaks between players or between two
    databases; the Interest skills screen's Remove (which sets points to 0 whatever the mode)?
(c) `skill_value` opens the database when a form is built: is it always right (untouched skill, skill
    with points, unknown base, no occupation yet), and can it raise inside a callback?
(d) Do the changed docs and strings say what the code does, in both languages?
(e) Full suite: `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider` (about 105 seconds; 695
    passed at the time of writing).

Report findings ranked blocker / major / minor / note with file:line evidence and a concrete scenario;
what you checked and found sound; what you did not check. No style preferences. A newly imagined edge
case that would not stop play at the table is a note at most.

## Working rules

- Read-only: change no file in the repository. Do not start the bot and do not read, print or list
  any `.env` file. Throwaway scripts go outside the repository (your temp directory).
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout. Do
  not check or estimate the clock to pace yourself; the work is bounded by this scope.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything destructive
  or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure
  which: treat it as access. List every denial in your report.

Return the full report as your final message.
