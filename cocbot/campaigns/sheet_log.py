"""A change to a finished investigator's sheet while it plays in a campaign goes to that campaign's history.

Nothing is refused and nothing is posted: one ``campaign_events`` row per changed value (who, what, old → new), written
in the caller's transaction so it lands or rolls back with the change itself. Imports nothing from the campaign
service, so the characters service can call it.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator, Optional

from cocbot.campaigns import event_kinds as ek
from cocbot.campaigns.event_kinds import (
    SHEET_SKILL,
    SHEET_CHARACTERISTIC as SHEET_CHAR,
    DEVELOPMENT_SKILL as DEVELOP,
)

# a Keeper's change to a participant's sheet (cocbot.campaigns.keeper_sheet) runs the player's writers inside
# as_keeper(reason): their lines are then the Keeper's kinds, with the reason (campaign_events is append-only, so the
# line is written so from the start)
KEEPER_KINDS = {SHEET_SKILL: ek.KEEPER_SKILL, SHEET_CHAR: ek.KEEPER_CHARACTERISTIC}
_KEEPER: ContextVar[Optional[tuple]] = ContextVar("sheet_log_keeper", default=None)


# the caller writes what follows a sheet change itself (keeper_sheet.follow_change), so the
# characters service does not (a Keeper's change, a base raised by the follow-up)
_FOLLOWED: ContextVar[bool] = ContextVar("sheet_log_followed", default=False)


@contextmanager
def followed() -> Iterator[None]:
    token = _FOLLOWED.set(True)
    try:
        yield
    finally:
        _FOLLOWED.reset(token)


def follow_here() -> bool:
    """Whether the characters service writes what follows its own sheet change (not inside as_keeper or followed)."""
    return _KEEPER.get() is None and not _FOLLOWED.get()


@contextmanager
def as_keeper(reason: Optional[str]) -> Iterator[None]:
    token = _KEEPER.set((reason,))
    try:
        yield
    finally:
        _KEEPER.reset(token)


def playing_campaign_id(conn: sqlite3.Connection, investigator_id: int) -> Optional[int]:
    """The active campaign the investigator plays in (as characters.service.playing_campaign picks it), or None."""
    r = conn.execute(
        "SELECT c.campaign_id FROM campaign_investigators ci JOIN campaigns c ON c.campaign_id = ci.campaign_id "
        "WHERE ci.investigator_id=? AND ci.status='active' AND c.status='active' "
        "ORDER BY utc_epoch(ci.updated_at) DESC LIMIT 1", (int(investigator_id),)).fetchone()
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
    keeper = _KEEPER.get()
    reason = None
    if keeper is not None and kind in KEEPER_KINDS:
        kind, reason = KEEPER_KINDS[kind], keeper[0]
    conn.execute("INSERT INTO campaign_events (campaign_id, investigator_id, actor_user_id, kind, field, old_value, "
                 "new_value, reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                 (int(camp), int(investigator_id), str(actor_id), kind, field,
                  "—" if old is None else str(old), "—" if new is None else str(new), reason))


__all__ = ["DEVELOP", "KEEPER_KINDS", "SHEET_CHAR", "SHEET_SKILL", "as_keeper", "follow_here", "followed",
           "log_sheet_change", "playing_campaign_id"]
