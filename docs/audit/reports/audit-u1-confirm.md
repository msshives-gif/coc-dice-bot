# Audit U1 (Opus auditor): confirmation of fix round 3, d6057d1..6df761f

Saved by the dispatcher from the auditor's final message (2026-12-14).

Verdict: DX1 to DX10 all REPAIRED as classes; no regression against d6057d1. Full suite in a git-archive copy of 6df761f: 607 passed, 3178 subtests. Denials: none.

Evidence (file:line at 6df761f): DX1 cocbot/pulp/service.py:504-515 (one comparison point, called at :496 after plan and before _apply; cost is the same quantity for every kind; replay answered at :486-489; visibility read inside the transaction :528, :866), pulp_views.py:101, :149-152, :188-191. DX2 campaigns/service.py:613-621, keeper_text.py:116-120, pulp_text.py:429-458. DX3 characters/service.py:354-370, pulp_creation_views.py:191, :217, :289. DX4 check_target.py:119, :142, rulesets.py:44-48. DX5 pulp_text.py:217, i18n.py:919-920. DX6 pulp_text.py:403-426, pulp_creation_views.py:422, :436-441. DX7 pulp/service.py:563-572, pulp_cog.py:206. DX8 rules.py:352. DX9 test_pulp_fix2.py:93-97. DX10 docs/PULP.md:66-78 and section 7.

Own variants run in a scratch copy (6 of 7; the 7th needed to edit append-only pulp_events rows): unchanged-situation controls for all six kinds in a campaign; Resilient only with halving off (cost 3, line "Sanity loss 5 -> 2 (Resilient 3)"); fumble cost 25; stay conscious round 4 (cost 8); Avoiding Certain Death in a campaign; second Confirm with the same key replays for every kind; Keeper recovery in a private campaign is private and its history line carries the roll and gain; events with no ref_id render the plain line; standard 7e history unchanged.

Outside scope: the recover_luck history detail shows the rolled gain before the 99 cap (documented as a known limit).

Not reached: live Discord dispatch; accuracy of the new Chinese strings; rendering when detail_json is invalid (no writer produces it; the code returns '' on a JSON error).
