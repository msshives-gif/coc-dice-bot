"""Private, indexed text bindings. Catalogue names are record keys, never PDF identifiers."""
from dataclasses import dataclass

from engine.storage.content import entries, fields, require, text

KINDS = ("character", "party")
STORY = ("origin", "faction", "role", "age", "eyes", "hair", "height", "features", "goals", "connections", "divination")
MANUAL = ("weight", "combat_notes", "warp_now", "warp_limit")
ROWS = {
    "special": (10, "name skill advances total"),
    "standing": (8, "faction rating contacts"),
    "talent": (11, "name effect"),
    "critical": (5, "location effect"),
    "weapon": (5, "name skill test damage range magazine load traits"),
    "armour": (5, "name areas protection load traits"),
    "item": (26, "name"),
    "power": (10, "name cost difficulty range target duration effect"),
}


def row_keys(group, number):
    return [f"{group}:{number}:{part}" for part in ROWS[group][1].split()]


def keys(kind, book):
    if kind == "party":
        yield from ("patron", "pool", "assets", "frequency", "lost", "notes:1", "notes:2")
        for group in ("agent", "short", "long", "ally", "enemy"):
            for i in range(1, 7):
                yield f"{group}:{i}"
        return
    yield from ("name", "dominant_hand", "notes", "patron", "fate_now", "fate_total", "wounds", "maximum",
                "initiative", "xp_free", "xp_spent", "corruption", "afflictions", "load", "limit", *STORY, *MANUAL)
    for code in book.characteristics:
        yield from (f"start:{code}", f"paid:{code}", f"stat:{code}")
    for skill in book.skills:
        yield from (f"base:{skill}", f"steps:{skill}", f"skill:{skill}")
    for area in book.hit_locations:
        yield f"area:{area}"
    for group, (capacity, _) in ROWS.items():
        for i in range(1, capacity + 1):
            yield from row_keys(group, i)


@dataclass(frozen=True)
class Map:
    names: dict
    presets: dict

    @property
    def kinds(self):
        return dict.fromkeys(self.names.values(), "text")

    @property
    def options(self):
        return dict(presets=tuple(self.presets.items()))

    def fill(self, values):
        return {field: "" if values.get(key) is None else str(values[key]) for key, field in self.names.items()}


def table(kind, rows, book):
    path = "root.sheet_forms." + kind
    names, presets, used = {}, {}, set()
    expected = set(keys(kind, book))
    choices = {"ref:" + skill for skill in book.skills} if kind == "character" else set()
    canonical = {k.casefold(): k for k in expected | choices}
    for index, row in enumerate(entries(rows, path)):
        here = f"{path}[{index}]"
        fields(row, ("field", "key", "kind", "preset", "score"), here,
               required=("field", "key", "kind"), indexed=True)
        name = text(row["field"], here + ".field")
        key = canonical.get(text(row["key"], here + ".key").casefold())
        require(key is not None, here, "unknown record key")
        if key.startswith("base:"):
            score = book.skills[key[5:]]["characteristic"]
            require(text(row.get("score"), here + ".score").casefold() == score.casefold(),
                    here, "calculation uses a different characteristic")
        else:
            require("score" not in row, here, "unexpected calculation")
        require(row["kind"] == "text", here, "expected a text box")
        require(name not in used and key not in names, here, "repeated binding")
        names[key] = name
        used.add(name)
        if "preset" in row:
            sample = row["preset"]
            require(isinstance(sample, str) and 0 < len(sample) <= 2048 and sample.isprintable(),
                    here, "expected printable preset text")
            presets[name] = sample
    require(expected <= names.keys() and len(choices & names.keys()) == (3 if choices else 0),
            path, "incomplete bindings for this catalogue")
    return Map(names, presets)


def load(raw, book, source, log):
    path = "root.sheet_forms"
    try:
        fields(raw, KINDS, path, indexed=True)
    except ValueError:
        if log is None:
            raise
        log.warning("Invalid sheet_forms in %s", source)
        if not isinstance(raw, dict):
            return {}, KINDS
    tables, invalid = {}, []
    for kind in KINDS:
        if kind in raw:
            try:
                tables[kind] = table(kind, raw[kind], book)
            except ValueError as exc:
                if log is None:
                    raise
                log.warning("Cannot use sheet_forms.%s in %s (%s)", kind, source, exc)
                invalid.append(kind)
    return tables, tuple(invalid)
