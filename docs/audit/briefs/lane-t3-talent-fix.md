# Lane T3: talent marking, fix round from the two closing reviews

You are the builder for a fix round on the talent work of a Discord dice bot (Call of Cthulhu 7e with
a Pulp Cthulhu ruleset; Python 3.12, discord.py, SQLite). Work area: the git worktree
`<talent-worktree>` (branch lane-t2 at c6fcb0c, clean; suite there: 821 passed, 5587 subtests). Another builder
is fixing specialization items in the main clone `<repo>`: read briefs
and reports there, change nothing there.

Two reviewers read stage 1 (parts data and tags). Stage 2 (declare option, apply buttons, the
`roll_talents` table, migration 105) was built after their review and is in your tree. Read in full,
in `docs/audit`:

- `reports/audit-af2-gpt.md`: findings T-M1, T-M2, T-M3, T-m1 to T-m5 and the notes (the F- findings are
  another lane's).
- `reports/audit-ae-closing-data.md`: notes n5 to n10 (m1 to m4 and n1 to n4 are another lane's).
- `reports/lane-t1-talent-tags.md` and `reports/lane-t2-declare-apply.md`: what the two stages built, their choices and their
  UNCOVERED lists. `mechanics-baseline-rolls.md`: the roll lifecycle (traced before stage 2).
- The book, the authority for what a talent does:
  `<book-text>` (printed page =
  PDFPAGE n minus 1; talents pp. 24 to 26, insane talents pp. 77 to 79, Luck p. 62). No book text in
  the repository: our own words only.

Repair the class behind each finding. Before editing an item, write its repair statement (class,
invariant, authored source of truth, affected population, mechanism, catching check).

## Items

V1. A talent award reports the Sanity the player will actually roll against (GPT T-M1, Opus n5).
    Invariant: after adding a talent that lowers maximum Sanity, the receipt states the effective
    current Sanity before and after as the sheet shows it in the context where the command ran: the
    personal sheet's effective value (including a hero whose Sanity was never edited after
    creation), and, when the command runs for a hero in a campaign, that campaign's effective
    value. It never says "no change" when the value the player rolls against changed. Pin both
    reproductions from the report.

V2. A manual part of a talent with a fixed Luck cost says so wherever it is shown outside the
    payment receipt (GPT T-M2): the cost and `/pulp talent_luck`. Class: every surface that shows
    such a part (wound lines, check lines, the list). After the payment, the receipt stays as it is.

V3. Moments match the book (GPT T-M3, Opus n7). The closed list of moments gains one meaning "any
    skill check". Insane recall shows on EDU, on Know and on any skill check; Hardened also shows at
    the sanity-loss command. Go through every part once against the book for a moment that is
    narrower than the book and list what you changed and what you left.

V4. A risky benefit the bot cannot apply can still be declared (Opus n6). `declare` is allowed on a
    manual part with no `apply` (today refused by the loader). Insane constitution's roll, Insane
    language's roll and Insane sense of direction's Luck roll carry it. Declaring such a part with
    the `/check` option adds nothing to the dice, records a declared row with no effect (migration
    105 is not live and may be edited to allow it), and on a roll that does not meet its required
    difficulty shows the part's consequence for the Keeper, as stage 2 does for parts with an
    effect. The autocomplete lists them.

V5. Insane language's line no longer sends the player to a roll that loses the context (GPT T-M3):
    it says plainly that the bot does not change the target, what number to roll against, to
    declare it so the consequence is shown on a failure, and who applies the rest.

V6. Tags on the remaining play surfaces that show a talent's effect (GPT T-m1): the results of the
    random talent tables and of the insane talent table (show the talent's parts with their tags,
    not an untagged summary), the campaign sanity confirmation, and the Keeper's history and
    recent-changes lines for talent actions. `/pulp reference` topics stay as they are (general
    rules, by definition not automated); say so in docs/PULP.md. Extend the walk test that asserts
    "no talent effect without a tag" to these surfaces and to every line stage 2 added (declared,
    applied, no room, the Keeper's consequence line), in English, Chinese and bilingual mode.

V7. A manual instruction names who applies it (GPT T-m3). Where a manual part's `how` or text tells
    someone to change magic points, Sanity, hit points or Luck, the line shown for a hero in a
    campaign names the Keeper, and the line shown outside a campaign names the player; one
    mechanism for all such parts (the existing sanity and healing lines already do this: reuse
    their way of deciding).

V8. `/pulp talent_luck` with a held insane talent answers that the talent has no fixed Luck cost,
    not that the hero lacks it (GPT T-m4). Class: every command that looks a held talent up in the
    pulp-only list.

V9. `/pulp talents` never starts a message with a part line whose talent heading is in the previous
    message (GPT T-m5): split between talents; a single talent too long for one message repeats its
    heading.

V10. The failure emphasis follows the roll as it stands (GPT note; stage 1 UNCOVERED): after Luck
    turns a failed roll into a success, the re-rendered message no longer says in bold that the
    roll failed. Lines that depend on the outcome are worked out from the roll each time the
    message is built.

V11. Part texts in our own words (Opus n9). Reword every part text that shares a run of seven or
    more words with the book; the reviewer names fast_load.load, beady_eye.small, handy.repair,
    night_vision.shoot, Insane power's on_fail and the "Something goes wrong; the Keeper picks"
    openers. Run your own comparison over all part texts, `how` and `on_fail` strings against the
    book text and report the longest shared run left (skill and characteristic names excepted).

V12. Two ties that both stage builders left UNCOVERED: a test that the "Talents in play" table in
    docs/PULP.md agrees with the data row for row; and a test that a number a part text states and
    an `effects` value holds (Quick Healer's rate, Lucky's die) cannot disagree.

V13. Docs: docs/PULP.md (what changed above; section 7: a campaign's stored Sanity can sit above a
    lowered maximum while every read is capped; Iron Liver's Luck payment is not linked to a roll, so
    the improvement rule is not applied to it) and docs/MANUAL_TESTING.md.

Files to leave alone so the later merge stays clean: `cocbot/specializations.py`,
`apps/discord_bot/creation_views.py`, `apps/discord_bot/characters_cog.py`,
`cocbot/characters/service.py`, `cocbot/characters/check_target.py` title code, `cocbot/occupations/`,
`cocbot/db/repo_skill_defs.py`, `data/occupations/`, `data/sql/104_specializations.sql`. In
`cocbot/i18n.py` keep new strings in one block; edit stage 1 and stage 2 strings in place where an
item changes their wording.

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
