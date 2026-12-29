"""Installed vocabulary, thresholds and effects. Paths in errors use zero-based JSON indices."""
from dataclasses import dataclass, replace
import json
import logging
import re

from engine.storage import content as checks
from engine.storage.content import InstalledContent, check_saved, load_error, read_json, reference, require

from moshbot import form_map, care_content, combat_content, creation_content, downtime_content, contractor_content, ship_content


@dataclass(frozen=True)
class Content:
    stats: dict
    saves: dict
    classes: dict
    skills: dict
    panic: tuple
    rules: dict
    combat: dict | None = None
    care: dict | None = None
    creation: dict | None = None
    death: tuple[str, ...] = ()
    ships: dict | None = None
    contractors: dict | None = None
    downtime: dict | None = None
    sheet_forms: dict | None = None
    invalid_forms: tuple = ()
    form_source: str = ""

    @property
    def scores(self):
        return self.stats | self.saves


catalogue = InstalledContent(
    "MOSH_CONTENT_FILE", "mosh-content.json", "Content has not been installed",
    default_problem="The default content file must be a separate file outside the first installation’s "
                    "private files. Check the path and make sure the file has no hard links.",
)
content = catalogue.get
content_path = catalogue.path


def fields(row, path, required, optional=()):
    checks.fields(row, (*required, *optional), path, required=required, indexed=True)


def text(value, path, limit=40):
    checks.text(value, path, limit, forbidden="@", problem=f"expected a single line up to {limit} characters")


def number(value, path, high, low=1):
    checks.integer(value, path, low, high)


def unique(names, name, path):
    checks.unique(names, name, path, "duplicate name or code")


def validate(data):
    lists = ("stats", "saves", "classes", "skills", "panic")
    fields(data, "root", (*lists, "rules"), ("combat", "care", "creation", "death", "downtime", "contractors", "ships", "sheet_forms"))
    for key in lists:
        checks.entries(data[key], "root." + key, problem="expected a nonempty list")
    rules = data["rules"]
    fields(rules, "root.rules", ("failure", "minimum", "cap", "stress_gain", "recovery"))
    number(rules["failure"], "root.rules.failure", 99)
    number(rules["cap"], "root.rules.cap", 100, 2)
    number(rules["minimum"], "root.rules.minimum", rules["cap"], 0)
    number(rules["stress_gain"], "root.rules.stress_gain", rules["cap"])
    recovery = rules["recovery"]
    fields(recovery, "root.rules.recovery", ("save", "hours"))
    number(recovery["hours"], "root.rules.recovery.hours", 999)
    labels = {"rest", "panic"}
    groups = {}
    for key in ("stats", "saves", "skills"):
        group = groups[key] = {}
        if key != "skills":
            require(len(data[key]) <= 5, "root." + key, "one editor form holds up to five scores")
        else:
            labels = set()
        for i, row in enumerate(data[key]):
            path = f"root.{key}[{i}]"
            skill = key == "skills"
            fields(row, path, ("code", "name", "tier", "bonus") if skill else ("code", "name"))
            code, name = row["code"], row["name"]
            text(name, path + ".name")
            require(isinstance(code, str) and re.fullmatch("[a-z][a-z0-9_]{0,29}", code),
                    path + ".code", "expected a short lowercase identifier")
            unique(labels, code, path + ".code")
            if name.casefold() != code:
                unique(labels, name, path + ".name")
            if skill:
                text(row["tier"], path + ".tier", 24)
                number(row["bonus"], path + ".bonus", 999)
            group[code] = row if skill else name
    saves = groups["saves"]
    reference(recovery["save"], saves, "root.rules.recovery.save", "unknown Save")
    classes = {}
    names = set()
    triggers = {"panic", "panic_check"} | {op + k for op in ("failed:", "nearby:") for k in saves}
    for i, row in enumerate(data["classes"]):
        path = f"root.classes[{i}]"
        if isinstance(row, str):
            row = {"name": row}
        fields(row, path, ("name",), ("trigger", "response", "crew_stress", "crew_save", "session_edge", "training"))
        text(row["name"], path + ".name")
        unique(names, row["name"], path + ".name")
        if "response" in row or "trigger" in row:
            text(row.get("response"), path + ".response", 160)
            text(row.get("trigger"), path + ".trigger")
            reference(row["trigger"], triggers, path + ".trigger", "unknown trigger")
        effects = set(row) & {"crew_stress", "crew_save", "session_edge"}
        require(len(effects) <= 1, path, "choose one response")
        if "crew_stress" in row:
            require(row.get("trigger", "").startswith("failed:"), path, "expected a failed Save trigger")
            number(row["crew_stress"], path + ".crew_stress", 100)
        if "crew_save" in row:
            require(row.get("trigger") == "panic", path, "expected a panic trigger")
            reference(row["crew_save"], saves, path + ".crew_save", "unknown Save")
        if "session_edge" in row:
            require(row["session_edge"] is True and row.get("trigger") == "panic_check", path,
                    "expected true and a panic_check trigger")
        if "training" in row:
            require(row.get("trigger") == "panic", path, "training needs a Panic response")
            reference(row["training"], groups["skills"], path + ".training", "unknown skill")
        classes[row["name"]] = row
    numeric = ("relief", "stress", "wounds", "minimum", "extra")
    for i, row in enumerate(data["panic"]):
        path = f"root.panic[{i}]"
        fields(row, path, ("name", "face"), (*numeric, "condition", "manual", "once", "code", "duration", "timed",
                                                  "close_stress", "all_stress", "echo"))
        number(row["face"], path + ".face", i + 1, i + 1)
        text(row["name"], path + ".name", 60)
        require(any(k in row for k in (*numeric, "condition", "manual", "once")), path, "missing effect")
        require(len(set(row) & {"all_stress", "close_stress"}) <= 1, path, "choose one crew range")
        for key in ("all_stress", "close_stress", "echo"):
            if key in row:
                number(row[key], path + "." + key, 100)
                require(("condition" in row and "code" not in row) if key == "echo" else "once" in row,
                        path, "echo needs an uncoded condition, crew Stress needs once")
        if "code" in row:
            require("condition" in row and row["code"] in ("reverse", "panic_minus", "rest_minus", "mute"),
                    path + ".code", "expected condition and a supported effect")
        if "timed" in row:
            require(row["timed"] is True and "manual" in row, path + ".timed", "expected true and a reminder")
        if "duration" in row:
            d = row["duration"]
            fields(d, path + ".duration", ("dice", "sides", "unit"))
            number(d["dice"], path + ".duration.dice", 10)
            number(d["sides"], path + ".duration.sides", 100, 2)
            text(d["unit"], path + ".duration.unit", 16)
            require("manual" in row, path + ".manual", "missing timed reminder")
        require(not ("relief" in row and "stress" in row), path, "conflicting Stress effects")
        for key in numeric:
            if key in row:
                number(row[key], path + "." + key, 2 if key == "extra" else 100, 2 if key == "relief" else 1)
        for key in ("condition", "manual", "once"):
            if key in row:
                text(row[key], path + "." + key, 160)
    require(len(data["panic"]) == rules["cap"], "root.panic", "one ordered entry per die face up to rules.cap")
    book = Content(groups["stats"], groups["saves"], classes, groups["skills"],
                   tuple(data["panic"]), rules,
                   combat_content.validate(data["combat"], groups["stats"], groups["stats"] | saves)
                   if "combat" in data else None,
                   care_content.validate(data["care"], groups["stats"] | saves, saves) if "care" in data else None)
    if "death" in data:
        table = data["death"]
        require(isinstance(table, list) and len(table) == 10, "root.death", "expected ten outcomes in face order")
        for i, effect in enumerate(table):
            require(effect in ("wake", "dying", "coma", "dead"), f"root.death[{i}]", "unknown outcome")
        book = replace(book, death=tuple(table))
    if "creation" in data:
        book = replace(book, creation=creation_content.validate(data["creation"], book))
    if "downtime" in data:
        book = replace(book, downtime=downtime_content.validate(data["downtime"], book))
    if "ships" in data:
        book = replace(book, ships=ship_content.validate(data["ships"], book))
    if "contractors" in data:
        book = replace(book, contractors=contractor_content.validate(data["contractors"]))
    if "sheet_forms" in data:
        book = replace(book, sheet_forms=form_map.validate(data["sheet_forms"], book))
    return book


def read_file(path, *, log=None):
    # Stop the decoder before it can print an arbitrary member in a duplicate path.
    keys = {
        **form_map.KEYS, **combat_content.KEYS, **care_content.KEYS, **creation_content.KEYS, **downtime_content.KEYS, **contractor_content.KEYS, **ship_content.KEYS,
        "root": "stats saves classes skills panic rules combat care creation death downtime contractors ships sheet_forms",
        "root.rules": "failure minimum cap stress_gain recovery",
        "root.rules.recovery": "save hours",
        "root.classes[]": "name trigger response crew_save crew_stress session_edge training",
        "root.stats[]": "code name", "root.saves[]": "code name",
        "root.skills[]": "code name bonus tier",
        "root.panic[]": "face name relief stress wounds minimum extra condition code manual once duration timed all_stress close_stress echo",
        "root.panic[].duration": "dice sides unit",
    }

    def known(parent, key):
        if parent == "root.creation.prerequisites" or re.fullmatch(r"root\.creation\.classes\[\d+\]\.adjust", parent):
            return bool(re.fullmatch("[a-z][a-z0-9_]{0,29}", key))
        return key in keys.get(re.sub(r"\[\d+\]", "[]", parent), "").split()

    def runtime(data):
        if not isinstance(data, dict) or "sheet_forms" not in data:
            return replace(validate(data), form_source=str(path))
        raw = data.pop("sheet_forms")
        book = validate(data)
        tables, invalid = {}, []
        kinds = ("character", "ship")
        if not isinstance(raw, dict) or raw.keys() - set(kinds):
            invalid.extend(kinds)
            log.warning("Invalid sheet_forms in %s", path)
        else:
            for kind, rows in raw.items():
                try:
                    tables.update(form_map.validate({kind: rows}, book))
                except ValueError as exc:
                    log.warning("Cannot use sheet_forms.%s in %s (%s)", kind, path, exc)
                    invalid.append(kind)
        return replace(book, sheet_forms=tables, invalid_forms=tuple(invalid), form_source=str(path))

    optional = ("root.sheet_forms", "root.sheet_forms.character", "root.sheet_forms.ship")
    return read_json(path, validate if log is None else runtime, known=known, hidden=("root.creation.prerequisites",),
                     optional=() if log is None else optional)


def load_content(conn, settings, log):
    path = content_path(settings)
    data = read_file(path, log=logging.getLogger(__name__))
    for query, group, choices in (
        ("SELECT DISTINCT career FROM mosh_sheets WHERE career IS NOT NULL", "classes", data.classes),
        ("SELECT DISTINCT code FROM mosh_scores", "stats/saves", data.scores),
        ("SELECT DISTINCT code FROM mosh_skills", "skills", data.skills),
    ):
        check_saved(conn, path, query, choices, f"root.{group} lacks a saved entry")
    check_saved(conn, path, "SELECT DISTINCT response FROM mosh_accounts WHERE response IS NOT NULL",
                {k for k, v in data.classes.items() if v.get("trigger") == "panic"},
                "root.classes lacks a saved response")
    for stage, raw in conn.execute("SELECT stage,terms FROM mosh_projects"):
        if stage == "dead":
            continue
        terms = json.loads(raw)
        service = terms.get("service")
        if (not data.downtime or "skill" in terms and terms["skill"] not in data.skills
                or "port" in terms and terms["subject"] not in data.saves
                or service and (service["stat"] not in data.stats or service["career"] not in data.classes
                                or not set(service["fixed"]) <= data.skills.keys())):
            raise load_error(path, "restore matching downtime data for pending work")
    if conn.execute("SELECT 1 FROM mosh_sheets WHERE stress > ?", (data.rules["cap"],)).fetchone():
        raise load_error(path, "root.rules.cap is below a saved Stress value")
    for wid, raw, shots in conn.execute("SELECT weapon_id, profile, shots FROM mosh_weapons ORDER BY weapon_id"):
        try:
            require(data.combat, "root.combat", "needed for saved weapons")
            item = json.loads(raw)
            field = f"saved weapon #{wid}"
            combat_content.weapon(item, field, data.combat)
            require(shots is item["shots"] is None or
                    shots is not None and item["shots"] is not None and 0 <= shots <= item["shots"],
                    field, "invalid saved magazine")
        except ValueError as exc:
            raise load_error(path, exc) from None
    if not data.combat and conn.execute("SELECT 1 FROM mosh_defence LIMIT 1").fetchone():
        raise load_error(path, "root.combat needed for saved protection or injuries")
    for pending, in conn.execute("SELECT pending FROM mosh_defence WHERE pending != ''"):
        state = json.loads(pending)
        items = [*state.get("items", ()), *state.get("effects", ())]
        for result in state.get("more", ()):
            items.extend(result["items"])
        for item in items:
            if "loss" in item and item["loss"] not in data.scores:
                raise load_error(path, "root.stats/saves lacks a pending Wound score")
    catalogue.install(data)
