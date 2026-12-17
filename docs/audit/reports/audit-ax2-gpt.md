AUDIT HA-B

VERDICT: REOPEN — Four major player-facing defects, plus incorrect instructions, missing campaign context and localization failures. The service tests passed, but the sandbox prevented execution of the fake Discord journeys.

FINDINGS

MAJOR 1 — A player cannot reduce three talents to one through the Talents screen.

By reading. apps/discord_bot/pulp_creation_views.py:382–395, 420–433; cocbot/pulp/service.py:329–330; cocbot/pulp/rules.py:282–285.

Sequence: Make a Pulp Adventurer for Beta with talents set to 3. Choose Endurance (Physical), Hardened (Mental) and Alert (Combat). K changes Beta to talents:1. Reopen Talents and clear any one of those three lists.

Each list preserves the selections in the other lists. Clearing one submits two talents, which the service refuses:

“⚠️ At most 1 talents may be chosen.”

Every possible first removal receives that refusal. Review says:

“3 pulp talents chosen; the usual number is 1. Check with your Keeper.”

This is a warning, so the player can finish with all three, but cannot reach the campaign's requested one through that screen. Joining then reports the discrepancy.

At talents:0 all four lists are disabled. The player retains all three talents. docs/PULP.md:707–708 acknowledges the zero-setting limitation, but its instruction to remove talents before lowering the setting is unavailable to a player when a Keeper has already changed it. The three-to-one failure is separate from that documented limit.

MAJOR 2 — Campaign history silently loses over-cap skills.

By reading, with an independent character-count calculation. cocbot/campaigns/service.py:44, 376–392, 451–472; data/sql/013_campaigns.sql:92; cocbot/ui/keeper_text.py:140–143.

Sequence: Finish Ada, set the following skills to 85 with `/character skill`, then join Alpha at cap 80:

Accounting, Anthropology, Appraise, Archaeology, Charm, Climb, Disguise, Drive Auto, Fast Talk, First Aid, History, Intimidate, Library Use, Listen.

The player receives the full list. The history reason is restricted to 200 characters. Applying that exact cutoff to the English catalogue text produces:

“**Ada** has skills over this campaign's cap on starting skills (80): Accounting 85, Anthropology 85, Appraise 85, Archaeology 85, Charm 85, Climb 85, Disguise 85, Drive Auto 85, Fast Talk 85, First Ai”

There is no indication that anything was omitted. The remainder of First Aid and the last four skills are permanently absent from the event.

Direct join, panel approval and approval through `/keeper invite` all reach this same write. This contradicts H7 and docs/CAMPAIGNS.md:87. For an invited player's direct join, history is the Keeper's only notification.

MAJOR 3 — A long over-cap list can make the Keeper's approval screen impossible to open.

By reading, with an independent length calculation. apps/discord_bot/keeper_views.py:202–214; apps/discord_bot/campaign_cog.py:153–157, 259–263; cocbot/campaigns/service.py:466–472; cocbot/specializations.py:40–42, 150–158.

Sequence: On a finished investigator, enter 60 different Language specializations with 24-character labels, each at 85. For example, use 22 L characters followed by 01 through 60. Request membership in a campaign capped at 80. The Keeper uses bilingual mode and selects that request in the panel.

The English skill list alone occupies 2,398 characters. The Chinese list occupies 2,038. That is 4,436 characters before the request introduction, name and warning text.

The request embed puts the entire result into its description without a cutoff. Discord's 4,096-character description limit is exceeded. The Keeper cannot reach the approval buttons through that request screen.

The player’s request reply and the alternative `/keeper invite` approval reply instead cut the text at 2,000 characters. History also loses the list as described above.

MAJOR 4 — A live cap reduction can produce an unsendable Finish refusal and a Review that omits blocking errors.

By reading, with independent message-length calculations. cocbot/characters/service.py:799–802; apps/discord_bot/creation_views.py:1742–1743, 1823–1841; apps/discord_bot/views.py:120–144; cocbot/ui/creation_text.py:175–187.

Sequence: In bilingual mode, make a 7e Government Officials draft with EDU 85, APP 50, INT 80 and DEX 60. At cap 80, put Credit Rating at 50 and spend enough points to put each of these skills at 31:

Charm, History, Intimidate, Fast Talk, Listen, Persuade, Psychology, Brawl, Climb, Drive Auto, First Aid, Jump, Library Use, Spot Hidden, Stealth, Swim, Throw, Dodge, Handgun, Rifle/Shotgun.

These fit the occupation and interest budgets. Open Review and press Finish once to reach the unspent-points confirmation. K lowers the cap to 30. Confirm Finish.

The service correctly refuses. The reply begins:

“⚠️ Not finished yet:
- Charm is 31: over 30, the cap on starting skills of campaign **Alpha**. Lower its points.”

The bilingual refusal for those 20 skills is approximately 2,787 characters with campaign name Alpha. The error handler sends the complete string as one message, exceeding Discord's 2,000-character limit. The draft remains unfinished, without a usable refusal.

Repeat with an allowed 80-character campaign name. The bilingual Review error lines alone occupy approximately 5,720 characters. Review clips its error list at 4,000 characters, then clips the description again at 4,096. Players cannot see every error blocking Finish. This requires no hand-entered skills, unlike the separate extreme Review limitation in docs/PULP.md:698–700.

MINOR 1 — Pulp creation gives the wrong talent instructions twice.

By reading. apps/discord_bot/views.py:275–284; cocbot/i18n.py:675–682, 759; apps/discord_bot/pulp_creation_views.py:159–164; data/pulp/archetypes.json:34–38.

Sequence: K sets Beta to Pulp with talents:3. A creates Ada for Beta and previews Adventurer.

The creation reply includes:

“3) **Talents**, two special knacks;”

The archetype preview says:

“Choose 2 talents.”

Pulp options subsequently says:

“**Talents at creation:** 3, set by campaign **Beta** (its Keeper decides it while this hero is made for that campaign).”

Choosing the instructed two causes Review to report “2 of 3 pulp talents chosen.”

The same contradictory instructions occur at talents:0. The Chinese creation message likewise says “3) **天赋**，两项特殊本领；”.

MINOR 2 — Choices loses the campaign and cap on both creation journeys.

By reading. apps/discord_bot/creation_views.py:191–198, 584–588; cocbot/i18n.py:138–140.

Sequence: Make either a 7e or Pulp draft for a campaign, select its occupation, and navigate to Choices. This also occurs for occupations with no choices.

Choices replaces the entire common footer with:

“A complete group is saved at once · a partly filled group, or a change that returns occupation points, waits for Save choices · resume any time from the sheet editor”

The “Made for campaign Alpha · starting skills capped at 80” line is gone. Changing the cap and reopening Choices still shows no campaign line.

This contradicts H7 and docs/PULP.md:214.

MINOR 3 — A current campaign beyond the first 24 disappears from the Campaign select without explanation.

By reading. apps/discord_bot/characters_cog.py:135–146; apps/discord_bot/campaign_choice_views.py:64–79, 92–99.

Sequence: Create 30 eligible campaigns named Night01 through Night30. Search for Night30 in `/character create` autocomplete, select it, submit the form, then open Campaign.

Autocomplete filters before applying its limit, so Night30 can be found. The Campaign screen says:

“**Now:** Night30 · starting skills capped at 80”

Its select contains No campaign and Night01 through Night24. Nothing is preselected. The unlisted warning is absent because it tests membership in the full list of 30.

The 24-campaign display limit is documented in section 7. The missing current selection and missing explanation are additional consequences. By comparison, opening the same draft in a DM where Night30 is genuinely ineligible does produce:

“**Night30** is not among the campaigns you may choose here; choosing another replaces it.”

MINOR 4 — Back fails on a redrawn Campaign screen after a ruleset switch elsewhere.

By reading. apps/discord_bot/campaign_choice_views.py:129–138; apps/discord_bot/pulp_creation_views.py:653–665, 776–783; apps/discord_bot/views.py:147–167.

Sequence: Open Campaign from Pulp options. In a second editor switch the same draft to 7e. Select a campaign on the original screen.

The standard stale-screen handler redraws Campaign with its fresh revision. It preserves the old Pulp-options origin. The player can now save a selection, but pressing Back attempts to open Pulp options on the 7e draft and replies:

“⚠️ Only Pulp heroes have archetypes and talents.”

The redrawn panel's Back control remains unusable.

MINOR 5 — Multi-error allocation refusals are English in Chinese mode.

By reading. cocbot/occupations/rules.py:479–485; cocbot/occupations/service.py:76–83; apps/discord_bot/characters_cog.py:353–362; apps/discord_bot/views.py:120–134.

Sequence: Set language to Chinese. On a Government Officials draft for Alpha, use `/character allocate skill:Library Use occupation_points:61` with sufficient budget.

This produces two errors because Library Use is outside that occupation and its total would be 81. The exception combines both English strings before the command's localization handler receives them:

“⚠️ Library Use: occupation points can only go to this occupation's skills and Credit Rating.
Library Use would be 81: over 80, the cap on starting skills of campaign **Alpha**. Nothing was saved. (Lowering its points is always allowed.)”

The forms render individual errors and avoid this problem.

MINOR 6 — A finished hero's stored ruleset warning points to controls that are gone.

By reading. cocbot/occupations/service.py:648–657; cocbot/characters/service.py:813–818; cocbot/i18n.py:1557–1561; apps/discord_bot/views.py:74–79, 433–437, 457–469.

Sequence: Make a valid 7e occupation-based draft, change its campaign to Pulp-only Beta, acknowledge unspent points and Finish. Open its sheet.

The Review warning survives in Keeper notes, as requested, but still says:

“Campaign **Beta** plays Pulp Cthulhu and takes no investigator of another ruleset: switch this one's ruleset (**Rules** on the sheet, or **Switch** in Pulp options) or choose another campaign (**Campaign**) before joining.”

After Finish, neither the ruleset switch nor Campaign is available. Joining Beta is refused.

MINOR 7 — The manual's sheet check can show Beta instead of Alpha.

By reading. docs/MANUAL_TESTING.md:351–369; apps/discord_bot/views.py:265–270; apps/discord_bot/characters_cog.py:101–110, 156–166.

Sequence: Start with no active investigator and follow the new manual in order. Create the Beta hero first, then the Alpha investigator. Complete the cap exercises on Alpha and run the specified `/character view` in L without naming an investigator.

The first Beta hero is still active. The sheet's Made for field reads:

“Campaign **Beta** · starting skills capped at 80”

The checklist expects Alpha. Creating or editing a subsequent draft does not automatically select it.

NOTE 1 — The no-campaign comparison has a visible exception.

By reading. apps/discord_bot/views.py:432–437; apps/discord_bot/pulp_creation_views.py:720–726; apps/discord_bot/campaign_choice_views.py:49–54, 78–79.

A player with zero eligible campaigns gets the old post-creation wording, but the draft editor and Pulp options now have a Campaign button. Opening it offers No campaign and says “There is no campaign you can choose here.”

That is consistent with H5's draft control but differs from the literal requirement that such a player see exactly what they saw before.

NOTE 2 — A campaign deleted while its creation form is open produces an unrelated duplicate-name error.

By reading. apps/discord_bot/views.py:265–267; cocbot/characters/service.py:346–354; data/sql/107_creation_campaign.sql:9.

Sequence: Open the creation form for Alpha, delete Alpha with foreign keys enabled, then submit the form with a previously unused name Ada.

The insert references a nonexistent campaign. The generic integrity-error handler returns:

“⚠️ You already have an investigator named 'Ada'.”

No investigator is created.

OTHER JOURNEY RESULTS

The following screen results are by reading unless explicitly identified as executed service checks.

CREATE

The option/channel/only-campaign/none precedence is implemented in cocbot/campaigns/creation.py:126–151. With the standard default and Alpha 7e, Beta Pulp:

- Zero campaigns: form opens, standard draft, no campaign, no additional creation line. Autocomplete offers No campaign.
- Alpha only: form opens, 7e draft for Alpha. Autocomplete offers No campaign and Alpha.
- Alpha and Beta, unlinked channel, no option: form opens, standard draft without a campaign. The reply adds “No campaign was chosen, and there are 2 campaigns you could make it for here: choose one with **Campaign** on the sheet editor (or in Pulp options).”
- Explicit Beta, including in Alpha's channel: form opens, Pulp draft for Beta. “Made for campaign **Beta**: starting skills capped at 80. To change it, use **Campaign** on the sheet editor (or in Pulp options).”
- Alpha's channel without options: form opens, Alpha and 7e.
- Explicit No campaign overrides channel selection. With one eligible campaign the reply says “Made for no campaign: no cap on starting skills. To make it for one, use **Campaign** on the sheet editor (or in Pulp options).”
- DM: only invited and active memberships are listed. One is automatically selected, two leave the draft unassigned unless specified.
- Ineligible numeric ID: no form. “⚠️ That campaign cannot be chosen here. Pick one from the list: a campaign with a channel in this server, or one you are invited to or play in.”
- Pulp requested for 7e-only Alpha: no form. “⚠️ Campaign **Alpha** plays Call of Cthulhu 7e and takes no investigator of another ruleset, so nothing was created with Pulp Cthulhu. Leave out `ruleset` to use the campaign's, or choose another campaign (or No campaign).” Enabling other rulesets permits it.
- The Keeper is an active member and can create for the campaign, including from a DM.

POINTS AND FINISH

Executed service checks covered both rulesets, the 80/81 boundary, Credit Rating 90, Language (Own) at EDU 85 with zero and one point, specializations, Pulp archetype points, no cap, no campaign, mid-draft lowering and Finish refusal.

The ordinary occupation, interest, single-skill, other-skill, specialization and archetype forms converge on the batch validators. `/character allocate` also uses the batch validator. The English Listen refusal is:

“Listen would be 81: over 80, the cap on starting skills of campaign **Alpha**. Nothing was saved. (Lowering its points is always allowed.)”

Review at 90 says:

“❌ Listen is 90: over 80, the cap on starting skills of campaign **Alpha**. Lower its points.”

The tested 90 → 85 edit succeeded, Review still blocked, 91 was refused, and 80 cleared the error. Pulp archetype lowering was also tested. The separate `allocation_error` lowering branch is confined to conversion of a manual value. I could not establish a normal screen journey that creates both that manual value and existing allocation points on the same skill. The ordinary conversion refusal was tested, but that lowering branch remains unexecuted.

Occupation, Points, Review, Pulp Archetype and Talents use the live common footer. Choices is the exception above. The overview help includes “Max 80 per skill with points (campaign **Alpha**)”. The archetype points screen carries the footer but its separate help describes point entry without repeating the cap.

CAMPAIGN, SHEET AND TALENTS

The service checks passed for revision increments, stale-write refusal, ownership, finished-investigator refusal and eligibility. Biography changes should produce the standard stale answer and a new Campaign screen with a working revision. Ordinary Back returns to the correct origin. Both finished editor variants omit Campaign.

Draft sheets add “Campaign **Alpha** · starting skills capped at 80”; finished sheets add “Campaign **Alpha**”. The lookup is independent of the viewing channel. Archive and missing-campaign behavior passed at service level. The migration contains ON DELETE SET NULL, but the existing disappearance test disables foreign keys before deletion.

The campaign count of three was tested through talent selection, Review and basic-sheet Finish. The occupation-based Finish path also writes the effective count and retains the mismatch warning by reading cocbot/characters/service.py:790–819. Actual talent rows determine the join warning.

At zero, the Talents step says “Chosen: **0 of 0**.” and disables its lists and random button. Zero talents satisfy its count check. `/pulp table random_talents` uses the campaign setting for an acting Pulp hero. With zero it sends only the random-talents heading, without an explanation that zero talents were requested.

KEEPER AND JOIN

Rules validation passed for 80, 0, 29 and 201. The callback's invalid-value message is “⚠️ The cap on starting skills is 0 (no cap) or a whole number from 30 to 200.” The slash option also declares a hard maximum of 200.

Rules, campaign info and the roster footer share “starting skills capped at 80” or “no cap on starting skills” under both rulesets.

The direct join service test recorded Library Use 85. The visible note for Ada is:

“• **Ada** has skills over this campaign's cap on starting skills (80): Library Use 85. A note, not a block: check with your Keeper.”

An invited player gets the note with the successful join. The Keeper receives no direct message. An uninvited player gets the note with the request, and the Keeper sees it before approval and again with “✅ Request approved.” Inviting a pending requester also approves and displays the note. Both approval paths use the same activation event as direct join. Cap off and Credit Rating alone produced no cap note in the executed tests.

WHAT I RAN

Frozen source 0113735, specified Python 3.12.15 interpreter, pytest with cache provider and bytecode writing disabled.

- tests/test_lane_ha.py excluding DiscordTests — 34 passed, 17 deselected.
- Campaign, Pulp fixes, Pulp creation, M2 UX, specializations, Pulp catalogue, lane R writer and touch tests, excluding disk-backed cases — 148 passed, 10 deselected, 2,312 subtests passed.
- Occupation allocation, budgets, Review/Finish, manual-value regression and skills-panel text tests — 27 passed, 14 subtests passed.

Total: 209 passed, 2,326 reported subtests passed. Each run emitted the discord.py audioop deprecation warning.

I read the supplied brief, diff, affected code, fixtures, relevant catalogues, migrations and documentation. I independently calculated the message lengths and history cutoff reported above.

NOT COVERED

I could not execute the fake-interaction callbacks, complete end-to-end drafts, three-language component checks, real foreign-key deletion, occupation-based campaign talent persistence, approval-path note display, random-talents command, or the manual checklist interactively. These were examined by reading. The full suite was not run.

The catalogue language tests passed. I found no exposed specialization key containing “__” in the normal cap-message paths by reading. I cannot certify every rendered English, Chinese or bilingual screen. The existing 7e creation introduction and several editor controls also remain English in Chinese mode, independently of the new campaign strings.

DENIALS

- The sandbox rejected the escalated request to create the authorized audit-ha-b directory with “approval request failed”. I did not retry through another access route. That prevented writing the probe scripts and isolated Discord database fixtures.
- PowerShell constrained language mode refused construction of a UTF-8 encoding object for console output. I used ordinary read-only `rg` output to inspect the original Chinese text.

No files changed. No bot launched, Discord connection made, or background job left running.
