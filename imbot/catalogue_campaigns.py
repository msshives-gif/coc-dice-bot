"""Words for the shared campaign commands, confirmations and GM review."""
CAMPAIGNS = {
    "camp_invitation_unlinked": "This place is no longer linked to the campaign that offered this action.",
    "camp_help": "Running a campaign",
    "camp_help_text": (
        "Use /gm invite to invite a player or approve their request. Review requests in /gm panel. "
        "Use /gm remove to release a player, close a request or revoke an invitation. "
        "As primary GM, use /gm assistant to grant or revoke the assistant role, /gm channel to link or unlink "
        "a channel, thread or whole forum, /gm rename to change the name and /gm end to archive the campaign."
    ),
    "camp_players": "Campaigns",
    "camp_players_text": (
        "Use /campaign info to see who plays here. Join with /campaign join and a finished character sheet. "
        "An invitation lets you join immediately. Otherwise a GM reviews your request. "
        "Only tests with your cast character in a linked place count for that campaign. "
        "Use /campaign leave to leave and keep the sheet. Start a campaign with /campaign create."
    ),
    "camp_elsewhere": (
        "**{name}** already plays in **{campaign}**. To play in both, use /sheet with `sheet` set to this sheet’s "
        "number and `name` set to a new name. Join the other campaign with the copy."
    ),
    "camp_ready": "Choose a finished character sheet. Drafts and combatant cards can’t join a campaign.",
    "camp_unavailable": "That sheet is unavailable. The player can apply again with a finished character sheet.",
    "camp_sheet_denied": "That number doesn’t match any of your sheets. Use /sheet to find your sheet number.",
    "camp_linked_role": "You don’t have the required GM role here. To act elsewhere, add `campaign` with its number.",
    "camp_delete": "Delete is off while this sheet plays in **{campaign}**. "
                   "To delete it, first use `/campaign leave campaign:{id}`.",
    "camp_created_channel": " This channel or thread is linked.",
    "camp_created": "You’re the GM of **{name}** (#{id}).{channel} Use /gm invite to invite a player.",
    "camp_info_ended": "The campaign linked here has ended.",
    "camp_info_none": "No campaign is linked here. To join one, add `campaign` with its number to /campaign join. "
                      "A primary GM can link this place with /gm channel.",
    "camp_quiet": "Until you link a place with /gm channel, nothing is announced. "
                  "Tell players to use `/campaign join campaign:{id}` with a finished sheet.",
    "camp_no_post": "No place is linked to this campaign, so nothing was announced.",
    "camp_invite_quiet": "No place is linked to this campaign, so nothing was announced. "
                         "Tell the player to use `/campaign join campaign:{id}` with a finished sheet.",
    "camp_info_title": "{name}",
    "camp_info_body": "GM {gm} · Campaign #{id} · Rules v{version}\n**Players**\n{players}",
    "camp_info_channels": "**Linked places**\n{channels}",
    "camp_info_playing": "You’re playing **{name}**.",
    "camp_info_join": "Use /campaign join with a finished sheet to ask to play here.",
    "camp_joined": "**{name}** joined **{campaign}**.",
    "camp_requested": "You asked to join **{campaign}** with **{name}**. A GM can review your request in /gm panel.",
    "camp_replaces": "This replaces your request for **{old}**.",
    "camp_post_joined": "{user} joined **{campaign}** with **{name}**. GM {gm}",
    "camp_post_requested": "{user} wants to join **{campaign}** with **{name}**. {gm}, review this in /gm panel.",
    "camp_post_replaces": "This replaces the request for **{old}**.",
    "camp_leave_not_member": "You’re not an active member of **{campaign}**. Choose a campaign you belong to.",
    "camp_leave_none": "You have no active campaign to leave.",
    "camp_leave_choose": "Choose the campaign you want to leave.",
    "camp_invited": "You invited {user} to **{campaign}**.",
    "camp_invite_approved": "You approved {user}’s request to join **{campaign}** with **{name}**.",
    "camp_post_invited": "{user}, {gm} invited you to **{campaign}**. Use /campaign join with a finished sheet.",
    "camp_post_approved": "{user} joined **{campaign}** with **{name}**. A GM approved the request.",
    "camp_assistant_added": "{user} is now an assistant GM of **{campaign}**.",
    "camp_assistant_removed": "{user} is no longer an assistant GM of **{campaign}**.",
    "camp_channel_linked": "Linked {channel} to **{campaign}**.",
    "camp_channel_unlinked": "Unlinked {channel} from **{campaign}**.",
    "camp_channel_inherited": "{channel} belongs to **{campaign}** through {parent}.",
    "camp_renamed": "Renamed **{old}** to **{new}**.",
    "camp_post_renamed": "{gm} renamed **{old}** to **{new}**.",
    "camp_missing_target": "Choose the player again with /gm remove.",
    "camp_leave_confirm": "Leave **{campaign}**? You keep your sheet and all its values.",
    "camp_revoke_invite": "Revoke {user}’s invitation to **{campaign}**?",
    "camp_close_request_plain": "Close {user}’s request to join **{campaign}**?",
    "camp_close_request": "Close {user}’s request to join **{campaign}** with {who}?",
    "camp_remove_player": "Remove {user} from **{campaign}**? They keep their sheet and all its values.",
    "camp_end_confirm": (
        "End **{campaign}** (#{id})? This permanently archives the campaign and unlinks all its places. "
        "Players keep their sheets and all their values.\n**Characters released ({n})** {who}"
    ),
    "camp_end_requests": "**Requests closed ({n})** {who}",
    "camp_end_invites": "**Invitations revoked ({n})** {who}",
    "camp_review_terms": "Things have changed. Check the details again.",
    "camp_name_changed": "The campaign is now called **{campaign}**.",
    "camp_character_renamed": "**{old}** is now called **{new}**.",
    "camp_invite_changed": "The invitation for {user} has changed.",
    "camp_request_changed": "The request from {user} has changed.",
    "camp_members_changed": "Membership changed for {who}.",
    "camp_request_gone": "{user} no longer has a pending request.",
    "camp_invite_gone": "{user} no longer has an invitation.",
    "camp_confirm": "Confirm",
    "camp_post_left": "{user} left **{campaign}** with **{name}**. GM {gm}",
    "camp_post_left_none": "{user} left **{campaign}**.",
    "camp_left": "You left **{campaign}**.",
    "camp_invite_revoked": "The invitation for {user} to join **{campaign}** was revoked.",
    "camp_request_closed": "The request from {user} to join **{campaign}** was closed.",
    "camp_post_removed_name": " (**{name}**)",
    "camp_post_removed": "{user}{name} was removed from **{campaign}**.",
    "camp_removed": "You removed {user} from **{campaign}**.",
    "camp_post_ended": "{gm} ended **{campaign}**. Characters released • {n}.",
    "camp_post_closed": "Requests and invitations closed • {closed}.",
    "camp_ended": "You archived **{campaign}** (#{id}). Characters released • {n}.",
    "camp_closed": "This campaign has ended. Its open questions are closed.",
    "camp_inactive": "This campaign is no longer active.",
    "camp_panel": "{name} · Join requests",
    "camp_panel_none": "There are no pending requests.",
    "camp_panel_more": "Use /gm panel with player to review someone outside this list.",
    "camp_select": "Review a request",
    "camp_review": "**{name}** (#{id}) · **{sheet}**",
    "camp_missing_sheet": "missing",
    "camp_request_line": "{user} wants to join with this sheet.",
    "camp_request_missing": "{user}’s sheet is missing. Deny this request and ask them to apply again.",
    "camp_approve": "Approve",
    "camp_deny": "Deny",
    "camp_back": "Back",
    "camp_replaced": "That request has changed or closed. Open /gm panel to see current requests.",
    "camp_approved_name": "You approved **{name}**.",
    "camp_approved": "You approved the request.",
    "camp_post_denied": "{user}’s request to join **{campaign}** was denied.",
    "camp_denied": "You denied the request.",
    "camp_deny_confirm": "Confirm",
    "camp_resume": "Resume",
    "camp_resume_prompt": "Resume the decision about denying {user}’s request.",
}
