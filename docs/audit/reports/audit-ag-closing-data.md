AUDIT G-A (data and rules), closing check of lane G. Frozen copy rv3-src (e504c27), diff rv3-lane-g.diff. Read-only: nothing written (find -newer on the copy after all runs: empty).

VERDICT: no blocker, no major, no minor. 4 notes. Every data reproduction from both reviews now behaves as the brief requires.

1. ITEMS
- G1 CLOSED.
  - Census (tests/test_lane_g.py CENSUS) is authored: literal hand-written expectations, nothing read back from the code. Every string/pair from Opus m1, m3, n1, n3 and GPT F-M1, F-m4 is present.
  - I found no row asserting something wrong. "Language (Istanbul)" -> None and "Language (Own)" -> None are the rule applied as written (notes N1, N2).
  - Collision check (_refuse_taken, cocbot/specializations.py:209-229) compares normal forms in Python. It refuses only what it should:
    - I enumerated every catalogue name, alias and key whose normal form starts with a family prefix (en and zh). The only ordinary label it can refuse is Own/Foreign under Language.
    - Accepted: 0 refusals over all rulebook suggestions, about 80 English and 27 Chinese language names, and odd but ordinary labels (Pilot, Spot Hidden, History, Other, Native, Mother Tongue, 母语, 外语).
    - Names another player already uses: FRENCH, 外语(français), Ｆｒｅｎｃｈ all reach the existing definition.
  - lookup / resolver: I named 46 specialization labels across the 4 families on a finished hero and resolved each one in 13 family spellings (en/zh, case) x 4 bracket styles x 3 label cases, through resolve_skill and resolve_check_target. Result: 0 mismatches. Catalogue names still reach catalogue skills with those specializations defined: Pilot, Spot Hidden, History, Language(Own), 母语, 驾驶, Lore.
- G2 CLOSED for data.
  - allocate_batch (cocbot/occupations/service.py) compares expect before any write, including before ensure_all. On a mismatch it raises ChoicesChanged; points stay (0,33), no definition is minted, and in_transaction is False.
  - finalize compares expect_unspent before _write. The screen tuple shape matches the service for 7e (2) and Pulp (3): creation_views.py:1641-1643 against characters/service.py:657.
  - The existing Pulp two-click finish test still passes.
- G3, G4, G5: screen items, outside my lens. Their tests pass in the full run.
  - I checked the data side of G3: a re-make through pending after a removing save restores the definition, a stale or zero save mints nothing, and there are no orphans or dangling uses.
  - _carry and ArchetypePointsView only pass pending for keys in proposals.
- G6 CLOSED. For all 4 families: 40 -> 30 accepted, 31 refused, 30 again accepted, clear accepted, then 20 refused (characters/service.py ceiling = max(base, current)).
- G7 CLOSED.
  - In data/sql, the only change is the comment in 104 (lines 3-4). There are no hunks in 100-103, data/pulp or cocbot/pulp.
  - PULP.md section 7 carries the Unicode limit (line 439). MANUAL_TESTING.md step 13 and lines 276/279 cover the limits.

Reproductions re-run (now):
- Opus m1: "Language (Own.)", "Language (Ｆｏｒｅｉｇｎ)", "Language (Ówn)", "Language (Fóreign)", "Language (foreign!)", "外语 (Own)", "外语(Ｏｗｎ)" and "Language（Own）" are all refused (spec_label_taken), with 0 specs created. "Language(Own)" -> language_own; "Language(Foreign)" -> language_foreign.
- Opus m3 / GPT F-m4: U+3164, U+115F, U+1160, U+FFA0, braille+x and a+U+3164+b are all refused (spec_label_invisible). tab\tname -> "tab name".
- Opus n1: ガ/カ, ドイツ語/トイツ語, กิน/กน, ปี/ปิ and हिंदी/हिदी are distinct keys. Sámi/Sami merge; Øst/Ost stay distinct.
- Opus n4: closed (G6 above).
- GPT F-M1: "ıstanbul" is stored as typed. "Language (ıstanbul)" and "Language(ıstanbul)" resolve, and /check reaches value 44.
- GPT F-M2 (service level): the stale remove is refused and the points kept; a confirm with the current number removes them and drops the definition.
- Orphans [] and dangling uses [] after every script.

2. FINDINGS (all NOTE)
- N1 (G1, odd input): the dotless-i spelling and the dotted spelling are separate identities.
  - Repro: name "ıstanbul", then /check "Language (Istanbul)" or "language (ISTANBUL)".
  - Result: Unknown skill. Not a wrong skill.
  - Cause: Python casefold is not Turkish-aware. The census row asserts this on purpose.
- N2: "Language (Own)" and "Language (Foreign)" with a space resolve to nothing; only the catalogue's unspaced forms work.
  - This is not a regression: upstream's key fallback never matched them (repo_skill_defs.py:100).
  - Possible follow-up: add them as catalogue aliases.
- N3: the Chinese analogue of Own is not screened. "母语" is accepted as a Language specialization and makes "外语 (母语)", a foreign-language skill named "native language", separate from language_own (母语).
  - No command rolls against the wrong skill: /check 母语 still reaches language_own.
  - This is a list-item for PULP.md section 7, not a fix.
- N4: expect and expect_unspent are read before SQLite's implicit BEGIN (default isolation; the first write opens the transaction).
  - In one bot process the service call is synchronous, so nothing can interleave.
  - This is the same cross-connection class as GPT's existing set_slot_picks note, not new.
- (Screen lens, cosmetic) /character skill with a blank value that removes a specialization's last value: the receipt resolves after the save (characters_cog.py:199-203), so it shows the typed text instead of spec_name.

3. WHAT I RAN
- Full suite: pytest -q -p no:cacheprovider in rv3-src (timeout 270 s), with PYTHONDONTWRITEBYTECODE=1 and -B. Result: "806 passed, 103 warnings, 5536 subtests passed in 139.90s". Matches the builder's count.
- In-memory probes via python -B -c with fresh_db (no files):
  - Ordinary-name acceptance over every family.
  - Catalogue prefix census.
  - The Opus and GPT data reproductions.
  - The 46-label x 156-spelling resolver matrix (0 bad).
  - Service-level expect, pending and orphan checks, 7e finish stale.
  - Another player's spellings.
- Read: specializations.py in full, allocate_batch, finalize, set_skill, _carry/_receipt_names, the Interest remove and Review finish views, the diffs for pulp_creation_views, characters_cog, main.py and 104.

4. NOT COVERED / DENIALS
- Not covered:
  - I did not drive the G3/G4/G5 screens myself; I relied on their tests passing.
  - I did not reproduce the builder's planted-violation table.
  - My service-level Pulp finish probe could not reach check.ok, so Pulp expect_unspent is covered only by reading plus the existing Pulp screen finish test.
  - I did not check Discord rendering.
- No denials. No .env read, bot not started, nothing written.
