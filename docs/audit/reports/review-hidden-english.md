# Review thread: hidden rolls and English-only menus

The change after 37a3b10 that added `hidden` to `/check` and `/roll` and made the fixed menu text English.
It was written by the dispatcher (Claude), then read by two reviewers who did not see each other's
findings, fixed, and read once more.

| Reader | Brief | Report |
|---|---|---|
| v1, Claude Opus | `briefs/audit-v-hidden-english.md` | summarised below (not kept verbatim) |
| v2, GPT through the Codex CLI | the same brief | `audit-v2-gpt.md` |
| w1, Claude Opus, closing read after the fixes | `briefs/audit-w-closing.md` | summarised below (not kept verbatim) |

## Hidden rolls

All three readers found no path where a hidden `/check`, its Luck prompt, the Luck result or a cancel
is posted in the channel, and no code that breaks when a roll is private without a campaign. v2 ran the
open, cancel, reopen and spend sequence in a standard and a Pulp campaign.

| Finding | By | Outcome |
|---|---|---|
| A separate `/pulp` Luck spend made after a hidden roll is announced in the channel, which can give the hidden result away | v1 | Accepted limit, written into `docs/PULP.md` section 7. The docstring that claimed otherwise was corrected |
| The tests would not notice a public follow-up, did not cover cancel, a campaign Luck spend, an outsider, or `/roll` being stored | v2 | Tests added for each |

## English-only menus

| Finding | By | Outcome |
|---|---|---|
| Occupation names were still bilingual for an English-language user (autocomplete, the occupation menu, the embeds) | v1, v2 | Fixed: the label follows the language. Pinned over the whole catalogue |
| An occupation's Keeper note, which exists in Chinese only, was shown to English-language users | v2 | Fixed: shown for Chinese and bilingual only |
| In the `/check` list the investigator's own trained skills ignored the user's language | v1, v2 | Fixed and pinned for English, Chinese and bilingual |
| Form examples had become English for everyone although the forms know the user's language | v2 | Fixed through two new i18n entries; w1 then asked for a test that builds the forms, added |
| The skill form's label was a fixed English string | w1 | Fixed: it uses the existing i18n entry |
| A very long number typed into `/check` gave an autocomplete name over Discord's limit (older than this change) | v2 | Fixed and pinned |
| The docs said more than the code did (which text is English-only, where a hidden roll is logged) | v1, v2, w1 | Reworded: only the text Discord fixes at registration is English-only |
| The import notes on 19 standard occupations quote Chinese source terms | v2 | Accepted limit, in `docs/PULP.md` section 7 |
| A check typed with a Chinese name, or picked from the list by a Chinese-language user, is labelled by what was sent, not by the display language (older than this change) | v2, w1 | Left as it is; described in `docs/PULP.md` section 7 |
| The sheet shows English skill names in every language, and one `/rolls` error is English only (older than this change) | v2 | Not part of this change; left |
| A Chinese-language Discord client no longer gets Chinese command descriptions | v1 | Intended: the owner asked for English menus. Stated in `docs/PULP.md` section 7 |

Full test suite after the fixes: 632 passed, 3379 subtests.
