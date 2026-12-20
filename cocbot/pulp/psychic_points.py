"""Batch 16, lane H: points in a psychic skill need the Psychic Power talent (docs/PULP.md 1.17).

Pulp Cthulhu p. 20 (the Mystic: such heroes take the Psychic talent, which is what lets them put points into a psychic
skill), p. 25 (the talent gives the one power chosen), pp. 33 and 86 (the other routes take it too). So for every Pulp
hero: creation points (and a hand-entered value on a draft) in a psychic skill are refused when given unless the hero
holds the talent and it names that skill. A draft already holding such a value is stopped at Finish (zero_stops) until the
talent names the skill or the value is removed. Finished heroes keep existing values. A new assignment needs the same talent
or a Keeper override.
"""
from __future__ import annotations

from typing import List, Optional

from cocbot.characters.models import STATUS_READY
from cocbot.i18n import Msg

TALENT = "psychic_power"


def psychic_keys() -> tuple:
    """The psychic skills (the powers the talent's data prices; Clairvoyance ... Telekinesis)."""
    from cocbot.pulp.psychic import costs
    return tuple(costs())


def chosen(talents) -> Optional[str]:
    """The single power on the talent, if already chosen."""
    return next((getattr(t, "note", None) for t in talents if t == TALENT), None)


def leaving_power(inv, new: Optional[str]) -> Optional[Msg]:
    """Removing the talent and adding it again must not bypass a change of power."""
    old = chosen(inv.talents)
    if inv.status == STATUS_READY and old and old != new and inv.skills.get(old, 0) > 0:
        return Msg("fx17w_power", skill=old)
    return None


def problem(inv, key: str) -> Optional[str]:
    """Missing talent, unnamed power or different power. None when allowed or not a psychic skill."""
    if not getattr(inv, "is_pulp", False):
        return None
    powers = psychic_keys()
    if key not in powers:
        return None
    talents = list(getattr(inv, "talents", None) or ())
    if TALENT not in talents:
        return "talent"
    power = chosen(talents)
    if power not in powers:
        return "unnamed"
    if key != power:
        return "power"
    return None


def refusal(inv, key: str, names=None) -> Optional[Msg]:
    """The reason for a finished sheet, or the draft's instructions for fixing it (None: allowed)."""
    why = problem(inv, key)
    if why == "talent":
        return Msg("fx17a2_talent" if inv.status == STATUS_READY else "b16h_psy_give_talent", names or {}, skill=key)
    if why == "unnamed":
        return Msg("fx17a3_unnamed_ready" if inv.status == STATUS_READY else "fx17a3_unnamed", names or {}, skill=key)
    if why == "power":
        return Msg("fx17a2_power" if inv.status == STATUS_READY else "b16h_psy_give_power", names or {},
                   skill=key, power=Msg("b16h_skill", skill=chosen(inv.talents)))
    return None


def stops(inv) -> List[Msg]:
    """What stops Finish of a draft: each psychic skill holding a value above its base (00) that the hero may not
    hold, with the way out (take the talent / name that power, or remove the points)."""
    out: List[Msg] = []
    skills = getattr(inv, "skills", None) or {}
    for key in psychic_keys():
        value = skills.get(key)
        if value is None or int(value) <= 0:
            continue
        why = problem(inv, key)
        if why == "talent":
            out.append(Msg("b16h_psy_stop_talent", skill=key, value=int(value)))
        elif why == "unnamed":
            out.append(Msg("fx17a3_stop_unnamed", skill=key, value=int(value)))
        elif why == "power":
            out.append(Msg("b16h_psy_stop_power", skill=key, value=int(value),
                           power=Msg("b16h_skill", skill=chosen(inv.talents))))
    return out


STOP_CODES = frozenset({"b16h_psy_stop_talent", "b16h_psy_stop_power", "fx17a3_stop_unnamed"})

__all__ = ["STOP_CODES", "TALENT", "chosen", "problem", "psychic_keys", "refusal", "stops"]
