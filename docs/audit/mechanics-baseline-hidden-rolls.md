MECHANICS BASELINE KV (frozen export of 5c21b9b)

Source read: <scratch>/kv-src only. Paths below are relative to it.

## A. Where privacy is decided or read in play

A1. /roll: option hidden: bool = False ("Only you see the result"). The result is ephemeral iff hidden; nothing is stored; there is no campaign context. [v apps/discord_bot/main.py:121-129]
A2. /check options: target_or_skill, bonus_penalty, difficulty, talents, hidden: bool = False ("Only you see the result (a campaign player's hidden roll is still logged for the Keeper)"), declare. hidden goes into CheckArgs(... hidden, declare). [v apps/discord_bot/main.py:135-158; apps/discord_bot/roll_views.py:250-258]
A3. No other command has a hidden option. /pulp, /keeper and /campaign commands have none, and /character view has public: bool (the sheet only, not a roll). [v apps/discord_bot/pulp_cog.py:125-360; apps/discord_bot/campaign_cog.py; apps/discord_bot/characters_cog.py:156-167]
A4. CheckPlan.hidden (default False) and the property CheckPlan.private = hidden OR (campaign is not None AND rules.roll_visibility == "private"). plan_check passes hidden into both branches. Outside an active campaign, campaign is None, so only hidden counts. [v cocbot/campaigns/checks.py:33-44, 102-111]
A5. The rule roll_visibility: str = "public" is a field of CampaignRules. VISIBILITY_MODES = ("public","private"). validate refuses any other value with Msg rules_visibility_mode. It is one of _UPSTREAM_FIELDS, so it is always serialized, even at its default. [v cocbot/campaigns/rules.py:19, 28-32, 43, 67-73, 98-99]
A6. /keeper rules has the option roll_visibility, described "Who sees /check results in campaign channels". Its choices are VISIBILITY_CHOICES: "Public"->public and "Private (roller + Keeper log)"->private. Changing it is limited to the primary Keeper (the changing branch resolves with ROLE_KEEPER, and set_rules requires ROLE_KEEPER). Each change is a new campaign_rules version plus a campaign_events 'rules' row. [v apps/discord_bot/campaign_cog.py:210-211, 322-387; cocbot/campaigns/service.py:763-788]
A7. Summary texts: rules_summary -> _rules_core renders "rolls {visibility}" from rules_vis_public "public" / rules_vis_private "private (roller + Keeper log)". They are shown by /keeper rules (kp_rules_now), /campaign info (camp_info_body) and the Keeper panel footer (kp_footer). rules_note (the /check footer) does NOT name the visibility. [v cocbot/ui/keeper_text.py:26-31, 46-50, 92-100; cocbot/i18n.py:567-574; apps/discord_bot/campaign_cog.py:118-120, 378-379; cocbot/campaigns/checks.py:54-69]
A8. Other strings that speak of private results: rolls_private / rolls_public, ev_roll ("private roll: {new}"), pp_done_private, pp_confirm_footer_campaign ("...or shown only to you ... if rolls are private"), pp_kp_recover_confirm, tk_rolled_private, rules_visibility_mode. [v cocbot/i18n.py:387, 448-449, 564, 942, 1089-1091, 1109-1112, 1686]
A9. /check result: run_check re-plans and calls RollTalentService.check. The result message is sent with ephemeral=True iff roll.private, read from the STORED row, not from args. Errors (CheckTargetError) are always ephemeral. [v apps/discord_bot/main.py:159-191; apps/discord_bot/roll_views.py:261-277]
A10. Spend Luck on a /check: LuckButtonView.private = roll.private, fixed when the view is built. When private, the ephemeral roll message itself becomes the prompt (edit_message) and the outcome edits it again, so nothing is posted. When public, the prompt is a new ephemeral message (LuckConfirmView), and the outcome edits the public roll message (public_message.edit). Cancel follows the same split. [v apps/discord_bot/roll_views.py:110-178, 211-245]
A11. A talent applied after the roll (apply button) edits the same message (public or ephemeral, as the original was). The new roll row copies old.visibility. [v apps/discord_bot/roll_views.py:132-154; cocbot/rolls/service.py:233-252]
A12. The Keeper-picks request (lane Tk). When RollTalentService.check returns ask, /check posts keeper_request publicly (no ephemeral), "whatever the roll's visibility", and nothing is rolled. In KeeperPickView._roll, run_check re-plans at the press with args.hidden. If roll.private is false, the request message becomes the result (edit_message with embed and view). If it is private, the request is edited to the one line tk_rolled_private, and the embed and view go to followup.send(ephemeral=True). Every refusal from the view is ephemeral (_reply). [v apps/discord_bot/main.py:175-182; apps/discord_bot/roll_views.py:353-437, 45-49]
A13. /rolls is always ephemeral and lists only the caller's own rolls (see B6). [v apps/discord_bot/main.py:193-205]
A14. Pulp Luck spends (/pulp scratch, cheat_death, shrug_fumble, sanity, conscious, talent_luck; the next-round button). The prompt is always ephemeral. On Confirm the service sets PulpActionResult.private = private_outcome(hero.ctx, hero.rules) = (campaign is not None and rules.roll_visibility == "private"), decided inside the action's transaction (DX1). If private: the ephemeral prompt is edited to pp_done_private plus the outcome, and the rest goes as ephemeral followups. Otherwise it is edited to pp_posted, and the outcome goes as NON-ephemeral followups (post_public); a refused post becomes an ephemeral notice. A replay is shown ephemerally. A personal hero (ctx None) is never private. [v apps/discord_bot/pulp_views.py:44-120, 128-193; cocbot/pulp/service.py:130-135, 567-608]
A15. Footer of the Luck prompt: in a campaign, pp_confirm_footer_campaign (the outcome follows the visibility at Confirm); outside one, pp_confirm_footer ("posted in this channel"). [v cocbot/ui/pulp_text.py:533-538; cocbot/i18n.py:868-869, 1109-1112]
A16. /pulp table is the only /pulp command public by default. _table_scope gives private = private_outcome(channel's active campaign, its rules), for ANY caller in that channel (Keeper and outsiders included), and camp_ctx = context(caller). The message is sent with public = not private. [v apps/discord_bot/pulp_cog.py:99-109, 238-268]
A17. /pulp heal: always ephemeral (_send default public=False), whatever the visibility, in or out of a campaign. [v apps/discord_bot/pulp_cog.py:91-97, 215-236]
A18. /pulp recover: refused, ephemerally, in any campaign channel (pp_recover_campaign). Outside one, the result is ephemeral. [v apps/discord_bot/pulp_cog.py:172-189]
A19. /pulp wound, /pulp talents and /pulp reference: always ephemeral; they roll no dice and store nothing. [v apps/discord_bot/pulp_cog.py:192-213, 292-298, 355-360]
A20. /pulp talent_add and talent_remove: public = (hero.ctx is not None and not private_outcome(...)). So the post is public only for a participant in a public campaign's channel; outside campaigns it is ephemeral. [v apps/discord_bot/pulp_cog.py:285-345]
A21. /keeper luck_recovery: the Keeper roles only. The prompt is ephemeral. CampaignRecovery.private = private_outcome(camp, rules) at Confirm. A private result is shown to the Keeper only; otherwise one table is posted in the channel where the command ran. [v apps/discord_bot/pulp_views.py:196-218; cocbot/pulp/service.py:880-935; apps/discord_bot/campaign_cog.py:389-399]
A22. A talent's Luck paid through /check declare: RollTalentService._pay goes through PulpService._apply, so it carries private_outcome in its detail. The roll's own visibility is A4's. [v cocbot/pulp/roll_talents.py:487-505]
A23. Sanity: no Sanity command. Sanity enters play as a /check SAN roll (A4/A9) and as /pulp sanity (a Luck spend, A14). [v apps/discord_bot/pulp_cog.py:137-142; apps/discord_bot/main.py:136]

### A table: action -> who decides privacy -> public / ephemeral / stored

| Action | Decided by | Public | Ephemeral | Stored |
|---|---|---|---|---|
| /roll | hidden | result if not hidden | result if hidden | nothing |
| /check | CheckPlan.private (hidden OR the private rule in an active campaign channel), at plan time | result if not private | result if private; errors | rolls row (visibility); campaign_events 'roll' iff private AND participant; roll_talents rows |
| Spend Luck on /check | stored rolls.visibility | edited roll message if public | prompt (always); everything if private | rolls update, roll_events luck_spent; campaign_events luck_spend for campaign Luck, every visibility |
| Apply talent after roll | old roll's visibility, copied | edit in place | edit in place | new rolls row (copied visibility); roll_talents applied; campaign_events 'roll' iff old private AND luck_scope campaign |
| /check with Keeper pick | request: always public. Result: plan at press (args.hidden is always False here, since settle never asks for hidden) | request message; result if public | refusals; result (followup) if private | nothing until the roll; then as /check |
| /rolls | none | - | always | read only |
| /pulp Luck spends | private_outcome at Confirm (participant + private rule) | outcome if not private | prompt; outcome if private; replay | pulp_events (detail.private); campaign_events pulp_<kind> (Luck changed) and pulp_hp, every visibility |
| /pulp table | private_outcome of the channel's campaign, any caller | if not private | if private | campaign_events 'roll' iff private AND caller is participant; otherwise nothing |
| /pulp heal | fixed | never | always | pulp_events only (in a campaign: applied False, no campaign_events row) |
| /pulp recover | fixed | never | always (refused in campaign channels) | pulp_events + personal sheet |
| /pulp wound, talents, reference | fixed | never | always | nothing |
| /pulp talent_add/remove | participant AND rule public -> public | in a public campaign's channel | else | campaign_events pulp_talent_add/remove in every active campaign, every visibility |
| /keeper luck_recovery | private_outcome at Confirm | table if not private | prompt; table if private | pulp_events per hero + campaign row; campaign_events pulp_recover_luck (when Luck changed) |

## B. What is stored for a private action, and who reads it

B1. rolls.visibility TEXT NOT NULL CHECK IN ('public','private') is set from plan.private at insert. The trigger trg_rolls_immutable forbids changing it. Roll.private = visibility == "private". [v data/sql/014_rolls.sql:29, 56-76; cocbot/rolls/service.py:101-103, 206-213]
B2. Each roll stores its rules snapshot (rules_json = plan.rules.to_json(), which includes roll_visibility) and re-reads it through from_json -> validate on every _roll. [v cocbot/rolls/service.py:175-181, 212; cocbot/campaigns/rules.py:133-137]
B3. campaign_events rows of kind 'roll' have three writers, with no other source:
  (a) RollService.roll_check, when plan.private and plan.context is not None, calls record_roll(ctx, "#{id} {label} {value} ({difficulty}): {NN} {level}", ref_id=roll_id) in the roll's transaction. Actor = participant, investigator = participant's. [v cocbot/rolls/service.py:221-224; cocbot/campaigns/service.py:838-846]
  (b) RollService.insert_replacement, when old.private and old.luck_scope == "campaign" and old.campaign_id: a _log 'roll' row with the label taken from the first 'roll' row of the old roll (_keeper_label), ref_id = the new roll. [v cocbot/rolls/service.py:253-271]
  (c) PulpCog.table, when private and camp_ctx: record_roll(camp_ctx, "Pulp <table> <die> <roll>: <entry>"), with NO ref_id, in its own transaction. [v apps/discord_bot/pulp_cog.py:260-267]
  A Keeper's, assistant's or outsider's private roll writes no 'roll' row (context None). [v cocbot/campaigns/service.py:791-803; tests/test_campaigns.py:413-425]
B4. Other campaign_events rows written for play actions WHATEVER the visibility:
  - luck_spend (spend_luck_in_tx), on every campaign-Luck spend on a roll; [v cocbot/campaigns/service.py:855-872]
  - pulp_<kind> (Luck changed) and pulp_hp (hp changed), from pulp_change_in_tx; [v cocbot/campaigns/service.py:884-910; cocbot/pulp/service.py:592-596]
  - pulp_talent_add / pulp_talent_remove, through _log_talent_change. [v cocbot/pulp/service.py:366-376]
  A campaign heal writes no campaign_events row (applied False skips pulp_change_in_tx). [v cocbot/pulp/service.py:582-596, 839-860]
B5. pulp_events (fork, migration 100) has one row per Pulp action: user, investigator, campaign, kind, Luck, hp, detail_json (all PulpActionResult fields, including private) and request_id UNIQUE. It is append-only by trigger. Its only readers are the replay (_replay, recover_luck_campaign) and the LEFT JOIN in CampaignService._event, which joins it only for 'pulp_*' events (ce.ref_id = pe.event_id). A campaign heal's pulp_events row has no campaign_events row pointing at it, so no Keeper screen shows it. [v data/sql/100_pulp.sql:118-167; cocbot/pulp/service.py:514-522, 584-591, 887-906; cocbot/campaigns/service.py:677-691]
B6. /rolls: RollService.recent(user, 10) returns rolls WHERE user_id = caller, newest first. detail_embed uses get(), which raises NotFound unless the roll is the caller's, plus events and luck_status. A Keeper cannot read a player's rolls through /rolls. Private rolls carry the "private" tag in recent_line and in the context field. [v apps/discord_bot/roll_views.py:440-470; cocbot/rolls/service.py:278-295; cocbot/ui/roll_text.py:54-73, 86-89]
B7. Keeper panel history (render_history) shows CampaignService.history(limit=15), all kinds, ordered by event_id DESC, optionally filtered by investigator. It is cut to 4000 characters by history_text. The investigator detail screen shows history(limit=5) under kp_recent, cut to 1024 characters. Names come from the ACTIVE roster only. Only Keeper roles can read it (history requires KEEPER_ROLES). [v apps/discord_bot/keeper_views.py:71-88; cocbot/campaigns/service.py:693-700; cocbot/ui/keeper_text.py:153-188]
B8. event_line for a 'roll' event renders ev_roll "private roll: {new}" and, when the event has ref_id, adds roll_detail = keeper_record(ref_id) (the talent parts declared or applied, replaced_by, and the consequence, judged when the history is drawn) through roll_event_detail. Pulp detail is added only for events with pulp_detail AND field == 'luck', so pulp_hp lines carry no detail. 'roll' is not revertible. [v cocbot/ui/keeper_text.py:103-150; cocbot/campaigns/service.py:115-118, 686-691; cocbot/pulp/roll_talents.py:122-146; cocbot/ui/pulp_text.py:426-455, 898-929]
B9. Apart from the history, no Keeper surface reads rolls, roll_events, roll_talents or pulp_events. The dashboard reads none of them. [v grep of cocbot/apps; apps/dashboard/main.py (no match)]

## C. Who is who at a roll

C1. Roles: campaign_members.role keeper | assistant | player, with status invited | requested | active | removed. role_of returns the role only when the status is active. [v cocbot/campaigns/service.py:38-39, 176-185; data/sql/013_campaigns.sql:25-39]
C2. Participant = CampaignService.context(user, channel) is not None. That requires: the channel linked to an ACTIVE campaign, role_of == player, an active campaign_investigators row of the user, and the investigator existing, not archived and owned by the user. A Keeper or assistant cannot be a participant: join refuses keepers_do_not_join, and set_assistant refuses assistant_is_player. [v cocbot/campaigns/service.py:270-276, 343-374, 533-548, 791-803]
C3. At /check, _scope(user, channel) decides:
  - no active campaign on the channel: personal active investigator, standalone rules (its own ruleset), campaign None;
  - participant: the campaign view of the hero (campaign HP/MP/SAN/Luck), ctx.rules, rules version;
  - Keeper, assistant, player member without an active hero, or outsider: their personal active investigator (or a plain number) under the CAMPAIGN's rules, with context None.
  [v cocbot/campaigns/checks.py:76-111]
C4. luck_scope: "campaign" for a participant; "personal" for a hero outside any active campaign channel; "none" for everyone else in a campaign channel (no Luck button, and no declared part that costs Luck). [v cocbot/rolls/service.py:157-166; apps/discord_bot/main.py:289-297]
C5. Privacy by role at /check: a private-rule campaign makes EVERY roller private (Keeper included: plan.private True, context None, so no 'roll' row). hidden makes anyone private anywhere. [v cocbot/campaigns/checks.py:44; tests/test_campaigns.py:413-425; tests/test_hidden_and_english.py:106-111]
C6. At /pulp actions, PulpService._resolve: a participant acts on the campaign view under ctx.rules. Anyone else in a campaign channel is refused (pulp_campaign_channel; the read-only /pulp wound and talents get pp_readonly_campaign_channel). Outside campaign channels, the personal active hero acts under standalone_profile(hero ruleset). [v cocbot/pulp/service.py:493-512; apps/discord_bot/pulp_cog.py:111-119, 271-283]
C7. /pulp table works for anyone. Its privacy follows the channel's campaign for any caller (A16), and its history row is written only for a participant. /keeper luck_recovery requires a Keeper role (require_keeper) and acts on every active participant. [v apps/discord_bot/pulp_cog.py:99-109, 265; cocbot/pulp/service.py:891, 915-924]
C8. In the Keeper-pick request, a Keeper or assistant presses the effect buttons (require_keeper on each press), and only the roller presses Roll with it, Roll without and Cancel. settle asks the Keeper only when plan.context is not None, talent_pick == "keeper" and not plan.hidden. [v apps/discord_bot/roll_views.py:357-424; cocbot/pulp/roll_talents.py:215-227]

## D. Linked channels

D1. campaign_channels(channel_id TEXT PRIMARY KEY, campaign_id, guild_id, added_by, added_at): a channel belongs to at most one campaign, and a campaign may have any number of channels (in any server). This is the only per-channel store. Besides it, rolls.channel_id records where a roll was made, and campaign_events channel_link / channel_unlink rows record changes. [v data/sql/013_campaigns.sql:15-23; data/sql/014_rolls.sql:13; cocbot/campaigns/service.py:289-311]
D2. /campaign create link_channel (default True) links the current channel only, and only in a guild. create first checks that the channel is free (channel_taken), so it fails in a channel another campaign already holds. [v apps/discord_bot/campaign_cog.py:88-102; cocbot/campaigns/service.py:234-255]
D3. /keeper channel link:True|False [campaign] links or unlinks the CURRENT channel. It is limited to the primary Keeper (resolve with ROLE_KEEPER, and link_channel/unlink_channel _require ROLE_KEEPER). Linking refuses a channel of another campaign and is a no-op if the channel is already linked. Unlinking refuses a channel not linked. Nothing stops the last channel from being unlinked. [v apps/discord_bot/campaign_cog.py:304-320; cocbot/campaigns/service.py:295-311]
D4. Every reader resolves by channel -> campaign only (campaign_for_channel, context, channel_campaign). Every linked channel of a campaign therefore behaves the same for /check, /pulp, the Keeper-pick request, /campaign info and join, /keeper (resolve_campaign prefers the channel's campaign), the sheet's campaign view, /check autocomplete, and creation (channel_campaign; choosable_campaigns: any linked channel in this guild). No code distinguishes one linked channel from another or assumes there is only one. [v cocbot/campaigns/checks.py:76-88; cocbot/campaigns/creation.py:73-87, 118-124, 151; apps/discord_bot/campaign_cog.py:36-54; apps/discord_bot/views.py:55-59; apps/discord_bot/main.py:207-253]
D5. CampaignService.channels(actor, campaign) is the only lister of a campaign's channels. Its only caller is link_channel's no-op check. No screen lists a campaign's channels. [v cocbot/campaigns/service.py:278-281, 299; grep ".channels(" in cocbot/apps]
D6. Public outputs go to the channel where the command or button was used: a public /check, the Keeper-pick request, the Pulp post_public followups, and the /keeper luck_recovery table. [v apps/discord_bot/main.py:181, 191; apps/discord_bot/pulp_views.py:50-59, 107-108]

## E. The newest work (lane Tk) and hidden or private rolls

E1. settle: the Keeper picks only if plan.context is not None and plan.rules.talent_pick == "keeper" and NOT plan.hidden. A hidden roll hands the pick to the player. [v cocbot/pulp/roll_talents.py:215-227]
E2. Callers of settle:
  - settle_choices, used by the declare autocomplete with a plan built from _asked(ns) hidden; [v cocbot/pulp/roll_talents.py:247-266; apps/discord_bot/main.py:104-115, 255-297]
  - _settled, from resolve_declare when one two-effect part is named and net is given, called by RollTalentService.check (outside and inside the transaction), which raises KeeperPicks -> CheckOutcome(ask). [v cocbot/pulp/roll_talents.py:354-418, 420-485]
E3. CheckArgs.hidden is carried by the request and re-used at the press (run_check(..., self.args)). Because E1 sends hidden rolls to the player, a request always holds hidden=False. [v apps/discord_bot/roll_views.py:250-277, 381-384]
E4. keeper_request posts the request publicly "whatever the roll's visibility" (/check sends it without ephemeral). [v apps/discord_bot/roll_views.py:427-437; apps/discord_bot/main.py:175-182]
E5. KeeperPickView._roll branches on roll.private (the rule as it is at the press). If private, the request is edited to the tk_rolled_private line, and the result is sent as an ephemeral followup with its view. [v apps/discord_bot/roll_views.py:395-410]
E6. keeper_record and roll_event_detail (lanes T4 and T5) build the Keeper's line for private 'roll' rows; they depend on B3's rows existing. [v cocbot/pulp/roll_talents.py:122-146; cocbot/ui/pulp_text.py:426-455]
E7. Tests in tests/test_lane_tk.py that pin these branches:
  - BOTH_SETTLED_BY table (47-51): (participant, keeper rule, hidden True) -> "player"; every other row as listed.
  - test_i2_the_settling_table (227-251): settle over 4 rollers x hidden {F,T} x 3 parts x 6 cases; walked == 144.
  - test_i2_the_table_through_the_command (253-286): /check per roller x hidden. A Keeper-asked request is not ephemeral; the player case gives a refusal listing both effects. walked == 8.
  - test_k4_declare_list_follows_who_settles (289-312): ask("hard", hidden=True) at TABLE -> both effects.
  - test_i3_a_request_rolls_nothing (325-330): the request is not ephemeral.
  - test_i6_the_keepers_history_line_reads_as_for_a_declared_part (426-438): rule private -> exactly one 'roll' event, whose line names Scary declared and "#id Intimidate 50 (hard)".
  - test_i7_the_press_follows_the_state_at_the_press (441-482): rule set private between pick and press -> rolls.visibility 'private', content "its result is private", followup ephemeral. Back to public -> edit with embed, no followup.
  - test_i8_private_campaign_public_request_private_result (485-508): the request is public; the edited line has no numbers, embed or view; one ephemeral followup with the embed; one new 'roll' event with ref_id = the roll.
  - test_i9_an_older_row_reads_keeper_player_stores_and_bad_values_are_refused (533-539): stored JSON rows include "roll_visibility": "public".
  [v tests/test_lane_tk.py at the lines given]

## F. Tests and docs that pin today's private behaviour

F1. tests/test_hidden_and_english.py:
  - test_check_is_public_unless_hidden (90-94): a lounge check is public; hidden -> ephemeral for Alice and for the Keeper with no hero; visibilities [public, private, private].
  - test_hidden_roll_by_a_campaign_player_is_logged_for_the_keeper (96-104): a participant hidden at TABLE -> ephemeral, footer "Masks", one 'roll' event.
  - test_hidden_roll_by_the_keeper_or_an_outsider_stays_out_of_the_campaign_history (106-111).
  - test_the_keeper_log_names_the_hidden_roll (113-120): "#id STR 60".
  - luck_flow_stays_private (122-146), used by test_luck_spent_on_a_hidden_roll_stays_private (152-154, LOUNGE) and test_luck_spent_on_a_hidden_campaign_roll_stays_private (156-165, TABLE participant).
  - test_roll_is_public_unless_hidden (167-174).
  [v]
F2. tests/test_keeper_discord.py test_private_rules_make_checks_ephemeral_and_logged (209-222): /keeper rules private -> the participant's check is ephemeral and a 'roll' event exists. [v]
F3. tests/test_roll_discord.py test_private_campaign_roll_and_cancel (173-215): rule private -> ephemeral; the Luck prompt edits in place; kinds include luck_spend and exactly one 'roll'. [v]
F4. tests/test_rolls.py test_private_rolls_are_logged_once_with_roll_id (488-494). [v]
F5. tests/test_campaigns.py:
  - test_versioned_rules (368-370): sets private;
  - test_only_supported_settings (380-382): "keeper" is refused as a visibility;
  - test_plan_outside_and_inside_campaign (403-407): outside.private False;
  - test_rules_apply_to_everyone_rolling_in_the_channel (413-425): the Keeper's plan.private True with context None; only the participant's 'roll' row.
  [v]
F6. tests/test_pulp_roll_talents.py test_u4_private_campaign_roll_gets_the_keeper_record (582-594): hidden=True at TABLE -> ephemeral; 'roll' refs [old, new]; the replacement copies visibility. [v]
F7. tests/test_pulp_talents_t4.py:
  - test_w8_apply_after_a_cancelled_luck_prompt_clears_the_text (556-575): hidden in LOUNGE;
  - history() (578-584);
  - test_w10_keeper_record_names_declared_parts_and_replacements (586-605+): hidden=True at TABLE produces the 'roll' lines.
  [v]
F8. tests/test_pulp_talents_t5.py: keeper_lines (158-173) and scenario (195-217) use hidden=True at TABLE; test_y1_keeper_line_and_player_message_agree (219-265; walked counts 48/48/45/12/3); test_y1_gpt_m1_language_after_luck (268-284); test_y1_gpt_table_rows (286-339+). All read the Keeper's 'roll' lines from participant hidden rolls. [v at the lines given; the class setUp's campaign rule is not read, see UNKNOWNS]
F9. tests/test_pulp_fix2_discord.py:
  - test_cx6_draft_refused_and_campaign_change_announced_and_logged (154-173): talent_add at TABLE is not ephemeral, from outside it is ephemeral;
  - private_campaign (176-182);
  - test_cx7_private_campaign_spend_goes_to_the_player_and_history (184-194);
  - test_cx7_control_public_campaign_posts (196-201);
  - test_cx7_planted_table_and_keeper_recovery_in_a_private_campaign (203-223): the participant's table roll is ephemeral with one 'roll' row; the Keeper's is ephemeral with no row; the recovery is shown privately; a table outside campaigns is public.
  [v]
F10. tests/test_pulp_fix3.py:
  - test_visibility_is_decided_when_the_action_runs (156-169);
  - test_keeper_recovery_visibility_at_confirm (171-177);
  - HistoryDetailTests.test_every_kind_in_a_private_campaign (212+);
  - test_campaign_prompts_never_promise_the_channel (308-318).
  [v at the lines given; later assertions not read]
F11. tests/test_pulp_fix3_discord.py:
  - refused (59-62);
  - test_campaign_made_private_between_prompt_and_press (102-111);
  - test_campaign_made_public_between_prompt_and_press (113-119);
  - test_keeper_recovery_made_private_between_prompt_and_press (121-130);
  - test_private_campaign_prompt_does_not_promise_the_channel (133-141).
  [v]
F12. tests/test_pulp_discord_play.py test_tables_are_public (441-445, outside a campaign). [v]
F13. Pinned rule strings that contain roll_visibility:
  - tests/test_pulp_fixes.py 540-557: UPSTREAM_RAW byte pin '{"critical_max": 1, "fumble": "raw", "luck_spending": false, "roll_visibility": "public", "schema": 1}'; test_default_fork_fields_serialize_as_upstream with a planted private profile; test_non_default_fork_fields_are_kept_and_round_trip;
  - tests/test_lane_ha.py:26 OLD_ROW;
  - tests/test_pulp_storage.py:19, 87, 282 (OLD_RULES with "private");
  - tests/test_lane_tk.py:535-539;
  - tests/test_rolls.py:496-498.
  [v grep lines; the bodies of the test_pulp_fixes tests were read only at the grep lines]
F14. Docs that describe hidden or private rolls:
  - docs/PULP.md: 289-307 ("Table outcomes"); 405-406 (a replacement is logged for the Keeper); 416-436 (Keeper picks; hidden hands the pick to the player; the public request and the private result); 447-458 (the Keeper's history line for a private roll); 617-620 (/pulp table private); 626-632 (the hidden option, a section 7 known limit); 767-768 (recovery in a private campaign); 795-796 (a hidden roll names its own effect).
  - docs/CAMPAIGNS.md: 71 (the Roll visibility row); 81 ("private rolls" kind); 113 (DM delivery out of scope).
  - docs/MANUAL_TESTING.md: 136; 177; 553-563 (step 6 hidden; step 7 in a private campaign); 578-579; 581 (hidden declare:scary).
  - README.md: 74; 98; 138-139 (hidden); 338 (roll_visibility:Private).
  - docs/ROLLS.md (not asked, but it describes this): 7-8; 89; 132-136.
  [v grep plus reading of these ranges]
F15. Tests that read docs: tests/test_pulp_talents_t3.py:317 reads docs/PULP.md (the talent table rows). No test was found reading the privacy text of the docs. [v grep; c on whether t3 touches the privacy rows]

## G. What comes from upstream and what from the fork

G1. Wholly fork files: cocbot/pulp/* (service.py, roll_talents.py: private_outcome, settle, keeper_record), cocbot/rulesets.py, cocbot/ui/pulp_text.py, apps/discord_bot/pulp_cog.py and pulp_views.py, data/pulp/, and migrations 100-107 (100_pulp.sql: pulp_events; 105: roll_talents). [v AGENTS.md; data/sql listing]
G2. The hidden option is the fork's own ("not from any book: the fork's own"; "Fork additions outside Pulp: hidden rolls"). It lives in upstream files:
  - main.py: /roll hidden (122-129), /check hidden (140, 150, 157);
  - checks.py: CheckPlan.hidden and its use in private (40, 44, 103-111);
  - roll_views.py: CheckArgs.hidden.
  [v docs/PULP.md:626; tests/test_hidden_and_english.py:1-2; docs/ROLLS.md:135. The exact line ownership is c]
G3. Upstream in origin (c unless noted): roll_visibility and VISIBILITY_MODES (v: rules.py:30-32 names it one of "the four fields upstream's profile has (28dc1fe)"); VISIBILITY_CHOICES and the /keeper rules option; the private half of CheckPlan.private; record_roll and the private branch of roll_check; rolls.visibility (v: migration 014, under 100, is upstream's); LuckButtonView's private/public split; recent_line/detail_fields tags; ev_roll / rules_vis_* / rolls_private strings; CampaignService.history and event_line; render_history.
G4. Fork-marked blocks inside upstream files (comments name lane, CX, DX or FX), each [v at the line]:
  - rolls/service.py: insert_replacement and _keeper_label (233-271, lane T2/T4);
  - campaigns/service.py: Event.pulp_detail/roll_detail (110-113); the _event LEFT JOIN and keeper_record (677-691, DX2, W10); pulp_change_in_tx (884-910);
  - keeper_text.py: 129-139 (DX2, W10);
  - roll_views.py: CheckArgs, run_check, KeeperPickView, keeper_request (248-437, lane Tk); _talents and roll_view (lane T2);
  - main.py: _asked and the declare autocomplete (104-115, 255-304), the keeper_request branch (175-182);
  - campaign_cog.py: the Pulp and talent_pick options of /keeper rules, and luck_recovery (212-223, 354-358, 389-399);
  - rules.py: the fork fields (20-29, 44-54).
G5. Keeping upstream's files mergeable matters most in: checks.py:44 (one line serving both the rule and hidden), rolls/service.py:213/221 (upstream's record branch), campaign_cog.py:210-211/324/336/341/371 (the rule's option), and rules.py VISIBILITY_MODES / _UPSTREAM_FIELDS (the stored JSON format upstream reads). [c]

## Who reads what

| Item | Written by | Read by |
|---|---|---|
| hidden option | /roll (main.py:123); /check (main.py:150) -> CheckArgs.hidden (roll_views.py:257) | /roll: ephemeral (main.py:129). plan_check -> CheckPlan.hidden (checks.py:103-111); CheckPlan.private (checks.py:44); settle (roll_talents.py:226); declare autocomplete via _asked (main.py:115, 269-283); the request re-uses args (roll_views.py:383) |
| roll_visibility | /keeper rules -> set_rules -> campaign_rules.rules_json (campaign_cog.py:368-372; service.py:784-787); every rolls.rules_json snapshot | CheckPlan.private (checks.py:44); private_outcome (pulp/service.py:135) -> PulpActionResult.private (579), CampaignRecovery.private (935), PulpCog._table_scope (pulp_cog.py:109), _talent_changed (289); rules_summary (keeper_text.py:49); from_json/validate on every rolls row (rolls/service.py:180; rules.py:98-99) |
| plan.private | the property (checks.py:43-44) | roll_check: the visibility value and the record condition (rolls/service.py:213, 221). Nothing else reads it |
| rolls.visibility | roll_check (rolls/service.py:213); insert_replacement copies it (252) | Roll.private (102-103) -> /check ephemeral (main.py:189); LuckButtonView (roll_views.py:115, 172-178); KeeperPickView._roll (400); insert_replacement record condition (rolls/service.py:254); recent_line / detail_fields (roll_text.py:63, 89) |
| private campaign_events 'roll' | record_roll from roll_check (rolls/service.py:221-224) and PulpCog.table (pulp_cog.py:265-267); _log in insert_replacement (rolls/service.py:257-259) | history/_event + keeper_record (campaigns/service.py:677-700); event_line (keeper_text.py:103-150); render_history 15 and render_detail 5 (keeper_views.py:75, 83); _keeper_label reads the first 'roll' row of a roll (rolls/service.py:265-271) |

## UNKNOWNS

U1. Exact upstream-vs-fork ownership line by line. The frozen copy has no git and the upstream remote was not consulted, so G3 and G5 are [c]. git blame on the real repo would settle them.
U2. The privacy-related Chinese texts were not reviewed for wording, only their keys.
U3. Not read: tests/test_pulp_fix3.py beyond 217 (the HistoryDetailTests assertions); the setUp campaign of tests/test_pulp_talents_t5.py (whether its campaign rule is private); test_pulp_fixes test bodies beyond the grep lines. The test lists in F were built by grep (roll_visibility, hidden=True, private_campaign, kind 'roll', ephemeral, .private, the private strings). A test that reaches privacy through another helper name may be missing.
U4. Not scanned for privacy text: docs/ARCHITECTURE.md, docs/AUDIT.md, docs/ROADMAP.md, docs/audit/*.
U5. Discord's own behaviour (who can see an ephemeral followup after a public edit, and the 15-minute token limit) was not checked; it is taken from the code's comments.
U6. The creation flows (creation_views.py, pulp_creation_views.py) were not traced. They are ephemeral and roll no table dice in play.

## The five facts a builder is most likely to get wrong

1. CheckPlan.private is one expression for two causes: the Keeper's own hidden and the campaign rule (checks.py:44). The rule also makes a Keeper's or outsider's roll private, without any history row (context None). Dropping the rule must leave hidden working for Keepers, assistants and outsiders through the same property and the same rolls.visibility column.
2. The Keeper sees a player's roll after the fact ONLY through campaign_events 'roll' rows, and those exist only for private participant rolls (and private /pulp tables). Public rolls are never logged, and /rolls is owner-only. Many tests build their Keeper-history fixtures with hidden=True by a participant at TABLE: test_pulp_talents_t4 W10, test_pulp_talents_t5 Y1, test_pulp_roll_talents U4, test_hidden_and_english, and test_lane_tk i6/i8 through the rule. Refusing participant hidden or ignoring the rule removes the very rows those tests read.
3. Visibility is decided at three different moments:
   - /check: at the plan, then frozen in rolls.visibility (an immutable trigger), followed by the Luck flow and copied to replacements;
   - Pulp actions and /keeper luck_recovery: at Confirm (DX1);
   - the Keeper-pick request: at the roll press (a re-plan).
   Stored 'private' rows and their LuckButtonViews keep behaving privately whatever the rule becomes.
4. roll_visibility cannot simply be removed or narrowed. It is one of upstream's four always-serialized fields (a byte-pinned test). validate refuses unknown values, and from_json runs on every stored roll's rules_json snapshot (rolls/service.py:180), so stored "private" values must stay valid. Its display lives in rules_summary, /campaign info, the panel footer and the /keeper rules choices.
5. Several play outputs are ephemeral whatever the rule, and some leave no Keeper trace:
   - always ephemeral: /pulp heal (in a campaign: only a pulp_events row, no campaign_events row, so the Keeper never sees the heal dice), /pulp recover, /pulp wound, /pulp talents, and talent changes outside campaign channels;
   - private for anyone in a private-rule channel, Keeper included: /pulp table, which logs only for a participant (pulp_cog.py:265).
   Every linked channel is equivalent; no code knows a "player's channel".

## Denials

None. No command was denied. Bash/REPL use was read-only (cat/awk/grep/find/wc) on the frozen copy only. No .env file was read or listed.
