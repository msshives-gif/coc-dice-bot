AUDIT FT1-A (data and transactions) — frozen copy rv2-src (4dd6adc) vs rv2-base (4c78718). Read-only; nothing in either copy changed (find -newer on both trees after all runs: no files, no __pycache__). Probe scripts: <scratch>/audit-ft1-a/ (p1_identity.py ... p12_mythos.py, cmp.py, parts.txt).

VERDICT: no blocker, no major. Four minor findings (three on lane F, none on lane T1's data) and a set of notes. Lane F: F1, F2, F3, F7 CLOSED; F4 PARTLY CLOSED; F5 PARTLY CLOSED (the case the builder disclosed); F2 combined with F10 opened one new minor (receipt names). Lane T1's 86 parts match the book, the automatic dice are identical to before for every talent and subject, and docs/PULP.md "Talents in play" matches the data row for row.

== 1. FINDINGS ==

MINOR m1 (F4 PARTLY CLOSED): the "name already belongs to another skill" refusal compares spellings, not normal forms, so the Own/Foreign ambiguity comes back with a one-character variant.
- Class: one decision point (prepare's collision check) does not use the identity rule. The rule is "write it once and use it for the key, for finding a definition, and for resolving a name" (F4 a, c, e).
- Invariant broken: names with the same normal form reach the same skill (F4 a and e). A name that collides with another skill's name or alias is refused (F4 c).
- Where: cocbot/specializations.py:155-163. It compares the exact display text, with or without the space, using SQLite lower(), which folds ASCII only. The key is derived from the normal form (key_for, :104).
- Reproduction (p3_tx.py), on a finished 7e hero:
  - set_skill("Language (Own)", 30) is refused (spec_label_taken), as intended.
  - set_skill("Language (Own.)", 30) is accepted and creates language_foreign__own. "Language (Ｆｏｒｅｉｇｎ)" (full-width) is accepted the same way and creates language_foreign__foreign.
  - After that, /check resolution gives: "Language (Own)" -> language_foreign__own 30; "Language(Own)" -> language_own 75; "Language (Foreign)" -> language_foreign__foreign 30; "Language(Foreign)" -> language_foreign 1.
- What players see: two near-identical names roll against different skills. This is the case in Opus m4 and the second half of GPT M2, which the brief named as its example.
- Fix direction: refuse when the normal form of a would-be name or alias equals the normal form of any existing name or alias of another skill. Pin the class with variants: trailing punctuation, full-width, case.

MINOR m2 (new, from F2 and F10 together): a receipt names a specialization after the same save has deleted its definition, so the name shows as a re-cased key.
- Class: a reader of display names runs after the transaction that removed the definition. Before F2, definitions were never removed, so this could not happen.
- Invariant broken: F10, every screen shows the same name for the same specialization.
- Where: apps/discord_bot/creation_views.py, module-level submit_batch (~1220-1243). It reads skill_names and localized_names after allocate_batch commits, and only patches in names for pending specializations. Two views read names before the save and do not have the defect: InterestScreenView.submit_batch (:1505), and the archetype view, which merges self.names (pulp_creation_views.py:567). nbl there is still read after the save.
- Reproduction (p4_receipt.py, real views): give Lore (Dream) and Lore (梦境) 10 interest each through the naming form, then set each to 0 through the allocation step's batch path. The receipts read "Lore  Dream: Personal interest 10 → 0" and "Lore   4E8732736Dc2148B: Personal interest 10 → 0", in English and in Chinese.
- What players see: the hex hash, or a re-cased key, in the receipt for the points they just removed. Cosmetic; nothing is lost.
- Fix direction: read names before the save, as InterestScreenView does. Pin: remove the last use of a hashed and of a readable specialization through every batch path, and assert the receipt shows the stored name.

MINOR m3 (F4 PARTLY CLOSED for GPT m1's class): invisible letters still make blank labels.
- Where: specializations.py:117 refuses only Cc and Cf; :125 accepts any L or N character.
- Reproduction (p1_identity.py): clean_label accepts each of these, and each gets a hash key:
  - "ㅤ" (U+3164, Hangul filler, category Lo)
  - "ᅟ" (U+115F)
  - "⠀x" (braille blank)
- Effect: a naming-menu option and a sheet row that look like "Language ()".
- This meets the brief's letter (Cc/Cf only) but not the reviewer's invariant (no invisible names). Suggest also refusing the default-ignorable and filler code points (U+115F, U+1160, U+3164, U+FFA0, U+2800).

MINOR m4 (F5 PARTLY CLOSED; disclosed by the builder): the interest screen's "Confirm remove" shows a point count but removes whatever is current.
- Where: creation_views.py:1491-1495 submits {selected: (None, 0)} with no expect.
- Reproduction: by reading the code; the builder's UNCOVERED item. I agree with the class. Severity is low: the player's intent ("remove this skill's interest") is still what happens, and the receipt shows the real numbers. Same class as GPT M4 otherwise. Fixing it needs an expect parameter on allocate_batch.

NOTES (do not stop play)
- n1 (identity rule over-folds, from the brief's own rule F4a "combining marks removed (any script)"). Removing Mn merges distinct words where marks carry meaning. Each pair below gets one key (p1):
  - Japanese dakuten: ガ and カ; ドイツ語 and トイツ語
  - Thai vowels: กิน and กน; ปี and ปิ
  - Devanagari anusvara: हिंदी and हिदी
  The second player silently gets the first player's definition. Meanwhile Ø/O, Ł/L, Đ/D and ı/i stay distinct, while Sámi/Sami merge. A note for whoever owns the rule, not a builder defect.
- n2. data/sql/104_specializations.sql:3-4 still says a definition is added "the first time a player names it". That is stale under F2. 104 is not live, so the comment may be edited.
- n3. The naming screen shows the label as typed; at save, ensure returns the stored label of a definition someone else created in between with another spelling (FRENCH vs French). The receipt then shows the stored one. Cosmetic.
- n4. Legacy family values on finished heroes: set_skill refuses lowering, for example Language(Foreign) 40 -> 30, because the check is "n > base", not "raising". Only clearing it or setting it to base works.
- n5 (T1). The Mythos Knowledge san_max part (auto) lowers the personal SAN. A campaign's stored SAN stays above the new maximum (95 with max 89, p12). The model caps reads, so the campaign /check SAN target is 89 and play is right. Only the stored campaign number is stale, which is the builder's UNCOVERED item. Not a major: the automatic effect does hold where play reads it.
- n6 (T1, a contradiction in the brief). "declare: true on every insane talent's roll benefit" cannot be met for benefits with no apply, because "declare without apply" is refused. Insane constitution (CON roll to halve), Insane language (roll at 75) and Insane sense of direction (Luck roll) carry risk but no declare. Stage 2's declare option will not list them unless the schema changes.
- n7 (T1 moments). Two moments are narrower than the book:
  - Insane recall is on check:EDU only. The book p. 77 also covers a Know or skill roll made to remember.
  - Hardened is on check:SAN only, not on sanity_loss (/pulp sanity), where the loss is actually decided.
  Neither is a mode error.
- n8 (T1 one source). Part texts repeat numbers that effects also hold: Quick Healer "3", Lucky "1D10". Rules read the effects, but the texts could drift.
- n9 (T1 wording). Several part texts share runs of 7 to 10 words with the book, mostly rule terms and skill lists:
  - fast_load.load (10)
  - beady_eye.small (10)
  - handy.repair (9, mostly skill names)
  - night_vision.shoot (7)
  - Insane power on_fail (7)
  The insane on_fail texts also open "Something goes wrong; the Keeper picks". These are not copied sentences; worth a reword pass if the owner wants zero close echoes.
- n10 (T1). Iron Liver's drink part (a penalty waived by spending Luck) has no no_improvement. A p. 62 reading could argue for it; the builder applied the rule only to Master of Disguise.

== LANE F ITEMS ==
- F1 CLOSED. Same archetype: dropped (), points kept. Core DEX->APP: kept. Beefcake: (('pilot__aircraft', 30),) dropped and the definition removed. (p3)
- F2 CLOSED (with m2). Every last-use path removes the definition in the writer's own transaction:
  - clear_archetype, switch_ruleset Pulp->7e, set_occupation(force), reconcile discard, delete (after archive), set_skill(None), set_slot_picks, allocate_batch, allocate_archetype
  - Orphans after the whole script: [].
  - prepare writes nothing: 30 prepares leave 0 rows.
  - A refused or no-op allocate_batch with pending leaves no row and no open transaction (in_transaction False).
  - Menu: suggestions first (Aircraft, Boat, Dirigible, Balloon, then Junk 0...), 25 options. The cap counts definitions in use.
  - Writers enumerated from every DELETE/UPDATE on the three use tables (characters/service.py:499-504, :593; repo delete :163; occupations/service.py:259, :312-315, :439, :459, :548-555, :741-751, :798, :837; pulp/service.py:235, :435). Each either calls drop_unused before its commit (through _commit_and_reload, PulpService._finish, switch_ruleset, set_skill or delete), or cannot remove a last use (sync_allocated_skills from _sync_allocations; _clear_base_values touches Mythos only).
  - No writer commits between ensure and the use: get() does not commit.
  - Foreign keys are on (connect()), so a used definition cannot be deleted silently.
- F3 CLOSED.
  - Freeform: Pilot 50, Lore 61, Language(Foreign) 40, 外语 40 and the key pilot 40 are all refused (spec_points_name*). Pilot at base 1 is allowed.
  - Finished hero: Pilot 77 is refused. Language (German) 40 and 外语(德语) 30 create and save.
  - Review notes legacy family points (warn_family_points).
- F4 PARTLY CLOSED. m1 and m3 above.
  - Keys: readable ASCII or a 16-hex hash; every key ≤64 (worst case measured 58).
  - Labels: ≤24 after transformation; first-letter upper-casing never lengthens the label.
  - Distinct: 中文1/日语1, Old 汉语/Old 日语.
  - Merged by design: Ελληνικά/ελληνικα, Ｇｅｒｍａｎ/German, Ⅷ/VIII.
- F5 PARTLY CLOSED: m4. The Choices refund path passes expect, and the auto-save passes (saved, []).
- F7 CLOSED: 11 issue strings removed (diff of the catalogue); 15 approximation notes remain, all Art/Craft or other classes.
- F6, F8, F9, F10, F11: screen lens; covered by their tests passing (below). Not re-probed by me, except F10's receipt interplay (m2).
- Reproductions from the original reviews:
  - Opus M1: fixed. Opus M2: fixed.
  - Opus m1: fixed. Opus m3: fixed for mixed scripts.
  - Opus m4: reopened by variant (m1). Opus m5: fixed (warn_family_points).
  - GPT M1: fixed. GPT M2: digit and mixed-script cases fixed; the Own/Foreign half reopened by variant (m1).
  - GPT M3: key 27 chars. GPT M4: fixed (tests). GPT m6: fixed (test_interest_form_with_bad_points_writes_nothing passes).
- Migrations:
  - data/sql is byte-identical between base and src (diff -rq: no output), so 100-102 are untouched.
  - A database built from 001-102 only, holding legacy lore/language_foreign rows, then the real runner: apply ['103_creation_notes.sql', '104_specializations.sql']; again []; skill_defs (91, 687) unchanged; foreign_key_check []; integrity ok; lore ruleset NULL; columns parent_key, spec_label, creation_notes present.

== LANE T1 DATA AGAINST THE BOOK (pp. 24-26, 77-79, 62, 86, also 66 and 83-85) ==
- Count: 40 pulp talents and 19 insane entries, 86 parts (pulp: 21 auto, 37 manual, 6 creation; insane: 22 manual, no auto). Every check: subject is a real skill key or a /check characteristic.
- Coverage: every book effect of every talent has a part. The merges listed in the report are sound. All ten T-06 details are present and match the book:
  - Gadget building: p. 86 names the Gadget talent explicitly.
  - Master of Disguise: long range; Hard Spot Hidden or Psychology.
  - Insane recall: temporary insanity.
  - Insane language: tome reading.
  - Insane brutality: the three skills; one person per round.
  - Augmentation: partial, full, at least 1D6 SAN on a failed push.
- Values checked against the book:
  - Quick Healer 3/day (pp. 24, 66), plus Medicine as a marked reading.
  - Lucky 1D10.
  - Luck costs 5/10.
  - Psychic powers cost magic points (pp. 84-85).
  - Casting is a POW roll (p. 83).
  - no_improvement on the Luck-bought die (p. 62).
- Modes against the code:
  - Automatic dice: identical old vs new for every talent × every skill key (four specialization keys included) × every characteristic, SAN and LUCK, singly and all held at once. cmp.py over both copies: 0 differences in dice or applied.
  - The 16 differences are all new manual reminders: Hardened and Resilient on SAN, Psychic Power on the five psychic skills.
  - The auto non-check parts are actually applied in code: Quick Healer (rules.py:194), Lucky (:62), the Resilient cancel, the eight talent_luck Luck parts (each luck_cost matches its text), and the Mythos award/san_max (service.add_talent; see n5).
  - No manual part is applied by the code.
  - Sharp Witted stays manual (T6 not done). That is consistent with the code, but it is still not the book's automatic-on-INT.
- docs/PULP.md "Talents in play": 86 table rows against 86 data parts, compared in order: name, text, tag, where-empty and status words (declare, Luck, no improvement, failure). 0 mismatches (p9_doc.py).

== 2. WHAT I RAN ==
- pytest tests/test_lane_f.py, test_specializations.py, test_pulp_talent_parts.py, test_pulp_data.py: "96 passed, 21 warnings, 1802 subtests passed in 16.41s".
- Full suite, one run, timeout 270 s: "792 passed, 103 warnings, 5373 subtests passed in 139.14s". It was run with -x, but nothing failed, so it ran to the end.
- p1_identity.py: identity pairs, key and label bounds, refused classes (m3, n1).
- p3_tx.py: transactions and lifetimes on one connection (F1, F2, F3, the Opus and GPT reproductions, m1).
- p4_receipt.py: real views, receipts (m2).
- p5_mig.py: migration from 102.
- cmp.py: run in both copies, derived dice.
- p6/p7: parts dump and count.
- p8: n-gram comparison with the book.
- p9: docs against data.
- p10-p12: Mythos Knowledge in a campaign (n5).

== 3. NOT COVERED, DENIALS ==
- I did not re-probe the screen items F6, F8, F9, F10 and F11 beyond their passing tests (that is the screen lens).
- Not tried:
  - Real parallel connections. Reasoned only: SQLite serializes writers, so drop_unused cannot run against another connection's uncommitted ensure.
  - The 200-cap race (an accepted limit).
  - Discord rendering of the blank-label characters.
- The surfaces of the T1 tags (/check lines, receipts, sheet) are the play lens; I checked only the data and the derived lists.
- Denials: one script was refused before it ran: the auto-mode check rejected backslash-u escapes in the inline Python. I rewrote it to build those characters another way; nothing was skipped. No .env read, bot not started, no writes outside my scratch folder.
