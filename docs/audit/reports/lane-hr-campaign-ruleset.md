REPORT LANE HR

Worktree <repo> (branch lane-r, base 8ccf773). Nothing committed. Full suite: 1127 passed, 11013 subtests, 0 failed, 130.6 s (budget 150 s).

1. Items
- H1 done. cocbot/campaigns/creation.py:
  - CreationPlan has a new field asked: Optional[str] = None.
  - plan_creation: the mismatch branch (the same single condition, camp.accepts) no longer raises. It sets asked = normalize(option) and ruleset = camp.ruleset.
  - Nothing else in the order changed: a campaign that allows others keeps the option; an option equal to the campaign's, no option, "none" and no campaign are as before; the not-choosable refusal stays.
  - ValidationError import and the now-dead _rules_names removed.
  apps/discord_bot/characters_cog.py create passes ruleset_asked=plan.asked to BioModal.
- H2 done.
  - apps/discord_bot/views.py BioModal: new kwarg ruleset_asked. created_message adds one line when it is set, after the campaign line (or after ha_created_gone).
  - apps/discord_bot/campaign_choice_views.py: new created_override_line(lang, inv, asked, campaign, gone). Its ruleset names use the file's existing _rules_msg, so each language renders once in bilingual mode.
  - Gone case: the investigator keeps the ruleset decided at the command (BioModal.ruleset). The line names the control by the investigator's ruleset.
- H3 done.
  - ha_create_mismatch removed from cocbot/i18n.py; nothing uses it now.
  - New ruleset description (95 chars): "Rules it uses (default: its campaign's, else the server's); a campaign that takes no other wins".
  - docs/PULP.md "Making a character for a campaign": the refusal sentence is replaced. A section 7 limit is added (see 7).
  - docs/MANUAL_TESTING.md "Which campaign" step 4 is rewritten: the 7e campaign Alpha, ruleset:Pulp Cthulhu, the form opens, the investigator is 7e, the note shows; then campaign: No campaign gives Pulp with no note; then the other_rulesets:True control.
  - README unchanged. Line 361 ("/character create ruleset:Pulp Cthulhu opens on the Archetype step") is an example list and was already conditional on the channel, so I left it. Flag it if you read it as false.

2. "Today" verified
- Every line held: plan_creation's order and its raise; the cog opening BioModal with plan.ruleset; created_campaign_line and ha_created_gone (the draft made for no campaign); the refusal test; the PULP.md sentence.
- The controls: on a 7e draft the sheet editor shows "Rules" (views.py _ruleset_buttons keeps rules_button for a non-Pulp draft). On a Pulp draft it shows "Pulp options", which holds "Switch to Call of Cthulhu 7e" (pulp_creation_views.py, draft only).
- One addition to Today, not an error: the existing ha_warn_ruleset already names these controls as "**Rules** on the sheet, or **Switch** in Pulp options".

3. Design decisions (one line each)
- The note names only the control that applies to the investigator's ruleset (7e: Rules; Pulp: Switch to Call of Cthulhu 7e in Pulp options), not both.
- The campaign name in the note is the one held at the command (BioModal.campaign_name). The rulesets come from the stored investigator and plan.asked; there is no second read of the campaign.
- The tests are in a new file, tests/test_lane_hr.py. It borrows DiscordTests' setUp and helpers by attribute, so lane Ha's tests do not run twice.
- Exact strings (cocbot/i18n.py, lane Hr block where ha_create_mismatch was):
  - hr_created_override: "Campaign **{campaign}** plays {rules} and takes no investigator of another ruleset, so this investigator uses {rules}, not {asked} as asked. For a {asked} investigator, use `/character create` with `campaign:` No campaign, or a campaign that takes {asked}." / "**{campaign}** 团使用{rules}，不接受其他规则的调查员，因此此调查员使用{rules}，而非所选的{asked}。如需{asked}调查员，请使用 `/character create` 并将 `campaign:` 设为“不为任何团”，或设为接受{asked}的团。"
  - hr_created_override_gone: "When you used the command, campaign **{campaign}** played {rules} and took no investigator of another ruleset, so this investigator uses {rules}, not {asked} as asked. To change its ruleset, use {control}." / "使用命令时，**{campaign}** 团使用{rules}，不接受其他规则的调查员，因此此调查员使用{rules}，而非所选的{asked}。如需更改其规则，请使用{control}。"
  - hr_control_rules: "**Rules** on the sheet editor" / "角色卡编辑器上的“规则”"
  - hr_control_switch: "**Switch to Call of Cthulhu 7e** in **Pulp options**" / "低俗选项中的“切换为第七版”"

4. Invariants and planted mistakes (tests/test_lane_hr.py)
- Inv 1: test_hr1_the_table_through_the_command_and_the_form.
  - A literal 12-row TABLE: campaign ruleset x other rulesets x option -> stored ruleset and asked ruleset or no note.
  - Each row runs through 4 sources (option, channel, only campaign, "No campaign" in the campaign's own channel), plus 3 rows with no campaign at all. All go through the command callback and the form's on_submit.
  - Checks: the stored ruleset, creation_campaign_id, and the exact English note once (or no note marker in either language).
- Inv 2: test_hr2_the_note_in_every_language_within_limits. An 80-char campaign name (NAME_MAX_LEN) x both directions x en/zh/both. The exact en and zh lines are counted (1,0)/(0,1)/(1,1), and the message is <= 2000.
- Inv 3: test_hr3_campaign_gone_after_an_override.
  - Both directions x archived/deleted x en/zh/both.
  - Checks: the stored ruleset is the campaign's at the command; no campaign stored; the exact gone line counted per language; the ha_created_gone line; <= 2000.
  - It also checks the named controls exist under those labels: "Rules" on a 7e draft's editor; "Pulp options" on a Pulp draft's editor; "Switch to Call of Cthulhu 7e" in its Pulp options.
- H3: test_hr4_the_ruleset_option_says_the_campaign_wins (description <= 100, its phrase, ha_create_mismatch gone from CATALOG).
- Inv 4: tests/test_lane_ha.py 84 passed (85 before, less the removed test); tests/test_lane_r.py passed whole (in the full suite).
- Planted mistakes, each in its own scratch copy under <scratch>/hr-pins/, running test_lane_hr.py:
  - p1 option kept, asked still set: 24 failed (hr1, hr2, hr3).
  - p2 accepts() ignored (override even with other rulesets on): 6 failed (hr1).
  - p3 note always English: 4 failed (hr2).
  - p4 gone flag ignored: 12 failed (hr3).
  - p5 controls swapped: 12 failed (hr3).
  - p6 note dropped: 24 failed (hr1, hr2, hr3).

5. Existing tests changed; suite result
- tests/test_lane_ha.py test_create_refuses_a_ruleset_the_campaign_does_not_take: removed and replaced by test_lane_hr. Its refusal is the behaviour reversed. Its allow_other_ruleset=True half is rows 4-6 and 10-12 of hr1's table.
- No other test changed.
- Suite: 1127 passed, 11013 subtests, 130.6 s.
- tests/test_lane_ha.py: 7.4 s before, 7.0 s after. tests/test_lane_hr.py (new): 2.4 s.

6. Upstream files touched
- apps/discord_bot/characters_cog.py (+4/-3): the description string, the docstring, one kwarg passed. That is the minimum to hand the plan's field to the form.
- apps/discord_bot/views.py (+6/-2): one kwarg and attribute in BioModal, one import name, and a 3-line append in created_message. The line's text is built in the fork file campaign_choice_views.py to keep this small.

7. UNCOVERED, limits, denials, long jobs
- UNCOVERED:
  - No test reads docs/PULP.md or docs/MANUAL_TESTING.md for the new wording.
  - README line 361 is not checked.
  - The description is checked only for length and one phrase, not for truth.
  - Not tested: a Keeper changing the campaign's ruleset or other_rulesets between the command and the form (written as a limit).
  - Not tested: the zh note's “不为任何团” matching the option list's Chinese label (it is the same text as ha_no_campaign, by hand).
  - Not tested: a DM-only campaign (invited member) with an override. Its path is the same plan_creation branch.
- Limit written to docs/PULP.md section 7, in the "making a character for a campaign" bullet: the ruleset is decided at the command. A Keeper's change to the campaign's ruleset or other_rulesets while the form is open is not followed, and the note then names the ruleset the campaign had at the command.
- Denials: none.
- Long jobs: the full suite ran once in the foreground at about 131 s, under 270 s. Nothing ran in the background.
- Scratch copies p1-p6 and dbg.py are left in hr-pins and are disposable.
