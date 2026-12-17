# Lane Ha: a campaign choice at character creation, and a cap on starting skill values

You are the builder. Work in the git worktree `<repo>` (branch
`lane-r`, head a44feb6, clean). Read `AGENTS.md` there first. Do NOT commit, push, or start the bot.
The dispatcher runs the final suite, commits, and sends your work to two independent reviewers.

## Why

The owner runs a campaign as Keeper and expects players to build characters in a different channel
from the one the campaign plays in. Today a draft knows nothing about any campaign, so a campaign's
rules cannot reach creation. The owner decided (his words are the authority for these four points):
1. `/character create` takes a campaign choice, with "No campaign" selectable.
2. An optional rule caps starting skill values; the Keeper selects it; it is ON by default at 80.
3. The draft follows the chosen campaign's rules.
4. No campaign means no cap.
Everything else below is the dispatcher's design. Where you find it cannot work as written, stop on
that item and report (see "Stop and report").

## The map of the existing code: claims to challenge

`docs/audit/mechanics-baseline-campaign-rules.md` (read-only;
never commit it or refer to that folder from any repo file: a test forbids it). It was traced on
a44feb6 by another agent. Entries are marked `[v file:line]` (read) or `[c]` (inferred). Verify
what you rely on; a wrong entry is a finding to report, not something to build on. Its entry ids
(A1, B6, C3, D10, G4, H2 ...) are used below.

## What to build (each item whole, or left untouched and reported)

### H1. Storage
- Migration `107_...sql`: a nullable column on `investigators` holding the campaign the
  investigator was made for (suggested name `creation_campaign_id`, a foreign key to `campaigns`
  that becomes NULL if the campaign row goes). Add the file to every exact migration list (H2 of the
  map: five tests) and the model, repository mapping and `_UPDATABLE` (H3).
- `CampaignRules` gains `skill_cap: int = 80`. 0 means off. Valid: 0, or 30 to 200. A stored rules
  row without the key reads 80 (C4), so every existing campaign has the cap; `to_json` keeps
  dropping a fork field equal to its default, and the byte-for-byte pin of
  `CampaignRules().to_json()` (C3) must stay green unchanged.

### H2. Reading a campaign for creation (service layer, no Discord)
- `CampaignService`: a public lookup of the campaigns a player may make a character for:
  active campaigns with a channel linked in a given server (B2, B4), plus active campaigns where the
  player is an invited or active member (so it also works in a direct message, where there is no
  server). Ordered by name, each once.
- A public read of the three things creation needs from a campaign, for a player who need not be a
  member (C11: `rules()` refuses non-members and apps may not call private methods): its name, its
  ruleset and whether it allows other rulesets, its skill cap, its `pulp_talents`. Nothing else of
  the campaign is exposed.
- One function that answers, for an investigator, "which campaign, and which cap is in force":
  no campaign, or the campaign is gone or archived -> no campaign, no cap; cap 0 -> no cap.
  It is read at use, never copied onto the investigator: a Keeper's change shows on the next screen.

### H3. `/character create`
- A new option `campaign` AFTER `ruleset` (tests call the callback positionally, A2), with
  autocomplete: the campaigns of H2 for this server and player, plus an entry "No campaign".
- Which campaign a new draft gets, in this order: (1) the option, if given ("No campaign" means
  none); (2) the campaign of the channel the command was used in; (3) the server's only campaign,
  when the list of H2 has exactly one; (4) none.
- Which ruleset: the `ruleset` option if given; else the chosen campaign's ruleset; else the default
  as today (A4). If the option names a ruleset the chosen campaign does not accept (different
  ruleset and `allow_other_ruleset` off), answer with a message and do not open the form. The form
  itself is full (A3) and must be the first response, so all of this is decided before the form.
- The message after creation says which campaign the investigator is made for and the cap in force
  (or that there is none), and how to change it (H5). When no campaign was chosen and the server has
  more than one, it says so and points to the same control.
- `InvestigatorService.create` stores the campaign at insert (it stays EXEMPT in lane R's lists).

### H4. The cap in the rules of creation
- The cap is one more check beside the existing per-ruleset maximum (99 for 7e, 200 for Pulp, D3),
  which stays exactly as it is, with its codes and wording, for an investigator with no cap.
  Do not route the cap through `_over_code` (fact 1 of the map).
- The rule, in one place that every entry point uses (D3 lists them: `check_creation`,
  `allocation_error`, `evaluate_batch`, `evaluate_archetype_batch`, and through them
  `preview_batch`, `preview_archetype_batch`, `check_for`, `reconcile`, `allocate`): a skill is
  over the cap when it HAS POINTS (occupation, interest or archetype) and base plus all its points
  is greater than the cap. A skill with no points is never over the cap, whatever its base
  (Language (Own) is EDU, D10). Credit Rating is exempt: it follows its occupation's range (D5).
  Cthulhu Mythos keeps its own rule.
- At entry (forms, `/character allocate`): an edit that would leave a skill over the cap is refused
  with a message naming the skill, the value it would have, the cap and the campaign, UNLESS the
  edit lowers that skill's points: a player whose Keeper lowered the cap must be able to spend down.
- At Review: each skill over the cap is an error that blocks Finish (new code; names the skill,
  value, cap, campaign). A draft made for a campaign whose ruleset it does not match (and the
  campaign does not allow others) gets a WARNING, not an error, pointing to the ruleset switch and
  to the campaign control.
- Specializations (`parent__slug`, D11) are ordinary skills here.
- Hand-entered values (D12) and finished investigators are not capped: the cap is a creation rule.

### H5. Changing the campaign on a draft
- One small screen, reached by a "Campaign" button on the sheet editor (drafts only; rows 3-4 are
  free, H8) and from the Pulp options panel: a select of the H2 list plus "No campaign", the
  current one preselected, saving on selection, with a way back to where it was opened from.
- The writer behind it (drafts only; owner only) follows the out-of-date-screens rule (G1-G5): it
  goes through `writing()`, takes `expect_rev` last or keyword-only, the screen passes it, and
  `tests/test_lane_r.py` gains its WRITERS entry with a DRIVER and a SCREENS entry. It does not
  switch the ruleset (that clears a great deal, E2): when the new campaign's ruleset differs, the
  screen says so and names the Rules / Switch control.
- A campaign the player may not choose (not in the H2 list for this server and player) is refused.

### H6. The campaign's talent setting reaches the Talents step (Pulp)
- For a Pulp draft made for a Pulp campaign, the number of talents is the campaign's `pulp_talents`,
  read live; with no campaign, the hero's own setting as today (E3, E4). One function decides the
  number; the Talents step, `set_creation_talents`, Review (`talent_problems`) and Finish use it
  (today `talents_allowed` is passed at no call site: map, "Differences").
- The options panel shows the number as set by the campaign and its talents select is disabled
  while a campaign decides it.
- At Finish the number in force is written to the hero's own setting, so the join note
  `join_talents_differ` (B7) is not raised for a hero built to that campaign's number.

### H7. What players and Keepers see
- Every creation step (the one header builder, F2) carries a short line: made for campaign X, and
  the cap in force; nothing when there is no campaign. The allocation help text that says "Max 99
  per skill" (D4) says the cap when one is in force.
- The sheet says which campaign the investigator was made for (F1), draft or finished, in any
  channel.
- `/keeper rules`: a new option at the END (C8) to set the cap (0 turns it off); the rules summary
  (C9), `/campaign info` and the Keeper roster footer show it ("Starting skills capped at 80" /
  "no cap on starting skills") for both rulesets. The pinned summary text (C9) changes: update that
  pin with the new sentence written by hand.
- Join: `join_warnings` (B7) adds a note listing the skills of the joining hero whose value is over
  the campaign's cap and above the skill's base, Credit Rating excepted. It never blocks. A direct
  join by an invited player sends the Keeper nothing today (B7): record the same note in the join
  event so the campaign history shows it.

### H8. Strings and docs
- Every string in `cocbot/i18n.py`, English and Chinese, in a block marked `BEGIN lane Ha` /
  `END lane Ha` (H4, H5 of the map list the scans).
- `docs/PULP.md`: the cap as an optional rule from the Keeper Rulebook (page 48; our default 80 is
  the owner's choice, the book's own example differs), where the campaign choice comes from, the
  exemptions (Credit Rating, a base with no points), and under section 7 any limit you accept.
  `docs/CAMPAIGNS.md` if it describes `/keeper rules` or joining. `docs/MANUAL_TESTING.md`: steps
  a person can follow in Discord for H3, H4, H5, H6. No rulebook wording anywhere: names, numbers,
  page references, our own words.

## Invariants and the checks that pin them (build the checks with the code)

Expected values are written by hand in the tests from this brief, never computed by the code under
test. New tests go in `tests/test_lane_ha.py` (plus the lane R lists).
1. No campaign -> behaviour identical to a44feb6: the existing suite passes unchanged except the
   pins this brief names (C9 summary, migration lists, lane R lists). List every existing test you
   changed and why.
2. Existing campaigns read cap 80 from a rules row written before the field existed; 0 stores and
   reads as off; 29, 201, True and "80" are refused; `CampaignRules().to_json()` unchanged.
3. The cap table, for 7e and for Pulp, at cap 80 (authored rows): base 20 + 60 = 80 accepted;
   base 20 + 61 refused at entry and an error at Review; base 85 with 0 points accepted and no
   Review error; base 85 with 1 point refused; Credit Rating to 90 in an occupation whose range
   allows it accepted; archetype points count (Pulp: base 20 + 40 occupation + 21 archetype
   refused); a specialization the same as a plain skill; cap off (0) and no campaign behave as
   today at 99 / 200.
4. Lowering is always possible: with a skill at 90 under a cap lowered to 80, an edit to 85 is
   accepted (and Review still errors), an edit to 91 is refused.
5. Live: the Keeper changes the cap; the next Review and the next form use the new number, and the
   header line shows it; no investigator row changed (revision unchanged by the Keeper's change).
6. Create: the four-step order of H3, each step with its own test (option; channel's campaign;
   the server's only campaign; none with two campaigns), in a server and in a direct message; the
   ruleset comes from the campaign when no ruleset option is given; a refused mismatch opens no form
   and creates no row.
7. The campaign control: saving raises the revision by exactly one; an out-of-date screen saves
   nothing and gets the standard answer; a finished investigator is refused; a campaign outside the
   player's list is refused.
8. Talents: campaign number 3 with the hero's own setting 2 -> the step takes 3, Review accepts 3
   and reports too few at 2, Finish stores 3, and joining that campaign raises no talent note.
9. Join note: a finished hero with a skill at 85 (base 20) joining a campaign with cap 80 gets the
   note with that skill; with the cap off, none; Credit Rating 90 alone, none; the join event
   carries it.
10. Every new screen passes `check_view_limits` / `check_embed_limits` in every language, and the
   catalogue scans (H5 of the map).
Then say plainly which of your design claims NO test reaches (an UNCOVERED list).

## Stop and report (do not improvise past these)

- An item needs a mechanism this brief did not name (a new table, a second column, a change to how
  rolls or play read rules, a new slash command).
- A fix needs a second condition at a decision point this brief already defines, or reopens lane R
  behaviour (a writer that cannot go through `writing()`, a screen that cannot carry the revision).
- You are about to add a check, helper or tool nobody asked for, or to change a file under
  `data/sql/` numbered 100 to 106, or upstream files beyond a few lines.
- The map is wrong in a way that changes the design.

## Working rules

- If a command is denied for how it was written, rewrite it a plain permitted way and carry on. If
  what is denied is the access itself (secrets, network, files outside your area, anything
  destructive or escalated), do not look for another route: skip that item, finish the rest, and
  report it. Unsure which: treat it as access. List every denial in your report.
- Never read, print, copy or list any `.env` file. Never start the bot or connect to Discord.
- No single command or wait longer than 4 minutes 30 seconds: pass an explicit timeout of 270000 ms
  or less. The full suite now takes about 85 s and fits one call:
  `<venv>/Scripts/python.exe -m pytest -q -p no:cacheprovider`
  run from the worktree. Anything that must run longer is started in the background with a log and
  polled, and reported (what, how long, why it could not be split).
- Do not check or estimate the time to pace yourself; the item list is the bound.
- Python scripts go in files, not through a heredoc or standard input.
- Do not commit. Do not edit anything outside the worktree.

## Report (your FINAL MESSAGE; start it with the line `REPORT LANE HA`)

1. Per item H1-H8: done / partly / not done, with the files and functions.
2. `baseline`: the map's path and what you verified; `facts relied upon` (entry ids);
   `baseline gaps`: mechanics you needed that it lacked or had wrong, traced with file:line.
   A gap that changes the design is reported to the dispatcher at once with SendMessage to `main`,
   not held for the report.
3. Design decisions you took that this brief left open, each in one line.
4. The invariants 1-10: the test names that pin each, and for at least five of them a planted
   mistake in a scratch copy that makes the test fail (what you planted, the failing count).
5. `regime coverage`: 7e / Pulp; no campaign / cap on / cap off; server with 0, 1, several
   campaigns / direct message; draft / finished.
6. Existing tests changed, each with the reason. The suite result: counts and seconds.
7. UNCOVERED claims, accepted limits written to docs, long-running jobs, every denial.
