"""Shared words for table utilities and reports."""

TABLE_UTILITIES = {
    "rep_roll": "A roll number you can see in this channel (/rolls)",
    "rep_text": "What looked wrong? Up to {limit} characters. One report per person every 20 s in this game.",
    "rep_unrecognised": "Roll number not recognised here. Saved without it.",
    "rep_campaign": "campaign channel",
    "rep_channel": "other channel",
    "rep_dm": "DM",
    "rep_cli": "Read local bug reports.",
    "rep_db": "SQLite database path",
    "rep_list": "List open reports",
    "rep_all": "Include closed reports",
    "rep_show": "Show a report and its game context",
    "rep_share": "Print the reporter's shareable file",
    "rep_unavailable": "No shareable file was saved for report #{id}.",
    "rep_close": "Close a report",
    "rep_note": "Closing note",
    "rep_reopen": "Reopen a report",
    "rep_missing_db": "No database at {path}.",
    "rep_missing": "No report #{id}.",
    "rep_status": "Report #{id} is {status}.",
    "rep_open": "open",
    "rep_closed": "closed",
    "rep_already_closed": "Report #{id} was already closed. The note was not changed.",
    "rep_none": "No matching reports.",
    "rep_error": "Could not read or update reports: {error}",
    "wl_now": "just now",
    "wl_minutes": "{n} min ago",
    "wl_hours": "{n} hr ago",
    "wl_yesterday": "yesterday",
    "wl_days": "{n} days ago",
    "utility_title": "Free dice and bug reports",
    "utility_help": "Use /roll expr:2d6+1 for public dice. Add or subtract dice and whole numbers. "
                    "No sheet changes or history. Find recorded tests with /rolls by number or permanent code.\n"
                    "Send /report text:description privately to the host with recent activity. "
                    "Use up to 1,000 characters, once per person every 20 seconds per game. "
                    "Check any attached file for spoilers before sharing.",
}
