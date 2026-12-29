"""Validate installation data and exercise the live contracts in a separate process."""
import json
from pathlib import Path
import sys
import tempfile

import pytest

from imbot.content import read_file
from tests import early
from imbot.rules import Level


FIXTURE = Path(__file__).with_name("im_fixture.json")
# A busy machine can take over 30s for one full play script. Bound hangs
# separately from the suite's unchanged 150s performance budget.
PLAY_TIMEOUT = 60


def test_content():
    data = read_file(FIXTURE)
    original = FIXTURE.read_text(encoding="utf8")
    assert data.default == "Cloudy"
    assert data.band_name(Level(0, True)) == "Dew"
    assert data.band_name(Level(0, False)) == "Soot"
    assert data.band_name(Level(-4, False)) == "Sand"
    assert data.band_name(Level(8, True)) == "Silver"
    assert data.band_name(Level(25, True)) == "Gold"
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "missing.json"
        with pytest.raises(SystemExit, match="missing.json"):
            read_file(path)
        path.write_text("{", encoding="utf8")
        with pytest.raises(SystemExit, match="line 1"):
            read_file(path)
        path.write_text(json.dumps({"first\nsecond\t": True}), encoding="utf8")
        with pytest.raises(SystemExit) as stop:
            read_file(path)
        assert len(str(stop.value).splitlines()) == 1 and r"first\nsecond\t" in str(stop.value)
        for key, value, reason in (
            ("characteristics", [], "characteristics"),
            ("characteristics.1.short", "sp", "short"),
            ("characteristics.1.short", "S:p", "colon"),
            ("characteristics.1.name", "Arc:Tip", "colon"),
            ("skills.1.name", "WHISTLING", "name"),
            ("skills.1.name", "sPaRk", "name"),
            ("skills.1.name", "SP", "name"),
            ("skills.0.specialisations.0.ignored", True, "ignored"),
            ("typo", 1, "typo"),
            ("difficulties.0.modifier", 1001, "modifier"),
            ("skills.0.kind", "unknown", "kind"),
            ("skills.0.characteristic", "absent", "characteristic"),
            ("skills.2.requirement", "", "requirement"),
            ("skills.1.restricted", 1, "restricted"),
            ("skills.1.specialisations.0.subject", "yes", "subject"),
            ("skills.2.specialisations.0.requirement", "a\nb", "requirement"),
            ("difficulties.1.modifier", True, "modifier"),
            ("difficulties.1.modifier", 2.5, "modifier"),
            ("difficulties.0.default", True, "default"),
            ("difficulties.1.default", False, "default"),
            ("difficulties", [{}]*26, "25"),
            ("bands.0.max", 18, "max"),
            ("bands.0.min", 10, "min"),
            ("bands.0.min", 8, "min"),
            ("bands.0.passed", 0, "passed"),
            ("bands.0.name", "ash", "name"),
            ("uses", [{}]*26, "25"),
            ("uses.0.cost", "unlimited", "cost"),
            ("uses.0.reminder", "", "reminder"),
            ("reminders.0", None, "reminders"),
            ("reminders", ["Note " * 20 + "end"]*23, "help page"),
            ("starting_fate", -1, "starting_fate"),
            ("hit_locations.1.units", [1, 2, 4], "every units digit"),
            ("critical_wounds.1.min", 4, "gap or overlap"),
            ("critical_wounds.3.max", 90, "open last row"),
            ("critical_wounds.1.conditions.0.grade", 3, "step of that condition"),
            ("critical_wounds.6.further", None, "further"),
            ("wound_scores.strength", "Xx", "unknown short name"),
            ("fumbles.2.max", 9, "every roll from 1 to 10"),  # p. 355: never a smaller die
            ("fumbles.1.min", 5, "gap or overlap"),
            ("weapons.0.type", "Steel", "type"),
            ("weapons.1.id", "pinwheel", "duplicate id"),
            ("weapons.0.traits.0", "Fizz (big)", "rating"),
            ("armour.0.areas.0", "Nowhere", "areas"),
            ("item_tables.0.die", 8, "every roll from 1 to 8"),
            ("trait_roles.stacks", "Fizz", "takes none"),
            ("modifications.0.groups.0", "vehicle", "groups"),
            ("weapons.0.reload", "wind", "reload"),
            ("npc_roles.0.allowance", -1, "allowance"),
            ("attack_traits.blunted", "Fizz", "takes none"),
            ("defence.dodge_specialisation", "Tune", "specialisation of that skill"),
            ("talents.0.summary", "{bonus:Missing}", "unknown calculation"),
            ("talents.0.hooks.0.on.0", "Gone", "unknown trigger"),
            ("random_talents.2.max", 99, "every percentile"),
            ("corruption.sl", 0, "corruption.sl"),
            ("corruption.mutations.0.name", "Gras", "talent_mutations[0].positive"),
            ("characteristic_costs.1.min", 33, "gap or overlap"),
            ("skill_costs.2.advance", 2, "consecutive"),
            ("skill_costs.0.through", 7, "limit"),
            ("xp_sources.1.value", 9, "price"),
            ("xp_prerequisites.0.requires", "Absent", "unknown skill"),
            ("training_discount", 9, "positive price"),
            ("xp_rewards.0.max", 4, "below min"),
            ("talent_cost", True, "integer"),
        ):
            raw = json.loads(original)
            *parts, last = key.split(".")
            node = raw
            for part in parts:
                node = node[int(part) if part.isdecimal() else part]
            node[int(last) if last.isdecimal() else last] = value
            path.write_text(json.dumps(raw), encoding="utf8")
            with pytest.raises(SystemExit) as stop:
                read_file(path)
            assert str(path) in str(stop.value) and reason in str(stop.value), key

        # The picker offers a list's types as at most 25 categories (24 for armour, with force fields); a file made
        # before the armoury lists is named as the wrong version.
        for key, many, reason in (("weapon_types", 26, "at most 25"), ("armour_types", 25, "at most 24")):
            raw = json.loads(original)
            raw[key] += [dict(raw[key][0], name=f"Kind {i}") for i in range(many - len(raw[key]))]
            path.write_text(json.dumps(raw), encoding="utf8")
            with pytest.raises(SystemExit, match=reason):
                read_file(path)
        raw = json.loads(original)
        for key in ("availability", "ranges", "traits", "qualities", "weapon_types", "weapons", "ammunition",
                    "modifications", "armour_areas", "armour_types", "armour", "force_fields", "gear", "item_tables",
                    "encumbrance", "trait_roles", "gear_notes"):
            del raw[key]
        path.write_text(json.dumps(raw), encoding="utf8")
        with pytest.raises(SystemExit, match="earlier version of the bot"):
            read_file(path)
        raw = json.loads(original)  # a file made before the attack's lists
        for key in ("cover", "npc_roles", "attack_traits", "defence"):
            del raw[key]
        path.write_text(json.dumps(raw), encoding="utf8")
        with pytest.raises(SystemExit, match="top level — no cover, npc_roles, attack_traits or defence"):
            read_file(path)

        # Both pairs would produce spec:Wing:Tip:Arc.
        for parent, name, field in (("Wing:Tip", "Arc", "skills[0].name"),
                                    ("Wing", "Tip:Arc", "specialisations[0].name")):
            raw = json.loads(original)
            raw["skills"][0]["name"] = parent
            raw["skills"][0]["specialisations"][0]["name"] = name
            path.write_text(json.dumps(raw), encoding="utf8")
            with pytest.raises(SystemExit) as stop:
                read_file(path)
            assert field in str(stop.value) and "colon" in str(stop.value)


def test_content_shapes():
    """A list or an object where a name is expected, or a missing member, is refused by name, never a traceback.
    These shapes once crashed startup (unhashable type, KeyError); the refusal never repeats what the file holds."""
    original = FIXTURE.read_text(encoding="utf8")
    odd = ["Zq-odd"]
    folder = tempfile.TemporaryDirectory()
    path = Path(folder.name) / "content.json"
    for key, value, field in (
        ("wound_scores.strength", odd, "wound_scores.strength"),
        ("hit_locations.0.table", {"a": odd}, "hit_locations[0] (Banner).table"),
        ("critical_wounds.1.conditions.0.name", odd, "conditions[0].name"),
        ("defence.melee", odd, "defence.melee"),
        ("defence.dodge_specialisation", {"a": odd}, "defence.dodge_specialisation"),
        ("defence.unarmed", odd, "defence.unarmed"),
        ("inflict_rules.0.condition", odd, "inflict_rules[0].condition"),
        ("inflict_rules.1.major_at", {"a": odd}, "inflict_rules[1].major_at"),
        ("manual_loads.0", odd, "manual_loads[0]"),
        ("armour.0.armour", None, "armour[0] (Woolly Hat).armour — missing field"),
    ):
        raw = json.loads(original)
        *parts, last = key.split(".")
        node = raw
        for part in parts:
            node = node[int(part) if part.isdecimal() else part]
        last = int(last) if last.isdecimal() else last
        if value is None:
            del node[last]
        else:
            node[last] = value
        path.write_text(json.dumps(raw), encoding="utf8")
        with pytest.raises(SystemExit) as stop:
            read_file(path)
        message = str(stop.value)
        assert message.startswith("Cannot load") and field in message and "Zq-odd" not in message, key
    folder.cleanup()


def _table_installation(env):
    outcome = early.run([sys.executable, "-I", "-B", "-X", "utf8", "tests/im_table.py", str(early.folder())],
                        cwd=FIXTURE.parents[1], env=env, encoding="utf8", timeout=PLAY_TIMEOUT)
    assert outcome.returncode == 0, outcome.stderr + outcome.stdout


def _play(mode, env):
    env = dict(env, BOT_LOCK_DIR=str(early.folder()))
    outcome = early.run([sys.executable, "-I", "-B", "-X", "utf8", "tests/im_screens.py", mode],
                        cwd=FIXTURE.parents[1], env=env, encoding="utf8", timeout=PLAY_TIMEOUT)
    assert outcome.returncode == 0, outcome.stderr + outcome.stdout
    return outcome.stdout.strip()


STOPS = {
    "missing": "Imperium Maledictum settings file is missing: settings",
    "token": "Set DISCORD_TOKEN directly in settings and remove it from the environment.",
    "id": "Set IM_APPLICATION_ID to the numeric Discord application ID in settings.",
    "content": "Cannot load content — [Errno 2]",
    "reserved": "Choose a separate file for IM_CONTENT_FILE",
    "broken": "Cannot load content — characteristics — expected a list with entries",
    "description": "Imperium Maledictum field read_result = 'imbot.history:absent' could not be resolved",
}


def _start_installations():
    env = {k: v for k, v in early.environ().items() if not k.startswith(("DISCORD_", "COC_", "IM_"))}
    table = early.start(("im", "table"), _table_installation, env)
    plays = [early.start(("im", mode), _play, mode, env)
             for mode in ["screens", "wounds", "treatment", "gear", "attacks", *STOPS]]
    return table, plays


@early.ahead(_start_installations)
def test_installations():
    table, plays = _start_installations()
    screens, wounds, treatment, gear, attacks, *messages = [play.result() for play in plays]
    table.result()
    assert "Contest" in screens and wounds and "Treatment" in treatment and "Armour page" in gear and attacks
    for line, expected in zip(messages, STOPS.values()):
        assert len(line.splitlines()) == 1 and line.startswith(expected), line
