## Findings

**No hidden-roll privacy leak found.** I found two significant gaps in English-only display, several smaller localization issues, and missing test coverage.

### 1. Medium — English users still see Chinese throughout occupation selection

**`cocbot/ui/creation_text.py:48,76–78`**, `cocbot/occupations/catalogue.py:112–115`, `cocbot/occupations/rules.py:268`

`occupation_label()` explicitly selects the bilingual `occ.display_name` for English users. Occupation notes and validation warnings also incorporate untranslated Chinese data.

I measured the bundled catalogue:

- All 113 standard occupations produce Chinese-containing English labels.
- 21 produce Chinese-containing English detail fields.

**Scenario:** With `/language` set to English, type `accountant` into `/character occupation`. Autocomplete returns `Accountant / 会计师`. The creation wizard uses the same formatter. Selecting Doctor also produces Chinese in its Notes field.

This is pre-existing behavior missed by the change. It contradicts the English-only menu claim.

**Confidence: High. Reproduced.**

### 2. Medium — Trained skills ignore the autocomplete language preference

**`apps/discord_bot/main.py:192–205`**, `cocbot/db/repo_skill_defs.py:118`

The trained-skill branch calls `skill_display_names()` without a language, defaulting to English. The subsequent localized search suppresses matching keys because they have already been offered.

**Scenario:** Ada has Spot Hidden 71. Enter `spot` in `/check`.

| Language | Actual suggestion |
|---|---|
| English | `Spot Hidden 71 (Ada)` |
| Chinese | `Spot Hidden 71 (Ada)` |
| Bilingual | `Spot Hidden 71 (Ada)` |

Typing `侦查` instead produces the localized generic suggestion, losing the trained value and investigator name.

**Confidence: High. Reproduced.**

### 3. Medium — Check results, history and some errors follow input language instead of display language

**`cocbot/characters/check_target.py:102–106,148–157`**, `cocbot/rolls/service.py:192–206`, `apps/discord_bot/characters_cog.py:189–195`

The resolver guesses the language from the input and uses it for the result label. That label is persisted and reused in embeds, Luck prompts and history.

**Scenario:** An English-language player enters `/check 侦查`. The embed says `侦查 (trained) — SUCCESS`. An English-language Keeper also sees that Chinese label in campaign history. Without an investigator, `/check 力量` produces an English error containing the Chinese characteristic name.

Conversely, a Chinese user selecting a localized autocomplete suggestion submits its canonical English key and gets an English result label. `/character skill` has the same problem.

These are pre-existing display paths. Chinese input acceptance works correctly.

**Confidence: High. Reproduced.**

### 4. Low — Localizable modal examples lost their Chinese translations

**`apps/discord_bot/creation_views.py:270–274,399–403`**, `apps/discord_bot/views.py:229–233`

The search modals already have access to the user's language. The change replaces bilingual examples with unconditional English examples.

**Scenario:** A Chinese-language user opens occupation search. The title and field label are Chinese, but the example is now `doctor`. Skill search similarly shows `Spot Hidden`.

This satisfies a literal English-only placeholder requirement, but conflicts with retaining Chinese wherever the UI can vary by user.

**Confidence: High on behavior. Medium on intended policy.**

### 5. Low — Numeric autocomplete can exceed Discord's choice-name limit

**`apps/discord_bot/main.py:175–176`**

The numeric branch returns `Target {current}` without bounding its length or validating the target range.

**Scenario:** Paste 94 digits into `/check`'s target field. Autocomplete produces a 101-character choice name.

Pre-existing. The newly changed command descriptions and fixed choices are within limits.

**Confidence: High. Reproduced.**

### 6. Low — Other existing localized output paths remain English

**`apps/discord_bot/views.py:68`**, `apps/discord_bot/main.py:163–169`

The investigator sheet always obtains English trained-skill names. `/rolls` obtains the user's language but omits the language context when reporting a lookup error.

**Scenario:** Set `/language` to Chinese or bilingual. Ada's sheet still says `Spot Hidden 71`. Requesting a nonexistent roll returns `No such roll of yours.` despite an existing Chinese translation in `cocbot/i18n.py:366`.

**Confidence: High. Reproduced.**

### 7. Low — Documentation overstates Keeper history and language coverage

- **`docs/ROLLS.md:131`** — Keeper history contains the original roll summary and a separate Luck balance change. It does not show the confirmation prompt or updated result. I reproduced a 62 → 60 adjustment whose Keeper history still showed `62 fail` and a separate `spent Luck 50 → 48`.
- **`docs/ROLLS.md:7–12`** — The historical introductory section still describes checks as unstored, contradicting the implementation.
- **`README.md:112–114`, `docs/PULP.md:158–160`** — The menu and language claims are broader than the implemented behavior described in findings 1–2.
- **`README.md:291`** — The `/language` example still uses the removed Chinese choice label.

**Confidence: High.**

## Test coverage findings

All nine new tests passed. They leave these gaps:

| Location | What can break while the tests still pass |
|---|---|
| `tests/test_hidden_and_english.py:111–124` | A public follow-up could accompany the private edit. The test checks only the first response and does not inspect follow-ups or message edits. It also omits hidden-roll cancel and campaign Luck spending. |
| `tests/test_hidden_and_english.py:95–109` | Incorrect history content, roll references, or non-member logging. The tests count events and cover the Keeper, but omit an ordinary outsider. |
| `tests/test_hidden_and_english.py:126–132` | `/roll` could begin storing results. Only response visibility is asserted. |
| `tests/test_hidden_and_english.py:135–158` | Chinese introduced through formatted data, occupation names, or translated parameters. The source and catalogue scans pass despite findings 1 and 3. |
| `tests/test_hidden_and_english.py:160–189` | Broken trained-skill localization, Chinese-only autocomplete, locale fallback, or Chinese alias acceptance. The fixture has no trained skills and the Discord callbacks are exercised only in English and bilingual modes. |

**Confidence: High.**

## Checked and found correct

- **Hidden `/check`** — Stored as private inside and outside campaigns, including numeric checks and users without investigators.
- **Campaign history** — Hidden participant checks are recorded in public campaigns. Keeper and non-member checks are excluded.
- **Luck privacy** — Independently exercised open, cancel, reopen and spend in public standard 7e and Pulp campaigns. Every interaction edited the private response. No public-message edits or follow-ups occurred.
- **Luck accounting** — Correct campaign versus personal resource selection. Visibility does not determine the Luck source.
- **Pulp** — Spending Luck through `/check` follows the stored roll's visibility. Independent `/pulp` actions retain their separate visibility rules and do not modify the stored check.
- **`/rolls`** — Private and owner-restricted, including access attempts by the Keeper.
- **`/roll`** — Hidden replies are ephemeral. Neither mode writes a roll record.
- **Default behavior** — Both hidden options are optional booleans defaulting to false. Existing public and campaign-private behavior remains intact.
- **Fixed Discord limits** — Across 46 registered commands/groups and 73 parameters, maximum command description was 84 characters, parameter description 98, fixed choice name 30, command parameters 12 and subcommands 14.
- **Chinese input** — Chinese characteristic names, skill names and aliases still resolve. Chinese locale fallback and localized generic skill suggestions work.

## Verification scope

Reviewed `git diff HEAD` against `37a3b10`, the untracked test file and surrounding implementation. Ran the nine new tests using in-memory SQLite with automatic environment-file loading disabled, plus targeted behavioral probes. No live Discord connection or full-suite run.

No files were edited, created, staged or committed.

**Access denial:** Git reported permission denied reading the machine-wide Git ignore configuration. The requested diff and untracked test file were accessible. No other access denials occurred.