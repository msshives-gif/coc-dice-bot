"""English words for typed sheets and checks. The installation supplies the tables."""

from engine.text.neutral import FORM_MESSAGES, STANDALONE_WAITING, TABLE_UTILITIES
from eotebot.catalogue_campaigns import CAMPAIGNS
from eotebot.catalogue_creation import CREATION
from eotebot.catalogue_progress import PROGRESS

from eotebot.catalogue_fights import FIGHTS
from eotebot.catalogue_recovery import RECOVERY

NOTICE = ("Unofficial Star Wars fan tool. No affiliation with or endorsement from "
          "Fantasy Flight Games, Edge Studio or Lucasfilm.")
OBLIGATION = ("The GM checks Obligation before each session. Apply any temporary strain threshold "
              "reduction by hand and restore the original after the session.")

ENGLISH = {
    **STANDALONE_WAITING, **TABLE_UTILITIES, **FIGHTS, **RECOVERY, **PROGRESS, **CREATION,
    "numbered_help": TABLE_UTILITIES["utility_help"] + "\nFor recorded symbol dice use /test subject:Cloud pool:2 <die name>.",
    "retire_target": "On #{number} the hit or injury stays with the target’s owner and the GM.",
    "retire_buyer": "optional critical purchase on #{number}. The hit or injury stays with the target’s owner and the GM.",
    "retire_part_hit": "unapplied hit",
    "retire_part_injury": "unapplied injury (part {part})",
    "away_purchase": "optional critical purchase (original deadline still applies)",
    "away_healing": "unapplied healing",
    "away_roll": "Off the waiting list while away · {work}. The owner can still use `/rolls number:{number}` in <#{channel}>.",
    "retire_part_buy": "no further critical purchases against this target",
    "retire_fight": "hit and injury choices on #{number} ({choices})",
    "retired_fight_archived": "Open effects closed because the target’s sheet was archived.",
    "retired_fight_deleted": "Open effects closed because the target’s sheet was deleted.",
    "retired_fight_buy_archived": "Critical purchase closed because the attacker’s sheet was archived.",
    "retired_fight_buy_deleted": "Critical purchase closed because the attacker’s sheet was deleted.",
    "retire_healing": "healing on #{number} (no treatment applied)",
    "give_hold": "Destiny reservation. {action}",
    **CAMPAIGNS,
    **FORM_MESSAGES,
    "pdf_help": "Use /pdf export for your draft or finished character. Give a sheet number to choose one. "
                "GMs can use /gm pdf for active participants they can read with /gm sheet. Personal notes stay off the PDF. "
                "Check the editable fields if the print is small. Weapons, injuries, history and campaign links stay in Discord.",
    "pdf_import_help": "Use /pdf import with a filled copy to make a new draft. Keep the original form structure. "
                       "Mark ranks from the left without gaps. Use Y or N for career status. The optional number "
                       "after it preserves list order. Review the report and Edit before Finish. "
                       "Discord may retain uploads.",
    "pdf_missing": "Ask the operator to check {file} in {folder}, the field map and the PDF library.",
    "pdf_bad_map": "Ask the operator to correct sheet_forms.{kind} in {file} in {folder} against this catalogue.",
    "pdf_bad_value": "Check {box}. Use a valid check mark or readable text up to {limit} characters.",
    "pdf_busy": "This PDF request is busy. Try again shortly.",
    "pdf_waiting": "Your export is waiting for a free PDF worker.",
    "pdf_select": "Choose one of your characters with /pdf export sheet: or find its number with /sheet.",
    "pdf_size": "Attach a filled PDF no larger than 8 MiB.",
    "pdf_wrong": "Attach an unencrypted copy of the installed character form with the original editable boxes.",
    "pdf_fetch": "The attachment download failed. Please attach the PDF again.",
    "pdf_changed": "The character changed during export. Request a fresh copy.",
    "pdf_ready": "Private character PDF · {name}\nPersonal notes are excluded.",
    "pdf_note": "• {field} · {reason} {value}",
    "pdf_excluded": "Not taken · unsupported control",
    "pdf_control": "Not taken · unsupported control character",
    "pdf_soak_label": "Soak",
    "pdf_checked": "Checked",
    "pdf_history": "Weapons, injuries, experience, credits, gear, talents, history, signed changes, completion status and campaign membership",
    "pdf_local": "Stay in Discord. An import always creates a new draft.",
    "pdf_hidden": "Omitted · depends on a result you cannot read",
    "pdf_invalid": "Not taken · check the format or limits in Edit",
    "pdf_wounds": "Not taken · enter a threshold and keep wounds within twice that number",
    "pdf_soak": "Not taken · enter the total including the base, or +extra on a draft without a base",
    "pdf_skill": "Row not taken · use Y or N with optional order and mark ranks from the left without gaps",
    "pdf_in_notes": "Saved in personal notes under this heading",
    "pdf_no_room": "Not taken · no matching entry or no space in notes",
    "pdf_created": "Made draft #{sheet}. Discord-only records such as weapons, gear and credits are not imported. "
                   "Text from other boxes is copied into personal notes as listed below. Check Edit before Finish.\n{notes}",
    "cmd_answer": "Answer a competitive check using its original difficulty.",
    "opt_contest": "Open contest number shown on the invitation.",
    "opt_against": "Pick an opposing sheet and skill, type NPC ratings like 3 1, or choose competitive (com).",
    "opt_secret_against": "Pick an opposing sheet and skill or type NPC ratings like 3 1.",
    "opt_helper": "Choose one finished sheet to help with your skill.",
    "against_level": "For an opposed check drop difficulty. For a fixed level drop against.",
    "against_pool": "Drop difficulty and challenge dice from pool or omit against.",
    "against_input": "Choose a sheet and skill in against, type two numbers (1–6 and 0–5), or use competitive (com) on /test.",
    "against_target": "Drop target or use the same sheet as the opponent.",
    "against_cast": "Choose a finished opponent in this campaign’s cast. Check /campaign info and start again.",
    "against_campaign": "Use your cast sheet here or a GM’s typed pool to name a cast opponent. For an NPC type two ratings.",
    "against_self": "Choose a different character to oppose you.",
    "against_npc": "NPC opposition · characteristic {score} · rank {rank}",
    "against_sheet": "Opposed by {name} · {skill} · characteristic {score} · rank {rank}",
    "against_basis": "{stat} {score} · rank {rank}",
    "why_opponent": "Opposition",
    "help_self": "Choose a helper other than the sheet making the check.",
    "help_cast": "Choose a finished helper from this campaign’s cast and roll on a cast sheet. See /campaign info.",
    "help_live_sheet": "Choose a live helper. The owner can restore an archived sheet from /sheet.",
    "help_owner": "Outside a campaign, choose a second sheet you own. See /sheet.",
    "help_draft_sheet": "Finish the helper in /sheet or choose another finished sheet.",
    "help_other": "Choose different sheets for your opponent and helper or drop helper.",
    "help_skill": "For assistance drop pool and select a sheet skill. For a typed pool drop helper.",
    "help_action": "Helper {name} · characteristic {score} · rank {rank} · {effect}. Agree the helper’s action at the table.",
    "help_stat": "Use the helper’s characteristic",
    "help_rank": "Use the helper’s rank",
    "help_choice": "Drop the first word in adjustments. Choose a helper rating only when both are higher.",
    "help_both": "Other pairing · characteristic {score} and rank {rank}. To choose the helper’s rating, start adjustments with characteristic (cha) or rank (ran).",
    "help_boost": "Unskilled help adds one boost",
    "match_field": "Finished sheet number",
    "match_unlinked": "The campaign ended or moved. Start another competition in a linked channel.",
    "match_missing": "Choose an invitation here with /answer, or use its original channel.",
    "match_button": "Answer competition",
    "match_any": "Competitive · anyone else here",
    "match_choice": "Competitive · {name} #{n}",
    "match_public": "Competitive checks are public. Use /test with a sheet or drop against.",
    "match_skill": "For a competition use a sheet skill and difficulty. Drop pool or drop against.",
    "match_sheet": "Use the invited sheet #{n} or omit sheet on /answer.",
    "match_gone": "The invited sheet is outside the active cast. The GM can invite its owner to rejoin "
                  "with that sheet. If the campaign ended or the sheet is gone, start a new competition with /test.",
    "match_level": "Omit difficulty on /answer. The opening check sets it.",
    "match_changed": "The opening difficulty has changed in the tables. Start a new competition with /test.",
    "match_start": "Opening difficulty · answer window {minutes} minutes.",
    "match_named": "Only the owner of {name} may answer with that sheet.",
    "match_join": "Answering competition #{n} at its opening level.",
    "match_title": "Competition #{n} · successes / triumphs / advantage",
    "match_open": "Answer #{n} by <t:{until}:T> with a sheet and skill. Use /answer for adjustments, help or Destiny.",
    "match_expired": "Competition #{n} expired without an answer. Start a new one with /test.",
    "match_draw": "Both checks failed. Draw, no winner.",
    "match_tie": "Tied. The GM decides.",
    "match_won": "{who} wins on {by}.",
    "match_first": "Opener",
    "match_second": "Responder",
    "match_net": "Net",
    "match_total": "Total",
    "match_scores": "{mode} · {left} vs {right} · {outcome}",
    "match_split": "The readings disagree. The table decides which to use.",
    "fear_level": "Fear · {name} · base {count}",
    "fear_modifier": " · {name} (+{count})",
    "fear_upgrade": "Fear difficulty upgrades",
    "fear_skill": "For fear choose {normal}, or {prepared} if ready and the GM agrees. Otherwise change difficulty.",
    "fear_contest": "For fear drop the competition in against. To compete choose a regular difficulty.",
    "fear_permission": "Use {normal} normally. The GM can allow {prepared} after preparation without surprise.",
    "fear_preview": "With net threat, each net failure costs {rate} strain. At {threshold} threat or more the GM can substitute stagger.",
    "fear_stagger_on": "Stagger selected when eligible. Otherwise use the strain result.",
    "fear_stagger_off": "Strain selected. For the alternative start adjustments with stagger (sta).",
    "fear_proxy": "Concealed GM check · settle strain on the cast sheet at the table.",
    "fear_own": "Confirm applies any strain to your sheet.",
    "fear_limit": "Possible fear strain exceeds the sheet limit. Check your strain entry before rolling.",
    "fear_pass": "Fear resisted. Resolve any remaining symbol effects below.",
    "fear_fail": "Add {count} setback to each action for this encounter.",
    "fear_boost": "Spend advantage for {count} boost on your first check.",
    "fear_share": "You can also spend advantage for {count} boost on another player’s first check.",
    "fear_stagger": "Staggered on your first turn instead of taking {amount} strain.",
    "fear_alternative": "If the GM substitutes first-turn stagger and {amount} strain was applied, "
                        "the GM can remove it with /cast adjust. Outside a campaign the owner edits /sheet.",
    "fear_zero": "Threat with no net failures costs no strain.",
    "fear_despair": "Raise all your check difficulties by {count} for the rest of this encounter.",
    "fear_despair_pass": "Despair on success · GM, raise all difficulties by {count} this encounter or choose another consequence if success prevents that penalty.",
    "fear_clear": "cancel existing fear penalties",
    "fear_immune": "skip further fear checks this encounter",
    "fear_or": "or",
    "fear_triumph": "Spend triumph to {options}.",
    "fear_manual_cost": "GM, apply {amount} strain to the cast sheet. No automatic change on a concealed check.",
    "fear_cost": "Fear strain +{amount} applied · {old} → {new} · threshold {threshold}",
    "fear_table": "GM, settle any other effects. Track later dice, turns and cancellations at the table.",
    "help_together": "Opposition, competition, help and fear",
    "help_checks_together": "Opposed · On /test or /gm test choose a sheet and skill in against, or type NPC "
                            "characteristic and rank, e.g. 3 1. Omit difficulty and any difficulty or challenge dice. "
                            "Choose your skill first for suggested social replies. Pick one if two are offered. "
                            "The opponent supplies dice and does not roll. "
                            "A GM’s typed check targets that opponent.\n"
                            "Competitive · On /test, choose competitive (com) in against, optionally with a cast sheet, "
                            "and the GM’s difficulty. Another player has 15 minutes to answer with a sheet skill. "
                            "Use Answer competition or /answer with the contest number for modifiers, help or Destiny. "
                            "Each check has its own Destiny. Compare successes, triumphs, then advantage. "
                            "The table resolves split readings. The GM breaks ties. Two failures draw.\n"
                            "Assisted · Pick one helper. Use different sheets from the cast, or two of your own outside a campaign. "
                            "Agree the action with the GM. A better rating replaces one of yours, otherwise add one boost. "
                            "If both are higher, start adjustments with the helper’s characteristic (cha) or rank (ran) to choose. "
                            "For extra helpers or Assist use boost (boo) in adjustments.\n"
                            "Fear · Search difficulty for Fear and the level or upgrade. Choose {normal}, or {prepared} "
                            "with preparation, no surprise and GM permission. With threat, Confirm applies strain from "
                            "net failures to your own sheet. For the GM’s alternative start adjustments with stagger (sta). "
                            "Settle concealed costs and later effects at the table.",
    "cast_missing": "GM, choose a cast character with sheet, or supply your own dice with pool.",
    "cast_log": "Signed changes",
    "cast_amount": "GM, choose wounds, strain, experience or credits and enter a nonzero signed change.",
    "cast_signature": "Campaign #{campaign} · <@{actor}> · <t:{when}:f>",
    "cast_adjust": "<@{owner}> · **{name}** · {field} {old} → {new} · {reason}",
    "secret_confirm": "Review {n} dice privately. Confirm conceals the result until a GM uses Reveal.",
    "secret_title": "Concealed check",
    "opt_destiny": "Spend a point to upgrade your side. For Impossible, leave this off and pay the automatic cost.",
    "dest_manual": "Settle this at the table and ask the GM to record the flip with /destiny set.",
    "dest_link": "Destiny belongs to a campaign. Use a linked channel. A GM can start here with /campaign create.",
    "dest_changed": "The link or your role changed. Run the command again for a fresh preview here.",
    "dest_left": "You’re no longer in this campaign. Ask the GM to invite you again, then start over.",
    "dest_outside": "Impossible needs GM permission and one light point. Use a cast sheet in a linked campaign "
                    "(/campaign create), or pay and flip by hand and roll the full pool with /test pool.",
    "dest_member": "Use your cast sheet here. Join with /campaign join sheet or ask a GM to invite you.",
    "dest_balance": "Light {light} · Dark {dark}",
    "dest_head": "**Destiny · Campaign #{cid}** · {pool}",
    "dest_sheet": "sheet #{n}",
    "dest_gm": "the GM",
    "dest_releasing": "Destiny holds will be released",
    "dest_released": "Destiny holds released",
    "dest_released_line": "{hold} was released.",
    "dest_remove_assistant": "Remove {user} as assistant GM of **{campaign}**?",
    "dest_release_hold": "{user}’s {side} hold against {target}",
    "dest_release_target": "{name} (#{sheet})",
    "dest_held": "{user} · 1 {side} against {target}",
    "dest_entry": "#{n} · <t:{when}:f> · {user} · {action} · {reason}\n{old} → {new}",
    "dest_any": "Any player can oppose the next open GM check.",
    "dest_target": "Only the targeted player can oppose an open GM check. GM, specify target.",
    "dest_answers_side": "One answer from the players per check.",
    "dest_answers_player": "One answer per eligible player per check.",
    "dest_pending": "Player reservations stay pending for an open GM check. This check is concealed.",
    "dest_archive": "Archived · final totals, read only.",
    "dest_reason": "Give a public reason in 1–100 printable characters without mentions.",
    "dest_range": "GM, enter both totals from 0 to 999.",
    "dest_reserved": "Have the people who reserved points use /destiny withdraw first.",
    "dest_empty": "No free {side} point. Check /destiny view. The reserver can withdraw or the GM can correct the pool.",
    "dest_player": "Players oppose the GM. Omit sheet. Only a GM may select a cast sheet.",
    "dest_mine": "Only the person who reserved that point may withdraw it. Check /destiny view.",
    "dest_limit": "One point already committed for this slot. Omit the extra spend or ask the reserver to withdraw.",
    "dest_order": "Roller chooses first. Each response upgrades difficulty once. Player points wait for an open GM check.",
    "dest_story": "Flip 1 {side} to {other}. The GM approves the effect and the table resolves it.",
    "dest_check": "Use Destiny on a check. Omit the spend and target on a resource roll.",
    "dest_victim": "GM, give the targeted cast sheet in target for your own typed check. Otherwise omit target.",
    "dest_impossible": "The player needs GM permission and must use their own sheet for Impossible with /test.",
    "dest_flip": "{user} · 1 {side} for {use} · flips to {other} after the action",
    "dest_ability": "one ability upgrade",
    "dest_difficulty": "one difficulty upgrade",
    "dest_attempt": "the Impossible attempt",
    "dest_title": "Destiny",
    "dest_pools": "Dice before and after Destiny · {old} → {new}",
    "dest_cast": "Have a player join with a finished sheet before /gm session.",
    "dest_large": "Too many players for one notification. GM, roll by hand and set totals with /destiny set.",
    "dest_session": "One Force die each in this order · {users}\nReplace {old} and clear reservations. "
                    "For absent players, subtract their pips afterwards with /destiny set. " + OBLIGATION,
    "dest_roll": "Session Destiny",
    "dest_dice": "One per player in mention order",
    "dest_started": "New pool · {pool}. Reservations cleared. " + OBLIGATION,
    "dest_op_session": "Session",
    "dest_op_story": "Story",
    "dest_op_set": "Correction",
    "dest_op_rule": "Response rule",
    "dest_op_reserve": "Reserve",
    "dest_op_withdraw": "Withdraw",
    "dest_op_check": "Check",
    "dest_op_release": "Reservation released on departure",
    "help_gm_start": "Run this campaign with /gm panel, /gm invite and /gm session. See GM tools and Destiny.\n" + NOTICE,
    "help_player_start": "Your character plays here. Use /test, /rolls and /destiny view. See Players for edits.\n" + NOTICE,
    "help_draft": "Resume in /sheet. After Apply check XP, thresholds, Motivation, gear and Weapons. "
                  "Only Train and paid purchases deduct costs. Settle manual entries yourself. Review → Finish → Confirm.\n" + NOTICE,
    "help_players": "Players",
    "help_gm": "GM tools",
    "give_invite_action": "`/gm invite player:@player`",
    "help_give": ("Give in a server channel. Within seven days the recipient accepts and confirms privately. "
                  "Finish rolls first and check sheet space. A seat needs a GM invitation. The seat and free selections move. "
                  "Past rolls and posts stay."),
    "help_play": "On /sheet choose Manage sheets to archive or restore outside a cast. {give} Use /campaign info and /campaign join sheet with a finished sheet. The GM can approve your request. "
                 "Edit your own values in /sheet. Signed changes appear there too. /campaign leave releases your sheet.",
    "help_manage": "Start with /campaign create. Use /gm invite, panel, remove and sheet. Get a private copy with /gm pdf. The primary GM can use "
                   "assistant, channel, rename, end and /destiny responders. /cast award gives experience to one or all. /cast adjust signs wounds, strain, available experience or credits. /gm test hides "
                   "a cast skill or your own typed pool. Reveal shows the opposition and help and alerts the owners. "
                   "You can oppose them with dark. For a player’s light upgrade, agree it by hand, enter "
                   "1 upa in adjustments and record the flip with /destiny set. Archiving locks hidden checks and the pool. "
                   "Use /destiny view campaign with the number.\n" + OBLIGATION,
    "help_spending": "/gm session rolls one Force die per cast player. Count each pip for its side. Subtract absent "
                     "players’ pips with /destiny set. See /destiny view. Players use light, GMs dark. "
                     "The roller chooses first. Select destiny for an ability upgrade. Then /destiny reserve commits "
                     "a difficulty upgrade before the roller sees the final pool. A changed preview appears again "
                     "for Confirm. GMs specify sheet. Player points wait for an open GM /test. "
                     "Use /destiny withdraw before the roll. Points flip on the roll. /destiny responders chooses any "
                     "player or only the target, with one answer per side (default) or one per eligible player. "
                     "Impossible costs one light with GM permission, no upgrade. /destiny story flips a point with "
                     "GM approval. Settle story and talent effects and timing across checks by hand.",

    "eote_title": "Edge of the Empire",
    "cmd_sheet": "Open or list your sheets. Add a name to start a draft or copy the selected sheet.",
    "cmd_test": "Check a skill or roll a typed pool. Review privately before rolling in this channel.",
    "cmd_history": "Review rolls here.",
    "opt_number": "Open a saved roll by number.",
    "roll_code": "Enter the six-character code shown on the roll.",
    "opt_name": "New sheet name.",
    "opt_subject": "Skill on your sheet, or a public label for a typed pool.",
    "opt_sheet": "Your sheet number. Optional for a check if you have just one.",
    "opt_reason": "Public source of modifiers, such as a talent or Destiny.",
    "opt_pool": "Without a sheet, enter counts and die names in pairs. See /help.",
    "opt_difficulty": "Select the level set by the GM. Raising the level adds dice.",
    "opt_adjustments": "Counts and changes, e.g. 2 boost 1 upd. See /help for words and abbreviations.",
    "help_command": "Learn how to make a sheet and roll. See which steps need the table.",
    "help_start": "Start with /sheet name. Add guided:True where available for help through Finish. "
                  "Use open_build:True only in a private server channel. Anyone there can edit or delete. "
                  "For typed entry use Edit. Under Skills, choose a skill and edit "
                  "its rank and career flag. Review the draft and select Finish, then Confirm. Use /test for a "
                  "public roll and /rolls for history. Enter a public number or a secret code, even after Reveal. Join with /campaign join or start one with /campaign create.\n" + NOTICE,
    "help_checks": "Building a pool",
    "help_options": "Choose a skill and the GM’s difficulty. Agree on modifiers first. Raising the level adds dice. "
                    "In adjustments enter counts and words in any order, e.g. 2 boost 1 upd or boost 2 upgrade_difficulty 1. "
                    "Spaces and underscores work. Blank means none. Repeats add up to {limit} per change.\n{words}\n"
                    "Upgrades precede downgrades and removals. Use destiny for paid upgrades. Give the source in reason. "
                    "Check the preview before Confirm. Cancel to change inputs.",
    "help_pool": "For a sheetless roll use a public label in subject and counts in pool, for example 2 {example}. "
                 "Kinds · {kinds}. Maximum {limit} dice. Omit sheet, difficulty and modifiers. Resource rolls "
                 "have no pass or fail. Only /gm session sets Destiny from pips. Typed checks use Destiny "
                 "spends and applicable reservations.",
    "help_manual": "At the table",
    "help_table": "See Fights for attacks, injuries and GM cards. Agree eligibility, defence sources, other spends, "
                  "conditions, talent effects, rerolls, Force use, Motivation rewards and a ship. "
                  "Guided creation posts rolls and summaries with Obligation. Keep secret before rolling Motivation. "
                  "No history undo. See Advancement for purchases, gear and combat spends.\n" + OBLIGATION + "\nSheets take characteristics 1–6 and ranks 0–5. "
                  "Cybernetics can raise these to 7 and 6 respectively. Some adversaries also exceed sheet limits. "
                  "Build the full pool by hand with /test pool and account for any difference in soak.",
    "form_details": "Details",
    "form_first": "Characteristics 1–3",
    "form_second": "Characteristics 4–6",
    "form_tracks": "Wounds and strain",
    "form_protection": "Soak and defence",
    "form_skill": "Skill details",
    "field_name": "Name",
    "field_species": "Species",
    "field_career": "Career",
    "field_specialisations": "Specialisations",
    "field_notes": "Notes",
    "field_wounds": "Wounds",
    "field_wound_threshold": "Wound threshold",
    "field_strain_threshold": "Strain threshold",
    "field_strain": "Strain",
    "field_ranged": "Ranged defence",
    "field_melee": "Melee defence",
    "field_soak_extra": "Extra soak",
    "field_rank": "Rank",
    "field_career_skill": "Career skill",
    "hint_positive": "Enter a whole number of at least 1.",
    "hint_nonnegative": "Enter zero or a positive whole number.",
    "hint_flag": "Enter 1 for a career skill or 0 otherwise.",
    "hint_number": "Whole number from {low} to {high}.",
    "hint_wounds": "From zero to twice your wound threshold.",
    "hint_notes": "Private. Leave blank to clear.",
    "hint_text": "Enter your current details.",
    "sheet_wounds": "Wounds must be between 0 and {high}. Check your wound threshold.",
    "sheet_bounds": "{field} must be a whole number from {low} to {high}.",
    "sheet_invalid": "Check the form and enter current values.",
    "sheet_owner": "Only the sheet owner can edit it or roll from it.",
    "sheet_bad_name": "Give your sheet a name of 1–70 printable characters.",
    "sheet_missing": "The owner must enter these first · {fields}",
    "sheet_review": "Review all entries, including Skills, before pressing Finish.",
    "sheet_confirm": "Finish {name}? Confirm after reviewing your sheet, or cancel to keep editing.",
    "sheet_ready": "Ready",
    "sheet_draft": "Draft · Review",
    "sheet_deleted": "Deleted {name}.",
    "sheet_saved": "Sheet saved.",
    "sheet_wound_rolled": "Incapacitated. The bot rolled the threshold injury.",
    "sheet_wound_over": "Incapacitated. Resolve a Critical Injury by hand for a manual crossing. Agree with the GM whether further hits cause another.",
    "sheet_wound_equal": "Wounds at threshold. No new incapacitation. For recovery the table decides whether "
                         "reaching this value suffices or wounds must fall below it.",
    "sheet_strain_over": "Above the entered threshold. Strain incapacitates you. " + OBLIGATION,
    "sheet_strain_equal": "At the entered threshold. Strain permits recovery only if this is the current "
                          "threshold. " + OBLIGATION,
    "sheet_soak": "Soak · {name} {base} + extra {extra} = {total}",
    "sheet_skills": "Skills",
    "sheet_choose": "Choose skill",
    "sheet_known": "Already listed. Select it in Skills and press Edit.",
    "sheet_remove": "Remove skill",
    "sheet_count": "Skills saved · {n}. Unlisted skills use rank 0.",
    "sheet_full": "All skills listed.",
    "sheet_how": "Take adds rank 0. Select a row and press Edit for rank and career status. Removing resets both.",
    "sheet_empty": "No entries yet.",
    "sheet_select": "Select a current skill in Skills.",
    "sheet_skill": "{name} · rank {rank} · {flag}",
    "sheet_career": "Career",
    "sheet_other": "Non-career",
    "roll_label": "Use 1–60 printable characters for the label or reason and leave out mentions.",
    "roll_sheet": "Use the sheet option to choose one of your sheets.",
    "roll_missing": "Give a skill, sheet and difficulty, or use a public label and the pool option.",
    "roll_conflict": "For a typed pool drop sheet, difficulty and modifiers. For a sheet skill drop pool.",
    "roll_unsupported": "Enter a new check. Contests and replacements are handled at the table.",
    "roll_option": "Check the option names and values for /test.",
    "roll_skill": "Choose a skill from your sheet’s list, including untrained skills.",
    "roll_level": "Pick the level the GM set from the difficulty list.",
    "roll_draft": "The owner must finish this draft before rolling.",
    "roll_adjustments": "In adjustments, pair a count (0–{limit} per change) with each word. "
                        "Use spaces or underscores. Example · 2 boost 1 upd. Accepted · {choices}.",
    "roll_over": "Pool limit · {limit} dice in total. Too many at {part}.",
    "roll_size": "This check needs {n} dice. The limit is {limit}.",
    "roll_parse": "Check “{part}”. Use a positive count then a die name · {choices}.",
    "why_base": "Base from higher rating",
    "why_training": "Training from lower rating",
    "why_typed": "Typed pool",
    "why_boost": "Benefit",
    "why_setback": "Obstacle",
    "why_upgrade": "Upgrade",
    "why_downgrade": "Downgrade",
    "why_remove": "Remove",
    "pool_convert": "{why} · {n} {base} → {target}",
    "pool_extra": "{why} · added {n} extra {die}",
    "pool_change": "{why} · {n} {die}",
    "pool_ignored": "{why} · {n} ignored for lack of {die} dice",
    "pool_basis": "{stat} {score} · rank {rank} · GM level {level} · difficulty dice added {n}",
    "pool_reason": "Source · {reason}",
    "pool_impossible": "GM approval required. One light point pays for the attempt. No extra upgrade or further player spend.",
    "pool_destiny": "Declare Destiny before rolling. Use the linked campaign for spending and /destiny view for limits.",
    "pool_confirm": "Check the pool · dice to roll {n}. Confirm to roll publicly.",
    "pool_pips": "By hand · Count light and dark pips separately. Resolve spending and costs at the table.",
    "pool_spend": "By hand · Roller spends advantage and triumph. GM spends threat and despair. Track Force pips separately.",
    "pool_pass": "Passed",
    "pool_fail": "Failed",
    "pool_blank": "Blank",
    "symbol_success": "success",
    "symbol_failure": "failure",
    "symbol_advantage": "advantage",
    "symbol_threat": "threat",
    "symbol_triumph": "triumph",
    "symbol_despair": "despair",
    "symbol_light": "light",
    "symbol_dark": "dark",
}
ENTRIES = {key: (text,) for key, text in ENGLISH.items()}
