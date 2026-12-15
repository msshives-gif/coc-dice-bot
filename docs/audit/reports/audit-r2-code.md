# Audit R2: correctness, regressions and substrate (Opus auditor, fresh context) on 28dc1fe..0f0aeaf

Read-only audit of the committed state; the substrate was reconstructed from the code at 28dc1fe independently of the mechanics baseline. No denials. No blockers; four major, five minor.

| # | Sev | Finding | Fix item |
|---|---|---|---|
| M1 | major | A Pulp hero can be finished with a core characteristic never rolled on the core dice (characters/service.py:274-275, pulp/service.py:162-188, occupations/service.py:530). Class: a precondition checked by the field existing, not by where its value came from | FX1 |
| M2 | major | `set_ruleset` (characters/service.py:282-294) keeps archetype, core, talents, archetype points, the low-pulp flag, a Pulp-era occupation and dice results from the other ruleset; a talent's starting-skill row survives when no occupation is set. Class: a state switch that does not reset what depends on it | FX2 |
| M3 | major | Two authorities for a campaign participant's ruleset: the campaign profile (Pulp actions, roll rules) and the investigator (hit points, bases, talents); join and set_rules accept any mix (campaigns/service.py:336-376, 667-680) | FX3 |
| M4 | major | New writers overwrite hand-entered skill values without the reconcile step: archetype allocation and talent starting values upsert over 'manual' rows (occupations/service.py:182-220, 568-618); reconcile convert ignores archetype points (674-708). Class: a new writer into a shared table that skips the gate the old writers respect | FX4 |
| m5 | minor | Campaign switched to Pulp keeps Luck spending off | FX6 |
| m6 | minor | Scratch at full hit points charges 20 Luck for nothing | FX7 |
| m7 | minor | `set_low_pulp_hp` has no draft or Pulp gate | FX8 |
| m8 | minor | `recover_luck_campaign` does not check the campaign is active | FX13 |
| m9 | minor | Every stored rule profile now carries the Pulp keys, which upstream's validator rejects, so a database cannot go back to upstream code | FX14 |

Checked and correct: every coc7e path against 28dc1fe (derived stats, dice order, bases, improvement checks, Luck options, standalone and campaign profiles, creation checks and the 99 cap); catalogue scoping; every derived-stat, base and limit reader found at 28dc1fe is reached by the change (the Discord callers noted for lane C); Pulp formulas and action costs against the book; transactions, idempotency, ownership and campaign permission checks; migration 100; test expectations are authored, not rebuilt from the code.

Not reached: message format parameters for new codes; group-token expansion in detail; talent bonus dice in rolls (not wired at this commit).
