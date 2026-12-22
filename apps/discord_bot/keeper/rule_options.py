"""Choices for /keeper rules and the summary of changes posted to the campaign."""
from __future__ import annotations

import dataclasses

from discord import app_commands

from cocbot.catalogue import CATALOG
from engine.text.i18n import render
from engine.text.variant_text import variant_name


# rules a standard 7e campaign refuses (they have an effect only under Pulp)
PULP_ONLY_RULES = ("pulp_talents", "pulp_avoid_death", "pulp_halve_san", "pulp_fumble_cost", "pulp_low_hp")

FUMBLE_CHOICES = [app_commands.Choice(name="RAW: 96-100 below 50, else 100", value="raw"),
                  app_commands.Choice(name="Only 100", value="only_100")]
# Pulp rule profile fields (docs/PULP.md 1.20, 2.20; values from cocbot.campaigns.rules).
RULESET_CHOICES = [app_commands.Choice(name="Standard Call of Cthulhu 7e", value="coc7e"),
                   app_commands.Choice(name="Pulp Cthulhu", value="pulp")]
LUCK_CAP_CHOICES = [app_commands.Choice(name="No limit", value=0),
                    app_commands.Choice(name="At most 10 Luck per roll", value=10),
                    app_commands.Choice(name="At most 25 Luck per roll", value=25)]
FUMBLE_COST_CHOICES = [app_commands.Choice(name="10 Luck (book default)", value=10),
                       app_commands.Choice(name="25 Luck", value=25),
                       app_commands.Choice(name="Not allowed", value=0)]
IMPROVEMENT_CHOICES = [app_commands.Choice(name="Successful skill rolls (the book)", value="success"),
                       app_commands.Choice(name="Failed skill rolls (house rule)", value="failure")]
# who picks the effect of a talent part with two effects (cocbot.campaigns.rules.TALENT_PICK_MODES)
TALENT_PICK_CHOICES = [app_commands.Choice(name="The Keeper picks (asked before the roll)", value="keeper"),
                       app_commands.Choice(name="The player picks (in declare:)", value="player")]


def _rule_value(field: str, value: object, lang: str) -> str:
    """One rule's value as the change line names it."""
    if field == "ruleset":
        return variant_name(str(value), lang)
    if field == "critical_max":
        return f"01-{int(value):02d}"
    code = f"sw_k_val_{field}_{str(value).lower()}"
    if code in CATALOG:
        return render(code, lang)
    if isinstance(value, bool):
        return render("sw_k_val_on" if value else "sw_k_val_off", lang)
    return str(value)


def rules_changes(before, after, lang: str) -> str:
    """'ruleset Standard → Pulp; Luck spending off → on' for every rule that differs."""
    old, new = dataclasses.asdict(before), dataclasses.asdict(after)
    parts = []
    for field in old:
        if old[field] == new[field]:
            continue
        code = f"sw_k_rule_{field}"
        name = render(code, lang) if code in CATALOG else field
        parts.append(f"{name} {_rule_value(field, old[field], lang)} → {_rule_value(field, new[field], lang)}")
    return "; ".join(parts)
