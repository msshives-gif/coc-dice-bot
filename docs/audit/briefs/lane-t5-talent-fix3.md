# Lane T5: last small fix round on the talent work (from the closing checks of T4)

You are the builder for a small fix round on a Discord dice bot (Call of Cthulhu 7e with a Pulp
Cthulhu ruleset; Python 3.12, discord.py, SQLite). Work area: the git worktree
`<talent-worktree>` (branch lane-t2 at 2899f8c, clean; suite there: 878 passed, 8602 subtests). Other builders
work in other trees: read briefs and reports in
`docs/audit`, change nothing outside your area.

Read in full before editing: `reports/audit-al-talents2-closing-record.md` (F1, N1, N2, "also seen") and `reports/audit-am2-gpt.md`
(M1, m1, m2, n1 to n4). Background: `briefs/lane-t4-talent-fix2.md`, `reports/lane-t4-talent-fix2.md`. Book for rule questions:
`<book-text>` (printed page =
PDFPAGE n minus 1). No book text in the repository: our own words only.

Repair the class behind each finding; write a repair statement per item before editing.

## Items

Y1. The Keeper's history and the player's message agree (both reviewers' major). Class: a line
    that tells someone to act is judged on an earlier state of the roll. Invariant: the Keeper's
    record of a roll says a talent's consequence is the Keeper's to apply exactly when the player's
    message for the chain's current roll says so: after Luck turns the roll, after an applied
    effect replaces it, and for a part judged against its own number. A roll that was replaced
    says it was replaced and by which roll, and carries no instruction; the historical result
    stays visible as history. Mechanism: one decision (the function the player's message already
    uses) evaluated on the roll as it stands when the history is drawn. Pin: a walk over every
    declared part with a consequence x {no change, Luck turning it into a success, an applied
    effect that makes it succeed, Luck that leaves it failed} x English, Chinese, bilingual,
    through the real Keeper History screen, asserting the Keeper's line and the player's final
    message agree; and the three reproductions in the GPT report's table.

Y2. The same decision covers a consequence shown without a declaration (GPT n2): a part with its
    own number (`versus`) is judged against that number when its failure emphasis is decided,
    declared or not.

Y3. An applied line on the roll message names the part where a talent has more than one (GPT m1):
    use the part name everywhere a row of a labelled part is rendered; find every renderer of
    talent rows and check each.

Y4. The improvement line in `/rolls` detail says each thing once in bilingual mode and carries the
    tag when it names a talent (GPT m2).

Y5. Remove `skills_as_printed` from `data/pulp/occupations.json` and from the archetype data, from
    the loader and from the tests that assert it (replace those assertions with ones on the
    structured skill lists the bot actually uses). Nothing displays it, and it carries wording
    close to the book's, which the repository must not hold. List anything else in `data/` that
    holds a list or sentence "as printed" and remove it the same way, or report it if something
    reads it.

Y6. Small data and loader points: the Beady Eye summary keeps the condition that the shot is aimed
    (Opus N1; p. 25; our own words); the loader refuses a part label longer than 40 characters and
    a `versus` on a part that has an effect the bot applies (Opus "also seen").

Y7. Docs: docs/MANUAL_TESTING.md's talent checklist is consistent step to step (GPT n4);
    docs/PULP.md section 7 gains: a Keeper's or outsider's personal hero in a campaign channel is
    sent to use the personal commands elsewhere for talent actions that pay Luck (GPT n1); the
    talent table's append-only rule is enforced against update and delete, and no code replaces a
    row (Opus N2).

Files other builders own: do not edit `cocbot/specializations.py`,
`apps/discord_bot/creation_views.py`, `apps/discord_bot/characters_cog.py`,
`cocbot/characters/service.py`, `cocbot/occupations/service.py`, `apps/discord_bot/views.py`, or
migrations other than 105 (not live; edit only if an item needs it). Keep new i18n strings in one
block; edit earlier talent strings in place where an item changes their wording.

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
