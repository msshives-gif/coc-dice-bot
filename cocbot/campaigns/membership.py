"""Campaign roles, active membership, participation and the revision checks used by stored questions."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from cocbot import event_kinds as ek
from cocbot.coc import GAME
from cocbot.characters.models import Investigator
from cocbot.characters.service import InvestigatorService
from cocbot.db import repo_investigators as repo
from engine.storage import campaigns
from engine.errors import CharacterError, InvalidState, NotFound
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


class Forbidden(CharacterError):
    """The user is in the campaign but their role does not allow this action."""


@dataclass(frozen=True)
class Campaign:
    id: int
    name: str
    status: str
    created_by: str
    created_at: str


@dataclass(frozen=True)
class Member:
    campaign_id: int
    user_id: str
    role: str
    status: str
    invited_by: Optional[str]
    pending_investigator_id: Optional[int]


@dataclass(frozen=True)
class Participant:
    campaign_id: int
    investigator_id: int
    user_id: str
    status: str
    hp: Optional[int]
    mp: Optional[int]
    san: Optional[int]
    luck: Optional[int]


def campaign_view(inv: Investigator, p: Participant) -> Investigator:
    """The investigator as seen inside a campaign: the same investigator (one set of values, migration 108)."""
    return inv


class Membership:
    """Read membership on the supplied connection. No subclass methods are needed."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.investigators = InvestigatorService(conn)

    # --- lookups -----------------------------------------------------------------------
    def _campaign(self, campaign_id: int) -> Optional[Campaign]:
        r = campaigns.record(self.conn, campaign_id)
        return Campaign(int(r[0]), r[1], r[2], r[3], r[4]) if r else None

    def _member(self, campaign_id: int, user_id: object) -> Optional[Member]:
        r = campaigns.person(self.conn, campaign_id, user_id)
        return Member(int(r[0]), r[1], r[2], r[3], r[4], r[5]) if r else None

    def role_of(self, campaign_id: int, user_id: object) -> Optional[str]:
        return campaigns.role(self.conn, campaign_id, user_id)

    def _require(self, campaign_id: int, actor_id: object, roles: Sequence[str],
                 read: bool = False) -> Tuple[Campaign, Member]:
        """The campaign and the actor's active membership in one of the roles. An ended (archived)
        campaign refuses in words anyone who was ever a member of it, unless this is a read (its history, its rules,
        the campaign looked up by number)."""
        camp = self._campaign(campaign_id)
        m = self._member(campaign_id, actor_id) if camp else None
        if camp is not None and m is not None and camp.status != "active" and not read:
            raise InvalidState(Msg("fx13k_ended", campaign=camp.name))
        if camp is None or m is None or m.status != "active":
            raise NotFound(Msg("campaign_not_found"))
        if m.role not in roles:
            raise Forbidden(Msg("keeper_only" if ROLE_ASSISTANT in roles else "primary_keeper_only"))
        return camp, m

    def _participant(self, campaign_id: int, investigator_id: int) -> Optional[Participant]:
        r = self.conn.execute(
            "SELECT ci.campaign_id, ci.investigator_id, ci.user_id, ci.status, i.hp_current, i.mp_current, "
            "i.san_current, i.luck FROM campaign_investigators ci JOIN investigators i "
            "ON i.investigator_id = ci.investigator_id "
            "WHERE ci.campaign_id=? AND ci.investigator_id=?", (int(campaign_id), int(investigator_id))).fetchone()
        return Participant(int(r[0]), int(r[1]), r[2], r[3], r[4], r[5], r[6], r[7]) if r else None

    def _active_participant_of_user(self, campaign_id: int, user_id: object) -> Optional[Participant]:
        r = self.conn.execute(
            "SELECT investigator_id FROM campaign_investigators WHERE campaign_id=? AND user_id=? "
            "AND status='active'", (int(campaign_id), str(user_id))).fetchone()
        return self._participant(campaign_id, int(r[0])) if r else None

    def playing_elsewhere(self, investigator_id: int, campaign_id: int) -> Optional[Campaign]:
        """Another active campaign the investigator is an active participant of (one campaign at a time)."""
        r = self.conn.execute(
            "SELECT c.campaign_id FROM campaign_investigators ci JOIN campaigns c ON c.campaign_id = ci.campaign_id "
            "WHERE ci.investigator_id=? AND ci.status='active' AND c.status='active' AND c.campaign_id<>? "
            "ORDER BY utc_epoch(ci.updated_at) DESC, c.campaign_id LIMIT 1", (int(investigator_id), int(campaign_id))).fetchone()
        return self._campaign(int(r[0])) if r else None

    def _one_campaign_gate(self, campaign_id: int, inv: Investigator, named: bool = True) -> None:
        other = self.playing_elsewhere(inv.id, campaign_id)
        if other is not None and not named:     # a Keeper approving is not told the other's name
            raise InvalidState(Msg("un_join_other_campaign_unnamed", name=inv.name))
        if other is not None:
            raise InvalidState(Msg("un_join_other_campaign", name=inv.name, campaign=other.name))

    def get(self, actor_id: object, campaign_id: int) -> Tuple[Campaign, Member]:
        """Campaign + the actor's membership (any active role); an ended campaign too (a read)."""
        return self._require(campaign_id, actor_id, (ROLE_KEEPER, ROLE_ASSISTANT, ROLE_PLAYER), read=True)

    def list_for(self, actor_id: object, roles: Sequence[str] = (ROLE_KEEPER, ROLE_ASSISTANT, ROLE_PLAYER)
                 ) -> List[Tuple[Campaign, str]]:
        marks = ",".join("?" for _ in roles)
        rows = self.conn.execute(
            f"SELECT c.campaign_id, m.role FROM campaigns c JOIN campaign_people m ON m.campaign_id=c.campaign_id "
            f"WHERE m.user_id=? AND m.status='active' AND c.status='active' AND m.role IN ({marks}) "
            f"ORDER BY lower(c.name), m.rowid", (str(actor_id), *roles)).fetchall()
        return [(self._campaign(int(r[0])), r[1]) for r in rows]  # type: ignore[misc]

    def membership_revision(self, campaign_id, user_id, *, request=False):
        """An older snapshot without a revision is valid only for the first request or membership."""
        if request:
            where, args = "actor_user_id=? AND kind=?", (str(user_id), ek.REQUEST)
        else:
            where, args = "new_value=? AND kind IN (?,?)", (str(user_id), ek.JOIN, ek.ASSISTANT_ADD)
        rows = self.conn.execute(f"SELECT event_id FROM campaign_events WHERE campaign_id=? AND {where} "
                                 "ORDER BY event_id DESC LIMIT 2", (campaign_id, *args)).fetchall()
        return rows[0][0] if len(rows) == 2 else None

    def members(self, actor_id: object, campaign_id: int) -> List[Member]:
        self._require(campaign_id, actor_id, KEEPER_ROLES)
        rows = self.conn.execute("SELECT user_id FROM campaign_members WHERE campaign_id=? AND status='active' "
                                 "ORDER BY role, utc_epoch(updated_at) NULLS LAST, user_id", (int(campaign_id),)).fetchall()
        return [self._member(campaign_id, r[0]) for r in rows]  # type: ignore[misc]

    # --- roster and campaign state -------------------------------------------------------
    def _view(self, p: Participant) -> Investigator:
        inv = repo.get(self.conn, p.investigator_id)
        if inv is None:   # pragma: no cover - FK cascade removes participants of deleted investigators
            raise NotFound(Msg("campaign_not_found"))
        return campaign_view(inv, p)

    def participations(self, investigator_id: int) -> List[Campaign]:
        rows = self.conn.execute("SELECT campaign_id FROM campaign_investigators WHERE investigator_id=? "
                                 "AND status='active' ORDER BY campaign_id", (int(investigator_id),)).fetchall()
        return [self._campaign(int(r[0])) for r in rows]  # type: ignore[misc]

    def active_participants(self, campaign_id: int) -> List[Participant]:
        """Internal read: active participants in join order (callers have already authorized)."""
        rows = self.conn.execute("SELECT investigator_id FROM campaign_investigators WHERE campaign_id=? "
                                 "AND status='active' ORDER BY utc_epoch(joined_at) NULLS LAST, investigator_id", (int(campaign_id),)).fetchall()
        return [self._participant(campaign_id, int(r[0])) for r in rows]  # type: ignore[misc]

    def require_keeper(self, actor_id: object, campaign_id: int) -> Campaign:
        """The campaign, if ``actor_id`` is one of its active Keepers (primary or assistant)."""
        return self._require(campaign_id, actor_id, KEEPER_ROLES)[0]
