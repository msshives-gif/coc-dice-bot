"""English messages for guided creation."""

CREATION = {
    "build_guide": "Guided creation",
    "build_enter": "Enter a finished sheet",
    "build_name": "Character name",
    "build_busy": "This sheet is in guided creation. Open /sheet, finish the guided steps and press Continue to editor before play, edits or XP awards.",
    "build_stopped": "Guided creation stopped for this sheet. Recorded as applied — {applied}. XP from rolled steps was not credited automatically. Check the sheet and XP log with the GM and settle the rest by hand in the ordinary editor.",
    "build_input": "Use the current choices and fill each field. Open your draft with /sheet to try again.",
    "build_numbers": "Enter one whole number per characteristic in order, separated by spaces.",
    "build_arrange": "Use every rolled score exactly once. Try Arrange again.",
    "build_pool": "Split exactly {pool} points. Add {low} to {high} to each characteristic.",
    "build_cap": "{name} exceeds the creation limit of {limit}. Reset picks or redo an earlier step.",
    "build_repeat": "Already picked. Choose a different entry.",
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
        "Continue to editor credits XP once. Check kits, money and GM decisions, then Finish. "
        "Reopen with /sheet. For a finished sheet, start with just a name."),
}
