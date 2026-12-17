REPORT LANE HA3

Worktree <repo> (branch lane-r, base 2b65852). Nothing is committed. Scratch, probes and mutation copy are in <scratch>/ha3-pins (probe_repro.py, walk_manual.py, probe_rev.py, src/).

Y1 (one rendered text placed inside a per-language message)
- Reproduced with probe_repro.py in "both" mode on a draft for Alpha. The footer, the Campaign screen's "Now" line, the sheet's Made-for field and the created message each held the English cap text twice and the Chinese cap text twice.
- Population: I searched lane Ha's whole diff (a44feb6..2b65852) for catalogue calls that take a rendered parameter. Seven sites:
  - the five the review named: campaign_choice_views.py header_line, created_campaign_line, render_campaign_choice "Now", choose "saved"; views.py made_for_field;
  - two more: the ruleset names in ha_campaign_ruleset_differs, and the select option description in ha_campaign_option_desc (cap and ruleset).
  - Service-side Msgs already pass dicts or Msgs, so they were fine.
- Repair: the cap and the ruleset name are now passed as Msg:
  - keeper_text.skill_cap_msg (skill_cap_text now renders it);
  - campaign_choice_views._rules_msg replaces _rules_name.
- Pin: test_ha3_y1_a_bilingual_line_holds_each_languages_cap_text_once. Footer, Now line, sheet field and created message each hold "starting skills capped at 80" once and "起始技能上限 80" once; the ruleset-differs line names each language's Pulp name once.
- Planted mistakes:
  - header_line rendering the cap in the reader's language again: 1 failure (subtest footer).
  - the same in made_for_field: 1 failure (subtest sheet).

Y2 (typed campaign value that isdigit accepts and int refuses)
- Reproduced: /character create with "²" (chr 0xB2) raised ValueError.
- Repair: creation.plan_creation tests the id with str.isdecimal(). The order is unchanged: "none", then id (leading # stripped), then exact name.
- Pin: test_ha3_y2_a_digit_int_refuses_is_refused_as_not_choosable. No form, "That campaign cannot be chosen here.", no hero.
- Planted isdigit: 1 failure.
- Note: a campaign actually named "²" is now chosen by name, as the stated order says. The pin covers the case where no campaign has that name.

Y3 (service create with a campaign id matching no row, or archived)
- Reproduced:
  - create(ALICE, "Ghost", creation_campaign_id=9999) raised Conflict "already have an investigator named 'Ghost'";
  - an archived id was stored as is.
- Repair:
  - InvestigatorService.create stores the id only when cocbot.campaigns.creation.campaign_for_creation finds it open; otherwise it stores none.
  - BioModal.apply no longer checks the campaign itself. It reads campaign_gone from the result (a campaign was asked for and none was stored), so there is one rule.
- Pin: Ha3ServiceTests.test_y3_a_campaign_with_no_row_or_archived_means_no_campaign. The unknown id and the archived id both give no campaign; an open one is kept.
- Planted "store any id": 3 failures (the new pin plus both test_z6 subtests).

Y4 (talent wording)
- Reproduced at number 1:
  - "This hero takes **1** talents ...";
  - "At most 1 talents may be chosen." when adding while holding 3.
- Reproduced at number 0: "Choose **0**: pick from the four lists ..." while holding 1, and the warning "1 pulp talents chosen".
- Repair, with new catalogue entries:
  - ha_tal_setting_campaign_1, ha_talent_too_many_1 and ha_warn_talents_over_1 (singular English; the Chinese is the same as the plural entry);
  - ha_tal_intro_0;
  - ha_talent_take_away_first.
- Where each is chosen:
  - pulp_creation_views.talents_step: the intro at 0 and the setting line at 1;
  - pulp/rules.talent_problems: the warning when one talent is held;
  - pulp/service.set_creation_talents: the refusal when the hero holds more creation talents than the number and the set adds one ("Nothing was saved: this hero holds more talents than its number now (N), so none can be added. Take talents away first."); otherwise talent_too_many, or its singular at 1.
- Pins:
  - test_ha3_y4_one_talent_reads_in_the_singular;
  - test_ha3_y4_at_number_0_the_talents_step_asks_for_no_choice (en, zh);
  - test_ha3_y4_adding_while_over_the_number_says_to_take_talents_away (en, zh).
- Planted mistakes:
  - plural refusal at 1: 2 failures;
  - no take-away refusal: 4 failures;
  - old intro at 0: 2 failures (en, zh);
  - plural warning at 1: 1 failure.
- A judgement to check: the take-away refusal is a second wording choice at the refusal point. The brief asked for it, so I treated it as in scope. It changes no decision about what is accepted.

Y5 (tests; every expected value written by hand)
- The eight names:
  - test_z2_review_and_the_finish_refusal_are_bounded now expects exactly [charm, history, intimidate, fast_talk, listen, persuade, psychology, brawl] at 31 with 12 more. These are Government Officials' skills in data order (Language (Own) has no points), then the first of the others. The English Review must contain that exact list, each name once.
  - test_z2_a_long_join_note_fits_every_place_it_goes now expects "Language (L×22 01) 85" ... "08) 85 and 52 more", each label twice (the English line and the Chinese line).
  - Planted B3 (first skill repeated) in Review: 1 failure. Planted the same in the join note: 1 failure.
- B2 (3 -> 2 -> 1 -> 0 in one list at number 0):
  - new test_ha3_y5_at_number_0_three_talents_in_one_list_come_down_one_by_one. Alert, Heavy Hitter and Nimble are in Combat; the list's max_values must be 3, 2, 1, each save must store what is left, and the list is closed at 0.
  - Planted B2 (held talents ignored in max_values): 2 subtest failures (held=3, held=2).
- B8 (invited player in a direct message):
  - new test_ha3_y5_an_invited_player_in_a_direct_message_sees_the_campaign_button. Before the invite there is no Campaign button. After it, the editor row reads Make active, Rules, Campaign, Archive, Finish unchecked, and Pulp options has the button.
  - Planted B8: 1 failure.
- Note 2 (expectations computed by the code under test):
  - The archived-campaign check now expects (None, None, None) by hand.
  - The footer "Changes save immediately · resume any time from the sheet editor" and the field name "How" are written out.
  - The approve/invite history names "Hero 1" and "Hero 3" by hand.
  - Each planted mistake was run against both the new file and HEAD's test_lane_ha.py:
    - a wrong footer_saves text: 1 new failure; HEAD's tests do not catch it;
    - NO_CAMPAIGN carrying a cap of 99: 1 new failure; HEAD's tests do not catch it;
    - a wrong name in the history line: both files catch it, so this one does not show the gap.

Y6 (docs)
- docs/PULP.md:
  - typed campaign values: their order and what follows from it;
  - the Campaign screen's list holds the draft's campaign only when the player may choose it there (both places);
  - when the help shows the cap instead of "Max 99" (Pulp always; 7e only below 99);
  - "Nearly everything" follows /language, and the 7e creation message begins with an English-only paragraph;
  - no-op saves: most move the revision (I checked an unchanged biography and re-selecting the active investigator: 2→3→4→5); a save that finds nothing to write does not (an unchanged points form, the same occupation, ruleset or campaign);
  - the rollback note now also covers rolls made under the old rules;
  - the Talents line now covers the take-away refusal and that the step asks for no choice at 0;
  - section 7 gains the bilingual multi-refusal cut (nothing saved) and the hard-length helper used only where a bare count fits.
- docs/CAMPAIGNS.md:
  - line 9 is now in the past tense and says campaign rules reach /check;
  - line 10 names the two role-free reads (roll rules for a campaign's channels; what creation reads);
  - line 59 says what sharing a server does show;
  - line 74 says Luck spending is a setting;
  - line 88 gives the typed-value order;
  - line 94 says the join note in the history is stored in English.
- docs/MANUAL_TESTING.md:
  - setup names a third channel C3;
  - "The cap" step 5:
    - eight named interest skills to 31 (78 points), so nine skills are over 30 with Listen 80;
    - Finish is pressed once at cap 0 and asks for a confirmation;
    - K sets the cap to 30, the confirmation is refused in one message ("Listen 80, … and 1 more"), and Review drawn again has Finish disabled;
    - K resets the cap to 80;
  - Talents step 4 quotes the take-away refusal;
  - "Joining" step 1 uses a new campaign Gamma in C3, so the join is a request (eight names and 1 more, approve, history line).
- I walked the corrected steps through the fake-interaction layer before writing them (walk_manual.py):
  - 5d: refusal of 211 characters;
  - 5e: Review error with Finish disabled;
  - J1: "Request sent" for Gamma, with 8 names and "and 1 more", via the channel and no campaign option;
  - J2 and J3: the same note on the request and on approval;
  - J4: the history line names 8 and "and 1 more".

Existing tests changed (all in tests/test_lane_ha.py)
- check_coming_down (used by both test_z1 tests): Y4 changes the wording these tests expected.
  - The warning check accepts either warning code, because one talent over 0 now has the singular code.
  - Adding while over the number expects the exact take-away refusal; at number 1 it expects "⚠️ At most 1 talent may be chosen."
- test_an_archived_or_gone_campaign_means_no_campaign; test_the_header_line_and_the_help_text_follow_the_keeper_live (an unused render import also removed); test_z7_the_join_note_is_kept_on_the_approve_and_invite_paths: expected values written by hand (Y5, Note 2).
- test_z2_review_and_the_finish_refusal_are_bounded and test_z2_a_long_join_note_fits_every_place_it_goes: the exact expected names (Y5, Minor 3).

Suite
- The whole suite from the worktree: 1062 passed, 9551 subtests passed, 103 warnings, 91.3 s (budget 150 s), exit 0. Before this lane it was 1054; this lane adds 8 tests.
- tests/test_lane_ha.py: 85 passed, 48 subtests passed.

Stopped on: nothing.
New small functions: skill_cap_msg and _rules_msg. They are how Y1's rule ("pass it as a message") is applied, not extra checks, and _rules_msg replaces _rules_name.

Noticed and left alone
- "talents_too_few" reads "0 of 1 pulp talents chosen." at number 1.
- Pulp options' own select (pc_talents_allowed_opt) reads "1 talents at creation".
- Both are older entries that lane Ha's screens do not state, so they are outside Y4's scope.
- CAMPAIGNS.md line 3 ("Luck spending ... not part of it") and §8 ("Luck spending" out of scope) are also stale. Review B did not list them and I did not edit them.
- With foreign keys on, a campaign deleted between create()'s check and its insert would still be reported as a name clash; the window is tiny.

Denials: none.
Long-running jobs: the whole suite, 91 s, run once and awaited. Nothing is running now.
Line endings: some files in the worktree are LF and git will normalise them; git diff shows only the real changes.
