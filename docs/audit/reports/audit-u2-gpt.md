## U2 — Fix round 3 confirmation

Reviewed committed `d6057d1 → 6df761f`. **Nine repaired, one not repaired. One confirmed regression.**

| Item | Verdict | Evidence at `6df761f` |
|---|---|---|
| DX1 | REPAIRED | `cocbot/pulp/service.py:495–528,583–636,841–866` — 5,597 affordable spend combinations matched their preview costs. All 24 expectation mismatches refused. Visibility uses current rules. |
| DX2 | NOT REPAIRED | `cocbot/ui/keeper_text.py:116–120,134–146` — All seven Luck event kinds render individually, but the longer lines can now silently remove a private outcome from both Keeper history screens. See R1. |
| DX3 | REPAIRED | `apps/discord_bot/pulp_creation_views.py:191,289`, `cocbot/characters/service.py:365–373` — Keep carries its displayed characteristic and refuses a different current core before clearing pending status. |
| DX4 | REPAIRED | `cocbot/characters/check_target.py:119–144` — Computer Use uses the effective ruleset without a sheet. Standard 7e retains 05. |
| DX5 | REPAIRED | `cocbot/ui/pulp_text.py:215–218`, `cocbot/i18n.py:919–920,1091–1095` — Campaign spend and recovery prompts describe visibility at confirmation in both languages. |
| DX6 | REPAIRED | `cocbot/ui/pulp_text.py:403–426`, `apps/discord_bot/pulp_creation_views.py:421–441` — All 59 talents fit across 69 archetype/language combinations, maximum 917 characters. Roll and saved lines use `data_lang`. |
| DX7 | REPAIRED | `apps/discord_bot/pulp_cog.py:204–210`, `cocbot/pulp/service.py:563–572` — Zero maximum raises a localized refusal before wound arithmetic. |
| DX8 | REPAIRED | `cocbot/pulp/rules.py:349–356`, `tests/test_pulp_fix3.py:429–445` — All 61 declared exports across three modules resolve. The planted missing name is covered. |
| DX9 | REPAIRED | `tests/test_pulp_fix2.py:93–116`, `tests/test_pulp_fix2_discord.py:68–72,93–96,114–116` — Both recovery branches require rows. Callback tests document the dispatcher limitation. |
| DX10 | REPAIRED | `docs/PULP.md:66–78,144–148,160–186` — Lookup exceptions, confirmation behavior, history details and all twelve queued limits are documented. |

## Regressions

**R1 — High confidence, should fix. Keeper history silently loses previously visible events.**

`cocbot/ui/keeper_text.py:116–120,134–146,163`, `apps/discord_bot/keeper_views.py:74–85,407–427`.

- **Input:** Bilingual private campaign, hero Elizabeth Stone, 19-digit actor IDs, starting Luck 90. Repeat three times `/pulp sanity loss:2 resilient:1`, followed by a Keeper adjustment decreasing HP, MP, SAN and Luck by one with a 200-character reason. Events #101–115.
- **Before:** All 15 entries render in 3,893 characters.
- **After:** The expanded entries require 4,094 characters. `history_text` stops at 3,898, omitting #101 and its Sanity outcome. History has no pagination. Filtering to this hero produces the same omission.
- **Smaller reproduction:** One such spend followed by the four-resource adjustment with a 150-character reason. Recent changes previously displayed all five entries in 987 characters. It now displays four, dropping the spend.
- Reproduced with the committed rendering functions from both revisions. No standard 7e regression found.

## Outside scope

None identified that would stop a real session.

## Coverage and limitations

Inspected all 17 changed files through committed source and diffs. Ran read-only Python calculations for spending, expectation refusals, history rendering, talent fields and exports. `git diff --check` passed.

Did not independently rerun pytest, exercise live Discord dispatch or execute database transactions. No repository changes or bot launch.

**Denials:** PowerShell constrained language rejected setting console output encoding. Continued without that formatting instruction. No access denials.