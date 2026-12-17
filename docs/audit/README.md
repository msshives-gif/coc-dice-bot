# Pulp Cthulhu work: briefs, reports and review trail

How the Pulp Cthulhu support in this fork was built and checked. The rules checklist itself is [`docs/PULP.md`](../PULP.md); its section 7 lists the known limits.

## What is here

- `mechanics-baseline.md`: how the upstream bot worked at commit 28dc1fe, written before any change, as the baseline the builders and reviewers worked from.
- `briefs/`: the instructions each builder (`lane-*`) and reviewer (`audit-*`) was given.
- `reports/`: what each of them reported, and the consolidated review threads (`fix-round-1.md`, `fix-round-2.md`, `fix-round-3.md`) that turned review findings into fix lists.
- `tools/compare_transcriptions.py` and `reports/transcription-diff.txt`: the comparison of two independent transcriptions of the book's tables (archetypes, talents, occupations).

## Order of work

| Stage | Commits | Briefs and reports |
|---|---|---|
| Data tables, checked against a second, independent transcription | 28dc1fe..e76a44e | `lane-a-data`, `lane-x-independent-transcription`, `transcription-diff.txt` |
| Engine and storage | 28dc1fe..e76a44e | `lane-b1-engine`, `lane-b1-finish` |
| Services (creation, table actions) | e76a44e..0f0aeaf | `lane-b2-services` (report `lane-b2`) |
| Review round 1 (rules, code, general) | on 28dc1fe..0f0aeaf | `audit-r1-rules`, `audit-r2-code`, `audit-r3-gpt`, thread `fix-round-1` |
| Discord screens, fix round 1, integration | 0f0aeaf..5ed0fd5 | `lane-c1-creation-ui`, `lane-c2-play-ui`, `lane-fix1`, `lane-int` |
| Review round 2 | on 0f0aeaf..5ed0fd5 | `audit-s1-fixes`, `audit-s2-discord`, `audit-s3-gpt`, thread `fix-round-2` |
| Closing fix round | 5ed0fd5..d6057d1 | `lane-fix2` |
| Closing read | on 5ed0fd5..d6057d1 | `audit-t1-closing`, `audit-t2-gpt`, thread `fix-round-3` |
| Fix round 3 and its confirmation | d6057d1..c8a33ea | `lane-fix3`, `audit-u1-confirm`, `audit-u2-gpt` |
| Hidden rolls and English-only menus (not Pulp rules) | the commit after 37a3b10 | briefs `audit-v-hidden-english`, `audit-w-closing`; report `audit-v2-gpt`; thread `review-hidden-english` |
| Rearranging rolled characteristics (the owner's house rule, both rulesets) | the commit after 05856cb | briefs `audit-x-rearrange`, `audit-y-rearrange-closing`; report `audit-x2-gpt`; thread `review-rearrange` |
| A play-through of character creation checked against both books (seven characters) | fdf81a5, fixes in the commit after | brief `playthrough-creation`; report `playthrough-astra` |
| The skills panel on the creation screens, and the point forms' labels and modes | the commit after 5b348d8 | briefs `audit-z-skills-panel`, `audit-aa-skills-panel-closing`, `audit-ab-point-forms-confirm`; reports `audit-z2-gpt`, `audit-aa2-gpt`; thread `review-skills-panel` |
| Creation flow on the screens (create opens the guided steps, phone-sized sheet buttons, choices that save themselves, Keeper notes), and named skill specializations (Language, Pilot, Survival, Lore) | ea36f54, 4c78718 | briefs `lane-u-creation-flow`, `lane-s-specializations`, `audit-ac-spec-substrate`, `audit-ad-spec-screens`; reports `lane-s-specializations`, `audit-ac-spec-substrate`, `audit-ad2-gpt`; trace `mechanics-baseline-skill-keys` |
| First fix round for both, and its closing review | 03e19db | briefs `lane-f-spec-fix`, `audit-ae-closing-data`, `audit-af-closing-play`; reports `lane-f-spec-fix`, `audit-ae-closing-data`, `audit-af2-gpt` |
| Second fix round and its closing check | e504c27 | briefs `lane-g-spec-fix2`, `audit-ag-closing-data`, `audit-ah-closing-screens`; reports `lane-g-spec-fix2`, `audit-ag-closing-data`, `audit-ah2-gpt` |
| Talents in play: an audit of every talent part by part, then parts as data with an automatic or manual tag on every play surface | audit on ea36f54; built in 5c5ece4 | briefs `audit-ai-talents`, `lane-t1-talent-tags`; reports `audit-ai1-talents`, `audit-ai2-gpt`, `lane-t1-talent-tags`; reviewed in `audit-ae-closing-data` and `audit-af2-gpt` |
| Talents in play, stage 2: declaring a talent before the roll, applying one after it, talents in roll history; three fix rounds and their reviews | c6fcb0c, 3a5d661, 2899f8c, 199880e and the commit after | briefs `trace-rolls`, `lane-t2-declare-apply`, `lane-t3-talent-fix`, `audit-aj-talents2-record`, `audit-ak-talents2-play`, `lane-t4-talent-fix2`, `audit-al-talents2-closing-record`, `audit-am-talents2-closing-play`, `lane-t5-talent-fix3`, `audit-an-talents2-confirm-record`, `audit-ao-talents2-confirm-play`; reports of the same names (the GPT ones as `audit-ak2-gpt`, `audit-am2-gpt`, `audit-ao2-gpt`); trace `mechanics-baseline-rolls` |
| Out-of-date screens: one revision number per investigator, raised by every write and compared before a screen saves; two fix rounds, the merge with the talent work, and their reviews | fb39810, 777d196, 0afc292, 515b222 and the commit after | briefs `trace-writes`, `lane-r-stale-screens`, `audit-ap-stale-writers`, `audit-aq-stale-screens`, `lane-r2-stale-fix`, `lane-ri-integration`, `audit-ar-combined-writers`, `audit-as-combined-screens`, `lane-r3-stale-fix2`, `audit-at-confirm-writers`, `audit-au-confirm-screens`; reports of the same names (the GPT ones as `audit-aq2-gpt`, `audit-as2-gpt`, `audit-au2-gpt`); census `census-writes` |
| The test suite's speed: test databases do not wait for the disk, and each test gets a copy of one bootstrapped database (272 s to 83 s on the owner's machine, same tests) | the commit after d6e1024 | brief `audit-av-suite-speed`; report `audit-av2-gpt` |

Builders and the `r1`, `r2`, `s1`, `s2`, `t1`, `u1` reviewers were Claude Opus agents; the `gpt` reviewers and the independent transcription were GPT models run through the Codex CLI. Every review round had at least one reviewer from each family, each starting without the other's findings. Full test suite at c8a33ea: 607 passed, 3178 subtests (upstream baseline at 28dc1fe: 308 passed, 1451 subtests).

## Reading notes

- Reports are claims by the agent that wrote them, checked by the next stage; where a later report contradicts an earlier one, the later one and the code are right.
- During the work these files lived in an untracked folder (`pulp` under `docs`), and references to it have been rewritten to `docs/audit/`. Phrases like "on disk, not in the commit" or "excluded from git" describe that time.
- Machine-specific paths are replaced by placeholders: `<repo>` (the working copy), `<book-text>` (a text extraction of the owner's rulebook PDF, kept outside the repository and never committed), `<scratch>` (a temporary folder), `<fix3-worktree>` (a temporary git worktree).
- In the papers from ea36f54 onward, `<talent-worktree>` is a temporary git worktree used for the talent work, and file names of other papers have been rewritten to the names they are filed under here. The lane U builder's report was not kept; its brief and the reviews of its result are.
- Open after the second closing check, queued for the next round and not fixed in e504c27: the closing screens review (`audit-ah2-gpt`) found that a Finish confirmation left open in one panel still completes after the ruleset is switched in another panel (the same happens at earlier commits), and three smaller screen items; the talent findings of `audit-af2-gpt` and the notes of `audit-ae-closing-data` are fixed in a later talent round.
- The talent findings left open at e504c27 were fixed in 3a5d661. After the last confirmation (`audit-ao2-gpt`), three tests in `tests/test_pulp_talents_t5.py` were changed to carry hand-written expected values (the label limit, talent names, the tag marks), and each was shown to fail on a planted mistake. One line of a reviewer's report that quoted the book's wording is replaced by a bracketed note. The "skills as printed" lists were removed from the Pulp data in 199880e; they remain in earlier commits.
- The stale Finish confirmation left open at e504c27 is closed by the out-of-date-screens work (fb39810 onward). After its last confirmation, one test helper in `tests/test_lane_r.py` (`probe_edits`) was changed to take the expected skill from the button's label by a lookup in storage, where it had taken it from the form under test (`audit-au2-gpt`); it was shown to fail when the button was made to open another skill. `audit-at-confirm-writers` left two notes: the wording of the guard's second limit in `docs/PULP.md` (corrected in the same commit), and that the guard's coverage check skips, where it could fail, when a recorded test did not run (left as it is; the suite here always runs them). In these papers `<repo>` also stands for the temporary worktree the work was done in.
- The suite-speed change touches only test files and was written by the dispatcher, so it had one reviewer (`audit-av2-gpt`). Its finding (a test that depended on running order) and its listed gaps in `tests/test_helpers_db.py` were fixed in the same commit; seven planted mistakes each make that file fail. Left as they are: a migration or catalogue function patched after the copy is made does not reach a later copy (no test does this), and a copy's times of day are not compared with a real database's.
- Not included: the reviewers' raw session logs, and any rulebook text. The repository holds names, numbers and summaries in its own words only.
- `transcription-diff.txt` was produced when the Laborer and Tribe Member skill-point formulas matched the printed "+"; they are now read as "or" (see below), which the comparison tool reports as two deliberate differences.

## Decisions

The repository owner decided: the Laborer and Tribe Member skill-point formulas are read as EDU x 2 plus either DEX x 2 or STR x 2, although the book prints "+" inside the bracket.

Choices made during the build, open to change: the Mystic archetype's Psychic Power talent is recommended, not required (the book says both); Pulp-only skills (Lore and the five psychic skills) are hidden from standard 7e investigators; mid-level pulp (two talents) is the default; Quick Healer plus a successful Medicine roll heals 4 hit points a day; an odd Sanity loss halves rounding down; Avoiding Certain Death has no hit-point condition; the fork's migrations are numbered from 100 so upstream's can keep counting from 016; seven upstream test assertions that pin whole-catalogue totals were updated to the new totals.
