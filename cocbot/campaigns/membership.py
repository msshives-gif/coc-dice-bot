"""Campaign roles, active membership, participation and the revision checks used by stored questions."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Optional

from cocbot import event_kinds as ek
from cocbot.coc import GAME
from cocbot.characters.models import Investigator
from cocbot.characters.service import InvestigatorService
from cocbot.db import repo_investigators as repo
from engine.storage import campaigns
from engine.errors import NotFound
from engine.table import campaigns as shared
from engine.table.campaigns import Campaign, Forbidden, Member
from engine.text.i18n import Msg


ROLE_KEEPER, ROLE_ASSISTANT, ROLE_PLAYER = "keeper", "assistant", "player"
# The stored roles of a Keeper and an assistant: the game's gm roles, which engine/table/audience.py reads.
KEEPER_ROLES = GAME.gm_roles


def was_posted(conn, campaign_id, roll_id) -> bool:
    """Post it leaves the original roll private. Only a successful send has this campaign receipt."""
    return conn.execute("SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=? AND campaign_id=?",
                        (ek.CONCEALED_POST, roll_id, campaign_id)).fetchone() is not None


def roll_access(conn, campaign, roll, roller, viewer, visibility="private"):
    """Return the publication state for this reader. Callers still gate campaign and personal screens."""
    if visibility == "public" or was_posted(conn, campaign, roll):
        return "public"
    if roller == str(viewer):
        return "private"
    # Only actual concealed checks get this exception. Legacy private player rolls stay separate.
    primary = campaigns.role(conn, campaign, viewer) == ROLE_KEEPER and campaigns.record(conn, campaign)[3] == str(viewer)
    if primary and conn.execute("SELECT 1 FROM campaign_events WHERE campaign_id=? AND kind=? AND ref_id=?",
                                (campaign, ek.CONCEALED_ROLL, roll)).fetchone():
        return "private"
    return None


@dataclass(frozen=True)
class Participant(shared.Participant):
    hp: Optional[int]
    mp: Optional[int]
    san: Optional[int]
    luck: Optional[int]

    @property
    def investigator_id(self) -> int:
        return self.character_id


def participant(tx, cast: shared.Participant) -> Optional[Participant]:
    """The four current values come from the same sheet in and out of a campaign."""
    row = tx.execute("SELECT hp_current, mp_current, san_current, luck FROM investigators "
                     "WHERE investigator_id=?", (cast.character_id,)).fetchone()
    return Participant(cast.campaign_id, cast.character_id, cast.user_id, cast.status, *row) if row else None


def campaign_view(inv: Investigator, p: Participant) -> Investigator:
    """The investigator as seen inside a campaign: the same investigator (one set of values, migration 108)."""
    return inv


class Membership(shared.Membership):
    """Add this game's sheet access, question revisions."""

    require_keeper = shared.Membership.require_gm

    def __init__(self, conn: sqlite3.Connection) -> None:
        super().__init__(conn)
        self.investigators = InvestigatorService(conn)

    def membership_revision(self, campaign_id, user_id, *, request=False):
        """An older snapshot without a revision is valid only for the first request or membership."""
        if request:
            where, args = "actor_user_id=? AND kind=?", (str(user_id), ek.REQUEST)
        else:
            where, args = "new_value=? AND kind IN (?,?)", (str(user_id), ek.JOIN, ek.ASSISTANT_ADD)
        rows = self.conn.execute(f"SELECT event_id FROM campaign_events WHERE campaign_id=? AND {where} "
                                 "ORDER BY event_id DESC LIMIT 2", (campaign_id, *args)).fetchall()
        return rows[0][0] if len(rows) == 2 else None

    def _view(self, p: Participant) -> Investigator:
        inv = repo.get(self.conn, p.investigator_id)
        if inv is None:   # pragma: no cover - FK cascade removes participants of deleted investigators
            raise NotFound(Msg("campaign_not_found"))
        return campaign_view(inv, p)
