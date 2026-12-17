AUDIT HA2-A

THE GATE: PASSED. Every first-round finding in my lens is closed when its own sequence is replayed, the suite is green, a player with no campaign sees the same screens as before lane Ha, and I found no new BLOCKER or MAJOR (one new MINOR and two MINOR manual errors, none of which stop play).

Where my work is: all probes and logs are in <scratch>/rv11/work-a (probe1.py to probe5.py, probe1.log to probe5.log, suite.log). The probes subclass tests.test_lane_ha.DiscordTests and drive the real callbacks through the fake-interaction layer (FakeResponse, as_discord), the way the brief asks.

FIRST-ROUND FINDINGS IN MY LENS

B Major 1 (talents 3 -> 1): CLOSED.
- Ran: a draft made for Beta (talents 3) holding Endurance, Hardened and Alert. The Keeper set 1, then 0. On the Talents step I cleared Physical, then Mental, then Combat.
- Result: each removal was saved ("Talents saved: Hardened, Alert.", then "Talents saved: Alert."). The Review warning went at 1 held. At 0 the lists that held a talent stayed enabled and the last one could be cleared. With nothing held at 0, all four lists were disabled.
- Swapping (removing one and adding another in the same list) and adding were both refused: "⚠️ At most 1 talents may be chosen." Nothing was saved.

B Major 2 (history cut silently): CLOSED.
- Ran: the exact 14 skills at 85, then a direct join to Alpha at cap 80.
- The history reason has 175 characters: "**Ada** has skills over the cap on starting skills (80): Accounting 85, ... Drive Auto 85 and 6 more".
- With 60 Language specialisations of 24-character labels it has 190-192 characters, names 3 whole skills, and ends "and 57 more" (en, zh and both).

B Major 3 (request screen over 4096): CLOSED.
- Ran: 60 Language specialisations at 85, an 80-character campaign name, and the Keeper in "both" mode.
- The request screen, its Approve reply, the invite-approve reply, the direct-join reply and the request reply were all within Discord's limits in en, zh and both. Each named 8 skills, then "and 52 more" or "，另有 52 项".

B Major 4 (Finish refusal over 2000; Review hides errors): CLOSED.
- Ran: the exact 20 skills at 31 and a bilingual Review drawn at cap 0. First Finish click reached the unspent confirmation. The Keeper then set cap 30, and I confirmed Finish.
- The refusal fits in one message and reads "⚠️ Not finished yet:\n- Over 30, the cap on starting skills of campaign **Alpha**: Charm 31, ..., Brawl 31 and 12 more. Lower their points." followed by the Chinese line.
- The same holds with an 80-character campaign name. Review is within limits in all three modes, and its Finish button is disabled.

B Minor 1 (instructions say two talents): CLOSED.
- The creation reply now says "three special knacks", "one special knack", "no special knacks (this hero takes none)" or "two special knacks", in en and zh.
- The archetype preview says "Choose 3 talents.", "Choose 1 talent.", "This hero takes no talents." or "Choose 2 talents."; Cold Blooded adds "Must include: Hardened." except at 0.

B Minor 2 (Choices footer drops the campaign): CLOSED.
- The footer ends "Made for campaign Alpha · starting skills capped at 80" in en, zh and both, and follows a cap change to 55.
- Without a campaign the footer is unchanged.

B Minor 3 and A Note 9b (30 campaigns): CLOSED.
- Ran: drafts made for Night01, Night25 and Night30. Each select has 25 options with the draft's own campaign preselected; for Night25 and Night30 it replaces Night24.
- The screen says "6 more campaigns you may choose are not shown here (the list holds 24)." in all three modes. Saving another campaign from it worked.

B Minor 4 (Back after a ruleset switch): CLOSED.
- Ran: Campaign opened from Pulp options. In a second editor the draft was switched to 7e, then I picked a campaign on the first screen.
- Result: the out-of-date answer, nothing saved, and the Campaign screen redrawn. Back on the redrawn screen opens the sheet editor (EditorView), with no error.

B Minor 5 (allocate: two errors answer in English in Chinese mode): CLOSED.
- In zh the reply is "⚠️ 图书馆使用：职业点数只能分配给本职技能和信誉。\n图书馆使用 将为 81：超过 **Alpha** 团的起始技能上限 80。…". In both mode each error is shown in each language.

B Minor 6 and A Minor 4 (stored note names draft-only controls): CLOSED.
- The finished sheet's Keeper notes read "Made for campaign **Beta**, which plays Pulp Cthulhu and takes no investigator of another ruleset; this investigator plays another one." The zh and both versions match.

B Minor 7 (manual's sheet check shows Beta): CLOSED.
- The manual now names the investigator, and "/character view investigator:Cal" shows "Campaign **Alpha** ...".

B Note 1 (Campaign button with no campaign to choose): CLOSED.
- With no campaign, row 3 reads Make active, Rules, Archive, Finish unchecked, and Pulp options has no Campaign button.
- tests/test_creation_flow_ui.py no longer appears in lane-ha-whole.diff, so it is back to its a44feb6 form.

B Note 2 (campaign deleted while the form is open): CLOSED.
- Ran: foreign keys ON, the dependent rows deleted, then the campaign row; then the form was submitted.
- The reply says "Campaign **Alpha** is no longer open, so this investigator is made for no campaign." Ada is created with no campaign, and there is no name-clash error.

A Minor 3 (button placement): CLOSED. With a campaign, row 3 reads Make active, Rules (or Pulp options), Campaign, Archive, Finish unchecked. Without one it reads as at a44feb6.

A Note 9a (campaign typed by name): CLOSED. "alpha", "ALPHA " and "#1" were accepted. "Alpha (#1)" typed by hand was refused, which matches the brief's exact-name rule.

LENS 3: TAKING TALENTS AWAY (Z1)
- Number 1 and number 0, with 3 held: removal works one list at a time. Swapping and adding are refused while more are held than the number in force. Once at the number, swapping within one list is accepted.
- No sequence let the player end with more talents than they held. The "Roll randomly" button stays at "(0 left)" and disabled while they are over.
- Cold Blooded (requires Hardened), 3 lowered to 1:
  - Clearing Hardened gave the error "This archetype requires the Hardened talent."
  - Re-adding it while one other talent was held was refused.
  - Clearing to 0 and then picking Hardened worked.
  - The player is not stuck, but it takes two steps (NOTE below).
- Review and Finish:
  - With 2 held at 1, 1 held at 0, or 3 held at 1, Finish is enabled.
  - The finished hero stores the number in force (1 or 0) and keeps its talents.
  - The Keeper notes carry "2 pulp talents chosen; the usual number is 1. Check with your Keeper."

LENS 4: BOUNDED LISTS (Z2)
Every place I found by searching that shows skills over a cap:
- ha_over_cap_review: Review and the Finish refusal. Bounded at 8.
- join_warnings: the join reply (campaign_cog.py:149), the invite-approve reply (campaign_cog.py:255), render_request (keeper_views.py:207) and the Approve reply (keeper_views.py:237). Bounded at 8.
- The join history reason (service.py:391). Fitted to 200 characters.
- ha_over_cap at entry (rules.py:392, 516, 627). This names one skill per message: /character allocate and convert handle one skill, and the forms hold at most 5 skills.

Results:
- 60 skills: within all limits in en, zh and both, no cut word, "and 52 more" / "，另有 52 项"; the history says "and 57 more".
- 9 skills: 8 named, then "and 1 more" / "另有 1 项".
- 8 skills: all 8 named, with no "more".
- Review and Finish: 20, 9 and 8 skills, with campaign name "Alpha" and with an 80-character name, give the same results.
- I could not put 60 skills over the cap on Review: points are capped by the budgets. The bound there comes from the code (8 named, then a count); I did not drive it with 60.

LENS 5: THE CAMPAIGN CONTROL (Z5)
Where the button shows (editor; Pulp options):
- No campaign anywhere: no button on either, in a server or in a DM.
- One campaign in the server: shown on both. In a DM without an invite, or in another server: not shown.
- A draft made for a campaign, viewed in a DM without an invite: shown. Its screen says "**Alpha** is not among the campaigns you may choose here; ..." and "There is no campaign you can choose here."
- A draft made for a campaign that was then archived, with nothing else to choose: not shown. The sheet has no "Made for" field and the footer has no campaign line. With another campaign open: shown, with "Now: no campaign".
- In a DM after an invite: shown.

Back, out-of-date screens and saving:
- Back from the editor origin goes to the editor. Back from the options origin goes to Pulp options. Back after a ruleset switch elsewhere goes to the editor.
- A biography change elsewhere gives the out-of-date answer, nothing saved. Picking on the redrawn screen saved: "Saved: made for campaign **Alpha** (starting skills capped at 80)."
- If the draft was finished elsewhere, picking gives the out-of-date answer and the finished editor, with no Campaign button.

LENS 6: TWO WHOLE DRAFTS
- With a campaign:
  - 7e for Alpha (cap 80) and Pulp for Beta (cap 80, 3 talents), from /character create through Finish, then a join request and the Keeper's invite-approve.
  - Every step was read in en, zh and both: editor, archetype, talents, occupation, choices, allocation, archetype points, review, Pulp options and the sheet.
  - No internal key containing "__", no unrendered "{placeholder}", no Chinese in English mode, and every screen within Discord's limits.
  - The Pulp hero finished with 3 stored talents and no notes, and joined Beta with no talent note.
- No campaign, 7e and Pulp: no line on any screen mentions a campaign or a cap. The footers are footer_saves / footer_choices alone. The Pulp reply says "two special knacks", which is the a44feb6 text with the default number.
- One line is wrong, in bilingual mode only: MINOR 1 below.

LENS 7: THE MANUAL
I followed "Making a character for a campaign" in order. Every step behaved as written except the two in MINOR 2 and MINOR 3 below.

LENS 8: THE WHOLE SUITE ON src
1054 passed, 9530 subtests passed, 103 warnings, 95.75 s (within the 150 s budget), exit 0. Log: work-a/suite.log.

NEW FINDINGS

BLOCKER: none.
MAJOR: none.

MINOR 1. In bilingual mode, the campaign line puts both languages' cap text inside each language's line.
- Where: apps/discord_bot/campaign_choice_views.py:39 (header_line), and the same pattern at :49, :91, :147 and apps/discord_bot/views.py:96. Each passes skill_cap_text(cap, lang) (cocbot/ui/keeper_text.py:34), already rendered in both languages, into a message that is then rendered in both languages again.
- Sequence: set the player's language to both. Open any creation step, or the Campaign screen, of a draft made for Alpha.
- What the player sees in the footer:
  "Made for campaign Alpha · starting skills capped at 80 / 起始技能上限 80
  为 Alpha 团创建 · starting skills capped at 80 / 起始技能上限 80"
  The Campaign screen shows "**Now:** Night01 · starting skills capped at 80 / 起始技能上限 80 | **当前：**Night01 · starting skills capped at 80 / 起始技能上限 80".
- Class: a parameter already rendered in both languages is placed inside a template that is then rendered per language. The rule it breaks: each language's line is in that language.
- This comes from lane Ha, not the fix round. It is cosmetic and does not stop play.

MINOR 2. The manual, "The cap" step 5 (docs/MANUAL_TESTING.md:381-382), states the wrong count and an unreachable Finish refusal.
- The count: after step 4 Listen is 80, which is over 30. If nine other skills are raised, Review names 8 and says "and 2 more", not "and 1 more".
  - My run raised 7 other skills (the occupation budget ran out) and got: "❌ Over 30, the cap on starting skills of campaign **Alpha**: Charm 45, History 35, Intimidate 45, Fast Talk 35, Listen 80, Spot Hidden 55, Stealth 50, Swim 50. Lower their points." Listen is counted.
- The Finish refusal: on a Review drawn after the cap change, Finish is disabled.
  - The refusal "fits one message" appeared only by clicking Finish on a Review drawn before K set cap 30. It was 200 characters.
  - The step does not tell the tester to do that.

MINOR 3. The manual, "Joining with skills over the cap" step 1 (docs/MANUAL_TESTING.md:412), cannot happen as written when the section is followed in order.
- A was invited to Alpha in "Which campaign" step 6 (:367) and never joined. So "/campaign join investigator:Ian Alpha without an invite" joins at once:
  "✅ **Ian** joined **Alpha**. ... • **Ian** has skills over this campaign's cap on starting skills (30): Accounting 85, ... Drive Auto 85 and 1 more. ..."
- Pending requests: none. There is no request for K to open in /keeper panel.
- The cap is still 30 from "The cap" step 5, which the manual never resets.

NOTE 1. At number 1 several lines use the plural.
- "This hero takes **1** talents at creation" (i18n.py:1641), "At most 1 talents may be chosen." (i18n.py:631), "1 pulp talents chosen; the usual number is 0" (i18n.py:636), and "Chosen: **2 of 1**".
- Z4 fixed the singular only in the creation reply and the preview.

NOTE 2. Cold Blooded lowered to 1 while holding a non-required talent:
- Picking Hardened answers "⚠️ At most 1 talents may be chosen." The player has to clear the other talent first.
- The player is not stuck, but the message does not say so.

NOTE 3. At number 0 the Talents step still opens with "Choose **0**: pick from the four lists below ..." while all four lists are disabled. This is wording only.

WHAT I DID NOT COVER
- 60 skills over the cap on the Review error: I could not reach it, for the budget reason given under lens 4. The bound there comes from the code (8 named, then a count); I did not drive it with 60.
- The first-round findings outside my lens (Review A Major 1 test gaps and the rest of its rules and storage points).
- The no-campaign comparison with a44feb6 is by the diff's strings and by the absence of campaign or cap text, not by running a44feb6.
- Real Discord rendering (only the fake layer).

DENIALS: none.

Deviation to report: my first runs (the whole suite and probe1 to probe3) did not set PYTHONDONTWRITEBYTECODE, so Python wrote __pycache__ folders (116 .pyc files) under rv11/src, starting at 09:22. No source, test or doc file under src or papers was changed. Later runs set PYTHONDONTWRITEBYTECODE=1. I left the caches in place; the dispatcher may remove them.

Long-running jobs: the whole suite, about 96 s, in one call. Nothing is running now.
