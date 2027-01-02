"""Check every table and any references already stored before installing a catalogue."""
from dataclasses import dataclass, replace
import logging
import re

from engine.rolling.pool import Kind, Rules
from engine.forms import mapped
from engine.storage import content as checks
from engine.storage.content import InstalledContent, check_saved, read_json, reference, require

from eotebot import combat_data, creation_data, form_map, progress_data, tree_data
from eotebot.dice import ROLES, RULES, SYMBOLS, digest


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
    social: dict
    fear: dict
    digest: str
    sheet_forms: dict | None = None
    form_source: str = ""
    invalid_forms: tuple = ()
    combat: combat_data.Combat | None = None
    recovery: dict | None = None
    advancement: dict | None = None
    gear: dict | None = None
    spending: dict | None = None
    trees: dict | None = None
    creation: dict | None = None
    strain: str = ""


catalogue = InstalledContent("EOTE_CONTENT_FILE", "eote-content.json", "Missing dice and sheet data")
content = catalogue.get
content_path = catalogue.path

FIELDS = {
    "dice": "key role label sides faces",
    "characteristics": "key label soak strain",
    "skills": "key label characteristic type",
    "difficulties": "key label count impossible",
    "social": "skill opposing",
    "fear": "skill prepared levels upgrades effects",
}
FEAR_ROWS = {"levels": "key label difficulty", "upgrades": "key label count"}
EFFECTS = {"success": "resist", "failure": "setback", "advantage": "boost share_at",
           "threat": "strain_per_failure stagger_at", "triumph": "clear immune", "despair": "difficulty"}


def rows(data, member, size, *, nested=False):
    path = ("root.fear." if nested else "root.") + member
    entries = checks.entries(data[member], path)
    names = set()
    fields = (FEAR_ROWS if nested else FIELDS)[member].split()
    for i, row in enumerate(entries):
        where = f"{path}[{i}]"
        require(i < size, where, "extra entry")
        checks.fields(row, fields, where, required=[k for k in fields if k != "strain"], indexed=True)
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


def social_pairs(entries, skills):
    pairs = {}
    fields = FIELDS["social"].split()
    for i, row in enumerate(checks.entries(entries, "root.social", cap=5)):
        path = f"root.social[{i}]"
        checks.fields(row, fields, path, required=fields, indexed=True)
        skill = reference(row["skill"], skills, path + ".skill", "unknown skill")
        require(skill not in pairs, path, "repeated acting skill")
        choices = checks.entries(row["opposing"], path + ".opposing", cap=2)
        for j, key in enumerate(choices):
            reference(key, skills, f"{path}.opposing[{j}]", "unknown skill")
        require(len(set(choices)) == len(choices), path, "repeated opposing skill")
        pairs[skill] = tuple(choices)
    require(len(pairs) == 5 and sum(map(len, pairs.values())) == 6, "root.social",
            "expected five acting skills with one alternative")
    return pairs


def fear_levels(fear, skills, difficulties):
    path = "root.fear"
    fields = FIELDS["fear"].split()
    checks.fields(fear, fields, path, required=fields, indexed=True)
    for key in ("skill", "prepared"):
        reference(fear[key], skills, path + "." + key, "unknown skill")
    require(fear["skill"] != fear["prepared"], path, "expected distinct skills")
    effects = fear["effects"]
    checks.fields(effects, EFFECTS, path + ".effects", required=EFFECTS, indexed=True)
    for symbol, keys in EFFECTS.items():
        where = path + ".effects." + symbol
        row = effects[symbol]
        checks.fields(row, keys.split(), where, required=keys.split(), indexed=True)
        for key, value in row.items():
            if symbol in ("success", "triumph"):
                require(checks.boolean(value, where + "." + key), where, "missing effect")
            else:
                checks.integer(value, where + "." + key, 1, 20)
    upgrades = {None: ("", 0)}
    seen = set()
    for where, key, row in rows(fear, "upgrades", 3, nested=True):
        n = checks.integer(row["count"], where + ".count", 1, 3)
        require(n not in seen, where, "repeated upgrade count")
        seen.add(n)
        upgrades[key] = row["label"], n
    bases, levels = set(), {}
    for where, key, row in rows(fear, "levels", 5, nested=True):
        base = reference(row["difficulty"], difficulties, where + ".difficulty", "unknown difficulty")
        level = difficulties[base]
        require(not level["impossible"] and level["count"] and base not in bases, where, "invalid fear difficulty")
        bases.add(base)
        for modifier, (label, n) in upgrades.items():
            code = f"fear:{key}" + (f":{modifier}" if modifier else "")
            levels[code] = dict(level, key=code, fear=row["label"], upgrade=label, upgrades=n)
    return levels


SKILLS = ("ready", "unsure", "compose", "focus", "care", "repair", "rest")
LEVELS = ("initiative", "recover", "light", "heavy", "over")
AMOUNTS = ("cost", "maximum", "self", "droid", "unequipped", "first", "fall", "uses", "patch", "limit", "night")
RECOVERY = (*SKILLS, *LEVELS, *AMOUNTS, "injury")


def recovery_table(row, skills, levels):
    path = "root.recovery"
    checks.fields(row, RECOVERY, path, required=RECOVERY, indexed=True)
    for field in SKILLS:
        reference(row[field], skills, path + "." + field, "unknown skill")
    for group in (SKILLS[:2], SKILLS[2:4], SKILLS[4:]):
        require(len({row[k] for k in group}) == len(group), path, "expected distinct skills within each task")
    for field in LEVELS:
        level = levels[reference(row[field], levels, path + "." + field, "unknown difficulty")]
        require(not level["impossible"] and "fear" not in level, path, "expected ordinary difficulty")
    require(row["injury"] == "severity", path + ".injury", "expected severity")
    for field in AMOUNTS:
        checks.integer(row[field], path + "." + field, 1, 20)
    require(row["uses"] == (row["first"] - 1) // row["fall"] + 1, path, "inconsistent daily count")
    require(row["maximum"] >= 2, path, "missing second manoeuvre")
    weights = [levels[row[key]]["count"] for key in LEVELS[2:]]
    require(weights[0] < weights[1] < weights[2], path, "expected increasing difficulty")
    return dict(row, digest=digest([row, skills, levels]))


def validate(data, *, source="", log=None):
    checks.fields(data, (*FIELDS, "sheet_forms", "combat", "recovery", "trees", "creation", *progress_data.MEMBERS),
                  "root", required=FIELDS, indexed=True)
    roles, kinds, labels = {}, {}, {}
    spellings = {}
    for path, key, row in rows(data, "dice", len(ROLES)):
        kinds[key] = read_kind(path, key, row, roles)
        labels[key] = row["label"]
        require(all(not word.isdecimal() for word in labels[key].split()) and "  " not in labels[key],
                path + ".label", "ambiguous count or spacing")
        combat_data.spelling(spellings, path, key, labels[key], problem="ambiguous die abbreviation")
    rules = Rules(kinds, RULES)
    characteristics = {}
    soak = None
    strain = None
    for path, key, row in rows(data, "characteristics", 6):
        characteristics[key] = row["label"]
        if checks.boolean(row["soak"], path + ".soak"):
            require(soak is None, path + ".soak", "duplicate soak source")
            soak = key
        if checks.boolean(row.get("strain", False), path + ".strain"):
            require(strain is None, path + ".strain", "duplicate strain source")
            strain = key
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
    pairs = social_pairs(data["social"], skills)
    difficulties.update(fear_levels(data["fear"], skills, difficulties))
    book = Content(kinds, rules, labels, roles, characteristics, soak, skills, difficulties,
                   pairs, data["fear"], digest(data["dice"]), form_source=source)
    if "combat" in data:
        book = replace(book, combat=combat_data.validate(data["combat"], skills, difficulties, characteristics, soak))
    if "recovery" in data:
        book = replace(book, recovery=recovery_table(data["recovery"], skills, difficulties))
    if "creation" in data:
        creation_data.dependencies(data)
    if "advancement" in data:
        book = replace(book, advancement=progress_data.advancement(data["advancement"]))
    if "trees" in data:
        book = replace(book, trees=tree_data.validate(data["trees"], book))
    if "creation" in data:
        # Older files identify the p. 94 source by its canonical key or label.
        if not strain:
            strain = next((k for k, label in characteristics.items()
                           if k == "willpower" or label.casefold() == "willpower"), None)
        require(strain, "root.characteristics", "missing strain source for creation")
        book = replace(book, strain=strain, creation=creation_data.validate(data["creation"], book))
    if "gear" in data:
        book = replace(book, gear=progress_data.gear(data["gear"], characteristics))
    if "spending" in data:
        book = replace(book, spending=progress_data.spending(data["spending"]))
    if "sheet_forms" not in data:
        return book
    tables, invalid = mapped.load_maps(
        data["sheet_forms"], ("character",), lambda kind, rows: form_map.validate({kind: rows}, book)[kind],
        source, log, fields=checks.fields)
    return replace(book, sheet_forms=tables, invalid_forms=invalid)


def read_file(path, *, log=None):
    def known(where, key):
        if where == "root":
            return key in FIELDS or key in ("sheet_forms", "combat", "recovery", "trees", "creation", *progress_data.MEMBERS)
        if where.startswith("root.creation"):
            return creation_data.known(where, key)
        if where.startswith("root.trees"):
            return tree_data.known(where, key)
        if where.split(".")[1].split("[")[0] in progress_data.MEMBERS:
            return progress_data.known(where, key)
        if where == "root.recovery":
            return key in RECOVERY
        if where.startswith("root.combat"):
            return combat_data.known(where, key)
        if where == "root.sheet_forms":
            return key == "character"
        if where.startswith("root.sheet_forms."):
            return key in ("key", "field", "kind")
        if ".faces[" in where:
            return key in SYMBOLS
        if where == "root.fear.effects":
            return key in EFFECTS
        if where.startswith("root.fear.effects."):
            return key in EFFECTS.get(where.split(".")[3].split("[")[0], "").split()
        if where.startswith("root.fear."):
            return key in FEAR_ROWS.get(where.split(".")[2].split("[")[0], "").split()
        member = where.split("[", 1)[0].removeprefix("root.")
        return key in FIELDS.get(member, "").split()

    try:
        return read_json(path, lambda data: validate(data, source=str(path), log=log), known=known,
                         hidden=("root.creation.species[].scores", "root.combat.weapons[].qualities",
                                 "root.combat.weapons[].unarmed"),
                         optional=("root.sheet_forms",) if log is not None else ())
    except SystemExit as error:
        # The shared loader wraps decoding errors, whose messages include input bytes.
        if isinstance(error.__context__, UnicodeDecodeError):
            raise checks.load_error(path, "expected UTF-8 content") from None
        raise


def load_content(conn, settings, log):
    path = content_path(settings)
    data = read_file(path, log=logging.getLogger(__name__))
    check_saved(conn, path, "SELECT DISTINCT code FROM eote_scores", data.characteristics,
                "root.characteristics lacks a saved code")
    check_saved(conn, path, "SELECT DISTINCT code FROM eote_skills", data.skills,
                "root.skills lacks a saved code")
    combat_data.saved(conn, path, data)
    check_saved(conn, path, "SELECT DISTINCT code FROM eote_gear WHERE code IS NOT NULL",
                (data.gear or {}).get("items", {}), "root.gear.items lacks a saved code")
    check_saved(conn, path, "SELECT DISTINCT spec FROM eote_talents WHERE spec IS NOT NULL",
                (data.trees or {}).get("specialisations", {}), "root.trees.specialisations lacks a saved key")
    check_saved(conn, path, "SELECT DISTINCT code FROM eote_talents WHERE code IS NOT NULL",
                (data.trees or {}).get("talents", {}), "root.trees.talents lacks a saved key")
    catalogue.install(data)
