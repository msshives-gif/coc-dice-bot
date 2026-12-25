# Text keys

For anyone adding or changing a user-facing string: this page explains the text catalogue, the rule for new keys,
and what each existing key family is.

## How the catalogue works

`cocbot/catalogue.py::CATALOG` maps text keys to pairs of `(English, Chinese)`. The
two texts are `str.format` templates with the same `{placeholders}`. Display languages are `en`, `zh` and `both`
(`engine/text/i18n.py::LANGS`); a user's choice is stored in `user_preferences.language`.
`engine/text/preferences.py::language_from_locale` uses the prefixes in `cocbot/coc.py::GAME`
when the user has no preference. A one-column catalogue always uses that column.

- `engine/text/i18n.py::render` takes a key, a language and the parameters and returns the text. It looks the key up
  with `CATALOG[key]`, so a missing key raises `KeyError`. With `both` it renders each language. If the two are the
  same it returns one. If both fit on one line within 80 characters it joins them as `English / 中文`. Otherwise it
  puts English on one line and Chinese on the next.
- `engine/text/i18n.py::label` is `render` for places with a length limit (button labels, form titles): in bilingual
  mode it falls back to English when the pair does not fit, can shorten one named parameter (`fit_field`), and
  cuts the end with `…` as a last resort.
- `engine/text/i18n.py::Msg` is a `str` holding the English text, which also remembers its key and parameters. Code
  below the Discord layer returns or raises `Msg` objects, so logs and tests read English, and the Discord layer
  shows them in the reader's language with `engine/text/i18n.py::localize`. `Msg(key)` raises `KeyError` for an
  unknown key.
- Parameters are rendered in the target language too: a `Msg` parameter is rendered recursively, a list of
  messages becomes a bulleted list, a dict `{"en": ..., "zh": ...}` gives each language its own value, and a
  `skill` parameter holding a skill key is replaced by the skill's name in that language.
  `engine/text/i18n.py::localized_names` calls the game's provider,
  `cocbot/db/repo_skill_defs.py::skill_names_by_lang`. For a single display column or
  bilingual list use `cocbot/db/repo_skill_defs.py::skill_names`. Occupation labels use
  `cocbot/occupations/catalogue.py::occupation_name`.
- Two surprises in `engine/text/i18n.py::_render_one`: when `n == 1` it swaps `group_too_many` for `fx18u_group_one` and
  `ha_list_count` for `fx18u_skill_one`, and `_PARAM_DEFAULTS` fills the `book`, `others` and `boost` parameters of
  some quick-fire messages (mostly `b15c_*`) so that messages stored before those parameters existed still render.
- Messages can be stored in the database and rendered later in any language: `engine/text/i18n.py::encode_msgs` and
  `engine/text/i18n.py::decode_msgs`. A stored key that is later removed falls back to its stored English text. See
  [stored names](stored-names.md#text-keys-in-stored-rows).

`tests/test_skill_allocation_picker_and_language.py` (`test_catalog_translations_and_placeholders`) checks every
entry: two non-empty texts, the same placeholders in both, and that it renders in `en`, `zh` and `both`.

### Text outside the catalogue

For English `/check` embed labels and success bands, edit `CHECK_WORDS` and `BAND_LABELS` in
`apps/discord_bot/play/rolls/check_embed.py`. `apps/discord_bot/play/rolls/check_post.py::check_words`
uses `b16p1_w_*` and `b16p1_band_*` for Chinese and bilingual displays only.
Also check command definitions for descriptions and choices, the list and editor for English controls,
occupation and Pulp data for names, and `engine/discord/replies.py::error_text` for the generic
unexpected-error reply. `OwnedView.redraw` in `apps/discord_bot/posts/panels.py` raises an internal
English error so the stale-screen handler can try the editor.

## The rule for new keys

- A new key is named `<moment>_<what>`: the moment of play or the screen it belongs to, then what the text says,
  for example `rest_day_head` or `opposed_tie_line`. Never name it for the piece of work that added it (no `fx18`,
  `b16`, `tr3`, `_next`, `_old`).
- Write the English and the Chinese side by side in the same entry, with the same placeholders.
- Existing keys are frozen. Many of them carry work labels (the index below says what each family is), and many
  are reached from stored rows or built at run time, so a rename can crash a screen that shows an old row. Leave
  them as they are; see [stored names](stored-names.md) and the lists at the end of this page.
- Before relying on a family's meaning for a new key, read its keys: the work-label families are grouped by when
  they were written, not by topic, so one family can span several features.

## Index of key families

How the table is made: a key's family is the part before its first underscore (`fx18y_phobias_48` is in `fx18y`). A
family has its own row if it has at least five keys, or if its name is a work label rather than a word (it holds a
digit or starts with `fx`), because those are the names a reader cannot guess. The remaining small word families
share the `other` row, which names them. "Used in" lists the modules under `apps/`, `cocbot/` and `engine/` with a string
literal that is a key of the family, or the start of one up to an underscore (so `f"lvl_{name}"` counts for `lvl`),
most uses first. A key built entirely from run-time values (an f-string that starts with a variable) is not found;
those are listed at the end of this page where they matter. "What it is" is written by hand, in `WHAT` inside the script.

Regenerate the table with `python tools/text_key_index.py` from the repository root and paste its output here. A
family missing from `WHAT` prints `(not described)`.

| Prefix | Keys | Used in (most uses first) | What it is |
|---|---:|---|---|
| `ag_` | 99 | `apps/discord_bot/creation/age_views.py`, `cocbot/characters/age.py`, `apps/discord_bot/creation/review_views.py` and 4 more | age table at creation: rolls, adjustments, its form |
| `alloc_` | 6 | `apps/discord_bot/creation/allocation_views.py`, `apps/discord_bot/creation/archetype_points_views.py`, `apps/discord_bot/creation/points_views.py` | creation: the skill-point allocation screen |
| `am_` | 39 | `apps/discord_bot/play/sanity/psychoanalysis_views.py`, `cocbot/pulp/psychoanalysis.py`, `cocbot/pulp/table_results.py` and 9 more | Pulp Amnesia: talents suspended, their return |
| `arr_` | 50 | `apps/discord_bot/creation/arrange_views.py`, `apps/discord_bot/creation/arrangement_requests.py`, `cocbot/characters/characteristics.py` and 6 more | creation: rearranging rolled characteristics |
| `b1_` | 83 | `cocbot/ui/sheet_rest_text.py`, `cocbot/characters/sheet_edit.py`, `cocbot/sheet/sections.py` and 15 more | sheet editor: backstory boxes (`b1_box_*`), gear, buttons |
| `b14d_` | 6 | `cocbot/ui/weapon_card.py`, `cocbot/sheet/editor.py`, `cocbot/ui/creation_text.py` | weapons list: price lines by era and book |
| `b14l_` | 11 | `cocbot/pulp/spend_warnings.py`, `apps/discord_bot/play/rolls/followup_checks.py`, `apps/discord_bot/play/wounds/rest_recovery_views.py` and 5 more | Luck on CON and recovery rolls; undoing a psychic cost's failed CON |
| `b14m_` | 10 | `cocbot/campaigns/carried.py`, `cocbot/export/sheet_import.py`, `cocbot/campaigns/roster.py` | marks carried between campaigns (Dying, insanity...) on join and sheet |
| `b14s_` | 3 | `apps/discord_bot/play/rolls/improvement_views.py`, `apps/discord_bot/play/wounds/heal_views.py`, `cocbot/campaigns/sanity_day.py` and 1 more | permanent insanity holding Sanity gains; bout questions left unanswered |
| `b15a_` | 24 | `apps/discord_bot/play/combat/ammo_views.py`, `apps/discord_bot/play/combat/damage_text.py`, `cocbot/combat_ammo.py` and 4 more | ammunition: empty weapons, reloading, magazine size |
| `b15c_` | 26 | `cocbot/coc.py`, `cocbot/export/sheet_import.py`, `cocbot/pulp/quick_skills.py` and 6 more | Pulp quick-fire skill values at creation |
| `b15j_` | 23 | `cocbot/pulp/augment.py`, `apps/discord_bot/keeper/party_prompts.py`, `cocbot/pulp/judged.py` and 5 more | pushed and augmented rolls; halving by a bout |
| `b15l_` | 24 | `apps/discord_bot/play/combat/damage_text.py`, `apps/discord_bot/play/combat/combat_luck_views.py`, `cocbot/combat_luck.py` and 2 more | Luck in combat: on volleys, jams, fumbles of a set of shots |
| `b15r_` | 48 | `apps/discord_bot/keeper/party_views.py`, `apps/discord_bot/keeper/party_prompts.py`, `cocbot/campaigns/party.py` and 1 more | Keeper's party prompts: group rolls and losses for several investigators |
| `b15t_` | 18 | `apps/discord_bot/play/combat/pulp_tough_guy.py`, `apps/discord_bot/play/luck/pulp_views.py`, `cocbot/pulp/tough_guy.py` and 2 more | Tough Guy talent: paying Luck to take damage off a hit |
| `b15w_` | 33 | `apps/discord_bot/play/combat/weapon_pick_views.py`, `apps/discord_bot/play/combat/damage_views.py`, `apps/discord_bot/play/combat/combat_result.py` and 8 more | picking the weapon at a combat roll |
| `b16b_` | 5 | `apps/discord_bot/recovery/dead_buttons.py`, `apps/discord_bot/play/combat/damage_offers.py`, `apps/discord_bot/play/rolls/offer_posts.py` and 2 more | the reply to a button that died with a restart or timed out |
| `b16c1_` | 6 | `apps/discord_bot/play/combat/weapon_pick_views.py`, `apps/discord_bot/play/combat/ammo_views.py`, `cocbot/combat_ammo.py` | weapon and shots questions that went stale |
| `b16c2_` | 12 | `cocbot/combat_sets.py`, `apps/discord_bot/play/combat/damage_text.py`, `cocbot/ui/opposed_text.py` and 1 more | weapon range bands, chainsaw and automatic-fire notes |
| `b16d_` | 18 | `cocbot/combat_dual.py`, `apps/discord_bot/play/combat/damage_text.py`, `cocbot/ui/pulp_text.py` and 2 more | dual wielding and thrown attacks |
| `b16h_` | 8 | `cocbot/pulp/psychic_points.py`, `cocbot/ui/keeper_text.py`, `apps/discord_bot/creation/review_views.py` and 1 more | psychic skills and the modern-game switch at creation |
| `b16i_` | 71 | `cocbot/export/import_draft.py`, `cocbot/export/sheet_import.py`, `apps/discord_bot/creation/review_views.py` and 5 more | importing a filled-in sheet PDF: notes and warnings |
| `b16n_` | 26 | `apps/discord_bot/keeper/party_prompts.py`, `apps/discord_bot/keeper/party_views.py`, `cocbot/ui/quick_adjust_text.py` and 15 more | Sanity awards and losses set by the Keeper; Mythos Hardened |
| `b16p1_` | 40 | `cocbot/campaigns/checks.py`, `apps/discord_bot/keeper/party_prompts.py`, `apps/discord_bot/play/rolls/check_post.py` and 10 more | roll posts: verdict words, footers (`Roll #<id>`), creature losses |
| `b16p2_` | 17 | `cocbot/export/import_draft.py`, `apps/discord_bot/creation/occupation_views.py`, `cocbot/pulp/quick_skills.py` and 2 more | sheet import notes about cut text and quick-fire values |
| `b16r_` | 18 | `cocbot/rolls/combined.py`, `cocbot/ui/roll_text.py`, `apps/discord_bot/play/rolls/check_command.py` and 2 more | combined rolls (one roll against two skills) |
| `b16s_` | 23 | `apps/discord_bot/play/sanity/sanity_day_views.py`, `apps/discord_bot/play/wounds/heal_views.py`, `apps/discord_bot/play/wounds/wake_views.py` and 11 more | insane talents offered after Sanity loss; treating anyway |
| `b16t_` | 25 | `cocbot/pulp/runs.py`, `apps/discord_bot/play/combat/damage_views.py`, `apps/discord_bot/play/rolls/contest.py` and 3 more | insane accuracy and insanely-hard-to-hit runs over several rolls |
| `b2_` | 11 | `apps/discord_bot/creation/specialization_views.py`, `apps/discord_bot/sheet/editor_fields.py`, `apps/discord_bot/creation/choices_form.py` and 2 more | creation: own skills, bases, specialization examples |
| `b3_` | 35 | `apps/discord_bot/play/rolls/improvement_views.py`, `cocbot/rolls/improvement.py`, `apps/discord_bot/play/rolls/offer_posts.py` and 9 more | improvement ticks and development phase |
| `batch_` | 9 | `cocbot/occupations/rules.py`, `apps/discord_bot/creation/allocation_views.py`, `apps/discord_bot/creation/archetype_points_views.py` and 3 more | creation: errors when typing many skill points at once |
| `btn_` | 23 | `apps/discord_bot/creation/allocation_views.py`, `apps/discord_bot/creation/choices_views.py`, `apps/discord_bot/creation/occupation_views.py` and 10 more | creation: generic buttons (search, next page, group) |
| `build_` | 13 | `engine/discord/open_build.py`, `apps/discord_bot/sheet/editor.py`, `cocbot/sheet/editor.py` and 2 more | sharing a draft in one channel, access warnings, last presser and expiry |
| `camp_` | 28 | `apps/discord_bot/campaigns/campaign_confirmations.py`, `apps/discord_bot/campaigns/campaign_cog.py` | `/campaign` replies: created, info, joined |
| `cb_` | 99 | `apps/discord_bot/play/combat/damage_text.py`, `apps/discord_bot/play/combat/combat_views.py`, `apps/discord_bot/play/combat/damage_offers.py` and 19 more | combat: damage posts, hits, armour, ammo lines |
| `cf_` | 29 | `apps/discord_bot/creation/choices_form.py`, `apps/discord_bot/creation/choices_views.py` | creation: the occupation choices form |
| `con1b_` | 4 | `apps/discord_bot/play/rolls/psychic_costs.py`, `cocbot/ui/keeper_text.py`, `cocbot/rolls/offers.py` | absorbed hits and psychic-cost damage lines |
| `con1c_` | 16 | `apps/discord_bot/recovery/question_recovery.py`, `cocbot/campaigns/questions.py`, `apps/discord_bot/keeper/adjust_commands.py` and 16 more | stored questions refused because something changed since |
| `con1d_` | 53 | `cocbot/ui/sheet_changes.py`, `cocbot/ui/luck_text.py`, `apps/discord_bot/sheet/editor_fields.py` and 5 more | sheet-change posts: field names (`con1d_<field>`), Pulp spends |
| `creation_` | 33 | `apps/discord_bot/creation/arrange_views.py`, `cocbot/characters/characteristics.py`, `cocbot/characters/service.py` and 12 more | resuming a draft, finishing and Keeper notes |
| `cs_` | 56 | `apps/discord_bot/campaigns/campaign_cog.py`, `cocbot/ui/editor.py`, `cocbot/ui/luck_text.py` and 35 more | lanes `cs_c` combat, `cs_k` Keeper, `cs_p` player, `cs_s` Sanity notes |
| `edit_` | 5 | `apps/discord_bot/creation/points_views.py` | creation: the edit-one-skill menu |
| `editor_` | 15 | `apps/discord_bot/sheet/editor.py`, `cocbot/sheet/editor.py`, `apps/discord_bot/creation/review_views.py` and 1 more | investigator editor buttons, archiving and restoring |
| `ev_` | 96 | `cocbot/ui/keeper_text.py`, `cocbot/ui/pulp_text.py` | Keeper History lines (`ev_<kind>`) and details |
| `formula_` | 5 | `apps/discord_bot/creation/points_views.py`, `cocbot/occupations/allocation.py` | creation: the occupation's skill-point formula |
| `fx_` | 30 | `apps/discord_bot/play/rolls/psychic_costs.py`, `cocbot/campaigns/sanity_mythos.py`, `cocbot/pulp/condition_text.py` and 16 more | lanes `fx_x` revert refusals, `fx_y` bout and day notes, `fx_z` age and talent |
| `fx12a_` | 4 | `apps/discord_bot/play/luck/pulp_views.py`, `cocbot/pulp/judged.py` | rolls judged at once (no Luck or push after) |
| `fx12b_` | 15 | `cocbot/ui/opposed_text.py`, `cocbot/rolls/opposed.py`, `apps/discord_bot/play/combat/damage_text.py` and 3 more | opposed rolls with an assumed attacker; Mythos from packages |
| `fx12c_` | 4 | `apps/discord_bot/keeper/history_posts.py`, `apps/discord_bot/play/luck/pulp_views.py`, `apps/discord_bot/play/rolls/after_roll.py` and 4 more | opposed winner changes; falling unconscious mid-prompt |
| `fx13c_` | 28 | `apps/discord_bot/play/combat/damage_text.py`, `cocbot/combat_attacks.py`, `apps/discord_bot/play/combat/apply_views.py` and 5 more | Heavy Hitter talent and why it cannot act (`fx13c_off_*`) |
| `fx13k_` | 17 | `apps/discord_bot/play/rolls/improvement_views.py`, `cocbot/campaigns/keeper_sheet.py`, `cocbot/campaigns/self_help.py` and 9 more | ended campaigns; Keeper sheet changes; self-help lines |
| `fx13p_` | 6 | `apps/discord_bot/creation/pulp_options.py`, `apps/discord_bot/sheet/sheet_view.py`, `apps/discord_bot/keeper/keeper_cog.py` and 1 more | Keeper notes; own-language duplicates; low-pulp hit points |
| `fx13s_` | 6 | `apps/discord_bot/play/sanity/sanity_day_views.py`, `apps/discord_bot/play/sanity/sanity_news.py`, `apps/discord_bot/play/sanity/table_views.py` and 2 more | a bout of madness already rolled for one horror |
| `fx13x_` | 4 | `cocbot/campaigns/standing.py`, `apps/discord_bot/keeper/history_posts.py`, `apps/discord_bot/play/rolls/improvement_views.py` | buttons of ended or left campaigns; permanent insanity at 0 |
| `fx13y_` | 4 | `cocbot/combat_apply.py`, `apps/discord_bot/play/combat/apply_views.py`, `apps/discord_bot/play/rolls/comparisons.py` | shotgun barrels and Heavy Hitter refunds on a hit |
| `fx13z_` | 5 | `apps/discord_bot/play/sanity/bout_gate.py`, `apps/discord_bot/keeper/adjust_commands.py`, `apps/discord_bot/play/sanity/belief_views.py` and 5 more | asking whether an earlier bout is over |
| `fx14l_` | 11 | `apps/discord_bot/play/sanity/bout_gate.py`, `apps/discord_bot/keeper/adjust_commands.py`, `apps/discord_bot/play/rolls/luck_offers.py` and 9 more | settled Luck; Telekinesis as armour; bout questions at rest |
| `fx14m_` | 6 | `cocbot/campaigns/carried.py`, `apps/discord_bot/keeper/history_posts.py`, `apps/discord_bot/play/rolls/improvement_views.py` and 2 more | carried marks that do not fit the campaign or the sheet |
| `fx15c_` | 9 | `apps/discord_bot/creation/points_views.py`, `cocbot/ui/roll_text.py`, `cocbot/coc.py` and 2 more | quick-fire switch; Luck on augmented rolls |
| `fx15i_` | 11 | `cocbot/export/sheet_import.py`, `apps/discord_bot/creation/review_views.py`, `apps/discord_bot/sheet/sheet_import_command.py` and 1 more | sheet import: new skills, cut notes, current values |
| `fx15l_` | 4 | `apps/discord_bot/play/combat/apply_views.py`, `cocbot/combat_apply.py`, `apps/discord_bot/play/combat/combat_luck_views.py` and 2 more | Luck on opposed rolls and sets of shots |
| `fx15p_` | 5 | `apps/discord_bot/keeper/party_prompts.py`, `apps/discord_bot/keeper/party_views.py` | group Luck rolls; weapon questions on a party prompt |
| `fx15t_` | 5 | `cocbot/pulp/tough_guy.py`, `apps/discord_bot/play/combat/pulp_tough_guy.py`, `apps/discord_bot/keeper/history_posts.py` | Tough Guy payments that changed or were reverted |
| `fx15w_` | 4 | `apps/discord_bot/play/combat/weapon_pick_views.py`, `cocbot/combat.py`, `cocbot/combat_damage.py` and 4 more | weapons that changed after the roll; old rolls |
| `fx15x_` | 4 | `cocbot/export/import_draft.py`, `apps/discord_bot/sheet/sheet_import_command.py`, `cocbot/export/sheet_import.py` | sheet import: ticked skills, quick-fire heroes |
| `fx15y_` | 3 | `apps/discord_bot/play/combat/combat_luck_views.py`, `cocbot/combat_pick.py`, `cocbot/pulp/tough_guy.py` | a post behind what happened to its set of shots |
| `fx16a_` | 4 | `apps/discord_bot/play/combat/weapon_pick_views.py`, `cocbot/rolls/history.py` | Keeper acting on a roll; weapon already on the sheet |
| `fx16b_` | 4 | `apps/discord_bot/play/rolls/improvement_views.py`, `cocbot/rolls/check_run.py`, `cocbot/rolls/service.py` and 1 more | combined rolls with psychic powers; ticks after Luck |
| `fx16c_` | 12 | `apps/discord_bot/play/rolls/followup_checks.py`, `apps/discord_bot/play/rolls/after_roll.py`, `cocbot/pulp/conscious.py` and 1 more | CON and INT rolls a Keeper rolled for a player |
| `fx16d_` | 6 | `apps/discord_bot/creation/points_views.py`, `cocbot/ui/creation_text.py`, `cocbot/pulp/quick_skills.py` | quick-fire values held or given back |
| `fx16l_` | 3 | `apps/discord_bot/play/sanity/sanity_news.py`, `cocbot/rolls/combined.py` | INT roll for a large loss; healing not combined |
| `fx16n_` | 1 | `cocbot/export/sheet_import.py` | sheet import: MP above the maximum |
| `fx16t_` | 15 | `apps/discord_bot/play/combat/damage_text.py`, `cocbot/pulp/runs.py`, `apps/discord_bot/play/rolls/check_command.py` and 2 more | insane runs going on; dual wielding cancelled; throwing bands |
| `fx17a2_` | 6 | `cocbot/pulp/psychic_points.py`, `apps/discord_bot/keeper/keeper_views.py`, `apps/discord_bot/play/rolls/improvement_views.py` and 3 more | psychic skill refusals (talent, power, modern game) |
| `fx17a3_` | 8 | `cocbot/pulp/psychic_points.py`, `apps/discord_bot/creation/points_views.py`, `cocbot/export/import_draft.py` and 4 more | psychic points and occupation entries at creation |
| `fx17b_` | 8 | `cocbot/pulp/runs.py`, `apps/discord_bot/play/combat/weapon_pick_views.py`, `apps/discord_bot/play/combat/ammo_views.py` and 3 more | weapon uses left; escape and empty-gun endings |
| `fx17b2_` | 20 | `cocbot/pulp/runs.py`, `apps/discord_bot/play/combat/talent_run_controls.py`, `cocbot/ui/weapon_card.py` and 10 more | modern weapons, weapon list buttons, hit and dodge words |
| `fx17b3_` | 9 | `apps/discord_bot/play/combat/ammo_views.py`, `cocbot/ui/roll_text.py`, `apps/discord_bot/play/combat/damage_text.py` and 2 more | reloading by steps |
| `fx17c_` | 9 | `apps/discord_bot/play/sanity/bout_roll.py`, `cocbot/pulp/roll_talent_service.py`, `cocbot/pulp/spend_warnings.py` and 12 more | rules or channel changed under an offer |
| `fx17c2_` | 14 | `apps/discord_bot/play/wounds/fatal_first_aid.py`, `cocbot/pulp/table_changes.py`, `cocbot/campaigns/service.py` and 7 more | medical push and fatal first aid |
| `fx17c3_` | 27 | `cocbot/campaigns/belief.py`, `apps/discord_bot/keeper/magic_point_shortfall.py`, `apps/discord_bot/keeper/party_views.py` and 14 more | Mythos belief and magic-point shortfalls |
| `fx17d_` | 8 | `cocbot/rolls/combined.py`, `cocbot/pulp/roll_talent_service.py`, `apps/discord_bot/keeper/party_views.py` and 2 more | bonus and penalty dice lines; Luck offer text |
| `fx17d2_` | 21 | `apps/discord_bot/play/wounds/hit_resistance.py`, `cocbot/campaigns/sanity_bouts.py`, `cocbot/pulp/insane_failures.py` and 7 more | insane talent failures: phobias, languages, damage |
| `fx17w_` | 9 | `apps/discord_bot/play/sanity/psychoanalysis_views.py`, `cocbot/campaigns/keeper_sheet.py`, `apps/discord_bot/keeper/party_views.py` and 7 more | Psychoanalysis by months |
| `fx17x_` | 2 | `apps/discord_bot/keeper/history_posts.py`, `cocbot/pulp/insane_failures.py` | failed talent injuries that block Luck |
| `fx17y_` | 6 | `cocbot/occupations/service.py`, `apps/discord_bot/keeper/history_posts.py`, `apps/discord_bot/play/sanity/belief_views.py` and 4 more | belief at encounters and on import |
| `fx17z_` | 14 | `cocbot/pulp/runs.py`, `apps/discord_bot/play/combat/damage_text.py`, `apps/discord_bot/play/combat/combat_result.py` and 1 more | augmented runs: grades, malfunctions |
| `fx18a_` | 15 | `apps/discord_bot/play/combat/damage_text.py`, `apps/discord_bot/play/rolls/check_command.py`, `cocbot/combat_sets.py` and 1 more | automatic fire: volleys, bullets, gaps |
| `fx18f1_` | 10 | `apps/discord_bot/play/combat/damage_text.py`, `apps/discord_bot/play/combat/apply_views.py`, `cocbot/combat_apply.py` and 4 more | applying damage: dead targets, changed hits |
| `fx18f2_` | 3 | `apps/discord_bot/play/sanity/game_day_views.py`, `apps/discord_bot/play/sanity/psychoanalysis_views.py`, `cocbot/campaigns/wounds.py` | Keeper halving insanity time; late Medicine |
| `fx18f3_` | 5 | `apps/discord_bot/keeper/adjust_commands.py`, `cocbot/ui/quick_adjust_text.py` | MP shortfall paid in HP; bouts at a change |
| `fx18f4_` | 6 | `apps/discord_bot/play/sanity/table_views.py`, `apps/discord_bot/play/rolls/psychic_costs.py`, `cocbot/campaigns/service.py` and 2 more | MP costs still unpaid; bouts at a table roll |
| `fx18f5_` | 1 | `cocbot/combat_ammo.py` | no ammunition count on the sheet |
| `fx18g_` | 2 | `apps/discord_bot/play/combat/damage_text.py`, `cocbot/rolls/history.py` | unpaid MP cost; killing blow at 0 HP |
| `fx18k_` | 7 | `apps/discord_bot/play/combat/damage_text.py`, `cocbot/campaigns/carried.py`, `apps/discord_bot/play/rolls/check_command.py` and 2 more | carried marks on the PDF and on import; point-blank |
| `fx18p_` | 17 | `apps/discord_bot/play/wounds/hit_resistance.py`, `apps/discord_bot/keeper/adjust_commands.py`, `apps/discord_bot/play/combat/ammo_views.py` and 12 more | Battered offers, refills, opposed CON costs |
| `fx18q_` | 13 | `apps/discord_bot/play/sanity/belief_views.py`, `apps/discord_bot/keeper/history_posts.py`, `cocbot/campaigns/belief.py` and 5 more | belief conversion and Psychoanalysis after Luck |
| `fx18r_` | 5 | `cocbot/ui/sanity_loss_text.py`, `apps/discord_bot/play/sanity/bout_gate.py`, `apps/discord_bot/sheet/sheet_pdf_command.py` and 1 more | Mythos Hardened halving a loss |
| `fx18s_` | 3 | `cocbot/pulp/psychic.py`, `apps/discord_bot/play/rolls/check_command.py`, `apps/discord_bot/play/rolls/psychic_costs.py` | `/check` subject help; Psychic Power choice |
| `fx18t_` | 3 | `apps/discord_bot/play/combat/apply_views.py`, `cocbot/combat_skill.py` | attacker and target words; burst-only weapons |
| `fx18u_` | 24 | `cocbot/weapon_list.py`, `apps/discord_bot/creation/choices_form.py`, `apps/discord_bot/creation/choices_views.py` and 5 more | special weapons in the weapons list; one-skill group text |
| `fx18v_` | 21 | `apps/discord_bot/play/rolls/improvement_views.py`, `cocbot/rolls/luck_pow.py`, `cocbot/campaigns/self_help.py` and 5 more | psychic power notes (`fx18v_<skill>`); POW gain from Luck |
| `fx18w_` | 25 | `apps/discord_bot/play/wounds/zero_hit.py`, `apps/discord_bot/play/sanity/table_views.py`, `apps/discord_bot/play/combat/damage_text.py` and 22 more | killing blow or ignore at 0 HP; looks bonus die; insane understanding |
| `fx18x_` | 19 | `apps/discord_bot/play/combat/damage_views.py`, `cocbot/combat_apply.py`, `cocbot/combat_damage.py` and 4 more | NPC damage form |
| `fx18y_` | 203 | `cocbot/campaigns/sanity_bouts.py`, `cocbot/pulp/data.py` | phobia, mania and bout table entries, English and Chinese (`fx18y_<table>_<roll>`) |
| `fx18z_` | 21 | `apps/discord_bot/keeper/keeper_views.py`, `apps/discord_bot/play/sanity/game_day_views.py`, `cocbot/campaigns/keeper_talents.py` and 13 more | temporary insanity end and Keeper talent changes |
| `fx2_` | 6 | `cocbot/campaigns/service.py`, `apps/discord_bot/creation/choices_views.py`, `apps/discord_bot/play/sanity/sanity_loss_views.py` and 2 more | revert messages; newer or older pages |
| `fx3_` | 5 | `apps/discord_bot/play/sanity/sanity_news.py`, `cocbot/campaigns/service.py`, `apps/discord_bot/keeper/keeper_cog.py` | Mythos gains that no revert undoes; Sanity day lines |
| `fxc_` | 1 | `cocbot/campaigns/questions.py` | a form replaced by a newer one |
| `fxca_` | 3 | `apps/discord_bot/keeper/magic_point_shortfall.py`, `cocbot/campaigns/questions.py`, `cocbot/rolls/history.py` and 1 more | MP costs and hits on someone already Dead |
| `fxcb_` | 5 | `apps/discord_bot/play/wounds/fatal_first_aid.py`, `cocbot/campaigns/questions.py`, `apps/discord_bot/play/wounds/zero_hit.py` | Keeper rulings on an injury that changed |
| `fxcc_` | 4 | `apps/discord_bot/recovery/question_recovery.py`, `apps/discord_bot/campaigns/campaign_confirmations.py`, `apps/discord_bot/keeper/keeper_views.py` and 5 more | Keeper Console forms that changed or expired |
| `fxcd_` | 1 | `cocbot/ui/sheet_changes.py` | the 'by' name on a delivered sheet change |
| `fxclp_` | 3 | `apps/discord_bot/keeper/keeper_cog.py`, `cocbot/pulp/states.py`, `cocbot/pulp/table_changes.py` | CON 0 death; Pulp-only rule switches |
| `fxcls_` | 5 | `apps/discord_bot/play/wounds/heal_views.py`, `cocbot/pulp/judged.py`, `cocbot/pulp/luck_preview.py` | Medicine once per game day |
| `group_` | 11 | `apps/discord_bot/creation/choices_views.py`, `apps/discord_bot/creation/choices_form.py`, `cocbot/occupations/choices.py` and 1 more | creation: occupation skill groups |
| `ha_` | 53 | `apps/discord_bot/creation/campaign_choice_views.py`, `cocbot/occupations/rules.py`, `apps/discord_bot/creation/pulp_steps.py` and 18 more | campaign rules for heroes at creation; creation warnings |
| `hb_` | 9 | `apps/discord_bot/creation/occupation_views.py`, `cocbot/occupations/catalogue.py` | homebrew occupations |
| `hc_` | 17 | `apps/discord_bot/creation/pulp_talent_choice.py`, `cocbot/pulp/talents.py`, `apps/discord_bot/creation/pulp_creation_views.py` and 3 more | choices a talent needs (which skill, which power) |
| `help_` | 19 | `apps/discord_bot/coc_commands.py`, `apps/im_bot/commands.py`, `engine/text/neutral.py` and 1 more | `/help`: the guide's sections, the Keeper's for a Keeper alone |
| `hint_` | 10 | `apps/discord_bot/creation/experience_views.py`, `apps/discord_bot/keeper/keeper_views.py`, `apps/discord_bot/creation/characteristic_methods.py` and 5 more | one-line hints under form fields (shown when the field is wrapped in a Label) |
| `history_` | 19 | `apps/discord_bot/keeper/history_notes.py`, `apps/discord_bot/keeper/history_posts.py`, `engine/text/neutral.py` and 1 more | (not described) |
| `in_` | 18 | `apps/discord_bot/play/sanity/sanity_loss_views.py`, `apps/discord_bot/play/sanity/sanity_news.py`, `cocbot/ui/sanity_loss_text.py` and 4 more | creatures an investigator is used to; joining while in a campaign |
| `interest_` | 9 | `apps/discord_bot/creation/allocation_views.py` | creation: personal interest points |
| `kit_` | 10 | `engine/text/neutral.py`, `engine/discord/bot.py` | start-up checks for the test bot's settings |
| `kp_` | 51 | `apps/discord_bot/keeper/keeper_views.py`, `apps/discord_bot/keeper/roster_views.py`, `cocbot/ui/keeper_text.py` and 23 more | Keeper Console: roster, buttons, roles (`kp_role_*`) |
| `ks_` | 9 | `apps/discord_bot/keeper/sheet_and_check.py`, `cocbot/campaigns/concealed.py`, `apps/discord_bot/keeper/party_views.py` | Keeper's concealed checks (`ks_history` is stored) |
| `list_` | 9 | `cocbot/ui/sheet_text.py`, `apps/discord_bot/sheet/sheet_view.py`, `cocbot/sheet/editor.py` | investigator list filters, numbers and creation status |
| `lk_` | 13 | `cocbot/ui/luck_text.py`, `apps/discord_bot/play/luck/pulp_views.py`, `apps/discord_bot/play/luck/pulp_cog.py` and 2 more | standard 7e Luck recovery |
| `lp2_` | 14 | `apps/discord_bot/sheet/sheet_pdf_command.py`, `apps/discord_bot/sheet/editor_fields.py`, `cocbot/characters/sheet_edit.py` and 1 more | sheet PDF: blank fields, starting Luck |
| `luck_` | 25 | `cocbot/rolls/rules.py`, `apps/discord_bot/play/rolls/luck_offers.py`, `apps/discord_bot/recovery/roll_controls.py` and 11 more | spending Luck on a roll |
| `lvl_` | 6 | `apps/discord_bot/play/rolls/luck_offers.py`, `apps/discord_bot/play/combat/damage_text.py`, `apps/discord_bot/play/wounds/rest_recovery_views.py` and 7 more | success level names (`lvl_<SuccessLevel name>`) |
| `nav_` | 5 | `apps/discord_bot/creation/pulp_creation_views.py`, `apps/discord_bot/creation/creation_views.py`, `apps/discord_bot/creation/points_views.py` | creation: navigation tabs |
| `nb_` | 19 | `apps/discord_bot/play/wounds/heal_views.py`, `cocbot/pulp/psychic.py`, `apps/discord_bot/play/rolls/luck_offers.py` and 25 more | Pulp next steps after a roll: fumbles, Sanity, healing |
| `not_` | 7 | `cocbot/characters/service.py`, `cocbot/campaigns/roster.py`, `cocbot/campaigns/questions.py` and 24 more | 'not ...' refusals in creation and campaigns |
| `np_` | 15 | `apps/discord_bot/play/rolls/psychic_costs.py`, `cocbot/pulp/psychic.py`, `cocbot/rolls/history.py` | paying a magic-point cost |
| `nt_` | 41 | `apps/discord_bot/play/sanity/table_views.py`, `cocbot/ui/table_text.py`, `cocbot/pulp/table_changes.py` and 7 more | next-step buttons and units after a table roll |
| `occ_` | 8 | `apps/discord_bot/creation/occupation_views.py`, `cocbot/occupations/rules.py`, `apps/discord_bot/creation/review_views.py` and 1 more | creation: occupation points and search |
| `opposed_` | 7 | `apps/discord_bot/play/rolls/comparisons.py`, `apps/discord_bot/recovery/contest_ids.py`, `apps/discord_bot/play/combat/combat_luck_views.py` and 3 more | opposed rolls after a restart: recovered controls and their refusals |
| `ou_` | 48 | `apps/discord_bot/creation/occupation_views.py` | creation: the occupation browser |
| `pc_` | 143 | `apps/discord_bot/creation/pulp_creation_views.py`, `apps/discord_bot/creation/pulp_steps.py`, `apps/discord_bot/creation/pulp_options.py` and 17 more | Pulp hero creation: archetypes, talents, sheet |
| `pdfx_` | 8 | `cocbot/export/sheet_pdf.py`, `apps/discord_bot/sheet/sheet_pdf_command.py` | sheet PDF: what did not fit |
| `picker_` | 11 | `apps/discord_bot/creation/skill_picker_views.py`, `apps/discord_bot/creation/allocation_views.py`, `apps/discord_bot/sheet/editor_fields.py` and 2 more | creation: the skill picker |
| `po_` | 25 | `cocbot/rolls/opposed.py`, `cocbot/ui/opposed_text.py`, `apps/discord_bot/play/rolls/contest.py` and 5 more | opposed rolls |
| `points_` | 6 | `apps/discord_bot/creation/points_box.py`, `cocbot/occupations/rules.py`, `apps/discord_bot/creation/points_views.py` and 2 more | (not described) |
| `pp_` | 162 | `cocbot/ui/talent_text.py`, `cocbot/ui/luck_text.py`, `cocbot/ui/roll_talent_text.py` and 20 more | Pulp play: Luck spends, talents, healing, rules, reference |
| `ps_` | 24 | `apps/discord_bot/play/rolls/psychic_costs.py`, `cocbot/rolls/history.py`, `cocbot/pulp/psychic.py` | psychic powers' CON cost |
| `pts_` | 56 | `apps/discord_bot/creation/points_views.py`, `apps/discord_bot/creation/points_box.py`, `cocbot/combat_apply.py` and 3 more | creation: the points screen (`pts_<kind>_<pool>`) |
| `pulp_` | 27 | `cocbot/pulp/luck_preview.py`, `cocbot/pulp/service.py`, `cocbot/pulp/table_results.py` and 33 more | Pulp service refusals |
| `push_` | 19 | `cocbot/rolls/push.py`, `cocbot/rolls/offers.py`, `cocbot/ui/roll_text.py` and 7 more | pushing a roll |
| `qa_` | 8 | `cocbot/campaigns/quick_adjust.py`, `apps/discord_bot/keeper/adjust_commands.py`, `cocbot/ui/quick_adjust_text.py` and 5 more | `/adjust` quick changes |
| `rd_` | 6 | `engine/rolling/expression.py`, `engine/text/neutral.py`, `cocbot/campaigns/checks.py` and 1 more | `/roll` dice expressions |
| `reconcile_` | 7 | `apps/discord_bot/creation/review_views.py`, `cocbot/occupations/allocation.py`, `cocbot/characters/experience.py` and 3 more | creation: hand-entered values to convert or discard |
| `refuse_` | 6 | `engine/text/neutral.py`, `engine/text/refusals.py` | shared refusal words: who may press (the GM's word overridden by the game) |
| `rejoin_` | 58 | `cocbot/campaigns/rejoin.py`, `apps/discord_bot/campaigns/rejoin.py`, `cocbot/campaigns/questions.py` and 2 more | a return to the same campaign: what was left out, and a wound prompt asked again |
| `rep_` | 48 | `cocbot/report_context.py`, `engine/text/neutral.py`, `cocbot/bug_reports.py` and 1 more | `/report` bug reports and the reports script |
| `roll_` | 9 | `cocbot/ui/roll_text.py`, `cocbot/rolls/service.py`, `cocbot/campaigns/questions.py` and 17 more | roll posts: required difficulty, Luck line |
| `rolls_` | 27 | `cocbot/ui/roll_text.py`, `cocbot/rolls/history.py` | `/rolls`: the roll list and one roll's detail |
| `rs3_` | 36 | `cocbot/campaigns/sanity_loss.py`, `apps/discord_bot/play/sanity/sanity_reduce_views.py`, `cocbot/ui/sanity_loss_text.py` and 13 more | Sanity loss rolls and their Keeper buttons |
| `rt_` | 26 | `cocbot/pulp/roll_talent_service.py`, `cocbot/ui/roll_talent_text.py`, `cocbot/ui/roll_text.py` and 3 more | talents applied to a roll |
| `rules_` | 17 | `cocbot/campaigns/rules.py`, `cocbot/ui/keeper_text.py`, `cocbot/ui/pulp_text.py` and 2 more | campaign rule settings and their summary |
| `s1_` | 34 | `cocbot/pulp/condition_text.py`, `apps/discord_bot/play/wounds/wound_followups.py`, `apps/discord_bot/play/wounds/wound_views.py` and 13 more | Pulp states: dying, dead, unconscious (`s1_state_*`) |
| `s2_` | 44 | `apps/discord_bot/play/sanity/sanity_news.py`, `apps/discord_bot/play/sanity/sanity_day_views.py`, `cocbot/campaigns/sanity_int.py` and 15 more | Sanity by game day; insanity conditions (`s2_cond_*`) |
| `s3_` | 85 | `apps/discord_bot/play/wounds/rest_recovery_views.py`, `cocbot/pulp/states_std.py`, `apps/discord_bot/play/wounds/wound_views.py` and 11 more | standard 7e wounds: Major Wound, stabilised, rest, recovery |
| `sanity_` | 10 | `apps/discord_bot/play/sanity/sanity_news.py`, `apps/discord_bot/play/sanity/sanity_reduce_views.py`, `apps/discord_bot/play/sanity/insane_talent_draw.py` and 1 more | Sanity posts: corrections, a reopened Resilient choice, a drawn talent, a revert from before a return |
| `screen_` | 23 | `apps/discord_bot/recovery/screen_recovery.py`, `apps/discord_bot/recovery/question_recovery.py`, `apps/discord_bot/recovery/sheet_ids.py` and 15 more | dead creation, editor and Console controls: how to reopen the screen |
| `section_` | 11 | `cocbot/sheet/sections.py`, `cocbot/combat_ammo.py`, `apps/discord_bot/sheet/editor.py` and 4 more | investigator sections, gear list and talent choices |
| `sfb_` | 12 | `apps/discord_bot/keeper/adjust_commands.py`, `apps/discord_bot/keeper/keeper_cog.py`, `apps/discord_bot/play/combat/damage_text.py` and 6 more | short button and footer text: quiet changes, Tough Guy targets |
| `sheet_` | 49 | `cocbot/ui/sheet_text.py`, `apps/discord_bot/sheet/editor.py`, `cocbot/ui/sheet_changes.py` and 12 more | character sheet embed, backstory and key connection in History |
| `skill_` | 8 | `cocbot/characters/service.py`, `cocbot/export/sheet_pdf.py`, `apps/discord_bot/sheet/characters_cog.py` and 7 more | skill value refusals |
| `sp_` | 15 | `apps/discord_bot/sheet/sheet_pdf_command.py`, `apps/discord_bot/creation/points_views.py`, `apps/discord_bot/creation/review_views.py` | skill picker and sheet PDF notes |
| `spec_` | 35 | `cocbot/specializations.py`, `apps/discord_bot/creation/specialization_views.py`, `apps/discord_bot/creation/archetype_points_views.py` and 6 more | specializations (Language, Art/Craft...) |
| `step_` | 5 | `cocbot/ui/creation_text.py` | creation: step names |
| `survival_` | 7 | `apps/discord_bot/creation/specialization_views.py`, `apps/discord_bot/creation/choices_form.py`, `apps/discord_bot/creation/archetype_points_views.py` and 4 more | (not described) |
| `sw_` | 344 | `apps/discord_bot/play/combat/damage_text.py`, `apps/discord_bot/creation/characteristic_methods.py`, `apps/discord_bot/play/rolls/improvement_views.py` and 79 more | lanes `sw_c` combat, `sw_d` damage, `sw_k` Keeper, `sw_o` occupation, `sw_p` player sheet, `sw_s` Sanity, `sw_w` wounds and judged rolls |
| `tag_` | 6 | `apps/discord_bot/creation/point_forms.py`, `cocbot/ui/creation_text.py` | occupation tags (classic, modern, homebrew) |
| `talent_` | 7 | `cocbot/pulp/talents.py`, `apps/discord_bot/play/sanity/insane_talent_draw.py`, `cocbot/pulp/hero_creation.py` and 8 more | talent refusals |
| `tg_` | 6 | `apps/discord_bot/play/combat/soak_views.py` | Tough Guy damage form |
| `tk_` | 29 | `apps/discord_bot/play/rolls/keeper_pick_views.py`, `cocbot/rolls/check_run.py`, `cocbot/ui/pulp_text.py` and 4 more | talent requests to the Keeper; who picks an effect |
| `tr1_` | 24 | `apps/discord_bot/play/combat/combat_result.py`, `apps/discord_bot/play/combat/damage_text.py`, `cocbot/ui/opposed_text.py` and 10 more | after-roll hints: ticks, Luck window, NPC attacks, insane talents |
| `tr2_` | 34 | `apps/discord_bot/play/wounds/rest_recovery_views.py`, `apps/discord_bot/play/sanity/game_day_views.py`, `apps/discord_bot/play/rolls/improvement_views.py` and 14 more | Sanity loss after a revert; temporary insanity; day rows |
| `tr3_` | 31 | `apps/discord_bot/keeper/adjust_commands.py`, `apps/discord_bot/keeper/keeper_views.py`, `apps/discord_bot/recovery/dead_buttons.py` and 16 more | short help text: footers, `/adjust` confirm (`tr3_adjust_*`), restart hint |
| `u1_` | 29 | `cocbot/ui/creation_text.py`, `apps/discord_bot/creation/creation_display.py`, `apps/discord_bot/creation/archetype_points_views.py` and 6 more | creation: step counter, money, skill rows |
| `u5_` | 57 | `apps/discord_bot/creation/review_views.py`, `apps/discord_bot/creation/creation_display.py`, `cocbot/export/sheet_import.py` | creation review: what stops Finish and how to fix it |
| `un_` | 31 | `cocbot/characters/collection.py`, `apps/discord_bot/campaigns/campaign_confirmations.py`, `apps/discord_bot/keeper/roster_views.py` and 15 more | joining and leaving campaigns: posts and refusals |
| `warn_` | 13 | `cocbot/occupations/service.py`, `cocbot/occupations/rules.py`, `apps/discord_bot/creation/review_views.py` and 2 more | creation warnings kept as Keeper notes |
| `wl_` | 63 | `apps/discord_bot/keeper/history_notes.py`, `cocbot/ui/keeper_text.py`, `apps/discord_bot/play/combat/damage_offers.py` and 3 more | Keeper Console waiting list (`wl_<question kind>`) |
| `wn_` | 22 | `cocbot/pulp/spend_warnings.py`, `apps/discord_bot/play/rolls/psychic_costs.py`, `cocbot/ui/talent_text.py` | Pulp spend warnings: no matching roll found |
| `xp_` | 66 | `apps/discord_bot/creation/experience_views.py`, `cocbot/characters/experience.py`, `apps/discord_bot/creation/review_views.py` and 7 more | experience packages |
| other | 187 | `cocbot/campaigns/roster.py`, `cocbot/ui/creation_text.py`, `apps/discord_bot/creation/review_views.py` and 93 more | plain-word families of fewer than 5 keys: `adjust`, `allocate`, `already`, `animal`, `arch`, `archetype`, `assistant`, `base`, `basic`, `below`, `bio`, `budget`, `budgets`, `campaign`, `cannot`, `change`, `changed`, `channel`, `check`, `choices`, `choose`, `con`, `condition`, `confirm`, `control`, `convert`, `core`, `credit`, `ct`, `damage`, `dead`, `delete`, `development`, `diff`, `difficulty`, `enter`, `event`, `f`, `field`, `finish`, `first`, `footer`, `hr`, `int`, `join`, `jr`, `keeper`, `keepers`, `kv`, `lang`, `low`, `manual`, `modal`, `mythos`, `no`, `note`, `occupation`, `over`, `own`, `panel`, `party`, `pick`, `picks`, `primary`, `psychoanalysis`, `reason`, `reconciled`, `remaining`, `remove`, `reply`, `request`, `res`, `resource`, `restore`, `result`, `revert`, `review`, `ruleset`, `set`, `sfa`, `sfc`, `sheets`, `shot`, `slot`, `stat`, `table`, `talents`, `understanding`, `unknown`, `unspent`, `user` |

4597 keys in 280 families; 189 rows of their own, 91 merged into other.

`engine/text/variant_text.py::readable_variants` expands the fields named in `cocbot/coc.py::RULESET_PARAMS` using the selected game’s variants, both in campaign notes and in `engine/discord/replies.py::error_text`.

## Keys built from stored values

These keys are built at run time from a value read from the database, so a search for the literal key finds
nothing, and the stored value must keep matching a key. "Guarded" means the code tests the value or catches the
missing key; an unguarded one crashes its screen when the key is missing.

| Key or prefix | Built from | Where | Guarded |
|---|---|---|---|
| `ev_<kind>` | `campaign_events.kind` | `cocbot/ui/keeper_text.py::event_line` | yes: falls back to `ev_other` |
| the kind itself: `sheet_story`, `sheet_key_connection`, `understanding_used`, `luck_pow_gain`, `psychoanalysis_luck`, `first_aid_died`, `first_aid_spared` | `campaign_events.kind` is the key | `cocbot/ui/keeper_text.py::event_line` | no |
| `b1_box_<box>` | story box keys in History rows, in `sheet_outbox.detail`, and `investigators.key_connection` | `cocbot/ui/keeper_text.py::event_line`, `cocbot/ui/sheet_changes.py::_part`, `cocbot/ui/sheet_rest_text.py::backstory_page` | no |
| `fx18w_kill`, `fx18w_ignore` | `hp_hit.old_value` | `cocbot/ui/keeper_text.py::event_line` | yes: only those two values |
| `s1_ev_dying_<value>` | `dying_roll.new_value` | `cocbot/ui/keeper_text.py::event_line` | yes: `held` or `died` |
| `s1_dying_roll_<outcome>` | the dying roll's stored outcome | `apps/discord_bot/play/rolls/after_roll.py::result_lines` | no (`stale` is handled first) |
| `s1_state_*`, `s3_state_*`, `s2_cond_<bot_key>` | `campaign_conditions.state_key`, `bot_key` | `cocbot/pulp/condition_text.py::condition_name` | yes: membership test, else the label |
| `fx18y_<table>_<roll>` | a stored condition label matched against the bout table entries | `cocbot/campaigns/sanity_bouts.py::explained_condition` | yes: lookup with a default |
| `wl_<question kind>` (dots become `_`) | `questions.kind` | `cocbot/ui/keeper_text.py::waiting_feed` | yes (`waiting_unknown`) |
| `con1d_<field>` | `sheet_outbox.field` | `cocbot/ui/sheet_changes.py::_part` | no |
| `res_<field>` | `sheet_outbox.field`, `campaign_events.field` | `cocbot/ui/sheet_changes.py::_part`, `cocbot/ui/keeper_text.py::resource_name` | yes: only for `hp`, `mp`, `san`, `luck` |
| `sw_k_kc_f_<field>` | `sheet_outbox.field` for derived values | `cocbot/ui/sheet_changes.py::_part` | yes: only for `DERIVED` |
| `lvl_<NAME>` | `SuccessLevel` member names in `roll_events.new_level` and `combat_damage.detail_json` | `cocbot/ui/roll_text.py::detail_fields`, `apps/discord_bot/play/combat/damage_text.py::_volley_line`, `apps/discord_bot/play/combat/combat_luck_views.py::_row_label` | no |
| `diff_<difficulty>` | `rolls.difficulty`, a question's `data.difficulty`, `combat_damage.detail_json` | `cocbot/ui/roll_text.py::difficulty_name`, `apps/discord_bot/keeper/party_prompts.py::_how`, `apps/discord_bot/play/combat/damage_text.py::_volley_line` | CHECK-bounded |
| `fx18v_<skill>` | `rolls.subject_key` | `apps/discord_bot/play/rolls/psychic_costs.py::psychic_warnings` | yes: only psychic skills |
| `sw_w_how_*`, `sw_w_undone_*`, `sw_w_failed_*`, `sw_w_held_*` | `judged_roll` and `judged_undone` events | `apps/discord_bot/play/rolls/after_roll.py::judged_lines`, `apps/discord_bot/play/rolls/judged_undo.py::undone_code` | no |
| `rules_fumble_<mode>`, `tk_rules_pick_<who>` | `rules_json` fields | `cocbot/ui/keeper_text.py::_rules_core`, `cocbot/ui/pulp_text.py::rules_pulp_summary` | yes: validated when the rules load |
| `kp_role_<role>` | `campaign_members.role` | `cocbot/ui/keeper_text.py::role_name` | CHECK-bounded |
| `rep_<status>` | `bug_reports.status` | `scripts/reports.py::main` | CHECK-bounded |
| `fx13c_off_*`, `sw_c_db_*`, `sw_c_fam_*`, `sw_c_src_db_*`, `sw_c_src_imp_*`, `cb_share_*` | `combat_damage.detail_json` | `apps/discord_bot/play/combat/damage_text.py::_damage_lines`, `apps/discord_bot/play/combat/damage_text.py::assumed_line`, `apps/discord_bot/play/combat/damage_text.py::_notes` | no |
| `pp_heal_<heal_kind>` | `PulpActionResult.heal_kind`, stored in `pulp_events.detail_json` | `cocbot/ui/wound_text.py::heal_text` | no |
| `pp_apply_<effect>` | `roll_talents.effect` | `cocbot/ui/talent_text.py::_apply_text`, `cocbot/ui/roll_talent_text.py`, `cocbot/ui/pulp_text.py::roll_event_detail` | CHECK-bounded |
| `pp_talent_kind_<kind>` | `investigator_talents.kind`, `keeper_talent_changes.kind` | `cocbot/ui/talent_text.py::talent_change_text` | CHECK-bounded |
| `b16r_tag_<mode>`, `b16r_luck_<mode>` | `roll_combined.mode` | `cocbot/rolls/combined.py::tag`, `cocbot/ui/roll_text.py::luck_prompt` | CHECK-bounded |
| any key | stored message JSON (`creation_notes`, imported-sheet notes, `concealed_roll`) | `engine/text/i18n.py::decode_msgs` | yes: the stored English text |

Some families are also built from live values or data files, not from stored rows, for example
`pts_<kind>_<pool>` (`apps/discord_bot/creation/points_box.py::pool_code`), the `b16t_` lines of insane runs
(`cocbot/pulp/runs.py::lines`) and `fx_y_amnesia_std_<table>` (`cocbot/ui/table_text.py::table_text`). A literal
search misses those too, but renaming them only needs the builder changed with them. This list is not exhaustive:
before deleting a key that a search does not find, look for an f-string or a `+` that starts with its prefix.
