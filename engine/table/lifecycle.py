"""Rename or archive an active campaign. Keep the GM seats, settings and History."""

from __future__ import annotations

import sqlite3
from typing import List, Optional, Tuple

from engine.errors import InvalidState, ValidationError
from engine.launch import current
from engine.storage import campaigns, questions
from engine.table import campaign_events as ek
from engine.table.campaign_events import (
    CAMPAIGN_RENAMED as RENAME_EVENT,
    CAMPAIGN_ENDED as END_EVENT,
    MEMBERSHIP_CLOSED_BY_END as CLOSED_EVENT,
)
from engine.table.campaigns import Campaign
from engine.table.roster import NAME_MAX_LEN, CampaignRoster, primary_role, roster
from engine.text import refusals
from engine.text.post_text import display_name
from engine.text.i18n import Msg, render


def _open(svc: CampaignRoster, actor_id: object, campaign_id: int) -> Campaign:
    camp, _ = svc.require_role(campaign_id, actor_id, (primary_role(),))
    if camp.status != "active":
        raise InvalidState(Msg(refusals.key("campaign_already_ended"), campaign=display_name(camp.name)))
    return camp


def released(conn: sqlite3.Connection, campaign_id: int) -> List[str]:
    """The names of the characters an end would release (the active participants)."""
    return [r[0] for r in conn.execute(
        "SELECT i.name FROM campaign_cast ci JOIN characters i ON i.character_id = ci.character_id "
        "WHERE ci.campaign_id=? AND ci.status='active' ORDER BY utc_epoch(ci.joined_at) NULLS LAST, ci.user_id",
        (int(campaign_id),))]


def closing(conn: sqlite3.Connection, campaign_id: int) -> int:
    """How many pending requests and invitations an end would close."""
    return int(conn.execute("SELECT COUNT(*) FROM campaign_people WHERE campaign_id=? AND role=? AND status IN "
                            "('invited', 'requested')", (int(campaign_id), current().campaign_player_role)).fetchone()[0])


def check_end(conn: sqlite3.Connection, actor_id: object, campaign_id: int) -> Tuple[Campaign, List[str]]:
    """Before the confirmation: the campaign (primary GM, still active) and who it would release."""
    camp = _open(roster(conn), actor_id, campaign_id)
    return camp, released(conn, campaign_id)


def end(conn: sqlite3.Connection, actor_id: object, campaign_id: int) -> Tuple[Campaign, List[str], List[str]]:
    """Archive the campaign: (the campaign, the characters released, the channels unlinked).
    Every player's membership ends as a GM's remove ends it (logged, the participation left), every pending
    request and invitation is closed (logged, counted beforehand by closing), and the status is set last: from then on
    the service writes nothing to it (CampaignRoster.log_event)."""
    svc = roster(conn)
    camp = _open(svc, actor_id, campaign_id)
    player = current().campaign_player_role
    with svc.transaction():
        names = released(conn, campaign_id)
        key = current().texts.campaign_end_reason
        reason = render(key, "en") if key else None
        for user_id, status in conn.execute(
                "SELECT user_id, status FROM campaign_people WHERE campaign_id=? AND role=? AND status IN "
                "('active', 'invited', 'requested') ORDER BY utc_epoch(updated_at) NULLS LAST, user_id",
                (int(campaign_id), player)
        ).fetchall():
            if status == "active":
                svc._leave(campaign_id, user_id, actor_id, ek.REMOVE, reason)
            else:
                svc._set_member(campaign_id, user_id, player, "removed")
                svc.log_event(campaign_id, actor_id, CLOSED_EVENT, field="status", old=status, new=str(user_id))
        channels = campaigns.channels(conn, campaign_id)
        for ch in channels:
            campaigns.unlink(conn, campaign_id, ch)
            svc.log_event(campaign_id, actor_id, ek.CHANNEL_UNLINK, old=str(ch))
        svc.log_event(campaign_id, actor_id, END_EVENT, field="status", old="active", new="archived")
        campaigns.archive(conn, campaign_id)
        questions.end_campaign(conn, campaign_id)
    return camp, names, channels


def ended_here(conn, channel):
    """Was the last unlink here part of ending that campaign? Ignore earlier links and manual unlinks."""
    row = conn.execute(
        "SELECT campaign_id, request FROM events WHERE kind=? AND json_extract(lines,'$[0].old')=? "
        "ORDER BY event_id DESC LIMIT 1", (ek.CHANNEL_UNLINK, str(channel))).fetchone()
    if row and conn.execute("SELECT 1 FROM events WHERE campaign_id=? AND request=? AND kind=?",
                            (*row, END_EVENT)).fetchone():
        return row[0]


def name_taken(conn: sqlite3.Connection, campaign_id: int, name: str, guild_id: Optional[object]) -> bool:
    """Another active campaign of the same server (a channel linked in a server this campaign has a
    channel in, or the server the command came from) already has this name (letter case aside)."""
    guilds = {str(r[0]) for r in conn.execute("SELECT DISTINCT guild_id FROM campaign_links WHERE campaign_id=? AND "
                                              "guild_id IS NOT NULL", (int(campaign_id),))}
    if guild_id is not None:
        guilds.add(str(guild_id))
    if not guilds:
        return False
    marks = ",".join("?" for _ in guilds)
    return conn.execute(
        f"SELECT 1 FROM campaign_records c JOIN campaign_links ch ON ch.campaign_id = c.campaign_id WHERE c.status='active' "
        f"AND c.campaign_id<>? AND lower(c.name)=lower(?) AND ch.guild_id IN ({marks}) LIMIT 1",
        (int(campaign_id), name, *sorted(guilds))).fetchone() is not None


def rename(conn: sqlite3.Connection, actor_id: object, campaign_id: int, name: object,
           guild_id: Optional[object] = None) -> Tuple[str, Campaign]:
    """A new name, under the rule /campaign create's name follows: (the old name, the campaign as it is now)."""
    svc = roster(conn)
    camp = _open(svc, actor_id, campaign_id)
    clean = " ".join(str(name or "").split())
    if not clean or len(clean) > NAME_MAX_LEN:
        raise ValidationError(Msg(refusals.key("campaign_name_invalid"), max=NAME_MAX_LEN))
    if clean == camp.name:
        raise InvalidState(Msg(refusals.key("campaign_same_name"), campaign=display_name(camp.name)))
    if name_taken(conn, campaign_id, clean, guild_id):
        raise InvalidState(Msg(refusals.key("campaign_name_taken"), name=display_name(clean)))
    with svc.transaction():
        campaigns.rename(conn, campaign_id, clean)
        svc.log_event(campaign_id, actor_id, RENAME_EVENT, field="name", old=camp.name, new=clean)
    return camp.name, svc.campaign(campaign_id)


__all__ = ["CLOSED_EVENT", "END_EVENT", "closing", "RENAME_EVENT", "check_end", "end", "ended_here", "released", "rename"]
