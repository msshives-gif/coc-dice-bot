"""English messages for guided creation."""

from engine.text.neutral import EXCEPTION_MESSAGES

CREATION = {
    **EXCEPTION_MESSAGES,
    "old_scores": "Characteristics {n} · {first}",
    "old_skills": "Advances {n} · {first}",
    "build_xp_short": "That costs {price} XP. You have {left} Creation XP. Choose a cheaper purchase. After handoff, use /xp award for agreed XP outside an active cast.{options}",
    "build_editor": "Continue to editor",
    "build_access_marker": "GM review · restricted training.",
    "build_return_xp": "Reverse Creation XP payments and credit · {items}",
    "build_cancel_price": "Cancel pending price · {terms}",
    "build_return_kit": "Return equipment · {items}. Refund {amount} solars before removing the faction’s starting money.",
    "build_reset_loss": "Reset {step} · {grants}",
    "build_reset_kept": "Keep the method and award. Reset its picks.",
    "build_reset_again": "Remove the method, grants and award. Recorded rolls stay.",
    "build_reset_choice": "Reset picks",
    "build_again": "Redo",
    "build_permanent": "This would exceed storage limits. Choose another amount or grant.",
    "build_pool_note": "Point buy · {values} totals {actual}. Usual pool {pool}, each {low}–{high} · core p. 50.",
    "build_cap_note": "{name} · {amount} exceeds the creation limit of {limit} · core pp. 48, 74. Reset picks to choose other training where offered.",
    "build_access_note": "{name} lacks matching field and topic access. Choose another specialisation or Confirm to flag this exception · core pp. 76, 97, 110.",
    "build_limited_note": "{name} · already bought one {band} item. Choose a different band or Confirm to flag this exception · core p. 81.",
    "build_kit_offer": "Buy any {first} items and one {second} item. Selecting buys one at the shown price.",
    "build_kit_return": "Redo returns this step’s purchases together. Kits stay.",
    "build_equipment_buy": "Buy equipment",
    "build_equipment_ready": "Equipment ready",
    "build_kit_fit": "Handle fitting or assignment manually.",
    "build_kit_cost": "{cost} solars · {band}",
    "build_access_hint": "Extra restricted training needs matching field and topic. Use Apply grants to review exceptions.",
    "build_entry": "{count} entry",
    "build_entries": "{count} entries",
    "build_full": "This section is full. Use Redo in Equipment to return all purchases together. Kits stay.",
    "build_kit_full": ("No room for this kit. Redo this step, restore the smaller package and complete any "
                       "remaining grants. Use Review → Edit Equipment → Redo to return all purchases, then retry."),
    "build_debit": ("Removing this talent after handoff leaves {amount} XP spent. No Take back for this charge. "
                    "Agree any correction with the GM. An adjustment with /xp award counts towards total XP."),
    "build_options": "Ask the GM which price applies. Enter the source and change together. {choices}.",
    "build_creation_only": ("The GM decides whether creation XP may buy this creation-only talent. If approved, "
                            "after Continue to editor use Talents → Add by name with source creation gm "
                            "and /xp manual for the agreed cost."),
    "build_manual": ("Provisional totals. A rolled effect needs manual entry. Finish, advances and talents with "
                     "a characteristic minimum are paused. After Role use Review → Continue to editor. Correct "
                     "values or add missing grants there before spending. Agree special prices with the GM. "
                     "Recheck talents with a characteristic requirement after the correction."),
    "build_reverse": ("First use Review → Edit Creation XP → Redo to return all purchases there, including "
                      "talents. Rebuy any wanted talents before leaving. Saved dice will be reused."),
    "build_money": "That costs {cost} solars. You have {left}. Choose a cheaper item or redo Equipment.",
    "build_limited": "You already bought one {band} item. Redo Equipment to change your purchases.",
    "build_training": "Check the training and its requirements. For a waiver or custom training, agree with the GM and use the editor after handoff.",
    "build_talent": "{reason} Check the name and requirements. For a GM decision, settle the cost and taking by hand after handoff.",
    "build_advance": "Enter a characteristic or skill, and only the relevant specialisation and subject.",
    "build_reprice": "The price or purchase changed. Edit again to see the new terms or cancel.",
    "build_paid": "{first}Open Review → Edit Creation XP. Cancel any pending price. If you paid, Redo returns all XP purchases.",
    "build_spent": "Your purchases use the starting money. {first}Open Review → Edit Equipment → Redo to return all purchases before changing faction.",
    "build_long": "Edit the existing connections to make room before rolling again.",
    "build_paid_stop": "Guided creation stopped for this sheet. Recorded as applied — {applied}. Check the XP log for existing credit and purchases. Settle the rest with the GM in the ordinary editor.",
    "build_guide": "Guided creation",
    "build_enter": "Enter a finished sheet",
    "build_name": "Character name",
    "build_points": "Point buy · base {base} · {pool} points · {low}–{high} each",
    "build_chart": "Choose for 0 XP. Check the chart with the GM.",
    "build_role": "Your choice · 0 XP",
    "build_continue": "Finish starts play. Continue to editor saves an unfinished sheet and locks guided choices.",
    "build_reroll": "Reroll replaces every score. Keeping or arranging the new set earns no XP.",
    "build_redo": "Redo clears this step and its XP. Rolls stay recorded.",
    "build_reset": "Reset picks clears the choices but keeps this step’s XP.",
    "build_history": "Latest 16 rolls · earlier rolls in Details after handoff.",
    "build_random": "Optional random talent · roll here after Role or ask the GM.",
    "build_manual_checks": "Equipment checks · see Equipment now or Details after handoff.",
    "build_optional": "Optional.",
    "build_public": "Rolls are public.",
    "build_busy": "This sheet is in guided creation. Open /sheet, use Review and Finish or Continue to editor before play, edits or XP awards.",
    "build_stopped": "Guided creation stopped for this sheet. Recorded as applied — {applied}. XP from rolled steps was not credited automatically. Check the sheet and XP log with the GM and settle the rest by hand in the ordinary editor.",
    "build_input": "Use the current choices and fill each field. Open your draft with /sheet to try again.",
    "build_numbers": "Enter one whole number for each characteristic.",
    "build_answers": "Answer questions",
    "build_assign": "Assigned scores",
    "build_add": "Points to add",
    "build_arrange": "Use every rolled score exactly once. Try Arrange again.",
    "build_pool": "Split exactly {pool} points. Add {low} to {high} to each characteristic.",
    "build_cap": "{name} exceeds the creation limit of {limit}. Reset picks or redo an earlier step.",
    "build_repeat": "Already picked. Choose a different entry.",
    "build_picked": "Already picked · choose another item",
    "build_roll_name": "Replaces your character’s name immediately",
    "build_topic": "Enter a short topic without a colon. A dash alone is blank.",
    "build_excluded": "A talent rules out {name}. Choose another role or revise the earlier step.",
    "build_access": "Choose an authorized topic for this field or reset picks. Ask the GM about exceptions and enter them in the editor.",
    "build_details": "Check the option and subject shown here. Retry Add details or reset picks.",
    "build_conflict": "A later talent or saved option depends on this grant. Open Review and reset the later step’s picks first.",
    "build_start": "Supply only a new name with guided. To resume, select your existing sheet without a name.",
    "help_creation": "Guided creation",
    "help_creation_text": (
        "Use /sheet with a name and guided:True. Only you can change the draft. Rolls go to the channel. "
        "Use the scores in order, rearrange them, reroll or split points. Choose or roll origin and faction. "
        "Use a whole duty or pick from the box. Choose a role or enter the patron’s decision. "
        "Use Review to revisit a step. Check dependent picks and refunds before confirming a reset. Reset picks keeps the method. "
        "Buy equipment with starting money. Type or roll details, answer optional questions and choose a hand. "
        "Check Creation XP prices and Save each purchase. Redo there returns all of them. "
        "Finish starts play. Continue to editor leaves the rest to you. Check Details for GM decisions. "
        "Reopen with /sheet. For a finished sheet, start with just a name."),
}
