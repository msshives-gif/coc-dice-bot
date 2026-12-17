# Lane Ha3: the last small fixes after the closing review of the campaign choice and skill cap

You are the builder. Work in the git worktree `<repo>` (branch
`lane-r`, head 2b65852, clean). Read `AGENTS.md` there first. Do NOT commit, push, or start the bot.

## Papers (read-only; never commit them or name their folder in any repo file)

In `docs/audit`:
`reports/audit-ay-cap-closing-screens.md` (closing review A: ran every screen; gate passed) and `reports/audit-az2-gpt.md`
(closing review B: rules, storage, tests; no blocker or major). Background if you need it:
`briefs/lane-ha-campaign-cap.md`, `briefs/lane-ha2-cap-fix.md`. Reproduce each finding below by running it before you fix
it; one you cannot reproduce is reported with what you ran, not fixed on trust.

Both reviews found the feature working. This round is deliberately narrow: the items below and
nothing else. Anything further you notice goes in your report, not in the code.

## Items (each whole, or untouched and reported)

Y1. A text already rendered for the reader is put inside a message that is rendered per language
    (review A Minor 1: in bilingual mode each language's campaign line carries both languages' cap
    text). Class: every place lane Ha passes `skill_cap_text(...)` or another rendered string as a
    parameter of a catalogue message (the review lists five; search for the rest). Rule: the
    parameter is passed as a message, so each language's line is wholly in that language.
    Pin: in bilingual mode the step footer, the Campaign screen's "Now" line, the created message
    and the sheet's made-for field each show the English text once and the Chinese text once.
Y2. `/character create campaign:` typed by hand (review B Minor 1): a value such as a superscript
    digit that `str.isdigit` accepts and `int` refuses must be refused with the ordinary "cannot be
    chosen" message, not raise. The order stays: the reserved "No campaign" value, then an id (with
    or without "#"), then an exact name; the docs say so (Y6).
Y3. `InvestigatorService.create` given a campaign id that matches no campaign row (review A Note 6,
    still open in review B's replay): the investigator is created with no campaign; no "name
    already used" error. An archived campaign likewise (the form already does this; keep one rule).
Y4. Talent wording (review A Notes 1-3): a count of one talent reads in the singular wherever lane
    Ha's screens and refusals state a number of talents (English; the Chinese needs no change); at
    number 0 the Talents step does not ask the player to choose from disabled lists; when a
    selection is refused because the hero holds more talents than the number in force and it adds
    one, the refusal says to take talents away first.
Y5. Tests (review B Minor 3, Note 2, and its surviving planted mistakes B2, B3, B8). Each gets a
    hand-written expectation, and you show it failing on the planted mistake in a scratch copy:
    - the Review error and the join note name the EXPECTED eight skills, each once (write the names);
    - at number 0 with three talents held in one list, that list lets the player go 3 -> 2 -> 1 -> 0;
    - an invited player in a direct message sees the Campaign button on a draft with no campaign;
    - where a test compares a rendered text with a render of the same catalogue entry, or one call
      of a function with another call of the same function (review B Note 2 lists them), write the
      expected text or value by hand.
Y6. Docs: correct every statement review B's "DOCUMENTATION CHECK" shows wider than the code, in
    `docs/PULP.md` and `docs/CAMPAIGNS.md` (for the older stale sentences in CAMPAIGNS.md, check
    each against the code and make it true; do not rewrite the file). `docs/PULP.md` section 7
    gains: a points form that refuses several skills at once in bilingual mode with a long campaign
    name can show its last refusal cut short (review B Minor 2; nothing is saved); the hard-length
    list helper is only used where there is room for its shortest form (review B Note 1).
    `docs/MANUAL_TESTING.md`: review A Minors 2 and 3: make the two steps state what happens when
    the section is followed in order (the count in the Review error; how to see the Finish refusal;
    resetting the cap; the join that is a request). Walk the corrected steps through the
    fake-interaction layer before you write them.

## Checks

- Pins in `tests/test_lane_ha.py` with hand-written expected values; a planted mistake per item
  Y1-Y5 that makes its pin fail (scratch copies under
  `<scratch>/ha3-pins`).
- The whole suite passes (about 95 s):
  `<venv>/Scripts/python.exe -m pytest -q -p no:cacheprovider`
  from the worktree. List every existing test you changed and why.

## Stop and report

- An item needs more than the change it names (a new mechanism, a second condition at a decision
  point, a change to the cap rule, the campaign rule, the writer, migration 107, or lane R's lists).
- You are about to add a check, helper or tool nobody asked for.

## Working rules

- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- Never read, print, copy or list any `.env` file. Never start the bot or connect to Discord.
- No single command or wait longer than 4 minutes 30 seconds (timeout 270000 ms or less).
- Do not check or estimate the time to pace yourself; the item list is the bound.
- Python scripts go in files, not through a heredoc or standard input.
- Do not commit. Do not edit anything outside the worktree and your scratch folder.
- No rulebook wording anywhere.

## Report (your FINAL MESSAGE; start it with the line `REPORT LANE HA3`)

Per item Y1-Y6: reproduced or not (how), the repair in one or two lines, files and functions, the
pin and the planted mistake with its failing count. Then: existing tests changed and why; the suite
counts and seconds; anything stopped on or noticed and left alone; every denial.
