AUDIT US1 (substrate lens), lanes U+S, frozen copy us-review-src (4c78718) vs us-review-base (e43450b). Read-only; nothing in either copy was changed (checked: find -newer us-review.diff returns nothing, and no __pycache__ was created). Probe scripts and a scratch database are in <scratch>/audit-us1/ (p1.py to p7.py, sql102/, m.db).

## 1. Findings, most serious first

### MAJOR M1: changing the archetype, or pressing Take again on the current one, deletes archetype points on specializations
- Class: one writer decides which skills an archetype allows from the archetype's raw tokens (pulp_data.expand_skills(arch.skills)), not from the specialization-aware archetype_skill_keys. It is the only place in the code that does this.
- Invariant broken (D8): if the archetype allows a family, it allows the hero's specializations of that family. Archetype points on Pilot (Aircraft) or Language (French) must survive set_archetype whenever the new archetype still lists pilot or language_foreign.
- Where: cocbot/pulp/service.py:263 builds keep = data.expand_skills(arch.skills, self.conn), then calls _drop_archetype_points (pulp/service.py:224-231), which zeroes every archetype-point row whose key is not in keep. Specialization keys are never in keep. Nothing short-circuits when the archetype and core are unchanged. The UI path is apps/discord_bot/pulp_creation_views.py:250 (take).
- Reproduction (audit-us1/p2.py and p7.py): a Pulp hero, Adventurer with core DEX, occupation pulp_archaeologist. ensure(pilot, "Aircraft"), then allocate_archetype({pilot__aircraft: 30}), then set_archetype(same "adventurer", same "DEX"). Output: "dropped (('pilot__aircraft', 30),) left {} check: 0". Changing only the core (DEX to APP) gives the same result for language_foreign__french 20 while climb 10 is kept. After the drop, archetype_skill_keys no longer lists the specialization, because held() lost it.
- What the player sees: "points removed" (pc_arch_dropped) naming Pilot (Aircraft) 30, after re-confirming or re-coring an archetype that lists Pilot. The 30 archetype points go back to the unspent budget.
- No existing test reaches this: test_specializations.py never calls set_archetype after archetype points have gone onto a specialization.
- Fix direction (for the builder): keep = archetype_skill_keys(conn, inv-with-new-archetype), or expand_skills plus the held children of listed families. Pin the class with a test that re-takes the same archetype and changes the core.

### MAJOR M2: definitions are global, permanent and capped, so orphan rows pile up and any one player can lock a family for every server
- Class: specs.ensure commits a skill_defs row the moment a name is chosen or typed, before anything uses it. There is no path that removes a definition (grep "DELETE FROM skill_defs" finds only a test). The 200 cap per family counts every row ever created, on every Discord server.
- Invariants broken: no orphaned specialization rows (brief item 5). Also, one player's action should not block naming for others.
- Where: apps/discord_bot/creation_views.py:694-701 (named calls ensure, then use). For InterestSpecView, the two-field form's points are parsed and validated only after the row exists (:815-831), so a refused or mistyped points value leaves the definition behind. ArchetypeSpecView (:854-859) only carries the key in view state, so pressing Back or letting the view time out leaves a row. ChoiceSpecView behaves the same when the group is not saved. The cap is at cocbot/specializations.py:112-114.
- Reproduction (p3.py): 200 calls of ensure(language_foreign, "Junk n") from one source, then ensure(language_foreign, "French") raises spec_too_many. 30 named Pilot rows push all four book suggestions out of the 25-entry naming menu: "pilot menu: 25 suggested shown: []" (specializations.py:174-178 lists existing rows first and cuts at 25).
- What players see: names typed by players on other servers, including typos and junk, in every naming menu. Once the cap is reached, nobody anywhere can name a new language. Neither the owner nor a Keeper has a command to remove a definition.
- Judgement: sharing definitions is the design (D1). The missing points are cleanup, scope and the abuse case. Either record it as an accepted limit in docs/PULP.md section 7, or create the row only when it is first committed to a pick or to points.

### MINOR m1: /character skill writes values onto the bare family skill, and cannot create a specialization
- Class: the manual-value writer, InvestigatorService.set_skill (cocbot/characters/service.py:551-583), has no is_family guard and never calls ensure.
- Invariant: D5 says the bare family never gains points, and the point of the lane is that the sheet can tell French from Arabic. A hand-entered value is not creation points, but it brings back the ambiguous generic row.
- Reproduction (p2.py and p5.py): a freeform 7e draft, set_skill("Pilot", 50), stores pilot=50. A finished hero, set_skill("Language(Foreign)", 40), stores it. The sheet and /check then show both Language(Foreign) 30 and Language (French) 45. set_skill("Language (German)") on a finished hero fails with "Unknown skill 'Language (German)'." unless someone has already named German somewhere, so a hero who learns a new language in play cannot record it.
- Related: the /character skill and /character allocate autocomplete (apps/discord_bot/characters_cog.py:81-89) filters by all_skill_keys, so it never offers the hero's own specializations. D4 lists the /check autocomplete only, so this is a gap in the design, not a contradiction of it.

### MINOR m2: shared specializations push standard skills out of autocomplete (the result is cut before it is filtered)
- Class: search_skills applies LIMIT across all skill_defs rows, specializations included, and the callers filter to all_skill_keys afterwards.
- Where: characters_cog.py:88 (limit 50) and apps/discord_bot/main.py:206-208 (limit 200).
- Reproduction (p3.py): after 60 language specializations are named (labels starting "A"), the /character skill autocomplete for "lang" returns 0 entries. Language(Own) and Language(Foreign) are both gone, because "Language (" sorts before "Language(". The /check autocomplete (limit 200) loses them once about 200 exist.
- What players see: on every server, typing "lang" offers neither standard language skill.

### MINOR m3: different labels can share one key, and some labels that should match do not
- Slug behaviour (cocbot/specializations.py:82-91, ensure at :105-107). A label that mixes ASCII and non-ASCII keeps only its ASCII part: "Old 汉语" and "Old 日语" both give language_foreign__old, and "法语1" and "日语1" both give language_foreign__1. The second player silently gets the first player's definition and its label ("label stored: 法语1").
- Non-Latin accents are not folded: "Ελληνικά" and "Ελληνικα" give two definitions (u54ab1647 and ub1ea30de). This answers the brief's "differ only by accents" question: Latin labels fold correctly ("Ｆｒｅｎｃｈ" = "French", "Ancient-Greek" = "ancient greek!"); non-Latin labels do not.
- clean_label accepts a punctuation-only label ("!!!") and an invisible one (a lone zero-width space, U+200B). Both get hash keys.

### MINOR m4: a specialization's alias can collide with an existing skill's alias, and the collision is ignored silently
- Where: specializations.py:128-130 inserts aliases with INSERT OR IGNORE into skill_def_aliases, whose PK is (lang, alias) (001_core_schema.sql:35).
- Reproduction (p2.py): naming a language "Own" or "Foreign" creates language_foreign__own, shown as "Language (Own)". Its no-space alias "Language(Own)" is dropped. /check "Language(Own)" resolves to language_own, while "Language (Own)" resolves to the specialization. The two near-identical names reach different skills.

### MINOR m5: legacy interest points on the bare family pass Review and finish silently
- Where: check_creation (cocbot/occupations/rules.py:279-300) flags occupation points on a non-occupation skill, but nothing flags interest points on a family's own skill. evaluate_batch (:435) only blocks raising them.
- Reproduction (p2.py): a row language_foreign (0, 40) on an Antiquarian draft. check_for gives no error and no warning about it, and the row stays in check.rows.
- Severity: the census says the live database has no family rows, so this is hypothetical today. The design's "lowering stays allowed" is honoured.

### NOTES
- n1: The family's ruleset is copied onto each child at creation (specializations.py:120-123). skill_offered reads the parent's ruleset (occupations/service.py:119-122), but the ruleset switch (characters/service.py:97, 475, 502) reads the child's own column. They agree today because all four parents are NULL after 104. They would disagree if a family's flag ever changed.
- n2: Replaying 104_specializations.sql by hand, outside the runner, fails with "duplicate column name" and leaves a transaction open. The runner prevents a second run (schema_migrations). Low risk.
- n3: Legacy picks of a bare family stay in investigator_occupation_picks. load_picks hides them (occupations/service.py:132) and set_slot_picks replaces them, so they are harmless. They are only cleaned up when that slot is saved again.

## 2. What I ran and what each run proves
- tests/test_specializations.py: "23 passed, 21 warnings, 32 subtests passed in 4.54s". The lane's own pins are green on the frozen copy.
- p1.py: names and aliases of the families; no key containing "__" exists before any naming. This set the expected values for m4.
- p2.py: M1 (core change), m1 (/character skill), m5 (legacy points), m3 (slugs), m4 (aliases). Outputs are quoted above.
- p3.py: m2 crowd-out, M2 cap and menu.
- p4.py: point arithmetic. Renaming the named Antiquarian slot from French to German refunds exactly 30 occupation points; French keeps its interest 10 (value 41 to 11) and the totals go (30,10) to (0,10). Clearing the slot leaves picks {} and keeps the interest points. Two languages, one on the named slot and one on the any-slot, both take occupation points (35 spent). A 7e Lore (Dream) gets warn_lore_uncommon. 7e to Pulp keeps the specialization picks and points. Pulp to 7e drops the Pulp occupation and with it every point row, the same behaviour as before the lane. No points are lost or created beyond that.
- p5.py: /check resolution of "Language (French)", "language (french)", "外语 (French)", "外语(French)" and the raw key all give 45 trained. The bare "French" is unknown. Linguist gives 1 bonus die on language_foreign__french and on the bare family.
- p6.py: migrations. A database migrated with files up to 102 only, holding a Pulp draft with lore rows, then the real runner: "apply: ['103_creation_notes.sql', '104_specializations.sql']", then "again: []". skill_defs count and sum of base unchanged (91, 687). Lore's ruleset goes from pulp to None. The new columns exist, with no non-NULL parent_key or spec_label. Existing rows are kept.
- p7.py: M1 with the same archetype and the same core.
- Migration lists in tests/test_occupations.py:346-347, test_playthrough_fixes.py:67-68 and test_pulp_storage.py:64-65 match data/sql (101 to 104).

## 3. Where the code or the trace contradicts the design or the baseline
- Missing from the baseline, and the cause of M1: PulpService.set_archetype and _drop_archetype_points (pulp/service.py:224-263) write archetype points from expand_skills. D1 of the baseline lists only archetype_skill_keys.
- Missing from the baseline: InvestigatorService.set_skill as a writer of any key, the bare families included (m1), and the characters_cog skill autocomplete feeding /character allocate as well (characters_cog.py:326, 331).
- A5 of the baseline says "callers filter by all_skill_keys" but does not say that LIMIT is applied before that filter (m2).
- A1 and C1 of the baseline omit the alias PK (lang, alias) and its INSERT OR IGNORE consequence (m4).
- A2 of the baseline ("rows written only by migrations") is now false by design. Its consequence, permanent global rows with no removal, is not stated in the design (M2).
- D3's "returns the existing child whose slug matches, whatever its spelling" holds, but the slug merges different labels that mix scripts (m3).
- The baseline's UNKNOWNS: the dashboard (apps/dashboard/main.py, 27 lines) reads no skills. Legacy import (cocbot/db/legacy_import.py) writes no skill rows. Rolls store subject_key and subject_label as text with no FK (014). There is no development-phase or improvement-mark code (improvement_mark exists only in 006 and is never read). The Keeper views and campaign cog read no skill keys. The campaign view keeps the investigator id, so held() works in campaign autocomplete.

## 4. Not covered, and denials
- I did not run the full suite or the Discord views beyond test_specializations.py. Nothing reached the lane-U items other than migration 103.
- The picker group-size limit (25) with many held specializations in one category was not exercised; it is a suspicion only.
- Concurrency of ensure under real parallel connections was not tested; I read the code and saw the planted-race test pass.
- Denials: none.
