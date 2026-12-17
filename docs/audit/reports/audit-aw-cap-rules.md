AUDIT HA-A

Verdict: the cap, the live reads, the writer and the storage work as the brief asks at every door I ran. No blocker. The tests leave 9 of my 16 planted mistakes undetected, including the main Finish path for the talent number and the approve-path join note. Four smaller behaviour points follow.

FINDINGS

MAJOR 1. Test gaps: tests/test_lane_ha.py lets wrong implementations pass for invariants 3, 4, 8 and 9 and for the migration's foreign key.
Defect class: the pins cover only the examples listed, not the decision points. The invariant each surviving mutant breaks: every reader and writer that the brief names has a test that fails when it is wrong.
How I checked: a scratch copy (audit-ha-a/mut), one mutation at a time, then tests/test_lane_ha.py (plus test_migrations.py and test_pulp_storage.py for the SQL mutant). The baseline is 51 passed. SURVIVED means all of them still passed.
- M1 SURVIVED. cocbot/occupations/rules.py allocation_error: removed "and new_occ + new_int >= old_points". By reading, this branch cannot be reached (see NOTE 4).
- M2 SURVIVED. cocbot/campaigns/service.py _activate: drop the join note when actor != player. This is the approve and invite-approval path. Invariant 9 "the join event carries it" is pinned only for a direct join.
- M3 SURVIVED. apps/discord_bot/pulp_cog.py:252: random_talents uses inv.creation_talents again.
- M4 SURVIVED. cocbot/characters/service.py _finalize: occupation path without **talents. Invariant 8 "Finish stores 3" is pinned only on the no-occupation path (test_finish_keeps_the_number... uses occupation=None). Real behaviour is correct: on a run, Finish with an occupation stored 3.
- M5 SURVIVED. The ruleset warning is filtered out of creation_notes at Finish. The real behaviour keeps it (checked by a run).
- M7 SURVIVED. apps/discord_bot/campaign_choice_views.py: the "unlisted" line is never shown. The real line does appear, run from another server and from a DM.
- M8 SURVIVED. cocbot/occupations/rules.py check_creation: "has points" ignores archetype points. Invariant 3 "archetype points count" is pinned only at entry, not at Review. Real behaviour is correct: climb base 20 + 70 archetype points gives the Review error ('climb', 90) after the Keeper sets the cap to 80.
- M9 SURVIVED. cocbot/campaigns/service.py _cap_note: dropped "and int(v) > base". No test has a skill above the cap only through its base.
- M11 SURVIVED. data/sql/107: ON DELETE SET NULL removed. The tests simulate a gone campaign; none deletes one. The real FK works (see below).
Caught (7): M6 archived campaign still governs; M10 set_creation_campaign skips the choosable check; M12 cap 200 refused; M13 invited members dropped from the list; M14 cap 0 treated as a cap; M15 lowering in evaluate_archetype_batch removed; M16 Pulp Review cap check dropped.
Expected values: the tests' values are written by hand; I found none taken from the code under test.

MINOR 2. /pulp table random_talents now reads the campaign's current number for a FINISHED hero.
- Where: apps/discord_bot/pulp_cog.py:248-252 calls talents_in_force. cocbot/campaigns/creation.py:89-97 creation_rules does not look at status.
- Sequence (run, svc.py):
  1. A Pulp campaign has pulp_talents=3.
  2. A hero is made for it, takes 3 talents and finishes (stored creation_talents=3).
  3. The Keeper sets pulp_talents=1.
  4. talents_in_force(finished hero) returns 1.
- At a44feb6 the command used the hero's own stored number. A player rolling random talents for a finished hero now gets the Keeper's current campaign number, not the one the hero was built with.
- Class: a creation-only rule is read outside creation. The invariant it breaks: finished investigators are not governed by creation rules (brief H4).

MINOR 3. An existing test outside the named pins was edited, and the button placement contradicts the brief.
- tests/test_creation_flow_ui.py:191-201 now expects "Campaign" in sheet-editor row 2, before Archive. apps/discord_bot/views.py:391-393 changes LAYOUT row 2; the button is declared at row 3 and moved by _lay_out.
- The brief (H5) says rows 3-4 are free. Invariant 1 allows edits only to the C9 summary, migration lists and lane R lists.
- What players see: on every draft, including drafts with no campaign, Archive and Finish move one place right.
- By reading I confirmed that row 2 never exceeds 5 (Rules and Pulp options are exclusive on a draft).

MINOR 4. The ruleset-mismatch warning kept at Finish tells the reader to do things only a draft can do.
- Sequence (run):
  1. A 7e draft is made for a Pulp campaign that allows no other ruleset.
  2. It finishes with an occupation and credit_rating 50.
  3. creation_notes holds ha_warn_ruleset: "switch this one's ruleset (Rules on the sheet, or Switch in Pulp options) or choose another campaign (Campaign) before joining".
- A finished hero has no Rules or Campaign control (the Campaign button is removed for non-drafts: views.py:441), so the Keeper notes on the sheet name controls that do not exist.

NOTE 5. The join note lists Cthulhu Mythos.
- cocbot/campaigns/service.py:463-464 exempts only Credit Rating.
- Run: a finished hero with Mythos 85, Spot Hidden 90, Credit Rating 95 and Language (Own) 85 = EDU joins through request then invite-approval. The note and the history read "Cthulhu Mythos 85, Spot Hidden 90".
- Mythos is outside the cap at creation (over_cap). The brief's join rule names only Credit Rating, so this follows the brief, but the note calls a play-gained Mythos "over the cap on starting skills".

NOTE 6. A creation_campaign_id that matches no campaign is reported as a name clash.
- InvestigatorService.create (cocbot/characters/service.py:349-354) maps every IntegrityError to "You already have an investigator named ...".
- Run: create(..., creation_campaign_id=9999) gives Conflict "You already have an investigator named 'Ghost'."
- No code path deletes campaigns, so the command flow cannot hit it today.

NOTE 7. Rolling back to a44feb6 after a Keeper sets the cap would break those campaigns' rules (by reading).
- Any campaign whose cap is not 80 (including 0) now stores "skill_cap" in campaign_rules.rules_json and in roll snapshots (run: to_json for cap 0 and for cap 50 both include it).
- validate refuses unknown keys, so code at a44feb6 would raise rules_unknown reading such a row.
- This is exactly what the brief's to_json rule produces. It is a hazard only if the bot is rolled back.

NOTE 8. The lowering exception in allocation_error cannot be reached (by reading plus run H1-H3).
- A hand-entered row and points cannot coexist on one skill: allocate refuses with reconcile_first, set_skill refuses during occupation creation, and allocate_batch deletes the manual row.
- So old_points in reconcile is always 0 and the exception never applies.
- Converting 85 under cap 80 is refused (convert_failed with ha_over_cap); with cap 0 it is accepted.

NOTE 9. Two small screen behaviours.
- A campaign option typed as a name ("Alpha") instead of picked from autocomplete is refused with ha_campaign_not_choosable.
- With 30 campaigns, a draft made for the 27th by name order shows "Now: C27" on the Campaign screen with no option preselected and no "unlisted" line, and it cannot be re-chosen there. Autocomplete still finds it by typing ("c27"). The 24-campaign limit is in docs/PULP.md section 7.

WHAT I RAN AND WHAT IT SHOWED

- Full suite on rv10-src: 1028 passed, 9476 subtests, 89.1 s, exit 0 (log at audit-ha-a/full.log).

Lens 1, the cap at every door (doors.py, doors2.py, fin.py; cap 80 unless stated):
- Forms and batch, SET and ADD modes:
  - 7e at cap 80: 20 + 60 accepted; 20 + 61 refused (ha_over_cap).
  - Cap 0 or no campaign: 99 kept (100 refused batch_over_max).
  - Pulp at cap 0 or no campaign: 200 kept (per the existing tests).
- /character allocate: accepted down to 80.
- Interest-only skill on a homebrew occupation: 61 refused, 60 accepted.
- Archetype points: +1 over refused; 41 on Dodge refused (arch_not_allowed plus ha_over_cap).
- Occupation change with force: the interest points stay, with no error.
- Characteristic change:
  - DEX 70 to 80 lifts Dodge (interest 45) to 85, Review errors ('dodge', 85) and Finish is refused (not_finished).
  - Then lowering to 84 is accepted, raising to 85 refused, add -1 accepted, add +1 refused.
- Pulp DEX change: same mechanism; Review computes from bases.
- Credit Rating 90 accepted with no Review error.
- Mythos Knowledge sets Mythos 10 with no error.
- Ruleset switch keeps the campaign; cap still in force.
- Reconcile and convert: as in NOTE 8.
- A Pulp skill with archetype points only, over the cap after the Keeper lowers it: Review error.
- Arrange and reroll: by reading only. They change characteristics, which reach the cap through Review, as above.

Lens 3, the rule's storage:
- Migration 107 applied to a database built from 001-106 holding rows. It applied once, again gave [], and after a restart gave [].
- foreign_key_check is empty. The FK is listed as SET NULL.
- A really deleted campaign with foreign keys on: the investigator's creation_campaign_id becomes NULL (its revision is not raised) and creation_rules returns no campaign.
- An old rules row reads cap 80.
- validate: 29, 201, True, "80", 1 and -1 refused; 0, 30, 80 and 200 accepted (the existing test, run).
- Nothing in play reads skill_cap: grep finds only creation, the summary, the screens and the join note.

Lens 4, live reads and who may read (scc.py):
- The Keeper's cap change leaves the investigator's rev unchanged.
- In server 42 the list is A plus C (C is a membership in another server); in a DM, C only.
- Option ids: B (other server, not a member) and D (archived) refused; "none", "#1" and " 1 " accepted.
- set_creation_campaign:
  - Saving raises rev by 1.
  - A stale screen gets StaleScreen.
  - Not-choosable, archived and missing (999) campaigns are refused (NotFound).
  - Another player's investigator: not found.
  - A finished investigator: not_draft.
  - The same campaign again: no write.
  - in_transaction is False after every refusal.

Lens 6, talents:
- The Keeper lowering 3 to 1 after 3 were chosen gives a warning (warn_talents_over) and set_creation_talents refuses 3.
- A campaign number of 0 gives no talent error.
- A Pulp draft for a 7e campaign allowing others: number 2 (its own), cap 80.
- A Pulp draft for a 7e campaign not allowing others: ha_warn_ruleset.

Lens 7, join:
- Direct join (test), request then approve, request then invite-approval: the join event's reason carries the English note.
- The request event carries none.
- A hero made for X (cap 100) joining Y (cap 50) gets a note at Y's cap.

Discord probes (audit-ha-a/test_probe_discord.py, fake interactions):
- The unlisted line from another server and from a DM.
- 24 campaigns plus "No campaign" in autocomplete.
- The footer line on the Pulp archetype and talents steps.

Lens 2, existing tests the diff edited:
- Migration lists: test_occupations, test_playthrough_fixes, test_pulp_roll_talents, test_pulp_storage, test_specializations, test_arrangement (its column dict). These are within the brief's pins.
- C9 summary pin: test_pulp_discord_play. The new sentence is written by hand.
- lane R lists: test_lane_r (WRITERS, DRIVERS, SCREENS entries for set_creation_campaign / CampaignChoiceView).
- test_creation_flow_ui: outside the named pins (MINOR 3).

NOT COVERED
- /pulp table random_talents driven through the cog: by reading plus mutant M3 only.
- The Chinese strings checked for meaning.
- The catalogue scans and limits run only as part of the suite.
- The roster footer, beyond the builder's passing test.
- Two real Discord servers (simulated by guild ids only).

DENIALS: none.

Paths: probes are in <scratch>/audit-ha-a (common.py, doors.py, doors2.py, mig.py, svc.py, scc.py, fin.py, test_probe_discord.py, mutate.py, the mutation copy mut/, full.log). rv10-src was not modified.
