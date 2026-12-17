LANE T1 REPORT (talent marking, stage 1). Worktree <talent-worktree> (branch lane-t at 4c78718), uncommitted.

1. BASELINE
- docs/audit/reports/audit-ai1-talents.md (main clone): 59 parts, F1-F9, mechanisms; relied on F2 (Luck receipts), F3 (insane dropped at rules.py check_modifiers), F4 (/check SAN silent, Resilient refusal), F5 (wound), F7 (talents:false), F8 (Mythos SAN), the hardcoded-effects note. All re-traced at 4c78718 before editing.
- docs/audit/reports/audit-ai2-gpt.md: the 134-row tables (Tables 3-6, 12), T-01..T-14, current strings. Used as the coverage census (mapping below).
- Book (pymupdf text): pp. 24-26 (talents), 77-79 (insane), 62 (Luck/improvement), 86 (Gadget / weird science). Every T-06 detail confirmed in the book.

2. BASELINE GAPS TRACED (not covered by either reviewer)
- Creation Talents screen: apps/discord_bot/pulp_creation_views.py:351 (pc_tal_line summaries), :378 (select descriptions). Creation, not play: left unchanged (no tags).
- Keeper Console Pulp field: cocbot/ui/pulp_text.py:559 keeper_pulp_field (called keeper_text.py:158). Names only, no effect shown: unchanged.
- Bilingual mode: pulp_text.data_lang (:63). Talent lines carry English data, so they render once in English with the English tag; non-data tagged lines (pp_san_self/keeper, pp_heal_keeper, Lucky, Resilient) render in both languages, each line with its own tag. Pinned by the walk test in all three modes.
- Campaign /pulp heal: heal_text (:423): applied=False gives the Keeper line, now manual-tagged; Quick Healer gets its own auto line. In the walk ("campaign heal").
- Sheet size: sheet_text.py:96 _lines_within(lines, 1000). Measured with marks: the 4 longest pulp talents plus the longest insane one = 661 chars (en), 646 (zh); all 59 held = 999 chars, 12 lines plus "... +47"; longest single line 190. Fits.

3. ITEMS
T1 DONE. Class: talent effects described in two places (data lists vs code constants, plus UI strings). Invariant: parts in data are the one source. Mechanism: cocbot/pulp/data.py Part (:65), PART_MODES/PART_MOMENTS/PART_APPLY/CHECK_PREFIX, Talent.parts and TableEntry.parts; Talent.bonus_die / reminder are now properties derived from parts (auto / manual check subjects); validate (:264, check_parts :298) refuses unknown mode, moment, apply, subject, unknown field, missing id/text, duplicate part id, manual with neither apply nor how, declare without apply, no parts (pulp and insane). bonus_die/reminder removed from talents.json; sanity_luck removed (read nowhere); healing_per_day and luck_recovery_bonus now read by rules.quick_healer_per_day (:75) and lucky_die_sides (:80); QUICK_HEALER_PER_DAY constant removed. 40 talents and 19 insane talents carry 86 parts. Files: data/pulp/talents.json, data/pulp/tables.json, cocbot/pulp/data.py, cocbot/pulp/rules.py. Tests: tests/test_pulp_talent_parts.py PartsDataTests (7 tests: control validates, old lists gone and derived, 8 planted refusals, effect values read from data, T-06 census, insane parts manual and declared, talent_luck moment only on fixed-cost talents).
   Coverage of the GPT rows (one part each unless named): Table 3: all 16 rows map; merges: Stout Constitution damage+effects -> halve (one payment, one moment); Quick Healer campaign HP row is not a talent part (it is the general heal Keeper line, now manual-tagged). Table 4: merges: Resilient charge+calculate -> cancel (one automatic computation); Quick Study 3 rows -> read (same halving); Lore choose+invest -> skill, Psychic Power choose+assign -> skill (both creation, one step); Photographic Memory "restrict to Know" (W) -> recorded as our reading (part text + PULP.md). Table 5: all 15 map (Fast Load's choice is a creation part "pick"). Table 6: merges: Scary, Shadow, Handy lower-or-die -> one part each with apply [easier, bonus_die] (one Keeper choice); Weird Science build+repair -> devices; Master of Disguise Disguise die+Acting die -> die (one roll, either skill), voice+long range -> voice, Hard detection+the two skills -> spot, improvement (W) -> die.no_improvement; Resourceful no-Luck-roll+find -> find. Table 12 (53 rows): each roll benefit and its failure rows -> one part with on_fail (speed's +1/+2 folded into the text; recall's SAN, bout and temporary insanity into on_fail; vision's darkness, hearing's faint sounds, stealth's plain sight, language's tome into text); understanding answer+consumed -> ask (how: remove it); brutality compulsion+stop+skills+one-per-round -> frenzy; augmentation compare+partial+full -> roll, per-use SAN+pushed 1D6 -> cost.
   T-06: all ten details are in the book and now in parts (Gadget p. 86; MoD long range and Hard Spot Hidden/Psychology p. 26; recall temporary insanity, language tome p. 77; brutality three skills and one person per round p. 78; augmentation partial / full / 1D6 pushed pp. 78-79).
   Readings kept: Photographic Memory automatic on EDU and Know (written in PULP.md as ours); Quick Healer + Medicine = 4 (part text, PULP.md).
T2 DONE except as noted under T6. Class: in-play talent lines without status. Invariant: no line showing a talent's effect in play lacks one of two tags. Mechanism: two catalogue strings pp_tag_auto "🤖 Auto"/"🤖 自动", pp_tag_manual "✋ Manual"/"✋ 手动" (plus plain pp_tag_creation "Creation"/"创建时"), passed as a per-language parameter to every line template; one line per part. Surfaces:
   a /check: pulp_text.talent_check_lines (:213) / check_talent_lines (:236), main.py:141 builds the lines after the roll; manual lines say "Not applied by the bot" plus what it gives, declare/Luck/no-improvement wording. /check SAN shows Hardened and Resilient (pointing to /pulp sanity). Luck re-render keeps the lines (roll_views untouched).
   b talent_luck: confirm = auto line "the bot takes the Luck: a − b = c" + "Then yours to apply:" + manual lines (talent_luck_lines :316); receipt = auto line + same manual lines; refusal names the bot's own command (service.py:647 pulp_talent_no_cost_use; Resilient -> /pulp sanity; Hardened keeps the plain refusal).
   c /pulp wound: wound_text (:412) gets the hero's talents (pulp_cog.py) and adds manual lines for wound parts.
   d sanity/heal/recover/Keeper table: Resilient lines auto, "bot does not change SAN" manual, Quick Healer own auto line, Keeper HP line manual, Lucky own auto line (Keeper table row formula now "... + 1D10" with a tagged Lucky line under it).
   e talent_add: TalentChange gains san_before/san_after/san_max (service.py); receipt tags the Mythos skill change and "current SAN 95 → 89", or "no change" lines.
   f /pulp talents (:491): heading per talent, then one line per part: tag (or Creation), text, how/effect, declare/Luck/no-improvement/if-fails, " · uses /command".
   g sheet: pc_sheet_tal_line / pc_sheet_insane show " 🤖", " ✋" or both after the name.
   Tests: TagInvariantTests.test_every_talent_every_moment_every_language walks every part of every pulp and insane talent at every moment, each surface variant (check on/off/capped/failed, confirm/receipt, campaign variants), en/zh/both: 1,434 subtests; plus planted-line control, list, sheet, refusal tests; TalentCommandTests t2a (Luck re-render, /check SAN), t2b, t2c, t2d, t2e through the real cogs.
T3 DONE. Class: held talents dropped at their moment. Invariant: insane parts show as manual lines at their check/wound moment, never a die. Mechanism: rules.check_parts (:357) reads pulp and insane parts; check_modifiers (:405) wraps it (insane keys now in reminders). Failure: pp_part_failed (bold, ⚠️, "If you invoked X and the failure stands: ...") after a failed roll (main.py passes failed=not roll.met), pp_part_on_fail otherwise. Wording stays true if Luck later turns the roll into a success (lines are not recomputed on re-render). Tests: t3 (fail, success control, other subject control; stored bonus 0), walk.
T4 DONE. Mechanism: main.py computes the bonus only with talents on, lines always; pp_check_die_off under the manual tag. Test: t4; walk "off" variant.
T5 DONE. pp_check_die_capped replaces "added automatically" + "adds no more" with one manual line. Test: t5; walk "capped" variant.
T6 NOT DONE: STOP AND REPORT. cocbot/characters/check_target.py:50 maps "idea" to INT; the CheckTarget it returns (:116, kind/key/label) is identical for INT and Idea (label "INT"), and CheckPlan carries nothing else. Telling them apart needs a second mechanism in check_target (recording the alias typed) or reading the raw text in main.py (building around). Left as it was: Sharp Witted's die is a manual part on check:INT, so the line shows on Idea too (GPT T-10 persists). Recorded in PULP.md "Talents in play" as the current status.
T7 DONE. docs/PULP.md: new "### Talents in play" (:164, end of section 1): tag rules, readings (Photographic Memory, Sharp Witted status, Quick Healer, Mythos Knowledge), and an 86-row table, each part in our words with tag, command and status (generated from the data). Section 7: Amnesia not enforced (Keeper asks for talents:false); psychic attack option (p. 86) not offered. docs/MANUAL_TESTING.md: section 5's Keen Vision line updated; new "Talents: the two tags" checklist.

4. FAIL-BEFORE / PASS-AFTER (scratch copies under <scratch>/lane_t1/)
- Old code (git archive 4c78718 in .../base) with the new test file: "ERROR tests/test_pulp_talent_parts.py - KeyError: 'pp_tag_auto'" (no tags exist).
- Planted violations in a copy of the new tree (.../planted), each run against its pinned test, then restored:
  T1 quick_healer_per_day hardcoded 3: 1 failed | restored 1 passed
  T1 validate stops refusing manual-without-apply-or-how: 1 failed | 1 passed
  T2 Resilient receipt line untagged: walk fails ("**Resilient**: 4 more points removed..." en/both) | 1 passed, 1434 subtests
  T2 old "💡 X may apply here" manual line: 1317 subtests failed | 1 passed, 1434 subtests
  T3 check_parts reading pulp talents only (old behaviour): 1 failed | 1 passed
  T3 failure never emphasised: 1 failed | 1 passed
  T4 talents:false hides lines (old): 1 failed | 1 passed
  T5 "added" + "no more" lines (old): 1 failed | 1 passed
  T2a LuckButtonView given no lines: 1 failed | 1 passed
  T2b receipt without the manual part: 1 failed | 1 passed
  T2b refusal without the command (old): 1 failed | 1 passed
  T2c wound ignoring talents (old): 1 failed | 1 passed
  T2d "bot does not change SAN" untagged: 1 failed | 1 passed
  T2e SAN line dropped (old silent lowering): 1 failed | 1 passed
  T2f list without tags: 1 failed | 1 passed
  T2g sheet without marks: 1 failed | 1 passed

5. EXISTING TESTS CHANGED (each because the brief changes the expected behaviour)
- test_pulp_data.py:175 sanity_luck True -> absent (T1 removes the unread effect).
- test_pulp_actions.py:86 insane_strength on STR (0,(),()) -> (0,(),("insane_strength",)) (T3).
- test_pulp_fix2.py:56 pp_heal_keeper rendered with its new tag param (T2d); :112 Keeper row "1D10 Lucky" -> "1D10" plus an assertion for the tagged Lucky line (T2d; the row's terms still add up, CX5 check unchanged); talent_spend size test and talents-list test: "summary appears once" -> each part text appears, and bilingual shows it no more often than English (summaries are no longer shown there, T2b/T2f); check_reminder_lines now walks pulp+insane talents, characteristics, SAN, LUCK and failed rolls with talent_check_lines; budget kept at 1500 (measured worst 1130, handgun).
- test_pulp_fix2_discord.py: bilingual talent list: summary-once -> heading once and every part text present (T2f).
- test_pulp_discord_creation.py:301 sheet line now carries the mark "**Keen Vision** 🤖:" (T2g).
- test_pulp_discord_play.py: die/reminder strings -> tagged lines (T2a); talents:False control "says nothing" -> the not-added manual line shows and no 🤖 (T4); cap test string; talent_luck prompt "Luck 50 − 10 = 40" -> "the bot takes the Luck: 50 − 10 = 40" (T2b).

6. FULL SUITE: 761 passed, 102 warnings, 5264 subtests passed in 149.85s (one run, under the 270000 ms timeout).

7. UNCOVERED
- Campaign SAN after Mythos Knowledge: the receipt reports the personal sheet's SAN (what the service lowers); a campaign's stored SAN is not lowered (GPT T-07 note); untested and unchanged.
- Failure emphasis is decided when the roll is made; after a Luck spend the line stays (worded conditionally). No test drives Luck after a failed insane roll.
- Real Discord rendering (emoji, bold inside embed descriptions, message sizes on a client).
- Hidden/private /check with talent lines (same code path, not separately driven).
- PULP.md table and the data can drift: no test ties them (I did not add one: not asked).
- The walk test finds talent lines by English name plus the three Chinese names i18n translates (快速愈合, 坚韧, 幸运儿); a line naming a talent by another translation would escape it.
- Book faithfulness of the 86 part texts is my reading; no second reader yet.

8. CHOICES WHERE THE BRIEF WAS SILENT
- Tag words: 🤖 Auto / ✋ Manual (zh 🤖 自动 / ✋ 手动); line form "{tag} · **Talent**: text". Talent lines render in data_lang (bilingual = English, tag included), like every existing data line.
- Moments: Hardened on check:SAN only; Resilient = auto "cancel" on sanity_loss + manual "use" on check:SAN; Linguist "tell" shown on language checks; Psychic Power magic-point part on the five psychic skills; Shadow's surprise attacks on Stealth only; Insane constitution on wound and check:CON with on_fail; Insane language on check:language_foreign; Insane sense of direction on check:LUCK; Arcane Insight cast stays on POW; augmentation parts have no moment (skill unknown).
- Iron Liver's benefit uses how (no single check subject), so no declare (declare needs apply). on_fail allowed on any manual part.
- Manual /check lines say "Not applied by the bot. Its effect: ..." from apply (no instruction to use bonus_penalty: stage 2).
- talent_luck refusal names only the commands of the talent's automatic parts.
- talent_add receipt shows "no change" auto lines when Mythos or SAN did not move, so the parts always show.
- Mythos Knowledge split into award (skill) and san_max (SAN) parts.
- Strings: new ones in one block (i18n.py:1367 "BEGIN lane T1"); modified in place in their blocks: pp_confirm_resilient_only, pp_confirm_resilient, pp_san_keeper, pp_san_self, pp_done_sanity_resilient, pp_confirm_talent, pp_done_talent, pp_heal_quick, pp_heal_keeper, pp_recover_lucky, pc_sheet_insane; removed (replaced): pp_check_bonus, pp_check_bonus_capped, pp_check_reminder, pp_recover_lucky_term, pp_talent_line, pp_talent_cost.
- Alert's part reworded away from the book's phrase ("Cannot be caught by surprise in a fight").
- Not touched: roll_views.py, migrations, the other builder's files (specializations.py, creation_views.py, characters_cog.py, characters/service.py, repo_skill_defs.py, data/occupations/, the /check autocomplete).

9. DENIALS AND LONG JOBS
- Denials: none.
- Long jobs: none detached. The full suite ran once in the foreground (149.85 s, timeout 270000 ms). No .env read; nothing committed; bot not started.

Files: data/pulp/talents.json, data/pulp/tables.json, cocbot/pulp/data.py, cocbot/pulp/rules.py, cocbot/pulp/service.py, cocbot/ui/pulp_text.py, cocbot/ui/sheet_text.py, cocbot/i18n.py, apps/discord_bot/main.py, apps/discord_bot/pulp_cog.py, docs/PULP.md, docs/MANUAL_TESTING.md, tests/test_pulp_talent_parts.py (new), and the six test files in section 5.
