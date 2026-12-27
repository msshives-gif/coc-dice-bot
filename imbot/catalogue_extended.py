"""Public task cards and private directions."""
EXTENDED = {
    "ext_group": "Track extended tests over several rolls.",
    "ext_open": "Start a public task here as campaign GM or on your own sheet outside a campaign.",
    "ext_list": "See open tasks for a character here, including rolls still waiting to count.",
    "ext_count": "Accept all waiting rolls together as one attempt. This ends their adjustments.",
    "ext_edit": "Edit a total, goal or attempt limit, exclude a roll, close or cancel.",
    "ext_task": "Public task number here. Leave difficulty blank for the task default. Its modifier still applies.",
    "ext_maximum": "Optional public attempt limit. Leave secret deadlines out.",
    "ext_pace": "Public time per attempt or deadline. The table tracks time.",
    "ext_needed": "Total SL needed to finish.",
    "ext_modifier": "Change to each roll’s target, on top of difficulty.",
    "ext_adjust": "Replacement total, goal or attempt limit. Use 0 to remove the limit.",
    "ext_correct": "Correct",
    "ext_goal": "Change goal",
    "ext_limit": "Change attempt limit",
    "ext_none": "Unlimited",
    "ext_confirm": "End task #{id} · {name}? Result · {state}\n{action}\n{warning}",
    "ext_confirm_end": "End task #{id} · {name} as {state}?\n{warning}\nConfirm ends the task. Cancel keeps it open.",
    "ext_will_discard": "This will discard waiting rolls · {rolls}. Fate stays spent.",
    "ext_no_discard": "No waiting rolls to discard.",
    "ext_former": "Former lead",
    "ext_departed": "The lead left. A current GM can close or cancel with /extended edit.",
    "ext_left": "Open tasks for this character · {tasks}. A GM can close or cancel in the original channel.",
    "ext_archive": "Closed at campaign end",
    "ext_end_tasks": "This will close these tasks · {tasks}.",
    "ext_archived": "Closed tasks · {tasks} · {by}",
    "ext_archived_rolls": "Closed tasks · {tasks}. Waiting rolls discarded. Fate stays spent. · {by}",
    "ext_unlink": "Still open in this campaign · {tasks}. Relink each original channel to manage its tasks.",
    "ext_close": "Close",
    "ext_cancel": "Cancel",
    "ext_exclude": "Exclude roll",
    "ext_number": "For Exclude roll only. Choose one waiting roll made in error. Fate stays spent.",
    "ext_excluded": "Excluded roll #{test} · Fate stays spent",
    "ext_wrong_roll": "For Exclude roll, give one waiting roll number and no amount. Otherwise leave number blank.",
    "ext_denied": "Only a current GM here can manage a campaign task. Outside campaigns, use your own finished sheet.",
    "ext_missing": "Choose a task in this channel and its original campaign, or your own solo task here.",
    "ext_sheet": "Choose a finished cast sheet here, or your own finished sheet outside a campaign.",
    "ext_bad": "Give a short task name, positive goal and valid difficulty. Keep the pace on one line.",
    "ext_amount": "Enter a total, positive goal or limit (0 removes the limit). Leave amount blank for Close or Cancel.",
    "ext_public": "Use /test with a character and a public task. A secret result would give itself away in the total.",
    "ext_opposed": "A task takes separate rolls. Resolve any opposition by hand and correct the total if needed.",
    "ext_influence": "Roll #{test} awaits a patron decision. A GM must answer or the player must withdraw before counting.",
    "ext_private": "Counted without private patron adjustments · {rolls}. Correct the total by hand if needed.",
    "ext_wait": "This character already rolled for this attempt. Finish adjustments on /rolls number:{test} first.",
    "ext_changed": "That attempt has ended. Check /extended list before rolling again.",
    "ext_empty": "No open tasks for this character here.",
    "ext_no_rolls": "No rolls to count. Use /test with this task number first.",
    "ext_unreadable": "A waiting result is unavailable. Check /rolls before closing the task.",
    "ext_pending": "Waiting for /extended count · roll #{test} · {subject} · {delta:+} SL",
    "ext_preview": "Task #{id} · {name} · {delta:+} SL pending · {total} of {needed} banked. {who} uses /extended count.",
    "ext_marginal": "On a task, {zero} SL counts as {delta:+} SL.",
    "ext_failure": "A total below zero fails the task immediately, even on the first attempt.",
    "ext_counted": "Task #{id} · {name} · {delta:+} SL counted · {total} of {needed} · {state}",
    "ext_void": "Task #{id} · {name} · roll discarded · {total} of {needed} · {state}",
    "ext_ended": "Task #{id} · {state}. No more attempts.",
    "ext_state_open": "Open",
    "ext_state_complete": "Complete",
    "ext_state_negative": "Failed · below zero",
    "ext_state_exhausted": "Failed · out of attempts",
    "ext_state_closed": "Closed",
    "ext_state_cancelled": "Cancelled",
    "ext_gm": "The GM",
    "ext_owner": "The owner",
    "ext_title": "**Task #{id} · {name}** · {character} (#{sheet}) · **{total} of {needed} SL** · {state}",
    "ext_terms": "{subject} · {difficulty} · modifier {modifier:+} · attempts {attempts}{limit} · {pace}",
    "ext_clock": "Timing by hand",
    "ext_next": "Use /test task:{id} with the agreed subject. Helpers roll too, without help Advantage. "
                "{who} uses /extended count once all adjustments are done.",
    "ext_solo": "Use /test task:{id} with the agreed subject. Finish adjustments, then use /extended count. Solo task.",
    "ext_manual": "By hand · pace, deadlines, allowed skills, opposition, patron decisions and special consequences. "
                  "Secret tests stay separate because the total would reveal their effect.",
    "ext_opened": "Opened",
    "ext_accepted": "Counted together · {rolls} · net {delta:+} SL",
    "ext_part": "roll #{test} {delta:+} SL",
    "ext_discarded": "Discarded waiting rolls · {rolls}. Fate stays spent.",
    "ext_edited": "{action} · {old} → {new}",
    "ext_signed": "{action} · {by}",
    "ext_by": "<@{actor}> · <t:{when}:f>",
    "ext_stale": "Saved. The opening post could not be updated. Use the latest signed task post.",
    "help_extended": "Extended tests",
    "help_extended_text": (
        "For work over several attempts, the GM uses `/extended open` in the linked channel. "
        "Outside campaigns the owner can track a solo task on a finished sheet. Agree on the target, "
        "difficulty, timing and any attempt limit. Everyone here sees those settings.\n"
        "Use `/test task:N` with the agreed subject. Each helper rolls once too. Ask before changing skills. "
        "Difficulty defaults to the task setting. Its modifier adds to yours. Finish Fate and other changes first. "
        "Check `/extended list`, then the GM or solo owner uses `/extended count`. "
        "It totals everyone’s latest SL before checking for failure. A marginal pass gives +1, a marginal miss −1. "
        "Reach the goal to finish. Drop below zero or run out of attempts short of the goal and you fail.\n"
        "Answer or withdraw patron requests first. Only shared adjustments count. Check private ones by hand.\n"
        "Use `/extended edit` to exclude a roll, replace the total, goal or attempt limit (0 clears it), close or cancel. "
        "Confirm any edit that ends the task. Waiting rolls are discarded and Fate stays spent. "
        "Open a new one to retry. Handle time, secret deadlines, opposition, special consequences and "
        "patron decisions by hand. Secret tests cannot join a public task."
    ),
}
