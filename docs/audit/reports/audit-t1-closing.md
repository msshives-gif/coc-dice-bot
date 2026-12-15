# Audit T1 (Opus auditor): closing read of 5ed0fd5..d6057d1

Saved by the dispatcher from the auditor's final message (2026-12-14).

Suite in a git-archive scratch copy of d6057d1: 570 passed, 3087 subtests. No denials. No long-running jobs.

Verdict: CX1 to CX16 all CLOSED (CX4 closed for the named population; residue m1). No blockers, no majors.

## Findings

- m1 (minor, CX4 class residue): cocbot/ui/keeper_text.py:156 `pulp[1][:1024]` is a silent cut on the Keeper Console talents field, and pulp_text.keeper_pulp_field renders English-only talent names through render(lang), so bilingual mode shows them twice. Failing input: 25 longest-named talents, language both: field over 1024, cut with no marker. Realistic 2-6 talents: names doubled only.
- m2 (minor): cocbot/pulp/rules.py:352 `__all__` still lists the removed "CoreProblem"; a star import would raise. No star import exists.

## Known-limit candidates

- Keep after a core move clears pending, but the old core keeps its core-dice value; the Keep button names only the new core.
- Re-roll/Keep on the Archetype step go to the Talents step even when other characteristics are empty (pulp_creation_views.py:280, :291).
- The archetype preview says "must take Hardened" for Cold Blooded when the hero's talents setting is 0 (pulp_creation_views.py:153).
- post_public with several parts: if part 2+ is refused, part 1 is already in the channel while the private notice says the post failed.
- A service refusal on the first Confirm leaves the prompt's buttons visibly enabled; a second press gets Discord's "interaction failed".
- pp_done_private for a Keeper recovery with no heroes says the result is in the campaign history, but no event exists.
- Hallucination rewording narrows the book's "bizarre hallucination" to "the caster sees".

## Evidence per item, checked-and-correct list, not reached

Per-item evidence (file:line at d6057d1): CX1 pulp_views.py:86,:90,:184, pulp/service.py:442,:771; CX2 pulp/service.py:735, pulp_text.py:328; CX3 campaigns/service.py:422 (4 activation paths); CX4 pulp_text.py:33,:61, pulp_cog.py:93; CX5 pulp_text.py:282; CX6 pulp/service.py:309,:319, pulp_cog.py:278; CX7 pulp_views.py:105,:220, pulp_cog.py:253,:278; CX8 book pp. 24-25, 77, 82; CX9 pulp/rules.py:135; CX10 check_target.py:121, checks.py _scope/check_ruleset, main.py:199 (7e path identical to 28dc1fe); CX11 campaign_cog.py:372; CX12 pulp/service.py:235,:253, characters/service.py:298,:319,:350,:354,:408, occupations/service.py:550; CX13 pulp_views.py:112-117; CX14 pulp/rules.py:208; CX15 pulp_creation_views.py:336; CX16 100_pulp.sql:143, header :9.

Checked and correct: test edits touch only tests/test_pulp_* and weaken no pin beyond the CX list; 7e plan_check/check_target/autocomplete equivalent to 28dc1fe; CX1, CX7, CX12 variants; CX8 numbers kept; /check embed within limits.

Not reached: live Discord behaviour (view dispatch after stop, edit_original_response, non-ephemeral follow-ups on an ephemeral interaction); accuracy of the Chinese strings; PULP.md page citations other than CX8; adversarial-RNG proof for CX14.
