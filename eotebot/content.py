"""Check every table and any references already stored before installing a catalogue."""
from dataclasses import dataclass
import re

from engine.rolling.pool import Kind, Rules
from engine.storage import content as checks
from engine.storage.content import InstalledContent, check_saved, read_json, reference, require

from eotebot.dice import ROLES, RULES, SYMBOLS, digest, short_name


@dataclass(frozen=True)
class Content:
    kinds: dict[str, Kind]
    rules: Rules
    labels: dict[str, str]
    roles: dict[str, str]
    characteristics: dict[str, str]
    soak: str
    skills: dict
    difficulties: dict
    digest: str


catalogue = InstalledContent("EOTE_CONTENT_FILE", "eote-content.json", "Missing dice and sheet data")
content = catalogue.get
content_path = catalogue.path

FIELDS = {
    "dice": "key role label sides faces",
    "characteristics": "key label soak",
    "skills": "key label characteristic type",
    "difficulties": "key label count impossible",
}


def rows(data, member, size):
    path = "root." + member
    entries = checks.entries(data[member], path)
    names = set()
    fields = FIELDS[member].split()
    for i, row in enumerate(entries):
        where = f"{path}[{i}]"
        require(i < size, where, "extra entry")
        checks.fields(row, fields, where, required=fields, indexed=True)
        key = row["key"]
        require(isinstance(key, str) and re.fullmatch("[a-z][a-z0-9_]{0,29}", key),
                where + ".key", "expected a short lowercase identifier")
        label = checks.text(row["label"], where + ".label", 32, forbidden="@*`|<>")
        checks.unique(names, key, where + ".key", "duplicate key or label")
        if label.casefold() != key:
            checks.unique(names, label, where + ".label", "duplicate key or label")
        yield where, key, row
    require(len(entries) == size, f"{path}[{len(entries)}]", f"expected {size} entries")


def read_kind(path, key, row, roles):
    role = reference(row["role"], ROLES, path + ".role", "unknown role")
    require(role not in roles, path + ".role", "duplicate role")
    roles[role] = key
    sides = checks.integer(row["sides"], path + ".sides", ROLES[role], ROLES[role])
    entries = checks.entries(row["faces"], path + ".faces")
    require(len(entries) == sides, path + ".faces", "expected one entry per side")
    faces = []
    allowed = ("light", "dark") if role == "force" else SYMBOLS[:-2]
    for i, counts in enumerate(entries):
        where = f"{path}.faces[{i}]"
        checks.fields(counts, allowed, where, indexed=True)
        for symbol, count in counts.items():
            checks.integer(count, where + "." + symbol, 1, 2)
        require(sum(counts.values()) <= 2, where, "too many symbols")
        if role == "force":
            require(len(counts) == 1, where, "expected one resource type")
        faces.append(tuple((k, counts[k]) for k in allowed if k in counts))
    return Kind(key, sides, tuple(faces))


def validate(data):
    checks.fields(data, FIELDS, "root", required=FIELDS, indexed=True)
    roles, kinds, labels = {}, {}, {}
    spellings = {}
    for path, key, row in rows(data, "dice", len(ROLES)):
        kinds[key] = read_kind(path, key, row, roles)
        labels[key] = row["label"]
        require(all(not word.isdecimal() for word in labels[key].split()) and "  " not in labels[key],
                path + ".label", "ambiguous count or spacing")
        short = short_name(labels[key])
        require(len(short) == 3, path + ".label", "expected at least three letters")
        for word in (key, labels[key].casefold(), short):
            require(spellings.setdefault(word, key) == key, path + ".label", "ambiguous die abbreviation")
    rules = Rules(kinds, RULES)
    characteristics = {}
    soak = None
    for path, key, row in rows(data, "characteristics", 6):
        characteristics[key] = row["label"]
        if checks.boolean(row["soak"], path + ".soak"):
            require(soak is None, path + ".soak", "duplicate soak source")
            soak = key
    require(soak, "root.characteristics", "missing soak source")
    skills = {}
    for path, key, row in rows(data, "skills", 33):
        reference(row["characteristic"], characteristics, path + ".characteristic", "unknown characteristic")
        checks.text(row["type"], path + ".type", 20, forbidden="@*`|<>")
        skills[key] = row
    difficulties = {}
    remaining = {(n, False) for n in range(6)} | {(5, True)}
    for path, key, row in rows(data, "difficulties", 7):
        count = checks.integer(row["count"], path + ".count", 0, 5)
        special = checks.boolean(row["impossible"], path + ".impossible")
        require((count, special) in remaining, path, "duplicate or invalid difficulty level")
        remaining.remove((count, special))
        difficulties[key] = row
    return Content(kinds, rules, labels, roles, characteristics, soak, skills, difficulties, digest(data["dice"]))


def read_file(path):
    def known(where, key):
        if where == "root":
            return key in FIELDS
        if ".faces[" in where:
            return key in SYMBOLS
        member = where.split("[", 1)[0].removeprefix("root.")
        return key in FIELDS.get(member, "").split()

    try:
        return read_json(path, validate, known=known)
    except SystemExit as error:
        # The shared loader wraps decoding errors, whose messages include input bytes.
        if isinstance(error.__context__, UnicodeDecodeError):
            raise checks.load_error(path, "expected UTF-8 content") from None
        raise


def load_content(conn, settings, log):
    path = content_path(settings)
    data = read_file(path)
    check_saved(conn, path, "SELECT DISTINCT code FROM eote_scores", data.characteristics,
                "root.characteristics lacks a saved code")
    check_saved(conn, path, "SELECT DISTINCT code FROM eote_skills", data.skills,
                "root.skills lacks a saved code")
    catalogue.install(data)
