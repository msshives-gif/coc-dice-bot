"""English messages. List entries come from the installation's content file."""
from engine.text.neutral import TABLE_UTILITIES
from imbot.catalogue_attacks import ATTACKS
from imbot.catalogue_campaigns import CAMPAIGNS, TALENT_PURCHASE
from imbot.catalogue_creation import CREATION
from imbot.catalogue_corruption import CORRUPTION
from imbot.catalogue_effects import EFFECTS
from imbot.catalogue_extended import EXTENDED
from imbot.catalogue_experience import EXPERIENCE, XP_GUIDE, XP_MORE
from imbot.catalogue_patrons import PATRONS
from imbot.catalogue_pdf import SHEET_PDF
from imbot.catalogue_influence import INFLUENCE
from imbot.catalogue_standing import STANDING
from imbot.catalogue_talents import TALENTS

RECENT = "Use /rolls to spend newly available Fate on a roll made within 30 minutes."


def _byhand(owner, cards):
    return (
        f"{owner} A weapon a Fumble destroys costs one item. A throw or fired payload is spent only once. "
        "/combatant new makes a card (Wounds, role, Armour, Toughness Bonus, the targets it opposes and dodges "
        "with, a weapon), /combatant edit changes it and /combatant list "
        f"{cards} A card is counted apart from your sheets and is never your only sheet."
    )


def _fate_guide(session):
    return (
        "Spend for Advantage before rolling. Afterwards buy +1 SL, or reroll once on failure or defeat. Use "
        "buy for ordinary points and buy_extra for single-use points. Burn one available ordinary point to "
        "pick a number before rolling or after failure or defeat. This permanently lowers your total. Changes"
        " close 30 minutes after either side last rolled or chose a number. "
        f"{session} refills ordinary points and leaves extra points as they are. {RECENT}"
        " Lower a temporary increase by hand when it ends. /fate other charges one point. Apply its effect "
        "yourself. A /fate other question can still be confirmed after a restart until it expires; check the "
        "result before asking again."
    )


ENGLISH = {
    **TABLE_UTILITIES,
    **CAMPAIGNS,
    **PATRONS,
    **INFLUENCE,
    **STANDING,
    "control_expired": ("This button predates an update and no longer works. "
                        "Use `/rolls` to review a roll, `/answer` to join a contest or `/sheet` to open your sheets."),
    "fate_recent": RECENT,
    "jr_sheet_denied": "That number doesn’t match any of your sheets.",
    "jr_invalid": "Enter a subject for your only sheet, give a name and value, or select a sheet with /answer.",
    "sheets_empty": "No sheets yet. Use /sheet name with guided:True for guidance or omit guided to enter a finished sheet.",
    **CREATION,
    "select_sheet": "Choose your sheet by number. See /sheet to list or create sheets.",
    "select_test": "Choose your sheet by number or enter a value to roll without a sheet.",
    "sheet_conflict": "Choose one sheet for both your subject (#{selected}) and the sheet option (#{sheet}).",
    "help_command": "Show a private guide to sheets, XP, tests, contests, Fate and wounds.",
    "help_xp": "Experience",
    "help_xp_text": "Record your GM’s award with /xp award. " + XP_GUIDE,
    "help_xp_more_text": (
        XP_MORE +
        "In XP log, select an entry and press Take back. Undo the newest award or newest advance on that value first."
    ),
    "camp_xp_text": XP_GUIDE + TALENT_PURCHASE,
    "camp_xp_more_text": (
        XP_MORE + "In XP log, select a purchase and press Take back. Undo the newest advance on that value first. "
        "For a sheet in no campaign, use /xp award to record your GM’s award."
    ),
    **EXPERIENCE,
    "help_sheets": "Sheets",
    "help_give": ("Give in a server channel. Within seven days the recipient accepts and confirms privately. "
                  "Finish rolls first and check sheet space. A seat needs a GM invitation. The seat and free selections move. "
                  "Past rolls and posts stay."),
    "help_sheets_text": (
        "On /sheet choose Manage sheets to archive or restore outside a cast. {give} Use /sheet with a name to start. Edit the scores, advances and Fate, then Finish. The "
        "Specialisations page lists them to add, edit or remove; type - to clear an optional subject. Give a "
        "sheet number and a new name to copy."
    ),
    "help_tests": "Tests",
    "help_tests_text": (
        "/test uses your only sheet. With several, select one. For a roll without a sheet, give a name and "
        "value instead. Choose a kind for double reminders. The bot calculates scores, target, dice order and"
        " SL. Enter any outstanding effects as modifiers, sources or added SL. Apply "
        "consequences yourselves. For a restricted test, ask if the GM waives the requirement before "
        "confirming. On a cast test, press Ask for patron’s Influence for a social interaction. The GM decides."
    ),
    "help_opposed": "Opposed",
    "help_opposed_text": (
        "Turn on opposed. Another player has 30 minutes to answer. The button uses defaults and your only "
        "sheet or a typed value. Use /answer for sheet selection or options. The GM settles ties. Use /rolls "
        "here to reopen results."
    ),
    "help_fate": "Fate",
    "help_fate_text": _fate_guide("/fate session"),
    "camp_fate_text": _fate_guide("Starting a session") + " For a sheet in no campaign, use /fate session.",
    "help_wounds": "Wounds",
    "help_wounds_text": (
        "/wound damage records damage after Armour and after any force field (roll the field's Protection "
        "first and take it off: the bot does not take it off again). Wounds stop at the maximum and the rest is "
        "excess. "
        "Excess, or a Critical Hit, brings one Critical Wound: the bot rolls the location if you leave it "
        "out, rolls the severity, adds the conditions its row gives and marks it untreated. /wound critical "
        "rolls one directly, /wound heal and /wound treat record healing and treatment."
    ),
    "help_wounds_more_text": (
        "The Wounds page on "
        "/sheet lists Critical Wounds and conditions to add, edit or remove by hand. /condition add gains a "
        "condition again when you already have it, /condition remove takes it off. /fumble rolls the Fumble "
        "table; name your sheet to say whose it is. Critical Wound and condition numbers count across all "
        "sheets. Changes made with the page's buttons are posted for the table too. The bot works out the "
        "numbers. The GM decides what they mean at the table.{care}"
    ),
    "help_gear": "Weapons, armour and gear",
    "help_gear_text": (
        "The Weapons, Armour and Gear pages of /sheet hold what you carry. Add from the list (search, a "
        "category, a card, Take) or type it. A weapon shows its Damage, range, magazine and traits with its "
        "qualities, modifications and ammunition applied. /reload refills a magazine from its spares, as many"
        " as one fill takes, or marks an item that recharges. Armour is worked out by location; a shield and "
        "a force field are shown beside it. The Gear page counts Encumbrance against your limit and adds or "
        "removes the conditions it brings. Type solars and a sundries figure for small items."
    ),
    "help_attacks": "Attacks and combatant cards",
    "help_attacks_text": (
        "Choose a weapon and a target with /attack. Anyone here can target a sheet once it has rolled here, "
        "and see its defences and pending result. Cards must be made here. Enter the situation, including aim, "
        "range, cover and any chosen location. The shot, charge or grenade comes off immediately. "
        "The target’s player chooses a defence on the post, or none. Unaware targets skip that step. "
        "After expiry the attacker can record no answer via /rolls number. "
        "Check the result on the newest post. Either player can still use Fate or talents on their own roll. "
        "Each player presses Apply or Decline for their own record, including a blow struck back. "
        "A changed result is shown again before Apply."
    ),
    "help_byhand": "What the GM settles by hand",
    "help_byhand_text": (
        "The bot names these steps and computes nothing final for them: Blast (a test against a whole Zone), the "
        "others near a Spread hit, Flak armour's +1 against explosives, two weapons at once (two attacks, each with "
        "Disadvantage, ticked by hand), hazards, a tie at equal skill, split protection and a "
        "weapon's own entry where it says it decides. Fields count as switched at the attack roll."
    ),
    "help_byhand_more_text": _byhand(
        "Whoever made a combatant card answers and applies for it; if they leave, the attacker can still record "
        "no answer, but only the card's maker can apply it.",
        "shows yours."),
    "camp_byhand_text": _byhand(
        "Whoever made a combatant card answers and applies for it; if they leave, the attacker can still record "
        "no answer, but only the card's maker can apply it.",
        "also shows campaign cards to their GMs. A GM can answer for those cards too."),
    "help_reminders": "Table reminders",
    "help_reminders_text": "{reminders}",
    # /help's starting cards and the lines pointing at another situation (apps/im_bot/commands.py::guide).
    "im_start_new": "Start with `/sheet name:<name> guided:True`. The bot guides you through creation. "
                    "For manual entry, leave out `guided:`.",
    "im_start_draft": "Open {name} with `/sheet sheet:{number}`. Complete the sheet and press Finish. "
                      "See Guided creation or Sheets below.",
    "im_start_ready": "Roll for {name} with `/test sheet:{number} subject:<skill>`. "
                      "To join a campaign, use `/campaign join` in its channel.",
    "im_start_join": "Use `/campaign join sheet:{number}` to bring {name} to {campaign}. "
                     "An invitation lets you in at once. Otherwise a GM reviews your request.",
    "im_start_blocked": "Make a copy for {campaign} with `/sheet sheet:N name:<new name>`. "
                        "Your finished sheets already play elsewhere. Use `/sheet` to find the number.",
    "im_start_play": "Roll for {name} in {campaign} with `/test sheet:{number} subject:<skill>`. "
                     "Only tests with this sheet in a linked place count for the campaign.",
    "im_start_gm": "Review requests in `/gm panel`. Use `/gm session` to start a session and `/gm award` to give XP. "
                   "Injuries, conditions, corruption and influence moved to `/cast`. See Running a campaign below.",
    "im_also_draft": "Resume {name} with `/sheet sheet:{number}`.",
    "im_also_join": "Bring {name} to {campaign} with `/campaign join sheet:{number}`.",
    "im_also_blocked": "Your finished sheets play elsewhere. Finish a new sheet for {campaign} or copy one with `/sheet`.",
    "im_also_ready": "Roll for {name} with `/test sheet:{number} subject:<skill>`.",
    "im_also_gm": "You also run a campaign. See Running a campaign below.",
    "im_title": "Imperium Maledictum",
    "role_gm": "GM",
    "role_assistant": "Assistant",
    "role_player": "Player",
    "form_details": "Character details",
    "form_scores": "Characteristics {n} · {first}",
    "form_skills": "Advances {n} · {first}",
    "form_fate": "Fate",
    "form_special": "Specialisation",
    "form_remove": "Remove a specialisation",
    "special_title": "Specialisations",
    "special_none": "No specialisations.",
    "special_add": "Add a specialisation",
    "special_missing": "That specialisation is no longer on this sheet.",
    "field_name": "Character name",
    "field_dominant_hand": "Dominant hand",
    "field_talents": "Talent names",
    "sheet_talent_notes": "Talent names (free text)",
    "sheet_deleted": "Deleted {name} (#{id}).",
    "field_notes": "Notes",
    "field_fate_total": "Fate total",
    "field_fate_now": "Fate available",
    "field_fate_extra": "Extra Fate",
    "field_skill": "Parent skill",
    "field_specialisation": "Specialisation",
    "field_subject": "Subject",
    "field_advances": "Advances",
    "field_rating": "Test value",
    "field_row_id": "Row number to update",
    "field_remove_id": "Row number to remove",
    "field_finished": "Finished",
    "hint_name": "Required, up to 70 characters.",
    "hint_dominant_hand": "Left or right. Clear to leave undecided.",
    "hint_talents": "List names on one line, up to 400 characters. Clear to remove.",
    "hint_notes": "One line, up to 400 characters. Clear to remove.",
    "hint_scores": "1–100. Clear to leave this score blank.",
    "hint_skills": "Enter advances from 0 to 4. Clearing resets to zero.",
    "hint_fate_total": "Clear for zero. Available Fate cannot exceed this number.",
    "hint_fate_now": "Ordinary points left. Clear for zero.",
    "hint_fate_extra": "Single-use points. Clear for zero.",
    "hint_row_id": "Leave empty to add. For edits, use the number on your sheet.",
    "hint_remove_id": "Enter the number shown beside the row.",
    "hint_skill": "The parent skill as listed. Required.",
    "hint_specialisation": "A listed name or a new one, up to 32 characters. Required.",
    "hint_subject": "Up to 32 characters. Clear it, or type -, for none.",
    "hint_advances": "0–4. Clear it for zero.",
    "sheet_title": "#{id} · {name}",
    "sheet_high": "Check {fields} against the usual limit of 60.",
    "sheet_score": "{value} ({stat} {base} + {steps} × 5)",
    "sheet_finish": "Finish with {count} blank characteristics? Tests using them will be unavailable.",
    "sheet_ready": "This sheet is already finished.",
    "sheet_invalid_name": "Enter a character name of 1–70 characters.",
    "sheet_invalid": "Check the fields and try again. Nothing on this form was saved.",
    "sheet_field": "Check {name} and try again. Nothing on this form was saved.",
    "sheet_duplicate": "That specialisation and subject already have a row under this skill. Nothing on this form "
                       "was saved.",
    "sheet_changed": "{field}{row} → {value}",
    "sheet_finished": "Sheet finished.",
    "sheet_removed": "Removed specialisation #{row}.",
    "sheet_added": "Added specialisation #{row}: {name}, advances {advances}.",
    "sheet_special_changed": "Changed specialisation #{row}: {name}, {changes}.",
    "sheet_special_change": "{field} {old} → {new}",
    "special_remove_ask": "Remove specialisation #{id} {name}?",
    "sheet_cleared": "{field} cleared.",
    "sheet_unlisted": "Row #{row} saved as a custom specialisation. It isn’t on the list.",
    "score_range": "Enter 1–100 for {name}. Nothing on this form was saved.",
    "advance_range": "Enter 0–4 advances for {name}. Nothing on this form was saved.",
    "special_advance_range": "Enter 0–4 advances. Nothing on this form was saved.",
    "subject_required": "This specialisation needs a subject. Nothing on this form was saved.",
    "subject_colon": "Leave colons out of the specialisation name and subject. Nothing on this form was "
                     "saved.",
    "subject_unwanted": "Leave the subject blank for this specialisation. Nothing on this form was saved.",
    "fate_sheet": "Fate needs a sheet.",
    "burn_extra": "Extra Fate cannot be burned. You need an available ordinary point.",
    "other_extra": "Only extra Fate remains. Choose Extra as the source.",
    "fate_refilled": "New session recorded.",
    "fate_lowered": "Available Fate was reduced to {value} to fit the total.",
    "fate_source": "Choose available ordinary or extra Fate. A burn uses ordinary Fate.",
    "fate_short": "Not enough Fate for this payment.",
    "fate_extra_only": "Only extra Fate remains. Use buy_extra instead of buy to purchase Advantage.",
    "fate_unknown": "Choose a listed Fate use.",
    "fate_burn": "Burn one Fate for {use}?",
    "fate_price": "Fate (total / available / extra) {fate_total}/{fate_now}/{fate_extra} → "
                  "{after_fate_total}/{after_fate_now}/{after_fate_extra}",
    "fate_session": "Start another session? Available Fate goes from {fate_now} to {after_fate_now}. "
                  "Extra Fate stays at {fate_extra}.",
    "paid_now": "Spent 1 ordinary Fate · {effect}",
    "paid_extra": "Spent 1 extra Fate · {effect}",
    "paid_burn": "Burned 1 Fate · {effect}",
    "effect_advantage": "Advantage",
    "effect_add": "+1 SL",
    "effect_reroll": "Reroll",
    "effect_choose": "Selected number",
    "opt_difficulty": "Difficulty",
    "opt_modifier": "Modifier",
    "opt_kind": "Test kind",
    "kind_ordinary": "Other",
    "kind_attack": "Attack",
    "kind_manifesting": "Manifesting",
    "roll_kind": "Choose a test kind only when entering a name and number without a sheet.",
    "roll_difficulty": "Choose a difficulty from the list.",
    "opt_advantage": "Advantage",
    "opt_disadvantage": "Disadvantage",
    "opt_added": "Added SL",
    "opt_buy": "Buy Advantage",
    "opt_buy_extra": "Buy Advantage with extra Fate",
    "opt_choose": "Burn for number",
    "opt_no_spend": "Block spending",
    "roll_subject": "Pick a characteristic, skill or specialisation.",
    "roll_typed": "Use a name of up to 80 characters and a whole value from −1000 to 1000.",
    "roll_sheet_number": "Leave the value empty when using a sheet.",
    "roll_ambiguous": "Which did you mean? {choices}",
    "roll_blank": "Fill in {name} before rolling this test.",
    "roll_draft": "Finish the sheet before testing.",
    "roll_options": "Check your test options.",
    "option_range": "Enter a whole number from {low} to {high} for {name}.",
    "option_conflict": "Choose either {first} or {second}. They can’t be used together.",
    "roll_range": "Choose 1–100.",
    "roll_restricted": "{name} is restricted. {requirement} Roll anyway?",
    "roll_choose": "Burn one Fate to use {number}?",
    "roll_title": "**#{id} · {name} ({value})** · {character} <@{roller}>",
    "roll_title_bare": "**#{id} · {name} ({value})** · <@{roller}>",
    "read_selection": "Chosen {choice} → {number} · Disadvantage",
    "roll_unavailable": "I can’t work out this result with the installed rules. Saved inputs follow.",
    "roll_unknown_short": "Unsupported rules version. Open this roll to see the saved inputs.",
    "roll_target": "Target {target} = {value} {mod:+} ({difficulty}) {other:+} (modifier) "
                   "{spare:+} (Advantage {a}, Disadvantage {b})",
    "read_dice": "Dice {dice}",
    "read_kept": "Dice {dice} · kept original order",
    "read_chosen": "Chosen {number}",
    "read_lower": "Dice {dice} → {number} · Advantage",
    "read_higher": "Dice {dice} → {number} · Disadvantage",
    "roll_result": "{base} SL, typed {typed:+}, bought +{bought} → **{final} SL · {word}**",
    "roll_auto": "Automatic Fumble",
    "automatic_low": "01–05 always passes.",
    "automatic_high": "96–00 always fails.",
    "initial_low": "01–05 gives a pass before SL adjustments.",
    "initial_high": "96–00 fails before SL adjustments.",
    "roll_double": "Double",
    "roll_ordinary": "{result}",
    "roll_attack": "Attack · {result}",
    "roll_defence": "Defence · {result}",
    "roll_manifesting": "If manifesting a power · {result}",
    "remark_critical": "Critical",
    "remark_fumble": "Fumble",
    "roll_locked": "Fate spending disabled",
    "roll_omitted": "{count} earlier versions omitted.",
    "contest_open": "Opposed test · use /answer contest:{id} by <t:{until}:T>.",
    "paired_rolls": "Rolls #{first} and #{second}",
    "contest_expired": "No answer in time. The first test stands alone.",
    "contest_promised": "Burn on #{id} · win promised.",
    "contest_cancel": "Both promises cancel.",
    "contest_draw": "Tie. The GM decides.",
    "contest_winner": "#{id} wins by {why} · final +{margin} SL",
    "contest_promise": "a Fate burn",
    "contest_levels": "higher SL",
    "contest_zero": "passing at zero",
    "contest_skill": "higher target",
    "contest_value": "higher unmodified value",
    "offer_correct": "Set added SL",
    "offer_keep": "Keep original dice",
    "offer_reverse": "Reverse again",
    "offer_reroll_now": "Reroll · 1 ordinary Fate",
    "offer_reroll_extra": "Reroll · 1 extra Fate",
    "offer_add_now": "+1 SL · 1 ordinary Fate",
    "offer_add_extra": "+1 SL · 1 extra Fate",
    "offer_burn": "Burn 1 Fate · choose 1–100",
    "answer_yes": "yes",
    "answer_no": "no",
    "form_wounds": "Wounds",
    "form_critical": "Critical Wound",
    "form_condition": "Condition",
    "field_wounds": "Wounds",
    "field_cw_location": "Location",
    "field_cw_severity": "Severity",
    "field_cw_treated": "Treated",
    "field_cw_note": "Note",
    "field_cn_name": "Condition",
    "field_cn_grade": "Step",
    "field_cn_source": "Source",
    "field_cn_until": "Lasts until",
    "hint_wounds": "Wounds suffered, from 0 to the maximum.",
    "hint_cw_location": "A hit location as listed, such as the one the attack struck.",
    "hint_cw_severity": "The severity roll with any excess added, 1 or more.",
    "hint_cw_treated": "yes or no. Leave empty for no.",
    "hint_cw_note": "Optional, up to 200 characters.",
    "hint_cn_name": "A condition as listed.",
    "hint_cn_grade": "Leave empty to gain it again, or give a step by name or number.",
    "hint_cn_source": "Optional: what caused it.",
    "hint_cn_until": "Optional: when it ends. Empty shows the usual duration.",
    "wounds_of": "{wounds} / {maximum}",
    "wounds_suit": " (with {name} on: +{strength} Strength)",
    "wounds_allowance": "Critical Wounds",
    "wounds_untreated": "{count} untreated · allowance {allowance}: more untreated than that is Dying",
    "wounds_bonus": "{name} Bonus",
    "wounds_initiative": "Initiative",
    "wounds_unknown": "Maximum Wounds unknown: {which} blank. The bot can’t tell when the maximum is reached "
                      "or a Critical Wound is due.",
    "wounds_allowance_unknown": "{count} untreated Critical Wounds, and {which} is blank. "
                                "The bot can’t tell whether this is Dying.",
    "wounds_over": "{wounds} Wounds are above the maximum of {maximum}. Check the score, or set Wounds under Edit. "
                   "The next Damage or healing counts from {maximum}.",
    "wounds_settled": "{name} had {wounds} Wounds on the sheet, above the maximum of {maximum}. They now count as {maximum}.",
    "wounds_range": "Enter 0–{high} Wounds. Nothing on this form was saved.",
    "wounds_at_maximum": "At Maximum Wounds. {note}",
    "wounds_dying": "Dying: {count} untreated Critical Wounds, more than the allowance of {allowance}. {note}",
    "wound_amount": "Enter a whole number from 0 to {limit}.",
    "wound_none": "Nothing to record.",
    "wound_unknown": "Nothing recorded. Fill in {which} on the sheet first. Without the maximum the bot can’t tell "
                     "whether this brings a Critical Wound. You can also set Wounds by hand under Edit.",
    "wound_whose": "{name} · {line}",
    "wound_sheet_twin": "{name} (sheet #{id})",
    "wound_further": "{location} already carries Critical Wound #{id} ({name}), untreated. {note} "
                     "The bot rolled no Severity for this hit. The GM resolves it.",
    "wound_further_if": "If this Damage struck {location}: Critical Wound #{id} ({name}) is untreated there. {note}",
    "wound_cause": "If {name} caused this: {note}",
    "wound_heal_ask": "{name} is at Maximum Wounds with {conditions}. {note} Heal {amount} anyway?",
    "wound_heal_ask_if": "{name} is at Maximum Wounds with {conditions}. If that is what pushed them there: {note} "
                         "Heal {amount} anyway?",
    "wound_of_maximum": " / {maximum}",
    "critical_also_from": "{name} also comes from untreated Critical Wound {wounds}: this treatment did not end it.",
    "condition_remove_ask": "Remove condition #{id} {name}? Its source and duration go with it.",
    "condition_absent": "That condition isn't on this sheet.",
    "condition_from_load": "held by the load",
    "condition_held": "{name} stays while the load holds it (p. 122). Carry less first.",
    "condition_held_rename": "The load holds this condition, so it keeps its name. Carry less first.",
    "fumble_no_sheet": "{line} · no sheet",
    "wounds_allowance_unknown_one": "1 untreated Critical Wound, and {which} is blank. The bot can’t tell whether "
                                    "this is Dying.",
    "wound_location": "Choose a listed hit location.",
    "wound_sheet_gone": "Sheet #{id}",
    "wound_event_unlisted": "A saved {kind} record names an entry the content file no longer lists.",
    "wound_taken": "{name} takes {amount} Damage · Wounds {old} → {new}",
    "wound_healed": "{name} heals {healed} · Wounds {old} → {new}",
    "wound_healed_part": "{name} heals {healed} of {amount} · Wounds {old} → {new}",
    "wound_excess": "Excess {excess}",
    "wound_location_roll": "Location rolled: {roll}",
    "wound_severity_roll": "Severity rolled: {roll} + {excess}",
    "critical_title": "Critical Wounds",
    "critical_none": "No Critical Wounds.",
    "critical_add": "Add a Critical Wound",
    "condition_add": "Add a condition",
    "row_remove": "Remove",
    "critical_label": "{location} · {name} ({severity})",
    "critical_post": "**Critical Wound #{id} · {location} · {name} ({severity})**",
    "critical_post_pending": "**Critical Wound · {location} · {name} ({severity})**",
    "critical_treatment": "Treatment: {treatment} {note}",
    "critical_remains": "Still on the sheet: {conditions}. Remove any that the treatment ended.",
    "critical_no_treatment": "No treatment needed.",
    "critical_treated": "Treated",
    "critical_untreated": "Untreated · {treatment}",
    "critical_treat": "Mark treated",
    "critical_untreat": "Mark untreated",
    "critical_source": "Critical Wound #{id}",
    "critical_conditions_listed": "Its conditions, to add if they apply: {conditions}",
    "critical_deadly": "This entry is fatal. {note}",
    "critical_missing": "That Critical Wound is no longer on this sheet.",
    "critical_needs_none": "This Critical Wound needs no treatment.",
    "critical_already_treated": "This Critical Wound is already treated.",
    "critical_already_untreated": "This Critical Wound is already untreated.",
    "critical_remove_ask": "Remove Critical Wound #{id} ({name})? Its conditions stay on the sheet.",
    "critical_removed": "Removed Critical Wound #{id} ({location} · {name}).",
    "critical_marked_treated": "Critical Wound #{id} ({location} · {name}) treated.",
    "critical_marked_untreated": "Critical Wound #{id} ({location} · {name}) marked untreated.",
    "critical_severity": "Enter a severity from 1 to 1000.",
    "critical_needs": "A new Critical Wound needs a location and a severity.",
    "critical_treated_word": "Enter yes or no for Treated.",
    "condition_title": "Conditions",
    "condition_none": "No conditions.",
    "condition_from": "from {source}",
    "condition_until": "until {until}",
    "condition_gain": "Gain again",
    "condition_gained": "Condition: {name}",
    "condition_lowered": "Condition now: {name}",
    "condition_lasts": "Lasts until {until}. Ending it: {removal}",
    "condition_ending": "Ending it: {removal}",
    "condition_durations": "{name} now has more than one duration: {until}. The GM decides which holds.",
    "condition_top": "{name} is already at its last step. The GM may restart its duration.",
    "condition_same": "{name} stays as it is.",
    "condition_unchanged": "{name} is already at that step. Nothing changed.",
    "form_unsaved": "{reason} Nothing on this form was saved.",
    "condition_removed": "Condition removed: {name}",
    "condition_unknown": "Choose a listed condition.",
    "condition_grade": "Give one of that condition’s steps by name or number.",
    "condition_text": "Keep the source and duration to one line of up to 200 characters.",
    "condition_missing": "That condition is no longer on this sheet.",
    "condition_duplicate": "This sheet already has a row for that condition.",
    "fumble_post": "**Fumble · {roll} · {name}**",
    "fumble_conditions": "Not on any sheet yet: {which}. Record what applies with /condition add.",
    "wound_further_here": "{location} already carries Critical Wound #{id} ({name}), untreated. "
                          "If this came from Damage there: {note}",
    "wounds_range_blank": "Enter 0–{high} Wounds. The maximum needs {which}. Nothing on this form was saved.",
    "form_money": "Solars and sundries",
    "form_weapon": "Weapon",
    "form_weapon_more": "Weapon traits and fittings",
    "form_weapon_load": "Weapon ammunition",
    "form_armour": "Armour",
    "form_armour_more": "Armour fittings and damage",
    "form_item": "Item",
    "field_solars": "Solars",
    "field_sundries": "Sundries (small items, as Encumbrance)",
    "field_w_name": "Name",
    "field_w_skill": "Skill (specialisation)",
    "field_w_damage": "Damage",
    "field_w_range": "Range",
    "field_w_magazine": "Magazine",
    "field_w_traits": "Traits",
    "field_w_qualities": "Qualities and flaws",
    "field_w_modifications": "Modifications",
    "field_w_encumbrance": "Encumbrance",
    "field_w_note": "Note",
    "field_w_loaded": "Rounds loaded",
    "field_w_spares": "Spare magazines",
    "field_w_ammunition": "Ammunition loaded",
    "field_w_quantity": "How many",
    "field_a_name": "Name",
    "field_a_areas": "Areas covered",
    "field_a_armour": "Armour",
    "field_a_encumbrance": "Encumbrance worn (carried)",
    "field_a_traits": "Traits",
    "field_a_qualities": "Qualities and flaws",
    "field_a_rend": "Armour lost, by location",
    "field_w_type": "Type",
    "field_a_field": "Force field",
    "field_a_note": "Note",
    "field_g_name": "Name",
    "field_g_quantity": "How many",
    "field_g_encumbrance": "Encumbrance each",
    "field_g_note": "Note",
    "hint_solars": "Whole solars. Clear for zero.",
    "hint_sundries": "Small items without a listed weight, as one Encumbrance figure. Clear for zero.",
    "hint_w_name": "Required, up to 70 characters.",
    "hint_w_skill": "A listed skill, with a listed specialisation in brackets. Clear for none.",
    "hint_w_type": "A listed weapon type, for its switch and its ammunition. Clear for none.",
    "hint_w_damage": "A number, then + and a characteristic for its bonus. Clear for none.",
    "hint_w_range": "A range as listed. Clear for a melee weapon.",
    "hint_w_magazine": "Shots before reloading, 1 or more. Clear for none.",
    "hint_w_traits": "Comma-separated, such as a name with its rating in brackets.",
    "hint_w_qualities": "Comma-separated names as listed.",
    "hint_w_modifications": "Comma-separated names as listed. One sight and one combat attachment.",
    "hint_w_encumbrance": "0 or more, before qualities and modifications.",
    "hint_w_note": "Optional, up to 200 characters.",
    "hint_w_loaded": "Up to the magazine. Clear when unknown.",
    "hint_w_spares": "Full magazines carried. A reload uses as many as one fill takes.",
    "hint_w_ammunition": "A listed ammunition, or what a launcher fires. Clear for standard.",
    "hint_w_quantity": "How many of this weapon you carry. Each one counts towards Encumbrance.",
    "hint_a_name": "Required, up to 70 characters.",
    "hint_a_areas": "Comma-separated areas as listed. Clear for a shield or field.",
    "hint_a_armour": "Armour on each area covered. Clear for a shield or field.",
    "hint_a_encumbrance": "Worn, then carried in brackets. One number: carried counts one more.",
    "hint_a_traits": "Comma-separated, such as a name with its rating in brackets.",
    "hint_a_qualities": "Comma-separated names as listed.",
    "hint_a_rend": "Location and amount, separated by semicolons. Clear once repaired.",
    "hint_a_field": "For a force field on a row of its own: dice, a slash, then the overload. Clear otherwise.",
    "hint_a_note": "Optional, up to 200 characters.",
    "hint_g_name": "Required, up to 70 characters.",
    "hint_g_quantity": "How many you carry.",
    "hint_g_encumbrance": "For one of them. A worn item counts one less.",
    "hint_g_note": "Optional, up to 200 characters.",
    "gear_weapons_title": "Weapons",
    "gear_armour_title": "Armour",
    "gear_gear_title": "Gear",
    "gear_weapons_none": "No weapons.",
    "gear_armour_none": "No armour, shields or force fields.",
    "gear_gear_none": "No gear.",
    "gear_weapons_add": "Type a weapon",
    "gear_armour_add": "Type armour",
    "gear_gear_add": "Type an item",
    "gear_weapons_list": "Weapons",
    "gear_armour_list": "Armour, shields and force fields",
    "gear_gear_list": "Gear",
    "gear_weapon_more": "Traits and fittings",
    "gear_weapon_load": "Ammunition",
    "gear_armour_more": "Fittings and damage",
    "gear_pick": "From the list",
    "gear_fields": "Force fields",
    "gear_full": "This list holds {limit} rows. Remove one to add another.",
    "gear_no_traits": "no traits",
    "gear_trait": "{trait}: {summary}",
    "gear_magazine": "Mag {loaded}/{size}, {spares} spare",
    "gear_charge": "Charge {loaded}/{size}",
    "gear_type_note": "{type} weapons: {note}",
    "gear_size": "Mag {size}",
    "gear_damage": "Dam {written}{total}",
    "gear_damage_total": " = {total}",
    "gear_damage_blank": "The Damage needs {name}, which is blank.",
    "gear_count": "×{count}",
    "gear_sl": "{sl} SL on tests with it.",
    "gear_qualities": "Qualities and flaws: {listed}",
    "gear_modifications": "Modifications: {listed}",
    "gear_loaded_with": "Loaded: {name}",
    "gear_ammo_unlisted": "{name} is not listed for this weapon. Check with the GM.",
    "gear_encumbrance_each": "Encumbrance {value}",
    "gear_switched_off": "Switched off: without {traits}.",
    "gear_reload": "Reload",
    "gear_switch_off": "Switch off",
    "gear_switch_on": "Switch on",
    "gear_roll": "Roll {table}",
    "gear_field": "Protection {protection}, Overload {overload}",
    "gear_on": "on",
    "gear_off": "off",
    "gear_shield": "{trait} {rating} when braced",
    "gear_cover": "{areas} · {value}",
    "gear_worn": "worn · Enc {weight}",
    "gear_carried": "carried · Enc {weight}",
    "gear_take_off": "Take off",
    "gear_put_on": "Wear",
    "gear_over": "Wear over",
    "gear_under": "Wear under",
    "gear_outer": "worn over",
    "gear_powered_on": "Its power is on.",
    "gear_powered_off": "Its power is off.",
    "gear_rend": "Lost to {trait}: {losses}",
    "gear_each": "Enc {value} each",
    "gear_worn_item": "worn, counts {value} each",
    "gear_adds": "+{value} to the limit while worn",
    "gear_price": "{cost} solars",
    "gear_magazine_cost": "A magazine costs {cost} solars.",
    "gear_card_table": "Rolls on {table}.",
    "gear_card_loaded": "Taken loaded, with one spare magazine.",
    "gear_card_launcher": "It fires a grenade or missile: choose which under Ammunition once taken. Its magazine "
                          "comes full, with one spare.",
    "gear_ammo_loaded": "Loaded: {name}.",
    "gear_card_weight": "Encumbrance {worn} worn, {carried} carried",
    "gear_card_field": "Taken switched on, unless another field is on.",
    "gear_load_title": "Encumbrance",
    "gear_load": "Encumbrance {total} / {limit}",
    "gear_load_unknown": "Encumbrance {total}. The limit needs {which}.",
    "gear_load_value": "{total} / {limit}",
    "gear_load_blank": "{total} / — (the limit needs {which})",
    "gear_load_parts": "Weapons {weapons} · Armour {armour} · Gear {gear} · Sundries {sundries}",
    "gear_state": "{name}: {effect}",
    "gear_source": "Encumbrance",
    "gear_until": "you carry less",
    "gear_added": "{section}: {name} (#{id}) added.",
    "gear_removed": "{section}: {name} (#{id}) removed.",
    "gear_typed": "Typed by hand.",
    "gear_reloaded": "{name} (#{id}) reloaded: {size} loaded, {spares} spare left.",
    "gear_now_on": "{name} (#{id}) switched on.",
    "gear_now_off": "{name} (#{id}) switched off.",
    "gear_now_worn": "{name} (#{id}) worn.",
    "gear_now_carried": "{name} (#{id}) taken off.",
    "gear_now_over": "{name} (#{id}) worn over the rest.",
    "gear_now_under": "{name} (#{id}) worn under the rest.",
    "gear_rolled": "{name} (#{id}) · {table} · rolled {roll}",
    "gear_remove_ask": "Remove #{id} {name}?",
    "gear_field_repair_ask": "{name} collapsed and stays off until it is repaired (by the book a Very Hard (−30) "
                             "Tech test, 8 hours or more). Switch it on as repaired?",
    "gear_collapsed": "collapsed",
    "gear_switch_repaired": "Repaired: switch on",
    "gear_repaired": "{name} (#{id}) is repaired.",
    "gear_gone": "That entry is no longer on the list.",
    "gear_missing": "That row is no longer on this sheet.",
    "gear_reload_no_magazine": "{name} has no magazine to reload.",
    "gear_reload_no_spare": "{name} has {spares} spare magazines; filling it takes {needs}. Add spares under "
                            "Ammunition.",
    "gear_reload_none_carried": "{name}: none carried. Set How many under Ammunition.",
    "gear_reload_full": "{name} is already full.",
    "gear_no_power": "{name} has no power to switch.",
    "gear_not_stacking": "Only a piece of armour can be worn over the others: {name} is not one.",
    "gear_text": "Keep {field} to one line. Nothing on this form was saved.",
    "gear_number": "Enter {field} as a whole number from {low} to {high}. Nothing on this form was saved.",
    "gear_name": "Enter a name of 1–70 characters without colons. Nothing on this form was saved.",
    "gear_skill": "Give a listed skill, with a listed specialisation in brackets. Nothing on this form was saved.",
    "gear_damage_typed": "Give Damage as a number, then + and a characteristic for its bonus. Nothing on this form was saved.",
    "gear_range": "Give one of these ranges: {ranges}. Nothing on this form was saved.",
    "gear_trait_typed": "Check the trait {trait}: {problem}. Nothing on this form was saved.",
    "gear_trait_twice": "Give each trait once. Nothing on this form was saved.",
    "gear_quality": "{name} is not a listed quality or flaw. Listed: {listed}. Nothing on this form was saved.",
    "gear_quality_once": "{name} can be given only once. Nothing on this form was saved.",
    "gear_modification": "{name} is not a listed modification. Listed, with what each fits: {listed}. Nothing on "
                         "this form was saved.",
    "gear_fits": "{name} does not fit this weapon. It fits: {fits}. Nothing on this form was saved.",
    "gear_one_sight": "A weapon takes one sight. Nothing on this form was saved.",
    "gear_one_combat": "A weapon takes one combat attachment. Nothing on this form was saved.",
    "gear_ammunition": "{name} is not a load this weapon takes by the lists. It takes: {listed}. Nothing on this "
                       "form was saved.",
    "gear_no_magazine": "This weapon has no magazine. Give one first. Nothing on this form was saved.",
    "gear_field_alone": "A force field covers no areas and has no armour value: type it on a row of its own. "
                        "Nothing on this form was saved.",
    "gear_type": "Give one of these types, or clear it: {types}. Nothing on this form was saved.",
    "gear_text_long": "Keep {field} to {limit} characters. Nothing on this form was saved.",
    "gear_loaded": "This magazine holds {size}. Nothing on this form was saved.",
    "gear_areas": "Give areas from these: {areas}. Nothing on this form was saved.",
    "gear_rend_typed": "Give a location and an amount, one per location separated by semicolons, such as {example}. "
                       "Nothing on this form was saved.",
    "gear_field_typed": "Give the protection dice, a slash, then the overload as a whole number. Nothing on this "
                        "form was saved.",
    "gear_part": "{name}: {note}",
    "gear_unlisted": "not on the list",
    "gear_fits_gm": "{name} is not listed for this weapon ({fits}). Keep it only if the GM allows it.",
    "gear_fits_gm_bare": "{name} is not listed for this weapon. Keep it only if the GM allows it.",
    "gear_payload": "Fires: {name}. Its Damage and traits are shown.",
    "gear_payload_none": "It fires what it is loaded with: give the grenade or missile under Ammunition.",
    "gear_rolled_kept": "Rolled: {result}. Type what it changes under Traits and fittings (traits, qualities) or Edit "
                        "(Damage, range). Clear the roll when the GM allows another.",
    "gear_count_by_hand": "Each one is used up: lower How many by hand. The bot does not count attacks yet.",
    "gear_recharged": "Mark recharged",
    "gear_recharged_done": "{name} (#{id}) marked recharged: {size} loaded.",
    "gear_unroll": "Clear the roll",
    "gear_no_value": "no armour value yet",
    "gear_strength_counted": "+{strength} Strength while on: counted for Encumbrance, weapon Damage and Maximum "
                             "Wounds. Strength tests do not count it; the GM adds it there.",
    "gear_adds_not": "+{value} to the limit while worn, but only one worn bag counts",
    "gear_limit_strength": "The limit and weapon Damage count +{strength} Strength from {name}, switched on.",
    "gear_state_held": "{name}, from the load: {effect}",
    "gear_card_recharge": "Taken charged. It recharges instead of reloading: see its note.",
    "gear_rolled_once": "{name} has already rolled: {result}. Clear the roll when the GM allows another.",
    "gear_unrolled": "{name} (#{id}): the roll ({result}) is cleared and can be rolled again.",
    "gear_rolled_by_hand": "Type what this changes on the weapon under Traits and fittings (traits, qualities) or Edit "
                           "(Damage, range).",
    "gear_load_held": "{name} was already on the sheet; the load now holds it too. Whether that gains a step is the "
                      "GM's call.",
    "gear_load_released": "The load no longer holds {name}; it stays for its other cause.",
    "gear_load_kept": "The limit can't be worked out ({which} blank): {name} stays from the load until it can.",
    "gear_clamped": "Rounds loaded came down from {old} to {size} to fit the magazine.",
    "gear_field_waits": "{name} stays off while {other} is on: one force field at a time.",
    "reload_none": "Choose a weapon with a magazine. See the Weapons page of /sheet.",
}

# The attack and combatant cards' text lives beside this file; no key is in both.
if ENGLISH.keys() & ATTACKS.keys():
    raise RuntimeError("Text keys in both catalogues: " + ", ".join(sorted(ENGLISH.keys() & ATTACKS.keys())))
ENGLISH.update(ATTACKS)
ENGLISH.update(TALENTS)
ENGLISH.update(CORRUPTION)
ENGLISH.update(EFFECTS)
ENGLISH.update(EXTENDED)
ENGLISH.update(SHEET_PDF)

ENTRIES = {key: (text,) for key, text in ENGLISH.items()}
