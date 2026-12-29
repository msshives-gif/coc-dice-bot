"""Invented private bindings and a large two-page drawing. No publisher inputs."""
import json
from pathlib import Path

if __package__:
    from .form_fixture import form
else:
    from form_fixture import form


def bindings():
    data = json.loads(Path(__file__).with_name("eote_fixture.json").read_text("utf8"))
    rows = [dict(field=name, kind="text", key=key) for name, key in dict(
        Alias="name", Family="species", Job="career", Paths="specialisations",
        Capacity="wound_threshold", Cuts="wounds", Ceiling="strain_threshold", Effort="strain",
        Far="ranged", Near="melee", Padding="soak").items()]
    for row in data["characteristics"]:
        rows.append(dict(field=row["label"], kind="text", key="score:" + row["key"]))
    for i, row in enumerate(data["skills"]):
        code = row["key"]
        rows.append(dict(field=f"Trade {i}", kind="text", key="career_skill:" + code))
        rows.extend(dict(field=f"Knot {i}-{j}", kind="check", key=f"rank:{code}:{j}") for j in range(1, 6))
    rows.append(dict(field="Journal", kind="text"))
    rows.extend(dict(field=f"Cloth {i}", kind="text") for i in range(175))
    rows.extend([dict(field="Tied", kind="text_group"), dict(field="Choice", kind="group"),
                 dict(field="Loose", kind="check")])
    return dict(character=rows)


def blank(values=None, *, renamed=False):
    kinds = {row["field"]: row["kind"] for row in bindings()["character"]}
    if renamed:
        kinds["Other"] = kinds.pop("Job")
    # Print Star Sewing above Kite Mending, opposite the catalogue order.
    layout = {}
    for i, y in ((1, 85), (0, 45)):
        layout[f"Trade {i}"] = (20, y, 120, y + 20)
        for rank in range(1, 6):
            layout[f"Knot {i}-{rank}"] = (120 + 25 * rank, y, 140 + 25 * rank, y + 20)
    return form(kinds, values, pages=2, layout=layout)
