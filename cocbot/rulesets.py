"""Rulesets the bot supports: standard Call of Cthulhu 7e and Pulp Cthulhu.

The ruleset is a property of an investigator (``investigators.ruleset``) and of a
campaign rule profile. Pure module: no database, no Discord. Rules basis and
page references: docs/PULP.md.
"""
from __future__ import annotations

import os
from typing import Optional, Tuple

COC7E = "coc7e"
PULP = "pulp"
RULESETS: Tuple[str, ...] = (COC7E, PULP)

# Accepted spellings (compared case-insensitively) -> canonical value.
_ALIASES = {"coc7e": COC7E, "coc7": COC7E, "pulp": PULP}

ENV_DEFAULT = "COC_DEFAULT_RULESET"

# Skill bases that differ under Pulp (docs/PULP.md 1.16): Computer Use starts at 00.
_PULP_BASE_OVERRIDES = {"computer_use": 0}


def normalize(value: Optional[object]) -> str:
    """Canonical ruleset for ``value``. None means the standard ruleset.

    Raises ValueError for anything that is not a known ruleset.
    """
    if value is None:
        return COC7E
    key = str(value).strip().lower()
    if key not in _ALIASES:
        raise ValueError(f"Unknown ruleset {value!r}; expected one of: {', '.join(RULESETS)}.")
    return _ALIASES[key]


def default_ruleset() -> str:
    """Ruleset for new investigators and campaigns (``COC_DEFAULT_RULESET``, read at call time)."""
    from engine.config import setting  # Importing rules must not load settings.
    raw = setting(ENV_DEFAULT, "").strip()
    return normalize(raw) if raw else COC7E


def base_override(ruleset: Optional[str], skill_key: str) -> Optional[int]:
    """The skill's base under ``ruleset`` when it differs from skill_defs.base, else None."""
    if normalize(ruleset) == PULP:
        return _PULP_BASE_OVERRIDES.get(skill_key)
    return None


__all__ = ["COC7E", "PULP", "RULESETS", "ENV_DEFAULT", "normalize", "default_ruleset", "base_override"]
