"""English interface. The installation supplies game lists and individual effects."""

from engine.text.neutral import STANDALONE_WAITING, TABLE_UTILITIES
from moshbot.catalogue_pdf import PDF
from moshbot.catalogue_economy import ECONOMY
from moshbot.catalogue_battle import BATTLE
from moshbot.catalogue_ships import SHIPS
from moshbot.catalogue_contractors import CONTRACTORS
from moshbot.catalogue_campaigns import CAMPAIGNS
from moshbot.catalogue_combat import COMBAT
from moshbot.catalogue_care import CARE
from moshbot.catalogue_creation import CREATION
from moshbot.catalogue_downtime import DOWNTIME

NOTICE = "Unofficial fan tool. Not affiliated with Tuesday Knight Games."

ENGLISH = {
    **STANDALONE_WAITING, **TABLE_UTILITIES,
    "delivery_uncertain": "I couldn’t confirm delivery. Check the channel before taking further action.",
    "roll_private_copy": "Here’s your private copy of roll #{number}.",
    "give_contract": "The hiring player’s rights move with the character for contractors {cards}. Other controllers stay in place.",
    "give_quotes": "The new player can review the open wage quotes for {cards}.",
    "retire_sealed": "the sealed Death Save for injury event #{event} (it stays sealed and cannot be opened)",
    "retire_due": "unrolled Death Save for injury event #{event} (no roll made)",
    "retire_duration": "duration roll",
    "retire_loss": "Max Health loss",
    "retire_revealed": "remaining Death Save steps for injury event #{event} ({choices})",
    "retire_panic": "Panic on #{number}",
    "retire_overflow": "overflow on #{number}",
    "retire_choice": "Panic choice on #{number}",
    "retire_draw": "Panic draw on #{number}",
    "retire_relief": "relief on #{number}",
    "roll_retired": "The outstanding choices on this roll closed when the sheet was archived or deleted.",
    "roll_abandoned": "The host ended the outstanding choices on this roll during an account move.",
    "give_panic": "Required follow-up on #{number} in <#{channel}>. {action}",
    "give_sealed": "Sealed roll #{number} in <#{channel}>. {action} If the channel is inaccessible, ask the host. Abandoning it during a move keeps it sealed.",
    "give_rejoin": "the campaign join controls to return, then {control}",
    "give_berth": "The ship berth stays with the character.",
    **PDF,
    **SHIPS, **BATTLE, **ECONOMY,
    **CONTRACTORS,
    **CAMPAIGNS,
    **COMBAT,
    **CARE,
    **CREATION,
    **DOWNTIME,
    "mosh_title": "Mothership",
    "help_command": "Start a sheet, roll or review what stays with the table.",
    "help_start": "Use /sheet name for typed entry. Use /test, /panic or /rest. "
                  "Open /rolls here to revisit a result or finish a required choice.\n" + NOTICE,
    "help_table": "At the table",
    "give_invite_action": "`/warden invite player:@player`",
    "help_give": ("Give in a server channel. Within seven days the recipient accepts and confirms privately. "
                  "Finish rolls first and check sheet space. A seat needs a Warden invitation. The seat and free selections move. "
                  "Past rolls and posts stay."),
    "help_body": "On /sheet choose Manage sheets to archive or restore outside a cast. {give} Edit your own sheet. Typed entry takes final scores including class adjustments. "
                 "Check skill warnings with the Warden. Choose a relevant learned skill on /test or /rest. "
                 "Mark advantage or disadvantage once each. Both cancel. "
                 "Press the required buttons on a failed roll before continuing. "
                 "Undo Stress applies before later changes or rolls, except on downtime checks. "
                 "Use bonus and reason for a fixed item or effect. Choose signs for extra draws and relief separately. "
                 "Before Rest, agree whether the underlying Save’s class response applies. "
                 "Remove expired conditions. Handle timers and injuries by hand.",
    "help_campaign": "Campaigns",
    "help_join": "Create with /campaign create. Bring a finished sheet with /campaign join. Without an invitation "
                 "the Warden reviews your request. /campaign info lists the crew. /campaign leave keeps your sheet. "
                 "Only cast rolls here count. /rolls reopens public crew effects. Agree who is Close and friendly. "
                 "Pressing accepts immediately for yourself. Ignoring an offer does nothing. Use /campaign required for calls. "
                 "Check nearby penalties before rolling. With no pending check use /panic with session_edge. On a call use Class [+] when offered. "
                 "Calls keep the class options set at issue. If one is missing, the Warden can withdraw and reissue the call. "
                 "Track other uses by hand. A Warden can adjust your sheet or roll in secret. See Warden changes and Your crew actions.",
    "help_warden": "Running a campaign",
    "help_warden_start": "Use /warden panel for requests, /warden waiting for required checks. See Running a campaign.",
    "help_tools": "/warden invite approves an application or sends an invitation. /warden panel reviews requests. "
                  "Use /warden remove to release a player. The primary Warden manages assistant, channel, rename and end. "
                  "Start with /warden session. Survivors can press +1 High Score. /warden sheet omits private notes. "
                  "Confirm /warden adjust and /warden condition. Changes are signed here when linked. "
                  "/warden panic requires an owner roll. Use /warden withdraw for a mistaken call before it is rolled. "
                  "On a crew offer pick a sheet and confirm. "
                  "Prefer open rolls. /warden test conceals the result from players until Reveal. "
                  "Settle all its consequences by hand, even after reveal.",
    "warden_field": "Choose a counter or score and give a nonzero signed amount.",
    "warden_score_limit": "{field} would change from {old} to {new}. The sheet can store {low} to {high}.",
    "warden_score_same": "{field} would stay at {value}. Give a nonzero signed amount.",
    "warden_score_check": "Outside the player entry range of {low} to {high}. Verify the result before you confirm.",
    "warden_loss": "Stress exceeds the cap by {n}. Choose the relevant Stat or Save in loss.",
    "warden_same": "Already at the limit. No change.",
    "warden_condition": "Give one reminder to add or one non-private condition number to remove. See /warden sheet.",
    "warden_remove": "Condition removed · {note}",
    "warden_add": "Condition added · {note} · Handle by hand.",
    "score_closing": "Unclaimed High Score for session {number} · {sheets}. The claim will expire. "
                     "If your character survived, press +1 High Score first. The Warden can correct scores by hand.",
    "score_closed": "Unclaimed High Score for session {number} · {sheets}. The claim expired. The Warden can correct scores by hand.",
    "warden_started": "Campaign #{campaign} · Session {number} started. Class uses refreshed. Press +1 High Score only if your character survived.",
    "warden_start": "Campaign #{campaign} · Start session {number}. Refresh class uses. Press +1 High Score only if your character survived.",
    "warden_due": "Panic Check required.",
    "warden_preview": "Campaign #{campaign} · #{sheet} {name}\n{body}\n{delivery}",
    "warden_public": "Confirm to sign and announce this here.",
    "warden_by": "<@{actor}> · <t:{when}:f> · Campaign #{campaign}",
    "warden_log": "Warden changes",
    "crew_log": "Your crew actions",
    "crew_gone": "That call is no longer pending here. Check /warden waiting.",
    "crew_withdraw_prompt": "Withdraw call #{key} · {label} in <#{channel}>? No roll or sheet change.",
    "crew_withdraw_unlinked": "The original buttons remain because the withdrawal was outside the linked channels. They now refuse the cancelled call.",
    "crew_withdraw": "Call #{key} withdrawn · {label} in <#{channel}>. No roll or sheet change.",
    "crew_form": "{label} Save",
    "crew_skill": "Relevant learned skill",
    "crew_skill_hint": "Name or code, or leave blank for none",
    "crew_learned": "Learned skills · {skills}",
    "crew_bonus": "Fixed bonus (1–999, requires a reason)",
    "crew_reason": "Source of the bonus (public)",
    "crew_acquired_save": "If you gained the {name} response later, ask each friendly player who is Close "
                          "to roll a {save} Save with /test.",
    "crew_legacy_holder": "If an older offer lapses while the condition still applies, record +{n} Stress by hand.",
    "crew_acquired": "If you gained the {name} response later, handle this by hand · {note}",
    "crew_order": "If the roller shares this cost, count +{n} Stress here before later relief. "
                  "Correct Stress and any excess score loss by hand.",
    "crew_used": "Spent this session’s class advantage.",
    "crew_spent": "Class use unavailable. Linked uses refresh when the Warden starts a session with /warden session. Track unlinked uses by hand.",
    "crew_ready": "Class use ready in the campaign. With no pending check, the owner can use /panic with session_edge. "
                  "For a call, open /campaign required in its channel. Class options were set when called. "
                  "If Class [+] is missing on a Panic Check, the Warden can use /warden withdraw then reissue with /warden panic.",
    "crew_class": "Class [+]",
    "crew_class_minus": "Class [+] and [−]",
    "crew_due": "<@{owner}> must roll here. Choose signs first. Reopen with /campaign required.",
    "crew_save_due": "<@{owner}> must roll here. Check nearby penalties before choosing signs. "
                     "Enter any learned skill and fixed bonus before rolling. "
                     "Use /campaign required to see learned skills or reopen the call.",
    "crew_wrong_place": "Call this check in a channel linked to the character’s campaign.",
    "crew_recheck": "Stress has changed. Press the crew effect again to review the loss.",
    "jr_recent": "Your rolls and public campaign rolls here",
    "crew_echo": "Watch for offers on failed crew Saves. Without one, settle by hand · {note}",
    "crew_manual": "No linked crew offer. Settle any crew effects by hand.",
    "crew_wait": "Answer the required check here first. Use /campaign required.",
    "crew_prompt": "Required · #{sheet} · {label}. Check proximity and signs before rolling.",
    "crew_required": "{label} required",
    "crew_only": "Only another crew member for their own sheet or a current Warden can do this.",
    "crew_other": "Only other eligible crew members can accept this offer.",
    "crew_closed": "This effect is unavailable here or already taken. Only current eligible crew can accept it once.",
    "crew_from": "Roll #{number} · {effect}",
    "crew_waiting_title": "Waiting for the crew or Warden",
    "crew_waiting": "Call #{key} · <@{user}> · {name} · {label} in <#{channel}> · /warden withdraw",
    "crew_none": "No called checks waiting.",
    "crew_left": "{label} call {keys} for {name} closed on leaving the campaign.",
    "crew_leaving": "{label} call {keys} for {name} will close on leaving the campaign.",
    "crew_left_many": "{label} calls {keys} for {name} closed on leaving the campaign.",
    "crew_leaving_many": "{label} calls {keys} for {name} will close on leaving the campaign.",
    "crew_manual_panic": "Roll Panic by hand if still due.",
    "crew_consequence": "For each answered sheet · {sheets}\n{note}",
    "crew_group_status": "Updated crew calls by sheet · see /campaign required for your open checks.",
    "crew_open": "Call #{key} · {label} · open.",
    "crew_settled": "Call #{key} · {label} · {state}.",
    "crew_save": "Make a {save} Save",
    "crew_ally": "Close allies · {label}",
    "crew_close": "Close crew · {label}",
    "crew_all": "All other crew · {label}",
    "crew_holder": "Close holders of {label}",
    "crew_gain": " · +{n} Stress",
    "crew_take": "{i} · I am Close",
    "crew_take_all": "{i} · Take crew effect",
    "crew_next": "More crew",
    "crew_empty": "No other crew member was eligible when this was offered.",
    "crew_taken": "No eligible crew member has this effect left to take.",
    "crew_offer": "Decide range and allies at the table. Each eligible player can accept once. "
                  "Wardens can pick a member. No press means no change. Settle the roller’s own share by hand if applicable.",
    "form_reminder": "Add reminder",
    "field_reminder": "Private reminder",
    "hint_reminder": "Enter one short line. Track the end yourself and remove it when done.",
    "sheet_add": "Add reminder",
    "sheet_suspend": "Suspend bonus",
    "sheet_suspended": "{name} · No bonus from {skill}.",
    "sheet_bind": "The owner can select a skill under Skills → Suspend bonus. For a repeat, ask the Warden whether it affects "
                  "the same skill or another. Existing suspensions still apply.",
    "sheet_repair": "Missing {fields}. The owner can enter them in /sheet → Edit → {page}.",
    "sheet_incomplete": "Missing scores",
    "roll_missing": "{note}",
    "effect_minus": "[−] applied because of {name}.",
    "effect_reverse": "Successful double treated as critical failure because of {name}.",
    "effect_mute": "Skill bonus suppressed because of {name}.",
    "roll_cancelled": "[+] and [−] cancelled. One die counts.",
    "roll_plain_reason": "Use plain words for the public reason. Only letters, numbers, spaces, apostrophes and hyphens.",
    "roll_bonus": "Fixed bonus from an item or effect. Give a reason.",
    "roll_reason": "Short source of the fixed bonus. Public on the result.",
    "roll_need_reason": "Give a positive fixed bonus and its short public reason together, or leave both blank.",
    "rest_response_failed": "Table decision · Does the {save} class response apply to Rest? On failure only · {note}",
    "rest_response_nearby": "Table decision · Does the nearby {save} response apply to Rest? "
                            "Agree on signs before rolling. {note}",
    "rest_health": "First qualifying rest today ({hours}+ hours) · use /recover for a separate {save} Save. "
                   "Confirm full Health on success. Wounds stay.",
    "roll_excess": "This draw exceeded the Stress cap by {n}. Later relief does not cancel that loss.",
    "roll_limit": "That loss exceeds the editor range. Check the score with the Warden before continuing.",
    "panic_draw": "Extra draw",
    "panic_draw_plus": "Extra draw [+]",
    "panic_draw_minus": "Extra draw [−]",
    "panic_faces": "Extra draw{mark} · rolled {faces}",
    "draw_select": "Extra draws awaiting resolution, including this choice · {n}.",
    "draw_parent": "{name} · calls for {count} extra draws. Minimum Stress +{floor} waits.",
    "draw_required": "Required · extra draws remaining: {n}. Check standing and earlier effects. Choose its own sign. "
                     "Changes wait until the draws and relief are settled.",
    "timer_sign": "Duration dice are rolled once. Decide separately if a sign applies to each timer. "
                  "If needed roll again by hand, agree which result to keep and correct the reminder.",
    "roll_draws": "Draw order · {faces}",
    "roll_preview": "Resolution order · changes pending",
    "roll_once": "By hand once for this draw · {note}",
    "roll_duration_due": "Duration pending · {count}d{sides} {unit}",
    "roll_relief_due": "Relief pending · d{sides}",
    "roll_extra": "After the {count} extra draws above",
    "roll_draw": "Draw once and resolve it fully",
    "roll_defer": "{name} · Minimum Stress +{amount}",
    "roll_sign_scope": "Extra draws and durations use one roll each. Decide separately where [+] or [−] applies. "
                       "Roll a second result by hand where needed, agree which is better or worse and correct "
                       "the sheet or timer.",
    "duration": "Duration dice · {dice} → {amount} {unit}. Saved as a reminder. Track expiry yourself.",
    "relief_required": "Required · relief {index} of {total} · {face} · {name} · choose the sign for d{sides}. "
                       "Check earlier effects and standing signs. Sheet changes wait for all relief rolls.",
    "relief_ordinary": "Relief",
    "relief_better": "Relief [+]",
    "relief_worse": "Relief [−]",
    "form_details": "Details",
    "form_stats": "Stats",
    "form_saves": "Saves",
    "form_vitals": "Health and Wounds",
    "form_stress": "Stress",
    "field_name": "Name",
    "field_career": "Class",
    "field_health": "Health",
    "field_max_health": "Maximum Health",
    "field_wounds": "Wounds",
    "field_max_wounds": "Maximum Wounds",
    "field_stress": "Stress",
    "field_minimum": "Minimum Stress",
    "field_notes": "Notes",
    "hint_notes": "Leave blank to clear.",
    "hint_class": "Use a listed class. Editing it leaves scores and skills unchanged.",
    "hint_entry": "Enter your current value.",
    "sheet_bad_name": "Use a printable name of 1–70 characters.",
    "sheet_classes": "Choose a class · {choices}",
    "sheet_missing": "Enter these before Finish · {fields}",
    "sheet_review": "Check your entries, then press Finish.",
    "sheet_ready": "Ready",
    "sheet_saved": "Sheet saved.",
    "sheet_draft": "Draft",
    "sheet_deleted": "Deleted {name}.",
    "sheet_invalid": "Check your entries. Use whole numbers for scores and counters.",
    "sheet_score_range": "{field} · {value} was not taken. Enter a whole number from {low} to {high}. "
                         "For a valid exception, ask the Warden to use /warden adjust with the difference. "
                         "On a new draft, enter 0 for this score, Finish and join the campaign first.",
    "sheet_bounds": "Health must fit its positive maximum. Enter nonnegative Health, Wounds and Maximum Wounds.",
    "sheet_floor": "Keep Minimum Stress between zero and current Stress. Stress cannot exceed {cap}.",
    "sheet_skills": "Skills",
    "sheet_conditions": "Conditions",
    "sheet_counts": "Skills · {skills}   Conditions · {conditions}",
    "sheet_learn": "Choose skill",
    "sheet_empty": "None yet.",
    "sheet_remove": "Remove",
    "sheet_known": "Choose a skill you have yet to add.",
    "sheet_typed": "Typed entry takes final scores including class adjustments.",
    "sheet_guided": "Guided Finish applied the original class adjustments once.",
    "sheet_reconcile": "Class changed. Check Stats, Saves, Maximum Wounds and skills with the Warden. Correct any differences by hand.",
    "sheet_manual": "Handle injuries by hand.",
    "sheet_prereq": "Check prerequisites by hand before taking a skill.",
    "sheet_remind": "The owner can remove resolved conditions and expired timers. Private reminders stay on this sheet.",
    "sheet_danger": "Review unresolved injuries. A Death Save is due when a Wound fills the track unless the result "
                    "rules it out. Check whether it was already resolved.",
    "roll_sheet": "Choose a sheet you own with the sheet option.",
    "roll_draft": "Finish your sheet before rolling.",
    "roll_unfinished": "Finish the required choice on roll #{number} here first. Use /rolls to reopen it.",
    "roll_unknown": "Pick a Stat or Save from your sheet.",
    "roll_skill": "Choose a learned skill or leave skill blank.",
    "roll_selected": "Selected Panic effect",
    "roll_pair": "**{label}** · > {target}\nDice {dice} · both trigger Panic.",
    "roll_best": "Required · agree which effect is better with the Warden, then press it.",
    "roll_worst": "Required · agree which effect is worse with the Warden, then press it.",
    "roll_advantage": "Advantage [+]",
    "roll_disadvantage": "Disadvantage [−]. Check nearby class effects before a Save.",
    "roll_stat": "{score} Check",
    "roll_save": "{score} Save",
    "roll_rest": "Rest Save",
    "roll_panic": "Panic Check",
    "roll_required": "Panic required",
    "roll_choose": "Choose loss · {n}",
    "dice_kept": "{dice} · kept {kept}",
    "roll_undo_closed": "Undo Stress closes after another roll or sheet change, including an earlier undo.",
    "roll_undo": "Undo Stress",
    "roll_undone_solo": "Failure Stress undone. The verdict stands. Finish any required Panic.",
    "roll_undone": "Failure Stress undone. The verdict still stands. Finish any required Panic to continue. "
                   "If the verdict was wrong, ignore outstanding offers, withdraw mistaken calls and correct "
                   "Panic and crew effects with the Warden.",
    "roll_line": "**{label}** · {op} {target}\nDice {dice} · kept {kept} · **{result}**",
    "roll_change": "{field} · {old} → {new}",
    "roll_success": "Success",
    "roll_failure": "Failure",
    "roll_critical_success": "Critical success",
    "roll_critical_failure": "Critical failure",
    "roll_fixed": "Fixed result regardless of target.",
    "roll_critical_note": "Warden decides the extra consequence.",
    "roll_calm": "Kept calm",
    "roll_panicked": "Panic",
    "roll_rest_note": "Relief · {amount} before the Minimum Stress floor.",
    "roll_relief": "Relief{mark} · d{sides} rolled {dice} · kept {amount}. Minimum Stress applies.",
    "roll_condition": "Condition saved · {note}",
    "roll_uncoded": "Condition saved. Handle by hand · {note}",
    "roll_manual": "By hand · {note}",
    "roll_high": "Proposed Minimum Stress {amount} exceeds the cap. Warden must settle this increase by hand.",
    "roll_remaining": "Finish by hand in this order ({n} draws left) · {steps}",
    "roll_due": "Required · Earlier Stress exceeded the cap. Choose a relevant Stat or Save to lose {n}.",
    "roll_panic_due": "Required · check Panic here. Choose [+] or [−] only if it applies.",
}
ENTRIES = {key: (text,) for key, text in ENGLISH.items()}
