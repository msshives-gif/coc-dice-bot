"""Frozen migration ledger of the last pre-journal release."""

_FILES = """
001_core_schema.sql
002_seed_skill_defs.sql
003_seed_skill_bases.sql
004_seed_i18n_en.sql
005_seed_i18n_zh.sql
006_investigator_collection.sql
007_import_legacy_characters.py
008_status_before_archive.sql
009_fix_skill_base_values.sql
010_occupations.sql
011_skill_point_stat_choice.sql
012_user_preferences.sql
013_campaigns.sql
014_rolls.sql
015_rolls_target_range.py
100_pulp.sql
101_characteristic_rolls.sql
102_mathematics_base.sql
103_creation_notes.sql
104_specializations.sql
105_roll_talents.sql
106_investigator_rev.sql
107_creation_campaign.sql
108_one_set_of_values.sql
109_sanity_loss.sql
110_opposed_rolls.sql
111_psychic_cost.sql
112_rest_of_sheet.sql
113_named_skills.sql
114_improvement_ticks.sql
115_experience_packages.sql
116_combat_aliases.sql
117_wound_states.sql
118_sanity_day.sql
119_starting_luck.sql
120_age_band.sql
121_combat.sql
123_combat_sweep.sql
124_occupation_aliases.sql
126_key_connection.sql
127_starting_sanity.sql
128_weapon_db_share.sql
129_carried_marks.sql
130_weapon_pick.sql
131_ammunition.sql
132_tough_guy_uses.sql
133_imported_sheet.sql
134_quick_skills.sql
137_combined_rolls.sql
139_talent_runs.sql
141_quick_values.sql
142_developed_rolls.sql
143_run_scope.sql
146_insane_failures.sql
147_reload.sql
148_belief_and_magic.sql
149_insane_injuries.sql
150_adjustment_and_ruling.sql
151_augmented_runs.sql
152_one_use_weapons.sql
153_shuriken.sql
154_hit_choices.sql
163_skill_index_aliases.sql
165_luck_pow.sql
167_zero_hit_answers.sql
168_understanding.sql
171_keeper_talents.sql
179_development_roll_order.sql
181_campaign_scores.sql
183_questions.sql
185_sheet_outbox.py
191_sheet_delivery.py
193_bug_reports.sql
194_report_shares.sql
195_event_kinds.py
"""
LEDGER = tuple((int(name[:3]), name) for name in _FILES.split())


def ledger(db):
    return tuple((n, name) for n, name in db.execute("SELECT version,name FROM schema_migrations ORDER BY version"))
