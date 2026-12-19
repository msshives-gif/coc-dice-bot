"""Closing sweep C, C-3 (Pulp Cthulhu p. 24): Tough Guy paid AFTER the hit was applied, the ordinary order at a table
(the Keeper applies the hit, then the player says "Tough Guy").

The hit a payment may give points back from (the bot's own reading of "one combat round"): the hero's latest hit-point
change in the campaign, when it is a loss not reverted, made at or after the hero's player's last own roll in the
campaign (their last own action), and no Tough Guy payment of the hero's in the campaign since that roll (one payment
per round). Read from the present state at the prompt and again at Confirm.

A hit that did more than take hit points (it reached 0, took half or more of the maximum, or a mark was set since) is
not repaired here: the payment is refused in words, and the Keeper reverts the hit in History and enters what is left.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Optional

from cocbot.i18n import Msg


@dataclass(frozen=True)
class AppliedHit:
    event_id: int
    loss: int
    old: int
    new: int
    created_at: str
    marked: bool        # it did more than take hit points: not given back here


def _reduction_keys() -> dict:
    from cocbot.pulp import data
    return {k: int(t.effects.get("damage_reduction")) for k, t in data.talents().items()
            if t.effects.get("damage_reduction")}


def applied_hit(conn: sqlite3.Connection, campaign_id: Optional[int], investigator_id: Optional[int],
                user_id: object) -> Optional[AppliedHit]:
    """The applied hit a Tough Guy payment made now would give points back from (module doc); None: none."""
    if campaign_id is None or investigator_id is None:
        return None
    r = conn.execute("SELECT event_id, old_value, new_value, created_at, reverted_by_event_id, reverts_event_id "
                     "FROM campaign_events WHERE campaign_id=? AND investigator_id=? AND kind='resource' AND field='hp' "
                     "ORDER BY event_id DESC LIMIT 1", (int(campaign_id), int(investigator_id))).fetchone()
    if r is None or r[4] is not None or r[5] is not None:
        return None
    try:
        old, new = int(r[1]), int(r[2])
    except (TypeError, ValueError):
        return None
    if new >= old:
        return None
    roll = conn.execute("SELECT MAX(created_at) FROM rolls WHERE campaign_id=? AND investigator_id=? AND user_id=?",
                        (int(campaign_id), int(investigator_id), str(user_id))).fetchone()
    since = roll[0] if roll and roll[0] else ""
    if r[3] < since:
        return None
    keys = _reduction_keys()
    import json
    for (detail,) in conn.execute("SELECT detail_json FROM pulp_events WHERE kind='talent_spend' AND investigator_id=? "
                                  "AND campaign_id IS ? AND created_at >= ?",
                                  (int(investigator_id), int(campaign_id), since)).fetchall():
        if json.loads(detail or "{}").get("talent_key") in keys:
            return None                 # this round's payment is already made
    from cocbot.db import repo_investigators
    inv = repo_investigators.get(conn, int(investigator_id))
    hp_max = inv.derived().hp_max if inv is not None else None
    mark = conn.execute("SELECT 1 FROM campaign_conditions WHERE campaign_id=? AND investigator_id=? AND "
                        "removed_at IS NULL AND added_at >= ? LIMIT 1",
                        (int(campaign_id), int(investigator_id), r[3])).fetchone()
    marked = new == 0 or mark is not None or (hp_max is not None and 2 * (old - new) >= int(hp_max))
    return AppliedHit(int(r[0]), old - new, old, new, r[3], marked)


def refusal(hit: Optional[AppliedHit], name: str) -> Optional[Msg]:
    """The payment refused in words when the applied hit did more than take hit points (module doc)."""
    if hit is None or not hit.marked:
        return None
    return Msg("cs_c_tg_marked", name=name, loss=hit.loss)


def give_back(conn: sqlite3.Connection, user_id: object, channel_id: Optional[object], spend_event_id: int,
              hit: AppliedHit, allowance: int) -> int:
    """Give back min(allowance, the hit) hit points as the player's own logged change (/adjust's writer), and mark
    the payment used (combat_soak, damage 0: no damage post), so no Apply takes it off again. The points given."""
    from cocbot.campaigns.quick_adjust import player_adjust
    amount = min(int(allowance), int(hit.loss))
    if amount <= 0:
        return 0
    player_adjust(conn, user_id, channel_id, {"hp": f"+{amount}"},
                  reason=f"Tough Guy: {amount} of the hit of {hit.loss} given back")
    conn.execute("INSERT OR IGNORE INTO combat_soak (pulp_event_id, damage_id, amount) VALUES (?, 0, ?)",
                 (int(spend_event_id), amount))
    conn.commit()
    return amount


__all__ = ["AppliedHit", "applied_hit", "give_back", "refusal"]
