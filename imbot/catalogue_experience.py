"""English messages of experience: awards, purchases, the XP log and talents bought with XP (imbot/catalogue.py adds
them to the game's catalogue)."""

COMBINED_PRICE = ("For a combined price, first take back any paid advances on that value in XP log. "
                  "Enter the agreed total steps by hand, then record each cost with /xp manual.")

XP_GUIDE = (
    "Suggested XP • {rewards}.\n"
    "Use /xp spend for one characteristic or skill. For a specialisation, enter its skill first. "
    "Check the price, any agreed adjustment and the balance before confirming."
)
XP_MORE = (
    "For a talent press Talent in XP log or use /xp spend talent:True: the list shows the price, the requirements "
    "and what needs the GM. Handle powers by hand. Use /xp manual for their cost or a price the GM settles. "
    "It changes only XP. Add the details yourself. The GM decides transfers and combined discounts. "
    + COMBINED_PRICE + " "
)


EXPERIENCE = {
    "xp_heading": "**XP log**",
    "xp_log": "XP log",
    "xp_empty": "No XP entries yet. Use /xp award to record your GM’s award.",
    "xp_hint": "Use /xp award or /xp manual. Select an entry to take it back.",
    "xp_balance": "Earned {earned} XP · spent {spent} XP · available {left} XP",
    "xp_awarded": "Awarded {amount} XP",
    "xp_award_confirm": "**{name} (#{sheet})** · Record an award of **{cost} XP**? Available {left} → {after} XP.",
    "xp_award_back": "**{name} (#{sheet})** · Take back the **{cost} XP** award? Available {left} → {after} XP.",
    "xp_award_removed": "Took back an award of {amount} XP",
    "xp_manual_confirm": "**{name} (#{sheet})** · Record **{cost} XP** spent by hand? Only XP changes.\n" + COMBINED_PRICE,
    "xp_manual_back": "**{name} (#{sheet})** · Refund **{cost} XP** spent by hand? Only XP changes.",
    "xp_manual_spent": "Manual spend · {amount} XP · only XP changed",
    "xp_manual_returned": "Refunded {amount} XP · only XP changed",
    "xp_withdrawn": " · taken back",
    "xp_later_award": " · take back the newer award first",
    "xp_committed": "You have {left} XP available. To undo this {cost} XP award, first take back spending such as {label} ({price} XP).",
    "xp_bought": "{label} {old} → {new} · spent {amount} XP",
    "xp_returned": "Took back {label} to {value} · refunded {amount} XP",
    "xp_reversed": " · refunded",
    "xp_later": " · take back the later advance first",
    "xp_later_talent": " · take back the later taking first",
    "xp_undo": "Take back",
    "xp_locked": " · undo purchases in the XP log to edit",
    "xp_confirm": "**{name} (#{sheet}) · {label} {old} → {new}**\nSpend **{cost} XP**? Available {left} → {after} XP.",
    "xp_confirm_return": "**{name} (#{sheet}) · {label} {old} → {new}**\nTake back for **{cost} XP**? Available {left} → {after} XP.",
    "xp_boon": "{boon} · {base} XP less {discount} XP",
    "xp_extra": "{boon} · {base} XP plus {discount} XP",
    "xp_agree": "Confirm only if your GM agreed that this price applies.",
    "xp_option": "{source} (change {change} XP, pay {cost} XP)",
    "xp_options": ("Check with your GM before paying the ordinary price. If eligible, reopen /xp spend "
                   "with the source and change amount. {choices}. " + COMBINED_PRICE),
    "xp_check": "Confirm only with your GM’s agreement. Check the requirement or waiver — {requirement}",
    "xp_custom": "The GM must approve this custom specialisation.",
    "form_spend": "Spend XP",
    "field_xp_name": "Characteristic or skill",
    "field_xp_spec": "Specialisation",
    "field_xp_topic": "Subject",
    "field_xp_discount": "Price change in XP",
    "field_xp_boon": "Price source",
    "field_xp_earned": "XP earned",
    "field_xp_spent": "XP spent",
    "hint_xp_name": "Enter a name or characteristic code. For a specialisation, enter its parent skill.",
    "hint_xp_spec": "Leave blank to advance the characteristic or skill itself.",
    "hint_xp_topic": "Only for a specialisation that needs a subject.",
    "hint_xp_discount": "Enter the size of the agreed reduction or increase as a positive number.",
    "hint_xp_boon": "Name the training, item or other source. Leave both fields blank to see options.",
    "xp_owner": "Only the player who owns a character sheet can record or spend its XP. Choose your own sheet.",
    "xp_card": "Combatant cards have no XP. Choose one of your character sheets.",
    "xp_amount": "Use a positive whole XP amount and a single line of up to 100 characters. Manual spending needs a reason.",
    "xp_input": "Enter a characteristic or skill. Only a skill can have a specialisation. For a talent use Talent in XP log or /xp spend talent:True. Handle powers by hand. Record their cost with /xp manual.",
    "xp_short": "That costs {price} XP. You have {left} XP available. In an active cast the GM uses /gm award. Otherwise record agreed XP with /xp award.{options}",
    "xp_blank": "Enter the starting characteristic on your sheet before buying an advance.",
    "xp_unpriced": "The table gives no price for that score. Ask the GM, then use /xp manual and edit the score by hand.",
    "xp_maximum": "A human characteristic cannot advance past {limit} with XP.",
    "xp_full": "That skill or specialisation already has four advances.",
    "xp_training": "That source and change do not match this training step. Check with your GM.{options}",
    "xp_unavailable": "Select the latest unrefunded purchase for that value, a live manual expense or the newest active award in XP log.",
    "xp_dependency": "{training} requires {required}. Take back or correct {training} first. Nothing changed.",
    "xp_protected": "Take back the purchases for that value in your XP log before editing it by hand.",
    "xp_requirement": "You must meet the talent’s requirements to buy it with XP.",
    "xp_repeat": "You already have the maximum number of takings of that talent.",
    "xp_talent_pick": "Talent",
    "xp_talent_title": "Talents to buy with XP",
    "form_xp_talent": "Talent for XP",
    "field_xp_talent_name": "Talent",
    "hint_xp_talent_name": "The talent's name as the list shows it.",
    "xp_talent_price": "Costs **{price} XP** · available {left} → {after} XP",
    "xp_talent_short": "Costs {price} XP · {left} XP available",
    "xp_talent_met": "Requires {rule} · met",
    "xp_talent_unmet": "Requires {rule} · not met",
    "xp_talent_check": "GM to check",
    "xp_talent_cap_missing": "The limit depends on your {stat} bonus. Your sheet has no {stat} score yet.",
    "xp_talent_enter_score": "Enter {stat} on your sheet before buying this talent.",
    "xp_talent_free": "No requirements",
    "xp_talent_requirement": "A talent bought with XP needs its requirements met · {rule}",
    "xp_talent_creation": "Only at character creation. XP cannot buy this talent in play.",
    "xp_talent_unknown": "No talent by that name. Choose one from the list.",
    "xp_talent_gm": "Confirm only if your GM allows it · {reasons}",
    "xp_gm_permission": "outside creation only with the GM’s permission",
    "xp_gm_repeat_gm": "another taking needs the GM’s agreement",
    "xp_gm_purchase_check": "the GM checks earlier takings against the limit",
    "xp_talent_agreed": "allowed by the GM",
    "xp_talent_later": "First take back or remove the later taking {blocker} ({where}). Nothing changed.",
    "xp_talent_later_row": " · first take back or remove {blocker} ({where})",
    "xp_where_log": "XP log",
    "xp_where_talents": "Talents page",
    "xp_talent_missing": ("The taking this purchase added, {taking}, is no longer on the sheet, so it cannot be taken "
                          "back here. Nothing changed."),
    "xp_talent_missing_row": " · its taking {taking} is no longer on the sheet",
    "xp_dependency_row": " · {training} requires {required}: take back or correct {training} first",
    "xp_talent_removes": "Removes {choices}.",
    "xp_talent_same": ("You already hold this talent with the same choice, or with no choice, and another taking would "
                       "add nothing. XP cannot buy it."),
    "xp_talent_choices": "Every option of this talent is already taken.",
    "xp_talent_cap": "At most {value} takings in all, counting every source (the bonus)",
    "xp_talent_cap_reached": "The takings you hold, from any source, already reach the bonus limit.",
    "xp_talent_blank": "Requires {rule} · enter the score on your sheet first",
    "xp_talent_unchecked": "The bot has no record of this requirement, so XP cannot buy the talent here · {rule}",
    "xp_talent_declare": "Confirm only if your GM has checked this · {rules}",
    "xp_talent_declared": "the player said the GM checked the requirement",
    "xp_powers_first": "Record a minor power and one power of the chosen discipline in Notes by hand.",
    "xp_powers_more": "Record one power of the new discipline in Notes by hand.",
    "xp_powers_back": "Remove the powers this taking gave from Notes by hand.",
    "xp_rolled_back": ("Talents it granted on its table roll go with it. Anything you entered by hand after that roll "
                       "stays: remove it yourself if your GM agrees."),
    "xp_talent_paid": "Bought with XP. Take it back in your XP log to return the XP.",
    "xp_talent_paid_row": "bought with XP · take back in XP log",
}
