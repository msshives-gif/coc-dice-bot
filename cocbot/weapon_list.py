"""Sweep D: the weapons tables as a list to pick from (data/combat_weapon_list.json; docs/ROLLS.md section 13).

The Keeper Rulebook's (pp. 401-405) and Pulp Cthulhu's (pp. 256-261) weapons, names and numbers only, each with the
bot's skill key, whether it impales and how much of the damage bonus it adds. A weapon taken from the list is written
to the sheet with every field filled (cocbot.characters.sheet_rest), its impale yes/no and, when its formula writes no
damage bonus, its share as the weapon's own settings; every field stays editable. No Discord here:
apps/discord_bot/weapon_list_views.py draws it.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, Optional

_FILE = Path(__file__).resolve().parents[1] / "data" / "combat_weapon_list.json"
_data: Optional[dict] = None
RESULTS_MAX = 25            # a Discord select's options


def _load() -> dict:
    global _data
    if _data is None:
        _data = json.loads(_FILE.read_text(encoding="utf-8"))
    return _data


def kinds() -> List[str]:
    return list(_load()["kinds"])


def weapons() -> List[dict]:
    return list(_load()["weapons"])


def get(weapon_id: str) -> Optional[dict]:
    return next((w for w in weapons() if w["id"] == weapon_id), None)


def values(entry: dict, ruleset: Optional[str]) -> dict:
    """The entry as written to a sheet of this ruleset: Pulp Cthulhu's values, the Keeper Rulebook's (its "k") for a
    standard 7e investigator."""
    out = {k: v for k, v in entry.items() if k not in ("k", "aliases")}
    if ruleset != "pulp":
        out.update(entry.get("k") or {})
    return out


def of_kind(kind: str) -> List[dict]:
    return [w for w in weapons() if w["kind"] == kind]


def _fold(text: str) -> str:
    return re.sub(r"[\s\-.,()（）、/]+", " ", (text or "").casefold()).strip()


def search(text: str) -> List[dict]:
    """The weapons whose English or Chinese name, or one of its aliases, holds every word typed (any case, punctuation
    ignored); a Chinese word anywhere in the Chinese name."""
    words = [w for w in _fold(text).split(" ") if w]
    if not words:
        return []
    out = []
    for w in weapons():
        hay = f"{_fold(w['en'])} {_fold(w['zh'])} {w['id'].replace('_', ' ')} " \
              + " ".join(_fold(a) for a in w.get("aliases") or ())          # fx13c: a few other names ("tommy")
        if all(x in hay for x in words):
            out.append(w)
    return out


def sheet_fields(entry: dict, ruleset: Optional[str], lang: str) -> Dict[str, object]:
    """The keyword arguments of SheetRestService.add_weapon for this entry: the name in the reader's language (Chinese
    for zh, else English), the skill key, every field, the impale setting, and the damage-bonus share when the formula
    writes none (a formula that writes DB or half DB decides by itself)."""
    v = values(entry, ruleset)
    writes_db = "DB" in v["damage"].upper()
    return {"name": v["zh"] if lang == "zh" else v["en"], "skill": v["skill"], "damage": v["damage"],
            "attacks": v["attacks"], "weapon_range": v["range"], "ammo": v["ammo"] or None,
            "malfunction": v["malfunction"], "impales": v["impales"],
            "db_share": None if writes_db else v["db"]}


__all__ = ["RESULTS_MAX", "get", "kinds", "of_kind", "search", "sheet_fields", "values", "weapons"]
