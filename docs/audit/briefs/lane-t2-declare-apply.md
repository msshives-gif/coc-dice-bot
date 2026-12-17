# Lane T2: talent marking, stage 2 (declare before the roll, apply after it, talents in roll history)

You are the builder for stage 2 of the talent work on a Discord dice bot (Call of Cthulhu 7e with a
Pulp Cthulhu ruleset; Python 3.12, discord.py, SQLite). Work area: the git worktree
`<talent-worktree>` (branch lane-t2 at 4dd6adc; suite there: 792 passed, 5373 subtests). Other agents are
reviewing a frozen copy and a fix builder may later work in the main clone
`<repo>`: read briefs and reports there, change nothing there.

## What the owner decided

Every talent effect in play is tagged automatic or manual (stage 1, built). Now: "You should have the
apply buttons": a free talent whose effect depends on the situation can be applied to a roll after it
is made, with a button on the roll message. A talent with a cost or a risk (a benefit bought with
Luck; every insane talent's roll benefit) is declared before the roll through an option on `/check`:
the book gives no timing for either (pp. 26, 77), so this is recorded as our reading.

## Baseline (claims to challenge; verify what you rely on)

- `docs/audit/mechanics-baseline-rolls.md`: the
  roll lifecycle traced at 4c78718 (sections A to J, who-writes-what, UNKNOWNS). Facts that shape
  this design: the roll row is immutable after insert except the one Luck update (B3, B5);
  `roll_events` allows only kind luck_spent (B7); upstream owns migrations below 100 and those two
  tables must not be altered; talent lines live only in view memory (A17, C8); the improvement check
  is computed on read from the roll (F1, F4, F5); a new `/check` option must go last because tests
  call the callback positionally (A1); any later roll by the same hero ends Luck on earlier rolls
  (D12); roll views are not persistent and stop after 30 minutes or a restart (C7, C8); the two
  idempotency patterns (B11, section I).
- `reports/lane-t1-talent-tags.md` in the same folder: what stage 1 built (the parts data with `apply`,
  `declare`, `luck`, `on_fail`, `no_improvement`; `rules.check_parts`; `pulp_text.talent_check_lines`;
  the tag strings; item T6 left undone and why). Stage 1 changed `/check` in
  `apps/discord_bot/main.py` after the baseline was traced: re-trace what you touch.
- The book for rule questions: `<book-text>`
  (printed page = PDFPAGE n minus 1). No book text in the repository.

## Items

U1. Storage: migration `105_roll_talents.sql`, one new append-only table (no update, no delete,
    like `roll_events`): which talent part touched which roll and how. Columns to cover: roll id,
    talent key, part id, how (`auto`, `declared`, `applied`), effect (`bonus_die`, `easier`,
    `drop_penalty`, or none), Luck cost paid, the roll this roll replaces (set only on an applied
    row), actor, request id (unique when set), created at. Upstream's `rolls` and `roll_events` are
    not altered. Add 105 to the migration lists the tests keep.

U2. Automatic and declared effects are recorded with the roll, in the roll's transaction. The roll
    message, its re-render after a Luck spend, and `/rolls` read the automatic, declared and applied
    lines from this table, not from view memory. Manual lines for parts not applied are still worked
    out when the message is built.

U3. Declare before the roll: a new last option on `/check` (autocomplete: the hero's held parts
    that have `apply`, for the subject typed when it resolves; both declare-only parts and free
    ones). In one transaction with the roll: the part's Luck cost is paid by the same writer
    `/pulp talent_luck` uses (pulp events, personal or campaign Luck as that writer decides,
    idempotent by the interaction id); the effect is applied to the roll being made (a bonus die
    added to the net count within the bot's limit; a penalty die waived only if one was given; the
    required difficulty one step easier only above Regular; a Keeper's-choice part needs the choice
    in the option); the roll and its talent row are written. Refusals, each with its own message and
    nothing written or spent: talent not held, part not usable on this subject, effect impossible on
    this roll, not enough Luck, the campaign's rules not Pulp. A roll with a part marked
    `no_improvement` earns no improvement check (the one function that decides it learns this from
    the talent rows). When a roll made with a declared part that has `on_fail` does not meet its
    required difficulty, its consequence line is shown under the manual tag, worded as the Keeper's
    to apply; when it succeeds no consequence line is shown. The automatic talent die rule stays as
    it is (at most one automatic talent die); a declared or applied effect is in addition, within
    the limit of five; record that in docs/PULP.md as our reading.

U4. Apply after the roll, for manual parts that have `apply` and are not `declare`. Because the roll
    row cannot change, applying writes a NEW roll row copied from the old one (same hero, subject,
    target, rules snapshot, visibility, campaign) with the changed dice or difficulty, and a talent
    row on the new roll that names the roll it replaces:
    - `bonus_die`: when the old net count is zero or more, one more tens die is rolled and appended
      (refused at the limit); when it is negative, the last tens die is dropped;
    - `drop_penalty`: only when the old net count is negative; the last tens die is dropped;
    - `easier`: the required difficulty one step down, only above Regular; dice unchanged.
    The result and level of the new row follow from its dice by the same functions a fresh roll uses.
    Conditions, each a refusal with its own message and nothing written: the presser is the roll's
    owner; the roll is that hero's latest; it is inside the 30-minute window; no Luck has been spent
    on it; it has not already been replaced; the hero holds the part; the part has not already been
    used in this chain of rolls; the effect is possible. Idempotent by the button press's
    interaction id. A private campaign roll gets the same Keeper record a fresh roll gets. A
    replaced roll earns no improvement check and is shown as replaced in `/rolls`; Luck can then be
    spent on the new roll under the existing rules. Pin the dice arithmetic with an authored table
    (every case of net count -2 to +2 against each effect) and show by exhaustive enumeration that
    rolling then applying a bonus die gives the same distribution as rolling with it.

U5. Buttons: the roll message carries one view holding the Luck button (when eligible, as today) and
    one button per applicable part from U4 (a Keeper's-choice part offers each effect that is
    possible; labels within 80 characters, at most 5 rows of 5; when more parts apply than fit, the
    rest stay as manual lines that say to declare them with the option next time). After an apply
    the message is re-rendered for the new roll: the applied line under the automatic tag naming
    who applied it, the remaining manual lines, and a rebuilt view. Stage 1's manual lines change
    wording to match: a part with a button says to press it if it applies; a declare part names the
    `/check` option; a part with neither keeps its `how`.

U6. `/rolls`: the detail screen lists the roll's talent rows (automatic, declared, applied, Luck
    paid) and, for a replaced roll or a replacement, the link to the other roll; the improvement
    line follows U3 and U4.

U7. Sharp Witted (stage 1's T6, stopped for want of a named mechanism; this is the mechanism):
    `CheckTarget` gains one field holding the canonical alias the typed text matched when that alias
    is a named roll on a characteristic (`idea` for INT, `know` for EDU; empty otherwise). A part
    may carry `except` (a list of such aliases) in the data, validated by the loader. Sharp Witted's
    die becomes an automatic part on `check:INT` with `except: ["idea"]`: added on a check typed as
    INT, and no line at all on a check typed as Idea. Photographic Memory is unchanged.

U8. Docs: docs/PULP.md "Talents in play" (how to declare, how to apply, what is recorded, the
    readings above, Master of Disguise and insane talents as declare-first with the book silent on
    timing) and section 7 (buttons stop after 30 minutes or a restart; an applied effect cannot be
    undone; Luck spent before applying blocks applying); docs/ROLLS.md where it describes the roll
    record and improvement checks; docs/MANUAL_TESTING.md.

Not in this lane: after-the-roll use of a part that costs Luck; damage rolls; chases and initiative;
persistent views. Files to leave alone so the later merge stays clean: `cocbot/specializations.py`,
`apps/discord_bot/creation_views.py`, `apps/discord_bot/characters_cog.py`,
`cocbot/characters/service.py`, `cocbot/occupations/`, `data/occupations/`. In `cocbot/i18n.py` keep
new strings in one block; edit stage 1's strings in place only where U5 changes their wording.

## Working rules

- Work only in `<talent-worktree>`. Do not commit, push, pull, or switch branches; the dispatcher commits.
  Do not start the bot (`run-bot.cmd`, entry points under `apps/`), do not connect to Discord, do
  not read, print or list any `.env` file.
- Python: `<repo>/.venv/Scripts/python.exe`, run with your work area as
  the working directory; pytest with `-p no:cacheprovider`. Run single test files while you work. The
  full suite takes about 130 seconds: run it once at the end with an explicit timeout of 270000 ms;
  the dispatcher runs it again.
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout. Start
  anything longer detached with a log and poll it; report any such job (what, how long, why it could
  not be split). Do not check or estimate the clock to pace yourself; the work is bounded by the item
  list: each item is done whole or left untouched and named in your report.
- Stop and report, without building around it, when: an item needs a mechanism this brief did not
  name; a fix needs a second condition at a decision point you already changed, or reopens something
  an earlier item closed; you are about to add a check, helper or tool nobody asked for.
- Repository rules (AGENTS.md in the work area): no rulebook text anywhere (names, numbers, page
  references and summaries in our own words only); every user-facing string in `cocbot/i18n.py` in
  English and Chinese; migrations 100 to 102 are live and must not be edited (103 and 104 are not yet
  live and may be edited); `pulp_events` is append-only and Pulp actions are idempotent by request
  id; keep changes to upstream's files small. Scratch copies and scripts go in
  `<scratch>/<your-own-folder>`, never in the work area.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything destructive
  or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure
  which: treat it as access. List every denial in your report.

## Report (your final message)

1. baseline: path and what you relied on. 2. baseline gaps you traced (file:line). 3. Each item: done
/ not done, the repair statement you worked to (class, invariant, mechanism), files, and the tests
that pin it. 4. Fail-before / pass-after evidence: for each item, the planted violation or the old
code against the new test, run in a scratch copy, with result lines. 5. Existing tests you changed and
why each change is legitimate. 6. The final full-suite result line. 7. UNCOVERED: claims no test
reaches. 8. Choices you made where the brief was silent. 9. Denials and long jobs.
