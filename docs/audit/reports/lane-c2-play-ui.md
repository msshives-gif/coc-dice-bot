# Lane C2 report: Pulp at the table in Discord

Builder: lane C2 (lane-c2-play-ui). Brief: "Lane C2: Pulp at the table in Discord". Nothing committed. Base: 28dc1fe plus lanes A, B1, B2 (and C1 working in parallel) in the working tree.

**Status:** items 1-8 done. No existing test was edited.

**Test run:** 243 passed and 1686 subtests passed. The run covered my file plus test_roll_discord, test_keeper_discord, test_m2_ux, test_discord_layer, test_campaigns, test_pulp_actions, test_pulp_engine and test_rolls, with `COC_DEFAULT_RULESET=coc7e` set.

Without that setting, 24 existing tests fail in files I did not touch. The cause is a new `.env` (finding F1).

## 1. Build statement

What I built: the Discord layer for Pulp at the table. It has four parts.
- **/check talent dice:** the talent bonus die, named in the result, plus reminders for conditional talents.
- **Pulp wording for Luck:** in the Spend Luck prompt and in `/rolls`.
- **A /pulp command group of 14 subcommands:** the six Luck spends (each confirmed privately, then posted publicly), recover, wound, heal, table, talents, talent_add, talent_remove and reference.
- **Keeper side:** Pulp fields on `/keeper rules`; a ruleset line on `/campaign info`; `/keeper luck_recovery`; archetype and talents in the Keeper Console detail.

Also: a start-up check of `COC_DEFAULT_RULESET`, and a corrected improvement reason under Pulp (item 7). New code lives in `pulp_cog.py`, `pulp_views.py` and `cocbot/ui/pulp_text.py`.

Where each expected value comes from:
- **Numbers:** `cocbot/pulp/rules.py` and `PulpService` (read before use). Their sources are the book examples in docs/audit/plan.md:
  - p. 60: Dodge 35, roll 63, 56 Luck buys 07.
  - p. 61: loss 8 costs 16 and becomes 4; loss 20 costs 40 and becomes 10, and Resilient then removes 5 more for 5 Luck; staying conscious costs 1, 2, 4.
  - p. 62: Luck 4, roll 36, gains 2D10+10.
  - p. 66: maximum 22 at 8 HP, 18 damage is dying and 22 is dead; maximum 34 at 17 HP, 19 damage is dying.
- **Which talents give dice:** `check_modifiers` and talents.json.
- **Campaign switches:** `CampaignRules`.
- **Discord limits:** the brief (25 options, 25 choices, 100 characters, 2000 per message).
- **Language parity:** the rule in tests/test_m2_ux.py (both languages present, same placeholders).

Population covered:
- every Pulp action the service exposes: scratch, avoid_death, ignore_fumble, halve_sanity, stay_conscious, talent_spend, recover_luck and recover_luck_campaign;
- every rule function the brief names: wound_outcome, healing, roll_table (four tables), random_talents and check_modifiers;
- every new `CampaignRules` field;
- every `pp_` catalogue string;
- every command in the tree, for the limits.

Not covered: the "talents allowed" field (`pulp_talents`) is only shown and set here. Using it at creation belongs to C1.

## 2. Baseline

docs/audit/mechanics-baseline.md at 28dc1fe. Traces relied on:
- T5: /check, `plan_check` and `roll_check`, the Luck flow, `improvement_eligible`.
- T6: `CampaignRules`, `set_rules`, `/keeper rules`.
- T1: the HP maximum via `derived()`.
- T3: storage of `ruleset` and talents.

Read and checked: T5.1 (main.py /check, now at :106-151), T5.2, T5.3, T6.1, T6.2 (`set_rules` at campaigns/service.py:667; `/keeper rules` now at campaign_cog.py:317).

## 3. Baseline gaps

- **G1.** `MAX_BONUS_PENALTY_DICE` is 5 (cocbot/mechanics/dice.py:14), not 2. The /check talent die is clamped to that value.
- **G2.** The baseline does not cover `cocbot/pulp/service.py`. Two things I needed from it:
  - `PulpService._resolve` (service.py, "actions at the table") is the only place that encodes which hero acts in a channel, including decision D4. I call it from apps (A7).
  - No service method previews an action's cost, applies healing, or stores a heal with a request id (A1, A3).
- **G3.** `cocbot/config.py:14-26` loads `<repo>/.env` when imported, with `override=False`. So a `.env` changes the default ruleset for the whole test suite (F1).

## 4. Usage evidence

None exists (never deployed). No decision of mine needed it.

## 5. Regime coverage

**coc7e outside a campaign**
- /check, the Luck prompt and `/rolls` are unchanged. No talent dice: the hero has none, and the profile is gated anyway.
- Every `/pulp` command except `table` and `reference` refuses politely with `pp_needs_pulp_hero`, offers no buttons and changes nothing (tested).

**pulp outside a campaign**
- /check adds the talent die automatically and names it. Reminders are listed.
- The Luck prompt states the Pulp improvement rule. `/rolls` shows "not earned — Luck was spent on this roll (Pulp rule)".
- The six spends confirm, then post publicly, and change the personal sheet.
- `/pulp recover` rolls and saves.
- `/pulp heal` saves HP, capped at the maximum.

**coc7e campaign**
- No talent dice, even for a Pulp hero (the profile's ruleset decides).
- `/pulp` spends refuse with `pp_needs_pulp_campaign`, which names `/keeper rules`.
- `/keeper luck_recovery` refuses.
- `/campaign info` shows "Ruleset: standard Call of Cthulhu 7e".
- `rules_summary` is unchanged (tested in en and zh).

**pulp campaign**
- Spends use campaign values. The personal sheet is unchanged (tested).
- Each optional switch refuses before the prompt.
- A prompt opened before the Keeper switches a rule off is refused on Confirm (tested).
- The Luck cap shows in the prompt.
- `/pulp recover` points to the Keeper. `/keeper luck_recovery` is Keeper-only and posts one table.
- `/pulp heal` shows the number for the Keeper and does not apply it.
- The Keeper Console detail shows archetype and talents.

**Campaign channel, Keeper or non-member:** refused with B2's `pulp_campaign_channel` (tested for `scratch`).

## 6. Verification

Command, from the repo root:

```
COC_DEFAULT_RULESET=coc7e .venv/Scripts/python -m pytest tests/test_pulp_discord_play.py tests/test_roll_discord.py tests/test_keeper_discord.py tests/test_m2_ux.py tests/test_discord_layer.py tests/test_campaigns.py tests/test_pulp_actions.py tests/test_pulp_engine.py tests/test_rolls.py -q
```

Result: **243 passed, 1686 subtests passed.** For comparison, my baseline before any edit was 168 passed and 1034 subtests over the first eight of those files. My file alone, without the setting (it patches the setting itself): 33 passed, 184 subtests.

All tests below are in tests/test_pulp_discord_play.py, class PulpDiscordTests.

| Test | Pins | Expected value from |
|---|---|---|
| test_check_adds_unconditional_talent_die_and_lists_reminders | Keen Vision +1 die named; Night Vision reminder; stored bonus_penalty 1 and natural 23 from fed dice; `talents:False` gives 0 and 73 with no line; STR gets nothing | talents.json, check_modifiers |
| test_check_talent_die_respects_the_dice_limit | at the limit (5) the die is not added and a line says so; −1 + 1 = 0 | dice.py MAX_BONUS_PENALTY_DICE |
| test_check_talents_not_applied_under_a_standard_campaign | Pulp hero in a coc7e campaign: no talent die | B1 regime rule |
| test_p60_dodge_example_and_pulp_prompt | Dodge 35, roll 63: "Extreme: −56 Luck"; result 07; Luck 0; Pulp forfeits note; `/rolls` Pulp reason | p. 60, PULP.md 2.8 |
| test_improvement_wording_for_an_upgraded_natural_success | Pulp: "Luck was spent", not "reached with Luck"; coc7e control still "earned" | item 7, PULP.md 2.8 |
| test_campaign_luck_cap_shows_in_prompt | cap 10 shown | PULP.md 2.20 |
| test_scratch_confirm_post_and_replay | prompt arithmetic; nothing before Confirm; public post; Luck 30, HP 14; replaying the same id changes and posts nothing; Cancel changes nothing | p. 61 |
| test_scratch_never_above_maximum | 22 + 2 = 24 with a 6 rolled | p. 61 |
| test_cheat_death_spends_every_point | "**every** Luck point", 45 − 45 = 0, 3 + 1; refused at 29 | pp. 61, 67 |
| test_shrug_fumble | 50 − 10 = 40, "still fails" | p. 61 |
| test_p61_sanity_examples | 8 costs 16, becomes 4; SAN unchanged; 20 with Resilient 5: cost 45, final 5 | p. 61, plan.md |
| test_p61_staying_conscious_three_rounds | 1, 2, 4 | p. 61 |
| test_talent_luck | autocomplete offers only talents with a cost; Tough Guy 10; a talent with no cost is refused | talents.json |
| test_p62_recover_outside_and_inside_a_campaign | 36 against 4: "higher", 2D10+10: 3 + 7 + 10, 4 + 20 = 24; campaign channel points to the Keeper | p. 62 |
| test_p66_wound_examples_are_read_only | 22/8: 18 dying, 22 dead; 34/17: 19 dying; CON roll; just hurt; HP unchanged | p. 66 |
| test_heal_personal_and_campaign | First Aid 3 saved; Extreme 4; Quick Healer + Medicine = 4, capped at 24; in a campaign only shown | PULP.md 2.15 |
| test_tables_are_public | real-time 6: Flee in panic; insane 20 with add hint; failed casting; summary; random talents with a repeat re-rolled | tables.json, PULP.md 1.8 |
| test_talents_list_add_remove | add pulp and insane talents, list, autocomplete leaves out held talents, remove, duplicate refused | service A5 |
| test_reference_topics_in_every_language | 10 topics × 3 languages, each 2000 characters or fewer | brief |
| test_standard_7e_hero_is_refused_politely | 11 commands refused with no view; no rows in pulp_events; nothing changed | brief |
| test_no_hero_and_keeper_in_campaign_channel | no hero; Keeper in a campaign channel | service D4 |
| test_campaign_spend_uses_campaign_values | campaign 30 and 15; personal 50 and 24 | B2 item 7 |
| test_campaign_rule_switches_turn_each_spend_off | three switches refused; a switch made after the prompt is refused on Confirm, with no post | PULP.md 2.20 |
| test_fumble_cost_25_in_campaign | 50 − 25 = 25 | PULP.md 2.20 |
| test_keeper_luck_recovery | player refused; Keeper table row "4 → 24"; replay changes nothing | p. 62 |
| test_keeper_luck_recovery_needs_pulp_rules | coc7e campaign refused | brief |
| test_keeper_rules_and_campaign_info | ruleset line for both rulesets; Pulp summary; hint when Luck spending is off; a player cannot change rules | brief item 4 |
| test_standard_rules_summary_unchanged | coc7e summary equals the old template (en, zh) | upstream behaviour |
| test_keeper_console_detail_shows_archetype_and_talents | "Archetype: Beefcake (core characteristic STR)", "Talents: Keen Vision"; field absent for coc7e | brief item 4 |
| test_chinese_flow | zh prompt and arithmetic | brief |
| test_every_new_string_has_both_languages | all `pp_` keys (111): same placeholders, zh different from en and actually Chinese, render in en/zh/both | test_m2_ux rule |
| test_discord_limits | at most 100 top-level commands; at most 25 subcommands, options and choices; descriptions and choice names at most 100 characters | Discord limits |
| test_unknown_default_ruleset_stops_start_up | SystemExit naming coc7e and pulp; valid values pass | item 7 |

**Fail-before (mutation) checks**, run in a scratch copy that has since been deleted. Each mutation was caught by the tests named in brackets:
- M1: Pulp improvement branch removed. 2 failed (upgraded, p60).
- M2: talents never applied. 2 failed (check_).
- M3: Pulp prompt lines removed. 3 failed.
- M4: no public post. 7 failed.
- M5: no ruleset gate in the spends. 6 failed.
- M6: Certain Death switch removed from the preview. 1 failed.
- M7: Pulp field removed from the Keeper detail. 1 failed.
- M8: start-up check removed. 1 failed.
- M9: heal not clamped. 1 failed.
- M10: recovery request_id dropped. 1 failed.
- M11: spend request_id dropped. 1 failed.

**UNCOVERED** (no test of mine reaches these):
- The public post when Discord rejects the follow-up (`HTTPException` path).
- The `talent_add` autocomplete when `namespace.kind` is missing (defaults to pulp).
- A Lucky die in `recovery_text` and `recovery_table` (rendered, not asserted).
- The `skipped` line of the recovery table.
- `talent_change_text` skill changes (Mythos Knowledge starting skill).
- Bilingual (`both`) rendering of the /pulp prompts beyond the catalogue render test.
- `/pulp heal` for a hero whose HP is unknown.
- Whether Discord actually posts a follow-up from an ephemeral component publicly. Needs the live check in docs/MANUAL_TESTING.md.

## 7. Changes

| File | Change |
|---|---|
| apps/discord_bot/pulp_cog.py | New (339 lines). PulpCog `/pulp` group of 14 subcommands; choice lists; hero resolution through `PulpService._resolve` |
| apps/discord_bot/pulp_views.py | New (93 lines). `confirm_then_post` (Confirm id = request_id; replay is private and posts nothing); `keeper_luck_recovery`; `rng()` |
| cocbot/ui/pulp_text.py | New (399 lines). Every text builder; `confirm_text` previews; `check_talents`; reference |
| apps/discord_bot/main.py | :12 import; :54 cog registered; :113, :121-147 /check `talents` option and talent dice; :151-155 talent lines passed on; :224-236 `check_default_ruleset`, called from `main()` |
| apps/discord_bot/roll_views.py | :57-78 `roll_embed(..., extra_lines)`; :87-90 and :126-129 views carry `extra_lines`; :114, :166, :182-185 passed through |
| apps/discord_bot/campaign_cog.py | :21, :23 imports; :121 ruleset line in `/campaign info`; :206-214 choice lists; `/keeper rules` six new options appended after the existing ones (existing positional calls unchanged), `**pulp` at :344, hint at :352-353; :357-366 `/keeper luck_recovery`; :368 autocomplete |
| cocbot/ui/roll_text.py | :7-8 imports; :46 Pulp prompt lines; :95-96 Pulp improvement reason (item 7) |
| cocbot/ui/keeper_text.py | :15 import; :26-36 `rules_summary` adds the Pulp block only for Pulp profiles; :151-154 Pulp field in the Keeper detail |
| cocbot/i18n.py | :835-1058, one marked block "BEGIN/END lane C2", 111 `pp_` keys. No other line touched. Duplicate-key scan of CATALOG: none |
| docs/MANUAL_TESTING.md | New section "Pulp Cthulhu at the table (lane C2)", :227-277 |
| tests/test_pulp_discord_play.py | New: 33 tests |

`apps/discord_bot/keeper_views.py` is unchanged. I reused its `ConfirmView` and `render_detail` as they are; the detail field comes from keeper_text.

Existing test assertions edited: none.

## 8. Assumptions, findings, denials, long-running jobs

**Assumptions** (each needs a decision or an audit look):
- **A1 (rule logic outside the services).** `cocbot/ui/pulp_text.confirm_text` repeats the cost and refusal checks of each `PulpService` plan: costs, the campaign switches, Luck short, Resilient. It does so to show arithmetic and refuse before a Confirm button appears. The service decides again on Confirm, and a test pins that a switch made after the prompt is refused then. No service preview method exists. A `PulpService.preview_*` in lane B would remove the duplication.
- **A2.** The /check talent die is added to the player's `bonus_penalty` (bonus and penalty dice cancel) and clamped to `MAX_BONUS_PENALTY_DICE` (5), with a line saying so. Talent dice apply only when the roll's rule profile is Pulp, so a Pulp hero in a coc7e campaign gets none.
- **A3.** `/pulp heal` computes `min(max, hp + amount)` in apps (pulp_cog.py, heal). `set_resources` rejects values above the maximum, and no service method applies healing. The heal has no request id and is not idempotent; a slash command is not replayed, but the command can be run again. Candidate for a `PulpService.heal`.
- **A4.** All six spends, the Keeper recovery table and `/pulp table` always post publicly, even in a campaign whose roll visibility is private. The brief calls them table events.
- **A5.** For a Keeper or non-member in a campaign channel, `wound`, `heal` and `talents` use B2's `pulp_campaign_channel` refusal. Its wording ("would change your personal sheet") is slightly off for the read-only `wound`.
- **A6.** `/keeper luck_recovery` shows a confirmation first, so the Confirm id is the request_id. It is open to assistants too (`require_keeper` allows both Keeper roles); the brief's "primary Keeper only" applies to `/keeper rules`.
- **A7.** apps calls private names: `PulpService._resolve` (one source for which hero acts) and `cocbot.mechanics.dice._rng` (the bot's dice source, so tests can feed dice).
- **A8.** `talent_add` uses source "award" for pulp talents and "insanity" for insane talents.
- **A9.** "Random talents" rolls 2 (`R.DEFAULT_TALENTS`). It does not use the campaign's `pulp_talents` and does not skip talents the hero holds.
- **A10.** The Luck prompt's Pulp note appears only for skill rolls (only skills earn checks). The cap line appears whenever `luck_cap` is set.
- **A11.** `/campaign info` shows a ruleset line for coc7e campaigns too, as the brief asks. That is the one visible change for 7e. `rules_summary` text is unchanged for 7e.
- **A12.** Talent names, table entries and summaries come from the English-only data files, so Chinese screens show them in English. The Chinese wording of the `pp_` strings and reference texts is my translation.
- **A13.** `/pulp recover` outside a campaign can be run any number of times. The service allows it; there is no session concept.

**Findings for the dispatcher:**
- **F1.** `<repo>/.env` now exists. I did not read it. Importing `cocbot.config` in this tree sets `COC_DEFAULT_RULESET=pulp`, observed with `os.getenv` after the import.
  - Effect: 24 existing tests fail in test_campaigns, test_discord_layer, test_keeper_discord and test_m2_ux, all files I did not change. They pass with `COC_DEFAULT_RULESET=coc7e` in the environment.
  - Action: run the full suite with that variable set, or make the tests isolate the environment.
- **F2.** Switching a campaign to Pulp through `set_rules` leaves `luck_spending` as it was. plan.md says Luck spending is on by default under Pulp. I show a hint and do not change it.

**Denials:**
- One, about the form of a command, not access: a script containing a `\uXXXX` escape could not be checked by auto mode. I rewrote it without the escape.
- No access denials. No `.env` file was read, printed or edited.

**Long-running jobs:** none. The longest call was a pytest run of about 45 s.

**Scratch:** the mutation copy (`scratchpad/c2mut`) has been deleted. Nothing of value is left there.


## 9. Late adjustments: fix round 1 changed the services while this lane was running

Two service changes from lane-fix1 landed while this lane was running. I adapted to both, and the final run is the one below.
- **Join gate (allow_other_ruleset).** A hero can join only a campaign of the same ruleset, unless the campaign has the new `allow_other_ruleset` rule. The test helper `campaign()` in tests/test_pulp_discord_play.py now sets the campaign ruleset through `CampaignService.set_rules` before Ada joins; for a coc7e campaign it also allows other rulesets. The Keeper Console test allows other rulesets before Bob joins a Pulp campaign.
- **FX7: no Scratch at full HP.** The service now refuses It's Only a Scratch at maximum hit points. `confirm_text` (cocbot/ui/pulp_text.py, scratch branch) gives the same refusal before any prompt. test_chinese_flow now pins that refusal and then a scratch from 20 HP.
- **Not done:** `/keeper rules` does not offer `allow_other_ruleset`. That field came after this brief. A Keeper cannot set it from Discord until someone adds the option; it would be the 12th option of the command, well under 25.

Final run, with `COC_DEFAULT_RULESET=coc7e`, over the same nine files: **243 passed, 1716 subtests passed, 0 failed.** My file alone without the setting: 33 passed, 184 subtests. The i18n block markers have moved, because other lanes appended keys above them; search for "BEGIN lane C2".
