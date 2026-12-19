"""Tough Guy paid after the hit was applied (Pulp Cthulhu p. 24), the ordinary order at a table.

Fix run FXCLC: the bot does not give points back from a hit already applied (closing sweep C's give-back misread which
hit, after a sheet change, a heal or a revert). The confirmation says instead, when the hero's latest hit-point line in
the campaign is a loss not reverted, that a hit already applied is reverted by the Keeper in History first and then
entered whole with the receipt's **Enter the damage**.
"""
from __future__ import annotations

import sqlite3
from typing import Optional


def latest_is_loss(conn: sqlite3.Connection, campaign_id: Optional[int], investigator_id: Optional[int]) -> bool:
    """The hero's latest hit-point line of any kind in the campaign (a typed change, an applied hit, a Pulp healing)
    is a loss that is not reverted (and is not itself a revert)."""
    if campaign_id is None or investigator_id is None:
        return False
    r = conn.execute("SELECT old_value, new_value, reverted_by_event_id, reverts_event_id FROM campaign_events "
                     "WHERE campaign_id=? AND investigator_id=? AND field='hp' "     # every kind: a later healing too
                     "ORDER BY event_id DESC LIMIT 1", (int(campaign_id), int(investigator_id))).fetchone()
    if r is None or r[2] is not None or r[3] is not None:
        return False
    try:
        return int(r[1]) < int(r[0])
    except (TypeError, ValueError):
        return False


__all__ = ["latest_is_loss"]
