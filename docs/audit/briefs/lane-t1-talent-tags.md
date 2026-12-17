# Lane T1: talent marking, stage 1 (parts data, automatic and manual tags on every surface)

You are the builder for stage 1 of the talent work on a Discord dice bot (Call of Cthulhu 7e with a
Pulp Cthulhu ruleset; Python 3.12, discord.py, SQLite). Work area: the git worktree
`<talent-worktree>` (branch lane-t at 4c78718). Another builder is fixing other things in the main clone
`<repo>`: read briefs and reports there, change nothing there.

## What the owner asked

"Can an agent check that all the talents are really wired into the bot to work mechanically during
play, clearly showing an automatic tag during play, or if they should not be, that the talent text is
available to the player during play with a manual tag? It is possible that there will be a manual and
automatic part, which should be flagged separately." Two reviewers then audited all 40 pulp talents
and all insane talents part by part. The owner has since decided: free situational talents get an
"apply" button on the roll message; talents with a cost or a risk are declared before the roll through
a `/check` option. Those two mechanisms are stage 2 (another builder, after you). Stage 1 builds the
data they stand on and the tags on every surface.

## Baseline (claims to challenge; verify what you rely on)

- `docs/audit/reports/audit-ai1-talents.md`: 59 parts for
  the 40 pulp talents plus the insane talents, findings F1 to F9, file:line of each mechanism.
- `docs/audit/reports/audit-ai2-gpt.md`: 134 parts
  (tables for Tables 3 to 6 and 12), findings T-01 to T-14, the strings in use today.
  Both were traced at ea36f54; line numbers may have moved by a few lines at 4c78718 (lane S changed
  `check_modifiers` so that a specialization matches through its family: keep that).
- The book is the authority for what each talent does: Pulp Cthulhu text extracted from the owner's
  copy at `<book-text>` (and
  `...-pypdf.txt`; pages separated by `=====PDFPAGE n=====`; printed page = n minus 1). Talent tables:
  printed pp. 24 to 26; insane talents pp. 77 to 79; Luck and improvement p. 62. Never copy book text
  into the repository: names, numbers, page references and summaries in our own words only.
- Not traced by either reviewer, so trace it yourself where you touch it and report it as a baseline
  gap: the creation Talents screen, the Keeper console's Pulp field, bilingual mode, the campaign
  `/pulp heal` path, the sheet's size budget.

## Items

T1. Parts are data, and the one source of truth.
    Every talent in `data/pulp/talents.json` and every entry of `insane_talents` in
    `data/pulp/tables.json` gets `parts`: an ordered list, one object per separately taggable effect:
    - `id`: unique within the talent.
    - `mode`: `auto` (the bot applies it), `manual` (the table applies it), or `creation` (it acts
      when the hero is made and has nothing to do in play).
    - `text`: that part alone, in our own words, one short sentence.
    - `on`: the moments it matters, from a closed list you define in the loader and validate:
      `check:<SUBJECT>` (a skill key, a characteristic, SAN or LUCK; a family skill covers its
      specializations), `talent_luck` (the Luck payment receipt), `wound`, `sanity_loss`, `heal`,
      `luck_recovery`, `talent_add`; empty when no bot moment exists (for example an initiative rule).
    - for a manual part on a check, the stage 2 fields, validated now and used only for wording now:
      `apply`: a list drawn from `bonus_die`, `easier` (one difficulty level easier), `drop_penalty`
      (one penalty die waived); two entries mean the Keeper chooses; `declare`: true when using it has
      a cost or a risk and so must be said before the roll (every insane talent's roll benefit; a
      benefit bought with Luck); `luck`: the Luck it costs, if any; `on_fail`: the consequence of a
      failed roll, in our own words, if any; `no_improvement`: true when a success through it earns
      no improvement check (book p. 62: successes made by spending Luck).
    - `how`: for a manual part with no `apply`, what the player does by hand, one short sentence.
    The loader (`cocbot/pulp/data.py`) exposes parts; the old `bonus_die` and `reminder` lists are
    derived from parts (auto and manual parts with `check:` moments) so current callers keep
    working, and are removed from the JSON; `summary`, `luck_cost`, `page` stay. The values in
    `effects` that code hardcodes today (`healing_per_day`, `luck_recovery_bonus`, `sanity_luck`;
    Opus report, notes) are read from the data or removed from it: one source.
    `data.validate` refuses: an unknown mode, moment, apply or subject; a manual part with neither
    `apply` nor `how`; `declare` without `apply`; a talent with no parts.
    Coverage: every row of the GPT report's tables for Tables 3 to 6 and 12 maps to a part or to a
    merge you list with its reason; the ten rule details its finding T-06 calls missing are each
    checked against the book and, where the book has them, written into a part in our own words.
    Readings to keep: Photographic Memory's die stays automatic on EDU and Know (an EDU roll is a
    Know roll; record it in docs/PULP.md as our reading); Quick Healer plus Medicine as documented.

T2. Two tags, used everywhere a talent's effect is shown in play.
    Two catalogue strings (English and Chinese), one for "the bot did this" and one for "yours to
    apply", each a short word with one emoji, used as the start of every in-play talent line; a
    mixed talent shows one line per part, each with its own tag. Surfaces, each built from parts:
    a. `/check`: the automatic die line; manual lines for the manual parts on that subject, saying
       the bot has not applied it (stage 2 will add how to apply). This includes `/check SAN`
       (Hardened; Resilient pointing to `/pulp sanity`) and the roll's Luck re-render path, which
       must keep the lines.
    b. `/pulp talent_luck`: the confirmation says which part the bot will do (take the Luck) and
       which part stays with the player; the receipt has one automatic line (Luck a - b = c) and one
       manual line per manual part with its `how`. Refusing a talent with no fixed cost names the
       command that does use it when there is one (Resilient: `/pulp sanity`).
    c. `/pulp wound`: manual lines for every held part with the `wound` moment.
    d. `/pulp sanity`, `/pulp heal`, `/pulp recover` and the Keeper's Luck recovery table: the
       existing automatic effects (Resilient's Luck and reduction, Quick Healer, Lucky) carry the
       automatic tag; the existing "the bot does not change SAN" and "the Keeper applies hit points"
       lines carry the manual tag.
    e. Adding a talent after creation: the receipt tags what the bot changed, and when Mythos
       Knowledge lowers current Sanity it says so with the numbers (GPT T-07, Opus F8).
    f. `/pulp talents`: each talent listed part by part with its tag (and a third, plain marker for
       creation parts), plus the command or option that uses it.
    g. The sheet: each talent line shows which tags its parts carry, within the sheet's size budget
       (measure it; the list already truncates).
    Invariant: no surface shows a talent effect in play without one of the two tags; pin it with a
    test that walks every talent and every moment in both languages and in bilingual mode.

T3. Insane talents show at their moment. `check_modifiers` no longer drops them: a held insane
    talent's parts appear as manual lines on the matching check, wound or other moment, with the
    benefit and its `on_fail` consequence; after a failed roll on that subject the consequence line
    is the one emphasised, worded as applying if the player had invoked the talent. No automatic dice
    for insane talents.

T4. `talents:false` on `/check` turns off the automatic dice only: the lines still show, and an
    automatic part that was not added says it was not added because the player turned talent dice
    off, under the manual tag.

T5. At the bonus-dice limit, a talent die that could not be added gets one line saying it was not
    added and why (today: "added automatically" followed by "adds no more").

T6. Sharp Witted: the die is automatic on a check typed as INT and absent on a check typed as Idea
    (no "may apply" line there). If the check plan cannot tell the two apart without a second
    mechanism in `check_target`, stop and report; do not build around it.

T7. Docs: `docs/PULP.md` gives each talent's status part by part in our own words and adds to
    section 7: a table result that suspends talents (Amnesia) is not enforced, the Keeper asks for
    `talents:false`; the Keeper-approved psychic attack option that replaces a hero's talents is
    not offered. `docs/MANUAL_TESTING.md` gets a short talents section.

Not in stage 1 (stage 2 builds them on your data; do not start them): apply buttons on the roll
message, the declare-before-rolling option on `/check`, storing talent attribution on the roll
record, `/rolls` history naming talents, withholding the improvement check for a declared
Luck-bought die. Do not edit `apps/discord_bot/roll_views.py` beyond keeping the talent lines intact,
and do not add a migration.

Files the other builder owns in the main clone, to keep the later merge clean: in this worktree avoid
editing `cocbot/specializations.py`, `apps/discord_bot/creation_views.py`,
`apps/discord_bot/characters_cog.py`, `cocbot/characters/service.py`, `cocbot/db/repo_skill_defs.py`,
`data/occupations/`, and the autocomplete function of `/check` in `apps/discord_bot/main.py`. In
`cocbot/i18n.py` keep your new strings together in one block; in `docs/PULP.md` edit only the talent
parts and section 7 entries named above.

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
