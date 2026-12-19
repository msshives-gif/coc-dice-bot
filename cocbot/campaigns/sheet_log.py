"""Lane B3, K5: a change to a finished investigator's sheet while it plays in a campaign goes to that campaign's history.

Nothing is refused and nothing is posted: one ``campaign_events`` row per changed value (who, what, old → new), written
in the caller's transaction so it lands or rolls back with the change itself. Imports nothing from the campaign
service, so the characters service can call it.
"""
from __future__ import annotations

import sqlite3
from typing import Optional

SHEET_SKILL, SHEET_CHAR, DEVELOP = "b3_sheet_skill", "b3_sheet_char", "b3_develop"


def playing_campaign_id(conn: sqlite3.Connection, investigator_id: int) -> Optional[int]:
    """The active campaign the investigator plays in (as characters.service.playing_campaign picks it), or None."""
    r = conn.execute(
        "SELECT c.campaign_id FROM campaign_investigators ci JOIN campaigns c ON c.campaign_id = ci.campaign_id "
        "WHERE ci.investigator_id=? AND ci.status='active' AND c.status='active' "
        "ORDER BY ci.updated_at DESC LIMIT 1", (int(investigator_id),)).fetchone()
    return None if r is None else int(r[0])


def log_sheet_change(conn: sqlite3.Connection, investigator_id: int, status: str, actor_id: object, kind: str,
                     field: str, old: Optional[object], new: Optional[object],
                     campaign_id: Optional[int] = None) -> None:
    """One history line for a finished investigator playing in a campaign; nothing otherwise (or when unchanged)."""
    if status != "ready" or old == new:
        return
    camp = campaign_id if campaign_id is not None else playing_campaign_id(conn, investigator_id)
    if camp is None:
        return
    conn.execute("INSERT INTO campaign_events (campaign_id, investigator_id, actor_user_id, kind, field, old_value, "
                 "new_value) VALUES (?, ?, ?, ?, ?, ?, ?)",
                 (int(camp), int(investigator_id), str(actor_id), kind, field,
                  "—" if old is None else str(old), "—" if new is None else str(new)))


__all__ = ["DEVELOP", "SHEET_CHAR", "SHEET_SKILL", "log_sheet_change", "playing_campaign_id"]
