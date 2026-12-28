# Edge of the Empire setup

Unofficial Star Wars fan tool. No affiliation with or endorsement from Fantasy Flight Games,
Edge Studio or Lucasfilm.

This English installation supports typed player sheets and public checks from the Core Rulebook.
The person rolling sees the pool privately before any dice are drawn.

## Installation

Follow [Adding a game](adding-a-game.md#6-how-the-work-is-done) for the shared test application.
Use game key `eote` and prefix `EOTE_`. Put the installation's own eote-content.json in its
test data directory. Set EOTE_APPLICATION_ID in the game test settings and EOTE_TEST_BOT_ID
separately in the environment. Stop the previous test bot before starting this one.

```
python scripts/run_test_bot.py --game eote
```

For a separate installation supply the content in the game's data directory. EOTE_CONTENT_FILE
can select a different input there. Validate before login with the loader in
`eotebot/content.py`. Bootstrap checks references from existing sheets before installing the
tables. Keep codes stable. A missing or invalid table stops startup. Error indices start at zero.
Use the [offline database procedure](adding-a-game.md#5-how-a-game-plugs-into-the-existing-setup)
before connecting. The identifying migration is `eotebot/schema/001_eote_sheet.sql`.

For the universal launcher include eote in GAMES. Keep each game's database and inputs separate.
Run `python -m apps.universal.main` for the installation check. It stops before opening the
databases or connecting. Give games with overlapping commands different servers until their
command layouts can be merged.

## Supplying tables

Use [the invented example](../tests/eote_fixture.json) for field names and data types only.
Supply all four members together. Each row has a stable lowercase key and a distinct label.
Keep names and tables from your book local.

- **dice** has seven roles (pp. 10–12). Enter one object per side in face order, starting
  at 1. Give counts for symbols present and an empty object for a blank. Use the role and
  symbol keys in `eotebot/dice.py`. Resource faces must give one kind of pip.
- **characteristics** has six rows (pp. 15, 31). Mark one as the soak source.
- **skills** has 33 rows with a characteristic key and type (p. 103).
- **difficulties** has one ordinary level for each count from 0 through 5 and a separate
  Impossible entry with five dice (pp. 17–18). Mark only that entry impossible. The menu
  follows the file's order.

## At the table

- Open `/sheet` to list your sheets. Give a name to create one, a sheet number to open one,
  or both to copy. Only the owner edits. In **Edit**, enter final values and both thresholds.
  Under **Skills**, use **Choose skill**, pick an entry and press **Take**. Select its row
  and **Edit** to set rank and career flag (1 for yes, 0 for no). Removing a row resets both.
  Review the draft, including Skills, then press **Finish** and **Confirm**. Finish leaves the
  sheet editable. **Delete** asks for confirmation.
- On `/test` choose a skill and the GM's difficulty. Give the sheet number if you have several.
  Agree on favourable and adverse dice, upgrades, downgrades and removals before rolling.
  Use reason to explain effects publicly. Check the private preview and press **Confirm** to
  post here, or **Cancel** and enter corrections.
- For a sheetless roll give a label and a pool, for example
  `/test subject:Dawn pool:2 Tide` with the invented data. Use a count followed by a die name
  or key, separated by spaces. Repeat for each group. Omit all modifiers and the sheet.
  For session Destiny each player rolls one resource die. Resource-only rolls show separate
  pip counts without a verdict. Mixed checks retain their skill verdict (pp. 14, 23, 27, 278).
- Use `/rolls` in the same channel for recent rolls. Enter the public number or use
  `code` for a six-character roll code. A private pool preview creates no roll until you confirm it.
  A saved result keeps the old labels and faces. Open `/help` for check inputs and manual steps.

## How we read the rules

- Compare rank and characteristic. Start with the higher count and convert the lower count.
  Missing skills use rank 0. The level adds dice. Keep boosts and setbacks together, upgrade
  before downgrading, then remove. An extra upgrade adds a base die that another can convert.
  Excess downgrades and removals do nothing and appear on the post (pp. 18–22).
- Triumph contributes success and despair contributes failure. Cancel opposite counts in
  each pair. The special effects survive, even together. A tie on success fails. Resource
  pips stay separate (pp. 12–14, 23–24, 27).
- Set wound and strain thresholds explicitly. Later score changes affect soak, leaving
  thresholds alone. Enter armour and talent soak as extra. Both defence fields start at 0
  (p. 31) and end at 4 under the [publisher's correction to p. 206](https://cdn.svc.asmodee.net/production-edge/uploads/2021/09/eote_errata_v20.pdf).
- Before each session the GM checks Obligation (p. 41). On a trigger, lower each strain
  threshold by 1 for this session, or by 2 for the affected character instead. On doubles
  those reductions become 2 and 4 respectively. Apply the reduction by hand before checking
  recovery. Record the original, edit the threshold and restore it after the session.
  If the temporary value falls below 1, track it outside the editor.
- Above either threshold the character is incapacitated. Resolve a Critical Injury on crossing
  the wound threshold. Track wounds up to twice that value. Equality causes no new
  incapacitation. For recovery from wounds, p. 215 allows equality in one passage, while
  its sidebar and p. 216 suggest going lower. The table chooses. Strain recovery allows
  equality on p. 216. Strain has no threshold-based cap.
- Agree Destiny use by hand. Players use light and the GM uses dark. Allow one point per
  side, flip after resolution and agree how to handle several checks in one action
  (pp. 27–28). On an Impossible attempt the GM must agree and the attempting player pays one
  point for permission alone, with no further spend by that player (p. 18).

## Manual steps and accepted limits

The roller spends advantage and triumph. The GM normally spends threat and despair.
Resolve those effects yourselves. Track Destiny, eligibility, costs, rerolls, gear, talents,
fixed symbols, conditions, incapacitation, injuries and recovery by hand. No sheet changes
follow a check. Handle assistance, opposition, competition, combat, Force use and advancement
at the table. Campaigns, signed GM edits and Destiny tracking wait for slice 2.

Use final ratings, 1–6 for characteristics and 0–5 for ranks (pp. 15, 19, 30, 59, 92).
Check creation limits and career benefits yourselves. Cybernetics can bring a characteristic
to 7 or a rank to 6 (p. 173). Some adversaries exceed ordinary ratings (p. 15). For either
exception, build the complete pool by hand and enter it with `/test` using the pool option.
Account manually for any soak difference from the linked rating (p. 31). The editor takes
up to nine digits for strain, thresholds and extra soak. Keep up to
100 sheets. Checks support up to 20 dice and at most 20 per modifier. Use short public
labels and reasons (60 characters). Symbols are plain words. Rolls are public, including
the reason. Keep private information in notes.
