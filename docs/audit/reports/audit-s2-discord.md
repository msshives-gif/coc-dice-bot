# Audit S2: Discord layer and player-facing text (Opus auditor, fresh context) on 0f0aeaf..5ed0fd5

Read-only; probes ran in a scratch `git archive` copy. No denials.

| # | Sev | Finding | Disposition |
|---|---|---|---|
| M1 | major | Pulp confirmations are keyed on the button press (`pulp_views.py:100`, `:153`), and the confirm view is not disabled after the first press, so two presses of one prompt charge twice (Scratch at Luck 50 ends at 10; Keeper recovery adds twice). Class: an idempotency key taken from the wrong object | CX1 |
| m1 | minor | Campaign heal tells the Keeper the uncapped amount (`pulp_text.py:281`) | CX2 |
| m2 | minor | `join_warnings` counts Pulp talents for a Pulp hero joining a standard 7e campaign (`campaigns/service.py:422-426`) | CX3 |
| m3 | minor | `/pulp talents` is cut at 2000 characters without notice, and bilingual mode repeats the English-only summaries (`pulp_cog.py:90`, `pulp_text.py` talents_text, table_text, random_talents_text, confirm text, check reminder) | CX4 |
| m4 | minor | Keeper recovery row adds the Lucky die into the dice but shows the formula without it (`pulp_text.py:239-243`) | CX5 |
| m5 | minor | `/pulp talent_add` lets a player add any talent at any time, including on a draft and inside a campaign, with no record the Keeper sees | CX6 |
| m6 | minor | Pulp spends post publicly even when the campaign's roll visibility is private (`pulp_views.py:33-38`) | CX7 |
| m7 | minor | Originality: four summaries follow the book's sentences too closely: talents.json Tough Guy and Fleet Footed, tables.json failed-casting hallucination entry and Insane driver | CX8 |
| open | - | `/pulp wound` when campaign hit points exceed the maximum: `wound_outcome` raises and the cog does not catch it (unconfirmed); a recovery table for eight or more heroes in bilingual mode likely exceeds 2000 characters | CX9 |

Checked and correct: ownership on every new view and modal; the service decides again on Confirm; hero resolution (campaign versus personal, refusals); rule text against the book for Luck recovery, wounds, healing, every spend, dual wielding, psychic costs, learning times, the 01 and 100 rules; outcome arithmetic; Discord limits on every new screen with the longest data; /check talent dice; the creation walk-through. An automated 4-gram and 6-gram overlap of every talent and table summary, all 258 new English strings, the reference topics and docs/PULP.md against the full book text found no other copied passages.

Not reached: accuracy of the Chinese strings; book wording of the casting reference.
