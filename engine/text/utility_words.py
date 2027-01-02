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


# Shared delivery notices and the matching /help reminder.
PING_TEXT = {
    "missing": ("Discord says these people aren't in the server. I couldn't notify them.",
                "Discord 显示以下用户不在服务器中，未能通知他们。"),
    "channel": ("These people can't see the channel. I couldn't notify them.",
                "以下用户无法查看此频道，未能通知他们。"),
    "overflow": ("Discord allows 100 people per action. I couldn't notify these others.",
                 "每次操作最多通知 100 人。以下用户未收到通知。"),
    "failed": ("I couldn't confirm notification for these people. Please tell them directly.",
               "无法确认以下用户是否收到通知，请直接联系他们。"),
    "help": ("The bot tags you for visible changes others make to your sheet or a question or roll waiting for you. "
             "Requests tag the {role}.",
             "他人对角色卡作出你可见的更改，或有问题或掷骰等你处理时，机器人会提醒你。申请会提醒{role}。"),
}


def ping_text(key, lang):
    en, zh = PING_TEXT[key]
    return en + "\n" + zh if lang == "both" else zh if lang == "zh" else en
