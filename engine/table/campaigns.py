"""Campaign membership, selection and the standing of posts on the caller's connection."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from engine.errors import CharacterError, InvalidState, NotFound
from engine.launch import current
from engine.storage import campaigns
from engine.storage.channel_links import linked_channel
from engine.table import audience, campaign_events as ek, contracts
from engine.table.contracts import Reader
from engine.text import refusals
from engine.text.post_text import display_name
from engine.text.i18n import Msg


class Forbidden(CharacterError):
    """The member's role does not allow this action."""


def _gm_required(roles):
    primary = current().campaign_gm_role
    allows_deputy = any(role != primary and role in roles for role in audience.gm_roles())
    return Forbidden(refusals.message("campaign_gm" if allows_deputy else "campaign_primary_gm"))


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
    invited_by: str | None
    pending_character_id: int | None


@dataclass(frozen=True)
class Participant:
    campaign_id: int
    character_id: int
    user_id: str
    status: str


def campaign_participant(tx: Reader, participant: Participant) -> Participant | None:
    """A game can extend a cast record with sheet values, or return None for a missing sheet."""
    if current().campaign_participant is None:
        return participant
    return contracts._read("campaign_participant", tx, participant)


class Membership:
    """Read current records, including changes already made in this transaction."""

    def __init__(self, conn: Reader) -> None:
        self.conn = conn

    def campaign(self, campaign_id: int) -> Campaign | None:
        row = campaigns.record(self.conn, campaign_id)
        return Campaign(*row) if row else None

    def member(self, campaign_id: int, user_id: object) -> Member | None:
        row = campaigns.person(self.conn, campaign_id, user_id)
        return Member(*row) if row else None

    def membership_revision(self, campaign_id, user_id, *, request=False):
        """An older snapshot without a revision is valid only for the first request or membership."""
        if request:
            where, args = "actor=? AND kind=?", (str(user_id), ek.REQUEST)
        else:
            where = "CAST(json_extract(lines,'$[0].new') AS TEXT)=? AND kind IN (?,?, 'sheet.transfer')"
            args = (str(user_id), ek.JOIN, ek.ASSISTANT_ADD)
        rows = self.conn.execute(f"SELECT event_id FROM events WHERE campaign_id=? AND {where} "
                                 "ORDER BY event_id DESC LIMIT 2", (campaign_id, *args)).fetchall()
        return rows[0][0] if len(rows) == 2 else None

    def role_of(self, campaign_id: int, user_id: object) -> str | None:
        """The person's active role, independent of the campaign's status."""
        return campaigns.role(self.conn, campaign_id, user_id)

    def request_approved(self, campaign, user, character, revision):
        """A GM joined this character on that request. A later invitation or replacement is not approval."""
        # First requests have no revision in stored questions.
        if revision is None:
            revision, = self.conn.execute("SELECT min(event_id) FROM events WHERE campaign_id=? AND actor=? AND kind=?",
                                          (campaign, str(user), ek.REQUEST)).fetchone()
        row = self.conn.execute(
            "SELECT kind, actor, character_id FROM events WHERE campaign_id=? AND event_id>? AND "
            "((kind=? AND actor=?) OR (kind IN (?,?,?) AND json_extract(lines,'$[0].new')=?)) "
            "ORDER BY event_id LIMIT 1",
            (campaign, revision, ek.REQUEST, str(user), ek.JOIN, ek.DENY, ek.INVITE, str(user))).fetchone()
        return row is not None and row[0] == ek.JOIN and row[1] != str(user) and row[2] == character

    def require_role(self, campaign_id: int, actor_id: object, roles: Sequence[str],
                     read: bool = False) -> tuple[Campaign, Member]:
        """A former member may learn that the campaign ended. Hide its existence from outsiders."""
        camp = self.campaign(campaign_id)
        member = self.member(campaign_id, actor_id) if camp else None
        if camp is None or member is None:
            raise NotFound(refusals.message("campaign_missing"))
        if camp.status != "active" and not read:
            raise InvalidState(Msg(refusals.key("ended"), campaign=display_name(camp.name)))
        if member.status != "active":
            raise NotFound(refusals.message("campaign_missing"))
        if member.role not in roles:
            raise _gm_required(roles)
        return camp, member

    def get(self, actor_id: object, campaign_id: int) -> tuple[Campaign, Member]:
        """An active member can still read an archived campaign."""
        return self.require_role(campaign_id, actor_id, tuple(current().roles), read=True)

    def require_gm(self, actor_id: object, campaign_id: int) -> Campaign:
        return self.require_role(campaign_id, actor_id, audience.gm_roles())[0]

    def list_for(self, actor_id: object, roles: Sequence[str] | None = None, *,
                 statuses=("active",)) -> list[tuple[Campaign, str]]:
        if roles is None:
            roles = tuple(current().roles)
        marks = ",".join("?" for _ in roles)
        states = ",".join("?" for _ in statuses)
        rows = self.conn.execute(
            "SELECT c.campaign_id, c.name, c.status, c.created_by, c.created_at, m.role "
            "FROM campaign_records c JOIN campaign_people m USING(campaign_id) "
            f"WHERE m.user_id=? AND m.status IN ({states}) AND c.status='active' AND m.role IN ({marks}) "
            "ORDER BY lower(c.name), m.rowid", (str(actor_id), *statuses, *roles))
        return [(Campaign(*row[:5]), row[5]) for row in rows]

    def members(self, actor_id: object, campaign_id: int) -> list[Member]:
        self.require_gm(actor_id, campaign_id)
        return self._people(campaign_id, "active")

    def pending_members(self, actor_id: object, campaign_id: int) -> list[Member]:
        self.require_role(campaign_id, actor_id, audience.gm_roles(), read=True)
        return self._people(campaign_id, "requested")

    def _people(self, campaign_id: int, status: str) -> list[Member]:
        rows = self.conn.execute(
            "SELECT campaign_id, user_id, role, status, invited_by, pending_character_id "
            "FROM campaign_people WHERE campaign_id=? AND status=? "
            "ORDER BY CASE WHEN status='active' THEN role END, utc_epoch(updated_at) NULLS LAST, user_id",
            (int(campaign_id), status))
        return [Member(*row) for row in rows]

    def participant(self, campaign_id: int, character_id: int) -> Participant | None:
        row = self.conn.execute(
            "SELECT campaign_id, character_id, user_id, status FROM campaign_cast "
            "WHERE campaign_id=? AND character_id=?", (int(campaign_id), int(character_id))).fetchone()
        return campaign_participant(self.conn, Participant(*row)) if row else None

    def seat(self, campaign_id: int, user_id: object) -> Participant | None:
        row = self.conn.execute(
            "SELECT campaign_id, character_id, user_id, status FROM campaign_cast "
            "WHERE campaign_id=? AND user_id=? AND status='active'",
            (int(campaign_id), str(user_id))).fetchone()
        return self._active_cast(row) if row else None

    def _active_cast(self, row) -> Participant:
        """A missing sheet must not silently skip a player in a group action or release."""
        person = campaign_participant(self.conn, Participant(*row))
        if person is None:
            raise NotFound(refusals.message("participant_missing"))
        return person

    def active_participants(self, campaign_id: int, *, roster: bool = False) -> list[Participant]:
        """Caller authorizes. Menus break equal join times by player, other reads by character."""
        tie = "user_id" if roster else "character_id"
        rows = self.conn.execute(
            "SELECT campaign_id, character_id, user_id, status FROM campaign_cast "
            "WHERE campaign_id=? AND status='active' "
            f"ORDER BY utc_epoch(joined_at) NULLS LAST, {tie}", (int(campaign_id),))
        return [self._active_cast(row) for row in rows]

    def participations(self, character_id: int) -> list[Campaign]:
        rows = self.conn.execute(
            "SELECT c.campaign_id, c.name, c.status, c.created_by, c.created_at "
            "FROM campaign_cast p JOIN campaign_records c USING(campaign_id) "
            "WHERE p.character_id=? AND p.status='active' ORDER BY c.campaign_id", (int(character_id),))
        return [Campaign(*row) for row in rows]

    def playing_elsewhere(self, character_id: int, campaign_id: int) -> Campaign | None:
        row = self.conn.execute(
            "SELECT c.campaign_id, c.name, c.status, c.created_by, c.created_at "
            "FROM campaign_cast p JOIN campaign_records c USING(campaign_id) "
            "WHERE p.character_id=? AND p.status='active' AND c.status='active' AND c.campaign_id<>? "
            "ORDER BY utc_epoch(p.updated_at) DESC, c.campaign_id LIMIT 1",
            (int(character_id), int(campaign_id))).fetchone()
        return Campaign(*row) if row else None

    def campaign_for_channel(self, channel_id: object | None, *, parent_id=None) -> Campaign | None:
        row = linked_channel(self.conn, channel_id, parent_id)
        return self.campaign(row[0]) if row else None

    def channels(self, actor_id: object, campaign_id: int) -> list[str]:
        self.get(actor_id, campaign_id)
        return self.linked_channels(campaign_id)

    def linked_channels(self, campaign_id: int) -> list[str]:
        """Links in creation order, without a role check."""
        return campaigns.channels(self.conn, campaign_id)


def is_campaign_number(number: str) -> bool:
    return number.isdecimal() and len(number) <= 19 and int(number) < 2**63


def campaign_reference(value: str | None) -> str | None:
    """Accept the displayed #number. An invalid choice must never select the local campaign by default."""
    if value is None:
        return None
    number = value.strip().removeprefix("#")
    if is_campaign_number(number):
        return number
    return "?"  # the shared resolver's non-numeric refusal


def resolve_campaign(svc: Membership, user_id: object, channel_id: object | None, ref: str | None,
                     roles: Sequence[str], *, linked_refusal=None) -> Campaign:
    """Select a campaign. The action checks its own roles even for an explicit choice."""
    if ref:
        if not str(ref).strip().isdigit():
            raise NotFound(refusals.message("campaign_missing"))
        return svc.get(user_id, int(ref))[0]
    here = svc.campaign_for_channel(channel_id)
    if here is not None and svc.role_of(here.id, user_id) in roles:
        return here
    mine = svc.list_for(user_id, roles)
    if here is not None and linked_refusal:
        if mine:
            raise Forbidden(Msg(linked_refusal))
        raise _gm_required(roles)
    if len(mine) == 1:
        return mine[0][0]
    if not mine:
        if here is not None:
            return here  # Let the action give its own refusal.
        raise NotFound(refusals.message("campaign_none"))
    raise NotFound(refusals.message("campaign_choose"))


def _ended(camp: Campaign) -> Msg:
    return Msg(refusals.key("post_ended"), campaign=display_name(camp.name))


def refusal(conn: Reader, campaign_id: int | None, character_id: int | None) -> Msg | None:
    """Recheck a post at press time. The post's own reader handles a missing campaign."""
    if campaign_id is None or character_id is None:
        return None
    camp = Membership(conn).campaign(campaign_id)
    if camp is None:
        return None
    if camp.status != "active":
        return _ended(camp)
    playing = conn.execute("SELECT 1 FROM campaign_cast WHERE campaign_id=? AND character_id=? AND status='active'",
                           (int(campaign_id), int(character_id))).fetchone()
    if playing:
        return None
    row = conn.execute("SELECT name FROM characters WHERE character_id=?", (int(character_id),)).fetchone()
    return Msg(refusals.key("post_left"), name=display_name(row[0]) if row else "?", campaign=display_name(camp.name))


def require(conn: Reader, campaign_id: int | None, character_id: int | None) -> None:
    why = refusal(conn, campaign_id, character_id)
    if why is not None:
        raise InvalidState(why)


def require_active(conn: Reader, campaign_id: int | None) -> None:
    """A post may be scoped to a campaign without naming a character."""
    if campaign_id is not None:
        camp = Membership(conn).campaign(campaign_id)
        if camp is not None and camp.status != "active":
            raise InvalidState(_ended(camp))
