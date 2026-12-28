"""Closed storage declarations. Only mapped game tables produce facts."""

SCHEMA = {
    "active_investigators": ("selection", "user_id scope investigator_id updated_at"),
    "augmented_rolls": ("augmentation", "roll_id mythos"),
    "battered_applications": ("battered", "hp_event_id previous_event condition_id fallback_hp"),
    "bug_report_shares": ("reportShare", "report_id body"),
    "bug_reports": ("report", "report_id created_at reporter_id guild_id channel_id campaign_id investigator_id sheet_rev roll_id text version ruleset language context_json status closed_by closed_at closing_note"),
    "campaign_channels": ("channel", "channel_id campaign_id guild_id added_by added_at"),
    "campaign_conditions": ("condition", "condition_id campaign_id investigator_id label added_by added_at removed_by removed_at state_key state_source bot_key carried"),
    "campaign_events": ("history", "event_id campaign_id investigator_id actor_user_id kind field old_value new_value reason ref_id reverts_event_id reverted_by_event_id created_at belief_source mp_before magic_after magic_damage"),
    "campaign_investigators": ("participation", "campaign_id investigator_id user_id status hp mp san luck joined_at updated_at"),
    "campaign_members": ("membership", "campaign_id user_id role status invited_by pending_investigator_id updated_at"),
    "campaign_rules": ("rules", "campaign_id version rules_json created_by created_at"),
    "campaigns": ("campaign", "campaign_id name status created_by created_at"),
    "carried_marks": ("carried", "mark_id investigator_id from_campaign_id label state_key bot_key detail carried_at"),
    "combat_damage": ("damage", "damage_id request_key roll_id user_id campaign_id investigator_id weapon_name detail_json armour armour_by applied_to applied_by applied_at created_at"),
    "combat_defence": ("defence", "first_roll_id defence chosen_by created_at"),
    "combat_picks": ("loadout", "roll_id source weapon_id list_id name snapshot_json created_at ammo_before ammo_after loaded_one"),
    "combat_ranges": ("range", "roll_id band created_at"),
    "combat_soak": ("oldSoak", "pulp_event_id damage_id amount created_at"),
    "developed_rolls": ("developed", "roll_id"),
    "development_roll_order": ("boundary", "event_id last_roll_id"),
    "fatal_rulings": ("fatal", "ruling death removal temporary_hp"),
    "hit_choices": ("hit", "offer_id request_id"),
    "insane_failures": ("failure", "roll_id result_json incoming applied_roll_id applied_request_id"),
    "insane_injuries": ("injury", "request_id hp_event_id"),
    "investigator_occupation_picks": ("pick", "investigator_id slot_index pick_index skill_key"),
    "investigator_quick_values": ("quick", "investigator_id skill_key value"),
    "investigator_skill_points": ("points", "investigator_id skill_key occupation_points interest_points archetype_points package_points"),
    "investigator_skills": ("skill", "investigator_id skill_key specialization value improvement_mark updated_at source"),
    "investigator_talents": ("talent", "investigator_id talent_key kind source note added_at"),
    "investigator_ticks": ("tick", "investigator_id skill_key roll_id created_at"),
    "investigator_weapons": ("weapon", "weapon_id investigator_id name skill_key damage attacks weapon_range ammo malfunction created_at impales db_share ammo_capacity loaded_one"),
    "investigators": ("hero", "investigator_id owner_user_id name status ruleset occupation age pronouns residence birthplace char_str char_con char_siz char_dex char_app char_int char_pow char_edu luck hp_current mp_current san_current creation_step notes created_at updated_at archived_at status_before_archive occupation_id creation_validated skill_point_stat archetype_key core_characteristic low_pulp_hp creation_talents core_pending char_rolls creation_notes rev creation_campaign_id backstory my_story gear portrait_url cash assets own_language experience_package experience_json experience_san luck_starting age_band armour key_connection san_starting imported_sheet quick_skills believer"),
    "keeper_talent_changes": ("talentChange", "event_id talent_key kind source note effects"),
    "legacy_character_map": ("legacy", "legacy_character_id investigator_id imported_at"),
    "luck_pow_checks": ("pow", "roll_id request_id actor_user_id pow_before percentile gain_die pow_after"),
    "occupations": ("occupation", "occupation_id key source owner_user_id name_en name_zh era rulebook_variant credit_min credit_max skill_points_json slots_json keeper_note_zh verified issues_json retired created_at updated_at aliases_json"),
    "pulp_events": ("payment", "event_id user_id investigator_id campaign_id kind luck_before luck_after hp_before hp_after detail_json request_id created_at"),
    "questions": ("decision", "question_id kind campaign_id investigator_id roll_id damage_id event_id condition_id bout_id channel_id message_id audience user_id snapshot asked_at status answer answered_by ended_at"),
    "roll_combined": ("combined", "roll_id subject_kind subject_key subject_label target mode"),
    "roll_events": ("spend", "event_id roll_id actor_user_id kind old_effective new_effective old_level new_level luck_before luck_after request_id created_at"),
    "roll_talents": ("influence", "row_id roll_id talent_key part_id how effect luck_cost replaces_roll_id actor_user_id request_id created_at"),
    "rolls": ("roll", "roll_id user_id investigator_id investigator_name campaign_id channel_id guild_id luck_scope subject_kind subject_key subject_label target base_value difficulty bonus_penalty dice_json natural natural_level rules_json rules_version visibility attempt parent_roll_id luck_spent effective effective_level state_version created_at updated_at sanity_loss_json opposed_of psychic_cost_json"),
    "sheet_outbox": ("notice", "id interaction_id channel_id actor_id investigator_id name field detail skill_names old_value new_value maximum history_id attack reason language delivery late created_at"),
    "sheet_quiet_events": ("quiet", "event_id"),
    "skill_categories": ("category", "category_key"),
    "skill_def_aliases": ("alias", "lang alias skill_id"),
    "skill_def_i18n": ("translation", "skill_id lang name"),
    "skill_defs": ("definition", "skill_id key category_key base is_derived derived_formula ruleset parent_key spec_label"),
    "talent_run_choices": ("verdict", "roll_id hit actor_user_id created_at"),
    "talent_run_ends": ("runEnd", "run_id reason actor_user_id created_at"),
    "talent_run_rolls": ("runRoll", "row_id run_id roll_id die_added created_at"),
    "talent_runs": ("run", "run_id investigator_id talent_key campaign_id actor_user_id created_at"),
    "tough_guy_uses": ("soak", "use_id pulp_event_id investigator_id kind amount damage_id hit_of hp_event_id actor_user_id lines created_at"),
    "understanding_uses": ("understanding", "use_id request_id investigator_id actor_user_id"),
    "user_preferences": ("preference", "user_id language updated_at"),
    "zero_hit_answers": ("zero", "request_id investigator_id campaign_id actor_user_id answers previous_marks death_mark undone"),
}

RETIRED_TABLES = {"combat_soak", "legacy_character_map"}
RETIRED_COLUMNS = {
    "campaign_investigators": {"hp", "mp", "san", "luck"},
    "investigator_skills": {"improvement_mark"},
}
EMPTY = {
    "characters": "character_id owner name variant revision",
    "contests": "contest_id version state first_test_id second_test_id starter channel may until first_post second_post",
    "event_causes": "event_id kind record_id version",
    "events": "event_id request action kind character_id actor authority reason lines follows reads reverts pays paid_test_id paid_version created_at",
    "receipts": "request outcome created_at confirmation",
    "test_versions": "test_id version request kind record source rereads throws chosen price paid_by created_at",
    "tests": "test_id request roller character_id typed_name subject label channel rules_version replaces contest_id post last_roll_or_choice_at created_at",
    "weapon_pick_cutoff": "started_at",
}
ARCHIVE = SCHEMA | {"schema_migrations": (None, "version name applied_at")}
JOURNAL = {
    name: (group, " ".join(c for c in cols.split() if c not in RETIRED_COLUMNS.get(name, ())))
    for name, (group, cols) in ARCHIVE.items() if name not in RETIRED_TABLES
}
JOURNAL.update({name: (None, cols) for name, cols in EMPTY.items()})
JOURNAL["control_generation"] = (None, "singleton lineage generation started_at")

# Physical columns and their original fact names. Keep the original table order:
# the first encounter with a numbered row determines its tape handle.
IDENTITY = {"owner_user_id": "owner", "name": "name", "ruleset": "variant"}
SHEETS = {
    {"investigators": "coc_sheets", "active_investigators": "active_characters"}.get(table, table):
        (group, " ".join(c for c in cols.split() if c not in IDENTITY)) if table == "investigators"
        else (group, "user_id scope character_id updated_at") if table == "active_investigators"
        else (group, cols)
    for table, (group, cols) in JOURNAL.items()
}
CAMPAIGN_TABLES = {
    "campaigns": ("campaign_records", [0], "campaign_id name status created_by created_at"),
    "campaign_channels": ("campaign_links", [0], "link_order channel_id campaign_id guild_id added_by added_at"),
    "campaign_members": ("campaign_people", [0, 1],
                         "campaign_id user_id role status invited_by pending_character_id updated_at"),
    "campaign_investigators": ("campaign_cast", [0, 1], "campaign_id character_id user_id status joined_at updated_at"),
    "campaign_rules": ("campaign_settings", [0, 1], "campaign_id version settings created_by created_at"),
}
CAMPAIGNS = {
    physical: (group, fields)
    for table, (group, cols) in SHEETS.items()
    for physical, _, fields in [CAMPAIGN_TABLES.get(table, (table, None, cols))]
}
# Do not use the game's views to check its own mapping.
HERO_QUERY = "SELECT " + ", ".join(
    "c." + IDENTITY[col] if col in IDENTITY else "s." + col
    for col in JOURNAL["investigators"][1].split()
) + " FROM coc_sheets s LEFT JOIN characters c ON c.character_id=s.investigator_id ORDER BY s.investigator_id"

NOTES = ("belief_source", "mp_before", "magic_after", "magic_damage")
HISTORY_TABLES = {
    "events": ("history", EMPTY["events"] + " campaign_id quiet ref origin reason_given"),
    "event_reversals": ("history", "event_id reversed_by"),
    "event_notes": ("history", "event_id key value"),
}
HISTORY_FIELDS = {
    "investigator_id": ("events", "character_id"), "actor_user_id": ("events", "actor"),
    "ref_id": ("events", "ref"), "reverts_event_id": ("events", "reverts"),
    "reverted_by_event_id": ("event_reversals", "reversed_by"),
    **{c: ("events", "lines") for c in ("field", "old_value", "new_value")},
    **{c: ("event_notes", "value") for c in NOTES},
}

# Each optional record contributes one cell to the roll with the same number.
# Keep the original field order when assigning handles to nested references.
ROLL_DETAILS = {"coc_sanity_losses": "sanity_loss_json", "coc_psychic_costs": "psychic_cost_json"}
ROLL_COLUMNS = JOURNAL["rolls"][1].split()
ROLL_LAYOUT = {
    "rolls": ("roll", " ".join(c for c in ROLL_COLUMNS if c not in ROLL_DETAILS.values())),
    **{table: ("roll", "roll_id " + col) for table, col in ROLL_DETAILS.items()},
}
SEPARATE_DETAILS = JOURNAL | ROLL_LAYOUT
SHEETS_WITH_DETAILS = SHEETS | ROLL_LAYOUT
CAMPAIGNS_WITH_DETAILS = CAMPAIGNS | ROLL_LAYOUT


QUESTION_LINKS = {"investigator_id": "character_id", "roll_id": "test_id",
                  "damage_id": "object_id", "bout_id": "episode_id"}


def with_questions(layout):
    """Keep the decision in its original position for handle allocation."""
    return {
        "question_records" if table == "questions" else table:
            (group, " ".join(QUESTION_LINKS.get(c, c) for c in cols.split())) if table == "questions" else (group, cols)
        for table, (group, cols) in layout.items()
    }


def with_history(layout):
    """Replace the two logical History rows without changing other table mappings."""
    return {t: fields for t, fields in layout.items()
            if t not in ("campaign_events", "sheet_quiet_events")} | HISTORY_TABLES


def with_tests(layout, *, shown=False):
    return {t: fields for t, fields in layout.items() if t not in ("rolls", "roll_events")} | {
        "tests": ("roll", EMPTY["tests"] + " origin parent_test_id campaign_id visibility was_character local_channel permanent"
                  + (" shown_id" if shown else "")),
        "test_versions": ("version", EMPTY["test_versions"] + " origin"),
        "contests": ("contest", EMPTY["contests"] + " origin"),
        "payments": ("spend", "payment_id test_id version actor kind record external_key created_at event_id"),
    }
