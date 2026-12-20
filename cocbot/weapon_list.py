"""Sweep D: the weapons tables as a list to pick from (data/combat_weapon_list.json; docs/ROLLS.md section 13).

The Keeper Rulebook's (pp. 401-405) and Pulp Cthulhu's (pp. 256-261) weapons, names and numbers only, each with the
bot's skill key, whether it impales and how much of the damage bonus it adds, and (batch 14, D-1) each book's price. A weapon taken from the list is written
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
        # Different prices and attack rates, same weapon. Share names in both
        # languages so search and exact picks work in either era.
        by_id = {w["id"]: w for w in _data["weapons"]}
        for key in _PERIOD:
            period, modern = by_id[key], by_id["modern_" + key]
            names = (period["zh"], modern["zh"], *period.get("aliases", ()), *modern.get("aliases", ()))
            for entry in (period, modern):
                entry["aliases"] = [n for n in names if n != entry["zh"]]
    return _data


def kinds() -> List[str]:
    return list(_load()["kinds"])


def weapons() -> List[dict]:
    return list(_load()["weapons"])


def get(weapon_id: str) -> Optional[dict]:
    return next((w for w in weapons() if w["id"] == weapon_id), None)


# K p. 401 gives Mace two eras but only a modern price. The other period rows are in P pp. 256, 259.
_PERIOD = {"chainsaw", "mace_spray", "g12_pump", "g12_semi"}


def offered(entry: dict, modern: bool, ruleset: Optional[str]) -> bool:
    if entry["id"].endswith("_slug"):
        entry = get(entry["id"].removesuffix("_slug"))
        if entry is None:
            return False
    if entry["id"] in _PERIOD:
        return not modern
    return modern or entry["era"] != "modern"


def available(entries, modern: bool, ruleset: Optional[str]) -> List[dict]:
    return [w for w in entries if offered(w, modern, ruleset)]


def named(entry: dict, text: str) -> bool:
    return _fold(text) in {_fold(n) for n in (entry["en"], entry["zh"], *entry.get("aliases", ()))}


def matching(skill: str, name: str) -> Optional[dict]:
    """A sheet weapon keeps its skill and editable name, but no catalogue id."""
    return next((w for w in weapons() if w["skill"] == skill and named(w, name)), None)


def long_weapon(skill: str, name: str, entry: Optional[dict] = None) -> bool:
    """Point-blank range (K p. 127). Use the picked weapon's own skill, even when firing switches skills.
    The two sawed-off loads are the list's only short shotguns. A folding stock alone doesn't shorten a barrel."""
    if skill != "rifle_shotgun":
        return skill in ("bow", "machine_gun", "heavy_weapon", "flamethrower", "artillery")
    row = entry or matching(skill, name)
    if row:
        return row["id"] not in ("g12_sawed", "g12_sawed_slug")
    # "Short" also occurs in cartridge and rifle names. An explicit rifle stays long.
    if re.search(r"\b(?:rifle|carbine)\b|步[枪槍]|卡宾|卡賓", name, re.I):
        return True
    if re.search(r"\b(?:saw(?:n|ed)[\s‐‑–—-]*off|cut[\s‐‑–—-]*down|shortened)\b|"
                 r"[锯鋸截](?:短|[枪槍]?管)|短[枪槍]?管", name, re.I):
        return False
    short = re.search(r"\bshort\b|短", name, re.I)
    shotgun = re.search(r"\b(?:shot[\s-]*gun|coach gun|gauge|barrel(?:led|ed)?|bore)\b|"
                        r"\b\d+\s*-?\s*(?:ga|gauge|bore)\b|[霰散][弹彈]|[猎獵][枪槍]|\d+\s*[号號]", name, re.I)
    return not (short and shotgun)


def unknown_blast(skill: str, name: str) -> bool:
    return skill == "throw" and matching(skill, name) is None and bool(re.search(
        r"grenade|bomb|dynamite|explosive|blast|plastique|\b(?:tnt|c-?4|mine)\b|"
        r"[炸爆][药藥弹彈]|爆炸|榴[弹彈]|手雷|地雷|雷管", name, re.I))


def blast_radius(entry: Optional[dict]) -> Optional[int]:
    """The two thrown explosives carry their radius in the catalogue name."""
    if not entry:
        return None
    key = entry["id"].removeprefix("modern_")
    return entry.get("blast_yards") or (3 if key in ("dynamite", "grenade") else None)


def conditions(entry: Optional[dict], lang: str) -> List[str]:
    """Table notes shared by the card and the attack post (K pp. 405-406, P pp. 261-262)."""
    if not entry:
        return []
    from cocbot.i18n import render
    key = entry["id"].removeprefix("modern_")
    lines = []
    if key in ("minigun", "mace_spray", "garrote", "chainsaw", "air_rifle", "claymore", "law"):
        lines.append(render("fx18u_" + key, lang))
    if key in ("taser_contact", "taser_dart"):
        lines.append(render("fx18u_taser", lang))
    elif "stun" in entry["damage"].lower() and key != "mace_spray":
        lines.append(render("fx18u_stun", lang))
    if "burn" in entry["damage"].lower():
        lines.append(render("fx18u_burn", lang))
    radius = blast_radius(entry)
    if radius:
        lines.append(render("fx18u_blast", lang, near=radius, mid=2 * radius, far=3 * radius))
    if entry["attacks"].startswith("1/"):
        lines.append(render("fx18u_rate", lang, rounds=entry["attacks"][2:]))
    if entry["kind"] == "rifle" and re.search("burst|auto", entry["attacks"], re.I):
        lines.append(render("fx18u_assault", lang))
    if entry["kind"] == "shotgun":
        lines.append(render("fx18u_shotgun", lang))
    elif entry["skill"] == "handgun" and "(" in entry["attacks"]:
        lines.append(render("fx18u_handgun", lang))
    return lines


def require(entry, modern: bool, ruleset: Optional[str]) -> None:
    from cocbot.characters.service import InvalidState
    from cocbot.i18n import Msg
    if not entry or not offered(entry, modern, ruleset):
        raise InvalidState(Msg("fx17b2_modern" if entry and not modern else "sw_d_list_gone"))


def values(entry: dict, ruleset: Optional[str]) -> dict:
    """The entry as written to a sheet of this ruleset: Pulp Cthulhu's values, the Keeper Rulebook's (its "k") for a
    standard 7e investigator."""
    out = {k: v for k, v in entry.items() if k not in ("k", "aliases")}
    if ruleset != "pulp":
        out.update(entry.get("k") or {})
    return out


def price(entry: dict, ruleset: Optional[str]) -> Optional[str]:
    """Batch 14, D-1: the weapon's price for a sheet of this ruleset, as shown ("$7", "$0.50", "$1,000", "$200+"):
    Pulp Cthulhu's 1930s price (price_p) for a Pulp hero, the Keeper Rulebook's 1920s price (price_k) for a standard
    7e investigator; None where that book's table gives none."""
    pulp = ruleset == "pulp" and entry["era"] != "modern"
    value = entry.get("price_p" if pulp else "price_k")
    if value is None:
        return None
    text = f"${value:,.2f}" if value != int(value) else f"${int(value):,}"
    return text + ("+" if not pulp and entry.get("price_k_plus") else "")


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
    from cocbot.characters.sheet_rest import CAPACITY_MAX, one_use
    ammo = v["ammo"]
    if v.get("single_use") or one_use(ammo):
        from cocbot.combat import max_shots
        ammo = str(max(1, max_shots(v["attacks"], v["skill"])[0])) if v["skill"] == "throw" else "1"
    capacity = int(ammo) if str(ammo or "").isdigit() else None
    writes_db = "DB" in v["damage"].upper()
    return {"name": v["zh"] if lang == "zh" else v["en"], "skill": v["skill"], "damage": v["damage"],
            "attacks": v["attacks"], "weapon_range": v["range"], "ammo": ammo or None,
            "ammo_capacity": capacity if capacity and capacity <= CAPACITY_MAX else None,
            "malfunction": v["malfunction"], "impales": v["impales"],
            "db_share": None if writes_db else v["db"]}


__all__ = ["RESULTS_MAX", "conditions", "get", "kinds", "long_weapon", "matching", "of_kind", "price", "search",
           "sheet_fields", "values", "weapons"]
