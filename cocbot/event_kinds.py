"""Stored campaign_events.kind values. Changing one requires a migration."""

# Campaign and membership
CREATED = "created"
CHANNEL_LINK = "channel_link"
CHANNEL_UNLINK = "channel_unlink"
INVITE = "invite"
REQUEST = "request"
JOIN = "join"
DENY = "deny"
REMOVE = "remove"
LEAVE = "leave"
ASSISTANT_ADD = "assistant_add"
ASSISTANT_REMOVE = "assistant_remove"
RULES = "rules"
CAMPAIGN_RENAMED = "campaign_renamed"
CAMPAIGN_ENDED = "campaign_ended"
MEMBERSHIP_CLOSED_BY_END = "membership_closed_by_end"
MARKS_CARRIED = "marks_carried"

# Sheet and development
SHEET_SKILL = "sheet_skill"
SHEET_CHARACTERISTIC = "sheet_characteristic"
KEEPER_SKILL = "keeper_skill"
KEEPER_CHARACTERISTIC = "keeper_characteristic"
SHEET_STORY = "sheet_story"
SHEET_KEY_CONNECTION = "sheet_key_connection"
KEEPER_TALENT = "keeper_talent"
LOW_HP_CHANGED = "low_hp_changed"
DEVELOPMENT_PHASE = "development_phase"
DEVELOPMENT_SKILL = "development_skill"
SELF_HELP_SUCCEEDED = "self_help_succeeded"
SELF_HELP_FAILED = "self_help_failed"
SELF_HELP_SKIPPED = "self_help_skipped"

# Rolls, resources and conditions
ROLL = "roll"
CONCEALED_ROLL = "concealed_roll"
CONCEALED_POST = "concealed_post"
LUCK_SPEND = "luck_spend"
LUCK_AWARD = "luck_award"
LUCK_POW_GAIN = "luck_pow_gain"
RESOURCE = "resource"
CONDITION_ADD = "condition_add"
CONDITION_REMOVE = "condition_remove"
REVERT = "revert"

# Sanity and treatment
BELIEF = "belief"
GAME_DAY = "game_day"
SAN_OUTSIDE_DAY = "san_outside_day"  # Revertible downtime or sheet cap. No loss counts towards the day.
SANITY_INSANITY = "sanity_insanity"
SANITY_INT = "sanity_int"
SANITY_INT_AFTER = "sanity_int_after"  # ref_id is the INT line that Luck or a push turned into a success.
SANITY_MYTHOS = "sanity_mythos"
SANITY_MYTHOS_SAN = "sanity_mythos_san"
SANITY_MYTHOS_BACK = "sanity_mythos_back"  # ref_id points to the Mythos gain returned.
SANITY_WITHDRAWN = "sanity_withdrawn"  # ref_id points to the insanity withdrawn after a revert or reduction.
SANITY_BOUT = "sanity_bout"
SANITY_BOUT_OVER = "sanity_bout_over"
SANITY_BOUT_AGAIN = "sanity_bout_again"  # One further bout per loss while insane. ref_id is the loss.
PSY_TREAT = "psy_treat"
PSY_FUMBLE = "psy_fumble"
PSY_BARRED = "psy_barred"  # The investigator is the patient. new_value is the healer’s id.
PSY_HALVED = "psy_halved"  # ref_id is the temporary insanity. Values are its hours.
PSYCHOANALYSIS_LUCK = "psychoanalysis_luck"  # Benefit of a recorded course, never a second month.

# Wounds and recovery
HP_HIT = "hp_hit"
REST_DAY = "rest_day"
WOUND_RECOVERY_POST = "wound_recovery_post"
WOUND_RECOVERY = "wound_recovery"
WOUND_RECOVERY_LUCK = "wound_recovery_luck"  # ref_id is the recovery. Values are the levels before and after.
FIRST_AID_FATAL = "first_aid_fatal"
FIRST_AID_DIED = "first_aid_died"
FIRST_AID_SPARED = "first_aid_spared"
JUDGED_ROLL = "judged_roll"  # ref_id is the roll. old_value lists the History lines it wrote.
JUDGED_UNDONE = "judged_undone"  # ref_id is the original roll. new_value is the successful roll.
CONSCIOUS_LIFT = "conscious_lift"  # ref_id is the condition lifted. new_value is the round paid.
CONSCIOUS_FALL = "conscious_fall"  # ref_id is the condition put back or lost.
DYING_ROLL = "dying_roll"

# Pulp
PULP_PREFIX = "pulp_"
AMNESIA_LUCK = "amnesia_luck"
UNDERSTANDING_USED = "understanding_used"
PULP_BOUT = "pulp_bout"
PULP_POW = "pulp_pow"
PULP_AUGMENT_SAN = "pulp_augment_san"
PULP_PSYCHIC_UNTALENTED = "pulp_psychic_untalented"
PULP_TALENT_ADD = "pulp_talent_add"
PULP_TALENT_REMOVE = "pulp_talent_remove"
PULP_TALENT_CHOICE = "pulp_talent_choice"
PULP_HP = "pulp_hp"
PULP_SCRATCH = "pulp_scratch"
PULP_AVOID_DEATH = "pulp_avoid_death"
PULP_IGNORE_FUMBLE = "pulp_ignore_fumble"
PULP_HALVE_SANITY = "pulp_halve_sanity"
PULP_STAY_CONSCIOUS = "pulp_stay_conscious"
PULP_TALENT_SPEND = "pulp_talent_spend"
PULP_HEAL = "pulp_heal"  # ref_id is the roll whose healing was given.
PULP_RECOVER_LUCK = "pulp_recover_luck"  # Also used for standard 7e recovery. Keeper-revertible.
PULP_HH_BACK = "pulp_hh_back"

# Only changes to Luck made by pulp_change_in_tx. The keys belong to
# Pulp actions, including the Heavy Hitter refund. Healing logs separately.
PULP_LUCK = {
    "scratch": PULP_SCRATCH,
    "avoid_death": PULP_AVOID_DEATH,
    "ignore_fumble": PULP_IGNORE_FUMBLE,
    "halve_sanity": PULP_HALVE_SANITY,
    "stay_conscious": PULP_STAY_CONSCIOUS,
    "talent_spend": PULP_TALENT_SPEND,
    "recover_luck": PULP_RECOVER_LUCK,
    "hh_back": PULP_HH_BACK,
}
