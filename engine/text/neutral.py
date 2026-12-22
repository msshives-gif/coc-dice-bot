"""Fallback wording for shared controls, indexed by language code."""

ENGLISH = {
    "screen_channel": "Open this in the original channel.",
    "channel_unresolved": "I couldn’t check this channel. Nothing changed.",
    "reply_refused": "I couldn’t reply here. Check the result before trying again.",
    "kv_roll_stored": "The roll was saved but I couldn’t show it here.",
    "con1d_private": "I couldn’t post in this channel. Only you can see this.",
    "un_not_notified": "Saved. I couldn’t notify the others.",
    "roll_footer": "Roll #{id}",
    "fx17d2_reason": "Effect of roll #{id}",
    "fx18x_npc_reason": "Result of roll #{id}",
    "rd_invalid": "Check the dice and numbers in your expression.",
    "rd_limits": "Use up to {terms} terms, {dice} dice, {sides} sides and numbers up to {number}.",
    "rd_result": "{expr} → {terms} = {total}",
    "adjust_invalid": "Enter a number for {field}. Use + or - for a change.",
    "resource_unknown_max": "{field} has no maximum yet.",
    "sfc_env_file_missing": "Settings file {path} is missing. Check the path.",
    "kit_activity": "Testing",
    "kit_id": "Enter the test bot’s application ID.",
    "kit_mismatch": "Expected {expected} but signed in as {actual}. Check the bot settings.",
    "kit_start": "Test bot using {path}",
    "sheets_list": "Your sheets",
    "sheets_empty": "You have no sheets yet.",
    "sheets_edit": "Edit",
    "sheets_finish": "Finish",
    "sheets_delete": "Delete",
    "sheets_delete_ask": "Delete {name} (#{id})? You can’t get this sheet back.",
    "sheets_value": "Value",
    "sheets_signed": "Now {value}. A number sets it. Use + or - to change it, or =-8 to set it to -8.",
    "sheets_next": "Next",
    "sheets_previous": "Previous",
    "sheets_view": "View sheet",
    "sheets_full": "You’ve reached your sheet limit. Delete a sheet to make room.",
    "action_confirm": "Confirm",
    "action_cancel": "Cancel",
    "action_cancelled": "Cancelled.",
    "action_already": "This was already saved.",
    "action_again": "This action is no longer available. Please start again.",
    "action_changed": "Something changed. Check the new details.",
    "action_gone": "This is no longer available.",
    "action_expired": "This has expired. Please start again.",
    "action_saved": "Saved.",
    "action_test_saved": "Saved test #{id}.",
    "action_private": "I couldn’t post in this channel. Only you can see test #{id}.",
}

CATALOGUES = {"en": ENGLISH}


def template(code: str, lang: str) -> str:
    return CATALOGUES.get(lang, {}).get(code, ENGLISH[code])
