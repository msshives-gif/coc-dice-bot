| Item | Verdict | Evidence at `d6057d1` |
|---|---|---|
| CX1 | NOT CLOSED | `apps/discord_bot/pulp_views.py:67-72,192-195` prevents a second charge, but leaves the next-round button visibly active after stopping its listener. |
| CX2 | CLOSED | `cocbot/pulp/service.py:735-739`, `cocbot/ui/pulp_text.py:328` calculate and report the actual capped gain. |
| CX3 | CLOSED | `cocbot/campaigns/service.py:419-426` requires both a Pulp campaign and a Pulp investigator before comparing talent counts. |
| CX4 | NOT CLOSED | `apps/discord_bot/pulp_creation_views.py:418-436`, `cocbot/ui/keeper_text.py:156` still duplicate bilingual talent data and truncate a talent list. |
| CX5 | CLOSED | `cocbot/ui/pulp_text.py:282-289` includes the flat term and the separate Lucky die on both recovery branches. |
| CX6 | CLOSED | `cocbot/pulp/service.py:305-321,343-375` rejects drafts and logs both changes across active participations. Announcement failure is covered under CX13. |
| CX7 | NOT CLOSED | `apps/discord_bot/pulp_views.py:153,172,220` captures visibility before confirmation, and `cocbot/campaigns/service.py:806-811` omits outcome details from Keeper history. |
| CX8 | CLOSED | `data/pulp/talents.json:148,460`, `data/pulp/tables.json:245,380` retain the mechanics and share no five-word sequence with the book. |
| CX9 | NOT CLOSED | `cocbot/pulp/rules.py:133-135` handles excess HP but raises for an achievable zero maximum. Recovery splitting works. |
| CX10 | NOT CLOSED | `cocbot/characters/check_target.py:119-122,139-143` filters the catalogue correctly but skips the Pulp Computer Use base without an investigator. |
| CX11 | CLOSED | `apps/discord_bot/campaign_cog.py:370-374` uses the required condition on both display and change paths. |
| CX12 | NOT CLOSED | `apps/discord_bot/pulp_creation_views.py:215-217,282-292`, `cocbot/characters/service.py:354-368` let an old Keep button settle a different core. |
| CX13 | NOT CLOSED | `apps/discord_bot/pulp_cog.py:274-279,298-305,326-332` posts committed talent changes without the private failure fallback. |
| CX14 | NOT CLOSED | `cocbot/pulp/rules.py:208-217` bounds the result count but still has an unbounded rejection loop. |
| CX15 | CLOSED | `apps/discord_bot/pulp_creation_views.py:336-338`, `cocbot/pulp/rules.py:240-246,265` use the same zero-aware requirement. |
| CX16 | CLOSED | `data/sql/100_pulp.sql:9-11,142-144` contains the freeze notice and correct two-part NULL constraint. |

## Findings

**Blocker**

1. **A confirmation can spend another hero's Luck.** `apps/discord_bot/pulp_views.py:142-168`, `cocbot/pulp/service.py:460-470,614-642`. The confirmation must authorize the displayed hero and arithmetic (`README.md:101-104`). Open `/pulp cheat_death` for Ada with 40 Luck outside a campaign, select Bea with 75 Luck, then confirm Ada's prompt. Bea loses all 75. A campaign fumble cost changed from 10 to 25 between preview and confirmation likewise charges 25 against a 10-point prompt. **High confidence.**
2. **Private results can be posted publicly.** `apps/discord_bot/pulp_views.py:105-116,153,172,206-220`. CX7 and `docs/PULP.md:62-65` require campaign visibility. Open a public Scratch or Keeper recovery prompt, switch the campaign to private, then confirm. The service reads the current campaign rules, while the sender still uses the old public setting. **High confidence.**
3. **A valid creation draft can exceed Discord's aggregate embed limit and fail to resume.** `apps/discord_bot/creation_views.py:1082-1106,1182-1193`, `cocbot/occupations/service.py:585-594`. Discord's 6,000-character invariant is also recorded in `tests/test_pulp_discord_creation.py:47-55`. I independently reconstructed a **6,249-character** bilingual Review embed.
   - Input: Ada, Adventurer DEX 90, INT and EDU 70, other characteristics and Luck filled, Keen Vision and Lucky. Before choosing an occupation, set the first 25 alphabetically sorted skill keys excluding Credit Rating and Cthulhu Mythos to 67.
   - Choose Pulp Author, Occult and Listen, spend 10 occupation points on Credit Rating and 10 interest points each on Electrical Repair, Mechanical Repair, Heavy Weapon, Operate Heavy Machinery, Sleight of Hand and Rifle/Shotgun.
   - The description reaches 4,096, fields total 1,970, title and footer 112, and field names 71. Outstanding manual values route `/character creation` straight back to that rejected Review screen, which contains the reconciliation controls. **High confidence from static measurement.**

**Major**

4. **Private Sanity outcomes are unavailable to the Keeper who must apply them.** `cocbot/campaigns/service.py:806-811`, `cocbot/i18n.py:640-642,879-887`, `cocbot/ui/keeper_text.py:90-125`. CX7 promises the outcome in campaign history. With 50 Luck and Resilient, loss 4 with two extra points and loss 5 without extras both produce the same visible history entry, Luck 50 → 40. The Keeper must apply respectively 0 and 2 SAN. The detailed event exists only in `pulp_events`. Talent spends similarly omit which talent was used. **High confidence.**
5. **A stale Keep button bypasses the core decision.** `apps/discord_bot/pulp_creation_views.py:215-217,282-292`, `cocbot/characters/service.py:354-368`. CX12 requires explicit acceptance of the pending characteristic. Open two creation panels with DEX 75 and APP 45 entered first. Choose Adventurer DEX in one, then Adventurer APP in the other. Press **Keep DEX 75** on the first. It clears APP's pending flag and permits validated finishing with APP 45 after the other requirements pass. **High confidence.**
6. **Failed talent announcements lose the receipt.** `apps/discord_bot/pulp_cog.py:90-96,274-279,298-305`, `apps/discord_bot/main.py:223-227`. CX13 and `docs/PULP.md:68-69` require private confirmation of the committed change. Have Discord reject the public initial response to a successful `/pulp talent_add` in a public campaign. The talent and history have committed, but only the generic error handler remains. Removal has the same problem. **High confidence.**
7. **Stopped controls remain clickable.** `apps/discord_bot/pulp_views.py:67-72,89-96,192-195`. CX1 and `docs/PULP.md:65-66` require a disabled prompt and an answered replay. Confirm conscious round 1, open round 2, then press the original next-round button again. Its message was never edited, but the listener was removed. The interaction goes unanswered. A refused confirmation also leaves live-looking controls. **High confidence**, corroborated by installed discord.py 2.7.1 `ui/view.py:622-626,650-665,970-986`.
8. **Computer Use rolls against the wrong base without a sheet.** `cocbot/characters/check_target.py:119-143`, `data/sql/003_seed_skill_bases.sql:22`, `cocbot/rulesets.py:21-22`. CX10, `docs/PULP.md:35,55-58` and book p. 35 specify Pulp base 00. A Keeper with no selected investigator uses `/check computer use` in a Pulp channel. A natural 04 succeeds against 05 instead of failing against 00. The Pulp default outside campaigns has the same problem. **High confidence.**
9. **Standard campaigns can still roll Pulp tables.** `apps/discord_bot/pulp_cog.py:238-257,307-316,345-347`. `docs/PULP.md:133-136` promises polite refusal for standard 7e. A standard participant in a plain public 7e campaign can roll the insane-talent table publicly, obtain random Pulp talents and browse Pulp talent autocomplete. The refusal test at `tests/test_pulp_discord_play.py:485-498` omits these paths. **High confidence.**

**Minor**

10. **Private prompts promise public disclosure.** `cocbot/i18n.py:847-848,919-920`, `cocbot/ui/pulp_text.py:213`. Under CX7 a private campaign's spend and recovery confirmations still say the result will be posted in the channel. **High confidence.**
11. **Bilingual random and Keeper talent output still duplicates data.** `apps/discord_bot/pulp_creation_views.py:418-436`, `cocbot/ui/pulp_text.py:398-407`, `cocbot/ui/keeper_text.py:156`. Against CX4, one creation roll of D4=1, D10=2 prints Quick Healer six times in the result and saved message. A hero with all 59 talents and no archetype produces a 1,758-character bilingual Keeper field silently sliced to 1,024. **High confidence.**
12. **Zero maximum HP raises.** `cocbot/mechanics/generation.py:38-44`, `cocbot/mechanics/derived.py:148-149`, `apps/discord_bot/pulp_cog.py:204-209`, `cocbot/pulp/rules.py:133-134`. CX9 says wound works regardless of stored HP. Manually enter CON 1 and SIZ 1, which are accepted. `/pulp wound damage:1` reaches `wound_outcome(0,0,1)` and raises `ValueError`. **High confidence.**
13. **Random selection still lacks guaranteed termination.** `cocbot/pulp/rules.py:205-217`. CX14 explicitly requires termination. With Keen Vision excluded and an injected RNG returning each die's lower bound, requesting one talent repeats the held `(1,1)` forever despite 39 available entries. The production RNG makes this particular infinite sequence extremely unlikely. **High confidence in the mechanism, low practical risk.**
14. **A removed type remains exported.** `cocbot/pulp/rules.py:352`. The closing change deleted `CoreProblem` but retained it in `__all__`. `from cocbot.pulp.rules import *` now raises `AttributeError`. The base commit defined the exported type. **High confidence.**
15. **Two new checks can miss their claimed failures.** `tests/test_pulp_fix2_discord.py:79-86,96-103` and `tests/test_pulp_discord_play.py:134-137` directly invoke callbacks even after the real dispatcher stops listening. `tests/test_pulp_fix2.py:93-96,112-114` accepts zero matching recovery rows on the second branch, so deleting that branch's rendered row passes its arithmetic check. **High confidence.**

## Known-limit candidates

- `cocbot/campaigns/service.py:705-712`, `apps/discord_bot/views.py:103-110` — a bilingual ruleset-switch refusal naming fourteen 64-character investigators measures 2,095 characters.
- `apps/discord_bot/pulp_creation_views.py:140-142,258-269` — resuming after moving a core loses the previous-core reroll context, although the pending decision survives.
- `apps/discord_bot/pulp_creation_views.py:368-382`, `cocbot/characters/service.py:477-495` — lowering the allowance to zero retains existing choices and disables every menu that could clear them.

## Checked and found correct

- Inspected the 30-file `5ed0fd5..d6057d1` delta, parsed all 25 changed Python files and compared the unknown-skill response with `28dc1fe`.
- Traced all six spend kinds, Keeper recovery, personal recovery and healing. Prompt-derived keys and transactional replay prevent duplicate successful charges.
- Evaluated the committed SQLite Luck constraint over all nine event kinds × nine before/after combinations using NULL, 0 and 99. All 81 matched the invariant. The base accepted 32 invalid combinations.
- Checked service event writers against SQL kinds, talent sources, core values and append-only triggers. No incompatible normal service write found.
- Checked 85 standard and six Pulp skill seeds, both language packs and all 113 standard occupation definitions. No Pulp-only alias collision or standard occupation reference found.
- Traced character autocomplete, occupation picks, interest picker, archetype allocation and reconciliation to their investigator ruleset. The six Pulp-only skills are filtered from ordinary standard `/check` resolution.
- Verified all four revised summaries against printed pp. 24, 25, 77 and 82. Each old summary shared a five-word sequence with the book, and none of the replacements did.
- Checked all 60 table die outcomes for gaps and overlaps, all 40 talent roll coordinates, and the eight fixed-cost talent prompts. The longest reconstructed bilingual talent prompt was 592 characters.
- Verified ordinary pending-core creation, changed-value entry, reroll, Keep, ruleset clearing and validated finish guards by source trace.

## Not reached and denials

- The sandbox rejected approval to extract `git archive d6057d1` into a fresh temporary directory and run pytest. I did not retry through another route. The supplied 570 passes and 3,087 subtests remain independently unverified.
- PowerShell constrained language denied construction of a UTF-8 encoding object. I completed the affected read-only measurements using plain Python Unicode escapes.
- No live Discord interactions or full migration execution. No repository changes, `.env` reads, detached jobs or remaining processes.