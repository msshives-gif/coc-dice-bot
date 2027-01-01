"""Game packages for offline tools, and intended packages for layers.py.

Paths already in their intended folder need no entry. A path here can
override an old folder, e.g. a play module still under campaigns. The
four retiring initializers (export, occupations, pulp, ui) stay with
sheet, creation, play and posts until removed. TO_SPLIT is a reminder
only. Each whole file follows its largest part by lines of definitions.
LARGE lists any exceptions to the 700-line limit for Discord files.
"""
from importlib import import_module
import logging
from typing import NamedTuple


class Packages(NamedTuple):
    rules: str
    discord: str
    launcher: str
    description: str  # module exporting GAME
    data: str
    settings: str
    adapter: str      # module in tools/proof
    content_paths: tuple[str, ...]  # path readers only, resolved inside the enabled game's wall
    data_files: tuple[str, ...]  # database and bundled inputs reserved even without importing the game
    external_paths: tuple[str, ...]  # additional path settings relative to the working directory
    marker: str  # permanent first character of a universal control ID
    words: tuple[str, ...]  # game terms to keep out of the engine

    form_maps: bool = False  # Optional bindings must fail independently even before login.
    retired_children: tuple[tuple[str, str], ...] = ()  # Root and child, available even if the game cannot import.

    def choose(self):
        """Scripts must select the game before importing storage or settings."""
        from engine.launch import choose
        choose(import_module(self.description).GAME)

    def content_files(self, settings):
        # Resolve only inside an enabled game's context. The original installation
        # has two zero-argument readers, the others take the settings snapshot.
        from engine.game import resolve
        args = () if self.description == FIRST.description else (settings,)
        return [path for name in self.content_paths if (path := resolve(name)(*args)) is not None]

    @property
    def app(self):
        return self.discord.replace(".", "/")


# Keep this inventory importable without choosing a game or reading settings.
GAMES = {
    "coc": Packages("cocbot", "apps.discord_bot", "apps.discord_bot.main", "cocbot.coc",
                    "data", ".env", "game_coc",
                    ("cocbot.occupations.catalogue:configured_catalogue_path",
                     "cocbot.occupations.catalogue:configured_pulp_catalogue_path"),
                    ("coc_journal.sqlite3", "occupations/occupations.json", "pulp/occupations.json",
                     "pulp/archetypes.json", "pulp/talents.json", "pulp/tables.json", "combat_weapons.json",
                     "combat_weapon_list.json", "experience_packages.json"),
                    ("OCCUPATIONS_PATH", "PULP_OCCUPATIONS_PATH"), "%",
                    ("keeper", "investigator", "sanity", "luck", "mythos", "pulp")),
    "im": Packages("imbot", "apps.im_bot", "apps.im_bot.main", "imbot.game",
                   "im-data", "im.settings", "game_im", ("imbot.content:content_path",),
                   ("im.sqlite3", "im-content.json", "patron.pdf", "character.pdf", "party.pdf"), (), "^",
                   ("corruption", "superiority", "imperium", "maledictum"), form_maps=True,
                   retired_children=(("gm", "award-all"),)),
    "mosh": Packages("moshbot", "apps.mosh_bot", "apps.mosh_bot.main", "moshbot.game",
                     "mosh-data", "mosh.settings", "game_mosh", ("moshbot.content:content_path",),
                     ("mosh.sqlite3", "mosh-content.json", "character.pdf", "ship.pdf"), (), "~",
                     ("warden", "contractor", "mothership"), form_maps=True),
    "eote": Packages("eotebot", "apps.eote_bot", "apps.eote_bot.main", "eotebot.game",
                     "eote-data", "eote.settings", "game_eote", ("eotebot.content:content_path",),
                     ("eote.sqlite3", "eote-content.json", "character.pdf"), (), "=",
                     ("eote", "destiny", "obligation", "triumph", "despair", "proficiency",
                      "setback", "strain", "soak"), form_maps=True),
}
DEFAULT = "coc"
FIRST = GAMES[DEFAULT]
RULES = tuple(game.rules for game in GAMES.values())
APPS = tuple(game.app for game in GAMES.values())
GAME_FOLDERS = tuple(folder for game in GAMES.values() for folder in (game.rules, game.app))
UNIVERSAL_APP = "apps/universal"
LAUNCHERS = {game.launcher for game in GAMES.values()} | {"apps.universal.main"}


def validate_content(key, paths):
    """Use each installation's own reader before login, without opening its database."""
    from engine.game import resolve

    if key == DEFAULT:
        from cocbot.occupations.catalogue import _read_file
        for path in paths:
            if path.exists():
                _read_file(path)
    else:
        reader = resolve(GAMES[key].rules + ".content:read_file")
        for path in paths:
            if GAMES[key].form_maps:
                reader(path, log=logging.getLogger(__name__))
            else:
                reader(path)


def game_for(module):
    """Match complete package components, including the package initializer itself."""
    for game in GAMES.values():
        if module in (game.rules, game.discord) or module.startswith((game.rules + ".", game.discord + ".")):
            return game
    return None


ENGINE_ORDER = (
    "game", "launch", "instance", "text", "errors", "config", "forms", "rolling",
    "schema", "storage", "bootstrap", "characters", "table", "discord",
)
ORDER = (
    "event_kinds", "catalogue", "i18n", "errors", "config", "db", "mechanics", "characters", "posts",
    "campaigns", "creation", "bootstrap", "play", "sheet", "keeper", "reports", "recovery", "main",
)
MOMENTS = ("rolls", "wounds", "combat", "sanity", "luck")

INTENDED = {
    "apps/discord_bot/__init__.py": "main",
    "apps/discord_bot/coc_commands.py": "main",
    "apps/discord_bot/main.py": "main",
    "cocbot/__init__.py": "i18n",
    "cocbot/bug_reports.py": "reports",
    "cocbot/campaigns/belief.py": "play/sanity",
    "cocbot/campaigns/carried.py": "play/wounds",
    "cocbot/campaigns/changes.py": "play/wounds",
    "cocbot/campaigns/checks.py": "play/rolls",
    "cocbot/campaigns/concealed.py": "play/rolls",
    "cocbot/campaigns/fatal_treatment.py": "play/wounds",
    "cocbot/campaigns/hardened.py": "play/sanity",
    "cocbot/campaigns/hits.py": "play/wounds",
    "cocbot/campaigns/insanity_offers.py": "play/sanity",
    "cocbot/campaigns/switches.py": "keeper",
    "cocbot/campaigns/keeper_sheet.py": "keeper",
    "cocbot/campaigns/keeper_talents.py": "keeper",
    "cocbot/campaigns/membership.py": "posts",
    "cocbot/campaigns/party.py": "keeper",
    "cocbot/campaigns/questions.py": "posts",
    "cocbot/campaigns/waiting.py": "posts",
    "cocbot/campaigns/quick_adjust.py": "play/wounds",
    "cocbot/campaigns/rejoin.py": "play",
    "cocbot/campaigns/sanity_bouts.py": "play/sanity",
    "cocbot/campaigns/sanity_day.py": "play/sanity",
    "cocbot/campaigns/sanity_int.py": "play/sanity",
    "cocbot/campaigns/sanity_loss.py": "play/sanity",
    "cocbot/campaigns/sanity_mythos.py": "play/sanity",
    "cocbot/campaigns/sanity_revert.py": "play/sanity",
    "cocbot/campaigns/sanity_used.py": "play/sanity",
    "cocbot/campaigns/self_help.py": "play/sanity",
    "cocbot/campaigns/service.py": "play",
    "cocbot/campaigns/standing.py": "posts",
    "cocbot/campaigns/wounds.py": "play/wounds",
    "cocbot/catalogue.py": "catalogue",
    "cocbot/coc.py": "catalogue",
    "cocbot/characters/age.py": "creation",
    "cocbot/characters/check_target.py": "play/rolls",
    "cocbot/characters/experience.py": "creation",
    "cocbot/characters/sheet_edit.py": "sheet",
    "cocbot/handover.py": "play/combat",
    "cocbot/combat.py": "play/combat",
    "cocbot/combat_ammo.py": "play/combat",
    "cocbot/damage_offers.py": "play/combat",
    "cocbot/combat_apply.py": "play/combat",
    "cocbot/combat_attacks.py": "play/combat",
    "cocbot/combat_damage.py": "play/combat",
    "cocbot/combat_dual.py": "play/combat",
    "cocbot/combat_fire.py": "play/combat",
    "cocbot/combat_hits.py": "play/combat",
    "cocbot/combat_luck.py": "play/combat",
    "cocbot/combat_pick.py": "play/combat",
    "cocbot/combat_sets.py": "play/combat",
    "cocbot/combat_skill.py": "play/combat",
    "cocbot/db/repo_investigators.py": "characters",
    "cocbot/event_kinds.py": "event_kinds",
    "cocbot/export/__init__.py": "sheet",
    "cocbot/export/import_draft.py": "sheet",
    "cocbot/export/import_fields.py": "sheet",
    "cocbot/export/pdf_layout.py": "sheet",
    "cocbot/export/sheet_import.py": "sheet",
    "cocbot/export/sheet_pdf.py": "sheet",
    "cocbot/help_situation.py": "reports",
    "cocbot/mechanics/methods.py": "creation",
    "cocbot/occupations/__init__.py": "creation",
    "cocbot/occupations/allocation.py": "creation",
    "cocbot/occupations/catalogue.py": "creation",
    "cocbot/occupations/choices.py": "creation",
    "cocbot/occupations/creation_steps.py": "creation",
    "cocbot/occupations/point_batches.py": "creation",
    "cocbot/occupations/rules.py": "creation",
    "cocbot/occupations/service.py": "creation",
    "cocbot/occupations/zh_parser.py": "creation",
    "cocbot/pulp/__init__.py": "play",
    "cocbot/pulp/amnesia.py": "play/sanity",
    "cocbot/pulp/augment.py": "play/rolls",
    "cocbot/pulp/con_checks.py": "play/wounds",
    "cocbot/pulp/condition_text.py": "play/wounds",
    "cocbot/pulp/conscious.py": "play/wounds",
    "cocbot/pulp/data.py": "mechanics",
    "cocbot/pulp/hero_creation.py": "creation",
    "cocbot/pulp/insane_failures.py": "play/sanity",
    "cocbot/pulp/judged.py": "play/wounds",
    "cocbot/pulp/low_hp.py": "play/wounds",
    "cocbot/pulp/luck_preview.py": "play/luck",
    "cocbot/pulp/psychic.py": "play/wounds",
    "cocbot/pulp/psychic_points.py": "creation",
    "cocbot/pulp/psychoanalysis.py": "play/sanity",
    "cocbot/pulp/quick_skills.py": "creation",
    "cocbot/pulp/roll_actions.py": "play/rolls",
    "cocbot/pulp/roll_talent_service.py": "play/rolls",
    "cocbot/pulp/roll_talents.py": "play/rolls",
    "cocbot/pulp/rules.py": "mechanics",
    "cocbot/pulp/runs.py": "play/combat",
    "cocbot/pulp/service.py": "play/luck",
    "cocbot/pulp/spend_warnings.py": "play/luck",
    "cocbot/pulp/states.py": "play/wounds",
    "cocbot/pulp/states_std.py": "play/wounds",
    "cocbot/pulp/hit_choices.py": "play/wounds",
    "cocbot/pulp/table_changes.py": "play/sanity",
    "cocbot/pulp/table_results.py": "play/sanity",
    "cocbot/pulp/table_effects.py": "play/sanity",
    "cocbot/pulp/talents.py": "play",
    "cocbot/pulp/tough_guy.py": "play/combat",
    "cocbot/pulp/understanding.py": "play/sanity",
    "cocbot/report_context.py": "reports",
    "cocbot/rolls/__init__.py": "play/rolls",
    "cocbot/rolls/check_run.py": "play/rolls",
    "cocbot/rolls/combined.py": "play/rolls",
    "cocbot/rolls/history.py": "play/rolls",
    "cocbot/rolls/improvement.py": "play/rolls",
    "cocbot/rolls/luck_pow.py": "play/rolls",
    "cocbot/rolls/offers.py": "play/rolls",
    "cocbot/rolls/opposed.py": "play/rolls",
    "cocbot/rolls/outcome.py": "play/rolls",
    "cocbot/rolls/push.py": "play/rolls",
    "cocbot/rolls/rules.py": "play/rolls",
    "cocbot/rolls/service.py": "play/rolls",
    "cocbot/rulesets.py": "mechanics",
    "cocbot/skill_names.py": "play/rolls",
    "cocbot/specializations.py": "mechanics",
    "cocbot/ui/__init__.py": "posts",
    "cocbot/ui/editor.py": "sheet",
    "cocbot/ui/creation_text.py": "creation",
    "cocbot/ui/experience_text.py": "creation",
    "cocbot/ui/keeper_text.py": "campaigns",
    "cocbot/ui/luck_text.py": "play/luck",
    "cocbot/ui/opposed_text.py": "play/rolls",
    "cocbot/ui/pulp_text.py": "campaigns",
    "cocbot/ui/quick_adjust_text.py": "play/wounds",
    "cocbot/ui/roll_talent_text.py": "play/rolls",
    "cocbot/ui/roll_text.py": "play/rolls",
    "cocbot/ui/sanity_loss_text.py": "play/sanity",
    "cocbot/ui/sheet_changes.py": "sheet",
    "cocbot/ui/sheet_rest_text.py": "sheet",
    "cocbot/ui/sheet_text.py": "sheet",
    "cocbot/ui/skill_picker.py": "creation",
    "cocbot/ui/skills_panel.py": "creation",
    "cocbot/ui/table_text.py": "play/sanity",
    "cocbot/ui/talent_text.py": "posts",
    "cocbot/ui/wound_text.py": "play/wounds",
    "cocbot/ui/weapon_card.py": "play/combat",
    "cocbot/weapon_list.py": "play/combat",
    "engine/__init__.py": "game",
    "engine/bootstrap.py": "bootstrap",
    "engine/config.py": "config",
    "engine/errors.py": "errors",
    "engine/game.py": "game",
    "engine/launch.py": "launch",
    "engine/instance.py": "instance",
    "engine/version.py": "game",
}

TO_SPLIT = set()

# Maximum lines until each Discord file is split by subject.
LARGE = {}
