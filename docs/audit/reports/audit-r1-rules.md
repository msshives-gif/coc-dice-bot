# Audit R1: rules fidelity (Opus auditor, fresh context) on 28dc1fe..0f0aeaf

Read-only audit of the committed state against the book text. No denials.

## Findings and dispositions

| # | Sev | Finding | Disposition |
|---|---|---|---|
| 1 | major | A Pulp hero's core characteristic can be rolled with the standard dice: `roll_characteristics` before an archetype is set (characters/service.py:274), and `set_archetype` (pulp/service.py:184) neither re-rolls nor flags it; finalize only checks a core is set (occupations/service.py:530). Book p. 15, 23: core is (1D6+13)x5, 70-95 | fix: flag when archetype or core is set over existing characteristics, add a core-only re-roll, and block finishing a validated Pulp creation with a core characteristic below 70 (impossible by dice or by the quick-fire 90) |
| 2 | major | `set_low_pulp_hp` (characters/service.py:296) can be switched by the owner at any time, including on a finished hero in a campaign. Book p. 8, 42: Keeper's optional rule | fix: draft only |
| 3 | minor | Cold Blooded cannot finish when 0 talents are allowed (pulp/rules.py:244 vs pulp/service.py:222) | fix: the required talent applies only when at least one talent is allowed |
| 4 | minor | One Psychic Power talent unlocks all five psychic skills (data/pulp/talents.json:316). Book p. 25: one psychic power | fix: warn when points sit on more than one psychic skill |
| 5 | minor | Switching an existing campaign to Pulp leaves Luck spending off (campaigns/service.py:671, rules.py:76). Book p. 60 | fix: setting ruleset to pulp turns Luck spending on unless set in the same change |
| 6 | minor | Campaign ruleset and investigator ruleset are never compared (pulp/service.py:338; join) | by design, the book invites mixing (p. 8): sheet numbers follow the hero's ruleset, roll and Luck rules the campaign's; add a warning at join and in campaign info |
| 7 | minor | Scratch works at full hit points (20 Luck for nothing); Avoid Certain Death works at any hit points (pulp/service.py:405, :418). Book p. 61, 67 | fix: refuse Scratch at maximum hit points; Avoid Certain Death stays allowed (the bot does not track dying) and the confirmation states the condition |
| 8 | minor | `pulp_talents` campaign field is stored but read nowhere; docs/PULP.md 1.20 misdescribes it | fix: number of creation talents becomes a per-hero setting (0-4, default 2, draft only); the campaign field is compared at join and shown as a warning; correct the doc |
| 9 | minor | docs/PULP.md 1.18 says the quick-fire array is offered; the constants are unused | doc: shown as a hint in the creation screens |
| 10 | minor | `luck_cap` and `pulp_*` fields are accepted on a coc7e campaign and the cap applies to 7e rolls | keep as a Keeper house rule; note in the doc |

## Checked and correct

Book worked examples on pp. 60, 61, 62, 66; wound thresholds; hit points, MOV, Luck and core dice; Luck restrictions and the Pulp experience-check rule; Luck recovery; every spend cost; healing constants; all 22 archetypes (core options, skill lists, talent rules); all 40 talents (tables, numbers, automatic versus conditional bonus dice, Luck costs, effects); all 68 occupations (formula, Credit Rating, slot structure); skill bases against the p. 36 list; docs/PULP.md chapter 4 rows.

## Not reached

Talent bonus dice in /check (not wired at this commit); chapter 5 and 6 tables; the test suite was not run (by brief).
