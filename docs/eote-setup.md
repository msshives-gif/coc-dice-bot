# Edge of the Empire setup

Unofficial Star Wars fan tool. No affiliation with or endorsement from Fantasy Flight Games,
Edge Studio or Lucasfilm.

This English installation supports typed sheets, campaigns, Destiny, public checks and concealed GM checks.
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
databases or connecting. On a shared server, link the channel to the right game or select a default.
For a rollback across migration 020, follow [the stored reference check](code/release.md).

## Supplying tables

Use [the invented example](../tests/eote_fixture.json) for field names and data types only.
Supply all four members together. Each row has a stable lowercase key and a distinct label.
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

## At the table

- Open `/sheet` to list your sheets. Give a name to create one, a sheet number to open one,
  or both to copy. Owners can still edit after joining. In **Edit**, enter final values and both thresholds.
  Under **Skills**, use **Choose skill**, pick an entry and press **Take**. Select its row
  and **Edit** to set rank and career flag (1 for yes, 0 for no). Removing a row resets both.
  Review the draft, including Skills, then press **Finish** and **Confirm**. Finish leaves the
  sheet editable. **Delete** asks for confirmation.
- On `/test` choose a skill and the GM's difficulty. Give the sheet number if you have several.
  Agree on favourable and adverse dice, upgrades, downgrades and removals before rolling.
  Use reason to explain effects publicly. Check the private preview and press **Confirm** to
  post here, or **Cancel** and enter corrections.
- For skill checks on `/test` and `/gm test`, leave **adjustments** blank or pair counts
  with names in any order. Use spaces or underscores, for example
  `adjustments:2 boo upgrade_difficulty 1 1 remove setback`. Counts for each adjustment
  add up to at most 20. Spelling ignores case. The preview shows the order applied.
  Use boost (boo), setback (set), upgrade ability (upa), upgrade difficulty (upd),
  downgrade ability (doa), downgrade difficulty (dod), remove setback (res) or remove boost (reb).
- For a sheetless roll give a label and a pool, for example
  `/test subject:Dawn pool:2 Tide` with the invented data. Use a count followed by a die name
  or key, separated by spaces. You can also use the three-letter forms in `/help`,
  such as `2 tid` for that example. Repeat for each group. Omit adjustments and the sheet.
  Typed pips never set the session totals. Typed checks use Destiny spends and matching
  reservations just like skill checks. Resource rolls show separate
  pip counts without a verdict. Mixed checks retain their skill verdict (pp. 14, 23, 27, 278).
- Use `/rolls` in the same channel for recent rolls. Enter the public number or use
  `code` for a six-character roll code. A private pool preview creates no roll until you confirm it.
  Concealed rolls keep their codes after Reveal and never take a public number. Rolls in
  other places and saved rolls whose posts failed can leave gaps in your channel.
  An inaccessible roll gets the same private reply as an unknown one.
  A saved result keeps the old labels and faces. Open `/help` for check inputs and manual steps.

### Campaigns and sessions

1. The primary GM runs `/campaign create` in the playing channel. See `/campaign info` for the
   cast and linked places. Use `/gm channel` for links, `/gm rename` for the name and
   `/gm assistant` for another GM. An assistant can invite, review, remove, sign and roll.
2. Use `/gm invite` or have the player request entry with `/campaign join sheet`. The GM
   opens `/gm panel`, picks the application and approves or denies it. Only finished sheets
   can join. `/gm sheet` gives a private read without notes. In a linked place, use `/cast adjust`
   for a signed change to wounds or strain. Review privately, then confirm to notify the owner.
   The sheet keeps the signed entry and shows threshold warnings.
3. Check Obligation by hand. Confirm `/gm session` to roll in player order, post the pip totals
   and replace any previous pool and reservations. Use `/destiny view` to see both sides,
   reservations and the last five changes. All active cast players get a die. Subtract any
   absent players’ pips with a signed correction using `/destiny set`.
4. Agree the roller's choice first. For an upgrade select **destiny** on `/test` or `/gm test`.
   Before the throw, the other side may use `/destiny reserve`. A GM names the affected sheet.
   A player omits it to oppose the next eligible **open** GM check. The response is committed
   before the roller sees the final pool. The person who reserved can use
   `/destiny withdraw` until the throw. If the pool changes, Confirm shows a fresh
   preview for another confirmation. If your role or the channel link changed, rerun the command. Cancel spends nothing. Enter other effects separately.
5. Use `/gm test` for a concealed cast skill or a GM's own typed check. The table sees a notice
   and any public expenditure. A GM can use **Reveal** on the private result in the original
   place, including via `/rolls`. Reveal is permanent. **Post again** retries delivery.
   A GM rolling for a player always rolls concealed and cannot select that player’s light
   spend. To include one, agree it by hand, enter `adjustments:1 upa` and record the flip
   with `/destiny set`. For an open check the player can use `/test` directly.
6. Use `/campaign leave` or `/gm remove` to release a sheet and its reservations. The primary
   GM can use `/gm end` to archive the campaign. Hidden rolls stay hidden. Members at closing
   can read the final pool with `/destiny view campaign` and the number.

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
- The session starts with one Force die per active player, excluding GMs. Add one point
  of the corresponding colour for each pip. The pool is public. Players use light, GMs
  dark. Spending converts one point to the opposite colour after the action. A point
  returned by a check cannot fund that same check (pp. 11, 14, 27–28, 315–316).
- The roller chooses first. Each response upgrades difficulty once. The GM and each player
  have a personal limit of one point. Pages 27–28 leave two questions open for NPC checks.
  The primary GM can set both with `/destiny responders`. The defaults allow any player to answer
  (`players:any`) and one answer for the whole side (`answers:side`). Alternatively,
  `players:target` restricts eligibility to the targeted player and `answers:player` allows
  each eligible player one answer. Omit **answers** to keep the current limit. Withdraw
  reservations before switching. With target eligibility the GM names the target on an
  open `/test` when light is reserved. Other players’ reservations wait for their turn.
  Concealed GM rolls leave all player responses pending (p. 289).
- Upgrade ability for the roller and difficulty for the response (p. 21). On a concealed
  player check the GM can only upgrade difficulty. For Impossible, get GM permission and
  have the player roll the sheet with **destiny** off. The attempt itself costs one light
  point without an upgrade. The player cannot pay again (p. 18).
- The GM can hide an adversary's roll (p. 289). A concealed roll for a cast member is an
  additional table tool. Obtain GM approval for a story change, then use `/destiny story`
  with a public reason. The bot flips a point. The table decides the consequences (p. 316).

## Manual steps and accepted limits

The roller spends advantage and triumph. The GM normally spends threat and despair.
Resolve those effects yourselves. Track eligibility, costs, rerolls, gear, talents,
fixed symbols, conditions, incapacitation, injuries and recovery by hand. No sheet changes
follow a check. Handle assistance, opposition, competition, combat, Force use and advancement
at the table. Handle fear, adversary cards, healing, Motivation, XP and guided creation
yourselves. There is no History undo. Agree timing for multiple checks in one action and
talent costs before rolling. For a manual spend the GM can correct the pool with a reason.
A GM correction preserves reservations. Withdraw them first if they exceed the new totals.

Use final ratings, 1–6 for characteristics and 0–5 for ranks (pp. 15, 19, 30, 59, 92).
Check creation limits and career benefits yourselves. Cybernetics can bring a characteristic
to 7 or a rank to 6 (p. 173). Some adversaries exceed ordinary ratings (p. 15). For either
exception, build the complete pool by hand and enter it with `/test` using the pool option.
Account manually for any soak difference from the linked rating (p. 31). The editor takes
up to nine digits for strain, thresholds and extra soak. Keep up to
100 sheets. Checks support up to 20 dice and at most 20 per modifier. Use short public
labels and reasons (60 characters). Symbols are plain words. Ordinary rolls and signed reasons
are public. Keep private information in notes. For a session too large to tag all players
in one message, roll at the table and use the signed correction.
