# Audit S1: fix closure and standard 7e regression (Opus auditor, fresh context) on 28dc1fe..5ed0fd5

Read-only; tests and probes ran in scratch `git archive` copies. Full suite at 5ed0fd5: 527 passed, 2947 subtests. No denials.

| # | Sev | Finding | Closing item |
|---|---|---|---|
| 1 | major | Pulp-only skills reach standard 7e users through /check: the autocomplete (`apps/discord_bot/main.py:192`) and `resolve_check_target` (`cocbot/characters/check_target.py:112`) have no ruleset filter. At 28dc1fe `/check lore` was an unknown skill; now a 7e hero rolls it. FX5's class was closed for writes only | CX10 |
| 2 | minor | Standard 7e surfaces differ beyond the three allowed differences: `/keeper rules` always appends the "Other rulesets" line and gains Pulp options; the created message gains a "Rules:" line; `/check` gains a `talents` option; the `/pulp` group and `/keeper luck_recovery` are visible to all | CX11 for the appended line; the rest accepted and listed in docs/PULP.md |
| 3 | minor | FX1 is value-based: a core characteristic that came from the standard dice passes when it is 70 or more; the provenance flag is not stored; values above 95 are not flagged | CX12 |
| 4 | minor | `100_pulp.sql` was edited in place across local commits; a database migrated at an earlier local commit would lack columns | no database exists (the bot has never been started); the file is frozen from the first start (header note in CX16) |

Checked and correct: FX14 byte-identical JSON for three profiles; FX3 on every activation path (join, approve, invite of a request, rejoin, rule change); FX6; FX2 plan equals preview; FX4; FX5 write paths; FX7; FX8; FX9; FX10; FX11; FX12; FX13; FX15; FX16; unchanged 7e behaviour across checks, bases, derived stats, roll rules, texts, pickers and occupation search; the seven edits to pre-existing tests change only catalogue totals or lists.
