# Trace: mechanics baseline for lane Ha (campaign choice at creation, starting skill cap). Read-only.

You are tracing, not designing and not reviewing. Produce a map of how the existing code works so a
builder can be briefed against facts. Work ONLY in the frozen copy
`<scratch>/ha-src` (export of commit a44feb6 of a Discord dice bot for Call of Cthulhu 7e with a Pulp
Cthulhu ruleset; Python 3.12, discord.py, SQLite; not a git repository). Do not read the real
repository or any other folder under <home>

## What will be built on this map (context only; do not design it)

- `/character create` will take a campaign choice: this server's campaigns plus "No campaign",
  prefilled when the server has exactly one. The choice is stored on the draft, can be changed while
  it is a draft, and the sheet says which campaign the investigator was made for.
- A draft will follow that campaign's rules live, in any channel: ruleset, a cap on starting skill
  values, the campaign's talent setting.
- The cap is a new campaign rule edited in `/keeper rules`: on by default at 80 for every campaign
  (existing ones too), changeable or off. No campaign means no cap. It limits the value that points
  can raise a skill to during creation; Review refuses a skill over it; joining a campaign tells
  the Keeper when a hero's skills are over that campaign's cap.

## An older map exists: treat it as claims to check, not as truth

`docs/audit/mechanics-baseline.md` was traced at an older commit (4c78718), before five
later rounds of work. You MAY read that one file. Where you rely on one of its entries, re-read the
code in the frozen copy and give the current file:line; say explicitly where it is now wrong.

## What to trace, each as numbered entries with file:line

A. `/character create`: the command and its options, how the ruleset of the new investigator is
   decided, every place a draft row is created, what the first screen is, and which command-option
   mechanisms the bot already uses that could carry a list of campaigns (static choices,
   autocomplete functions, select menus), with one existing example of each.
B. Campaigns: every table and column (CREATE and ALTER, with the migration file), how a campaign is
   tied to a server and to channels, whether and where the server (guild) id is stored, how "the
   campaigns of this server" could be listed with what exists, how a hero joins and leaves (commands,
   service functions, checks made at join, what the Keeper is told and how), the campaign's own
   copy of a hero's values (campaign versus personal values) and when it is made, and what happens
   to a draft (unfinished) investigator in each of these today.
C. Campaign rules: the storage (table, versioning), the dataclass and every field with its default,
   how a rules row written before a field existed is read (missing key: default or error?), every
   validation, the `/keeper rules` command (options, limits on the number of options, how the
   current rules are displayed), and every reader of campaign rules outside the Keeper commands.
D. Skill values during creation: the function(s) that compute a skill's value from base, occupation
   points, interest points, archetype points and anything else; every place a per-skill maximum or
   ceiling is enforced or warned about, with where the number comes from (constants, per-ruleset,
   per-skill); how Credit Rating's range is enforced; what Review checks (every error and warning
   code and where raised) and what Finish checks; what reconcile does when an occupation,
   archetype, characteristic or choice changes; how a skill whose base is already high is treated;
   the specialization skills (keys of the form parent__slug) in all of the above.
E. Ruleset and Pulp options in creation: where the investigator's ruleset is stored and read, how it
   can change on a draft and what that resets, how the Talents step decides how many talents and
   which are allowed, the hero's own Pulp options (low pulp, creation talents) versus the campaign's
   Pulp fields, and what happens at join when they disagree.
F. The sheet and review text: where campaign membership is shown today, and the builders of the
   creation step headers (where a line "made for campaign X, cap N" could be read by a builder).
G. The out-of-date-screens rule (the newest subsystem; a new writer or screen must follow it): how a
   write raises the investigator's revision (`touch`, `InvestigatorService.writing`), how screens
   and forms compare it (`check_current`, `compare_first`, `StaleScreen`, `UNSAVED`), and exactly
   what `tests/test_lane_r.py` requires of a new function that writes an investigator's rows and of
   a new screen or form (the lists WRITERS, HELPERS, EXEMPT, DRIVERS, SCREENS, FORMS_PINNED and
   any other authored list, with what makes each check fail).
H. Conventions a builder must follow: the next free migration number and every test that holds a
   list of migrations; how strings are added to `cocbot/i18n.py` and the tests that scan the
   catalogue (missing languages, CJK in English, label and title lengths); tests that read docs
   (`docs/PULP.md`, `docs/MANUAL_TESTING.md`, README); the idempotency (request id) pattern for
   commands that write.

## Format (binding)

- Numbered entries per section (A1, A2, ...), each ending with a status: `[v file:line]` when you
  read the code there, or `[c]` when it is inferred and needs verifying.
- A who-reads-what table for: campaign rules fields, the investigator's ruleset, per-skill ceilings,
  campaign membership.
- A section "Differences from the older map" and a final UNKNOWNS section listing what you did not
  trace.
- No narrative, no design ideas, no recommendations, no rulebook text.

## Delivery

Your FINAL MESSAGE is the baseline itself, complete, starting with the line
`MECHANICS BASELINE HA (frozen export of a44feb6)`. Do not write it to a file (file writes outside
your own temp directory are refused for delegated agents; the dispatcher saves your message). After
the UNKNOWNS section add: the five facts a builder is most likely to get wrong, and every denial.

## Working rules

- Read-only: change nothing in the frozen copy or anywhere else. Do not start the bot, do not
  connect to Discord, do not read, print or list any `.env` file.
- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- No single command or wait may run longer than 4 minutes 30 seconds; pass an explicit timeout of
  270000 ms or less. Anything longer is started in the background with a log and polled, and is
  reported (what, how long, why it could not be split). You should not need to run tests; if you run
  any, run single files with
  `<venv>/Scripts/python.exe -m pytest -q -p no:cacheprovider <file>`
  from the frozen copy.
- Do not check or estimate the time to pace yourself. The scope above is the bound: each section
  traced whole, or listed under UNKNOWNS with the reason.
