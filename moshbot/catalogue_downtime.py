"""Words for the ledger, courses and time in port."""
DOWNTIME = {
    "dock_help": "Credits and downtime",
    "dock_guide": "Use /credits change with a reason to add or spend, then Confirm. See Credit history on /sheet. "
                  "Agree salary, hazards and expenses by hand. Use /credits debtors for serious debts to dangerous parties. "
                  "Track names by hand. Count a party once from first qualifying loan until clear. "
                  "Handle loans and interest yourself. A survivor can press +1 High Score once on the Warden’s "
                  "session post or use /downtime survived here. No game bonus.\n"
                  "Wardens use /warden pay for one sheet or the cast, /warden adjust for Debtors and High Score "
                  "(including unlinked claims), /warden complete to finish and /warden close to drop a paid step. "
                  "Signed reasons are visible to the table.",
    "dock_guide_leave": "Agree safety, port, time and penalties with the Warden. /downtime shore rolls the price. "
                        "Confirm payment on the post, then pick the Save sign. On success choose a separate "
                        "conversion sign if offered. If totals differ, agree the reading and press it. Use /downtime allocate for each share. No Stats.\n"
                        "Use /downtime train then Confirm to pay. Agree elapsed time and any tutoring by hand. "
                        "Use /downtime complete and Confirm. A service contract is taken as its course: in /downtime train "
                        "choose the skill marked service contract. It needs its own check, then /downtime service "
                        "if you live. Reopen with /downtime status. Include skill for one agreed learned skill "
                        "on the Save or service check. Booking and training posts are public.",
    "dock_open": "Starting credits",
    "dock_log": "Credit history",
    "dock_empty": "No credit entries on this sheet.",
    "dock_money": "Use /credits change for agreed pay, expenses or corrections. Settle rates and interest by hand.",
    "dock_delta": "{delta} cr · {old} → {new} · {reason}",
    "dock_short": "Need {price} cr. Only {have} cr available. Nothing charged. Settle borrowing by hand.",
    "dock_reason": "Use a nonzero signed amount. For credits give a short reason without @.",
    "dock_one_debtor": "Only 1 debtor recorded. The count cannot go below zero.",
    "dock_negative": "Only {count} debtors recorded. The count cannot go below zero.",
    "dock_cap": "This increase would push Minimum Stress above the Stress cap of {cap}. Check the debtor count.",
    "dock_solo_floor": "Minimum Stress includes debt. Lower the count by one with /credits debtors sheet:{sheet} amount:-1 if a debt has ended.",
    "dock_floor": "Minimum Stress includes debt. For an agreed lower total the Warden can use "
                  "/warden adjust sheet:{sheet} field:minimum amount:{amount} whole:True.",
    "dock_override": "Whole minimum ruling. Debtor contribution {old} → {new}. Only the remainder reverses on payoff.",
    "dock_debt": "Count each dangerous party once for a serious obligation. Add on first qualifying debt, remove "
                 "when clear. Only the count is stored. Track names, loans, interest and collection by hand.",
    "dock_included": "Minimum Stress includes {points} from debtors.",
    "dock_parties": "Debtors {n} · +{points} Minimum Stress included. Track names, loans and interest by hand.",
    "dock_copy": "Copied from #{sheet} · {amount} cr carried.",
    "dock_floors": "Minimum Stress {minimum} includes {points} from debtors. Treat the whole total → {whole} "
                   "({remaining} reversible) or keep the debt part → {keep} ({points} reversible).",
    "dock_same_floor": "Minimum Stress {minimum} → {keep}. The {points} from debtors stay.",
    "dock_apply": "Patient or Warden, press the agreed reading to apply care.",
    "dock_whole": "Treat whole minimum · {n}",
    "dock_keep": "Keep debt part · {n}",
    "dock_applied_whole": "Treated the whole minimum → {whole}. Protecting all {points} from debtors would leave "
                          "{keep}. Only {remaining} can now reverse on payoff.",
    "dock_applied_keep": "Kept the {points} from debtors → {keep}. Treating the whole minimum would leave "
                         "{whole} and only {remaining} reversible on payoff.",
    "dock_reoffer": "Minimum Stress or the debt part changed. Check the sheet and offer /treat again without rerolling.",
    "dock_title": "Credits and survival",
    "dock_account": "{credits} cr · High Score {survived}",
    "field_debtors": "Debtors",
    "field_survived": "High Score",
    "dock_survived": "+1 High Score",
    "dock_member": "Only a survivor in this session’s cast can claim, once, in the campaign’s linked channel. Without one, ask the Warden for /warden adjust sheet:<number> field:High Score amount:1.",
    "dock_claimed": "Already claimed for this session. High Score was counted once.",
    "dock_rulers": "Only the owner or this campaign’s Warden can choose the reading.",
    "dock_close_only": "Give an unfinished paid course skill or omit skill for a paid stay before its Save.",
    "dock_close": "Close step · {name} (paid {cost} cr). No benefits, charge or refund. For an agreed refund use /warden pay.",
    "dock_owner": "Only this character’s owner can take that step.",
    "dock_missing": "Ask the operator to install the private downtime tables.",
    "dock_already_paid": "That quote was paid. Check /downtime status for any remaining steps.",
    "dock_already_cancel": "That quote was cancelled. Nothing was charged.",
    "dock_already_used": "That roll was taken. See /rolls for the result.",
    "dock_already_finished": "That course was completed. Check /downtime status for any remaining steps.",
    "dock_already_closed": "The Warden closed that booking before the Save.",
    "dock_stale": "No matching step is open. Check /sheet or reopen current steps with /downtime status.",
    "dock_time": "{name} · {years:g} years. Track time and any exceptions by hand. Use /downtime complete when ready.",
    "dock_contract": "This contract has a fixed term. Omit full_time.",
    "dock_contract_mark": "service contract",
    "dock_service": "Contract ends with a {label} check. A critical failure kills the character.",
    "dock_skill": "Choose a listed skill by name or code.",
    "dock_cast_short": "Sheet #{sheet} has {have} cr and needs {price}. Nothing charged to anyone.",
    "dock_known": "This skill is already learned or training is underway.",
    "dock_needs": "Before starting this course, meet the prerequisite. {why}",
    "dock_finish": "{name} · Finish after {years:g} years or the agreed term.",
    "dock_held": "Already on the sheet. Close the course without a duplicate.",
    "dock_check": "{name} · Owner, choose a sign for {label} after the agreed time. Reopen with /downtime status. "
                  "Include skill there to use one agreed learned skill.",
    "dock_roll": "Roll {name}",
    "dock_duplicate": "Settle any fixed benefit already held at the table. No extra pick was added.",
    "dock_link": "Choose a linked skill. {why}",
    "dock_low": "{name} cannot lose {n} without falling below zero. Choose another Stat.",
    "dock_fatal_loss": " Excess Stress left a loss of {n} unresolved. Scores stayed unchanged. The Warden rules on it.",
    "dock_fixed": "Keep or gain {skills} and the {career} response. Keep your original class.",
    "dock_response": "Additional response on failed Panic",
    "dock_pick": "Use /downtime service for new skills · {tier} × {n}",
    "dock_alt": " or {tier} × {n}",
    "dock_shift": ". Choose another Stat to lose {n}. Confirming also raises {stat} by {n}.",
    "dock_killed": "Killed in service. Retire this character by hand. Use /sheet for a replacement.",
    "dock_missing_picks": "If no full set is available, omit the skills and settle replacements by hand.",
    "dock_manual": "No full set of new skills available. Resolve the extra skills with the Warden by hand.",
    "dock_added": "Learn {skills}.",
    "dock_choices": "Check the choices. {terms}",
    "dock_ports": "Choose an agreed safe port from {names}.",
    "dock_pending": "Finish the existing stay or cancel an unpaid quote. Use /downtime status.",
    "dock_dice": "Dice {dice} (total {total})",
    "dock_replaces": "This replaces a cancelled quote.",
    "dock_quote": "{name} · {dice} × {rate} = {cost} cr. Agree availability, time and short-stay penalties by hand.",
    "dock_confirm": "Confirm · pay {cost} cr",
    "dock_decline": "Cancel quote",
    "dock_cancel": "Cancelled {name} at {cost} cr. Nothing charged.",
    "dock_fail": "No conversion. Stress reset to {floor}.",
    "dock_fail_critical": "No relief or conversion.",
    "dock_panic": " Panic required. Resolve any overflow first.",
    "dock_charged": "Failure cost applied once · {n} Stress, subject to overflow.",
    "dock_manual_cost": "Automatic Stress is off. Settle the {n} Stress failure cost by hand.",
    "dock_none": "No points to allocate.",
    "dock_basis": "Above minimum · {above} points. All current Stress · {current} points. Both include the port limit. "
                  "Owner or Warden, press the agreed reading.",
    "dock_above": "Above minimum · {n}",
    "dock_current": "All current Stress · {n}",
    "dock_chosen": "Chosen conversion · {choice}.",
    "dock_pool": "Up to {n} points. Choose a sign for {dice}d{die}{sign} separately. Reopen with /downtime status.",
    "dock_convert": "Convert",
    "dock_converted": "Conversion · {dice} before the Stress limit.",
    "dock_split": "Unallocated points · {n}. Use /downtime allocate for one Save at a time, one point per increase. Choose from {saves}.",
    "dock_done": "No shore leave points left.",
}
