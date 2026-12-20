"""Per-campaign rule profile. Only settings the engine actually implements are offered.

Stored as JSON in ``campaign_rules`` (one row per version). Unknown keys are
rejected, so a toggle can never appear to work without engine support.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from typing import Any, Dict, Mapping

from cocbot.i18n import Msg
from cocbot.mechanics.checks import CheckRules
from cocbot.rulesets import COC7E, RULESETS, normalize

SCHEMA = 1
CRITICAL_MAX_RANGE = (1, 5)
FUMBLE_MODES = ("raw", "only_100")
VISIBILITY_MODES = ("public", "private")
# Pulp optional rules (docs/PULP.md 1.20, 2.20)
LUCK_CAPS = (0, 10, 25)                 # 0 = no limit on Luck spent per roll
PULP_TALENTS_RANGE = (0, 4)
PULP_FUMBLE_COSTS = (0, 10, 25)         # 0 = not allowed
# lane Ha: the optional cap on starting skill values (Keeper Rulebook p. 48; the default 80 is the owner's choice)
SKILL_CAP_RANGE = (30, 200)             # or 0 = no cap
# lane Tk: who picks the effect of a part with two effects (Scary, Shadow, Handy) declared before a roll
TALENT_PICK_MODES = ("keeper", "player")
# lane B3: which skill rolls offer an improvement tick: successes (the book, KRB p. 94) or failures (a house rule)
IMPROVEMENT_MODES = ("success", "failure")
_FIELDS = ("critical_max", "fumble", "roll_visibility", "luck_spending", "ruleset", "luck_cap", "pulp_talents",
           "pulp_avoid_death", "pulp_halve_san", "pulp_fumble_cost", "allow_other_ruleset", "skill_cap", "talent_pick",
           "improvement_on",
           "experience_packages", "age_modifiers", "pulp_low_hp",
           "mythos_hardened",
           "modern_game")          # batch 16, lane H: the modern-game switch (cocbot/campaigns/modern.py)
# The four fields upstream's profile has (28dc1fe). The fork's fields are left out of the stored JSON
# while they hold their defaults, so a standard 7e profile stays readable by upstream code.
_UPSTREAM_FIELDS = ("critical_max", "fumble", "roll_visibility", "luck_spending")


class RulesError(ValueError):
    pass


@dataclass(frozen=True)
class CampaignRules:
    critical_max: int = 1          # rolls 01..N are Criticals (RAW: 1)
    fumble: str = "raw"            # "raw": 96-100 below skill 50, else 100; "only_100"
    roll_visibility: str = "public"
    luck_spending: bool = False    # optional rule (Keeper Rulebook p. 99); off until the Keeper enables it
    ruleset: str = COC7E           # "coc7e" | "pulp"
    luck_cap: int = 0              # Pulp option: most Luck spent on one roll (0 = no limit)
    pulp_talents: int = 2          # Pulp: talents per hero at creation
    pulp_avoid_death: bool = True  # Pulp: Avoiding Certain Death allowed
    pulp_halve_san: bool = True    # Pulp: Luck may halve a Sanity loss
    pulp_fumble_cost: int = 10     # Pulp: Luck to ignore a fumble/malfunction (0 = not allowed)
    allow_other_ruleset: bool = False   # investigators of the other ruleset may join (sheet numbers follow
                                        # the hero; roll and Luck rules follow the campaign)
    skill_cap: int = 80            # lane Ha: highest starting skill value at creation (0 = no cap; docs/PULP.md)
    talent_pick: str = "keeper"    # lane Tk: "keeper" or "player" picks a two-effect part's effect (docs/PULP.md)
    improvement_on: str = "success"   # lane B3: "success" (the book) or "failure" (house rule) rolls offer a tick
    experience_packages: bool = True   # lane X: investigators may take an experience package (docs/CAMPAIGNS.md)
    age_modifiers: bool = True         # lane AG: standard 7e drafts take the age table at creation (docs/ROLLS.md)
    pulp_low_hp: bool = False          # sweep P: Pulp drafts made for it finish with (CON+SIZ)/10 hit points (P p. 42)
    mythos_hardened: bool = False      # batch 16 N-4: Mythos Hardened, both rulesets (Keeper Rulebook p. 169)
    modern_game: bool = False          # batch 16, lane H: modern-only skills offered (Keeper Rulebook p. 56; off: 1920s/1930s)

    def to_check_rules(self) -> CheckRules:
        return CheckRules(
            critical_max=self.critical_max,
            fumble_low_skill_threshold=50 if self.fumble == "raw" else 0,
            fumble_low_skill_min=96,
        )

    @property
    def is_raw(self) -> bool:
        return self.critical_max == 1 and self.fumble == "raw"

    def to_json(self) -> str:
        data = asdict(self)
        defaults = asdict(CampaignRules())
        for key in _FIELDS:
            if key not in _UPSTREAM_FIELDS and data[key] == defaults[key]:
                del data[key]
        return json.dumps({"schema": SCHEMA, **data}, sort_keys=True)


RAW_PROFILE = CampaignRules()


def validate(values: Mapping[str, Any]) -> CampaignRules:
    data: Dict[str, Any] = dict(values)
    data.pop("schema", None)
    unknown = set(data) - set(_FIELDS)
    if unknown:
        raise RulesError(Msg("rules_unknown", keys=", ".join(sorted(unknown))))
    if "ruleset" in data:
        try:
            if not isinstance(data["ruleset"], str):
                raise ValueError(data["ruleset"])
            data["ruleset"] = normalize(data["ruleset"])
        except ValueError:
            raise RulesError(Msg("rules_ruleset", modes=", ".join(RULESETS))) from None
    rules = CampaignRules(**{**asdict(RAW_PROFILE), **data})
    lo, hi = CRITICAL_MAX_RANGE
    if not isinstance(rules.critical_max, int) or not lo <= rules.critical_max <= hi:
        raise RulesError(Msg("rules_critical_range", lo=lo, hi=hi))
    if rules.fumble not in FUMBLE_MODES:
        raise RulesError(Msg("rules_fumble_mode", modes=", ".join(FUMBLE_MODES)))
    if rules.roll_visibility not in VISIBILITY_MODES:
        raise RulesError(Msg("rules_visibility_mode", modes=", ".join(VISIBILITY_MODES)))
    if not isinstance(rules.luck_spending, bool):
        raise RulesError(Msg("rules_luck_spending"))
    if not _is_int(rules.luck_cap) or rules.luck_cap not in LUCK_CAPS:
        raise RulesError(Msg("rules_luck_cap", modes=", ".join(map(str, LUCK_CAPS))))
    lo, hi = PULP_TALENTS_RANGE
    if not _is_int(rules.pulp_talents) or not lo <= rules.pulp_talents <= hi:
        raise RulesError(Msg("rules_pulp_talents", lo=lo, hi=hi))
    for name in ("pulp_avoid_death", "pulp_halve_san", "allow_other_ruleset", "experience_packages", "age_modifiers",
                 "pulp_low_hp", "mythos_hardened"):
        if not isinstance(getattr(rules, name), bool):
            raise RulesError(Msg("rules_flag", name=name))
    if not isinstance(rules.modern_game, bool):          # batch 16, lane H
        raise RulesError(Msg("rules_flag", name="modern_game"))
    if not _is_int(rules.pulp_fumble_cost) or rules.pulp_fumble_cost not in PULP_FUMBLE_COSTS:
        raise RulesError(Msg("rules_fumble_cost", modes=", ".join(map(str, PULP_FUMBLE_COSTS))))
    lo, hi = SKILL_CAP_RANGE
    if not _is_int(rules.skill_cap) or not (rules.skill_cap == 0 or lo <= rules.skill_cap <= hi):
        raise RulesError(Msg("ha_rules_skill_cap", lo=lo, hi=hi))
    if not isinstance(rules.talent_pick, str) or rules.talent_pick not in TALENT_PICK_MODES:
        raise RulesError(Msg("tk_rules_talent_pick", modes=", ".join(TALENT_PICK_MODES)))
    if not isinstance(rules.improvement_on, str) or rules.improvement_on not in IMPROVEMENT_MODES:
        raise RulesError(Msg("b3_rules_improvement", modes=", ".join(IMPROVEMENT_MODES)))
    return rules


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def standalone_profile(ruleset: str = COC7E) -> CampaignRules:
    """Rules outside campaigns: no Keeper, RAW bands, public rolls, and the player
    may spend their own personal Luck. ``ruleset`` is the rolling investigator's."""
    return CampaignRules(luck_spending=True, ruleset=normalize(ruleset))


STANDALONE_PROFILE = standalone_profile(COC7E)


def from_json(text: str) -> CampaignRules:
    data = json.loads(text)
    if data.get("schema", SCHEMA) != SCHEMA:
        raise RulesError(f"unsupported rules schema {data.get('schema')}")
    return validate(data)
