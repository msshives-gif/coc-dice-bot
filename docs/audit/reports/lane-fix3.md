# Lane FIX3: fix round 3 builder report

Worktree `<fix3-worktree>` (branch fix3, base d6057d1). Changes are uncommitted.
Review thread: `fix-round-3.md`; reviewers' words in `audit-t1-closing.md`, `audit-t2-gpt.md`.

## 1. Build statement and repair statement (written before any edit)

Build: items DX1-DX10 of the review thread, each as a class. No schema change, no new table or
column, no edit outside `apps/discord_bot/`, `cocbot/`, `docs/PULP.md`, `tests/test_pulp_*.py`.
Fail-before evidence: the new pins are run against a scratch copy of d6057d1 (git archive into the
session scratchpad) with only the test files copied in.

| Item | Class | Population (writers / readers) | Repair (mechanism) | Catching check | Planted violation (not a reviewer input) |
|---|---|---|---|---|---|
| DX1 | A confirmation executes what it displayed, or nothing; visibility is decided at Confirm | Writers: `PulpService._run` (scratch, avoid_death, ignore_fumble, halve_sanity, stay_conscious, talent_spend; the next-round prompt is a stay_conscious prompt) and `recover_luck_campaign`. Readers: `pulp_views.start_spend` / `NextRoundView` / `keeper_luck_recovery` / `confirm_then_post` | A `PulpExpectation` (investigator, campaign or none, Luck before, cost) taken from `PulpPreview`; every action takes `expect=`; `_run` compares the resolved hero, campaign, Luck and the planned cost with it in one method after planning and before any write, refusing with one message `pulp_changed`. A replay is answered before the comparison. The service decides visibility in the action's own transaction (`private` on `PulpActionResult` and `CampaignRecovery`, from the campaign rules in force at Confirm); `confirm_then_post` reads it from the result instead of taking it from the prompt | Service: for every spend kind, hero switched / Luck changed / cost changed between preview and action refuse with nothing written; Discord: fumble 10→25, hero switched, private→public and public→private for a spend and for the Keeper recovery | Luck changed by the Keeper between a next-round prompt and its press (round 2) |
| DX2 | A private outcome reaches the Keeper: the campaign history line of a Pulp Luck event carries the outcome | Writer: `CampaignService.pulp_change_in_tx` (ref_id = pulp_events id, unchanged). Readers: `CampaignService._event` (Event), `keeper_text.event_line` (history, Console recent, revert picker) | `_event` joins the referenced `pulp_events.detail_json` for `pulp_*` kinds (no schema change) into a new defaulted `Event.pulp_detail`; `event_line` appends `pulp_text.pulp_event_detail` to the Luck line: Sanity loss asked and resulting with halved/Resilient points, 1D6 / 1D6+1 and hit points healed, the round, the talent, the recovery roll and gain; fumble: the line already says it | History text for each of the seven kinds, public and private campaign, every language | stay_conscious round 3 and a Keeper recovery row in the history |
| DX3 | The Keep button settles the characteristic it names | Writer: `InvestigatorService.keep_core`. Reader/caller: `ArchetypeStepView._keep` | `keep_core(..., core=)` is required; refused (`core_keep_changed`) when the hero's core is now another characteristic; the view passes the core its button displayed | Service pin and Discord pin with two panels | Single-core archetypes: Keep STR (Beefcake) after the other panel chose a POW archetype |
| DX4 | A skill's base follows the ruleset in force, with or without a sheet | `check_target.resolve_check_target` base override | Use `in_force` (already computed) for `base_override` whether or not an investigator exists | Computer Use 05 for coc7e with and without a sheet, 00 for Pulp with and without one; 7e result byte-identical | Pulp default ruleset outside campaigns, no sheet |
| DX5 | A confirmation does not promise a public post it may not make | `confirm_text` footer (six spends + next round), `pp_kp_recover_confirm` | In a campaign the footer says the result follows the campaign's roll visibility when Confirm is pressed (posted, or shown only to the player and kept in the history); outside a campaign it still says posted (always true there); the Keeper recovery prompt says the same | Text pins per language: no unconditional "posted in this channel" in a campaign prompt | halve_sanity prompt in a private campaign |
| DX6 | English-only talent data shown once and never cut silently | (a) `pulp_text.keeper_pulp_field` → `keeper_text.detail_screen`; (b) `TalentsStepView._random` and `save` (random result and saved message) | data_lang for the lines carrying talent and archetype names; the Keeper field is built to fit 1024 and says how many talents more; `detail_screen` no longer slices | Field ≤ 1024, each shown talent once, "N more" count correct; random roll content shows each talent name once in bilingual mode | 4 random talents (setting 4) in bilingual mode; Keeper field in zh with every talent |
| DX7 | Pulp hit-point arithmetic with a maximum of 0 answers politely | Readers: `PulpService._hp` (scratch, avoid_death, heal) and `/pulp wound` (which read hit points itself) | One reader `PulpService.hit_points` refusing unknown and zero maximum (`pulp_hp_max_zero`); the cog uses it | /pulp wound with CON 1 SIZ 1 replies politely | Low-pulp hit points (CON+SIZ)/10 with CON 4 SIZ 5: /pulp cheat_death refused before spending Luck |
| DX8 | `__all__` names only defined symbols | `cocbot/pulp/*.py` | Remove `CoreProblem`; test over every module | The check | A name injected into `data.__all__` is caught |
| DX9 | Checks that cannot fail | `tests/test_pulp_fix2.py` `_sum_check`; CX1 tests and `confirm` helper docstrings | Assert the rows exist (count = heroes) on both branches; docstrings state what direct callback calls show | Mutation: removing the row text fails the check | Zero rows rendered |
| DX10 | docs/PULP.md accurate | Section 7 first bullet, Table outcomes, known limits | Lookups named as working for everyone; DX1/DX2 behaviour documented; twelve known limits appended | Read against the code | - |

## 2. Baseline gaps (mechanics the earlier reports lacked or got wrong)

- A Pulp hero's campaign heal writes no campaign history line at all (`cocbot/pulp/service.py` `_apply`, the `applied is False` branch, now :539-540): it is recorded only in `pulp_events`. The lane-fix2 report and `pp_done_private` ("it is also in the campaign history") read as if every Pulp outcome reaches the history. `/pulp heal` is ephemeral and never public, so it is outside DX2's "what the Keeper would have seen in the public post"; left as it was (assumption A3).
- `/pulp wound` read hit points itself (`pulp_cog.py` d6057d1:204-208) instead of through the service's reader, so the service's refusals never applied to it; that duplication is why DX7 existed. Now one reader, `PulpService.hit_points` (`cocbot/pulp/service.py:563`).
- The visibility of a confirmed outcome was a prompt-time argument of `confirm_then_post` (d6057d1 `pulp_views.py:79,105,153,220`), and the predicate lived in the Discord layer; the service, which ran the action, never knew it. It is now decided in the action's own transaction (`private` on the result).
- With every talent (59) a Pulp hero's Keeper field is 1758 characters only because of bilingual doubling; once English-only data is shown once, all 59 fit in 1024 in every language (measured, `tests/test_pulp_fix3.py::KeeperFieldTests`). The "how many more" path is reachable only with a smaller limit, so it is pinned with planted limits 120/300/600.
- `campaign_events.kind` has no CHECK constraint (`data/sql/013_campaigns.sql:88`) and `ref_id` already points at the `pulp_events` row for every Pulp Luck event (`campaigns/service.py` `pulp_change_in_tx`), so DX2 needed only a read-side join.

## 3. Regime coverage

- coc7e, outside a campaign: `/check` base values unchanged (`base_override` returns None for coc7e; pinned byte-identical CheckTarget for Computer Use 05 with and without a sheet). Every `/pulp` action still refuses for a 7e hero before a prompt, as before.
- coc7e, inside a campaign: history lines of non-Pulp events are unchanged (the join matches only `pulp_*` kinds, `pulp_detail` stays None); a 7e campaign channel's Computer Use without a sheet stays 05 (pinned with `COC_DEFAULT_RULESET=pulp` to show the campaign wins).
- Pulp, outside a campaign: DX1 expectation checks hero and Luck and cost, campaign None; outcome never private; prompt footer still says posted (true there). Computer Use 00 with and without a sheet (Pulp default).
- Pulp, inside a campaign: DX1 adds campaign id; visibility decided at Confirm (public↔private pinned both ways for every spend and the Keeper recovery); prompt footer is visibility-conditional; history lines carry outcomes in public and private campaigns; Keeper without a sheet gets Computer Use 00.

## 4. Verification

Command (worktree root): `<repo>/.venv/Scripts/python -m pytest tests/test_pulp_*.py tests/test_discord_layer.py tests/test_creation_ux.py tests/test_roll_discord.py tests/test_keeper_discord.py tests/test_m2_ux.py tests/test_campaigns.py tests/test_check_target.py tests/test_service.py tests/test_migrations.py -q` (22 files). Import check printed `<fix3-worktree>\cocbot\__init__.py`.

- Before (d6057d1, unmodified worktree): **446 passed, 2554 subtests passed**.
- After: **483 passed, 2645 subtests passed**, 0 failed (37 new tests: 27 in `tests/test_pulp_fix3.py`, 10 in `tests/test_pulp_fix3_discord.py`).

Fail-before: `git archive d6057d1` extracted to the session scratchpad with only the two new test files copied in: **89 failed, 9 passed** (counting subtests). Tests that use no new API and so show behaviour, with the d6057d1 output:
- `Fix3PlayTests::test_cheat_death_prompt_for_ada_never_charges_bea`, `test_campaign_fumble_cost_raised_between_prompt_and_press`, `test_planted_next_round_prompt_after_luck_changed`: d6057d1 answered "✅ Done — the result is posted in the channel." (charged).
- `test_campaign_made_private_between_prompt_and_press`, `test_keeper_recovery_made_private_between_prompt_and_press`: d6057d1 posted publicly ("Done — the result is posted"); `test_campaign_made_public_between_prompt_and_press`: no public post (0 != 1).
- `test_private_campaign_prompt_does_not_promise_the_channel`: prompt contained "The result is posted in this channel."
- `test_wound_with_a_maximum_of_zero_answers_politely`: `ValueError: need max_hp >= 1`.
- `Fix3CreationTests::test_keep_from_an_old_panel_settles_nothing`: d6057d1 answered "Kept **APP** 50 as the core characteristic." from the DEX panel.
- `test_random_roll_shows_each_talent_as_often_as_english`: Quick Healer 6 times in bilingual vs 2 in English.
- `SkillBaseTests` (3 tests): Computer Use 5 where Pulp is in force without a sheet.
- `HistoryDetailTests` (2 tests): line "reduced a Sanity loss: Luck 99 → 89" without the loss; "stayed conscious: Luck 79 → 75" without the round.
- `KeeperFieldTests::test_small_list_shown_once_in_bilingual_mode`: Keen Vision 2 times; `ExportTests::test_every_exported_name_is_defined`: `cocbot.pulp.rules` fails (CoreProblem).
- Tests that call the new API (`expect=`, `keep_core(core=)`, `hit_points`, `keeper_pulp_field(limit=)`) fail at d6057d1 with TypeError/AttributeError; their behaviour is covered by the Discord tests above.
- DX9 mutation (scratch copy of the fixed tree, `recovery_table` made to drop every 2D10+10 row): d6057d1's `RecoveryRowTests` **passed**; the fixed one **failed** ("0 != 1").

Per test (file::name — what it pins — source of the expected value):
- tests/test_pulp_fix3.py::ExpectationTests::test_control_unchanged_prompt_runs_and_charges_what_it_showed — control: each spend with its expectation runs and charges the previewed cost — preview cost = book costs (PULP.md 2.2-2.6).
- ::test_hero_switched_between_prompt_and_press_every_kind — DX1 hero field, all six kinds, nothing written — repair statement.
- ::test_luck_changed_between_prompt_and_press_every_kind — DX1 Luck field, all six kinds.
- ::test_campaign_cost_changed_fumble_10_to_25 — DX1 cost field (T2 input); ::test_planted_campaign_turns_halving_off_between_prompt_and_press — planted cost change 9 → 1 (2.5: halve 4 = 8, Resilient 1).
- ::test_campaign_in_the_expectation_is_compared — DX1 campaign field.
- ::test_replay_answers_with_the_stored_result_before_comparing — replay unchanged (brief).
- ::test_visibility_is_decided_when_the_action_runs — every kind, public→private and private→public; ::test_keeper_recovery_visibility_at_confirm.
- ::HistoryDetailTests::test_every_kind_in_a_private_campaign, ::test_also_in_a_public_campaign — DX2, all seven Luck kinds plus pulp_hp lines, en/zh/both, and the Keeper Console recent field — numbers from book rules (2.5 halving rounded down, Resilient 1 for 1; 2.6 round 3 = 4; 2.2/2.3 dice; 2.9 2D10+10 branch) and T2's two Sanity inputs.
- ::KeepCoreTests::test_two_panels_adventurer_dex_then_app (T2 input), ::test_planted_single_core_archetypes — DX3.
- ::SkillBaseTests (3) — DX4: 7e CheckTarget equal to the d6057d1 value (05, "base — no active investigator"), Pulp 00 (PULP.md 1.16) with and without a sheet; Keeper in a Pulp campaign; planted Pulp default and 7e campaign.
- ::ConfirmWordingTests (3) — DX5 every spend kind in every language; personal control; Keeper recovery text.
- ::KeeperFieldTests (3) — DX6(a): all 59 talents, each once, field ≤ 1024, detail_screen field equal (no slice); planted small limits with the correct "more" count; small list once in bilingual.
- ::ZeroMaximumTests (2) — DX7 CON 1 SIZ 1 (T2 input); planted low-pulp (4+5)/10 = 0, cheat_death refused with Luck and rows unchanged.
- ::ExportTests (2) — DX8 over every `cocbot.pulp` module; planted bogus name caught.
- tests/test_pulp_fix3_discord.py::Fix3PlayTests (8) and ::Fix3CreationTests (2) — as listed under fail-before; expected Luck values from 2.3/2.4/2.6 and 2.9.
- tests/test_pulp_fix2.py::RecoveryRowTests — DX9 now asserts the row count per branch.

UNCOVERED:
- Live Discord behaviour (dispatch to a stopped view, ephemeral follow-ups on a refused confirm); only mocked interactions.
- Accuracy of the new Chinese strings (written by me, not reviewed by a speaker).
- The order of refusals inside one action: when the change itself makes the action refuse (e.g. Luck now below the cost, the new hero lacks the talent), that action's own refusal answers instead of `pulp_changed`; nothing is written either way. Not pinned as a message.
- The Re-roll button of an old Archetype panel (same family as DX3: it re-rolls the hero's current core, not the one its label names). Not in DX3's text; not changed (see A4).
- `/pulp heal` in a campaign still writes no campaign history line (A3).

## 5. Changes (file:line, after the edit)

- cocbot/pulp/service.py:108 `PulpActionResult.private`; :119-140 `CampaignRecovery.private`, `private_outcome` (moved from pulp_views), `PulpExpectation`; :178 `PulpPreview.expected()`; :477-481 `_run(expect=)`; :496 the call; :504-516 `_check_expected` (the one decision point); :528 result `private`; :563-572 `hit_points` (was `_hp`; refuses a 0 maximum); :584, :595, :783 callers; :698-768 `expect` on the six spends; :866 recovery `private`; :873-874 `__all__`.
- apps/discord_bot/pulp_views.py:10-13 docstring; :28 import `private_outcome` from the service (re-exported); :74-82 `confirm_then_post` without `private`; :101 visibility from the result; :149-152 expectation passed on Confirm; :168, :195-198, :215-216 callers.
- apps/discord_bot/pulp_cog.py:19, :21 imports; :204-210 `/pulp wound` via `PulpService.hit_points`.
- apps/discord_bot/pulp_creation_views.py:33 import `data_lang`; :191 `self.core`; :285-289 `_keep` passes it; :421-422 saved message; :436-441 random roll lines.
- cocbot/characters/service.py:354-370 `keep_core(core=)` refusing `core_keep_changed`.
- cocbot/characters/check_target.py:140-144 override from `in_force`.
- cocbot/campaigns/service.py:107-108 `Event.pulp_detail`; :612-622 `_event` LEFT JOIN.
- cocbot/ui/keeper_text.py:15 import; :116-120 detail on the Luck line; :158-161 no slice.
- cocbot/ui/pulp_text.py:6-11 docstring and `json`; :31 `FIELD_LIMIT`; :215-218 footer; :403-426 `keeper_pulp_field`; :429-460 `pulp_event_detail`; :471-472 `__all__`.
- cocbot/i18n.py:919-920 `pp_kp_recover_confirm` reworded; :1080-1104 FIX3 block (pulp_changed, pulp_hp_max_zero, core_keep_changed, pp_confirm_footer_campaign, pp_kp_talents_more, ev_pulp_detail_*).
- cocbot/pulp/rules.py:352 `CoreProblem` removed from `__all__`.
- docs/PULP.md:66-78 Table outcomes (DX1, DX2, DX6); :144-148 section 7 first bullet; :160-186 known limits (DX7 plus the twelve queued).
- tests/test_pulp_fix2.py:93-97 row count; :245, :275, :299, :302 `keep_core(core=)`. tests/test_pulp_fix2_discord.py:69-72, :94-96, :115-116 docstrings. tests/test_pulp_discord_play.py:135-139 `confirm` docstring. New: tests/test_pulp_fix3.py, tests/test_pulp_fix3_discord.py.
- Line endings: `cocbot/pulp/service.py` and the two new test files written CRLF like the rest of the tree.

## 6. Assumptions, denials, long-running jobs

Assumptions (need a decision only if the dispatcher disagrees):
- A1 (DX1): `expect` is optional on the service actions (None = no comparison) so direct service callers and existing tests keep working; every Discord confirmation passes it. The comparison is one method after planning and before any write, so an action that the change itself makes impossible gives that refusal rather than `pulp_changed`.
- A2 (DX1): `private` is stored in the event's `detail_json` (JSON, no schema change). Rows written before this change read back as not private; replays are always shown privately anyway.
- A3 (DX2): `/pulp heal` in a campaign keeps writing no history line (it is ephemeral, never a public post, and the Keeper applies its number); the detail is attached to the Luck line only, not to the separate `pulp_hp` line. Ignoring a fumble adds nothing: its line already says it.
- A4 (DX3): only Keep was changed, as the item says. The stale Re-roll button is the same family; I did not add a second check unasked (stop condition). Flag for the dispatcher.
- A5 (DX7): the refusal of a 0 maximum is in the service's single hit-point reader, so Scratch, Avoiding Certain Death and `/pulp heal` refuse too (Avoiding Certain Death would otherwise take all Luck to heal nothing). PULP.md section 7 says so.
- A6 (DX6): all 59 talents fit the Keeper field once English-only data is shown once; the "N more" marker is shown in data_lang (English in bilingual mode).
- A7 (DX10): section 7's first bullet says `/pulp table` "changes no sheet" rather than "changes nothing", because in a private campaign a participant's table roll is logged in the campaign history.

Denials: none. Long-running jobs: none (each test run 70-77 s, run in the foreground with a 270 s timeout).

Not committed. Scratch copies used for fail-before evidence are in the session scratchpad (`<scratch>/fix3/`), disposable.
