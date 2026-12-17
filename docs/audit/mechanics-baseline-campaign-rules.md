MECHANICS BASELINE HA (frozen export of a44feb6)

Source: frozen copy `<scratch>/ha-src`; paths relative to it. [v file:line] = read there; [c] = inferred, verify.

## A. /character create

A1. Command: `CharacterCog.create(interaction, ruleset: Optional[Choice[str]] = None)`, one option `ruleset`, static choices Pulp Cthulhu/"pulp", Call of Cthulhu 7e/"coc7e". Its only action is `send_modal(BioModal(ctx, None, from_panel=False, ruleset=chosen))`. A modal has to be the first response to the interaction, so nothing can be shown before the form. [v apps/discord_bot/characters_cog.py:113-120]
A2. Tests call the create callback positionally: `callback(self.cog, it, choice)` and `callback(self.cog, it)`. A new option placed before `ruleset` breaks them. [v tests/test_creation_flow_ui.py:89, tests/test_pulp_discord_creation.py:118, tests/test_discord_layer.py:130]
A3. BioModal already holds 5 TextInputs (Name, Occupation, Age, Residence, Birthplace), which is Discord's maximum for a modal. A test asserts `len(modal.children) <= 5`. [v apps/discord_bot/views.py:226-240; tests/test_pulp_discord_creation.py:646-649]
A4. How the ruleset is decided: BioModal.ruleset (the command option, or None) goes to `InvestigatorService.create(owner, name, ruleset, **bio)`, which uses `_clean_ruleset(ruleset or default_ruleset())`. `default_ruleset()` reads the env var COC_DEFAULT_RULESET at call time, else "coc7e". Nothing reads a campaign or the guild. [v apps/discord_bot/views.py:242-250; cocbot/characters/service.py:331-350; cocbot/rulesets.py:38-41]
A5. Draft rows are created in two places. (a) `InvestigatorService.create`: `repo.insert` with status draft, creation_step "characteristics" and the ruleset, then its own commit. It does not call touch (rev starts at the column default 0) and is EXEMPT in lane R. (b) `legacy_import.import_legacy_characters`: a raw INSERT, status 'draft' when characteristics are incomplete; the ruleset takes the column default coc7e. Inside BioModal.apply, the first investigator in a context is made active with `svc.select(...)` after create (no rev). [v cocbot/characters/service.py:341-350; cocbot/db/legacy_import.py:116-129; apps/discord_bot/views.py:246-249; tests/test_lane_r.py:129-138]
A6. First screen after submit (`created_message`, `created_screen`): a Pulp hero gets the message pc_created_pulp + pc_created_rules and the screen `render_step(ctx, id, "archetype")`. A 7e hero gets an English literal message + pc_created_rules and the sheet editor `render_panel`. [v apps/discord_bot/views.py:254-270]
A7. Ctx carries db_path, owner_id, guild_id, lang, channel_id. Every cog builds it from the interaction, so `channel_id` and `guild_id` reach every creation screen, but no creation builder reads them. [v apps/discord_bot/views.py:40-46; apps/discord_bot/characters_cog.py:42-47; apps/discord_bot/creation_views.py:115-152]
A8. Static choices, existing example: `@app_commands.choices(ruleset=[Choice(...)...])` on create; many on /keeper rules (FUMBLE_CHOICES etc.). Choices are fixed when commands are registered, so they cannot list per-server campaigns [c: Discord behaviour]. [v apps/discord_bot/characters_cog.py:115-116; apps/discord_bot/campaign_cog.py:208-220,331-332]
A9. Autocomplete, existing example: `_Base._campaign_choices(interaction, current, roles)` returns `Choice(name=f"{c.name} (#{c.id})"[:100], value=str(c.id))` from `CampaignService.list_for(user, roles)` (the user's own memberships, not the server's), capped at 25. Wired with `cmd.autocomplete("campaign")(_Base.keeper_campaigns)`. Characters: `live_autocomplete` / `_choices`, wired at characters_cog.py:343-356. [v apps/discord_bot/campaign_cog.py:70-84,393-397; apps/discord_bot/characters_cog.py:50-70]
A10. Select menus, existing examples: CollectionView `discord.ui.Select(options=live[:25], row=0)`; PulpOptionsView `talents_select` (0-4, default= current value) on row 1; the Pulp nav select on row 4. [v apps/discord_bot/views.py:636-648; apps/discord_bot/pulp_creation_views.py:685-692,111-124]
A11. Option defaults: no slash option in the bot pre-selects a value; every option default is a Python default (None). [c: grep of characters_cog / campaign_cog signatures]

## B. Campaigns

B1. Tables (all created in data/sql/013_campaigns.sql; no ALTER on any campaign table in 014-106):
- `campaigns`(campaign_id PK AUTOINCREMENT, name 1-80, status active|archived default active, created_by, created_at) [v 013:7-13]
- `campaign_channels`(channel_id TEXT PK, campaign_id FK CASCADE, guild_id TEXT NULL, added_by, added_at) [v 013:16-23]
- `campaign_members`(campaign_id, user_id, role keeper|assistant|player, status invited|requested|active|removed, invited_by, pending_investigator_id FK SET NULL, updated_at; PK (campaign_id,user_id)), plus a unique index allowing one active primary Keeper [v 013:25-39]
- `campaign_investigators`(campaign_id, investigator_id FK CASCADE, user_id, status active|left, hp, mp, san, luck, joined_at, updated_at; PK pair), a unique active participant per (campaign, user), and an owner trigger [v 013:43-67]
- `campaign_conditions` [v 013:69-80]
- `campaign_events`, append-only by triggers [v 013:83-121]
- `campaign_rules`(campaign_id, version>=1, rules_json, created_by, created_at; PK (campaign_id, version)) [v 013:123-130]
B2. The guild id is stored only on `campaign_channels.guild_id` (nullable, written by `_link`). `campaigns` has no guild column, and `investigators` has none either. A campaign is tied to a server only through its linked channels. One channel belongs to at most one campaign; a server may host many. [v data/sql/013_campaigns.sql:15-22; cocbot/campaigns/service.py:288-292; data/sql/006_investigator_collection.sql:14-51]
B3. Channel linking: `/campaign create link_channel` (default True; links only when `interaction.guild_id` is set), `/keeper channel link:` → `link_channel` (passes guild_id) or `unlink_channel`. Unlinking the last channel leaves a campaign with no server tie. [v apps/discord_bot/campaign_cog.py:88-102,301-317; cocbot/campaigns/service.py:233-310]
B4. Existing lookups: `campaign_for_channel(channel_id)` (active only); `list_for(actor, roles)` (the actor's active memberships across all servers, ordered by name); `channels(actor, cid)` (requires membership); `resolve_campaign` (explicit id, else this channel's, else the only one the user has a role in). No function lists "the campaigns of server G". The data supports `campaigns JOIN campaign_channels WHERE guild_id=? AND campaigns.status='active'` (DISTINCT). Campaigns without a linked channel would not appear. [v cocbot/campaigns/service.py:260-280; apps/discord_bot/campaign_cog.py:36-54; c: the query]
B5. Join commands:
- `/campaign join investigator [campaign]`: the campaign is the given id or this channel's (else camp_info_none). Calls `svc.join(user, cid, inv.id)` (no expect_rev), then `svc.join_warnings(cid, inv)`. The player's reply is camp_joined or camp_requested plus the notes. Investigator autocomplete lists `status == "ready"` only.
- `/campaign leave` (confirmation) → `leave`.
- `/keeper invite` → `invite`, which calls `approve` when a request is waiting, with join_warnings shown to the Keeper.
- `/keeper remove` → `remove_player`.
- Keeper Console RequestView Approve / Deny → `approve` / `deny`.
[v apps/discord_bot/campaign_cog.py:130-187,241-284; apps/discord_bot/keeper_views.py:202-252]
B6. `CampaignService.join` checks, in this order:
1. `check_current` (rev)
2. campaign exists and is active (campaign_not_found)
3. ownership, not archived (`get(..., include_archived=False)`)
4. `inv.status != ready` → join_needs_ready
5. an active Keeper or assistant → keepers_do_not_join
6. already participating → already_participating
7. `_ruleset_gate` (join_ruleset_mismatch unless allow_other_ruleset)

Then: an invited or active member → `touch` + set active + `_activate`, returns "active"; anyone else → member row "requested" with pending_investigator_id plus a "request" event, returns "requested" (no touch). `approve` re-checks owner, not archived, ready, already participating and the ruleset gate, then touches and activates. [v cocbot/campaigns/service.py:342-373,400-425]
B7. What the Keeper is told:
- A direct join by an invited player sends the Keeper no message. Only a campaign_events "join" row is written, visible in history.
- A request shows as a pending count on the roster, and `render_request` shows `join_warnings` notes before Approve.
- Approve (button) and `/keeper invite` show the notes after approving.
- join_warnings are never a block. Today it emits join_ruleset_mixed and join_talents_differ (Pulp hero in a Pulp campaign whose creation-talent count differs from `pulp_talents`).
[v cocbot/campaigns/service.py:375-387,427-441; apps/discord_bot/keeper_views.py:61-68,202-244; apps/discord_bot/campaign_cog.py:149-157,251-263; cocbot/ui/keeper_text.py:79-87]
B8. Leave and remove: `_leave` touches the participant's investigator, sets campaign_investigators.status='left', sets the member to 'removed', and logs leave/remove. The primary Keeper cannot leave. [v cocbot/campaigns/service.py:452-483]
B9. The campaign's copy of a hero is only HP/MP/SAN/Luck in `campaign_investigators`. It is snapshotted from the personal sheet (inv.hp/mp/san/luck) on first join only; a re-join reactivates the row without a new snapshot. Characteristics and skills are never copied: `campaign_view` substitutes only the four resources. Maxima are always derived from the personal sheet. [v cocbot/campaigns/service.py:150-152,375-387]
B10. Drafts today:
- They cannot join (join_needs_ready) and are not offered by join autocomplete.
- A request cannot name one (join requires ready before a request is made). Approve refuses a pending investigator that is not ready (request_investigator_unavailable).
- `context()` needs an active participant, so a draft never has a campaign context. Its sheet and editor in a campaign channel show personal values (in_campaign False).
- No creation code reads any campaign.
- No column ties an investigator (draft or not) to a campaign except `campaign_investigators` / `campaign_members.pending_investigator_id`.
[v cocbot/campaigns/service.py:355-356,409-410,747-759; apps/discord_bot/campaign_cog.py:159-165; apps/discord_bot/views.py:55-59]
B11. Archive and delete are refused while the hero plays in an active campaign (`_ensure_not_in_campaign`, message in_campaign). [v cocbot/characters/service.py:811-819,826,853]
B12. Nothing in cocbot writes `campaigns.status='archived'`. `campaign_for_channel` and `list_for` filter on active. [v grep cocbot/campaigns for "archived'": none; cocbot/campaigns/service.py:265,273]

## C. Campaign rules

C1. Storage: one `campaign_rules` row per version. `create` inserts v1 = `replace(RAW_PROFILE, ruleset=default_ruleset(), luck_spending=ruleset==PULP)`. `set_rules` inserts version+1 plus a campaign_events "rules" row (old and new JSON). The latest version is in force (`_rules`: ORDER BY version DESC LIMIT 1; no row → (0, RAW_PROFILE)). [v cocbot/campaigns/service.py:240-250,708-713,719-744]
C2. Dataclass `CampaignRules` (frozen), fields with defaults:
| Field | Default |
|---|---|
| critical_max | 1 |
| fumble | "raw" |
| roll_visibility | "public" |
| luck_spending | False |
| ruleset | "coc7e" |
| luck_cap | 0 |
| pulp_talents | 2 |
| pulp_avoid_death | True |
| pulp_halve_san | True |
| pulp_fumble_cost | 10 |
| allow_other_ruleset | False |

`_FIELDS` is a whitelist of these 11. `SCHEMA = 1`. [v cocbot/campaigns/rules.py:16-48]
C3. Serialization: `to_json` drops every field outside `_UPSTREAM_FIELDS` (critical_max, fumble, roll_visibility, luck_spending) while it equals its default, and adds "schema": 1. A test pins `CampaignRules().to_json()` byte for byte to upstream's string and the key set for a planted 7e profile. [v cocbot/campaigns/rules.py:26-28,61-67; tests/test_pulp_fixes.py:540-560]
C4. Reading: `from_json` rejects a schema other than 1, then calls `validate()`, which merges `{**asdict(RAW_PROFILE), **data}`. A key missing from a stored row therefore takes the dataclass default, not an error. An unknown key raises RulesError(rules_unknown). `from_json` also rehydrates each stored roll's `rolls.rules_json` snapshot. [v cocbot/campaigns/rules.py:73-86,122-126; cocbot/rolls/service.py:180]
C5. `validate` checks:
- ruleset: string, normalized
- critical_max: int in 1..5
- fumble: in ("raw", "only_100")
- roll_visibility: in ("public", "private")
- luck_spending: bool
- luck_cap: int (not bool) in (0, 10, 25)
- pulp_talents: int in 0..4
- pulp_avoid_death, pulp_halve_san, allow_other_ruleset: bool
- pulp_fumble_cost: int in (0, 10, 25)

Messages: rules_unknown, rules_ruleset, rules_critical_range, rules_fumble_mode, rules_visibility_mode, rules_luck_spending, rules_luck_cap, rules_pulp_talents, rules_flag, rules_fumble_cost. [v cocbot/campaigns/rules.py:73-110]
C6. `set_rules(actor, cid, **changes)`:
- primary Keeper only
- None values are dropped (so an option cannot be set to None)
- validates the merged profile
- switching to Pulp turns luck_spending on unless it was given
- equal → returns the old version, writes nothing
- a ruleset or allow_other change is refused (rules_ruleset_mixed) while active participants play another ruleset and the new profile does not allow it
[v cocbot/campaigns/service.py:719-744]
C7. `/keeper rules`: 12 parameters in signature order: critical_max (Range 1-5), fumble (choices), roll_visibility (choices), campaign (autocomplete), luck_spending, ruleset (choices), luck_cap (choices), talents (Range 0-4 → pulp_talents), certain_death, halve_sanity, fumble_cost (choices), other_rulesets. With no option set it only shows the rules (any Keeper role); with any option set it changes them (primary Keeper). [v apps/discord_bot/campaign_cog.py:319-379]
C8. Limits on /keeper rules options: a test requires ≤25 parameters per leaf command, ≤100-character descriptions, ≤25 choices, choice names ≤100. Tests call the callback positionally up to the 5th parameter (luck_spending), so new parameters must go at the end. [v tests/test_pulp_discord_play.py:652-670; tests/test_keeper_discord.py:213-226; tests/test_hidden_and_english.py:161; tests/test_pulp_discord_play.py:174; tests/test_pulp_fix2_discord.py:259]
C9. Display:
- `kp_rules_now` = campaign, version, `rules_summary(current)`. That is `_rules_core` (critical, fumble, visibility, luck), plus `rules_pulp_summary` for a Pulp profile (cap, talents, avoid, halve, fumble cost) or `pp_rules_cap_house` for a 7e luck_cap.
- Plus the pp_kp_rules_other_on/off line (Pulp or allow_other) and pp_kp_rules_luck_on when Pulp switched Luck on.
- The same `rules_summary` is shown in `/campaign info` and the Keeper roster footer (kp_footer).
- The `/check` footer uses `rules_note` (English literal extras).
- A test pins the 7e `rules_summary(CampaignRules())` text.
[v apps/discord_bot/campaign_cog.py:370-379,113-125; cocbot/ui/keeper_text.py:26-37,79-87; cocbot/ui/pulp_text.py:855-865; cocbot/campaigns/checks.py:54-69; tests/test_pulp_discord_play.py:595-602]
C10. Every reader of campaign rules outside the Keeper commands:
- CampaignService `_ruleset_gate` and `join_warnings` (ruleset, allow_other_ruleset, pulp_talents)
- `context()` → CampaignContext.rules
- checks `_scope`, `plan_check`, `check_ruleset`, `rules_note`
- rolls/service (luck_spending, luck_cap, ruleset at :110,117-118,313-317)
- rolls/rules (luck_cap :109,156)
- pulp/service `_resolve` and the actions (roll_visibility :135, avoid_death :634, fumble_cost :642, halve_san :652, ruleset :531,717,901)
- pulp/roll_talents (ruleset)
- `/campaign info`
- pulp_cog `_table_scope` (visibility)
- pulp_views `keeper_luck_recovery` (ruleset)
- keeper_views `render_roster`
- main.py `/check` (to_check_rules)
- the ui texts (pulp_text, roll_text)

No creation code reads campaign rules. `pulp_talents` is read only by join_warnings and the summaries. [v grep results at the cited lines; cocbot/campaigns/service.py:420-441]
C11. Access: `rules(actor, cid)` requires an active membership (`get` → NotFound for non-members). `channel_rules(cid)` and `_rules` do no permission check. A test forbids apps/ calling any `x._private(` except `svc._campaign(` and `CampaignService(conn)._campaign(`, so apps cannot call `_rules`. [v cocbot/campaigns/service.py:704-717; tests/test_pulp_discord_integration.py:680-698]
C12. `standalone_profile(ruleset)` / STANDALONE_PROFILE (outside campaigns) is a CampaignRules built from the defaults, so any new field's default is present on it too. [v cocbot/campaigns/rules.py:113-119; cocbot/campaigns/checks.py:36,105-109]

## D. Skill values during creation

D1. Bases: `skill_bases(conn, inv)` reads every skill_defs row. Derived ones are evaluated (dodge = DEX/2, language_own = EDU). The ruleset override is Pulp computer_use 0. A specialization row copies its parent's base/derived formula at `ensure`. [v cocbot/occupations/service.py:97-109; data/sql/003_seed_skill_bases.sql:91-92; cocbot/rulesets.py:22,44-48; cocbot/specializations.py:232-255]
D2. A row's total is `SkillRow.total = base + occupation_points + interest_points + archetype_points`. `check_creation` builds rows for occupation skills ∪ skills with points ∪ skills with archetype points. The stored value comes from `sync_allocated_skills`: base (raised to a talent starting value, e.g. Mythos Knowledge) + o + i + a, source='allocation', never over a 'manual' row; drafts only (returns immediately unless status draft). A talent starting value is not in SkillRow.total. [v cocbot/occupations/rules.py:178-189,260-265; cocbot/occupations/service.py:159-170,222-262]
D3. Per-skill maximum, every place:
- (a) `SKILL_CREATION_MAX = 99` [rules.py:22] is the default `skill_max` of `check_creation` (:245, error :284-285), `allocation_error` (:316, :330-332), `evaluate_batch` (:397, :449-451) and `evaluate_archetype_batch` (:518, :557-559). Totals compared: base + o + i + a.
- (b) Pulp callers pass `skill_max=SKILL_MAX` (200, characters/service.py:40): preview_batch :528-531, check_for :627-629, preview_archetype_batch :737 (always SKILL_MAX, Pulp only), reconcile :858-860. The 7e callers pass nothing (99): :532-533, :617-618, :862.
- (c) `_over_code(code, skill_max)` returns the rule code (over_max, over_max_creation, batch_over_max) only when `skill_max == 99`, otherwise "pulp_over_limit" (worded as a technical 200 limit).
- (d) `allocate()` caps each points field at POINTS_MAX 99 (7e) / SKILL_MAX 200 (Pulp) [service.py:59,500-504]; `/character allocate` options are Range 0-99 [characters_cog.py:316-317].
- (e) `_skill_value` bounds every hand-entered value to 0..200; Cthulhu Mythos ≤99 [characters/service.py:238-239,717-719].
- (f) Credit Rating, see D5.
- No campaign or Keeper cap exists.
[v cocbot/occupations/rules.py:22,236-304,307-342,387-474,510-566; cocbot/occupations/service.py:59,489-533,606-633,718-737,856-864]
D4. Help text naming the cap: `alloc_how_common` says "Max 99 per skill" (7e), `alloc_how_common_pulp` (Pulp) states none; chosen in `_allocation_step`. Tests pin both. Other cap pins: test_pulp_creation (7e no-campaign hero → batch_over_max; Pulp → pulp_over_limit at 201) and test_m2_ux (batch_over_max code, over_max text with max=99). [v apps/discord_bot/creation_views.py:1060-1062; cocbot/i18n.py:262-265; tests/test_skills_panel.py:218-220; tests/test_pulp_creation.py:326-340; tests/test_m2_ux.py:54,324-325]
D5. Credit Rating is always an occupation skill (appended by `occupation_skills`). At entry: `batch_credit_max` (evaluate_batch, only when the 99/200 check did not already fire) and `credit_max` (allocation_error). At Review: `credit_range` (min ≤ total ≤ max). Range comes from occupations.credit_min/max (homebrew 0 ≤ min ≤ max ≤ 99). Data: 5 standard occupations (actor_film_actor 90, amateur_art_craft_enthusiast 99, government_officials 90, gangster_gangster_boss 95, gentlemen_ladies 90) and their 5 Pulp counterparts have credit_max > 80. No occupation has credit_min > 80. [v cocbot/occupations/rules.py:141-154,286-288,340-341,449-453; cocbot/occupations/catalogue.py:338; data/occupations/occupations.json, data/pulp/occupations.json scanned]
D6. Review ERRORS from `check_creation`, which block Finish: enter_characteristics, picks_missing, occ_overspent, int_overspent, not_occ_skill_has_points, mythos_no_raise, over_max / pulp_over_limit (via _over_code), credit_range, manual_mythos, manual_value. [v cocbot/occupations/rules.py:270-300]
- Pulp `_pulp_checks` adds archetype_required, core_pending, arch_points_off_list, arch_overspent, and from talent_problems talents_too_few and talent_required_missing. [v cocbot/occupations/service.py:648-679; cocbot/pulp/rules.py:269-290]
D7. Review WARNINGS (do not block):
- From check_creation: warn_occ_unspent, warn_int_unspent, warn_occ_issues, warn_age (removed for Pulp at check_for :630).
- 7e: warn_lore_uncommon.
- Both: warn_family_points.
- Pulp: warn_core_value, warn_arch_unspent, warn_talents_over, warn_needs_talent (unlock_warnings), warn_psychic_many, warn_psychic_unused, warn_psychic_route.
[v cocbot/occupations/rules.py:290-303; cocbot/occupations/service.py:614-633,635-646,657-694,196-210]
D8. Finish (`_finalize`):
- ready → no-op rollback
- incomplete characteristics → InvalidState
- with occupation_id: `check_for(inv, talents_allowed)` must be ok (not_finished); `expect_unspent` mismatch → ChoicesChanged; then UnspentPulpPoints / UnspentPoints unless confirmed; writes status ready, creation_step NULL, creation_validated 1, creation_notes = warnings minus UNSPENT_NOTE_CODES
- without an occupation: status ready only

Review's `_finish` and EditorView finish pass no talents_allowed. [v cocbot/characters/service.py:764-808,35-36; apps/discord_bot/creation_views.py:1814-1833; apps/discord_bot/views.py:545-546]
D9. Reconcile on change:
- **Occupation:** `_occupation` needs force when there are picks or occupation points (confirm_occupation_change); deletes picks, zeroes occupation points, keeps interest and archetype points, clears skill_point_stat. [v cocbot/occupations/service.py:304-331]
- **Choices:** `set_slot_picks` / `set_pick` refund occupation points of skills leaving the occupation (`_drop_occupation_points`). [v cocbot/occupations/service.py:362-478]
- **Archetype:** `set_archetype` / `clear_archetype` drop archetype points off-list (`_drop_archetype_points`). [v cocbot/pulp/service.py:234-300]
- **Characteristics:** set, roll, reroll_core and arrange go through `_write(..., sync=True)` → `sync_allocated_skills` re-derives values from the new bases; points are untouched, so a total can rise past a limit through its base alone. [v cocbot/characters/service.py:381-498,895-911]
- **Ruleset:** `switch_ruleset` clears per E2.
D10. A skill whose base is already high: there is no special case. `check_creation` raises over_max for any row whose base + points exceeds skill_max, including a row with 0 points when the skill is an occupation skill. Language (Own) (base = EDU, up to 99; listed in 15 standard and 9 Pulp occupations' slots) is the case where base alone can exceed a limit below 99. `evaluate_batch` judges only keys in the batch and errors on any changed key whose final total > skill_max, so a reducing edit that still leaves it over the limit is refused too. [v cocbot/occupations/rules.py:279-285,433-451; grep counts of language_own in data/occupations/occupations.json and data/pulp/occupations.json]
D11. Specializations (key `parent__slug`, SEP "__"):
- Rows in skill_defs with parent_key (migration 104), base copied from the parent; they are treated as ordinary keys in every total and limit.
- A family's own skill takes no new points (name_first, in evaluate_batch :435-437, evaluate_archetype_batch :545-547, allocation_error :326-327; set_skill refuses raising it above max(base, held)).
- Picks of a family's own skill count as not made (load_picks).
- Specializations are offered where the parent is (skill_offered).
[v cocbot/specializations.py:43,57-68,232-255; data/sql/104_specializations.sql:14-16; cocbot/occupations/service.py:121-138; cocbot/characters/service.py:706-710]
D12. Hand-entered values: refused on a draft with an occupation (set_skill_during_creation). On other drafts they are stored with source 'manual' and block points on that skill (reconcile_first) until converted or discarded. Convert uses `allocation_error` with the same skill_max split (99 for 7e, 200 for Pulp). [v cocbot/characters/service.py:711-724; cocbot/occupations/service.py:799-880]

## E. Ruleset and Pulp options in creation

E1. Stored in `investigators.ruleset` (006, default 'coc7e'; insert/update triggers restrict it to coc7e|pulp, 100:34-48). Read as `Investigator.ruleset` / `is_pulp`. [v data/sql/006_investigator_collection.sql:20; data/sql/100_pulp.sql:34-48; cocbot/characters/models.py:44,71-73]
E2. Changing the ruleset on a draft: only `switch_ruleset` / `set_ruleset` (RulesetView._confirm, from the editor Rules button (7e drafts) or the Pulp options Switch button). Draft only (ruleset_draft_only). A switch to Pulp checks age 15-90.
- Clears: characteristics, luck, current values, archetype + core + core_pending, low_pulp_hp, creation_talents (back to 2), all talents, archetype points, the occupation with its picks and points when the new ruleset does not offer it, and rows on skills of the other ruleset.
- Sets creation_step 'characteristics' and char_rolls NULL.
- `preview_switch_ruleset` gives the same codes without writing.
[v cocbot/characters/service.py:525-636; apps/discord_bot/pulp_creation_views.py:758-835; apps/discord_bot/views.py:428-450]
E3. Talents step: `talents_number(inv) = inv.creation_talents` (the hero's own setting, 0-4, default 2). `talent_problems(chosen, arch, n)` gives errors talents_too_few and talent_required_missing (required only when n ≥ 1) and the warning warn_talents_over. `set_creation_talents` refuses more than `allowed` (default `inv.creation_talents`), unknown, duplicate, or held from another source. Which talents are allowed: any of the 4 tables × 10. [v apps/discord_bot/pulp_creation_views.py:58-80,336-427; cocbot/pulp/rules.py:253-290; cocbot/pulp/service.py:303-347]
E4. The hero's own Pulp options: `investigators.creation_talents` (0-4 CHECK, default 2) and `low_pulp_hp` (0/1). Set on the Pulp options panel (PulpOptionsView: talents select row 1, low button and switch row 0, Sheet row 2), drafts only; the panel shows pc_options_campaign when the hero plays in this channel's campaign. Campaign Pulp fields (pulp_talents, luck_cap, pulp_avoid_death, pulp_halve_san, pulp_fumble_cost) act at the table, apart from pulp_talents, which is only compared at join. [v data/sql/100_pulp.sql:20-24; cocbot/characters/service.py:638-671; apps/discord_bot/pulp_creation_views.py:646-745]
E5. Disagreements at join:
- Ruleset mismatch: refused unless allow_other_ruleset; when allowed, the note join_ruleset_mixed.
- Talent count different in a Pulp campaign: the note join_talents_differ, never a block.
- low_pulp_hp: not compared.
[v cocbot/campaigns/service.py:420-441]

## F. Sheet and review text

F1. Campaign membership on the sheet: `sheet_embed` calls `campaign_context_for(svc, inv, channel_id)`. Only in a campaign channel where this hero actively plays does it show the campaign view (resource values) plus a field `campaign_sheet_note` (sheet_campaign_title with the campaign name, sheet_campaign_text, conditions). Elsewhere no campaign is named. `build_sheet_text` itself has no campaign input. The list line (`_list_line`) shows no campaign. [v apps/discord_bot/views.py:55-81; cocbot/ui/keeper_text.py:44-49; cocbot/ui/sheet_text.py:113-170,203]
F2. Creation step headers: `_base_embed(r, step)` is the one builder of every creation step's title (`f"{inv.name} — {step_title(step)}"`) and footer (footer_saves). It is used by the occupation, choices, allocation (×6), review, archetype, talents and archetype-points screens; R carries ctx (with channel_id), svc, inv, names and nbl. Step descriptions start with: occupation detail; choices header; `budget_line` (allocation, review); Review = occupation label + budget_line + `review_text`; Pulp Review adds `hero_summary_field`. [v apps/discord_bot/creation_views.py:76-94,191-194,388,579,1038-1057,1422,1528,1726-1755; apps/discord_bot/pulp_creation_views.py:135,337,479,632-638]
F3. Keeper-side texts: the roster line has no ruleset or cap info; the detail screen shows creation_notes (creation_notes_field) and keeper_pulp_field. [v cocbot/ui/keeper_text.py:62-67; apps/discord_bot/keeper_views.py:71-77; cocbot/ui/pulp_text.py:868-891]

## G. Out-of-date screens (lane R)

G1. `touch(conn, iid, expect=None, *, write=True)`: one `UPDATE investigators SET rev = rev + 1 WHERE id=? [AND rev=?]`. When the rev does not match: rollback + StaleScreen(expected, current); a missing row → NotFound. `check_current(conn, iid, expect)` is the read-only form, a no-op when expect is None. [v cocbot/characters/service.py:67-118]
G2. `InvestigatorService.writing(actor, iid, expect_rev, include_archived=False)` is a context manager: ownership `get`, then `touch`, then the archived refusal, yield; any exception rolls back. The body commits (usually via `_write`). `InvestigatorService.check_current` = ownership + read-only compare, used by writers that check before their transaction (allocate, PulpService.set_creation_talents/add_talent, CampaignService.join). [v cocbot/characters/service.py:306-328]
G3. Screens: OwnedView.rev is the revision drawn. Creation screens get `view.rev` and `view.drawn` in `_drawn` (the origin rev when state carries UNSAVED values). `StepView.show` keeps the old rev when the state carries UNSAVED keys. `StepView.compare_first` and `OwnedModal.compare_first` → check_current. `on_error`: StaleScreen → `show_stale` (content screen_stale, redraw via `redraw()`, falling back to render_panel). UNSAVED = {pending, draft, naming, named_specs, queue, before, named, confirm_remove, confirm, preview, reroll, previous_core}; a redraw drops them. [v apps/discord_bot/views.py:129-150,172-224,332-353; apps/discord_bot/creation_views.py:96-162,223-256]
G4. What tests/test_lane_r.py requires of a NEW FUNCTION THAT WRITES an investigator's rows (OWNED = investigators, investigator_skills, investigator_skill_points, investigator_occupation_picks, investigator_talents, active_investigators):
- **(a) GuardTests.test_every_function_that_writes_an_investigators_rows_is_listed** [:762-766]: `scan_service_layer` walks cocbot/ only. A function is a writer if one of its string constants holds INSERT/UPDATE/DELETE on an OWNED table, or if it calls by bare attribute or name any writer (transitive by last name segment; `repo.x` for repo functions; `.update` and `.join` ignored; calls with `write=False` ignored). It must appear in exactly one of WRITERS / HELPERS / EXEMPT. A listed entry that no longer writes also fails (stale). [v :652-712]
- **(b) WriterTests:** every WRITERS entry needs a DRIVERS[qualname] = (fixture, call with expect_rev) (test_every_listed_writer_has_a_driver :476-477). The call must raise rev by exactly 1 with no open transaction, write nothing and raise StaleScreen(shown, shown+1) on a stale rev, and write with the current rev. [v :466-512]
- **(c) Runtime recorder (Recorded classes):** each write to an OWNED table, with the cocbot/apps frames on the stack:
  - the innermost function must be listed
  - a HELPER must have a listed WRITER or EXEMPT above it
  - the write must follow the rev UPDATE in the same transaction, unless inside a trigger or an EXEMPT function
  [v :381-442,449-463]
- **(d) RecorderCoverageTests:** every WRITERS + HELPERS entry must be on the stack of at least one recorded write during a full module run (skipped on a partial run). [v :2187-2198]
- **(e) test_z3:** in cocbot/ and apps/, a parameter named `expect_rev` must be the last positional parameter or keyword-only. [v :611-626]
- **(f) test_every_writing_call_in_a_screen_sends_the_revision:** in apps/discord_bot, every call whose attribute name equals a WRITERS last segment (minus "join" and "check") must pass `expect_rev=`, except in the authored `fresh` set (CharacterCog select/unselect/skill/archive/restore/occupation/allocate/create; PulpCog heal/recover/talent_add/talent_remove; pulp_views.start_spend; LuckConfirmView._spend; CampaignCog.leave; KeeperCog.remove; RequestView._approve; ("views.py","BioModal.apply","select")), which must NOT pass it. [v :1253-1291]
- **(g) Authored lists:**
  - WRITERS: 46 entries [:41-91]
  - HELPERS: 31 [:94-126]
  - EXEMPT: create, recover_luck_campaign, import_legacy_characters, CampaignService.invite [:129-138]
  - DRIVERS [:258-342]
G5. What it requires of a NEW SCREEN OR FORM:
- (a) A new `discord.ui.Modal` subclass in apps.discord_bot must be in FORMS_PINNED (and then have a case in INVALID_FORMS: the set of classes in INVALID_FORMS must equal FORMS_PINNED; each case is tested stale → screen_stale + redraw with the new rev, and fresh → its own refusal, nothing written) or in FORMS_NOT_JUDGED with a reason. [v :973-1009,2048-2089]
- (b) SCREENS (entry point → fixture, opener) is authored, with no test forcing completeness. Each listed entry is tested: stale → nothing written, edit_message with STALE_EN, view non-None carrying the new rev, embed non-None; fresh → rev+1, no "out of date" text. [v :803-866,1217-1251]
- (c) STATE_REFUSALS: authored 21-case matrix (the out-of-date answer comes before state refusals). [v :883-926,1419]
- (d) COMMANDS: authored list of fresh commands. [v :1014-1016,1293-1308]
- (e) A new state key that holds unsaved values must be added to UNSAVED. [v apps/discord_bot/creation_views.py:100-112]
- Fixture kinds for SCREENS are in `ScreenTests.fixture`. [v :1136-1187]
G6. Campaign values and Keeper screens carry no investigator rev. join/approve/leave/remove_player touch, and are WRITERS. [v tests/test_lane_r.py:85-90; cocbot/campaigns/service.py:366,415,476]

## H. Conventions

H1. Migrations: data/sql holds 001-015 then 100-106 (105_roll_talents, 106_investigator_rev). The next free number is 107. Names must match `^(\d{3})_[\w\-]+\.(sql|py)$`; versions must be unique. 100_pulp.sql is frozen (a test asserts its header). data/sql/README.md lists only 001-008. [v cocbot/db/migrate.py:34,44-56; tests/test_pulp_fix2.py:359-361; data/sql/README.md:5-12]
H2. Tests holding an exact list of migrations (each must gain the new file):
- tests/test_occupations.py:342-348 (009…106)
- tests/test_playthrough_fixes.py:67-69 (102…106)
- tests/test_pulp_roll_talents.py:50 (105, 106)
- tests/test_pulp_storage.py:64-66 (100…106)
- tests/test_specializations.py:406-407 (104…106)

Order or position only: tests/test_arrangement.py:461,472-473; tests/test_pulp_storage.py:182-188; tests/test_migrations.py:17-28. [v each]
H3. Investigator columns: a new column written via repo.insert/update must be added to `_UPDATABLE` (else KeyError) and mapped in `_row_to_investigator` / the frozen `Investigator` dataclass (`rev` is read but not in _UPDATABLE; touch writes it directly). [v cocbot/db/repo_investigators.py:15-60,137-160; cocbot/characters/models.py:19-53]
H4. i18n: CATALOG code → (English, Chinese) in cocbot/i18n.py:30. Fork keys sit in "BEGIN lane X / END lane X" comment blocks (C2 857, FIX2 1071, FIX3 1098, FIX1 1123, INT 1173, S 1318, F 1368, G 1388, T1 1396, R 1439-1455 with no BEGIN marker, T2 1456, T3 1509, T4 1522, T5 1540). render / label(code, lang, limit) / Msg (KeyError on an unknown code). [v cocbot/i18n.py:30,857-1545,1584-1617]
H5. Tests that scan the catalogue:
- Every entry has both texts non-empty; placeholders are the same in en and zh; renders in en/zh/both [v tests/test_m2_ux.py:302-317]
- English has no CJK [v tests/test_hidden_and_english.py:197-200]
- No CJK on any line of apps/discord_bot/*.py, or in any registered command name/description/choice (>150 texts) [v tests/test_hidden_and_english.py:177-195]
- Prefix sweeps: pc_ (≥100 keys, placeholders) [v tests/test_pulp_discord_creation.py:718-732]; every "pc_..." literal used in pulp_creation_views.py, views.py, sheet_text.py and creation_text.py exists [v :734-745]; pp_ [v tests/test_pulp_discord_play.py:636-650]; sp_ [v tests/test_skills_panel.py:588-592]; arr_ [v tests/test_arrangement.py:702-706]; the lane INT block [v tests/test_pulp_discord_integration.py:726-740]; pc_cleared_<code> per CLEARED_CODES [v tests/test_pulp_discord_integration.py:299-304]
- Label 45 for btn_finish_confirm, modal_set_int, picker_category_ph [v tests/test_m2_ux.py:348-352]
- EditorView labels ≤20 [v tests/test_creation_flow_ui.py:263]
- `check_view_limits` / `check_embed_limits` (select ≤25 options, placeholder ≤150, option label/description ≤100, button ≤80, ≤5 rows, a select alone in its row; embed ≤6000, fields ≤25/1024) [v tests/test_pulp_discord_creation.py:26-67]
- Modal ≤5 children, title ≤45, input label ≤45 [v tests/test_pulp_discord_creation.py:646-649; tests/test_specializations.py:716-719]
- A campaign event kind renders `ev_<kind>` (falls back to ev_other) [v cocbot/ui/keeper_text.py:102-115]
H6. Tests reading docs:
- tests/test_pulp_talents_t3.py:315-323 reads docs/PULP.md between "### Talents in play" and "## 2. Game system" and compares the table row for row.
- tests/test_pulp_discord_integration.py:713-723 fails on any .py/.sql/.md/.json under apps, cocbot, data, tests or docs (excluding docs/audit/) containing "docs/"+"pulp/".
- No test reads docs/MANUAL_TESTING.md or README.md.
[v; grep of tests for MANUAL_TESTING/README: none]
H7. Idempotency: request ids exist only for play.
- `pulp_events.request_id` UNIQUE, with replay in `PulpService._replay` / `_run`, recover_luck_campaign prefix "id#inv".
- `roll_events.request_id` (`RollService._spend`).
- Discord passes `interaction.id`, or the prompt's key in pulp_views.
- Creation writers, campaign membership and `set_rules` have no request id: creation relies on expect_rev; set_rules writes nothing when the profile is unchanged.
[v data/sql/100_pulp.sql:140; cocbot/pulp/service.py:504-580,871-920; cocbot/rolls/service.py:335-393; apps/discord_bot/pulp_cog.py:185,232; apps/discord_bot/roll_views.py:139,214; cocbot/campaigns/service.py:730-731]
H8. Layout room: EditorView rows 0-2 are full (5 each: LAYOUT), rows 3-4 are free. The 7e step view row 4 has 4 step buttons + Sheet = 5. Pulp row 4 is one select; the Talents step uses rows 0-3 for selects and row 4 for its own buttons. [v apps/discord_bot/views.py:362-367; apps/discord_bot/creation_views.py:201-213; apps/discord_bot/pulp_creation_views.py:100-125,368-406]
H9. Import order: cocbot.campaigns.service imports cocbot.characters.service at top level. cocbot.campaigns.rules imports only i18n, mechanics.checks and rulesets. occupations.service does not import campaigns. [v cocbot/campaigns/service.py:22-35; cocbot/campaigns/rules.py:8-14; cocbot/occupations/service.py:10-56]

## Who reads what

| Item | Written by | Read by |
|---|---|---|
| Campaign rules fields | campaign_rules.rules_json via create (v1) / set_rules (/keeper rules) | ruleset, allow_other_ruleset: _ruleset_gate, join_warnings, set_rules gate, checks, rolls, pulp actions, info and summary texts. pulp_talents: join_warnings + summaries only. luck_*, critical, fumble, visibility: rolls/checks/pulp actions/summaries. No creation code reads any. Rolls snapshot rules_json per roll (from_json) |
| Investigator ruleset | create (option/env/default), switch_ruleset (drafts), legacy import (column default) | skill_bases/base_override, all_skill_keys/skill_offered, catalogue.find, check_for/preview_batch/allocate/reconcile cap split, render_step branching, EditorView buttons, compute_derived, generation, _check_pulp_age, sheet, _ruleset_gate/join_warnings, plan_check standalone profile, check_ruleset, cog autocompletes |
| Per-skill ceilings | constants: SKILL_CREATION_MAX 99 (occupations/rules.py:22), SKILL_MAX 200 (characters/service.py:40), POINTS_MAX 99 (occupations/service.py:59), occupations.credit_max/min, Mythos 99 | check_creation, allocation_error, evaluate_batch, evaluate_archetype_batch (via preview_batch, preview_archetype_batch, check_for, reconcile); _over_code picks wording by ==99; alloc_how_common text; allocate; _skill_value/set_skill |
| Campaign membership | campaign_members / campaign_investigators via join, approve(+invite), leave, remove_player, deny | context() → /check, pulp actions, sheet_embed, render_panel, EditorView._in_campaign, render_options; participations (talent change log); _ensure_not_in_campaign (archive/delete); roster/entry/pending; active_participants (set_rules gate, luck recovery) |

## Differences from the older map (4c78718)

- E7 "next migration is 105": wrong. 105 and 106 exist; the next is 107. E2's list of investigators ALTERs lacks 106 `rev`.
- I5 missed the five tests with exact migration lists (H2).
- G4 "drafts cannot be in a campaign": still true. join now starts with check_current and touches (lane R; join/approve/leave/remove_player are WRITERS); the line numbers moved (join 342-373).
- G2, G3: still correct; set_rules now cocbot/campaigns/service.py:719-744 (was 682-722), rules() 704, context 747; campaign_cog /keeper rules unchanged at 319-379.
- G5: create is now cocbot/characters/service.py:331-350 (was 231-243); the cog create is characters_cog.py:113-120 (was 103-110).
- G6 still correct: talents_allowed is passed at no call site (creation_views.py:1821-1823, views.py:546); talents_in_force / talent_problems moved to pulp/rules.py:256-290.
- B11 still correct in substance; SKILL_MAX is characters/service.py:40 (was :39), POINTS_MAX occupations/service.py:59 (was :58); evaluate_archetype_batch error at rules.py:557-559, preview_archetype_batch :737.
- A16 "every CreationService writer requires a draft via _draft": now `investigators.writing(...)` + `_require_draft`, comparing rev first; the map does not know rev, touch, UNSAVED or test_lane_r.
- E5 `_UPDATABLE` is at repo_investigators.py:15-21; the dataclass now has `rev`.
- I1 block markers moved (H4); lane R strings have no BEGIN marker.
- I6 private-name test is now tests/test_pulp_discord_integration.py:680-698.
- I2 test lines moved: test_m2_ux.py:302-317 still; pc_ checks at test_pulp_discord_creation.py:718-745.
- The older map did not record: test pins of the 7e 99 cap with no campaign (D4), the to_json upstream byte pin (C3), or the positional callers of /keeper rules and /character create (A2, C8).

## UNKNOWNS (not traced)

- Discord behaviour (choices fixed at registration, a modal must be the first response, no option prefill): from platform knowledge, not checked in docs [c].
- ScreenTests helpers `step()`, `build()`, `hero()` and spec_tests.ScreenTests: only their use was read, not their bodies.
- cocbot/ui/skills_panel.py and skill_picker internals; the archetype_points_screen body (pulp_creation_views.py ~440-600); ArchetypeStepView.
- pulp/service.py set_archetype body (243-300) beyond the drop and keep lines; roll_talents.py.
- Whether the Pulp core can be EDU for any archetype, i.e. a Language (Own) base of 70-95 (archetypes.json not read) [c].
- bootstrap.py beyond its call in tests; keeper_views beyond the cited lines; docs/CAMPAIGNS.md and docs/MANUAL_TESTING.md content (no test reads them).
- The full test suite was not run; no test result is claimed.

## Five facts a builder is most likely to get wrong

1. **The cap message wording:** `_over_code` returns the rule codes only when `skill_max == 99`. Any other limit (80, or "off" mapped to 200) is worded as pulp_over_limit, "a technical limit". 7e calls without a skill_max default to 99, and tests pin 99 and its wording for heroes with no campaign (test_pulp_creation.py:335-340, test_m2_ux.py:54, test_skills_panel.py:220).
2. **Base alone can exceed the cap:** check_creation errors on any listed row whose base + points exceeds the limit, even with 0 points. Language (Own) = EDU and characteristic edits re-derive bases silently, so an 80 cap can make Review fail without any spend. evaluate_batch also refuses lowering edits that stay over.
3. **Old rules rows read the default:** a rules row without a key takes the dataclass default (validate merges RAW_PROFILE). to_json drops a fork field equal to its default, and a test pins CampaignRules().to_json() byte for byte. So "on at 80 for existing campaigns" follows from a default of 80, "off" needs a value that is not the default, and STANDALONE_PROFILE (outside campaigns) will also carry the default.
4. **No server listing exists:** "this server's campaigns" has no lookup and no guild column on campaigns; only campaign_channels.guild_id ties a campaign to a server. list_for and the existing autocomplete list the user's memberships, and rules() refuses non-members, so a player who is not a member cannot read a campaign's rules through it; apps may not call `_rules`.
5. **Lane R wiring for a new writer:** a new writer of investigator rows (e.g. a campaign column on investigators) must touch first via `writing()`, go into WRITERS with a DRIVER, take expect_rev last or keyword-only, and pass expect_rev from every screen call unless it is listed in the `fresh` set. A new modal must be in FORMS_PINNED with an INVALID_FORMS case, or in FORMS_NOT_JUDGED. The /character create path is in `fresh`, and BioModal is full (5 inputs).

## Denials

None. One read-only listing command exited 123 because some seed filenames contain non-ASCII or space characters (`wc` could not open two data/seed files). It was not a permission denial; the listing was otherwise complete and nothing was retried.
