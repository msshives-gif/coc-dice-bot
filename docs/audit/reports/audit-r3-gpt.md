# Audit R3 report

## Blocker

1. **Pulp heroes can finalize without archetype, talents, occupation, or skill budgets.**  
   `cocbot/characters/service.py:356-379` applies Pulp validation only when `occupation_id` exists; otherwise any sheet with characteristics and Luck becomes ready. `tests/test_pulp_creation.py:392-393` explicitly enshrines this bypass. Book pp. 15, 23-34 require archetype, talents, occupation, and skill allocation. Concrete: create Pulp hero, enter nine values, call `finalize()` with no occupation → ready hero with no archetype or talents. **Confidence: high.**

## Major

2. **Characteristics can be rolled before choosing the mandatory core characteristic.**  
   `cocbot/characters/service.py:194-205,262-280` initializes Pulp creation at “characteristics” and passes `core=None`; `cocbot/mechanics/generation.py:103-110` then rolls every characteristic by the standard formulas. Later, `cocbot/pulp/service.py:160-189` permits setting or changing the archetype without rerolling. Book pp. 15 and 23 require archetype first and `(1D6+13)×5` for its core. Concrete: roll all ones before choosing Beefcake, then choose it → STR 15 is accepted instead of the legal 70-95 core range. **Confidence: high.**

3. **Pulp talent bonus dice and reminders are disconnected from actual rolls.**  
   `cocbot/pulp/rules.py:275-299` computes modifiers, but no production caller uses it; `cocbot/rolls/service.py:168-201` only uses the caller-supplied `bonus_penalty`. `tests/test_pulp_actions.py:78-86` tests the isolated helper, not integration, so the test is vacuous for table behavior. Book pp. 24-26 grants these effects. Concrete: a Keen Vision hero rolls Spot Hidden with the default zero bonus dice. **Confidence: high.**

4. **Psychic Power grants access far beyond the book and does not preserve the chosen power.**  
   `cocbot/occupations/service.py:101-105` exposes all five psychic skills to every Pulp hero; `:157-169` suppresses every psychic warning once Psychic Power is held. `data/pulp/talents.json:305-319` models the talent as unlocking `@psychic`, although its own summary says one power. Book pp. 25 and 83 restrict access to the Mystic/Occultist/Yogi routes at Keeper discretion and describe choosing a psychic power. Concrete: a Beefcake Author with Psychic Power can fund Divination and Telekinesis together and finish without a warning. **Confidence: high.**

5. **Changing an existing campaign to Pulp commonly leaves core Luck spending disabled.**  
   `cocbot/campaigns/rules.py:32-43,63-96` permits `ruleset="pulp"` with `luck_spending=False`; `cocbot/campaigns/service.py:667-680` preserves the old false value when only the ruleset changes. Book p. 60 makes spending Luck on rolls a standard Pulp rule. Concrete: create a normal campaign, call `set_rules(..., ruleset="pulp")`, then attempt to improve a skill roll with Luck → `luck_rule_off`. **Confidence: high.**

6. **Laborer and Tribe Member budgets contradict the authoritative printed formulas.**  
   `data/pulp/occupations.json:4388-4401,6737-6750` encodes DEX/STR as alternatives; `cocbot/occupations/rules.py:71-88` therefore selects only the higher one. Book pp. 31 and 33 print `EDU×2 + DEX×2 + STR×2`. `tests/test_pulp_data.py:156-166` knowingly asserts the substituted formula rather than the book. Concrete: EDU 60, DEX 70, STR 80 yields 280 points instead of 420. **Confidence: high.**

7. **Luck-action APIs do not enforce their trigger or successive-round state.**  
   `cocbot/pulp/service.py:405-431,474-483` accepts Scratch/Avoid Death at any HP and trusts a caller-supplied consciousness round number without relating it to prior events. Book p. 61 requires damage/death circumstances and successive costs of 1, 2, 4…. Concrete: call `stay_conscious(round_number=1)` on two successive rounds → costs 2 total instead of 3; Scratch at maximum HP still irreversibly removes 20 Luck. **Confidence: high.**

## Minor

8. **The Pulp age range is not enforced.**  
   `cocbot/characters/service.py:33,215-223` accepts ages 1-150 for every ruleset. Book p. 23 requires 15-90. Concrete: `create(..., ruleset="pulp", age=1)` succeeds and can finalize. **Confidence: high.**

9. **Quick Healer and successful daily Medicine are stacked to 4 HP without book support.**  
   `cocbot/pulp/rules.py:158-173` adds Medicine’s point atop Quick Healer; `tests/test_pulp_actions.py:57-65` labels 4 as an assumption. Book p. 66 states Quick Healer heals 3/day and successful Medicine increases natural healing to 3/day. Concrete: both flags return 4 rather than 3. **Confidence: medium.**

10. **Keeper-authorized creation exceptions are impossible.**  
    `cocbot/occupations/rules.py:245-251,406-412` always rejects allocated Cthulhu Mythos and enforces the technical 200 ceiling passed from `cocbot/occupations/service.py:417-444`. Book p. 34 permits Mythos points with Keeper agreement; p. 60 permits skills over 100 at Keeper discretion without a 200 cap. Concrete: Keeper-approved Mythos +5 or a total skill of 201 is rejected. **Confidence: high.**

11. **The database does not preserve the ruleset invariant enforced by application code.**  
    `data/sql/006_investigator_collection.sql:20` has no ruleset CHECK, while `cocbot/db/repo_investigators.py:15-20,145-155` exposes it as directly updatable. Concrete: `repo.update(..., {"ruleset":"dnd"})` commits; loading succeeds, then derived-stat calculation raises from `normalize()`. **Confidence: high.**

12. **Campaign Luck recovery is not idempotent when everyone is skipped.**  
    `cocbot/pulp/service.py:522-552` represents a request only through per-participant event rows. If all active participants have null Luck, no row records the request; the same request ID later runs again. Partial replays also return `skipped=()` instead of the original skipped IDs. **Confidence: high.**

## Checked and correct

- All four JSON files parse; keys are unique: 22 archetypes, 40 talents, 68 occupations, and roll-table counts 10/10/19/20.
- Pulp core/Luck dice formulas, doubled HP, low-Pulp HP, and removal of age-based MOV penalties match pp. 23 and 42 when invoked with valid state.
- Luck recovery, fixed special-spend costs, Pulp improvement-check suppression, and wound thresholds match pp. 61-62 and 66.
- Standard 7e characteristic, HP/MOV, and 99-at-creation branches remain present; I did not re-report the already-queued Pulp-skill leakage.
- Migration 100 is additive, retains old defaults, cascades talents, and protects Pulp event rows from ordinary update/delete.
- `git diff --check 28dc1fe 0f0aeaf` passed.

## Not reached

- Per instruction, I ran no working-tree test suite and read no `.env` file.
- I did not complete a word-for-word reconciliation of every contact, skill, and prose summary across all 68 occupations, nor review the out-of-scope Discord layer.
- Access denials: none.

## Dispatcher dispositions

Reviewer: GPT-5.6 Sol through codex exec, read-only (Astra 6.3 needs codex 0.177 or later; this machine has 0.167.1).

| # | Disposition |
|---|---|
| 1 | by design, not a blocker: the no-occupation finish is upstream's "basic sheet" (status ready, `creation_validated` 0), kept so an existing paper hero can be entered by its numbers. Fix round: the finish message for a Pulp basic sheet lists what was not checked (archetype, talents, skill points) |
| 2 | fix (same as R1 finding 1) |
| 3 | in progress: lane C2 wires `check_modifiers` into /check; verify after C2 |
| 4 | fix: warn when points sit on more than one psychic skill per Psychic Power talent; add a note when the hero is not a Mystic, Occultist or Yogi (book p. 86 limits psychic skills to those at the Keeper's discretion, while the talent table on p. 25 is open to all) |
| 5 | fix (same as R1 finding 5) |
| 6 | kept, dispatcher judgement flagged to the owner: every comparable occupation prints "or"; the entries stay unverified with the printed text in their issue note. The owner may overrule |
| 7 | fix: Scratch refused at maximum hit points; the stay-conscious result offers the next round at the doubled cost so the sequence 1, 2, 4 is followed |
| 8 | fix: a Pulp hero's age, when given, must be 15 to 90 (book p. 23) |
| 9 | kept as an interpretation (the book says the Medicine success raises that day's healing "by one hit point"); stated in docs/PULP.md |
| 10 | no change: creation takes no Cthulhu Mythos points; a Keeper-agreed value is set afterwards with /character skill; the 0-200 range is a technical limit. Stated in docs/PULP.md |
| 11 | fix: triggers in 100_pulp.sql reject an unknown ruleset on insert and update |
| 12 | fix: campaign Luck recovery records the request once at campaign level so a replay with everyone skipped, or partly skipped, returns the first result |
