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


def printed():
    """An invented edition with samples, repeated class buttons and a results track."""
    data = json.loads(FIXTURE.read_text("utf8"))
    c, s = (data["sheet_forms"][k] for k in ("character", "ship"))
    choices = [dict(state=f"/Pick{i}", value=v) for i, v in enumerate(
        ("Rain Caller", "Wind Dancer", "Lantern Tender", "Pond Singer"))]
    c[1].update(kind="radio", choices=choices, preset="/Pick0")
    for field, key in (("Cue", "class_response"), ("Set", "class_skills")):
        c.append(dict(field=field, kind="radio", choices=choices, keys=[key]))
    for field, key in (("Topic", "study"), ("Term", "duration")):
        c.append(dict(field=field, kind="text", keys=[key]))
    s[1]["keys"].remove("thrusters")
    s[2].update(kind="radio", choices=[dict(state="/Pick0", value="1"), dict(state="/Pick1", value="0")],
                preset="/Pick1")
    for field, key in (("Drive", "thrusters"), ("Seats", "crew_count"), ("Aim", "battle_total")):
        s.append(dict(field=field, kind="text", keys=[key], preset="77"))
    for i in range(1, 10):
        s.append(dict(field=f"Flag{i}", kind="check", keys=[f"damage:{i}"]))
    s[-1]["preset"] = True
    return data
