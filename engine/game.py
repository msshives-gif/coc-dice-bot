"""Data a launcher supplies before loading settings or commands."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from importlib import import_module
from os import listdir, path as paths


# Include indirect calls too: a screen can submit a write, an answer can start a test.
_RUN = ("rules_in_force",)
_CHARACTER = (*_RUN, "read_values")
_TEST = (*_CHARACTER, "read_result")
_START = (*_TEST, "start_test")
_ANSWER = (*_START, "offers_for", "answer")
# A family's full set, in the order start-up names a missing callback.
_SHEET_SCREENS = (*_CHARACTER, "start_sheet", "copy_sheet", "forget_sheet", "make_change", "value_list",
                  "sheet_forms", "creation_state", "finish_sheet", "sheet_view", "restore_screen", "name_of", "tell")
_ROLL_SCREENS = (*_ANSWER, "suggest_subjects", "resolve_subject", "check_options", "show_result", "tell")
_COMMAND_ONLY = ("start_sheet", "copy_sheet", "suggest_subjects")  # a command calls these, never a press
# What a press on one screen of the family can reach: the sheet's list, page and editor open one
# another, as a roll post and its answer form do, so each screen needs its family's set less the commands.
_SHEET_PRESS = tuple(name for name in _SHEET_SCREENS if name not in _COMMAND_ONLY)
# A page alone only reads: it draws the controls of the screens and writers the game declares and no others
# (engine/discord/sheets.py), so a game that only shows its sheets supplies no writer.
_SHEET_READ = ("sheet_view", "restore_screen")
_ROLL_PRESS = tuple(name for name in _ROLL_SCREENS if name not in _COMMAND_ONLY)
OPERATIONS = {
    "run": _RUN,
    "character": _CHARACTER,
    "start_sheet": (*_RUN, "start_sheet"),
    "copy_sheet": (*_CHARACTER, "copy_sheet"),
    "forget_sheet": (*_CHARACTER, "forget_sheet"),
    "make_change": (*_CHARACTER, "make_change"),
    "finish_sheet": (*_CHARACTER, "finish_sheet"),
    "write_test": _TEST,
    "change_test": (*_TEST, "may_change"),
    "start_test": (*_START, "offers_for"),  # A resolved Subject needs no text lookup.
    "resolve_subject": ("resolve_subject",),
    "answer": _ANSWER,
    "show_result": ("read_result", "show_result"),
    "check_options": ("check_options",),
    "attack_options": ("check_options", "attack_prompt"),
    "steps": (*_CHARACTER, "creation_steps", "step_view", "make_change", "tell"),
    # A host can open the frame itself and keep its existing list, editor and final action.
    "step_ticks": ("step_ticks",),
    "campaign_rules": ("campaign_roster", "campaign_rules"),
    "step_entry": (),
    "step_start": ("start_sheet",),
    "step_delete": ("forget_sheet",),
    "step_finish": ("finish_sheet", "creation_state"),
    "sheet_screens": _SHEET_SCREENS,
    "roll_screens": _ROLL_SCREENS,
    "pick_screens": (*_CHARACTER, "start_sheet", "copy_sheet", "forget_sheet", "make_change",
                     "sheet_view", "restore_screen", "tell", "pick_list", "pick_card"),
    "picker": ("pick_list", "pick_card"),
    "sheet_storage": ("sheet_storage",),
    "announced_changes": ("announced_changes",),
    "sheet_list": _SHEET_READ,
    "sheet_view": _SHEET_READ,
    # A section-only editor needs neither creation nor deletion. The full family still requires both.
    "sheet_edit": tuple(k for k in _SHEET_PRESS if k not in ("creation_state", "finish_sheet", "forget_sheet")),
    "action_groups": (*_TEST, "offers_for", "answer", "action_host"),
    "roll_post": _ROLL_PRESS,
    "roll_form": _ROLL_PRESS,
    "confirm": (*_CHARACTER, "tell"),
    "history": ("history_browser",),
    "waiting": ("waiting_host",),
    "decisions": (),  # a game's decision kinds come from Commands.decisions, not from contract callbacks
    "help": (),  # /help's topic menu (engine/discord/help.py); the game's Help comes from Game.help
}
# The screens a game switches on one by one. engine/discord/recovery.py routes each one's controls.
SCREENS = {name: OPERATIONS[name] for name in
           ("steps", "step_entry", "step_start", "step_delete", "step_finish",
            "attack_options", "action_groups", "sheet_list", "sheet_view", "sheet_edit", "pick_screens", "picker", "roll_post", "roll_form", "confirm",
            "decisions", "waiting", "history", "help", "campaign_rules")}
# Names for a family's screens together with the commands that open them.
FAMILIES = {
    "campaign_rules": ("campaign_rules",),
    "sheet_screens": ("sheet_list", "sheet_view", "sheet_edit", "confirm"),
    "roll_screens": ("roll_post", "roll_form", "confirm"),
    # The picker on a sheet's sections is the picker too: its controls are the picker's.
    "pick_screens": ("pick_screens", "picker"),
}
for _family, _members in FAMILIES.items():  # a family needs every callback its screens need
    if {name for screen in _members for name in OPERATIONS[screen]} - set(OPERATIONS[_family]):
        raise RuntimeError(f"{_family} lacks callbacks of its screens")
# The screens each screen's controls open. A game that switches a screen on switches these on too, or
# start-up stops, so every control a screen draws is routed after a restart: a form's edit can ask for a
# confirmation; the picker returns to its section. A page draws a control only when the game uses the screen it
# opens (its list, its editor, a confirmation, the picker), so a page needs none of them.
# A hosted picker returns to the game's own screen, which the game recovers.
LEADS = {
    "campaign_rules": (),
    "steps": ("sheet_view", "confirm"),
    "step_entry": ("steps",),
    "step_start": ("steps", "sheet_list"),
    "step_delete": ("steps",),
    "step_finish": ("steps",),
    "attack_options": (),
    "sheet_list": ("sheet_view",),
    "sheet_view": (),
    "sheet_edit": ("sheet_view", "confirm"),
    "pick_screens": ("sheet_view", "confirm"),
    "picker": (),
    "action_groups": (),
    "roll_post": ("roll_form", "confirm"),
    "roll_form": ("roll_post", "confirm"),
    "confirm": (),
    "decisions": (),
    "waiting": (),
    "history": ("decisions",),
    "help": (),
}
# A confirmation is answered by the screen that asked for it (engine/discord/confirm.py::asks): these screens
# ask. A game that switches confirm on needs one of them.
ASKERS = ("sheet_view", "roll_post")
# A picker can be declared on its own or as part of the sheet picker family.
PICKERS = FAMILIES["pick_screens"]
# The runner consults event_scope and touches only when a game supplies them; answer_with answers a contest with a
# kind of answer the game offered (an "answer:<kind>" offer).
_CONTRACTS = (*dict.fromkeys(field for fields in OPERATIONS.values() for field in fields), "event_scope", "touches",
              "answer_with", "sheet_entries", "sheet_editor", "editor_form", "editor_save", "delete_sheet",
              "housekeeping", "may_unseal", "delete_refusal", "unanswered_by", "named_campaign", "offer_channel", "step_valid", "campaign_participant", "campaign_roster", "campaign_answering")


def is_engine_schema(folder: str) -> bool:
    engine = paths.dirname(__file__)
    path = paths.join(paths.dirname(engine), folder)
    return paths.normcase(paths.realpath(path)) == paths.normcase(paths.realpath(paths.join(engine, "schema")))


def check_migration(name: str, engine: bool):
    digits, separator, _ = name.partition("_")
    if not (separator and digits.isdecimal() and name.endswith((".sql", ".py"))):
        return
    if len(digits) != 3 or not digits.isascii():
        raise RuntimeError(f"Invalid migration {name}. Expected a three-digit version.")
    if digits == "000" or engine != ("002" <= digits <= "099"):
        allowed = "002-099" if engine else "001 or 100-999"
        raise RuntimeError(f"Invalid migration {name}. Expected version {allowed}.")


class TargetError(SystemExit):
    """A startup refusal tied to a field in the game description."""

    def __init__(self, field, message):
        super().__init__(message)
        self.field = field


def resolve(name: str):
    """Load one module:thing at its point of use."""
    module, attr = name.split(":")
    return getattr(import_module(module), attr)


@dataclass(frozen=True)
class Schema:
    folders: tuple[str, ...]
    functions: tuple[str, ...] = ()  # installers called with (connection, path)
    before_open: str | None = None  # startup check before creating a database or its folder
    apply_with: Mapping[int, int] = field(default_factory=dict)  # defer a version to its partner's step
    sheet_table: str = ""
    sheet_data: tuple[str, ...] = ()
    sheet_work: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Commands:
    groups: tuple[str, ...]  # cog classes
    free: tuple[str, ...]    # register(bot)
    dead_press: str | None = None
    after_ready: tuple[str, ...] = ()  # async callbacks taking the bot
    posted: str | None = None  # (view, message) after sending controls
    fresh_recipients: str | None = None  # (view) -> people asked by this action
    gm_notice: str | None = None  # (interaction, view, subject, embed, text) -> a new public request for the GM
    has_open_question: str | None = None  # (view) -> preserve its buttons
    editor_return: str | None = None  # redraw an adjacent step after cancelling its question
    build_text: str | None = None  # game-specific sharing controls and recovery commands
    open_draft: str | None = None  # check the draft, owner and optional opening revision
    editor_receipt: str | None = None  # (interaction, character, view) -> extra text on private Finish
    editor_link: str | None = None  # hand-off from an editor to another screen
    sheet_answer: tuple[str, str] | None = None  # Sheet label key and options callback (tx, channel, actor)
    cast_invitations: bool = False  # Named sheets require an active seat at the opening table.
    reveal_notify: str | None = None  # (tx, position) -> user IDs for the first publication only
    quick_answer: bool = False  # Subject and optional value only, using default options.
    # () -> engine/discord/decisions.py::Kind for each kind of stored decision the game moved onto the shared
    # decision post (its screen opt-in is "decisions")
    decisions: tuple[str, ...] = ()
    campaign_screen: str | None = None  # () -> game wording and campaign screen hooks
    cast_actions: bool = False  # shared sheet and roll commands play in the linked campaign for its cast
    roll_number: str = "number"  # slash option, also named in the way back after a failed delivery
    rolls_per_channel: bool = True
    recent_cast_rolls: bool = False  # Include public results of the viewer's active campaigns.
    step_action: str | None = None  # (interaction, place, key, pending) -> checked host response
    step_edit_preview: str | None = None  # (interaction, place, pending) -> reopen the host's input
    step_editor: str | None = None  # (interaction, link) -> text and editor with a way back
    step_host: str | None = None  # (interaction, frame, panel, language) -> add the host's own controls
    sheet_links: str | None = None  # (connection, interaction, viewer, page key, view) -> add navigation
    event_controls: str | None = None  # (interaction, outcome) -> controls on the final receipt
    roll_preview: str | None = None  # (interaction, view, start terms, confirmation) -> extra choices on a roll preview
    roll_saved: str | None = None  # async (interaction, outcome) -> refresh a related public post
    roll_controls: str | None = None  # (connection, position, viewer, place, buttons) -> related actions
    post_controls: str | None = None  # (connection, test) -> additional controls for its public post
    step_restore: str | None = None  # (interaction, channel, coded place) -> host admission and fresh screen


@dataclass(frozen=True)
class ExceptionTexts:
    """Catalogue keys for games offering private, reviewable sheet exceptions."""
    active: str  # (connection, sheet, field, value) -> the exception still applies
    retry: str = "outside_retry"
    line: str = "outside_line"
    number: str = "outside_range"
    notice: str = "outside_notice"
    clear: str = "outside_clear"
    cleared: str = "outside_cleared"


@dataclass(frozen=True)
class Texts:
    languages: dict[str, str]  # in catalogue column order, default first
    entries: str
    locale_prefixes: dict[str, str] = field(default_factory=dict)  # first matching prefix wins
    names: str | None = None  # (connection) -> language -> key -> display name
    name_params: set[str] = field(default_factory=set)
    variant_params: dict[str, tuple[str, ...]] = field(default_factory=dict)
    defaults: str | None = None
    replaces: dict[str, tuple[str, ...]] = field(default_factory=dict)
    singular: dict[str, str] = field(default_factory=dict)
    escape_names: bool = False  # Keep typed names literal in shared messages.
    campaign_end_reason: str | None = None  # History reason for players released when their campaign ends
    # Text keys for engine/discord/replies.py::refuse, by reason; the engine's own wording otherwise.
    refusals: dict[str, str] = field(default_factory=dict)
    uncertain_post: str | None = None  # Private notice after an ambiguous channel send
    exceptions: ExceptionTexts | None = None


@dataclass(frozen=True)
class FreeRoll:
    description: str = "Roll numbered dice in public without saving a test."
    expr: str = "Add or subtract dice and whole numbers, for example d100 or 2d6+1."
    roller: str | None = None  # (tx, user, guild, channel) -> character for named terms
    hidden: str = ""
    choose_character: str | None = None  # optional private choice before rolling a named term
    refuse_hidden: str | None = None  # same arguments, raises CharacterError if refused


@dataclass(frozen=True)
class Reports:
    """`/report` (engine/discord/report.py). The game keeps its private tickets in its own database; the engine
    owns the command, the checks before saving, the wait between one person's tickets and the reply."""
    last: str                    # (tx, user) -> seconds since the person's latest saved ticket, or None
    save: str                    # (tx, Ticket) -> Filed: the private ticket, inside the engine's transaction;
                                 # the game recognises or ignores the roll number the person named
    snapshot: str | None = None  # (tx, Ticket, Filed) -> Share or None: the file the person may share, kept by
                                 # the game in a second transaction, so that a failure loses only the file

    missing_roll: str = "jr_missing"  # catalogue key for an unavailable reference
    resources: str | None = None  # (tx, character, viewer) -> visible numeric resources by fixed key

    reading: str | None = None  # (tx, test, result, viewer) -> ReportReading or None for a reference only

    @classmethod
    def journal(cls, resources: str, reading: str | None = None):
        return cls("engine.table.reports:last", "engine.table.reports:save",
                   "engine.table.reports:snapshot", missing_roll="rep_unrecognised", resources=resources,
                   reading=reading)


@dataclass(frozen=True)
class Facilities:
    questions: bool
    outbox: bool


@dataclass(frozen=True)
class Game:
    key: str
    title: str
    env_prefix: str
    env_file: str
    data_dir: str
    db_default: str
    first_migration: str
    variants: dict[str, str]  # stored key -> text code
    default_variant: str
    roles: dict[str, str]
    schema: Schema
    load_content: str | None
    commands: Commands
    texts: Texts
    adjust_digits: int
    free_roll: FreeRoll | None = None
    dice_terms: str | None = None  # (character or None) -> word -> expression.NamedTerm
    variant_aliases: dict[str, str] = field(default_factory=dict)
    issues_url: str = ""
    help: str | None = None  # () -> engine/discord/help.py::Help, the starting card and topics of /help
    reports: Reports | None = None
    first_install: bool = False
    campaign_gm_role: str | None = None  # opt in to links and locked role lookup on scoped actions
    # Stored campaign roles that count as the audience "gm" (engine/table/audience.py); campaign_gm_role alone if empty.
    gm_roles: tuple[str, ...] = ()
    campaign_player_role: str = "player"
    campaign_assistant_role: str | None = None
    campaign_rules: str | None = None  # () -> engine.table.campaign_rules.Rules
    campaign_roster: str | None = None  # (connection) -> CampaignRoster with the game's sheet and rules hooks
    campaign_answering: str | None = None  # context manager for a campaign action answering a stored question
    history_quiet_exclusions: tuple[str, ...] = ()  # kinds outside the game's sheet change notifications
    # Variants of a record its maker answers for rather than a player (a combatant card): never anyone's "only
    # sheet", outside the sheet limit, marked where records are listed, and refusals name its maker.
    made_variants: tuple[str, ...] = ()
    made_owner_access: str | None = None  # (connection, character, owner) -> whether ownership grants access
    made_requires_gm: bool = False  # even the maker needs a current role to open this card
    made_campaign: str | None = None  # (connection, character) -> original campaign ID, including archives, or None
    held_sheet: str | None = None  # (connection, user, character, campaign) -> past GM access shown by game records
    sheet_lines: str | None = None  # (connection, rows, *, late, asked, standalone) -> (text, ids) pairs
    mark_changes: str | None = None  # (path, ids, delivery, late, attack)
    loggers: str | None = None  # module name -> logger name
    # Signatures and data for these callbacks live in engine.table.contracts.
    operations: tuple[str, ...] = ()
    value_list: str | None = None
    sheet_storage: str | None = None
    sheet_forms: str | None = None
    read_values: str | None = None
    # List starts, with variant, collection limit and the name, guided and ordinary text keys.
    sheet_starts: tuple[str, int | None, str | tuple[str, str], str, str] | None = None
    step_commits: tuple[str, ...] = ()  # step buttons opening a confirmed save
    step_discards: tuple[str, ...] = ()  # action keys that permanently discard guided answers
    creation_steps: str | None = None
    step_view: str | None = None
    step_valid: str | None = None
    step_ticks: str | None = None
    creation_state: str | None = None
    start_sheet: str | None = None
    finish_sheet: str | None = None
    copy_sheet: str | None = None
    forget_sheet: str | None = None
    live_sheet_limit: int = 100
    # Additional sheets named by roll options, including another player’s helper.
    roll_sheets: tuple[str, ...] = ()
    archive_in_editor: bool = False
    housekeeping: str | None = None  # Archive and account transfer checks and consequences
    delete_refusal: str | None = None  # (tx, character) -> reason to disable Delete, or None
    history_browser: str | None = None  # () -> campaign History feed, host and undo decision
    creation_selector: str | None = None  # published choice that can identify this game's campaign
    waiting_members: bool = False  # allow seated players to page their own filtered feed
    waiting_host: str | None = None  # (interaction, campaign, character or None, start, *, change=None) -> private card and controls
    sheet_entries: str | None = None
    sheet_editor: str | None = None
    editor_form: str | None = None
    editor_save: str | None = None
    delete_sheet: str | None = None
    sheet_view: str | None = None
    restore_screen: str | None = None
    name_of: str | None = None
    rules_in_force: str | None = None
    suggest_subjects: str | None = None
    resolve_subject: str | None = None
    make_change: str | None = None
    tell: str | None = None
    announced_changes: str | None = None
    check_options: str | None = None
    attack_prompt: str | None = None
    start_test: str | None = None
    may_change: str | None = None
    read_result: str | None = None
    show_result: str | None = None
    action_host: str | None = None  # Discord host for an offer on a game-owned post
    offers_for: str | None = None
    answer: str | None = None
    pick_list: str | None = None
    pick_card: str | None = None
    event_scope: str | None = None
    unanswered_by: str | None = None  # Optional audience and refusal for closing a named invitation.
    may_unseal: str | None = None  # (reader, test number, user) in the original place, under lock
    named_campaign: str | None = None  # Which campaign, if any, may also answer for this record.
    offer_channel: str | None = None  # (tx, original, channel, campaign) -> bool; default same channel
    touches: str | None = None
    answer_with: str | None = None
    campaign_participant: str | None = None  # (tx, participant) -> extended cast record or None (engine/table/campaigns.py)
    test_token: Callable[[], str] | None = field(default=None, repr=False)  # test launcher only, on demand
    command_counterparts: Mapping[str, str] = field(default_factory=dict)

    def sheet_recovery_hint(self, screen, index):
        """Optional directions when old editor pages or retired sections move."""
        return None

    def confirmation_kind(self, action, need):
        """Presentation only. A game can classify a question without changing its stored terms."""
        if "discard" in need.reasons:
            return "discard"
        if action.kind in ("finish", "campaign_rules"):
            return "commit"
        if action.kind == "step":
            key = action.data["data"]["control"]
            if key in self.step_discards:
                return "discard"
            if key in self.step_commits:
                return "commit"
        if self.texts.exceptions and need.reasons == ("exception",):
            return "commit"
        return None

    def screens(self) -> set[str]:
        """The shared screens the game switched on, alone or with their family."""
        return {screen for name in self.operations for screen in FAMILIES.get(name, (name,)) if screen in SCREENS}

    def uses(self, screen: str) -> bool:
        return screen in self.screens()

    @property
    def uses_journal(self) -> bool:
        return any(map(is_engine_schema, self.schema.folders))

    @property
    def facilities(self) -> Facilities:
        return Facilities(
            questions=bool(self.commands.posted or self.commands.has_open_question),
            outbox=bool(self.sheet_lines and self.mark_changes),
        )

    def targets(self):
        """Yield field paths and references in startup order, without importing anything."""
        commands = self.commands
        for path, value in (
            ("texts.entries", self.texts.entries), ("texts.defaults", self.texts.defaults),
            ("texts.names", self.texts.names), ("dice_terms", self.dice_terms),
            *(("free_roll." + name, getattr(self.free_roll, name, None))
              for name in ("roller", "refuse_hidden", "choose_character")),
            ("schema.functions", self.schema.functions), ("schema.before_open", self.schema.before_open),
            ("load_content", self.load_content),
            ("help", self.help), *(("reports." + name, getattr(self.reports, name, None))
                                   for name in ("last", "save", "snapshot", "resources", "reading")),
            ("commands.editor_return", commands.editor_return),
            ("commands.open_draft", commands.open_draft),
            ("commands.build_text", commands.build_text),
            ("commands.editor_receipt", commands.editor_receipt),
            ("commands.editor_link", commands.editor_link),
            ("commands.step_action", commands.step_action),
            ("commands.step_edit_preview", commands.step_edit_preview),
            ("commands.step_editor", commands.step_editor),
            ("commands.step_host", commands.step_host),
            ("commands.sheet_links", commands.sheet_links),
            ("commands.event_controls", commands.event_controls),
            ("commands.roll_preview", commands.roll_preview),
            ("commands.roll_saved", commands.roll_saved),
            ("commands.roll_controls", commands.roll_controls),
            ("commands.post_controls", commands.post_controls),
            ("commands.step_restore", commands.step_restore),
            ("commands.campaign_screen", commands.campaign_screen),
            ("commands.groups", commands.groups),
            ("commands.free", commands.free), ("commands.dead_press", commands.dead_press),
            ("commands.after_ready", commands.after_ready), ("commands.decisions", commands.decisions),
            ("commands.posted", commands.posted), ("commands.fresh_recipients", commands.fresh_recipients),
            ("commands.gm_notice", commands.gm_notice),
            ("commands.has_open_question", commands.has_open_question),
            ("made_owner_access", self.made_owner_access),
            ("made_campaign", self.made_campaign), ("held_sheet", self.held_sheet), ("sheet_lines", self.sheet_lines),
            ("mark_changes", self.mark_changes), ("loggers", self.loggers),
        ):
            if isinstance(value, str) and path in ("schema.functions", "commands.groups", "commands.free",
                                                   "commands.after_ready", "commands.decisions"):
                raise SystemExit(f"{self.title} field {path} = {value!r} must be a tuple of names.")
            if isinstance(value, (tuple, list)):
                for index, name in enumerate(value):
                    yield f"{path}[{index}]", name
            elif value is not None:
                yield path, value
        for path in _CONTRACTS:
            name = getattr(self, path)
            if name is not None:
                if not isinstance(name, str):
                    raise SystemExit(f"{self.title} field {path} = {name!r} must be a name.")
                yield path, name

    def resolve_target(self, path: str, name: str):
        """Report the same field for early text and logger loads as for pre-login checks."""
        source = f"{self.title} field {path} = {name!r}"
        try:
            target = resolve(name)
        except Exception as exc:
            cause = " ".join(str(exc).split())
            raise TargetError(path, f"{source} could not be resolved ({type(exc).__name__}: {cause}).") from None
        if path in ("texts.entries", "texts.defaults", "loggers"):
            if not isinstance(target, Mapping):
                raise TargetError(path, f"{source} must name a mapping.")
        elif not callable(target):
            raise TargetError(path, f"{source} must name a callable.")
        return target

    def logger_name(self, module: str) -> str:
        if self.loggers is None:
            return module
        return self.resolve_target("loggers", self.loggers).get(module, module)

    def _check_schema(self):
        shared = tuple(map(is_engine_schema, self.schema.folders))
        if sum(shared) > 1:
            raise SystemExit(f"{self.title} field schema.folders repeats the engine schema.")
        if not any(shared):
            for field_name in _CONTRACTS:
                if getattr(self, field_name) is not None:
                    raise SystemExit(f"{self.title} field {field_name} requires engine/schema in schema.folders.")
            if self.operations:
                raise SystemExit(f"{self.title} operations require engine/schema in schema.folders.")
        for operation in self.operations:
            if operation not in OPERATIONS:
                raise SystemExit(f"{self.title} unknown journal operation {operation!r}.")
            for field_name in OPERATIONS[operation]:
                if not getattr(self, field_name):
                    raise SystemExit(f"{self.title} needs field {field_name} for {operation}.")
        screens = self.screens()
        if self.campaign_rules and ("campaign_rules" not in screens or not self.commands.campaign_screen
                                    or not self.campaign_gm_role):
            raise SystemExit(f"{self.title} needs campaign_rules, a campaign screen and a primary GM role.")
        if ("help" in screens) != (self.help is not None):
            raise SystemExit(f"{self.title} needs both the help operation and the help target.")
        if "step_ticks" in self.operations and ("steps" not in screens or "take" not in self.step_commits):
            raise SystemExit(f"{self.title} needs steps and take in step_commits for step_ticks.")
        if "step_start" in screens and (not isinstance(self.sheet_starts, tuple) or len(self.sheet_starts) != 5):
            raise SystemExit(f"{self.title} needs field sheet_starts for step_start as a five-entry tuple "
                             "(variant, limit, caption, guided, ordinary).")
        for screen in sorted(screens, key=tuple(SCREENS).index):
            for lead in LEADS[screen]:
                if lead not in screens:
                    raise SystemExit(f"{self.title} needs screen {lead} in operations: {screen}'s controls open it.")
        if "confirm" in screens and not screens.intersection(ASKERS):
            raise SystemExit(f"{self.title} needs screen {' or '.join(ASKERS)} in operations: they ask for confirm.")
        # A section names a list to pick from only for a game that reads lists (pick_list); its button is drawn
        # only where a screen that draws the picker is on, so a game that reads lists without one would show a
        # section with its button missing. Either spelling of that screen counts.
        if self.pick_list and not screens.intersection(PICKERS):
            raise SystemExit(f"{self.title} needs screen {' or '.join(PICKERS)} in operations: pick_list is set, "
                             "so a section can name a list, and only that screen draws it.")
        root = paths.dirname(paths.dirname(__file__))
        for folder, engine in zip(self.schema.folders, shared):
            try:
                for name in sorted(listdir(paths.join(root, folder))):
                    check_migration(name, engine)
            except (OSError, RuntimeError) as exc:
                raise TargetError("schema.folders", f"{self.title} field schema.folders: {exc}") from None

    def resolve_startup(self) -> None:
        """Fail before login if any part of the selected installation is missing."""
        self._check_schema()
        for role in self.gm_roles:
            if role not in self.roles:
                raise SystemExit(f"{self.title} field gm_roles names {role!r}, which is not in roles.")
        if self.gm_roles and self.campaign_gm_role and self.campaign_gm_role not in self.gm_roles:
            raise SystemExit(f"{self.title} field gm_roles must include campaign_gm_role {self.campaign_gm_role!r}.")
        if self.campaign_gm_role is not None:
            player = self.campaign_player_role
            if player not in self.roles:
                raise SystemExit(f"{self.title} field campaign_player_role names {player!r}, which is not in roles.")
            if player == self.campaign_gm_role or player in self.gm_roles:
                raise SystemExit(f"{self.title} field campaign_player_role cannot name a GM role ({player!r}).")
        assistant = self.campaign_assistant_role
        if assistant is not None and (not self.campaign_gm_role or assistant == self.campaign_gm_role
                                      or assistant not in self.gm_roles):
            raise SystemExit(f"{self.title} field campaign_assistant_role must name a distinct second GM role.")
        if self.free_roll and (bool(self.free_roll.hidden) != bool(self.free_roll.refuse_hidden)
                               or self.dice_terms and not self.free_roll.roller):
            raise SystemExit(f"{self.title} needs matching free roll options and callbacks.")
        if self.reports is not None and not (isinstance(self.reports, Reports) and isinstance(self.reports.last, str)
                                             and isinstance(self.reports.save, str)):
            raise SystemExit(f"{self.title} field reports must be a Reports naming last and save.")
        if (self.sheet_lines is None) != (self.mark_changes is None):
            raise SystemExit(f"{self.title} needs both sheet_lines = {self.sheet_lines!r} "
                             f"and mark_changes = {self.mark_changes!r} for sheet delivery.")
        for path, name in self.targets():
            self.resolve_target(path, name)

    @property
    def variant_env(self) -> str:
        return self.env_prefix + "DEFAULT_RULESET"
