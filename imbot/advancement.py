"""Experience prices and limits. Creation XP uses the same purchases as play (pp. 48, 74, 90)."""
from dataclasses import dataclass


HUMAN_MAX = 60  # C8, p. 90. Limits purchases, never cuts a starting score down.
MAX_ADVANCES = 4  # C7, pp. 90–92. The smaller creation limits are for grants only.


class Limit(ValueError):
    """The reason a next price cannot be offered."""


def characteristic_price(data, score):
    """Price the new natural value, including starting increases but no equipment (pp. 50, 90)."""
    if score is None:
        raise Limit("xp_blank")
    if score >= HUMAN_MAX:
        raise Limit("xp_maximum")
    for low, high, cost in data.characteristic_costs:
        if low <= score + 1 <= high:
            return cost
    # The printed bands do not price every value a person can type.
    raise Limit("xp_unpriced")


def training_price(data, advances):
    """One track at a time. The parent adds to a test, never to this ordinal (pp. 90–92)."""
    if not 0 <= advances < MAX_ADVANCES:
        raise Limit("xp_full")
    return data.skill_costs[advances]


def alternatives(data, skill, name, advances):
    """The GM verifies the source. Never infer reading, attendance or a mutation from free text."""
    base = training_price(data, advances)
    choices = {}
    for source, kind, value, targets in data.xp_sources:
        if not any(parent == skill and (spec.casefold() == name.casefold() or spec == "*" and name)
                   for parent, spec in targets):
            continue
        if kind == "facility":  # Core pp. 29, 30, 33, 36
            choices[source] = base - data.training_discount
        elif kind == "first" and not advances:  # Player's Guide p. 96
            choices[source] = value
        elif kind == "multiply":  # Core p. 222
            choices[source] = base * value
    return choices


@dataclass(frozen=True)
class Talent:
    """One option, checked by the game's talent rules. None for a repeatable taking without a ceiling."""
    eligible: bool
    takings: int = 0
    maximum: int | None = 1


def talent_price(data, talent):
    """Each eligible taking has the same price. XP never bypasses requirements (pp. 90, 102)."""
    if not talent.eligible or talent.takings < 0:
        raise Limit("xp_requirement")
    if talent.maximum is not None and talent.takings >= talent.maximum:
        raise Limit("xp_repeat")
    return data.talent_cost
