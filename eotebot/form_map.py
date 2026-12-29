"""A private binding per field. A skill uses one career entry and five ordered boxes."""
from dataclasses import dataclass

from engine.storage.content import entries, fields, reference, require, text


@dataclass(frozen=True)
class Map:
    kinds: dict
    names: dict


OMITTED = ("omit_text", "omit_check", "text_group", "group")
COLUMNS = ("name", "species", "career", "specialisations", "wound_threshold",
           "wounds", "strain_threshold", "strain", "ranged", "melee", "soak")


def validate(raw, book):
    fields(raw, ("character",), "root.sheet_forms", indexed=True)
    if "character" not in raw:
        return {}
    expected = dict.fromkeys(COLUMNS, "text")
    for code in book.characteristics:
        expected["score:" + code] = "text"
    for code in book.skills:
        expected["career_skill:" + code] = "text"
        for rank in range(1, 6):
            expected[f"rank:{code}:{rank}"] = "check"
    kinds, names = {}, {}
    path = "root.sheet_forms.character"
    for i, row in enumerate(entries(raw["character"], path, 512)):
        at = f"{path}[{i}]"
        fields(row, ("field", "kind", "key"), at, required=("field", "kind"), indexed=True)
        name = text(row["field"], at + ".field")
        require(name not in kinds, at, "duplicate field")
        kind = kinds[name] = reference(row["kind"], ("text", "check", *OMITTED), at, "unknown kind")
        if "key" in row:
            key = reference(row["key"], expected, at + ".key", "unknown record key or code")
            require(key not in names, at, "duplicate binding")
            require(kind == expected[key], at, "incompatible field kind")
            names[key] = name
    require(names.keys() == expected.keys(), path, "missing value, skill or rank binding")
    return {"character": Map(kinds, names)}
