"""A campaign renamed, or ended (archived), by its primary Keeper (docs/CAMPAIGNS.md section 1).

Ending a campaign sets its status to archived (the column migration 013 made): every reader that asks for an active
campaign then passes it by, and nothing more can be written to it (CampaignRoster refuses every write in
words). Its players' memberships end as a Keeper's remove ends them, so its investigators are free to join another;
its pending requests and invitations are closed; its channels are unlinked (each logged), so a new campaign can take
them; its Keepers, rules and history stay, readable with
`/keeper panel campaign:<id>`. There is no way back from the bot (a known limit, docs/PULP.md section 7).
"""
from __future__ import annotations

import sqlite3
from typing import List, Optional, Tuple

from cocbot import event_kinds as ek
from cocbot.event_kinds import (
    CAMPAIGN_RENAMED as RENAME_EVENT,
    CAMPAIGN_ENDED as END_EVENT,
    MEMBERSHIP_CLOSED_BY_END as CLOSED_EVENT,
)
from cocbot.campaigns.membership import ROLE_KEEPER, ROLE_PLAYER, Campaign
from cocbot.campaigns.roster import NAME_MAX_LEN, CampaignRoster
from engine.errors import InvalidState, ValidationError
from engine.text.i18n import Msg, render


def _open(svc: CampaignRoster, actor_id: object, campaign_id: int) -> Campaign:
    camp, _ = svc._require(campaign_id, actor_id, (ROLE_KEEPER,))
    if camp.status != "active":
        raise InvalidState(Msg("sw_k_already_ended", campaign=camp.name))
    return camp


def released(conn: sqlite3.Connection, campaign_id: int) -> List[str]:
    """The names of the investigators an end would release (the active participants)."""
    return [r[0] for r in conn.execute(
        "SELECT i.name FROM campaign_investigators ci JOIN investigators i ON i.investigator_id = ci.investigator_id "
        "WHERE ci.campaign_id=? AND ci.status='active' ORDER BY utc_epoch(ci.joined_at) NULLS LAST, ci.user_id",
        (int(campaign_id),))]


def closing(conn: sqlite3.Connection, campaign_id: int) -> int:
    """How many pending requests and invitations an end would close."""
    return int(conn.execute("SELECT COUNT(*) FROM campaign_members WHERE campaign_id=? AND role=? AND status IN "
                            "('invited', 'requested')", (int(campaign_id), ROLE_PLAYER)).fetchone()[0])


def check_end(conn: sqlite3.Connection, actor_id: object, campaign_id: int) -> Tuple[Campaign, List[str]]:
    """Before the confirmation: the campaign (primary Keeper, still active) and who it would release."""
    camp = _open(CampaignRoster(conn), actor_id, campaign_id)
    return camp, released(conn, campaign_id)


def end(conn: sqlite3.Connection, actor_id: object, campaign_id: int) -> Tuple[Campaign, List[str], List[str]]:
    """Archive the campaign: (the campaign, the investigators released, the channels unlinked).
    Every player's membership ends as a Keeper's remove ends it (logged, the participation left), every pending
    request and invitation is closed (logged, counted beforehand by closing), and the status is set last: from then on
    the service writes nothing to it (CampaignRoster._log)."""
    svc = CampaignRoster(conn)
    camp = _open(svc, actor_id, campaign_id)
    with svc._tx():
        names = released(conn, campaign_id)
        reason = render("fx13k_end_reason", "en")
        for user_id, status in conn.execute(
                "SELECT user_id, status FROM campaign_members WHERE campaign_id=? AND role=? AND status IN "
                "('active', 'invited', 'requested') ORDER BY utc_epoch(updated_at) NULLS LAST, user_id", (int(campaign_id), ROLE_PLAYER)
        ).fetchall():
            if status == "active":
                svc._leave(campaign_id, user_id, actor_id, ek.REMOVE, reason)
            else:
                svc._set_member(campaign_id, user_id, ROLE_PLAYER, "removed")
                svc._log(campaign_id, actor_id, CLOSED_EVENT, field="status", old=status, new=str(user_id))
        channels = [r[0] for r in conn.execute("SELECT channel_id FROM campaign_channels WHERE campaign_id=? "
                                                "ORDER BY utc_epoch(added_at) NULLS LAST, rowid", (int(campaign_id),))]
        for ch in channels:
            conn.execute("DELETE FROM campaign_channels WHERE channel_id=? AND campaign_id=?", (ch, int(campaign_id)))
            svc._log(campaign_id, actor_id, ek.CHANNEL_UNLINK, old=str(ch))
        svc._log(campaign_id, actor_id, END_EVENT, field="status", old="active", new="archived")
        conn.execute("UPDATE campaigns SET status='archived' WHERE campaign_id=?", (int(campaign_id),))
        conn.execute("UPDATE questions SET status='stale', answer='campaign.end', ended_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                     "WHERE campaign_id=? AND status='open' AND question_id IS NOT ?",
                     (int(campaign_id), getattr(conn, "answering_id", None)))
    return camp, names, channels


def _name_taken(conn: sqlite3.Connection, campaign_id: int, name: str, guild_id: Optional[object]) -> bool:
    """Another active campaign of the same server (a channel linked in a server this campaign has a
    channel in, or the server the command came from) already has this name (letter case aside)."""
    guilds = {str(r[0]) for r in conn.execute("SELECT DISTINCT guild_id FROM campaign_channels WHERE campaign_id=? AND "
                                              "guild_id IS NOT NULL", (int(campaign_id),))}
    if guild_id is not None:
        guilds.add(str(guild_id))
    if not guilds:
        return False
    marks = ",".join("?" for _ in guilds)
    return conn.execute(
        f"SELECT 1 FROM campaigns c JOIN campaign_channels ch ON ch.campaign_id = c.campaign_id WHERE c.status='active' "
        f"AND c.campaign_id<>? AND lower(c.name)=lower(?) AND ch.guild_id IN ({marks}) LIMIT 1",
        (int(campaign_id), name, *sorted(guilds))).fetchone() is not None


def rename(conn: sqlite3.Connection, actor_id: object, campaign_id: int, name: object,
           guild_id: Optional[object] = None) -> Tuple[str, Campaign]:
    """A new name, under the rule /campaign create's name follows: (the old name, the campaign as it is now)."""
    svc = CampaignRoster(conn)
    camp = _open(svc, actor_id, campaign_id)
    clean = " ".join(str(name or "").split())
    if not clean or len(clean) > NAME_MAX_LEN:
        raise ValidationError(Msg("campaign_name_invalid", max=NAME_MAX_LEN))
    if clean == camp.name:
        raise InvalidState(Msg("sw_k_rename_same", campaign=camp.name))
    if _name_taken(conn, campaign_id, clean, guild_id):
        raise InvalidState(Msg("fx13k_name_taken", name=clean))
    with svc._tx():
        conn.execute("UPDATE campaigns SET name=? WHERE campaign_id=?", (clean, int(campaign_id)))
        svc._log(campaign_id, actor_id, RENAME_EVENT, field="name", old=camp.name, new=clean)
    return camp.name, svc._campaign(campaign_id)


__all__ = ["CLOSED_EVENT", "END_EVENT", "closing", "RENAME_EVENT", "check_end", "end", "released", "rename"]
