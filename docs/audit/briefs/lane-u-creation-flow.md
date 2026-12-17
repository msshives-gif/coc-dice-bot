# Build lane U: creation-flow UI fixes (five items)

Working directory: <repo> (git repository, branch main, HEAD e43450b,
clean tree; Git Bash syntax). A Discord dice bot for Call of Cthulhu 7e with a Pulp Cthulhu ruleset.
Read `AGENTS.md` first (rules that are easy to break). The owner (the Keeper) tried the live bot on
his phone tonight; these five items come from what he hit. Each item is done whole or left untouched;
do them in order.

## Facts you may rely on (claims to challenge; verify before building on them)

- F1 `/character create` (apps/discord_bot/characters_cog.py:103) opens `BioModal`
  (apps/discord_bot/views.py); on submit a new investigator is shown on the sheet editor
  (`render_panel` / `EditorView`) with `created_message`. `/character creation` (cog :248) calls
  `open_creation` (apps/discord_bot/creation_views.py), which renders the step the hero is at
  (`render_step`; for a Pulp hero `pulp_next_step` in pulp_creation_views.py: archetype,
  characteristics, talents, then occupation steps). For a standard 7e investigator with no
  characteristics `render_step` raises "enter_chars_first": characteristics are rolled or typed on the
  sheet editor.
- F2 `EditorView` (views.py) lays out its buttons with decorators in rows 0-3; several labels are
  fixed English strings, others come from `cocbot/i18n.py`. Tests reach buttons by attribute name
  (`panel.roll_button`, `arrange_button`, `archetype_button`, ...) and assert some labels.
- F3 The Choices step (`_choices_step`, `ChoicesStepView` in creation_views.py) keeps ticks as an
  unsaved draft until **Save choices**; `preview_slot_picks` reports occupation points that a change
  would refund; `save_group` saves and moves on. Every creation screen's footer is `footer_saves`
  ("Changes save immediately ...") from `_base_embed`.
- F4 Review (`_review_step` in creation_views.py, `review_text` in cocbot/ui/creation_text.py) shows
  errors ("Must fix before finishing") or the green `review_ok` line, then `check.warnings` as
  "Notes". Warnings are `Msg` objects (cocbot/i18n.py: a str with `.code` and `.params`). Finishing
  goes through `InvestigatorService.finalize` (cocbot/characters/service.py) from `ReviewStepView`.
- F5 The finished sheet is built by `build_sheet_embed` / cocbot/ui/sheet_text.py and
  `sheet_embed` in views.py (which also serves the campaign view of a sheet).
- F6 Migrations: data/sql, numbered; upstream owns numbers below 100, this fork 100 and up; 100 to 102
  exist and are applied on the live database (never edit them). Three tests list migration names
  (tests/test_occupations.py, tests/test_pulp_storage.py, tests/test_arrangement.py).
- F7 Every user-facing string lives in cocbot/i18n.py in English and Chinese; an English-language
  user must see no Chinese (tests/test_hidden_and_english.py scans sources and strings for CJK).

## Items

**U1. `/character create` goes into the guided flow.** For a new Pulp hero, after the form is
submitted show the first creation step (the Archetype step) with the created message as its content,
not the sheet editor. A standard 7e investigator still lands on the sheet editor (its first step,
characteristics, lives there). The sheet stays reachable from the step menu ("Sheet"). The created
message must still say which rules the investigator uses.

**U2. Sheet editor buttons that fit a phone.** On a phone the current labels are cut off
("Roll cha...", "S...", "Pulp o...", "STR·CON·SIZ·D...") and the creation steps are scattered among
buttons a player should not press. Re-lay the draft sheet's buttons so that the creation path comes
first, in order, and every label is short (aim for 14 characters or fewer, never more than 20):
  - row 0, the creation path: Pulp: Archetype, Roll, Rearrange (only when offered, as now), Talents,
    Occupation & skills. Standard 7e: Roll, Rearrange (when offered), Occupation & skills.
  - row 1, typing by hand: Bio, STR-APP (the five-field form), INT-Luck, Skill, HP·MP·SAN.
  - row 2: Make active, Rules (7e drafts) or Pulp options, Finish basic, Archive.
  Keep every existing behaviour, confirmation step, disabled state and attribute name; keep emoji. A
  finished or archived investigator keeps the buttons it has now (relabelled the same way). Labels
  follow the display language as they do now; add i18n entries where a fixed English label needs a
  Chinese one only if the string is already in i18n (do not translate upstream's fixed English labels
  in this lane).

**U3. Occupation choices save themselves.** When ticks complete a group (the group's full number of
choices) and saving them would refund no occupation points, save at once and move on exactly as
**Save choices** does, with the "saved" message. Keep the draft-then-confirm step only when the change
would refund points (show the refund lines and require **Save choices**), and for a partial group
(fewer ticks than the group needs: **Save choices** still saves a partial group, as now). On the
Choices step the footer must not say changes save immediately when a draft is pending; give that step
a footer that is true ("A complete group is saved at once ...").

**U4. Review does not show a green tick over warnings.** When there are no errors but there are
warnings, replace the green `review_ok` line with an amber one that says the hero passes the checked
rules with N notes for the Keeper. No warnings: green, as now. Errors: unchanged.

**U5. Warnings travel with the finished character.** When a creation-validated investigator is
finished from Review, store the warnings outstanding at that moment, except notes about unspent
points, and show them on the sheet as a field "Keeper notes (from creation)" for the owner and in the
campaign view, in the viewer's language. Store what is needed to render them in any language (message
code and parameters), in a new nullable column on `investigators` added by migration
`103_creation_notes.sql` (additive only). A sheet with no notes shows no field. The field respects
Discord's 1024-character field limit (end with a count of notes not shown). Reopening a finished
investigator must show the same notes.

## Tests and docs

- For each item: tests that fail before your change and pass after, driving the real views with
  mocked interactions as tests/test_discord_layer.py, tests/test_skills_panel.py and
  tests/test_arrangement.py do. Put new tests in `tests/test_creation_flow_ui.py`. Expected values are
  written by hand from this brief, not rebuilt from the code under test.
- Update existing tests whose expectations legitimately change (button labels, the screen
  `/character create` returns, migration name lists) and say which in your report.
- Check Discord's limits on every screen you change: 5 rows, 5 buttons per row, a select alone on its
  row, 80-character button labels, 2000-character messages, 6000-character embeds, 1024 per field.
  `check_view_limits` and `check_embed_limits` in tests/test_pulp_discord_creation.py do this.
- Full suite before you report: `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider` (about
  110 seconds; 700 passed, 3523 subtests at e43450b). It must pass.
- Docs: README.md (the Investigators section) and docs/MANUAL_TESTING.md where they describe what you
  changed; docs/PULP.md section 7 for any limit you accept. No rulebook text anywhere.

## Stop and report instead of continuing when

- an item needs a mechanism this brief did not name (a new table beyond the one column, a background
  task, a change to how interactions are answered);
- a fix needs a second condition at the same decision point, or reopens something you already closed;
- you are about to add a check, helper or tool nobody asked for;
- a tool you need is denied.

## Report (required fields)

1. `baseline`: the facts above you relied on (by ID) and any you found wrong, with file:line.
2. `baseline gaps`: mechanics you needed that are not above, traced with file:line.
3. Per item: done / not done, the files and functions changed, the tests that pin it (names), and
   anything you decided that the brief left open.
4. `verification`: the exact suite result line; which new tests you saw fail before the change.
5. `UNCOVERED`: claims no test reaches.
6. Every denial, and every long-running job (what, how long, why it could not be split).

## Working rules

- Do not commit, do not push, do not start the bot (`run-bot.cmd`, entry points under `apps/`), do not
  read, print or list any `.env` file. Leave your work uncommitted in the working tree.
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout of
  270000 ms or less. A job that truly needs longer is started in the background and polled in calls
  of 4:30 or less, and reported. Do not check or estimate the clock to pace yourself; the work is
  bounded by this scope.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything destructive
  or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure
  which: treat it as access. List every denial in your report.
- Working files are CRLF on this Windows clone (git autocrlf); keep each file's existing line endings.
