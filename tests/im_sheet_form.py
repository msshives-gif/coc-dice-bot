"""Made-up forms for offline use, with unrelated names and independent row positions."""
from imbot.form_map import keys
if __package__:
    from .form_fixture import form
else:
    from form_fixture import form


def bindings(book):
    forms = {}
    for kind in ("character", "party"):
        group = list(keys(kind, book))
        if kind == "character":
            group.extend("ref:" + k for k in list(book.skills)[:3])
        names = {"name": "Pseudonym", "notes": "Margin", "item:1:name": "Valley.2", "item:2:name": "Valley.1",
                 "item:3:name": "West_3", "item:11:name": "Drum-B", "short:6": "Hill.blue", "agent:1": "Hill.red"}
        forms[kind] = rows = []
        for i, key in enumerate(group):
            row = dict(key=key, field=names.get(key, f"Patch {i}"), kind="text")
            if key.startswith("base:"):
                row["score"] = book.skills[key[5:]]["characteristic"]
            if key.startswith(("stat:", "base:", "ref:")):
                row["preset"] = "0"
            if key == "short:6":
                row["preset"] = "Bluebell"
            rows.append(row)
    return forms


def blank(table, values=None):
    given = {table.names[k]: v for k, v in (values or {}).items()}
    return form(table.kinds, table.presets | given, pages=2 if "name" in table.names else 1,
                nested=True, layout={"Valley.2": (10, 65, 260, 83), "Valley.1": (10, 35, 260, 53)})
