"""Words for the shared campaign commands, confirmations and GM review."""
from engine.text.neutral import CAMPAIGN_NOTICES

TALENT_REQUEST = (
    "If a talent needs a GM, Confirm asks for approval. No XP is spent until approval. "
    "Use /xp requests to withdraw."
)

TALENT_PURCHASE = "\nTo buy a talent with XP in a campaign, use /xp spend talent:True. " + TALENT_REQUEST

CAMPAIGNS = {
    "retire_other_hit": "Attack #{number} on sheet #{sheet} stays with its owner and the GM.",
    "retire_manual": "manual ruling on attack #{number} for sheet #{sheet} (resolve it by hand)",
    "retire_unanswered": "Attack #{number} stays unanswered. The maker or GM can still choose No answer.",
    "retire_attack_window": "Attack #{number} stays on its post. This sheet loses its remaining choices.",
    "retire_fumble": "unrolled Fumble on #{number} (no roll made)",
    "retire_corruption": "pending Corruption choice (cancel without applying it)",
    "retire_corr_first": "Finish {decision} first with /wound corruption or ask the GM to use /cast corruption.",
    "retire_attack_back": "return blow on attack #{number} against sheet #{sheet} (no damage applied)",
    "retire_attack_target": "incoming hit on attack #{number} against sheet #{sheet} (no damage applied)",
    "retire_discarded": "Task #{task} {name} was cancelled when its lead deleted the sheet. This roll was discarded.",
    "retire_task": "Campaign task #{task} {name}. Deleting the lead closes it and discards all rolls waiting to count.",
    "retire_attempt": "<@{actor}> (#{number})",
    "retire_hidden_attempt": "a private roll",
    "retire_cancelled": "Task #{task} {name} closed because its lead’s sheet was deleted. Waiting rolls discarded · {rolls}.",
    "give_invite_action": "`/gm invite player:@player`",
    "give_fight": "Combat is in progress. {action}",
    "give_attack": "Attack #{number} against sheet #{sheet} awaits a decision. {action}",
    "give_attack_window": "The rollers can still change attack #{number} on its post. {action}",
    "give_attack_owner": "Only the attacking sheet’s current owner {who} can press No answer.",
    "give_attack_closer": "The attacking sheet’s current owner {who} or a campaign GM can press No answer.",
    "give_attack_moves": "The new owner can press No answer for attack #{number} in <#{channel}>.",
    "give_before_fumble": "Attack #{number} can expose a Fumble. First use No answer on /rolls number:{number} in <#{channel}>. {action} If the channel is unavailable, ask the host to move the sheet and record the Fumble as unrolled.",
    "give_fumble": "Fumble #{number} awaits the giver. {action} Use /rolls number:{number} in <#{channel}>, or permanently leave it unrolled via Offers sent > Review open choices. If the channel is unavailable, the host can also move the sheet and record it as unrolled.",
    "give_leave_fumble": "Leave Fumble #{number} unrolled",
    "give_unanswered": ("Attack #{number} in <#{channel}> must be settled before archiving or deleting the sheet. "
                        "{action} Open the private roll copy with /rolls number:{number}."),
    "give_task_place": "The opener must still own the finished sheet, have no campaign seat for it and use the original unlinked channel. Ask the host if that is impossible.",
    "give_task": "Personal task #{task} {name} in <#{channel}>. {action} If the channel is gone, ask the host.",
    "archive_task": "Personal task #{task}",
    "archive_fate": "Fate and roll choices on #{number}",
    "give_fate_window": "Fate or roll choice on #{number}. {action}",
    "infl_depart_roll": "Influence request on #{number}",
    "infl_depart_hidden": "an Influence request",
    "infl_depart_warning": "{name} · {request} will close.",
    "infl_depart_closed": "{name} · Closed {request}.",
    "give_influence": "The waiting Influence request will be released.",
    **CAMPAIGN_NOTICES,
    "sup_command": "Change the party’s Superiority for this encounter.",
    "sup_input": "Total for a new foe or Set. Change for Raise or Lower. Leave blank for the other actions.",
    "sup_do_prepare": "New foe · set preparation total",
    "sup_do_fight": "Start combat",
    "sup_do_end": "End combat · reset to preparation at zero",
    "sup_do_set": "Set",
    "sup_do_raise": "Raise",
    "sup_do_lower": "Lower",
    "sup_do_gain": "Gain",
    "sup_do_loss": "Loss",
    "sup_do_surprise": "Surprise round ends · party surprised foe",
    "sup_do_surprised": "Surprise round ends · foe surprised party",
    "sup_amount": "Enter a nonnegative amount for this action.",
    "sup_auto": "Leave amount blank for this action.",
    "sup_action": "Choose an action from /gm superiority.",
    "sup_large": "The bot can store up to nine digits for Superiority.",
    "sup_cap": "Preparation allows up to {cap}. Start combat before applying combat gains.",
    "sup_missing": "The GM needs to install the Superiority settings in the private content file.",
    "sup_signed": "{stamp} · Campaign #{campaign} · {action} · {old} → {state}",
    "sup_prepare": "Superiority {total} / {cap} · preparation",
    "sup_fight": "Superiority {total} · combat",
    "sup_manual": "GM tracks foes, turns, defeats, first Critical Wounds and surprises by hand. Use /gm superiority.",
    "sup_manage": "Choose New foe, then Start combat when the fight begins. Choose End combat after the fight. Recent changes",
    "sup_entry": "{stamp} · {action} → {total}",
    "sup_button": "Use Superiority · +{total} SL",
    "sup_inactive": "Superiority applies only to rolls made after the GM starts combat. GM, choose Start combat in /gm superiority.",
    "sup_opened_before": "The opening roll was made outside combat. Start a new opposed test or attack to use Superiority.",
    "sup_answered": "Use Superiority (+{total} SL)? The patron’s answer will apply only to the earlier reading. You’ll need to ask again.",
    "sup_boundary": "Campaign #{campaign} · {action} · Superiority {total}? Open rolls from this fight will permanently lose the option to use Superiority.",
    "sup_past": "This roll belongs to an earlier encounter. Its Superiority and Resolve comparison are no longer current.",
    "sup_before": "This roll was made outside combat. Superiority cannot be added to it.",
    "sup_unknown": "This roll has no recorded encounter. Superiority and the Resolve comparison are unavailable.",
    "sup_instant": "This check settled at once. A GM can correct the result by hand.",
    "sup_unchanged": "Superiority cannot change this reading. No use recorded.",
    "sup_uncompared": "No current combat comparison.",
    "sup_record_gain": "GM, record Gain with /gm superiority if this defeat counts.",
    "sup_record_loss": "GM, record Loss with /gm superiority if this is their first Critical Wound this fight.",
    "sup_reminder": "Superiority {total} · Roller only. Once per turn until your next turn. The total stays put.",
    "sup_bonus": "Superiority +{amount} SL · once per turn. The party keeps its total.",
    "sup_outside": "Superiority needs a cast member’s test in a linked campaign channel.",
    "sup_cast": "Only the roller using their own active cast sheet in a linked campaign can use Superiority.",
    "sup_used": "This test already used Superiority.",
    "sup_secret": "A secret GM test cannot use the player’s Superiority choice.",
    "sup_failure": "A condition forces this test to fail. Superiority is unavailable.",
    "sup_roller": "Only the player who rolled this test can use Superiority.",
    "sup_empty": "The party has no Superiority. Reopen /rolls after a gain.",
    "sup_resolve": "Resolve",
    "sup_compare": "At turn start the GM compares Superiority with Resolve. Handle morale and changes by hand, including an ally’s once-per-encounter Resolve reduction.",
    "sup_private": "{name} · Resolve {score} · {check}",
    "sup_over": "Superiority is higher. At turn start consider Desperate unless the GM rules otherwise.",
    "sup_under": "Superiority does not exceed this score.",
    "sup_zero": "At zero, consider defence of self or honour only.",
    "sup_help": "Superiority and Resolve",
    "sup_guide": (
        "A GM uses /gm superiority for the current foe. Check /campaign info or /gm panel. "
        "Choose New foe to prepare. Choose Start combat before the first round, including surprise. "
        "Choose End combat after the fight and any eligible retreat tests to reset to preparation at zero. "
        "In a fight, confirming End combat or New foe permanently closes Superiority on its open rolls. "
        "Record gains and losses by hand for plans, defeats, first Critical Wounds, shocks and retreats.\n"
        "In combat, press Use Superiority after a public cast roll and before settlement. "
        "Add the displayed total as SL. The party keeps it. Old encounters cannot use it. "
        "Each character may use it once per turn: count that by hand. Outside a linked campaign there is none.\n"
        "Enter Resolve and a number on a line in /combatant profile. The maker and campaign GMs see it privately. "
        "At turn start compare the effective score, using the leader where appropriate. "
        "If Superiority is higher, consider Desperate. The GM handles changes, surrender, flight and resistance. Once per encounter a qualifying ally can lower enemy Resolve by hand instead of costing the party Superiority."
    ),
    "secret_gm": "Only a current GM of this campaign can roll or reveal a secret test.",
    "secret_place": "Use /gm test in a place linked to the character’s campaign.",
    "secret_notice": "The GM rolled a test for **{name}**.",
    "secret_heading": "Campaign #{campaign} · Sheet #{sheet}",
    "secret_question": "Secret test · Campaign #{campaign} · Sheet #{sheet}",
    "roll_code": "Enter the six-character code shown on the roll.",
    "secret_shared": "Revealed · Use /rolls number:{number} in <#{channel}>.",
    "secret_blank": "Ask the sheet’s owner to fill in the missing score before you roll.",
    "secret_private": "Secret test · Only campaign GMs can see this result. No spending, rerolls or changes. "
                      "Reveal makes the result public here permanently and tries to post it.",
    "secret_reveal": "Reveal",
    "secret_done": "This test has already been revealed.",
    "secret_retry": "If the result isn’t in this channel, use Post again.",
    "secret_ack": "I couldn’t acknowledge that press. Nothing changed. Please try again.",
    "secret_blocked": "Revealed. I didn’t post the result.",
    "secret_ended": "This campaign has ended. Its secret tests stay hidden.",
    "secret_unlinked": "This place is no longer linked to the campaign that rolled the test. It stays hidden.",
    "secret_failed": "Revealed. I couldn’t confirm the post. Anyone here can read it with /rolls number:{number}. "
                     "Check the channel before posting again.",
    "secret_repost": "Post again",
    "secret_post_gm": "Only a current GM of this campaign can post the result again.",
    "secret_ended_post": "This campaign has ended. You can still read the revealed result here with /rolls.",
    "secret_unlinked_post": "This place is no longer linked to the campaign that rolled the test. "
                            "You can still read the revealed result here with /rolls.",
    "secret_final": "The GM rolled this test in secret. No Fate can be spent on it.",
    "camp_end_secrets": "Unrevealed secret tests that will stay hidden for good: {n}.",
    "request_approved": "This request was approved by {gm}.",
    "request_left": "{left} XP left.",
    "secret_unannounced": "I couldn’t confirm a table notice. The owner can see the notice on their sheet.",
    "secret_recent": "Your latest rolls and secret tests you can review here",
    "request_price": "**{name} (#{sheet}) · {label}**\nAsk a GM of campaign #{campaign} to approve **{cost} XP**? "
                     "You have {left} XP available. Confirm sends the request. Only approval spends XP.",
    "request_check": "GM to check · {reasons}",
    "request_hint": "Confirm sends a request. You can withdraw it in /xp requests before a GM answers.",
    "request_wait": "{talent} · {price} XP · waiting for a GM. No XP spent. Withdraw with /xp requests request:{number}.",
    "request_duplicate": "Already waiting for a GM. Withdraw with /xp requests request:{number}.",
    "request_post": "{sheet} · {talent} · waiting for a GM. Review with /gm talents request:{number} campaign:{campaign}.",
    "request_heading": "Request #{number} · Campaign #{campaign} · {sheet} · {talent}\n**As requested**",
    "request_now": "**Now** · costs {price} XP · {left} XP available",
    "request_recorded": "{name} · recorded Influence including talents",
    "request_none": "No matching talent request is waiting.",
    "request_other": "Other requests · {numbers}. Choose one with the request option.",
    "request_elsewhere": "Open this request in a place linked to campaign #{campaign} or in an unlinked place.",
    "request_approve": "Approve",
    "request_refuse": "Refuse",
    "request_reason": "Reason shared with the table (optional)",
    "request_withdraw": "Withdraw",
    "request_signed": "GM approved",
    "request_bought": "Approved · {talent} bought for {price} XP.",
    "request_refused": "Refused · {talent}. No XP spent.",
    "request_failed": "Couldn’t buy {talent}. {why} No XP spent.",
    "request_changed": "The price changed from {old} to {new} XP. Ask the player to request it again.",
    "request_balance": "This sheet has {left} XP available and needs {price} XP.",
    "request_new": "New check needed. {check}. Ask the player for a fresh request.",
    "request_step": "This is no longer the same purchase. A fresh request is needed.",
    "request_short": "Couldn’t buy {talent}. Not enough XP to pay {price} XP. No XP spent.",
    "request_withdrawn": "Request withdrawn · {talent}. No XP spent.",
    "request_taken": "Request cancelled · {talent}. Another taking of this talent was recorded. The request spent no XP.",
    "request_released": "Request cancelled · {talent}. This sheet left the campaign. No XP spent.",
    "request_cancel_by": "Request update · {actor} · Campaign #{campaign} · **{name}** (#{sheet})",
    "cast_waiting_card": "Waiting for {name}’s maker or a campaign GM to answer by <t:{until}:T>. "
                         "To decline, choose No defence. After the deadline the attacker can settle the attack in /rolls number:{id}.",
    "cast_pending": "Pending · {name}’s player or a campaign GM can apply or decline this part.",
    "cast_pending_wear": "Pending · {name}’s player or a campaign GM picks the armour worn down and applies it, or declines.",
    "cast_tie": "A tie at equal skill. The GM decides who wins.",
    "cast_tie_sheet": "A GM can record damage with /cast damage. Once settled, {name}’s player or a GM can close this part.",
    "cast_tie_card": "Once settled by hand, {name}’s maker or a campaign GM can close this part.",
    "cast_card": "Only the maker or a GM in the campaign where this card was made can use it here.",
    "cast_cards": "Your cards and cards you manage here",
    "cast_value": "{field} · {value}",
    "cast_answer": "Answered attack #{attack} · {answer}",
    "cast_attack": "Applied attack #{attack}.",
    "cast_attack_back": "Applied the blow back from attack #{attack}.",
    "cast_attack_declined": "Declined this part of attack #{attack}.",
    "cast_attack_manual": "Closed the tie on attack #{attack} after the table settled it by hand.",
    "cast_gm": "Only a current GM of this campaign can change its cast sheets.",
    "cast_target": "Choose a sheet in this campaign’s active cast.",
    "cast_place": "The link here changed. Start again and specify the campaign number.",
    "camp_change_unlinked": "Nothing was posted because this place isn’t linked to that campaign. "
                            "Each owner can see the change on their sheet.",
    "cast_empty": "There are no characters in this campaign yet. Invite a player with /gm invite.",
    "cast_missing": "I can’t use **{name}** (#{sheet}). Check the cast with /campaign info before trying again.",
    "cast_ask_award": "Only a GM of **{name}** (#{id}) can award XP to this character. Ask {gms}.",
    "cast_ask_session": "Only a GM of **{name}** (#{id}) can start the session. Ask {gms}.",
    "cast_ask_refund": "Only a GM of the campaign that gave this award can take it back while you’re playing. "
                       "Your GMs in **{name}** (#{id}) are {gms}.",
    "cast_no_award": "{sheet} · A GM here can only take back the latest award if this campaign gave it. Check the XP log.",
    "cast_other_award": "Campaign #{id} gave this award. Only its GMs can take it back while this sheet plays "
                        "there. Nobody can take it back while the sheet plays elsewhere. Once it plays in no "
                        "campaign, the owner can take it back in the XP log. The latest award must come first.",
    "cast_reason": "Give a reason for the award.",
    "cast_spent": "Only {left} XP remain. Ask the player to undo spending in the XP log before taking back {cost} XP.",
    "cast_blocked": "{sheet} · {why} Nothing changed.",
    "cast_scores": "Ask the sheet’s owner to enter {which} so I can check the maximum and any Critical Wound.",
    "cast_fumble": "Conditions to check before recording anything · {which}. Nothing was added. "
                   "GM, use `/cast condition sheet:{sheet} campaign:{campaign}`. "
                   "Owner, use `/condition add sheet:{sheet}`. Only one of you should add each condition.",
    "cast_remains": "Still on the sheet · {conditions}. Remove only what treatment ended. "
                    "GM, use `/cast remove-condition sheet:{sheet} campaign:{campaign}`. "
                    "Owner, use `/condition remove sheet:{sheet}`.",
    "cast_over": "{wounds} Wounds are above the maximum of {maximum}. The next Damage or healing counts from "
                 "{maximum}. GM, ask the owner to check the score. Only the owner can correct Wounds under Edit.",
    "cast_step": "{name} · same step.",
    "cast_source": "{name} · source added · {source}",
    "cast_duration": "{name} · duration added · {until}. The GM decides which duration applies.",
    "cast_part": "GM change · part {part} of {total}",
    "cast_sheet": "**{name}** (#{sheet})",
    "cast_question": "**{name}** · Campaign #{id}",
    "cast_menu_by": "a GM · {time} UTC",
    "cast_by": "GM {gm} · <t:{when}:f>",
    "cast_notice": "{by} · Campaign #{campaign} · **{name}** (#{sheet})",
    "cast_refreshed": "New session. Fate refreshed and session talents ready.",
    "cast_fate": "Available Fate {old} → {new}",
    "cast_restored": "Ready again · {talent}",
    "cast_log": "GM changes",
    "cast_latest": "**Latest GM change**\n{change}",
    "cast_xp_hint": "Your GM awards XP. Use /xp manual for an agreed expense. Select a purchase to take it back.",
    "cast_xp_empty": "No XP entries yet. A GM can use /gm award.",
    "cast_award_command": "Award XP to one or all. Reason saved on sheets, public only if linked.",
    "cast_award_everyone": "Set True for every cast member. Leave sheet empty for this choice.",
    "cast_award_missing": "As GM, choose one sheet or set everyone to True for the whole cast.",
    "cast_award_conflict": "As GM, drop everyone to award one sheet or drop sheet to award the whole cast.",
    "camp_invitation_unlinked": "This place is no longer linked to the campaign that offered this action.",
    "camp_help": "Running a campaign",
    "camp_help_text": (
        "Use /gm invite to invite a player or approve their request. Review requests in /gm panel. "
        "Use /gm remove to release a player, close a request or revoke an invitation. "
        "As primary GM, use /gm assistant to grant or revoke the assistant role, /gm channel to link or unlink "
        "a channel, thread or whole forum, /gm rename to change the name and /gm end to archive the campaign. "
        "Read a sheet with /gm sheet or get a private copy with /gm pdf. For /gm award choose one sheet or set everyone to True for the whole cast. "
        "Review the recipients before confirming. Reverse an award with /gm take-back "
        "and start a session with /gm session. For injuries and mishaps use /cast damage, /cast critical, /cast heal, "
        "/cast treat, /cast condition, /cast remove-condition and /cast fumble. Review talent requests with /gm talents."
    ),
    "camp_help_more_text": (
        "Make a card with /combatant new. Use /combatant profile for one name and total per line. "
        "Add /combatant weapon with its score and a catalogue entry or type a weapon. "
        "Check /combatant list privately. Use /combatant edit or /combatant disarm to update a card.\n"
        "The maker and campaign GMs can choose a card under sheet in /attack, /test or /answer. "
        "For two cards, open /test opposed:True and use /answer with the other card. "
        "Use /gm superiority. Enter Resolve in /combatant profile. Track turns and morale by hand.\n"
        "Catalogue guns start full. For a typed gun give distance and capacity, or skip capacity for manual ammo. "
        "Use /combatant list card:N for Reload or Count by hand. Check supplies and actions yourself.\n"
        "You can answer for those cards, apply or decline a cast member’s part of an attack and close a tie.\n"
        "Use `/gm test` in a linked place to roll in secret for a cast character or card. Include situational modifiers now. "
        "Current GMs can reopen the result here with `/rolls number:N`. Keep the number for older tests. "
        "Reveal makes the result public here permanently and tries to post it. No Fate can be spent on it.\n"
        "Use `/patron action:private` to work alone, or open GM view on /patron to take over, complete "
        "private steps, finish or edit. The shared screen updates in place. A private draft shows only its start and finish.\n"
        "In GM view choose Party sheet or GM sheet. Attach a filled PDF to `/patron sheet:file` to review it privately before saving.\n"
        "After Finish, choose Influence to reveal a score or let players follow it. Choose Liabilities to reveal one. "
        "Choose Payment grade to change which rate appears first. Review Influence requests in /gm panel. "
        "Apply privately, confirm a public reveal or decline. Post again retries a saved answer."
    ),
    "camp_players": "Campaigns",
    "camp_players_text": (
        "Use /campaign info to see who plays here. Join with /campaign join and a finished character sheet. "
        "An invitation lets you join immediately. Otherwise a GM reviews your request. "
        "In a campaign the GM awards XP and starts the session.\n"
        "A GM may roll a test for you in secret. Until Reveal, you’re told only that it happened.\n"
        + TALENT_REQUEST + " You or a GM can apply or decline your part of a campaign attack. "
        "Only tests with your cast character in a linked place count for that campaign. "
        "Use /campaign leave to leave and keep the sheet.\n"
        "Use `/patron action:create` to build together. Open /patron to continue or read it.\n"
        "Press Sheet (PDF) on the finished patron for a private copy of the party sheet.\n"
        "Open the patron from your cast sheet. Influence shows the last values shared with you.\n"
        "Ask for patron’s Influence on your test. Withdraw there or check your sheet for the GM’s answer.\n"
        "Use /campaign create in your play channel to become GM. Running a campaign then appears in this menu."
    ),
    "camp_elsewhere": (
        "**{name}** already plays in **{campaign}**. To play in both, make a copy with "
        "`/sheet sheet:{sheet} name:New name`. Choose a new name and join the other campaign with the copy."
    ),
    "camp_ready": "Choose a finished character sheet. Drafts and combatant cards can’t join a campaign.",
    "camp_attack_target": "That number isn’t a target here. Check the number. For a character sheet, "
                          "have its owner roll a test here first with that sheet.",
    "camp_unavailable": "That sheet is unavailable. The player can apply again with a finished character sheet.",
    "camp_sheet_denied": "That number doesn’t match any of your sheets. Use /sheet to find your sheet number.",
    "camp_linked_role": "You don’t have the required GM role here. To act elsewhere, add `campaign` with its number.",
    "camp_delete": "Delete is off while this sheet plays in **{campaign}**. "
                   "To delete it, first use `/campaign leave campaign:{id}`.",
    "camp_created_channel": " This channel or thread is linked.",
    "camp_created": "You’re the GM of **{name}** (#{id}).{channel} Use /gm invite to invite a player.",
    "camp_info_ended": "The previous campaign here ended and was unlinked.",
    "camp_info_none": "No campaign is linked here. To join one, add `campaign` with its number to /campaign join. "
                      "A primary GM can link this place with /gm channel.",
    "camp_quiet": "Until you link a place with /gm channel, nothing is announced. "
                  "Tell players to use `/campaign join campaign:{id}` with a finished sheet.",
    "camp_no_post": "No place is linked to this campaign, so nothing was announced.",
    "camp_posted_in": "The signed announcement was posted in <#{channel}>.",
    "camp_invite_quiet": "No place is linked to this campaign, so nothing was announced. "
                         "Tell the player to use `/campaign join campaign:{id}` with a finished sheet.",
    "camp_info_title": "{name}",
    "ruling_R1": "R1 · Automatic outcomes (187–188)",
    "reading_R1": "Protected",
    "ruling_R2": "R2 · Negative tens (187)",
    "reading_R2": "Round toward zero",
    "ruling_R3": "R3 · SL adjustments (187, 191, 220)",
    "reading_R3": "Apply in sequence",
    "ruling_R5": "R5 · Ordinary doubles (188, 213)",
    "reading_R5": "No attack note",
    "ruling_R6": "R6 · Manifesting doubles (162, 188)",
    "reading_R6": "Conditional reminder",
    "ruling_R7": "R7 · Opposed zero SL (190)",
    "reading_R7": "Pass beats failure",
    "ruling_R8": "R8 · Opposed tie (190)",
    "reading_R8": "Compare modified scores",
    "ruling_R9": "R9 · Opposed defeat (190, 220)",
    "reading_R9": "Can reroll a pass",
    "ruling_R11": "R11 · Opening Fate purchases (220)",
    "reading_R11": "No rule cap",
    "ruling_R12": "R12 · Later SL purchases (220)",
    "reading_R12": "No rule cap",
    "ruling_R13": "R13 · Fate rerolls (191, 220)",
    "reading_R13": "One",
    "ruling_R14": "R14 · Earlier adjustments (191, 220)",
    "reading_R14": "Carry forward",
    "ruling_R15": "R15 · Chosen result (189, 220)",
    "reading_R15": "Keep digit order",
    "ruling_R16": "R16 · Buying SL after choosing (220)",
    "reading_R16": "Allowed",
    "ruling_R17": "R17 · Replacement after choosing (220)",
    "reading_R17": "Closed",
    "ruling_R18": "R18 · Choose and buy together (220)",
    "reading_R18": "Separate actions",
    "ruling_R19": "R19 · Burning Fate (220)",
    "reading_R19": "Requires available Fate",
    "ruling_R20": "R20 · Burning extra Fate (220, 230)",
    "reading_R20": "Unavailable",
    "ruling_R21": "R21 · Fate payment (220, 230)",
    "reading_R21": "Choose pool",
    "ruling_R24": "R24 · Adjustment window (bot)",
    "reading_R24": "30 min from roll or selection",
    "ruling_R25": "R25 · Contest answer (bot)",
    "reading_R25": "30 min from opening",
    "ruling_R27": "R27 · New session (220, 230)",
    "reading_R27": "Keep open offers",
    "camp_info_body": "GM {gm} · Campaign #{id}\n**Players**\n{players}",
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
    "camp_channel_notice": "The GM linked this channel to **{campaign}** (#{id}). Tests here count when you use your character in this campaign. Join with `/campaign join`.",
    "camp_channel_unlinked_notice": "This channel is no longer linked to **{campaign}** (#{id}). Tests here no longer count for that campaign.",
    "camp_channel_still_linked": "The direct link to **{campaign}** (#{id}) was removed. Tests here still count when you use your character in that campaign.",
    "camp_channel_forum": "No notice was posted in {channel}. A forum only accepts messages inside its posts.",
    "camp_channel_unverified": "Change saved. No notice was posted in {channel} because I couldn’t verify the channel’s current link.",
    "camp_channel_unposted": "I couldn't post the channel notice in {channel}.",
    "camp_channel_unlinked": "Unlinked {channel} from **{campaign}**.",
    "camp_channel_inherited": "{channel} belongs to **{campaign}** through {parent}.",
    "camp_renamed": "Renamed **{old}** to **{new}**.",
    "camp_post_renamed": "{gm} renamed **{old}** to **{new}**.",
    "camp_missing_target": "Choose the player again with /gm remove.",
    "camp_leave_confirm": "Leave **{campaign}**? You keep your sheet and all its values.",
    "camp_leave_character": "Leave **{campaign}** with **{name}**? You keep your sheet and all its values.",
    "camp_revoke_invite": "Revoke {user}’s invitation to **{campaign}**?",
    "camp_close_request_plain": "Close {user}’s request to join **{campaign}**?",
    "camp_close_request": "Close {user}’s request to join **{campaign}** with {who}?",
    "camp_remove_player": "Remove {user} from **{campaign}**? They keep their sheet and all its values.",
    "camp_end_confirm": (
        "End **{campaign}** (#{id})? This permanently archives the campaign and unlinks all its places. "
        "Players keep their sheets and all their values.\n**Characters released ({n})** {who}"
    ),
    "camp_end_requests": "**Join requests closed ({n})** {who}",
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
    "camp_post_closed": "Join requests and invitations closed • {closed}.",
    "camp_ended": "You archived **{campaign}** (#{id}). Characters released • {n}.",
    "camp_closed": "This campaign has ended. Its open questions are closed.",
    "camp_inactive": "This campaign is no longer active.",
    "camp_applicant": "{index}. {player} · {name}",
    "camp_application": "{index}. {name}",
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
