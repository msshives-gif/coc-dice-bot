Use the $audit skill.

# Audit lane R3: general coverage (independent of two other reviewers)

Lens: general. Read the whole change with fresh eyes and report what is wrong: rules implemented incorrectly against the book text, regressions for standard 7e, broken invariants in the database layer, unsafe state changes, misleading or vacuous tests, and anything in the data files (data/pulp/*.json) that contradicts the book. Prioritise defects a player or Keeper would actually hit at the table.

Target: repository `<repo>`, the change from commit 28dc1fe (upstream) to commit 0f0aeaf. Audit the COMMITTED state only: other agents are editing the working tree right now, so read files with `git show 0f0aeaf:<path>` and `git diff 28dc1fe 0f0aeaf -- <path>`, not from disk. This is a read-only audit: change nothing, run no test suite against the working tree (you may run small read-only python snippets against `git show` output piped to a scratch location outside the repository if you need to compute something).

Context: the change adds Pulp Cthulhu as a second ruleset to a Discord dice bot for Call of Cthulhu 7e. `docs/PULP.md` (in the commit) is the rules checklist: every rule with its book page and a status (auto, assist, ref, none). The Discord layer is not built yet and is out of scope; in scope are `data/pulp/`, `data/sql/100_pulp.sql`, `cocbot/rulesets.py`, `cocbot/pulp/`, and the changed parts of `cocbot/mechanics`, `cocbot/characters`, `cocbot/db`, `cocbot/occupations`, `cocbot/campaigns`, `cocbot/rolls`, `cocbot/i18n.py`, and the tests.

The book text is at `<book-text>/pulp-cthulhu-full-text-pypdf.txt` (outside the repository; pages separated by `=====PDFPAGE n=====`; printed page = n minus 1). It is the authority for rules. `docs/PULP.md` and any builder report are claims to check, not facts.

Known and already queued, do not re-report: a standard 7e investigator can still receive points on a Pulp-only skill through set_skill, allocate/allocate_batch and reconcile.

Rules for you: if a command is denied for how it was written, rewrite it a plain permitted way and carry on. If what is denied is the access itself (secrets, network, files outside your area, anything destructive or escalated), do not look for another route: skip that item, finish the rest, and report it. Unsure which: treat it as access. List every denial in your report. No single tool call or wait longer than 4 minutes 30 seconds (timeout 270000 ms or less). No time limit on the audit as a whole; do not pace yourself by the clock. Never read any `.env` file.

Put the whole report in your final message. Report: findings ranked by severity (blocker, major, minor), each with file:line in the commit, the rule or invariant it breaks with its source (book page or code), a concrete failing input and the wrong result, and your confidence. Then what you checked and found correct (one line each), and what you did not reach. At most 90 lines. Do not pad with style remarks.
