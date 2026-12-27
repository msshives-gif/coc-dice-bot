"""Installation data. Names double as persistent sheet keys."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from engine.config import checked_input_path, setting
from engine.table.contracts import sheet_storage

from imbot import attack_content, corruption_content, creation_content, detail_content, effect_content, gear_content, patron_content, standing_data, talent_content


@dataclass(frozen=True)
class Content:
    characteristics: dict
    skills: dict
    difficulties: dict
    default: str
    bands: tuple
    starting_fate: int
    uses: dict
    reminders: tuple
    wound_scores: dict = None      # role -> characteristic short name
    hit_locations: dict = None     # name -> row, in file order
    critical_wounds: dict = None   # id -> row
    conditions: dict = None        # name -> row
    fumbles: tuple = ()
    wound_notes: dict = None
    armoury: dict = None           # the lists of imbot/gear_content.py, by key
    combat: dict = None            # the lists of imbot/attack_content.py, by key
    talents: talent_content.Catalogue | None = None
    characteristic_costs: tuple = ()
    skill_costs: tuple = ()
    xp_rewards: tuple = ()
    talent_cost: int = 0
    training_discount: int = 0
    xp_sources: tuple = ()
    xp_prerequisites: tuple = ()
    creation: dict = None
    patrons: dict = None
    corruption: dict = None
    care: dict = None
    effects: bool = False
    superiority: dict = None
    personal: dict = None

    def band_name(self, level):
        return next(b["name"] for b in self.bands if b["passed"] == level.passed
                    and b["min"] <= level.n and (b["max"] is None or level.n <= b["max"]))

    def location_for(self, units):
        """The hit location a d10 face names (p. 211). A face of 10 reads as 0."""
        return next(name for name, row in self.hit_locations.items() if units % 10 in row["units"])

    def critical_for(self, table, severity):
        """The table row whose range holds the severity; the open last row takes anything higher."""
        return next(row for row in self.critical_wounds.values() if row["table"] == table
                    and row["min"] <= severity and (row["max"] is None or severity <= row["max"]))

    def fumble_for(self, roll):
        """The Fumble table is a d10 (p. 355), and startup checks that the rows cover it."""
        return next(row for row in self.fumbles if row["min"] <= roll <= row["max"])

    @property
    def grades(self):
        """The step labels of conditions with more than one step, in file order, for command choices."""
        return tuple(dict.fromkeys(step["label"] for row in self.conditions.values() if len(row["steps"]) > 1
                                   for step in row["steps"]))


_loaded = None


def find_name(names, typed):
    """The listed name a typed one matches, ignoring case and surrounding spaces."""
    return next((name for name in names if name.casefold() == typed.strip().casefold()), None)


def content() -> Content:
    if _loaded is None:
        raise RuntimeError("Load the IM catalogue before using the game.")
    return _loaded


def _require(valid, field, problem):
    if not valid:
        raise ValueError(f"{field} — {problem}")


def _text(value, field, limit=200):
    _require(isinstance(value, str) and value and value == value.strip()
             and value.isprintable() and len(value) <= limit, field,
             f"expected a single trimmed line (1–{limit} characters)")
    return value


def _integer(value, field, minimum=None):
    _require(type(value) is int and (minimum is None or value >= minimum), field,
             "expected an integer" + (f" >= {minimum}" if minimum is not None else ""))
    return value


def _boolean(value, field):
    _require(type(value) is bool, field, "expected true or false")
    return value


def _list(value, field, cap=None, empty=False):
    _require(isinstance(value, list) and (empty or value), field, "expected a list with entries")
    if cap:
        _require(len(value) <= cap, field, f"at most {cap} choices")
    return value


_FIELDS = {
    "characteristics": {"name", "short"},
    "skills": {"name", "characteristic", "kind", "restricted", "requirement", "specialisations"},
    "specialisations": {"name", "restricted", "requirement", "subject"},
    "difficulties": {"name", "modifier", "default"},
    "bands": {"name", "passed", "min", "max"},
    "uses": {"name", "cost", "reminder"},
    "characteristic_costs": {"min", "max", "cost"},
    "skill_costs": {"advance", "through", "cost"},
    "xp_sources": {"name", "kind", "value", "targets"},
    "xp_prerequisites": {"training", "requires"},
    "xp_rewards": {"name", "min", "max"},
    "hit_locations": {"name", "table", "units"},
    "critical_wounds": {"id", "table", "min", "max", "name", "effects", "conditions", "treatment",
                        "needs_treatment", "deadly", "further", "play", "care"},
    "gives": {"name", "grade", "until"},
    "conditions": {"name", "steps", "until", "removal", "at_maximum"},
    "steps": {"label", "effect", "play"},
    "fumbles": {"min", "max", "name", "effect"},
    **gear_content.FIELDS,
    **attack_content.FIELDS,
}
_PARTS = {"specialisations", "gives", "steps", "removes", "raises", "rows"}  # objects inside a list's rows
WOUND_SCORES = ("strength", "toughness", "willpower", "perception", "agility")
WOUND_NOTES = ("maximum", "dying", "deadly", "treatment")


def _known(row, fields, path):
    for key in row.keys() - fields:
        raise ValueError(f"{path}.{key} — unknown field")


def _named(container, key, prefix="", cap=None, width=40, empty=False):
    path = prefix + key
    names = set()
    for i, row in enumerate(_list(container.get(key), path, cap, empty)):
        field = f"{path}[{i}]"
        _require(isinstance(row, dict), field, "expected an object")
        _known(row, _FIELDS[key], field)
        name = _text(row.get("name"), field+".name", width)
        if key in ("characteristics", "skills", "specialisations"):
            _require(":" not in name, field+".name", "colon is reserved for subject keys")
        _require(name.casefold() not in names, field+".name", f"duplicate {name}")
        names.add(name.casefold())
        yield row, f"{field} ({name})."


def _optional(value, field, limit=300):
    _require(value == "" or isinstance(value, str), field, "expected a single trimmed line, or empty text")
    return value and _text(value, field, limit)


def _object(data, key, names, check):
    value = data.get(key)
    _require(isinstance(value, dict), key, "expected an object")
    for name in value.keys() - set(names):
        raise ValueError(f"{key}.{name} — unknown field")
    return {name: check(value.get(name), f"{key}.{name}") for name in names}


def _ranges(spans, field, open_end):
    """Rows cover 1 upwards exactly once, like the result bands."""
    expected = 1
    for low, high, path in sorted(spans, key=lambda span: span[0]):
        _require(expected is not None and low == expected, path+"min", "gap or overlap")
        expected = None if high is None else high + 1
    _require((expected is None) == open_end, field, "expected an open last row" if open_end
             else "expected a closed last row")
    return expected


def _span(row, field, open_end):
    low = _integer(row.get("min"), field+"min", 1)
    if open_end and row.get("max") is None and "max" in row:
        return low, None, field
    return low, _integer(row.get("max"), field+"max", low), field


def _wounds(data, stats):
    """Wounds, Critical Wounds, conditions and the Fumble table (pp. 211, 214–219, 355–361)."""
    roles = _object(data, "wound_scores", WOUND_SCORES, lambda v, f: (
        _require(v in stats, f, "unknown short name"), v)[1])
    notes = _object(data, "wound_notes", WOUND_NOTES, _text)

    conditions = {}
    for row, field in _named(data, "conditions", cap=25, width=32):
        _require(":" not in row["name"], field+"name", "colon is reserved")
        labels = set()
        for i, step in enumerate(_list(row.get("steps"), field+"steps")):
            path = f"{field}steps[{i}]."
            _require(isinstance(step, dict), path[:-1], "expected an object")
            _known(step, _FIELDS["steps"], path[:-1])
            label = _text(step.get("label"), path+"label", 20)
            _require(label.casefold() not in labels, path+"label", f"duplicate {label}")
            labels.add(label.casefold())
            _text(step.get("effect"), path+"effect", 300)
        _require(len(row["steps"]) <= 3, field+"steps", "at most three steps")
        _text(row.get("until"), field+"until")
        _text(row.get("removal"), field+"removal", 300)
        _optional(row.get("at_maximum"), field+"at_maximum")
        conditions[row["name"]] = row
    grades = {step["label"] for row in conditions.values() if len(row["steps"]) > 1 for step in row["steps"]}
    _require(len(grades) <= 25, "conditions", "at most 25 different step labels")

    criticals, tables = {}, {}
    rows = _list(data.get("critical_wounds"), "critical_wounds")
    for i, row in enumerate(rows):
        field = f"critical_wounds[{i}]"
        _require(isinstance(row, dict), field, "expected an object")
        _known(row, _FIELDS["critical_wounds"], field)
        key = _text(row.get("id"), field+".id", 40)
        _require(key.casefold() not in {k.casefold() for k in criticals}, field+".id", f"duplicate {key}")
        field += f" ({key})."
        table = _text(row.get("table"), field+"table", 32)
        tables.setdefault(table, []).append(_span(row, field, True))
        _text(row.get("name"), field+"name", 60)
        _text(row.get("effects"), field+"effects", 500)
        _text(row.get("treatment"), field+"treatment", 300)
        _boolean(row.get("needs_treatment"), field+"needs_treatment")
        _boolean(row.get("deadly"), field+"deadly")
        _optional(row.get("further"), field+"further")
        for j, gives in enumerate(_list(row.get("conditions"), field+"conditions", empty=True)):
            path = f"{field}conditions[{j}]."
            _require(isinstance(gives, dict), path[:-1], "expected an object")
            _known(gives, _FIELDS["gives"], path[:-1])
            name = gives.get("name")
            _require(name in conditions, path+"name", "not in conditions")
            _require(type(gives.get("grade")) is int and 1 <= gives["grade"] <= len(conditions[name]["steps"]),
                     path+"grade", "expected a step of that condition")
            _optional(gives.get("until"), path+"until", 200)
        criticals[key] = row
    for table, spans in tables.items():
        _ranges(spans, f"critical_wounds ({table})", True)

    locations, faces = {}, []
    for row, field in _named(data, "hit_locations", cap=25, width=32):
        _require(":" not in row["name"], field+"name", "colon is reserved")
        _require(row.get("table") in tables, field+"table", "no critical_wounds rows for this table")
        units = _list(row.get("units"), field+"units")
        _require(all(type(u) is int and 0 <= u <= 9 for u in units), field+"units", "expected digits 0–9")
        faces += units
        locations[row["name"]] = row
    _require(sorted(faces) == list(range(10)), "hit_locations", "every units digit 0–9 exactly once")

    spans = []
    for i, row in enumerate(_list(data.get("fumbles"), "fumbles")):
        field = f"fumbles[{i}]."
        _require(isinstance(row, dict), field[:-1], "expected an object")
        _known(row, _FIELDS["fumbles"], field[:-1])
        spans.append(_span(row, field, False))
        _text(row.get("name"), field+"name", 60)
        _text(row.get("effect"), field+"effect", 500)
    # p. 355: a d10. A shorter table must stop startup rather than change the die.
    _require(_ranges(spans, "fumbles", False) == 11, "fumbles", "expected rows for every roll from 1 to 10")
    fumbles = tuple(sorted(data["fumbles"], key=lambda r: r["min"]))
    return roles, locations, criticals, conditions, fumbles, notes


def _access(row, field):
    if _boolean(row.get("restricted"), field+"restricted"):
        _text(row.get("requirement"), field+"requirement")
    else:
        _require(row.get("requirement") == "", field+"requirement", "expected empty text")


def _training_rules(data, skills, steps):
    """Check the named price sources and the supporting training the sheet can verify."""
    def target(value, path, *, custom=False):
        skill, _, spec = _text(value, path, 65).partition(":")
        _require(skill in skills, path, "unknown skill")
        if value != skill:
            _require(spec and ":" not in spec and len(spec) <= 32, path, "expected skill:specialisation")
            if not custom:
                _require(any(s["name"] == spec for s in skills[skill]["specialisations"]), path,
                         "unknown specialisation")
        return skill, spec

    sources = []
    for row, path in _named(data, "xp_sources", width=60, cap=10):
        kind = row.get("kind")
        _require(kind in ("facility", "first", "multiply"), path+"kind", "unknown price rule")
        if kind == "facility":
            _require("value" not in row, path+"value", "use training_discount")
        else:
            value = _integer(row.get("value"), path+"value", 1)
            _require(value < steps[0] if kind == "first" else value > 1 and value*max(steps) <= 999999999,
                     path+"value", "invalid price or multiplier")
        targets = [target(v, path+"targets", custom=kind == "facility")
                   for v in _list(row.get("targets"), path+"targets")]
        _require(all(bool(s) == (kind != "multiply") for _, s in targets), path+"targets",
                 "expected skills for multipliers, specialisations for reductions")
        sources.append((row["name"], kind, row.get("value"), tuple(targets)))
    needs = []
    for i, row in enumerate(_list(data.get("xp_prerequisites"), "xp_prerequisites")):
        path = f"xp_prerequisites[{i}]"
        _require(isinstance(row, dict), path, "expected an object")
        _known(row, _FIELDS["xp_prerequisites"], path)
        item = target(row.get("training"), path+".training")
        required = target(row.get("requires"), path+".requires")
        _require(item[1] and item != required, path, "expected dependent specialisation")
        needs.append((item, required))
    return tuple(sources), tuple(needs)


def _experience(data, skills):
    """Prices, one training reduction and suggested awards (pp. 29–36, 85, 90, 312)."""
    def points(value, field):
        n = _integer(value, field, 1)
        _require(n <= 999999999, field, "too large for an XP amount")
        return n

    def prices(key):
        for i, row in enumerate(_list(data.get(key), key)):
            path = f"{key}[{i}]"
            _require(isinstance(row, dict), path, "expected an object")
            _known(row, _FIELDS[key], path)
            yield row, path+".", points(row.get("cost"), path+".cost")

    bands = []
    for row, path, cost in prices("characteristic_costs"):
        low, high, _ = _span(row, path, False)
        _require(not bands or low == bands[-1][1]+1, path+"min", "gap or overlap")
        bands.append((low, high, cost))
    _require(bands[0][0] <= 20 and bands[-1][1] >= 60, "characteristic_costs", "missing human scores")
    steps = []
    for row, path, cost in prices("skill_costs"):
        _require(_integer(row.get("advance"), path+"advance") == len(steps)+1, path+"advance",
                 "expected consecutive steps from 1")
        end = _integer(row.get("through", row["advance"]), path+"through", row["advance"])
        _require(end <= 4, path+"through", "advance beyond limit")
        steps.extend([cost] * (end-len(steps)))
    _require(len(steps) == 4, "skill_costs", "expected a price for each of four advances")
    discount = points(data.get("training_discount"), "training_discount")
    _require(discount < min(steps), "training_discount", "must leave a positive price")
    rewards = []
    for row, path in _named(data, "xp_rewards", cap=6):
        low = points(row.get("min"), path+"min")
        high = points(row.get("max"), path+"max")
        _require(high >= low, path+"max", "below min")
        rewards.append((row["name"], low, high))
    return (tuple(bands), tuple(steps), tuple(rewards), points(data.get("talent_cost"), "talent_cost"),
            discount, *_training_rules(data, skills, steps))


def validate(data):
    _require(isinstance(data, dict), "root", "expected an object")
    _known(data, (_FIELDS.keys() - _PARTS) | set(gear_content.KEYS) | set(attack_content.KEYS)
           | set(talent_content.KEYS) | set(creation_content.KEYS) | set(detail_content.KEYS)
           | {"corruption", "superiority", "personal", "care", "patrons", "starting_fate", "reminders", "wound_scores",
              "wound_notes", "talent_cost", "training_discount"}, "root")
    stats, skills, difficulties, uses = {}, {}, {}, {}
    aliases = set()
    for row, field in _named(data, "characteristics"):
        short = _text(row.get("short"), field+"short", 12)
        _require(":" not in short, field+"short", "colon is reserved for subject keys")
        for key in ("name", "short"):
            alias = row[key].casefold()
            _require(alias not in aliases, field+key, "duplicate characteristic or abbreviation")
            aliases.add(alias)
        stats[short] = row["name"]
    _require(len(stats) == 9, "characteristics", "expected nine scores")
    for row, field in _named(data, "skills", width=32):
        _require(row["name"].casefold() not in aliases, field+"name", "already a characteristic or abbreviation")
        _require(row.get("characteristic") in tuple(stats), field+"characteristic", "unknown short name")
        _require(row.get("kind") in ("ordinary", "attack", "manifesting"), field+"kind", "unknown test kind")
        _access(row, field)
        for spec, path in _named(row, "specialisations", field, width=32, empty=True):
            _access(spec, path)
            _boolean(spec.get("subject"), path+"subject")
        skills[row["name"]] = row

    # Only these unfiltered lists are offered as command choices.
    defaults = []
    for row, field in _named(data, "difficulties", cap=25):
        difficulties[row["name"]] = _integer(row.get("modifier"), field+"modifier")
        _require(abs(row["modifier"]) <= 1000, field+"modifier", "expected -1000 to 1000")
        if _boolean(row.get("default"), field+"default"):
            defaults.append(row["name"])
    _require(len(defaults) == 1, "difficulties.default", "mark exactly one default")
    for row, field in _named(data, "uses", cap=25):
        _require(row.get("cost") in ("spend", "burn"), field+"cost", "expected spend or burn")
        _text(row.get("reminder"), field+"reminder")
        uses[row["name"]] = row

    # Two contiguous magnitude scales distinguish the two zeroes (p. 187).
    groups = {True: [], False: []}
    for row, field in _named(data, "bands"):
        passed = _boolean(row.get("passed"), field+"passed")
        low = _integer(row.get("min"), field+"min", 0)
        if "max" not in row or row["max"] is not None:
            _integer(row.get("max"), field+"max", low)
        groups[passed].append((low, field, row["max"]))
    for passed, ranges in groups.items():
        expected = 0
        for low, field, high in sorted(ranges):
            _require(low == expected, field+"min", "gap or overlap")
            expected = None if high is None else high+1
        _require(expected is None, (field+"max" if ranges else "bands.passed"),
                 f"missing open end for passed={passed}")

    fate = _integer(data.get("starting_fate"), "starting_fate", 0)
    _require(fate < 2**63, "starting_fate", "too large for storage")
    reminders = tuple(_text(v, f"reminders[{i}]") for i, v in enumerate(_list(data.get("reminders"), "reminders")))
    _require(sum(len(line)+3 for line in reminders) <= 2200, "reminders", "too long for the help page")
    battle = data.get("superiority")
    if "superiority" in data:
        _require(isinstance(battle, dict), "superiority", "expected an object")
        _known(battle, {"preparation", "gain", "loss"}, "superiority")
        for field in ("preparation", "gain", "loss"):
            size = _integer(battle.get(field), "superiority." + field, 1)
            _require(size <= 999999999, "superiority." + field, "too large for input")
    wounds = _wounds(data, stats)
    armoury = gear_content.validate(data, CHECK, stats, skills, wounds[3], wounds[1])
    combat = attack_content.validate(data, CHECK, armoury, skills, wounds[3], wounds[1])
    armoury["adding"] = (combat["attack_traits"]["pierces"],)  # W36: ammunition's piercing adds to the weapon's
    talents = talent_content.validate(data, CHECK, stats, skills, armoury)
    return Content(stats, skills, difficulties, defaults[0], tuple(data["bands"]), fate, uses, reminders,
                   *wounds, armoury, combat, talents, *_experience(data, skills),
                   creation_content.validate(data, CHECK, stats, skills, talents) |
                   detail_content.validate(data, CHECK, armoury), patron_content.validate(data, CHECK),
                   corruption_content.validate(data, CHECK, skills, talents, uses),
                   data.get("care"), effect_content.validate(data, stats, skills, difficulties, wounds[3], wounds[2], CHECK),
                   battle, standing_data.validate(data, CHECK))


CHECK = gear_content.Checker(_require, _text, _optional, _integer, _boolean, _list, _known, _named)


class _Object(list):
    """Keep repeated keys until we know the full path of their object."""


def _unpack(value, path="root"):
    if isinstance(value, _Object):
        result = {}
        for index, (key, child) in enumerate(value):
            field = f"{path}[{index}]" if path == "root.patrons" or path.startswith("root.patrons[") else f"{path}.{key}"
            _require(key not in result, field, "duplicate JSON field")
            result[key] = _unpack(child, field)
        return result
    if isinstance(value, list):
        return [_unpack(child, f"{path}[{i}]") for i, child in enumerate(value)]
    return value


def _load_error(path, problem):
    message = f"Cannot load {path} — {problem}"
    return SystemExit("".join(c if c.isprintable() else repr(c)[1:-1] for c in message))


def read_file(path: Path) -> Content:
    try:
        return validate(_unpack(json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_Object)))
    except (OSError, ValueError, RecursionError) as exc:
        raise _load_error(path, exc) from None


def content_path(settings):
    name = setting("IM_CONTENT_FILE").strip() or "im-content.json"
    return checked_input_path(settings.DATA_DIR / name, "IM_CONTENT_FILE")


def load_content(conn, settings, log):
    global _loaded
    path = content_path(settings)
    data = read_file(path)
    # Check the schema before checking saved catalogue references.
    required = {item.table for item in sheet_storage()}
    missing = required - {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if missing:
        raise SystemExit("Missing IM tables: " + ", ".join(sorted(missing)))
    if "guided_revision" not in {col[1] for col in conn.execute("PRAGMA table_info(im_creation)")}:
        raise SystemExit("Incompatible draft schema. Restore the backup from before the preview of migration 105.")
    # A catalogue replacement must still identify the inputs on existing sheets.
    for table, column, entries, key in (
        ("im_characteristics", "short_name", data.characteristics, "characteristics.short"),
        ("im_skills", "name", data.skills, "skills.name"),
        ("im_specialisations", "skill", data.skills, "skills.name"),
        ("im_critical_wounds", "entry", data.critical_wounds, "critical_wounds.id"),
        ("im_critical_wounds", "location", data.hit_locations, "hit_locations.name"),
        ("im_conditions", "name", data.conditions, "conditions.name"),
    ):
        for value, in conn.execute(f"SELECT DISTINCT {column} FROM {table}"):
            if value not in entries:
                raise _load_error(path, f"{key} lacks {value!r} used by {table}.{column}")
    for name, grade in conn.execute("SELECT name, max(grade) FROM im_conditions GROUP BY name"):
        if grade > len(data.conditions[name]["steps"]):
            raise _load_error(path, f"conditions ({name}).steps has fewer steps than im_conditions.grade {grade}")
    problem = (gear_content.stored_problem(conn, data) or attack_content.stored_problem(conn, data)
               or patron_content.stored_problem(conn, data))
    if problem:
        raise _load_error(path, problem)
    for number, key, taking, option, subject in conn.execute(
            "SELECT talent_id,entry,taking,option,subject FROM im_talents"):
        item = data.talents.entries.get(key)
        saved = f"im_talents #{number} ({key}, taking {taking})"
        if not item:
            raise _load_error(path, f"talents lacks saved id {key!r} for {saved}")
        if item["maximum"] and taking > item["maximum"]:
            raise _load_error(path, f"talents lacks saved step for {saved}")
        if not data.talents.valid_choice(key, taking, option, subject):
            raise _load_error(path, f"talent_options incompatible with {saved}, option {option!r}")
    from imbot import card_profiles  # profiles use the loaded catalogue during play
    card_profiles.backfill(conn, data.armoury)
    standing_data.backfill(conn, data)
    _loaded = data
    return _loaded
