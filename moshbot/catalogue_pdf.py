"""English messages for the private official forms."""
PDF = {
    "pdf_title": "Official sheets",
    "pdf_help": "Use /pdf export for your own character, even a draft. Attach a basic sheet to /pdf import "
                "to make a new draft. Check the import report and Edit before Finish. Wardens can use /warden pdf "
                "where they can read a cast sheet. Personal notes and private reminders stay hidden. "
                "Manifest readers can use /ship pdf. In a linked channel, a Warden can preview /ship import "
                "for a new ship or supply a ship number to update one. Confirm posts the changes. "
                "Crew assignments stay with the table. Only the basic character and ship forms are supported. "
                "Discord may keep uploaded files.",
    "pdf_missing": "Ask the operator to check {file} in {folder} and the PDF library. Other commands still work.",
    "pdf_uninstalled": "Ask the operator to add sheet_forms.{kind} to {file} in {folder}.",
    "pdf_bad_map": "Ask the operator to correct sheet_forms.{kind} in {file} in {folder} and check the bindings.",
    "pdf_bad_value": "Check {box}. Use a valid check state or readable text up to {limit} characters.",
    "pdf_waiting": "Your export is waiting for a free PDF worker. You can leave this open.",
    "pdf_opening": "Opening balance from PDF · {amount} credits",
    "pdf_debt": "Include the debtor count and its contribution, between zero and both the count and minimum.",
    "pdf_suit": "Protection needs a valid armour name, AP and an optional DR.",
    "pdf_pair_limit": "{key} {value} must be between 0 and {limit} {maximum}.",
    "pdf_battle": "Battle base {base} plus weapon bonuses {bonus} differs from Battle {battle}. "
                  "Checks will use Battle {battle}.",
    "pdf_busy": "The PDF workers are busy. Please try again shortly.",
    "pdf_wrong": "Attach a readable, unencrypted copy of the installed fillable form. Keep the original fields.",
    "pdf_use_ship": "This is a manifest. A Warden can use /ship import in the linked channel.",
    "pdf_use_character": "This is a character sheet. Use /pdf import to make your own draft.",
    "pdf_ship_number": "Use /ship pdf for a manifest you can read.",
    "pdf_card": "Contractors and horrors have no fillable form. Open the card in Discord.",
    "pdf_select": "Choose your own character number with /pdf export sheet: or find it with /sheet.",
    "pdf_size": "Attach a filled PDF no larger than 1 MiB.",
    "pdf_fetch": "The download failed. Please attach the file again.",
    "pdf_failed": "The PDF could not be filled and checked. Ask the operator to check the installed form.",
    "pdf_changed": "The record changed while the file was being made. Request a new copy.",
    "pdf_ready": "Private PDF · {name}",
    "pdf_spill": "See notes.txt for the complete list.",
    "pdf_fit": "Check the printed fit of {boxes}. The editable values are intact.",
    "pdf_note": "• {box} · {why} {value}",
    "pdf_excluded": "Not taken · unsupported control or preset example",
    "pdf_unstored": "Not taken · no matching entry",
    "pdf_invalid": "Not taken · check the format or bounds",
    "pdf_room": "No room · kept out",
    "pdf_in_notes": "Saved under a heading in personal notes",
    "pdf_reminders": "Text only · imported as private reminders without automatic effects",
    "pdf_agrees": "Checked · matches, kept the stored value",
    "pdf_differs": "Does not match · kept the stored value",
    "pdf_crew": "Roster ignored · use /ship crew for passengers and others",
    "pdf_created": "Made draft #{sheet}. Review it in Edit before Finish.\n{notes}",
    "pdf_stale": "The ship changed. A Warden must run /ship import again to review the latest manifest.",
    "pdf_required": "A Warden must supply these valid fields for a new ship · {fields}.\n{notes}",
    "pdf_bounds": "A Warden must correct these limits before trying again.\n{notes}",
    "pdf_same": "No ship changes to confirm. A Warden can upload a revised manifest.\n{notes}",
    "pdf_pair": "{key} · {value}",
    "pdf_new": "New custom ship · No crew or others aboard. Confirm to post these values.",
    "pdf_warden": "Only a Warden can import a manifest in the linked campaign channel.",
}
