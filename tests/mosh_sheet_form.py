"""Invented field names and data only. No installation files needed."""
import json
from pathlib import Path

if __package__:
    from .form_fixture import form
else:
    from form_fixture import form

FIXTURE = Path(__file__).with_name("mosh_fixture.json")


def blank(kind, values=None, *, renamed=False):
    rows = json.loads(FIXTURE.read_text("utf8"))["sheet_forms"][kind]
    kinds = {row["field"]: row["kind"] for row in rows}
    if renamed:
        kinds["Different"] = kinds.pop(next(iter(kinds)))
    return form(kinds, values)


def vessel(**changes):
    return blank("ship", dict({"Vessel": "Maple", "Design": "Make = Gale\nModel = Paper\nThrusters = 43",
                               "Hull": "4", "Max_Hull": "5", "Battle": "31", "Systems": "28",
                               "Fuel": "3", "Max_Fuel": "9", "Beacon": True, "Cargo": "Tea",
                               "Company": "Elm", "Hardpoints": "1", "Gear": 'Weapons = [["Spoon",2]]'},
                              **changes))
