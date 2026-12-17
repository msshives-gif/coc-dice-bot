# Lane F: fix round for the creation-screen items (lane U) and specializations (lane S)

You are the builder for a fix round on a Discord dice bot (Call of Cthulhu 7e with a Pulp Cthulhu
ruleset; Python 3.12, discord.py, SQLite). Work area: `<repo>` (branch
main, HEAD 4c78718, clean tree; suite at HEAD: 740 passed, 3759 subtests).

Two independent reviews of commits ea36f54 and 4c78718 found the defects below. Read both reports in
full before editing; they carry file:line and reproduction steps:

- `docs/audit/reports/audit-ac-spec-substrate.md` (substrate lens; findings M1, M2, m1 to m5, notes)
- `docs/audit/reports/audit-ad2-gpt.md` (screens lens; findings M1 to M4, m1 to m7, notes)

Background, as claims to check and not as truth: `docs/audit/briefs/lane-s-specializations.md` (design
D1 to D12), `briefs/lane-u-creation-flow.md`, `mechanics-baseline-skill-keys.md` in the same folder. The Opus report section 3
lists writers and readers of skill keys the baseline missed; treat that list as part of the baseline.

Repair the class behind each finding, not only the reviewer's example. Before editing an item, write
its repair statement (class, invariant, authored source of truth, affected population, mechanism,
catching check) in your notes; it goes in your report.

## Items

F1. Archetype points on a specialization survive `set_archetype`.
    Invariant: whatever `archetype_skill_keys` allows for the hero under the new archetype keeps its
    archetype points; there is exactly one definition of "skills this archetype allows" and every
    writer uses it. (Opus M1: `cocbot/pulp/service.py` set_archetype / _drop_archetype_points use raw
    `expand_skills`.) Pin: re-taking the same archetype, changing only the core, and changing to
    another archetype that lists the same family all keep the points; changing to one that does not
    list it drops them and says so.

F2. A specialization definition exists only while something uses it.
    Invariants: (a) naming a specialization writes nothing until the pick or the points that use it
    are saved; a refused or abandoned naming leaves no row, and "Nothing was saved" is true;
    (b) when the last use of a specialization goes away (a pick replaced or cleared, points refunded
    or set to zero, a manual value removed, an investigator deleted), its definition, names and
    aliases are removed in the same transaction; a use is any row in any table that holds the key for
    any investigator (enumerate the tables from the Opus report section 3 and the schema; roll history
    keeps its text and does not count as a use); (c) the naming menu lists the rulebook suggestions
    first, then existing names, within Discord's 25 options; (d) the 200 limit counts live
    definitions. (Opus M2, GPT m6.) Mechanism: the naming screens carry (family, cleaned label) and
    call `ensure` inside the service call that saves the pick or points; one function in
    `cocbot/specializations.py` removes a definition that has no uses, called by every writer that
    can remove a use. Pin each of (a) to (d), including the interest form with unparseable points,
    Back from the archetype naming screen, and a rename French to German leaving no French row.

F3. The family's own skill never holds a trained value, by any writer, and a player can record a new
    specialization on a finished investigator.
    Invariant: no writer sets a family's own skill above its base: creation point forms (already),
    the sheet's Skill form, `/character skill`, `/character allocate`, any Keeper writer. Each
    refuses with the same message that tells the player to name it. `/character skill` and the Skill
    form accept a specialization written as the family name followed by the label in brackets, in
    either language's family name and with or without the space, and create the definition for that
    hero under F2's rule. Their autocomplete offers the hero's own specializations. Review notes a
    hero who already holds points or a value on a family's own skill (legacy rows) and says to name
    it. (GPT M1, Opus m1, Opus m5.) Pin every writer by name, both rulesets, draft and finished.

F4. One identity rule for specialization names, with bounded keys and clean labels.
    Invariants: (a) two labels are the same specialization exactly when their normal forms are equal;
    the normal form is NFKC, case-folded, with combining marks removed (any script), and runs of
    spaces and punctuation collapsed; write this rule once and use it for the key, for finding an
    existing definition, and for resolving a typed name; (b) the key is derived from the normal form
    alone: a readable ASCII slug when the normal form is ASCII letters, digits and single spaces,
    otherwise a fixed-length hash of the normal form; never a mixture that drops characters; every
    key is at most 64 characters; (c) a label is refused when it contains a control or format
    character (Unicode categories Cc, Cf, including zero-width and directional marks), when it has no
    letter or digit, when its stored form is longer than 24 characters after every transformation, or
    when any name or alias it would create, in either language, already belongs to another skill
    (for example Own or Foreign under Language); the refusal says why; (d) the stored label keeps the
    player's spelling apart from trimming and collapsing spaces; do not change its case in a way that
    can change its length; (e) `/check` and every other resolver find a specialization from any
    spelling with the same normal form, with either language's family name. (GPT M2, M3, m1; Opus
    m3, m4.) Pin with a table of authored pairs: same (French / FRENCH / Français / "ancient-greek"
    variants, a Greek word with and without accents, full-width Latin), different (two Chinese labels
    each followed by the digit 1, two mixed-script labels with the same Latin part), refused (each
    class in (c)), and the 24 Roman-numeral-eight characters case: either refused or a key within
    the bound, and every select value and autocomplete value in every screen at most 100 characters.

F5. A refund confirmation applies only what it showed.
    Invariant: when the player confirms a change that refunds points, the refund applied equals the
    refund displayed; if the saved state changed in between (another panel, another device), nothing
    is saved and the confirmation is shown again with the current numbers. Mechanism: the
    confirmation carries the expected picks and refund; the service call recomputes and compares
    inside its transaction. (GPT M4; the mechanism predates this change and is also in the live
    version.) Pin with the two-panel sequence from the report.

F6. Every family skill ticked in one multi-select is named.
    Invariant: ticking several family skills in one group leads through one naming screen per family
    skill, in order, and the saved group holds all of them (or the group stays unsaved if the player
    leaves part-way, with nothing written, per F2). (GPT m2.)

F7. Occupation catalogue issues that say a specialization was kept as the generic skill are removed
    where a named specialization now covers it (the reviewer counted 11 strings across 10 occupations
    in `data/occupations/occupations.json`; list every one you remove and every similar one you keep,
    with the reason). Other issue strings are out of scope.

F8. The Keeper's investigator detail screen shows the stored creation notes (lane U item U5), within
    the field limits, in the Keeper's language. (GPT m4.)

F9. Autocomplete and search are not crowded out by other players' specializations.
    Invariant: a search limit is applied after the rows the caller cannot use are excluded: other
    players' specializations never consume the limit; the hero's own are included. (Opus m2, GPT m5:
    `search_skills`, `characters_cog.py` skill autocomplete, `main.py` check autocomplete.)

F10. A specialization's display name is never re-cased or re-localized from its label.
    Invariant: every screen and message shows the same name for the same specialization in a given
    language; the family part follows the viewer's language, the label part is as stored. (GPT m7:
    "Lore (UFO)" shown as "Lore (Ufo)" in two places; `/check` title taking the family name's
    language from the label.) Find every place a display name is passed where a skill key is
    expected.

F11. "Finish unchecked" asks for confirmation under both rulesets (today only Pulp confirms; standard
    7e finishes on the first press). Same confirm label and behaviour for both.

F12. Docs: `docs/PULP.md` (the specializations section and section 7) and `docs/MANUAL_TESTING.md`
    describe the rules above in our own words: when a definition is created and removed, the identity
    rule, what names are refused, and these accepted limits: the 200 limit is checked without a lock
    across connections; the interest-management selector shows at most 25 skills (the general picker
    pages reach the rest); a bare domain name is accepted as a label; column alignment of the
    fixed-width table for wide characters.

Not in this round: anything about talents (another builder is working on talents in a separate
worktree: do not edit `data/pulp/talents.json`, `data/pulp/tables.json`, `cocbot/ui/pulp_text.py`,
`apps/discord_bot/pulp_cog.py`, `apps/discord_bot/roll_views.py`, `cocbot/ui/sheet_text.py` or the
body of the `/check` command in `apps/discord_bot/main.py` beyond what F3, F4, F9 and F10 need in
its autocomplete and name resolution; keep new i18n strings together in one block so a merge is easy).

## Working rules

- Work only in `<repo>`. Do not commit, push, pull, or switch branches; the dispatcher commits.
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
