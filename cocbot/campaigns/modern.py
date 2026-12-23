"""The modern-game campaign switch (CampaignRules.modern_game; docs/CAMPAIGNS.md).

The Keeper Rulebook marks Computer Use and Electronics as skills of modern-day games only (p. 56; Investigator Handbook
pp. 97-98). Pulp Cthulhu's skill list keeps Computer Use for its 1930s machines (pp. 35-36, base 00) and has no
Electronics, so in Pulp only Electronics is modern-only. While the switch is off (the default) for every campaign a
character was made for or plays in, and for a character with no campaign, those skills are not offered (creation
pickers, the skills panel, search and autocomplete) and take no points at creation; a character who already holds one
above its base keeps it and it shows. With the switch on, everything is as without this module.
"""
from __future__ import annotations

import sqlite3
from typing import FrozenSet, Iterable, List, Optional

from cocbot.characters.models import STATUS_READY
from engine.text.i18n import Msg
from cocbot.rulesets import COC7E, PULP, normalize
from cocbot.characters.skill_bases import skill_bases

MODERN_ONLY = {COC7E: ("computer_use", "electronics"), PULP: ("electronics",)}


def modern_only(ruleset: Optional[str]) -> tuple:
    """The skills only modern-day games have, under ``ruleset`` (None: standard 7e)."""
    return MODERN_ONLY.get(normalize(ruleset), ())


def campaign_ids(conn: sqlite3.Connection, inv) -> List[int]:
    """The active campaigns that decide for ``inv``: the one it was made for and the ones it plays in."""
    ids = []
    cid = getattr(inv, "creation_campaign_id", None)
    if cid is not None:
        ids.append(int(cid))
    iid = getattr(inv, "id", None)
    if iid is not None:
        ids += [int(r[0]) for r in conn.execute(
            "SELECT campaign_id FROM campaign_investigators WHERE investigator_id=? AND status='active' ORDER BY campaign_id", (int(iid),))]
    out = []
    for c in dict.fromkeys(ids):
        r = conn.execute("SELECT 1 FROM campaigns WHERE campaign_id=? AND status='active'", (c,)).fetchone()
        if r is not None:
            out.append(c)
    return out


def modern_on(conn: sqlite3.Connection, inv) -> bool:
    """Whether any campaign deciding for ``inv`` has the modern-game switch on (the bot's reading: one is enough)."""
    from cocbot.campaigns.creation import latest_rules
    return any(latest_rules(conn, c)[1].modern_game for c in campaign_ids(conn, inv))


def weapons_on(conn: sqlite3.Connection, campaign_id: Optional[int], iid: Optional[int] = None) -> bool:
    """Rolls and reference follow this campaign. Never borrow a different game's switch."""
    if campaign_id is None:
        return False
    from cocbot.campaigns.creation import latest_rules
    active = conn.execute("SELECT 1 FROM campaigns WHERE campaign_id=? AND status='active'", (campaign_id,)).fetchone()
    if not active or not latest_rules(conn, campaign_id)[1].modern_game:
        return False
    return iid is None or conn.execute(
        "SELECT 1 FROM campaign_investigators WHERE campaign_id=? AND investigator_id=? AND status='active'",
        (campaign_id, iid)).fetchone() is not None


def hidden(conn: sqlite3.Connection, inv, ruleset: Optional[str] = None) -> FrozenSet[str]:
    """The modern-only skills not offered to ``inv`` (None: no character, ``ruleset``'s list, switch off): all of them
    while the switch is off, less those the character holds above their base; none with the switch on."""
    if inv is None:
        return frozenset(modern_only(ruleset))
    keys = modern_only(inv.ruleset)
    if not keys or modern_on(conn, inv):
        return frozenset()
    bases = skill_bases(conn, inv)
    skills = getattr(inv, "skills", None) or {}
    return frozenset(k for k in keys if not (k in skills and skills[k] is not None
                                             and int(skills[k]) > int(bases.get(k) or 0)))


def offered(conn: sqlite3.Connection, inv, keys: Iterable[str]) -> List[str]:
    """``keys`` without the skills hidden from ``inv`` (order kept)."""
    gone = hidden(conn, inv) if inv is not None else frozenset()
    return [k for k in keys if k not in gone]


def refusal(conn: sqlite3.Connection, inv, key: str, names=None) -> Optional[Msg]:
    """Why this modern skill cannot take new points with the switch off, or None when allowed."""
    if key not in modern_only(inv.ruleset) or modern_on(conn, inv):
        return None
    return Msg("fx17a2_modern" if inv.status == STATUS_READY else "b16h_modern_refused", names or {}, skill=key)


__all__ = ["MODERN_ONLY", "campaign_ids", "hidden", "modern_on", "modern_only", "offered", "refusal"]
