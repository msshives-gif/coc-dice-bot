# Closing fix round: review thread

Sources: `audit-s1-fixes.md`, `audit-s2-discord.md`, `audit-s3-gpt.md` (same folder), on commit 5ed0fd5. Each item names a class; the repair covers the class. The book text is the authority for rules.

| Item | Class and repair | Sources |
|---|---|---|
| CX1 | One confirmed prompt is at most one change. The idempotency key of every Pulp confirmation (Luck spends, heal, Keeper Luck recovery, talent changes, next-round button) is taken from the prompt, not from the button press, and the view is disabled on the first press | S2 M1 |
| CX2 | A campaign heal reports the capped amount the Keeper should add, never more than the gap to the maximum | S2 m1 |
| CX3 | The talent-count join warning applies only when the campaign's ruleset is Pulp | S2 m2 |
| CX4 | No output is silently cut. Any Pulp message that can exceed Discord's limits with the longest data in the repository is split or paged, and English-only data (talent names and summaries, table entries) is shown once in bilingual mode. Population: /pulp talents, table, random talents, confirmations naming a talent, /check reminders, the Keeper recovery table (CX9) | S2 m3 |
| CX5 | The Keeper recovery row shows the Lucky die as its own term so the arithmetic adds up, as the personal recovery text does | S2 m4 |
| CX6 | Talent changes after creation are visible. `/pulp talent_add` and `talent_remove` are refused on a draft (the Talents step owns creation talents); in a campaign they write an audited campaign event and the outcome is announced like other table events | S2 m5, S1 note |
| CX7 | Pulp outcomes follow the campaign's roll visibility: when it is private the outcome goes to the player privately and to the campaign history, not to the channel | S2 m6 |
| CX8 | Four summaries follow the book's sentences too closely and are reworded in our own words, keeping every number: talents Tough Guy and Fleet Footed; table entries failed-casting hallucination and Insane driver | S2 m7 |
| CX9 | `/pulp wound` works whatever the stored hit points (above the maximum is treated as the maximum); the Keeper recovery table splits across messages | S2 open |
| CX10 | Skills are resolved under the ruleset in force for every read and roll path, not only writes: `/check` and its autocomplete use the rolling investigator's ruleset (with no investigator: the campaign's ruleset in a campaign channel, otherwise the default ruleset). A standard 7e user neither sees nor rolls a Pulp-only skill, as at 28dc1fe. Find every other reader of skill names (autocompletes, pickers, name lookups) and state which ruleset each uses | S1 1 |
| CX11 | `/keeper rules` shows the "Other rulesets" line only for a Pulp campaign or when the rule is on. The other standard-7e surface differences are accepted and listed in docs/PULP.md: the `/pulp` group and `/keeper luck_recovery` exist for everyone and refuse politely, `/check` has a `talents` option, the created message names the rules, `/keeper rules` has the Pulp options | S1 2 |
| CX12 | Core characteristic, redesigned around one decision point (this is the second round on it, so no further value conditions are added). The investigator stores whether its core characteristic is pending: set when an archetype or core is chosen or changed over an already-filled characteristic; cleared when that characteristic is next written by a core roll, by entry, or by an explicit "keep this value" choice. A validated Pulp creation cannot finish while it is pending. The value itself is no longer an error: a core value outside 70, 75, 80, 85, 90, 95 is a warning that names the dice range and the quick-fire 90. The earlier below-70 error is removed in favour of these two | S1 3, S3 2 |
| CX13 | A failed public post is not reported as posted: when Discord rejects the post the player is told the change was made and is shown the outcome privately | S3 3 |
| CX14 | Random talent selection always terminates: it draws from the talents not already held and returns fewer when fewer remain | S3 4 |
| CX15 | With zero talents allowed, the Talents step does not show a required talent | S3 5 |
| CX16 | `pulp_events` accepts NULL Luck values only as a pair and only for the campaign-level recovery row. `100_pulp.sql` gets a header note: frozen from the first start of the bot; later changes go in 101 and up | S3 6, S3 1, S1 4 |

Gate for closing this round (recorded because the core-characteristic item was reopened twice): after this fix, a closing read checks the CX items against this list and that nothing regressed (full suite, standard 7e paths). New hypothetical findings outside the list are queued in `docs/PULP.md` as known limits rather than opening another round, unless they are blockers at the table.
