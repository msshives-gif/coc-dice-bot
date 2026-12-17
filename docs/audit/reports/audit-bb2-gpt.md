AUDIT HA3-B
THE GATE: PASSED — The closing reviews’ reported sequences are repaired, the suite passes, and I found no BLOCKER or MAJOR in Ha3. Some older wording and documentation exceptions remain, listed below.

1. Y1 — CLOSED for closing review A, Minor 1

I ran 12 combinations of ruleset, campaign availability and language, covering English, Chinese and bilingual mode. I checked 90 creation-step footers, including the interest picker, interest screen and Pulp archetype-points screen. I also ran creation, the editor, Campaign, campaign selection and saving, the sheet and Pulp options.

The independent checks reported:

screens 12 footers 90 talent cases 27 failures []

The bilingual campaign footer now reads:

“Made for campaign Alpha · starting skills capped at 80 / 为 Alpha 团创建 · 起始技能上限 80”

The Campaign screen reads:

“**Now:** Alpha · starting skills capped at 80 / **当前：**Alpha · 起始技能上限 80”

The created campaign line, campaign menu descriptions, saved message, ruleset mismatch explanation and sheet’s Made for field each contained the expected English and Chinese campaign text once. Cap zero also rendered correctly.

With no campaign available, neither ruleset showed campaign or cap text or a Campaign button.

The broader requirement that every bilingual line be wholly in its own language still has exceptions outside the repaired campaign lines. See NOTE 1.

2. Y4 — CLOSED for closing review A, Notes 1–3

I ran all nine combinations of number in force and talents held, using 0, 1 and 3 for each, in all three languages. I checked the introduction, campaign setting, Pulp options, Review, disabled lists, additions and swaps.

At zero, no selection was requested. With zero held, all four lists were disabled. With one or three held, only the lists containing held talents remained enabled.

At one, the campaign setting and ordinary refusal used the singular. An addition or swap while already over the number produced the take-away refusal and retained the held talents.

I also replayed Cold Blooded at one. Adding Hardened while already holding one other talent was refused in the singular. Clearing the other talent and then choosing Hardened succeeded.

Observed wording follows. N denotes the displayed number where the wording otherwise stays identical.

Talents introduction, zero:

EN “**Talents** are special knacks a pulp hero has. This hero takes none at creation, so there is nothing to choose here. A list below that still holds one of its talents stays open so that talent can be removed.”

ZH “**天赋**是低俗英雄拥有的特殊本领。此英雄创建时不选天赋，因此此处无需选择。下方仍持有其天赋的列表保持可用，以便移除该天赋。”

Talents introduction, one and three:

EN “**Talents** are special knacks a pulp hero has. Choose **N**: pick from the four lists below (Physical, Mental, Combat, Miscellaneous), or roll randomly (1D4 for the list, 1D10 for the talent).”

ZH “**天赋**是低俗英雄拥有的特殊本领。选择 **N** 项：从下方四个列表（身体、心智、战斗、杂项）中选择，或随机掷骰（1D4 决定列表，1D10 决定天赋）。”

Campaign setting on the Talents step:

EN “This hero takes **0** talents at creation, as campaign **Beta** sets it.”
EN “This hero takes **1** talent at creation, as campaign **Beta** sets it.”
EN “This hero takes **3** talents at creation, as campaign **Beta** sets it.”

ZH “该英雄创建时选择 **N** 项天赋，由 **Beta** 团设定。”

Pulp options, zero, one and three:

EN “**Talents at creation:** N, set by campaign **Beta** (its Keeper decides it while this hero is made for that campaign).”

ZH “**创建时天赋数量：** N，由 **Beta** 团设定（此英雄为该团创建期间由其守秘人决定）。”

Refusal while already over the number, zero and one:

EN “⚠️ Nothing was saved: this hero holds more talents than its number now (N), so none can be added. Take talents away first.”

ZH “⚠️ 未保存任何内容：此英雄持有的天赋多于当前数量（N），因此不能添加。请先移除天赋。”

Ordinary refusal at the number:

EN “⚠️ At most 0 talents may be chosen.”
EN “⚠️ At most 1 talent may be chosen.”
EN “⚠️ At most 3 talents may be chosen.”

ZH “⚠️ 最多只能选择 N 项天赋。”

The zero case was a direct callback probe. The corresponding empty lists were disabled.

Review warnings, all three over-number combinations:

EN “1 pulp talent chosen; the usual number is 0. Check with your Keeper.”
ZH “已选择 1 项低俗天赋；通常为 0 项。请与守秘人确认。”

EN “3 pulp talents chosen; the usual number is 0. Check with your Keeper.”
ZH “已选择 3 项低俗天赋；通常为 0 项。请与守秘人确认。”

EN “3 pulp talents chosen; the usual number is 1. Check with your Keeper.”
ZH “已选择 3 项低俗天赋；通常为 1 项。请与守秘人确认。”

The warnings disappeared at or below the number. Being below it produced the existing too-few error. See NOTE 2 for remaining singular wording.

3. Y6, MANUAL — CLOSED for both rewritten sequences

I followed docs/MANUAL_TESTING.md:343–421 in order through the fake-interaction layer, keeping the campaigns, invitations and investigators from the preceding steps.

Before any campaign exists and Which campaign, steps 1–6:

All matched. Plain acquired the Campaign button after campaign creation. Bea, Cal, Dee, Eve and Fay received the stated choices. The incompatible ruleset refusal created no investigator. Enabling other rulesets opened the form.

The cap, steps 1–6:

The footer and allocation help were correct. Listen 80 saved, 81 was refused. Credit Rating 90 saved. Language(Own) at EDU 85 was refused at 86. The live cap changes, permitted reductions and subsequent Review results matched.

The rewritten step 5 worked exactly. The eight additional allocations used 78 interest points. The first Finish press requested confirmation. After the Keeper changed the cap to 30, confirming on that same screen returned one message:

“⚠️ Not finished yet:
- Over 30, the cap on starting skills of campaign **Alpha**: Listen 80, Brawl 31, Climb 31, Drive Auto 31, Jump 31, Library Use 31, Spot Hidden 31, Stealth 31 and 1 more. Lower their points.”

The newly drawn Review had the same error and disabled Finish. Restoring 80 cleared the error. Viewing Cal named Alpha.

The Campaign screen, steps 1–4:

All matched. Switching the campaign preserved Cal’s ruleset. The biography edit invalidated the earlier Campaign screen. Back worked after both the biography edit and Bea’s separate switch to 7e.

Talents, steps 1–5:

All matched. I additionally checked all 22 archetype previews at three talents. All 22 displayed “Choose 3 talents.”

The fourth-list addition was refused while Hal held two at one. Both removals saved. At zero, the last talent could be removed. Hal finished with three, joined Beta without a talent warning, and subsequently rolled three random talents after the Keeper lowered the number to one.

Joining with skills over the cap, step 1:

The new Gamma campaign produced a request, despite A’s earlier Alpha and Beta invitations. The reply, request screen, approval and history agreed. Cthulhu Mythos was excluded.

Using Accounting, Charm, Climb, Dodge, Drive Auto, History, Jump, Listen and Swim, the history named eight and ended “and 1 more”.

Two qualifications about the manual’s input labels and unrestricted choice of nine skills appear in NOTES 3 and 4.

4. Y6, DOCUMENTATION — CLOSED for closing review B’s reported sequences

I exercised the changed claims in both documents.

docs/PULP.md:183–188 and docs/CAMPAIGNS.md:88

The typed campaign precedence matched. Mixed-case names worked, ambiguous names were refused, numeric IDs took precedence, and conflicting names could be selected from autocomplete. “none” and “NONE” selected no campaign.

A superscript digit with no matching name was refused without an exception. With a campaign actually named “²”, the exact-name fallback selected it.

Archiving or removing the campaign between opening and submitting the form created the investigator without a campaign and displayed the explanatory message.

docs/PULP.md:195–197, 623–625

With 30 campaigns, autocomplete contained No campaign plus 24 campaigns. Searching Night30 narrowed it correctly. The Campaign screen retained Night01, Night25 and Night30 when eligible, selected the current one and reported six omitted campaigns.

In an ineligible DM, Night30 was absent, with the explanation displayed. An unlinked campaign became available after an invitation and remained available after joining. Selecting it replaced Night30.

docs/PULP.md:230–235

The removal and addition rules matched the Talents replay above.

I checked allocation help at caps 0, 30, 80, 98, 99, 120 and 200 under both rulesets. Standard 7e retained Max 99 at 99 and above. Pulp displayed the positive campaign cap.

At cap 120, standard 7e accepted Listen 99 and refused 100. Pulp accepted 120 and refused 121.

docs/PULP.md:610–618

The 7e creation paragraph remained English in Chinese mode. Its ruleset and campaign lines were Chinese. Bilingual rendering has the exception in NOTE 1.

Skill, occupation and characteristic lists followed the language preference. A typed Chinese skill name retained its Chinese label, the selected skill key produced its English label, and a specialization followed the player’s language.

Across 181 occupations, the two Chinese Keeper notes appeared in Chinese and bilingual mode and neither appeared in English. Nine occupation entries retained Chinese source terms in import notes.

The general wording about forms needs the qualification in NOTE 5.

docs/PULP.md:625–635

Changing DEX from 70 to 80 with 45 interest points on Dodge produced a Review error at 85 under both rulesets. Reducing the points cleared it.

A finished Pulp hero made for Alpha joined Beta with the appropriate warnings while retaining Alpha, three talents and Listen 90.

For caps 80 → 0 → 50 → 80, both stored campaign versions and roll snapshots retained the nondefault settings. A reader with skill_cap removed from its accepted fields rejected those records with rules_unknown. The records at 80 remained readable.

The long-name bilingual archetype-points replay produced 2,000 characters, five English refusals, four complete Chinese refusals and a cut fifth Chinese refusal. All ten original point allocations and the revision were unchanged.

With 60 specializations, each English, Chinese and bilingual join produced a 188-character English history reason naming three whole skills and ending “and 57 more”. The hard-length helper returned eight characters when given room three. Its sole production caller supplies 200.

docs/PULP.md:691–696

The observed revision changes were:

Unchanged biography       3 → 4
Make active again         4 → 5
Unchanged points form     5 → 5
Same occupation           5 → 5
Same ruleset              5 → 5
Same campaign             5 → 5
Personal Luck spend       5 → 6

The unchanged points form answered “No changes.” A prior editor rejected its next action after the Luck spend and redrew.

docs/CAMPAIGNS.md:9–10, 59, 74, 88, 94

A controlled roll of 05 against 25 produced CRITICAL in Alpha for a nonmember, Keeper and participant under critical_max 5. Outside Alpha it produced EXTREME. Campaign results identified Alpha and the rules version.

The Keeper enabled Luck spending and changed the cap. The rules summary reflected the settings. Stored rules versions contained the author and time. The nonmember could read creation choices but was refused the Keeper panel and rule changes. Another user failed the panel ownership check. The Keeper could retrieve an active participant and could no longer retrieve that participant’s entry after leaving.

The English history exception was confirmed in all three languages.

There are remaining qualifications to the campaign-access and settings wording in NOTES 6 and 7.

5. WHOLE SUITE — CLOSED

Frozen src, specified interpreter, bytecode and pytest cache disabled.

1062 passed, 103 warnings, 9551 subtests passed in 102.27s (0:01:42)

Exit 0. The suite reported that it was within its 150-second budget.

NEW FINDINGS

BLOCKER: None.
MAJOR: None.
MINOR: None under the stated closing bar.

NOTE 1. Other bilingual parameters still repeat both languages.

apps/discord_bot/views.py:282, 294–295
apps/discord_bot/pulp_creation_views.py:78–80, 688
apps/discord_bot/campaign_cog.py:115–117, 372–373

Set language to both and create a Pulp hero for Beta with three talents. Both creation paragraphs contain “three special knacks / 三项特殊本领”. Both ruleset lines contain “Pulp Cthulhu / 低俗克苏鲁”. The same ruleset duplication occurs on 7e creation.

Open Pulp options and the hit-point formula is also rendered twice in both languages. Open `/keeper rules` or `/campaign info` in bilingual mode and the nested rules summary repeats the bilingual cap wording.

These are existing instances of the rendered-parameter pattern. The campaign lines specifically identified by closing review A are repaired.

NOTE 2. Singular wording remains incomplete outside the three repaired messages.

cocbot/i18n.py:635, 1201, 1213
cocbot/pulp/rules.py:283

Set Beta to one talent and open Talents or Review with zero held. The error reads “0 of 1 pulp talents chosen.” Chinese reads “已选择 0/1 项低俗天赋。”

On a Pulp draft without a campaign, open Pulp options and select one. The option reads “1 talents at creation”, and the Talents setting reads “This hero takes **1** talents at creation (change it under Pulp options on the sheet).”

The campaign-specific setting, over-number warning and ordinary refusal were repaired.

NOTE 3. Two manual labels differ from literal command input.

docs/MANUAL_TESTING.md:371, 377
data/occupations/occupations.json:4519–4520

Type Government Official directly into `/character occupation`. The bot answers “No occupation matching 'Government Official'.” Autocomplete offers Government Officials, which works.

Type Language (Own) into `/character allocate`. The bot answers “Unknown skill 'Language (Own)'.” Selecting Language(Own) from autocomplete produces the intended cap refusal at 86.

The manual succeeds with the offered choices.

NOTE 4. The history example depends on which nine skills are chosen.

docs/MANUAL_TESTING.md:417–421
cocbot/occupations/rules.py:66–73

Repeat Ian’s Gamma request with Anthropology, Archaeology, Artillery, Disguise, Electrical Repair, Mechanical Repair, Psychoanalysis, Sleight of Hand and Natural World at 85, plus Cthulhu Mythos at 85.

The three visible request and approval messages correctly name eight and report one more. The 188-character history reason names seven and ends “and 2 more”.

The manual does not specify nine short names, so its assertion that all eight fit is conditional. The history mechanism works as designed.

NOTE 5. The initial biography form remains English.

docs/PULP.md:610–618
apps/discord_bot/views.py:244–260

Set the player’s language to Chinese and run `/character create` for Alpha. Before submission, the form title is “New investigator”, with English field labels and hints. The same occurs in bilingual mode. The more qualified “Nearly everything” description is reasonable, although the biography form is another exception alongside the creation paragraph.

NOTE 6. Campaign information is another role-independent read.

docs/CAMPAIGNS.md:10, 59
apps/discord_bot/campaign_cog.py:105–128
cocbot/campaigns/creation.py:60–70

Create Alpha, grant A no membership, and run `/campaign info` as A in Alpha’s linked channel.

The response shows the Keeper’s mention, rules version, detailed rules and ruleset, with the player’s role displayed as a dash. Creation also reads whether other rulesets are permitted.

The two-read exception and the description of what a server participant can see remain incomplete. The probe obtained no Keeper controls or other player’s investigator.

NOTE 7. Pulp does have a Sanity-related toggle.

docs/CAMPAIGNS.md:74
apps/discord_bot/campaign_cog.py:327–328, 343–350

Set Alpha to Pulp and run `/keeper rules halve_sanity:False`, then True. Both commands succeed, producing successive rules versions and showing the setting off and on.

The sentence saying no Sanity toggle exists needs a standard-7e qualification.

NOT COVERED

Live Discord transport or real servers, as instructed. All command and screen journeys used fake interactions.

The complete pre-cap bot and a real downgrade. I exercised stored snapshots with the current reader’s accepted-field set reduced to emulate the earlier reader.

Historical behavior before the campaign feature, independent linguistic certification and unrelated feature audits were outside this confirmation.

RECEIPTS

All scripts and logs are under work-b/, including screens.log, manual.log, manual-singular.log, manual-spaced.log, docs.log, more.log, last.log, suite.log and verify.py.

No changes were made to src/ or papers/. No background process remains running.

DENIALS

None. The literal occupation and skill-name failures were bot responses. The manual was rerun from setup with autocomplete selections and completed through approval and history.
