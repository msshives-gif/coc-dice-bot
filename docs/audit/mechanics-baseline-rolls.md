# Baseline: roll message lifecycle (read-only trace)

Source: frozen export of commit 4c78718 at scratchpad/roll-trace-src. Paths below are relative to that root.
Status marks: [v file:line] read there; [c] inferred, needs verifying.

## A. /check end to end

A1. Command signature: options in this positional order: target_or_skill (str), bonus_penalty (Range -5..5, default 0), difficulty (Choice regular/hard/extreme, default None = regular), talents (bool, default True), hidden (bool, default False). Tests call the callback positionally in this order, so a new option must go last or every positional test call shifts. [v apps/discord_bot/main.py:105-124; tests/test_roll_discord.py:93; tests/test_pulp_discord_play.py:160]
A2. Flow inside one get_conn block: get_language -> plan_check -> (if talents) check_talents + clamp + check_talent_lines -> RollService.roll_check -> RollService.luck_status. CheckTargetError replies ephemeral text; CharacterError goes to reply_error. [v apps/discord_bot/main.py:127-149]
A3. Bonus/penalty netting with talents: wanted = bonus_penalty + talent_bonus (talent_bonus is 0 or 1); dice = clamp(wanted, -5, 5). A talent die and a typed penalty die cancel by plain addition. Only the net count reaches roll_check; nothing records which part came from a talent. [v apps/discord_bot/main.py:132-142]
A4. Cap line: check_talent_lines gets capped_at=5 only when wanted > 5 (the talent die was swallowed by the cap). When wanted is netted against a penalty the "+1 bonus die" line still shows. [v apps/discord_bot/main.py:137-138; cocbot/ui/pulp_text.py:145-154]
A5. Message send: embed = roll_embed(..., talent_lines); a LuckButtonView is attached only if status.eligible at roll time; ephemeral when roll.private. No view at all when Luck is not eligible. [v apps/discord_bot/main.py:151-157]
A6. CheckPlan fields: target (CheckTarget), rules (CampaignRules; default STANDALONE_PROFILE), campaign (Campaign or None), rules_version (int or None), context (CampaignContext when the roller is an active participant), hidden. private = hidden or (campaign set and rules.roll_visibility == "private"). note = rules_note(...) when in a campaign. [v cocbot/campaigns/checks.py:33-51]
A7. plan_check: _scope resolves (camp, ctx, inv, version, rules). No active campaign on the channel: personal active investigator, plan rules = standalone_profile(inv.ruleset) (luck_spending=True) or STANDALONE_PROFILE with no hero; campaign None. Active campaign: participant -> ctx.investigator (campaign view, campaign HP/MP/SAN/Luck) and ctx.rules/ctx.rules_version; non-participant (Keeper, outsider) -> personal active investigator under channel_rules. [v cocbot/campaigns/checks.py:76-111; cocbot/campaigns/rules.py:113-119]
A8. CheckTarget: value, label, detail ("trained", "base", "characteristic", "current" for SAN, or a derived note), kind ("numeric"|"characteristic"|"skill"), investigator, base_value, key (skill key or upper-case characteristic key incl. LUCK, SAN; None for numbers). The typed text itself is not kept on the plan. [v cocbot/characters/check_target.py:69-77, 80-159]
A9. Numeric 1-100 targets get kind "numeric", no investigator. Skills resolve under the ruleset in force (inv.ruleset, else campaign ruleset, else default). [v cocbot/characters/check_target.py:92-96, 118-122]
A10. roll_check: validates difficulty; rolls dice = roll_d100_bonus_penalty_candidates(bp); level = success_level(dice.chosen, target.value, plan.rules.to_check_rules()); luck_scope = "campaign" if plan.context, "personal" if inv and no plan.campaign, else "none" (numbers, or Keeper/outsider in a campaign channel). [v cocbot/rolls/service.py:169-185]
A11. Dice order: ONE units die first, then |bp|+1 tens dice; candidates[i] = tens[i]*10 + ones (00 -> 100). Bonus picks min, penalty picks max, none picks candidates[0]. Stored as dice_json {"candidates","ones","tens"} (sort_keys). [v cocbot/mechanics/dice.py:74-105; cocbot/rolls/service.py:186-187]
A12. Level derivation: critical if roll <= critical_max; fumble if 100, or target < fumble_low_skill_threshold and roll >= 96; fail if roll > target; extreme <= target//5; hard <= target//2; else success. Difficulty does not change the level; meets(level, difficulty) compares ranks (critical meets all; fail/fumble none). [v cocbot/mechanics/checks.py:46-70; cocbot/rolls/rules.py:18-37]
A13. INSERT writes 22 columns, effective = natural and effective_level = natural_level at roll time; subject_label = label + " (detail)" when detail is non-empty; base_value only when detail == "trained". Private campaign-participant rolls also get CampaignService.record_roll in the same transaction. Commit, then return _get(roll_id). [v cocbot/rolls/service.py:188-211]
A14. check_talents: returns (0,(),()) unless target has an investigator and plan.rules.ruleset == "pulp" (the campaign/profile ruleset, not the hero's). Otherwise pulp.rules.check_modifiers(inv.talents, target.kind, target.key). [v cocbot/ui/pulp_text.py:136-142]
A15. check_modifiers: only skill/characteristic with a key; characteristic key upper-cased; skill family via specializations.family_of (Linguist covers specializations). Per talent: key or family in bonus_die -> applied; else in reminder -> reminders. Insane/unknown keys skipped. Returns (1 if any applied else 0, applied, reminders): at most one talent die total. [v cocbot/pulp/rules.py:322-348]
A16. Talent data shape: Talent(key, name, table, roll, page, summary, bonus_die tuple, reminder tuple, luck_cost None|int|str, effects, issues). In talents.json, 8 talents have bonus_die entries, 13 have reminder entries, 8 have an integer luck_cost, one ("resilient") has a string cost; master_of_disguise has BOTH a reminder (disguise, acting) and luck_cost 10. No talent has both bonus_die and reminder. [v cocbot/pulp/data.py:57-69, 114-121; data/pulp/talents.json via read-only json load]
A17. Talent lines reach the message ONLY as the extra_lines argument: computed in /check, passed to roll_embed and held in LuckButtonView/LuckConfirmView memory (self.extra_lines). They are not stored in the database. [v apps/discord_bot/main.py:151-154; apps/discord_bot/roll_views.py:87-90, 129]

## B. The stored roll

B1. Table rolls (data/sql/014_rolls.sql:7-40); only ALTER/rebuild is 015_rolls_target_range.py (rebuild to widen target CHECK 1-100 -> 0-999 on old DBs; copies all columns, recreates triggers). No migration 100-104 touches rolls/roll_events. [v data/sql/014_rolls.sql:7-43; data/sql/015_rolls_target_range.py:23-69; grep of 100-104]
B2. Columns written at roll time (INSERT): user_id, investigator_id, investigator_name, campaign_id, channel_id, guild_id, luck_scope ('campaign'|'personal'|'none'), subject_kind ('skill'|'characteristic'|'numeric'), subject_key, subject_label, target (0-999), base_value, difficulty ('regular'|'hard'|'extreme'), bonus_penalty (net), dice_json, natural (1-100), natural_level (SuccessLevel NAME e.g. "HARD"), rules_json (CampaignRules.to_json snapshot), rules_version, visibility ('public'|'private'), effective, effective_level. Defaults: attempt 'original', parent_roll_id NULL, luck_spent 0, state_version 0, created_at/updated_at now. [v cocbot/rolls/service.py:188-201; data/sql/014_rolls.sql:8-37]
B3. Columns changed later (only by RollService._spend): luck_spent, effective, effective_level, state_version (+1), updated_at. [v cocbot/rolls/service.py:308-313]
B4. Table CHECKs: effective = natural - luck_spent; attempt/parent pairing (original -> parent NULL; pushed -> parent NOT NULL). [v data/sql/014_rolls.sql:38-39]
B5. trg_rolls_immutable aborts any UPDATE that changes roll_id, user_id, channel_id, guild_id, luck_scope, subject_kind/key/label, target, base_value, difficulty, bonus_penalty, dice_json, natural, natural_level, rules_json, rules_version, visibility, attempt, parent_roll_id, created_at, investigator_name; campaign_id/investigator_id may only become NULL; luck_spent may not decrease; luck_spent/effective may only change with a state_version increase. effective_level and updated_at are unguarded. [v data/sql/014_rolls.sql:56-76]
B6. trg_rolls_no_delete; trg_rolls_pushed_parent (pushed row must reference an original). [v data/sql/014_rolls.sql:46-53, 78-82]
B7. roll_events: event_id, roll_id, actor_user_id, kind CHECK IN ('luck_spent') only, old/new_effective, old/new_level, luck_before/after, request_id UNIQUE, created_at. Append-only by triggers (no update, no delete). A new kind needs a CHECK change, which SQLite cannot alter in place (015 shows the rebuild pattern). [v data/sql/014_rolls.sql:84-110; data/sql/015_rolls_target_range.py:8-13]
B8. Related rows: campaign_events kind 'roll' (private participant rolls; new_value = summary text, ref_id = roll_id) and kind 'luck_spend' (ref_id = roll_id). [v cocbot/campaigns/service.py:744-752, 776-777]
B9. Roll model: frozen dataclass mirroring all 29 columns (dice parsed from JSON, rules parsed via from_json, levels via level_from_name); properties met, natural_met, private, improvement_eligible; facts() -> RollFacts. Column order in _COLUMNS/_roll is positional. [v cocbot/rolls/service.py:56-111, 150-159]
B10. Record lifecycle: one INSERT per /check, at most one UPDATE (Luck) because the UPDATE requires luck_spent=0 and luck_eligibility refuses luck_spent>0. No other writer of rolls exists. [v cocbot/rolls/service.py:308-313; cocbot/rolls/rules.py:135-136; grep "UPDATE rolls"]
B11. Idempotency keys: roll_check has none (each /check inserts). Luck spend: roll_events.request_id = the interaction id of the option-button press, plus expected_version = state_version seen when the prompt opened. [v cocbot/rolls/service.py:290-300; apps/discord_bot/roll_views.py:156-158]
B12. Replay quirk: a replayed request returns SpendResult with option = LuckOption(roll.difficulty, ...) (the required difficulty, not the purchased level); display uses the roll fields, not option.difficulty. [v cocbot/rolls/service.py:291-298]
B13. Migrations: numbers < 100 belong to upstream; 100_pulp.sql is frozen; 101-104 exist, so the next fork migration is 105+. Runner accepts NNN_*.sql (own BEGIN/COMMIT) and NNN_*.py (upgrade(conn)). [v AGENTS.md; cocbot/db/migrate.py:3-21, 34; data/sql listing]

## C. The roll message

C1. roll_embed(db_path, roll, display_name, lang, extra_lines) builds CheckEmbedInput only from the stored roll plus extra_lines; campaign name re-read from campaigns. [v apps/discord_bot/roll_views.py:57-81]
C2. Title: emoji + subject_label + " — " + band, band from level_override = roll.effective_level (so after Luck the title shows the Luck level). [v apps/discord_bot/roll_views.py:77; cocbot/ui/check_embed_old.py:91-100]
C3. Description lines in order: "## dice natural" (always roll.natural), Target, Hard/Extreme thresholds from target, Base/Mod line when base_value set (Mod shows "—"), bonus/penalty line when bonus_penalty != 0 listing candidates with "*" on each candidate equal to natural, then extra_lines. Pushed/luck flag fields of CheckEmbedInput are not set by roll_embed. [v cocbot/ui/check_embed_old.py:101-146; apps/discord_bot/roll_views.py:66-80]
C4. extra_lines = result_lines(roll, lang) + talent lines. result_lines: if luck_spent, roll_luck_line and roll_luck_note; if difficulty != regular or luck_spent, roll_required with met/not met. Talent lines therefore come AFTER the Luck and required lines. [v apps/discord_bot/roll_views.py:78; cocbot/ui/roll_text.py:21-33]
C5. Footer: "Check by <investigator · display name>" + " · " + rules_note (only when the roll has a campaign) + " · Roll #id". rules_note text is English. [v cocbot/ui/check_embed_old.py:148-154; cocbot/campaigns/checks.py:54-69]
C6. Components: LuckButtonView holds 1 button (no row set). Room left: 24 components under the classic 5 rows x 5 buttons limit [c Discord limit not checked here]. LuckConfirmView: one button per option (max 3 difficulties) + Cancel. [v apps/discord_bot/roll_views.py:92-95, 135-144]
C7. Timeout: LuckButtonView and LuckConfirmView timeout = LUCK_WINDOW_SECONDS (1800 s). No on_timeout override anywhere; buttons stay drawn after the view stops listening [c: Discord shows "interaction failed" on a press]. [v apps/discord_bot/roll_views.py:88, 127; cocbot/rolls/rules.py:16; grep on_timeout: no hits]
C8. Not persistent: no custom_id, no bot.add_view, timeouts not None. After a restart the buttons are dead and the in-memory extra_lines are gone. [v grep add_view/custom_id/timeout=None in apps, cocbot: no hits for roll views]
C9. The service window matches: luck_eligibility refuses after 30 min (luck_expired) independent of the view. [v cocbot/rolls/rules.py:144-145]

## D. Spending Luck on a roll

D1. Who may press: LuckButtonView has no interaction_check; anyone can press. _open calls luck_status(interaction.user.id, roll_id); RollService.get raises NotFound for anyone but the roller -> "luck_not_yours". Keepers cannot spend on a player's roll. [v apps/discord_bot/roll_views.py:3-7, 97-106; cocbot/rolls/service.py:218-222]
D2. Public roll: _open sends an ephemeral LuckConfirmView, passing public_message = interaction.message. Private roll: _open edits the ephemeral message in place to the prompt. [v apps/discord_bot/roll_views.py:112-119]
D3. LuckConfirmView.interaction_check: owner only. Option press -> spend_luck(user, roll_id, difficulty, request_id=interaction.id, expected_version=state_version seen at open). [v apps/discord_bot/roll_views.py:146-158]
D4. spend_luck: commits any open tx, BEGIN IMMEDIATE, _spend, commit; any exception rolls back all. [v cocbot/rolls/service.py:275-287]
D5. _spend order: get (owner) -> replay check by request_id -> expected_version check -> _status (fresh eligibility) -> chosen option must be in options -> UPDATE rolls WHERE state_version=? AND luck_spent=0 -> deduct Luck (campaign: spend_luck_in_tx; personal: guarded UPDATE investigators WHERE luck=before AND luck>=cost AND not archived) -> INSERT roll_events kind 'luck_spent'. [v cocbot/rolls/service.py:289-330]
D6. DB changes: rolls (B3), investigators.luck or campaign_investigators.luck, roll_events row, and for campaign scope a campaign_events 'luck_spend' row (old/new Luck, ref_id roll). No pulp_events row. [v cocbot/rolls/service.py:308-329; cocbot/campaigns/service.py:761-778]
D7. Re-render after spend: roll_embed(r, display_name, lang, self.extra_lines) — talent lines survive (from view memory). Public: prompt edited to "done" text, public message edited with view=None (Luck button removed). Private: the ephemeral message edited with the new embed and view=None. [v apps/discord_bot/roll_views.py:162-174]
D8. Cancel: private -> re-reads roll and restores the result with a NEW LuckButtonView (same extra_lines); public -> only the prompt changes; the public message keeps its original Luck button. [v apps/discord_bot/roll_views.py:177-187]
D9. luck_eligibility order of refusals: pushed; numeric/no hero/scope none; LUCK or SAN subject; rule off now; already spent; fumble; no upgrade target (already Extreme/Critical); not latest; expired (>30 min); Luck unknown; all thresholds < 1; over cap; not enough Luck. [v cocbot/rolls/rules.py:121-155]
D10. upgrade_targets: difficulties at or above the required one AND above the natural rank. luck_options: cost = natural - threshold(target, diff), > 0, <= available, <= luck_cap (if set); level = luck_adjusted_level (Critical capped to Extreme). [v cocbot/rolls/rules.py:72-80, 102-118, 40-43]
D11. Inputs from state at spend time: current Luck (campaign participant row or personal sheet), _spending_allowed_now (campaign: campaign active AND CURRENT channel_rules.luck_spending; personal: the roll's snapshot rules), _is_latest (no later roll by same user AND same investigator_id, IS-compare so NULL matches NULL), age from created_at. luck_cap comes from the roll's rules snapshot. [v cocbot/rolls/service.py:238-270, 107-111]
D12. Order constraints: Luck only on the latest roll of that user+investigator, within 30 min, once per roll, never on a pushed attempt. Any later /check by the same hero (any channel) ends Luck on earlier rolls. Nothing else follows a roll in code today. [v cocbot/rolls/rules.py:127-145; cocbot/rolls/service.py:259-262]
D13. The Luck prompt text: luck_prompt (header, one bullet per option, Pulp lines: improvement warning for Pulp skill rolls and cap, campaign or personal note). [v cocbot/ui/roll_text.py:41-51; cocbot/ui/pulp_text.py:159-166]

## E. Pushed rolls and other follow-ups

E1. Pushed rolls are prepared in schema only: attempt 'pushed' + parent_roll_id, triggers require an original parent; no code path inserts one (only a test inserts by SQL). [v data/sql/014_rolls.sql:30-31, 39, 46-53; cocbot/rolls/rules.py:93; tests/test_rolls.py:144-159; docs/ROLLS.md:139-141]
E2. No re-roll, opposed or combined roll exists; no column links two rolls other than parent_roll_id. [v grep "opposed|reroll" in cocbot, apps: only character-creation re-rolls; docs/ROLLS.md:145]
E3. A second row for the same hero (any new roll) makes the first "not latest" for Luck. [v cocbot/rolls/service.py:259-262]

## F. Improvement checks

F1. improvement_check_earned(subject_kind, attempt, natural_level, difficulty, luck_spent, ruleset): Pulp and luck_spent > 0 -> False; otherwise skill AND original AND meets(natural_level, difficulty). [v cocbot/rolls/rules.py:83-99]
F2. Roll.improvement_eligible passes roll.rules.ruleset = the rules snapshot at roll time (standalone: hero's ruleset; campaign: campaign ruleset, so a 7e hero in a Pulp campaign follows Pulp). [v cocbot/rolls/service.py:100-105; cocbot/campaigns/checks.py:104-111]
F3. Standard 7e: a failure bought up with Luck earns nothing (natural decides); a natural success upgraded with Luck keeps its check. Pulp: any Luck spent withholds it. [v cocbot/rolls/rules.py:87-99]
F4. Never stored: no column, no event, no sheet mark; computed on read. [v grep "improv" in cocbot, apps]
F5. Shown only in /rolls detail (field "📈": yes / Pulp no-luck / 7e no-luck / no) and warned in the Luck prompt for Pulp skill rolls; not on the /check message. [v cocbot/ui/roll_text.py:92-101; cocbot/ui/pulp_text.py:159-163]
F6. Difficulty matters: a natural Regular success on a Hard-required roll earns nothing. [v cocbot/rolls/rules.py:99]

## G. Visibility and campaigns

G1. private = hidden option or (campaign channel with roll_visibility "private"); applies to anyone rolling there, incl. Keepers and outsiders. Stored as visibility; immutable. [v cocbot/campaigns/checks.py:42-44; data/sql/014_rolls.sql:68]
G2. Private rolls: result ephemeral; Luck prompt and result edits stay in the ephemeral message. [v apps/discord_bot/main.py:155-156; apps/discord_bot/roll_views.py:116-117, 167-169]
G3. Keeper log: only a PRIVATE roll by an active PARTICIPANT is written to campaign_events ('roll', summary "#id label target (difficulty): NN level", ref_id). Public rolls and Keeper/outsider rolls are not logged. The summary is not updated after Luck; the luck_spend event is separate. [v cocbot/rolls/service.py:203-206; cocbot/campaigns/service.py:744-752; docs/ROLLS.md:131]
G4. Where the Keeper sees it: Keeper Console history (CampaignService.history requires keeper/assistant), lines rendered by keeper_text.event_line ("private roll: ...", "spent Luck old -> new"). Keepers cannot open a player's roll via /rolls. [v cocbot/campaigns/service.py:623-630; apps/discord_bot/keeper_views.py:78-86; cocbot/ui/keeper_text.py:90-131; cocbot/i18n.py:464, 563]
G5. Rules version attached at roll time: participant -> ctx.rules_version; non-participant in active campaign -> channel_rules version; standalone -> NULL. rules_json is the full snapshot. Footer shows the stored version with the CURRENT campaign name. [v cocbot/campaigns/checks.py:84-88, 104-111; cocbot/rolls/service.py:194-195; apps/discord_bot/roll_views.py:62-76]
G6. Luck holders: personal = investigators.luck (owner); campaign = campaign_investigators.luck per participation; campaign values never write back to the sheet. [v cocbot/campaigns/service.py:9-13, 146-148]
G7. Campaign spending rule: luck_spending default off; turning a campaign to Pulp switches it on unless set explicitly; standalone profile has it on. [v cocbot/campaigns/rules.py:39-40, 113-116; cocbot/campaigns/service.py:705-707]
G8. Scope "none" (Keeper or outsider in a campaign channel, numbers): no Luck at all. [v cocbot/rolls/service.py:180-185; cocbot/rolls/rules.py:129-130]

## H. Roll history

H1. /rolls (ephemeral): roll=None -> recent_embed (caller's last 10 by roll_id DESC); roll=N -> detail_embed (NotFound unless caller's). [v apps/discord_bot/main.py:159-171; apps/discord_bot/roll_views.py:190-214; cocbot/rolls/service.py:224-227]
H2. recent_line columns: created_at[5:16], investigator_name, subject_label, target, difficulty (if not regular), natural, effective + luck_spent (if spent), effective_level, met tick, private tag, campaign name. [v cocbot/ui/roll_text.py:54-69]
H3. detail_embed: title (id, subject_label), description = recent_line, fields: dice (bonus_penalty, candidates, ones, natural_level), context (campaign name or personal, rules version, visibility, created_at), changes (one line per roll_events row from luck_before-luck_after, old/new_effective, new_level, time), improvement (skills only), Luck status now. [v apps/discord_bot/roll_views.py:202-214; cocbot/ui/roll_text.py:72-105]
H4. Nothing about talents appears in /rolls: talent lines are not stored and bonus_penalty is the net count. [v cocbot/ui/roll_text.py:54-105; A3, A17]
H5. Changes line assumes every event is a Luck spend (uses luck_before - luck_after and old_effective). [v cocbot/ui/roll_text.py:87-89]

## I. Pulp Luck payments outside a roll

I1. /pulp talent_luck talent:<key> -> start_spend(kind "talent_spend"); autocomplete lists luck_cost_talents (integer costs only, so "resilient" is excluded). [v apps/discord_bot/pulp_cog.py:150-161; cocbot/ui/pulp_text.py:93-104]
I2. start_spend: acting_hero (participant campaign view, or personal hero; Keeper/outsider in a campaign channel refused pulp_campaign_channel); non-Pulp rules -> needs_pulp_text; preview -> confirm_text; ephemeral ConfirmView (OwnedView, 15-minute PANEL_TIMEOUT). [v apps/discord_bot/pulp_views.py:128-169; cocbot/pulp/service.py:447-466; apps/discord_bot/views.py:28, 287-296; apps/discord_bot/keeper_views.py:102-120]
I3. Confirm: _close disables and stops the view, run -> PulpService.talent_spend(uid, key, request_id=<id of the interaction that OPENED the prompt>, expect=preview.expected()). [v apps/discord_bot/pulp_views.py:62-89, 150-165]
I4. Service: BEGIN IMMEDIATE; replay by request_id (same user and kind, else pulp_request_reused); resolve hero; ruleset must be pulp; Luck known; _talent_spend_terms (talent held, integer cost, enough Luck); DX1 compare (hero, campaign, Luck, cost) -> pulp_changed; _apply. [v cocbot/pulp/service.py:468-517, 636-643, 768-776]
I5. _apply writes pulp_events (kind talent_spend, luck_before/after, detail_json incl. talent_key and private, request_id) then campaign: pulp_change_in_tx (campaign Luck + campaign_events 'pulp_talent_spend' with ref_id = pulp event id); personal: guarded UPDATE investigators.luck. [v cocbot/pulp/service.py:519-557; cocbot/campaigns/service.py:790-816]
I6. Not linked to any roll: no roll_id anywhere in the talent_spend path; does not touch rolls.luck_spent, so it does not affect improvement or the per-roll cap. [v cocbot/pulp/service.py:519-557, 636-643]
I7. Outcome: posted publicly via followups unless result.private (campaign with private roll visibility); /check hidden does not make it private. Replay shows stored outcome privately. [v apps/discord_bot/pulp_views.py:93-112; cocbot/pulp/service.py:122-127]
I8. Keeper history shows the talent name for pulp_talent_spend via the pulp_events join. [v cocbot/campaigns/service.py:613-621; cocbot/ui/pulp_text.py:456-457]

## J. Test conventions

J1. Dice fixed with cocbot.mechanics.dice.set_rng(SeqRandom([...])); SeqRandom pops queued randint values and asserts the range; teardown restores random.Random(). Queue order for a check: units first, then each tens die. [v tests/helpers.py:19-28; tests/test_rolls.py:31-37, 56-57; tests/test_roll_discord.py:33-39]
J2. Service tests: tests/test_rolls.py (fresh_db in memory, RollService direct, trigger tests by raw SQL). [v tests/test_rolls.py:48-60, 132-159]
J3. Discord tests: tests/test_roll_discord.py and tests/test_pulp_discord_play.py build CocBot(db_path) on a temp file DB, add cogs, register_commands, and call bot.tree.get_command("check"/"rolls").callback(interaction, ...) with SimpleNamespace interactions (id, user, guild_id, channel_id, FakeResponse, FakeFollowup, message). [v tests/test_roll_discord.py:27-99; tests/test_pulp_discord_play.py:28-187]
J4. FakeResponse records (kind, args, kwargs) and asserts a single response; buttons are pressed by calling view.luck_button.callback / option_buttons[i].callback / confirm_button.callback directly; public message edits observed with FakeMessage. [v tests/test_discord_layer.py:23-47; tests/test_roll_discord.py:19-25, 117-160]
J5. Talent /check tests: tests/test_pulp_discord_play.py:190-235 (bonus die + reminders, dice limit, not under a 7e campaign); talent spend: tests/test_pulp_discord_play.py:371, tests/test_pulp_actions.py:196; hidden: tests/test_hidden_and_english.py:90-175. [v grep def test]
J6. Guards a builder will hit: tests/test_hidden_and_english.py:177-200 (no Chinese in Discord-layer source or registered commands; English strings carry no Chinese); tests/test_m2_ux.py:308 (every i18n entry renders in both languages with matching placeholders). [v grep def test; contents not read [c]]

## Who writes what

| Data | Writer | When | Guard |
|---|---|---|---|
| rolls row (insert) | RollService.roll_check | every /check | none (no idempotency key) |
| rolls luck_spent/effective/effective_level/state_version | RollService._spend | Luck confirm | state_version match, luck_spent=0, trigger B5 |
| roll_events | RollService._spend | Luck confirm | request_id UNIQUE, append-only triggers |
| personal Luck (investigators.luck) | RollService._spend; PulpService._apply (personal); InvestigatorService.set_resources (owner edit) | Luck on roll; Pulp actions incl. talent_luck and recovery; sheet editor | luck=expected; owner_user_id |
| campaign Luck (campaign_investigators.luck) | CampaignService.spend_luck_in_tx (player, roll); CampaignService.pulp_change_in_tx (player Pulp actions, Keeper recovery); CampaignService.adjust (Keeper, revertible) | as named | luck=expected (spend, pulp); Keeper roles for adjust |
| campaign_events 'roll' | CampaignService.record_roll via roll_check | private participant roll | same tx as insert |
| campaign_events 'luck_spend' / 'pulp_*' / 'resource' | spend_luck_in_tx / pulp_change_in_tx / adjust | as above | append-only triggers |
| roll message (public) | /check send; LuckConfirmView._spend edits public_message (embed, view=None) | roll; Luck confirm | none beyond service |
| roll message (private/ephemeral) | /check send; LuckButtonView._open, LuckConfirmView._spend/_cancel edit in place | roll; prompt; confirm; cancel | none beyond service |

Cites: cocbot/rolls/service.py:169-330; cocbot/pulp/service.py:519-557; cocbot/campaigns/service.py:546-574, 744-816; cocbot/characters/service.py:585-608; apps/discord_bot/views.py:319-322 (sheet editor disables resources in a campaign); apps/discord_bot/main.py:151-157; apps/discord_bot/roll_views.py:97-187.

## UNKNOWNS

U1. Discord-side behaviour of a stopped or pre-restart view (error text, whether buttons look disabled): not checked; code only shows no on_timeout and no persistence.
U2. Discord component limits (5 rows x 5 buttons) and embed limits: not verified against current docs.
U3. CampaignService._require, history rendering details, HistoryView and the Keeper Console detail screen beyond the lines cited: not read in full.
U4. InvestigatorService._write and whether set_resources logs anything for personal Luck: not read.
U5. specializations.family_of and the reminder/bonus list contents of individual talents: only shape and counts read.
U6. Contents of the i18n tests (tests/test_m2_ux.py:308, tests/test_hidden_and_english.py:177-200): names read, bodies not.
U7. docs/PULP.md section 7 (accepted limits) and items 1.8/2.8 text: not read beyond grep lines.
U8. Dashboard app (apps/dashboard) reading rolls: not traced.
U9. Whether interaction.message is always populated for a button press on a public message (D2 relies on it): not verified in discord.py.
U10. cocbot/db/bootstrap.py and how the .py migration transaction interacts with a rebuild of rolls/roll_events: only migrate.py header and 015 read.
