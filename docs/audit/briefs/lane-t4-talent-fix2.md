# Lane T4: fix round for talent stage 2 (from its first two reviews)

You are the builder for a fix round on the talent work of a Discord dice bot (Call of Cthulhu 7e with
a Pulp Cthulhu ruleset; Python 3.12, discord.py, SQLite). Work area: the git worktree
`<talent-worktree>` (branch lane-t2 at e7dcc9d, clean; suite there: 856 passed, 7686 subtests). Other builders
work in other trees: read briefs and reports in
`docs/audit`, change nothing outside your area.

Read in full before editing (they carry file:line and reproductions):
- `reports/audit-aj-talents2-record.md`: M1, m1, m2, notes n1 to n4.
- `reports/audit-ak2-gpt.md`: M1, m1 to m7, notes n1 to n4.
- `reports/lane-t2-declare-apply.md`, `reports/lane-t3-talent-fix.md`, `briefs/lane-t2-declare-apply.md`: what was built and why.
- The book for rule questions: `<book-text>`
  (printed page = PDFPAGE n minus 1). No book text in the repository: our own words only.

Repair the class behind each finding. Before editing an item, write its repair statement (class,
invariant, authored source of truth, affected population, mechanism, catching check).

## Items

W1. No choice among outcomes after the dice are seen (Opus M1). A part whose `apply` lists two
    effects (the Keeper's-choice parts: Scary, Shadow, Handy) gets at most ONE button after the
    roll, and which effect it gives is fixed by facts that do not depend on the dice: the easier
    difficulty when the required difficulty is above Regular, otherwise the bonus die (when that
    one is impossible, no button). The other effect can only be named before the roll with the
    declare option. The manual line says this in one sentence and names only what is on offer.
    Record in docs/PULP.md as our reading (the book leaves the choice to the Keeper, p. 26).
    Pin: an authored census over every part with two or more effects, asserting that no roll
    message offers two effects of one part; and an exhaustive enumeration showing that with the
    single button the roller's best strategy (press or not, after seeing the dice) gives the same
    success chance as always pressing.

W2. A declared part keeps everything the table needs (GPT M1). On a roll made with a declared part
    that has no effect the bot applies, the part's own line (its text and its `how`) is still
    shown, under the manual tag, together with the declaration line. A part may carry `versus` (a
    number the talent's roll is judged against by hand; data, validated by the loader; Insane
    language carries 75): for a declared part with `versus`, the consequence line follows the
    roll's number against that value at the roll's required difficulty, not the skill's own target,
    and the line says which number was used. Other declared parts follow the roll as it stands.
    Pin the four rows of the reviewer's table and the constitution and sense-of-direction cases.

W3. Two parts of one talent are told apart wherever a player chooses between them (GPT m1): a part
    carries a short `label` in our own words, required by the loader whenever a talent has two or
    more parts with `apply` or `declare`; button labels, autocomplete names and the `/rolls` talent
    rows show it. Labels stay within 80 characters and autocomplete names within 100.

W4. "The Keeper applies it" only when the Keeper can (GPT m2): a manual line names the Keeper when
    the hero rolling is a participant of that campaign (the roll's Luck scope is the campaign, or
    the Pulp action resolves a campaign context), and the player otherwise, including a Keeper's or
    an outsider's personal hero in a campaign channel. One decision, used by every surface that
    stage 3's "who applies" line uses.

W5. The bot does not offer what it will refuse for a reason it already knows (GPT m3, Opus n3): the
    declare autocomplete and the manual "declare it" hints are left out when the rules in force are
    not Pulp, and a part that costs Luck is left out for a hero with no Luck scope in that channel.
    Not enough Luck, and a bonus die at the limit, are still offered and refused with their reason;
    say so in the docs.

W6. Every refusal from `/check`'s declare option follows the viewer's language, like the apply
    refusals do (GPT m4). A typed value echoed in a refusal is cut to a short length so the message
    stays inside Discord's limit (GPT n4).

W7. `/pulp talent_luck` finds a held talent by its key or by its display name in either language,
    for pulp and insane talents alike, before deciding what to say (GPT m5). Class: every command
    that takes a talent as typed text.

W8. A roll message edited after an apply, a Luck spend or a cancel carries no leftover text from an
    earlier step (GPT m6): every edit of the roll message sets its content as well as its embed and
    view.

W9. `/rolls` detail tags each talent row automatic or manual, like every other surface, and in
    bilingual mode says each thing once (GPT m7). Extend the walk test that asserts "no talent
    effect without a tag" to it.

W10. The Keeper's record tells the Keeper what happened (Opus m1, GPT n1): the campaign record of a
    private roll names any declared part (and that a consequence is the Keeper's to apply when the
    roll did not meet its difficulty); the record of a replacement names the part applied, says
    which roll it replaces, uses the same subject label as the roll it replaces, and carries the
    tag. Extend the Keeper-history walk test to these lines.

W11. Our own words everywhere in the Pulp data (Opus m2). Sweep every user-facing string in
    `data/pulp/*.json` (summaries of talents, insane talents, table entries, archetypes, and the
    part strings again) against the book text; reword every string that shares a run of seven or
    more words with it (the reviewer names the summaries of fast_load, handy, night_vision,
    beady_eye, the Insane language and Insane power entries, and the bout tables). Report the
    longest shared run left and where. Keep meanings exact; update tests that pin a changed phrase.

W12. Small hardening: the declaration's checks (talent held, part usable) run again inside the
    transaction that writes the roll (GPT n3); a test asserts no code writes `roll_talents` with a
    replacing insert (GPT n2).

W13. Docs: docs/PULP.md (the items above; section 7 gains: a replacement roll opens its own
    thirty-minute window; an apply follows the roll's stored rules even if the campaign's rules
    changed since; Luck paid for a talent away from a roll does not withhold the improvement
    check; a declared Insane language roll is judged against 75 for its consequence but the roll
    record and the improvement check follow the skill) and docs/MANUAL_TESTING.md.

Files other builders own, to keep the later merges clean: do not edit
`cocbot/specializations.py`, `apps/discord_bot/creation_views.py`,
`apps/discord_bot/characters_cog.py`, `cocbot/characters/service.py`, `cocbot/occupations/`,
`apps/discord_bot/views.py` beyond what W6 needs, or migrations other than 105 (105 is not live
and may be edited; do not create 106). Keep new i18n strings in one block; edit the strings of
earlier talent stages in place where an item changes their wording.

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
