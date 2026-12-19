"""Sweep K: a campaign renamed, or ended (archived), by its primary Keeper (docs/CAMPAIGNS.md section 1).

Ending a campaign sets its status to archived (the column migration 013 made): every reader that asks for an active
campaign then passes it by, so its investigators are free to join another (one campaign at a time counts active
campaigns only), and nothing more can be written to it. Its channels are unlinked (each logged as an unlink), so a new
campaign can take them; its members, participants, rules and history stay as they were, readable with
`/keeper panel campaign:<id>`. There is no way back from the bot (a known limit, docs/PULP.md section 7).
"""
from __future__ import annotations

import sqlite3
from typing import List, Tuple

from cocbot.campaigns.service import NAME_MAX_LEN, ROLE_KEEPER, Campaign, CampaignService
from cocbot.characters.service import InvalidState, ValidationError
from cocbot.i18n import Msg

RENAME_EVENT, END_EVENT = "sw_k_rename", "sw_k_end"


def _open(svc: CampaignService, actor_id: object, campaign_id: int) -> Campaign:
    camp, _ = svc._require(campaign_id, actor_id, (ROLE_KEEPER,))
    if camp.status != "active":
        raise InvalidState(Msg("sw_k_already_ended", campaign=camp.name))
    return camp


def released(conn: sqlite3.Connection, campaign_id: int) -> List[str]:
    """The names of the investigators an end would release (the active participants)."""
    return [r[0] for r in conn.execute(
        "SELECT i.name FROM campaign_investigators ci JOIN investigators i ON i.investigator_id = ci.investigator_id "
        "WHERE ci.campaign_id=? AND ci.status='active' ORDER BY ci.joined_at", (int(campaign_id),))]


def check_end(conn: sqlite3.Connection, actor_id: object, campaign_id: int) -> Tuple[Campaign, List[str]]:
    """Before the confirmation: the campaign (primary Keeper, still active) and who it would release."""
    camp = _open(CampaignService(conn), actor_id, campaign_id)
    return camp, released(conn, campaign_id)


def end(conn: sqlite3.Connection, actor_id: object, campaign_id: int) -> Tuple[Campaign, List[str], List[str]]:
    """Archive the campaign: (the campaign, the investigators released, the channels unlinked)."""
    svc = CampaignService(conn)
    camp = _open(svc, actor_id, campaign_id)
    with svc._tx():
        names = released(conn, campaign_id)
        channels = [r[0] for r in conn.execute("SELECT channel_id FROM campaign_channels WHERE campaign_id=? "
                                                "ORDER BY added_at, rowid", (int(campaign_id),))]
        for ch in channels:
            conn.execute("DELETE FROM campaign_channels WHERE channel_id=? AND campaign_id=?", (ch, int(campaign_id)))
            svc._log(campaign_id, actor_id, "channel_unlink", old=str(ch))
        conn.execute("UPDATE campaigns SET status='archived' WHERE campaign_id=?", (int(campaign_id),))
        svc._log(campaign_id, actor_id, END_EVENT, field="status", old="active", new="archived")
    return camp, names, channels


def rename(conn: sqlite3.Connection, actor_id: object, campaign_id: int, name: object) -> Tuple[str, Campaign]:
    """A new name, under the rule /campaign create's name follows: (the old name, the campaign as it is now)."""
    svc = CampaignService(conn)
    camp = _open(svc, actor_id, campaign_id)
    clean = " ".join(str(name or "").split())
    if not clean or len(clean) > NAME_MAX_LEN:
        raise ValidationError(Msg("campaign_name_invalid", max=NAME_MAX_LEN))
    if clean == camp.name:
        raise InvalidState(Msg("sw_k_rename_same", campaign=camp.name))
    with svc._tx():
        conn.execute("UPDATE campaigns SET name=? WHERE campaign_id=?", (clean, int(campaign_id)))
        svc._log(campaign_id, actor_id, RENAME_EVENT, field="name", old=camp.name, new=clean)
    return camp.name, svc._campaign(campaign_id)


__all__ = ["END_EVENT", "RENAME_EVENT", "check_end", "end", "released", "rename"]
