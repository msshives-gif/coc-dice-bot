"""Installation data. Names double as persistent sheet keys."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from engine.config import checked_input_path, setting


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

    def band_name(self, level):
        return next(b["name"] for b in self.bands if b["passed"] == level.passed
                    and b["min"] <= level.n and (b["max"] is None or level.n <= b["max"]))


_loaded = None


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
}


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


def _access(row, field):
    if _boolean(row.get("restricted"), field+"restricted"):
        _text(row.get("requirement"), field+"requirement")
    else:
        _require(row.get("requirement") == "", field+"requirement", "expected empty text")


def validate(data):
    _require(isinstance(data, dict), "root", "expected an object")
    _known(data, (_FIELDS.keys() - {"specialisations"}) | {"starting_fate", "reminders"}, "root")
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
    return Content(stats, skills, difficulties, defaults[0], tuple(data["bands"]), fate, uses, reminders)


class _Object(list):
    """Keep repeated keys until we know the full path of their object."""


def _unpack(value, path="root"):
    if isinstance(value, _Object):
        result = {}
        for key, child in value:
            field = f"{path}.{key}"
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
    # A catalogue replacement must still identify the inputs on existing sheets.
    for table, column, entries, key in (
        ("im_characteristics", "short_name", data.characteristics, "characteristics.short"),
        ("im_skills", "name", data.skills, "skills.name"),
        ("im_specialisations", "skill", data.skills, "skills.name"),
    ):
        for value, in conn.execute(f"SELECT DISTINCT {column} FROM {table}"):
            if value not in entries:
                raise _load_error(path, f"{key} lacks {value!r} used by {table}.{column}")
    _loaded = data
    return _loaded
