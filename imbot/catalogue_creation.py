"""English messages for guided creation."""

CREATION = {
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
    "build_numbers": "Enter one whole number per characteristic in order, separated by spaces.",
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
        "Use Review to revisit a step. Redo replaces only that step. Reset picks keeps its award. "
        "Buy equipment with starting money. Type or roll details, answer optional questions and choose a hand. "
        "Check Creation XP prices and Save each purchase. Redo there returns all of them. "
        "Finish starts play. Continue to editor leaves the rest to you. Check Details for GM decisions. "
        "Reopen with /sheet. For a finished sheet, start with just a name."),
}
