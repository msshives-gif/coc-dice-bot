"""Intended packages for layers.py. Delete a line when the folder supplies it.

Paths already in their intended folder need no entry. A path here can
override an old folder, e.g. a play module still under campaigns. The
four retiring initializers (export, occupations, pulp, ui) stay with
sheet, creation, play and posts until removed. TO_SPLIT is a reminder
only. Each whole file follows its largest part by lines of definitions.
"""

ORDER = (
    "errors", "config", "i18n", "db", "mechanics", "characters", "posts",
    "campaigns", "creation", "play", "sheet", "keeper", "reports", "recovery", "main",
)
MOMENTS = ("rolls", "wounds", "combat", "sanity", "luck")

INTENDED = {
    "apps/__init__.py": "dashboard",
    "apps/discord_bot/__init__.py": "main",
    "apps/discord_bot/main.py": "main",
    "cocbot/__init__.py": "i18n",
    "cocbot/bug_reports.py": "reports",
    "cocbot/campaigns/adjust_parse.py": "play/wounds",
    "cocbot/campaigns/belief.py": "play/sanity",
    "cocbot/campaigns/carried.py": "play/wounds",
    "cocbot/campaigns/checks.py": "play/rolls",
    "cocbot/campaigns/concealed.py": "play/rolls",
    "cocbot/campaigns/hardened.py": "play/sanity",
    "cocbot/campaigns/hits.py": "play/wounds",
    "cocbot/campaigns/keeper_sheet.py": "keeper",
    "cocbot/campaigns/keeper_talents.py": "keeper",
    "cocbot/campaigns/party.py": "keeper",
    "cocbot/campaigns/questions.py": "posts",
    "cocbot/campaigns/quick_adjust.py": "play/wounds",
    "cocbot/campaigns/sanity_bouts.py": "play/sanity",
    "cocbot/campaigns/sanity_day.py": "play/sanity",
    "cocbot/campaigns/sanity_loss.py": "play/sanity",
    "cocbot/campaigns/sanity_used.py": "play/sanity",
    "cocbot/campaigns/self_help.py": "play/sanity",
    "cocbot/campaigns/standing.py": "posts",
    "cocbot/campaigns/wounds.py": "play/wounds",
    "cocbot/characters/age.py": "creation",
    "cocbot/characters/check_target.py": "play/rolls",
    "cocbot/characters/experience.py": "creation",
    "cocbot/characters/sheet_rest.py": "sheet",
    "cocbot/combat.py": "play/combat",
    "cocbot/combat_ammo.py": "play/combat",
    "cocbot/combat_apply.py": "play/combat",
    "cocbot/combat_damage.py": "play/combat",
    "cocbot/combat_dual.py": "play/combat",
    "cocbot/combat_luck.py": "play/combat",
    "cocbot/combat_pick.py": "play/combat",
    "cocbot/combat_sets.py": "play/combat",
    "cocbot/combat_skill.py": "play/combat",
    "cocbot/config.py": "config",
    "cocbot/db/repo_investigators.py": "characters",
    "cocbot/export/__init__.py": "sheet",
    "cocbot/export/sheet_import.py": "sheet",
    "cocbot/export/sheet_pdf.py": "sheet",
    "cocbot/i18n.py": "i18n",
    "cocbot/mechanics/arrangement.py": "creation",
    "cocbot/mechanics/methods.py": "creation",
    "cocbot/occupations/__init__.py": "creation",
    "cocbot/occupations/catalogue.py": "creation",
    "cocbot/occupations/rules.py": "creation",
    "cocbot/occupations/service.py": "creation",
    "cocbot/occupations/zh_parser.py": "creation",
    "cocbot/preferences.py": "db",
    "cocbot/pulp/__init__.py": "play",
    "cocbot/pulp/amnesia.py": "play/sanity",
    "cocbot/pulp/augment.py": "play/rolls",
    "cocbot/pulp/conscious.py": "play/wounds",
    "cocbot/pulp/data.py": "mechanics",
    "cocbot/pulp/insane_failures.py": "play/sanity",
    "cocbot/pulp/judged.py": "play/wounds",
    "cocbot/pulp/low_hp.py": "play/wounds",
    "cocbot/pulp/one_tx.py": "db",
    "cocbot/pulp/psychic.py": "play/wounds",
    "cocbot/pulp/psychic_points.py": "creation",
    "cocbot/pulp/psychoanalysis.py": "play/sanity",
    "cocbot/pulp/quick_skills.py": "creation",
    "cocbot/pulp/roll_talents.py": "play/rolls",
    "cocbot/pulp/rules.py": "mechanics",
    "cocbot/pulp/runs.py": "play/combat",
    "cocbot/pulp/service.py": "play/luck",
    "cocbot/pulp/spend_warnings.py": "play/luck",
    "cocbot/pulp/states.py": "play/wounds",
    "cocbot/pulp/states_std.py": "play/wounds",
    "cocbot/pulp/table_effects.py": "play/sanity",
    "cocbot/pulp/tough_guy.py": "play/combat",
    "cocbot/pulp/understanding.py": "play/sanity",
    "cocbot/report_context.py": "reports",
    "cocbot/rolls/__init__.py": "play/rolls",
    "cocbot/rolls/check_run.py": "play/rolls",
    "cocbot/rolls/combined.py": "play/rolls",
    "cocbot/rolls/expression.py": "play/rolls",
    "cocbot/rolls/improvement.py": "play/rolls",
    "cocbot/rolls/luck_pow.py": "play/rolls",
    "cocbot/rolls/opposed.py": "play/rolls",
    "cocbot/rolls/outcome.py": "play/rolls",
    "cocbot/rolls/push.py": "play/rolls",
    "cocbot/rolls/rules.py": "play/rolls",
    "cocbot/rolls/service.py": "play/rolls",
    "cocbot/rulesets.py": "mechanics",
    "cocbot/skill_names.py": "play/rolls",
    "cocbot/specializations.py": "mechanics",
    "cocbot/ui/__init__.py": "posts",
    "cocbot/ui/creation_text.py": "creation",
    "cocbot/ui/experience_text.py": "creation",
    "cocbot/ui/keeper_text.py": "campaigns",
    "cocbot/ui/opposed_text.py": "play/rolls",
    "cocbot/ui/pulp_text.py": "play/rolls",
    "cocbot/ui/quick_adjust_text.py": "play/wounds",
    "cocbot/ui/roll_text.py": "play/rolls",
    "cocbot/ui/sanity_loss_text.py": "play/sanity",
    "cocbot/ui/sheet_changes.py": "sheet",
    "cocbot/ui/sheet_rest_text.py": "sheet",
    "cocbot/ui/sheet_text.py": "sheet",
    "cocbot/ui/skill_picker.py": "creation",
    "cocbot/ui/skills_panel.py": "creation",
    "cocbot/weapon_list.py": "play/combat",
}

TO_SPLIT = {
    # keeper/keeper_cog, campaigns/campaign_cog
    "apps/discord_bot/keeper/campaign_cog.py",
    # combat/apply_views, combat/damage_views
    "apps/discord_bot/play/combat/combat_views.py",
    # creation/steps, creation/choices_views, creation/review_views, creation/allocation_views
    "apps/discord_bot/creation/creation_views.py",
    # posts/confirm, keeper/console_views
    "apps/discord_bot/keeper/keeper_views.py",
    # rolls/check_command, main
    "apps/discord_bot/main.py",
    # wounds/after_roll, wounds/fatal_first_aid, wounds/heal_views, posts/once_views, wounds/con_rolls, combat/soak_views, rolls/undone, wounds/state_views
    "apps/discord_bot/play/wounds/pulp_next.py",
    # sanity/insane_talent_views, sanity/bout_views, sanity/table_views
    "apps/discord_bot/play/sanity/pulp_table_next.py",
    # rolls/check_post, rolls/keeper_pick_views, rolls/luck_views
    "apps/discord_bot/play/rolls/roll_views.py",
    # sheet/collection_views, campaigns/join_views, sheet/editor_views
    "apps/discord_bot/sheet/views.py",
    # campaigns/game_day, sanity/day
    "cocbot/campaigns/sanity_day.py",
    # errors, characters/service
    "cocbot/characters/service.py",
    # catalogue/__init__, i18n
    "cocbot/i18n.py",
    # creation/pulp_heroes, luck/pulp_actions
    "cocbot/pulp/service.py",
    # posts/post_text, mechanics/ruleset_text, creation/talent_text, rolls/talent_text, sanity/table_text, campaigns/pulp_text, wounds/wound_text, luck/luck_text
    "cocbot/ui/pulp_text.py",
}
