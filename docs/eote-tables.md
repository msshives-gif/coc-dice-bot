# Installation tables and PDF bindings

See the [setup guide](eote-setup.md#supplying-tables) for optional talent trees and installation.

Use [the invented example](../tests/eote_fixture.json) for field names and data types only.
Supply all six required members together. Update the file with the code before restarting.
Use distinct labels and stable lowercase keys for named entries.
Keep names and tables from your book local.

- **dice** has seven roles (pp. 10–12). Enter one object per side in face order, starting
  at 1. Give counts for symbols present and an empty object for a blank. Use the role and
  symbol keys in `eotebot/dice.py`. Resource faces must give one kind of pip.
  Each die label needs at least three letters. The validator takes its first three letters,
  ignoring case, and rejects any abbreviation, key or label that also identifies another die.
- **characteristics** has six rows (pp. 15, 31). Mark one as the soak source.
- **skills** has 33 rows with a characteristic key and type (p. 103).
- **difficulties** has one ordinary level for each count from 0 through 5 and a separate
  Impossible entry with five dice (pp. 17–18). Mark only that entry impossible. The menu
  follows the file's order.
- **social** maps five acting skills to lists of opposing skills by key. One acting
  skill has two possible replies. Keep both options in its list (p. 113).
- **fear** specifies the ordinary and prepared skill keys, five levels linked to
  ordinary difficulties, three upgrade modifiers and the effects for six symbols
  (pp. 298–300). Use the example's field names. Enter your own book's values.
  The base and modifier are independent. Row position never selects an effect.

The optional **combat** member enables weapons, attacks and GM cards. Give each skill a
combat kind and an unambiguous three-letter short form. A ranged skill's **engaged**
difficulty can be null to prohibit that shot. Set **close** to the close check difficulty
and **damage** to the characteristic for additive damage. Number the five **bands**
from 0 at contact to 4 at greatest distance. Each band or quality can override its first three
letters with an explicit lowercase **short** value. Keep all spellings unambiguous
within their own list. For qualities specify ranking, activation, base cost if active,
and the role in `eotebot/combat_data.py`. For **injuries** supply continuous inclusive
intervals from 1, a null final upper end, severity, kind and a brief effect in your own
words. Use null severity only for a terminal result with no recovery difficulty.
Keep the skills, bands and qualities referenced by saved weapons installed.
Active qualities require `activation`. Use `standard` for a fixed cost on success. Mark exceptions `miss_only`, `miss_price`, `size`, `repeat` or `manual` for table settlement (pp. 155–157). Omit this field on passive qualities.

Use each automatic role at most once, on a passive quality. Ranked roles are
`pierce`, `breach`, `vicious`, `accurate`, `inaccurate` and `cumbersome`.
Use `stun_damage`, `superior` and `inferior` unranked. Missing roles default to `none`.
An optional quality `notice` selects `autofire`, `uses`, `rounds`, `blast` or
`ion` for the attack preview. It leaves activation prices alone.
Weapon `notices` accepts `organic`, `minimum`, `unstable`, `tripod`, `cock`,
`missile`, `timer`, `empty`, `hidden`, `bind`, `flame`, `hands` and `brawl`.
A nonempty `unarmed` map adds the last reminder automatically.
For optional card fields and paired profiles see the
[weapon list](eote-setup.md#optional-weapon-list).

The optional **recovery** object enables encounters, group cards, treatment and rest.
Use the same stable keys as the skill and difficulty tables. Order does not matter.
Supply the complete object if you use it. The descriptions below cover every field.

| Fields | Source and meaning |
| --- | --- |
| `ready`, `unsure`, `initiative` | Two initiative skill keys and a difficulty key (pp. 198–199). Use the second skill for an unclear start. |
| `compose`, `focus`, `recover` | Two skills and the level for end-of-fight recovery (pp. 199, 220). |
| `cost`, `maximum` | Voluntary strain cost and manoeuvre ceiling per turn (p. 200). |
| `care`, `repair`, `rest` | Different skill keys for medical work, droid repair and weekly rest (pp. 219–220). |
| `light`, `heavy`, `over`, `injury` | Three ordinary difficulty keys in increasing order and the literal marker `severity` (p. 220). |
| `self`, `droid`, `unequipped` | Increases for treating yourself, repairing yourself and missing tools (pp. 176–177, 219–220). |
| `first`, `fall`, `uses` | Initial healing, decrease per dose and number of useful doses. The next dose must yield nothing (pp. 177, 220). |
| `patch`, `limit`, `night` | Healing per patch, patches per day and wounds healed per night (pp. 219–220). |

Use positive integers up to 20 for the amounts. Keep the combat tables for weapons
and injury severities. Without recovery, existing ordinary checks still work.

Add these three optional members independently. Use integers for amounts. A missing member disables its operations. Keep saved item keys installed.

| Member and fields | Meaning |
| --- | --- |
| `advancement.skill`, `extra`, `skill_cap` | Multiplier for the new rank, flat non-career surcharge and draft cap (pp. 92–93, 300). |
| `characteristic`, `characteristic_cap` | Multiplier for the new score and draft ceiling. Neither cap exceeds 5. |
| `specialisation`, `outside`, `talents` | Multiplier for total paths after purchase, flat surcharge outside the career and five prices keyed by tree row strings `1` through `5`. Prices run from 1 to 9999. |
| `gear.base`, `stat`, `affected`, `reduction` | Threshold constant, characteristic key, two penalised keys including that one, and worn discount (pp. 152, 168). |
| Optional `gear.items` | Each object has `key`, `label`, `kind` (`item` or `armour`), `encumbrance`, `price` and `increase` to threshold. Armour also needs `soak` and `defence` for Wear. Enter zero for no cost or benefit (pp. 170–183). Optional `notice` takes `shield`, `environment`, `plating` or `sealed` on armour or `cyber` on an item. |
| `spending` | One object per option on pp. 206–207. Give a stable `key`, short original `label`, `side` (`good` or `bad`), ordinary `cost`, `special` alternative (0–2), boolean `repeat` and `role`. Zero excludes that currency. At least one price must be positive. |
| `condition` | Required for each option. Use `any` for strain, `damage` for criticals and `attack` for qualities. For story and reminder rows use `any`, `attack`, `target` (attack with recorded target), `ranged`, `close`, `hit` (success), `damage` (past soak) or `manual` for facts the bot cannot establish. |
| Roles | Only `recover_strain` and `suffer_strain` repeat. Use `critical` and `quality` for weapon pricing, `reminder` or `story` for other options. |

## Official sheet bindings

Put the publisher's blank fillable character PDF in `eote-data/character.pdf`. Merge the
**sheet_forms** member from the private `eote-sheet-forms.json` into the top level of
`eote-data/eote-content.json` (or the file selected by EOTE_CONTENT_FILE). The bot reads
the combined file. Keep both the blank and the bindings private. For the test application
use `eote-test-data/` instead. Run the offline check from the checkout before restarting.

```
python -m eotebot.sheet_forms --positions
python -m eotebot.sheet_forms --folder eote-test-data --content eote-content.json
```

Use `--folder` and `--content` for custom locations. A relative content path starts in
that folder. The check matches fields and widgets, including blank defaults, and checks
the bindings against the catalogue. On the unrotated blank, `--positions` prints private
record keys by page and row, with centres in points from the top left. Compare them with
the printed labels, including each career mark and its five ranks from left to right.
A round trip cannot detect a pair of swapped bindings. A missing or mismatched
map or blank prevents PDF transfers only. Check the private reply and the service log.

For a replacement map, `sheet_forms.character` lists each field once with `field` (exact
name), `kind` and an optional `key`. Bind text to each column in
[`COLUMNS`](../eotebot/form_map.py), `score:CODE` for each characteristic and
`career_skill:CODE` for each skill. Bind five check boxes per skill to `rank:CODE:1`
through `rank:CODE:5`. Use kinds `text` and `check`. Leave other readable fields
unbound. Mark unsupported fields as `omit_text`, `omit_check`, `text_group` or `group`
as appropriate. The [invented example](../tests/eote_sheet_form.py) shows the structure.
