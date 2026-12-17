AUDIT HA3-A

THE GATE: PASSED. Every item in my lens is closed when the closing reviews' own sequences are replayed. The suite is green. The closing reviews' working results still hold. The Ha3 diff has no BLOCKER or MAJOR. One MINOR is open: Y1's search missed one place of the same class. It is cosmetic and does not stop play.

Workspace: everything is in <scratch>/rv12/work-a. Probes are probe1.py (Y2/Y3), probe2.py (Y1), probe3.py (Y4); mutate.py and spec.json drove the planted mistakes in mut/. Nothing under src/ or papers/ was changed: diff -rq src mut is empty after every restore, and src holds 0 .pyc files. PYTHONDONTWRITEBYTECODE=1 was set for every run.

LENS

1. Y3 and Y2: CLOSED.
Service, InvestigatorService.create (probe1 Y3Service):
- Campaign id 9999 (no row): "Ghost" is created as a draft with creation_campaign_id None.
- An archived campaign: "Arch" is created with None.
- An open campaign: "Kept" is created with that campaign's id. A string id "2" also gives 2.
- Creating "Ghost" a second time is still refused correctly with Conflict "already have ... 'Ghost'". The name check is intact.
- Rows after the run: [('Ghost', None), ('Arch', None), ('Kept', 2), ('StrId', 2)].

Form (probe1 Y3Form). Foreign keys were ON (PRAGMA foreign_keys=1) and the campaign was closed between the command and the submit:
- Archived: the reply ends "Campaign **Alpha archived** is no longer open, so this investigator is made for no campaign." The draft has None.
- Deleted with a plain DELETE (it succeeded with FK on; the row is gone): the same "no longer open" line, and the draft has None.
- Neither raised an exception or gave a name-clash answer. So the form still tells the player the campaign closed: BioModal now derives campaign_gone from the service's result (views.py:271).
- tests/test_lane_r.py:133 still lists InvestigatorService.create under EXEMPT (A3: it makes the row). Ha3 added only a read before the insert. test_lane_r.py run whole: 81 passed, 495 subtests.

Typed values for /character create campaign:, through the real callback and form. Alpha is id 1; "Twin" and "twin" both exist:
- "²": refused with "That campaign cannot be chosen here..." No modal, no row, no exception.
- "none" and "NONE": no campaign.
- "1", "#1" and "##1": Alpha.
- "Alpha", "alpha" and " ALPHA ": Alpha.
- "Twin" and "twin": refused (ambiguous by case).
- Also refused: "1.0", "-1", "#", "99999999999999999999999" and "①".
- Arabic-Indic "١" and fullwidth "１" select Alpha. isdecimal accepts them and int() parses them, which matches the stated rule.

2. Y1: CLOSED for every place the closing review named, and for the ruleset names. One place of the same class was missed (MINOR 1).
I read probe2 output in en, zh and both. Setup: a 7e draft for a Pulp campaign at cap 55, and a draft for a campaign with no cap.
- Footer, both mode: "Made for campaign Alpha · starting skills capped at 55 / 为 Alpha 团创建 · 起始技能上限 55".
- Campaign screen "Now" line: "**Now:** Alpha · starting skills capped at 55 / **当前：**Alpha · 起始技能上限 55".
- Ruleset-differs line: one English line, then one Chinese line, each naming its rulesets in its own language.
- Option descriptions: "Pulp Cthulhu · starting skills capped at 55 / 低俗克苏鲁 · 起始技能上限 55".
- Saved answer: an English line, then a Chinese line.
- Sheet made-for field: each language once.
- Created message: its campaign line is clean.
- In en and zh nothing is mixed. A scan found no Python repr, no {placeholder} and no catalogue key in any text.
- /keeper rules and /campaign info: clean in en and zh. In both mode the whole rules summary appears inside both language blocks, so the cap text appears twice (once per block), and so do every other setting and "Ruleset: ... / 规则集: ...". This is the pre-existing shape of rules_summary inside camp_info_body. Lane Ha only appended the cap to that summary (keeper_text.py:31), and Ha3 did not touch it: NOTE 1.

3. Y4: CLOSED. What is accepted or refused is unchanged. probe3 ran service calls with Review, for numbers 0 to 3, starting from three talents held (endurance, hardened, alert).
- A pure removal is accepted at every number: keep 3, 2, 1 or 0.
- Adding while over the number is refused, now with ha_talent_take_away_first ("... Take talents away first."). This covers a fourth talent added at 0, 1 and 2, and a 3-for-3 swap that brings in a new talent at 0, 1 and 2.
- At number 3 the same 3-for-3 swap is accepted, and adding a fourth gets talent_too_many.
- A swap at the number is accepted at 1, 2 and 3.
- Adding at the number is refused: "At most 1 talent may be chosen." at 1, and talent_too_many at 2 and 3. With none held at 0, adding gets "At most 0 talents may be chosen.".
- Review's over-number warning is present exactly while more are held than the number, and goes at the number for 0, 1, 2 and 3. At 0 with one held it uses the singular code ha_warn_talents_over_1.
- Cold Blooded: Hardened is required at 1 and 2 (talent_required_missing without it, clear with it) and waived at 0.
- In the code the accept/refuse condition (pulp/service.py:335) is byte-identical. Ha3 only chose which message to raise, and in talent_problems it only chose the code.

4. Y5: CLOSED. Each planted mistake was run separately against tests/test_lane_ha.py. Baseline: 85 passed, 48 subtests.
Review B's three, all now caught:
- B2, the list maximum ignores held talents (max_values uses n only): 2 subtest failures, test_ha3_y5_at_number_0_three_talents_in_one_list_come_down_one_by_one held=3 and held=2.
- B3, Review repeats the first over-cap skill (over_cap_list([capped[0]]*len)): 1 failure, test_z2_review_and_the_finish_refusal_are_bounded.
- B8, Campaign hidden in a DM for an invited player (choosable only when guild_id is set): 1 failure, test_ha3_y5_an_invited_player_in_a_direct_message_sees_the_campaign_button.
My own mistakes in the Ha3 code:
- M1, create stores the id unchecked: caught, Ha3ServiceTests y3 and both test_z6 subtests.
- M2, the footer goes back to skill_cap_text: caught, y1 subtest where=footer.
- M3, isdecimal goes back to isdigit: caught, test_ha3_y2.
- M4, the take-away branch removed: caught, y4 take-away (en, zh) and both z1 tests.
- M6, campaign_gone always False: caught, test_z6 archived and gone.
- M7, the singular warning keyed on n instead of have: caught, test_ha3_y4_one_talent and z1.
- M8, the campaign talents setting always plural: caught, test_ha3_y4_one_talent.
- M9, the created line goes back to skill_cap_text: caught, y1 where=created.
- M11, the ruleset names passed pre-rendered: caught, test_ha3_y1.
- M12, the 0 intro never used: caught, y4 at-0 test (en, zh).
- M13, the take-away condition written as >=: caught, y4 singular and z1.
- M5, the option description goes back to skill_cap_text: SURVIVED (85 passed).
- M10, the saved answer goes back to skill_cap_text: SURVIVED (85 passed).
M5 and M10 are NOTE 2: the Y1 pin covers the footer, Now, sheet, created and differs lines, which is what the brief required, but not the option description or the saved answer.
Changed tests: every changed or added expectation in the diff is a hand-written string or value. Examples: the footer text, the eight named skills with "and 12 more", "Hero 1"/"Hero 3", the (None, None, None) creation rules, the refusal texts and max_values == held. I found no render() call or same-function comparison left in the changed lines.

5. Suite on src: 1062 passed, 9551 subtests passed, 103 warnings, 100.0 s (budget 150 s), exit 0. This is 1054 before plus 8 new. tests/test_lane_r.py whole: 81 passed, 495 subtests, 21.7 s, exit 0.

NEW FINDINGS
BLOCKER: none.
MAJOR: none.

MINOR 1. Y1's class is incomplete: the Pulp created message still passes a rendered string as a parameter of a per-language message.
- Where: apps/discord_bot/views.py:295 render("pc_created_pulp", lang, ..., knacks=knacks), with knacks from knacks_text(n, lang) at apps/discord_bot/pulp_creation_views.py:78-80. That function is lane Ha2 and returns render("ha_knacks_N", lang).
- Sequence: /language both, then /character create campaign:<a Pulp campaign>, then submit the form.
- Result: the English line reads "3) **Talents**, two special knacks / 两项特殊本领; ..." and the Chinese line reads "3) **天赋**，two special knacks / 两项特殊本领；...".
- Class: a parameter already rendered in the reader's language set is placed inside a template that is rendered per language. Invariant: each language's line is wholly in that language. Y1 asked for every such place lane Ha made; this one was missed.
- Same pattern, older than lane Ha (pc_ entries), so a NOTE: views.py:282 pc_created_rules with rules=rules_name(...) shows "Rules: **Pulp Cthulhu / 低俗克苏鲁**. / 规则：**Pulp Cthulhu / 低俗克苏鲁**。". Also pulp_creation_views.py:408, the pc_tal_ph placeholder with table=render(...).
- Neither stops play.

NOTE 1. The rules summary in both mode for /keeper rules (campaign_cog.py:373) and /campaign info (campaign_cog.py:120) nests a bilingual rules_summary inside a bilingual catalogue line. As a result every setting, the cap text among them, appears inside both language blocks. This predates lane Ha. Ha3 did not change it, and it is cosmetic.
NOTE 2. Test gap: Y1's pin does not cover the Campaign option description or the saved answer (M5 and M10 survive).

WHAT I DID NOT COVER
- Real Discord rendering: only the fake-interaction layer.
- The docs edits (Y6) were outside my lens. I did not walk docs/MANUAL_TESTING.md.
- I read only the lens screens in the three languages. I did not read every creation screen.
- Concurrency between the campaign check and the insert in create (same connection, one transaction): not tested.

DENIALS: none. One harness limit, not a denial: writing a whole source file through a single shell argument was refused as too long. I switched to a small Python mutate script that reads src and writes the mutated copy, which is plain and permitted. No mutated file was written in the failed attempt: diff -rq src mut was empty before and after.

Long-running jobs: the whole suite, about 100 s, in one call. Nothing is running now.
