Audit verdict: **REJECT — 1 blocker, 3 major, 2 minor.** Audited committed `0f0aeaf..5ed0fd5`; no repository changes made.

## Blocker

1. **Migration 100 was edited after being shipped.**  
   Files: `data/sql/100_pulp.sql:19-38,122-132`; `cocbot/db/migrate.py:94-98`; `cocbot/db/repo_investigators.py:54`.  
   Invariant/source: migrations run once and must not be edited (`data/sql/README.md:3,15`). An installation already on `0f0aeaf` has version 100 recorded, so `5ed0fd5` skips every new statement.  
   Failing input/result: start `5ed0fd5` against a database upgraded by `0f0aeaf` → `migrate()` applies nothing; loading an investigator fails because `creation_talents` is absent. Healing and campaign Luck recovery also fail the old `pulp_events.kind`/NOT NULL constraints, and FX12’s ruleset triggers are absent. `tests/test_pulp_storage.py:23-82` upgrades from 015 using the final version of migration 100, so it cannot catch this path.  
   Confidence: **certain**.

## Major

2. **FX1 still accepts impossible core-characteristic values.**  
   Files: `cocbot/pulp/rules.py:266-275`; `cocbot/occupations/service.py:547-550`; `cocbot/characters/service.py:289-291`.  
   Rule/source: Pulp pp.15,23 and `docs/PULP.md` 1.3 require `(1D6+13)×5`, producing only 70, 75, 80, 85, 90, or 95; quick-fire uses 90.  
   Failing input/result: enter 99—or 71—as a completed hero’s core characteristic. `core_problem()` returns `None`, the full creation check reports no core error, and validated finalization succeeds. Tests cover 65, 70, 90 and 95 but no value above 95 or not divisible by five.  
   Confidence: **high**.

3. **A failed public Discord post is reported as successful after the action commits.**  
   Files: `apps/discord_bot/pulp_views.py:33-38,50-64`; `cocbot/i18n.py:855-856`.  
   Invariant/source: `confirm_then_post` promises that the outcome is posted publicly; Luck/HP mutations and their public table receipt must not disagree.  
   Failing input/result: confirm Scratch, Avoid Death, Sanity, talent spend, or campaign recovery while `followup.send` raises `discord.HTTPException`. The state change remains committed, the private screen says “result is posted,” but the channel receives nothing. The exception branch is excluded from coverage.  
   Confidence: **certain**.

4. **Random talent selection can loop forever and block the bot.**  
   Files: `cocbot/pulp/rules.py:194-211`; `apps/discord_bot/pulp_cog.py:225-228`; `cocbot/pulp/service.py:299-324`.  
   Invariant/source: the Pulp talent table contains 40 finite entries (`docs/PULP.md` 1.8); a Discord command must terminate when exclusions leave fewer than the requested count.  
   Failing input/result: a hero holds 39 distinct Pulp talents and has `creation_talents=2`; `/pulp table random_talents` finds the sole remaining talent, then rerolls excluded entries forever looking for a second. Existing tests exclude only one talent.  
   Confidence: **certain**.

## Minor

5. **The zero-talent Cold Blooded screen contradicts FX9.**  
   File: `apps/discord_bot/pulp_creation_views.py:321-349`.  
   Rule/source: FX9 and `cocbot/pulp/rules.py:246` say the required Hardened talent applies only when at least one talent is allowed.  
   Failing input/result: Cold Blooded hero with the per-hero setting at zero sees both “Choose 0” and “Must include: Hardened,” while the same screen enables Next because the service correctly reports no error.  
   Confidence: **certain**.

6. **The event-table CHECK permits half-null Luck pairs.**  
   Files: `data/sql/100_pulp.sql:125-132`; `tests/test_pulp_storage.py:236-261`.  
   Invariant/source: only `recover_luck_campaign` rows may omit Luck values; ordinary action rows require both before and after values.  
   Failing input/result: raw insert of `kind='heal', luck_before=NULL, luck_after=50` succeeds because both sides of the equality evaluate false. The test inserts only paired values, so it cannot fail on this malformed row.  
   Confidence: **high**.

## Checked and found correct

- Pulp Luck-spend costs, healing arithmetic, wound outcomes and campaign recovery match book pp.61-70 and the owner’s stated decisions.
- FX2-FX8 and FX10-FX11 service gates are present across the inspected writers and Discord paths.
- FX13 recovery replay/active-campaign logic and FX14 upstream-compatible default JSON are correct on a fresh schema.
- Mixed-ruleset joining and campaign rule changes consistently use `allow_other_ruleset`, including Discord controls and summaries.
- Standard 7e skill filtering, HP derivation, roll rules and default rule profile remain separated from Pulp behavior.
- Laborer/Tribe Member, basic-sheet completion, Avoiding Certain Death, Quick Healer, Mythos creation and English-only talent decisions were not re-reported.

## Not reached / denials

- Test execution: creating the required scratch archive directory under `$env:TEMP` was denied by filesystem permissions. Per the brief, I did not seek another route; no tests were run.
- Not exhaustively re-derived: every field of all 68 occupation records and every localized string.
- No other command or access denial occurred.

## Dispatcher dispositions

Reviewer: GPT-5.6 Sol through codex exec 0.167.1, read-only.

| # | Disposition |
|---|---|
| 1 | not a blocker: the fork has never been deployed and no database exists (the bot has never been started; the commits are local). The file is frozen from the first start; CX16 adds a header note saying so |
| 2 | CX12 |
| 3 | CX13 |
| 4 | CX14 |
| 5 | CX15 |
| 6 | CX16 |
