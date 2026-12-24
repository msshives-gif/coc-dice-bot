"""Base skill values for a character, including derived values and ruleset overrides."""
from __future__ import annotations

import sqlite3
from typing import Dict, Optional

from cocbot.characters.models import Investigator
from cocbot.mechanics.derived import eval_derived_formula
from cocbot.rulesets import base_override

BASE_OF = {"DEX": "dodge", "EDU": "language_own"}


def skill_bases(conn: sqlite3.Connection, inv: Investigator) -> Dict[str, Optional[int]]:
    """Base value of every skill for this investigator (Dodge/Language (Own) derived;
    the investigator's ruleset may override a base, e.g. Pulp Computer Use 00)."""
    out: Dict[str, Optional[int]] = {}
    for r in conn.execute("SELECT key, base, is_derived, derived_formula FROM skill_defs"):
        if r["is_derived"]:
            out[r["key"]] = eval_derived_formula(r["derived_formula"] or "", inv.characteristics)[0]
        else:
            out[r["key"]] = int(r["base"])
        override = base_override(inv.ruleset, r["key"])
        if override is not None:
            out[r["key"]] = override
    return out
