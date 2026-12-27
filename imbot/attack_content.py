"""The combat lists of the installation file: cover, the roles of enemies, and the traits an attack applies.

Each list is checked here so that startup names the file and the fault. A role name is stored on combatant cards.
"""
from __future__ import annotations

KEYS = ("cover", "npc_roles", "attack_traits", "defence", "inflict_rules")
FIELDS = {
    "cover": {"name", "armour"},
    "npc_roles": {"name", "allowance"},
}
DEFENCE = ("melee", "dodge", "dodge_specialisation", "unarmed", "critical_exception",
           "split_protection", "payload_only", "placed", "discharge_fields", "discharge_at", "flak_types")
# A weapon's own rule for a condition it inflicts (p. 130): the stronger step from a final SL, or where it strikes;
# or its entry's note governs and the condition is the GM's to give.
INFLICT = {"weapons", "condition", "major_from_sl", "major_at", "manual"}
# What the attack itself does with a trait, by the trait's name in the file (pp. 124–125; the takes it needs):
# ignores Armour equal to its rating; doubles Armour; adds Damage when declared, doubling the rounds; +1 SL for one
# more round; no Disadvantage at Immediate Range; Advantage defending in melee; Disadvantage below its StrB; a
# declared volley (Advantage and its rating as Damage, its rating in rounds); a Fumble ignored on 4+; a Fumble of 5+
# destroys the weapon; ignores cover; a condition on a hit that Wounds; others near the target take half Damage; a
# whole Zone is struck (the bot reminds of the last two, W21, W22).
ROLES = {"pierces": "rating", "blunted": "none", "overcharge": "rating", "burst": "none", "close": "none",
         "parry": "none", "heavy": "rating", "rapid": "rating", "reliable": "none", "unstable": "none",
         "flame": "none", "inflicts": "condition", "spread": "none", "blast": "none"}


def validate(data, check, armoury, skills, conditions, locations):
    """The lists, or SystemExit's message naming the field. ``armoury`` is the file's armoury, ``skills`` its skills by
    name. ``defence`` names the skill a target opposes a melee attack with when it holds no weapon for it, the skill
    and specialisation it dodges with (p. 211), the weapons entry that is the unarmed profile (pp. 128, 211) and the
    armour types whose wearer ignores a Critical Hit that does not Wound (p. 140)."""
    traits = armoury["traits"]
    present = [key for key in KEYS[:4] if key in data]
    check.require(present, "top level", "no cover, npc_roles, attack_traits or defence: this file is for an "
                                        "earlier version of the bot")
    out = {}
    cover = {}
    for row, field in check.named(data, "cover", cap=25, width=32):
        cover[row["name"]] = check.number(row.get("armour"), field+"armour", 0)
    out["cover"] = cover
    roles = {}
    for row, field in check.named(data, "npc_roles", cap=25, width=32):
        check.require(":" not in row["name"], field+"name", "colon is reserved")
        allowance = row.get("allowance")
        check.require("allowance" in row and (allowance is None or (type(allowance) is int and allowance >= 0)),
                      field+"allowance", "expected a whole number from 0, or null for the Toughness Bonus")
        roles[row["name"]] = allowance
    out["npc_roles"] = roles
    named = data.get("attack_traits")
    check.require(isinstance(named, dict) and named.keys() == ROLES.keys(), "attack_traits",
                  "expected an object with " + ", ".join(ROLES))
    known = {name.casefold(): row for name, row in traits.items()}
    out["attack_traits"] = {}
    for role, takes in ROLES.items():
        name = named[role]
        check.require(isinstance(name, str) and name.casefold() in known, "attack_traits."+role, "not in traits")
        check.require(known[name.casefold()]["takes"] == takes, "attack_traits."+role,
                      f"expected a trait that takes {takes}")
        out["attack_traits"][role] = known[name.casefold()]["name"]
    defence = data.get("defence")
    check.require(isinstance(defence, dict) and set(defence) == set(DEFENCE), "defence",
                  "expected an object with " + ", ".join(DEFENCE))
    for key in ("melee", "dodge"):
        check.reference(defence[key], skills, "defence."+key, "not in skills")
    check.reference(defence["dodge_specialisation"], {s["name"] for s in skills[defence["dodge"]]["specialisations"]},
                    "defence.dodge_specialisation", "not a specialisation of that skill")
    check.reference(defence["unarmed"], armoury["weapons"], "defence.unarmed", "not in weapons")
    check.names(defence["critical_exception"], "defence.critical_exception", list(armoury["armour_types"]))
    for key in ("split_protection", "payload_only", "placed"):
        check.names(defence[key], "defence."+key, list(armoury["weapons"]))
    check.names(defence["flak_types"], "defence.flak_types", list(armoury["armour_types"]))
    check.names(defence["discharge_fields"], "defence.discharge_fields", list(armoury["force_fields"]))
    check.number(defence["discharge_at"], "defence.discharge_at", 1)
    out["defence"] = dict(defence)
    rules = []
    for i, rule in enumerate(check.list(data.get("inflict_rules", []), "inflict_rules", empty=True)):
        field = f"inflict_rules[{i}]."
        check.require(isinstance(rule, dict) and set(rule) <= INFLICT and {"weapons", "condition"} <= set(rule),
                      f"inflict_rules[{i}]", "expected weapons, condition and one of major_from_sl, major_at, manual")
        check.names(rule["weapons"], field+"weapons", list(armoury["weapons"]), empty=False)
        check.reference(rule["condition"], conditions, field+"condition", "not in conditions")
        given = [key for key in ("major_from_sl", "major_at", "manual") if key in rule]
        check.require(len(given) == 1, f"inflict_rules[{i}]", "expected one of major_from_sl, major_at, manual")
        if "major_from_sl" in rule:
            check.number(rule["major_from_sl"], field+"major_from_sl", 1)
        if "major_at" in rule:
            check.reference(rule["major_at"], locations, field+"major_at", "not a hit location")
        if "manual" in rule:
            check.require(rule["manual"] is True, field+"manual", "expected true")
        rules.append(dict(rule))
    out["inflict_rules"] = tuple(rules)
    return out


def stored_problem(conn, data):
    """A role saved on a combatant card that this file no longer holds, as the fault to report, or ""."""
    for value, in conn.execute("SELECT DISTINCT role FROM im_combatants"):
        if value not in data.combat["npc_roles"]:
            return f"npc_roles lacks {value!r} used by im_combatants.role"
    return ""
