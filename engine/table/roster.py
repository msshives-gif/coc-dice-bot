"""Campaign changes on the caller's connection. Use roster() to get the game's hooks."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from engine.errors import CharacterError, InvalidState, NotFound, StaleScreen, ValidationError
from engine.launch import current
from engine.storage import campaigns, history
from engine.storage.one_tx import one_tx
from engine.table import audience, campaign_events as ek, contracts
from engine.table.campaigns import Campaign, Member, Membership
from engine.text import refusals
from engine.text.post_text import display_name
from engine.text.i18n import Msg

REASON_MAX_LEN = 200
NAME_MAX_LEN = 80
link_guard = None  # Installed only by the universal host. The check and write must stay synchronous.


def cast_delete_refusal(tx, character, *, key):
    """Protect a sheet that still has an active seat at a table."""
    if camp := Membership(tx).playing_elsewhere(character, 0):
        return Msg(key, campaign=display_name(camp.name, markdown=True), id=camp.id)


def join_offers(service, user, channel, *, made_for=None, only_sheet=True):
    """Finish destinations in order. The first game also displays a reason for blocked joins."""
    here = service.campaign_for_channel(channel)
    preferred = service.campaign(made_for) if made_for else None
    if not preferred or preferred.status != "active":
        invited = service.list_for(user, statuses=("invited",))
        preferred = invited[0][0] if len(invited) == 1 and only_sheet else None
    if preferred:
        yield preferred
    if here and (not preferred or here.id != preferred.id):
        yield here


def eligible_joins(tx, user, channel, number):
    """None for a sheet that should not show even a join hint."""
    service = roster(tx)
    if service.playing_elsewhere(number, 0):
        return None
    character = service._character(number)
    if not character or character.owner_user_id != str(user) or not service._available(character, owner=True):
        return None
    count, = tx.execute("SELECT count(*) FROM live_characters WHERE owner=?", (str(user),)).fetchone()
    offers = []
    for camp in join_offers(service, user, channel, only_sheet=count == 1):
        if audience.is_gm(tx, camp.id, user):
            continue
        try:
            service._check_join(camp.id, user, character, named=True)
        except CharacterError:
            continue
        offers.append(camp)
    return offers


def primary_role() -> str:
    role = current().campaign_gm_role
    if role is None:
        raise RuntimeError("Campaign writes need a primary GM role")
    return role


def roster(conn) -> CampaignRoster:
    if current().campaign_roster is None:
        return CampaignRoster(conn)
    return contracts._function("campaign_roster")(conn)


@dataclass(frozen=True)
class Character:
    id: int
    owner_user_id: str
    name: str
    revision: int


class CampaignRoster(Membership):
    """Manage people, links and History. Games may extend the steps that concern their sheets and settings."""

    membership_changes_sheet = True

    def log_event(self, campaign_id: int, actor_id: object, kind: str, character_id: Optional[int] = None,
                  field: Optional[str] = None, old: object = None, new: object = None, reason: Optional[str] = None,
                  ref_id: Optional[int] = None, reverts: Optional[int] = None) -> int:
        campaign = self.campaign(campaign_id)
        if campaign is not None and campaign.status != "active":
            raise InvalidState(Msg(refusals.key("ended"), campaign=display_name(campaign.name)))
        return history.append_change(self.conn, campaign_id, character_id, actor_id, kind, field, old, new,
                                     reason, ref_id, reverts)

    @staticmethod
    def clean_reason(reason: Optional[object]) -> Optional[str]:
        if reason is None:
            return None
        text = " ".join(str(reason).split())
        if len(text) > REASON_MAX_LEN:
            raise ValidationError(Msg(refusals.key("reason_too_long"), max=REASON_MAX_LEN))
        return text or None

    def transaction(self):
        return one_tx(self.conn)

    # --- campaigns ---------------------------------------------------------------------
    def create(self, actor_id: object, name: object, channel_id: Optional[object] = None,
               guild_id: Optional[object] = None, *, manage_channels=False) -> Campaign:
        clean = " ".join(str(name or "").split())
        if not clean or len(clean) > NAME_MAX_LEN:
            raise ValidationError(Msg(refusals.key("campaign_name_invalid"), max=NAME_MAX_LEN))
        if channel_id is not None:
            self._check_channel_free(channel_id)
        first = self._first_settings()
        with self.transaction():
            cid = campaigns.create(self.conn, clean, actor_id)
            campaigns.set_person(self.conn, cid, actor_id, primary_role(), "active")
            if first is not None:
                campaigns.save_settings(self.conn, cid, 1, first.to_json(), actor_id)
            self.log_event(cid, actor_id, ek.CREATED, new=clean)
            self._started(cid, actor_id)
            if channel_id is not None:
                self._link(cid, actor_id, channel_id, guild_id, manage_channels=manage_channels, creating=True)
        return self.campaign(cid)

    def _first_settings(self):
        return None

    def _started(self, campaign_id, actor_id):
        """Record any opening effects after creation, before a channel is linked."""

    def _check_channel_free(self, channel_id: object, campaign_id: Optional[int] = None) -> None:
        # a link an ended campaign still holds (none since the end unlinks them) does not hold the
        # channel; _link drops it
        r = campaigns.linked(self.conn, channel_id)
        if r and int(r[0]) != campaign_id:
            raise InvalidState(refusals.message("channel_taken"))

    def _link(self, campaign_id: int, actor_id: object, channel_id: object, guild_id: Optional[object],
              parent_id=None, *, manage_channels=False, creating=False) -> None:
        if link_guard:
            link_guard(current().key, guild_id, channel_id, parent_id, self.conn, manage_channels, creating=creating)
        campaigns.link(self.conn, campaign_id, channel_id, guild_id, actor_id)
        self.log_event(campaign_id, actor_id, ek.CHANNEL_LINK, new=str(channel_id))

    def link_channel(self, actor_id: object, campaign_id: int, channel_id: object,
                     guild_id: Optional[object] = None, *, parent_id=None, manage_channels=False) -> bool:
        self.require_role(campaign_id, actor_id, (primary_role(),))
        self._check_channel_free(channel_id, int(campaign_id))
        if str(channel_id) in self.channels(actor_id, campaign_id):
            return False
        with self.transaction():
            self._link(campaign_id, actor_id, channel_id, guild_id, parent_id, manage_channels=manage_channels)
        return True

    def unlink_channel(self, actor_id: object, campaign_id: int, channel_id: object) -> None:
        self.require_role(campaign_id, actor_id, (primary_role(),))
        with self.transaction():
            n = campaigns.unlink(self.conn, campaign_id, channel_id)
            if not n:
                raise NotFound(refusals.message("channel_not_linked"))
            self.log_event(campaign_id, actor_id, ek.CHANNEL_UNLINK, old=str(channel_id))

    # --- membership ----------------------------------------------------------------------
    def _set_member(self, campaign_id: int, user_id: object, role: str, status: str,
                    invited_by: Optional[object] = None, pending: Optional[int] = None) -> None:
        campaigns.set_person(self.conn, campaign_id, user_id, role, status, invited_by, pending)

    def invite(self, actor_id: object, campaign_id: int, user_id: object) -> str:
        """Invite a player, or approve them if they already asked to join. Returns the new status."""
        self.require_role(campaign_id, actor_id, audience.gm_roles())
        if str(user_id) == str(actor_id):
            raise InvalidState(refusals.message("cannot_invite_self"))
        m = self.member(campaign_id, user_id)
        if m and m.status == "active":
            raise InvalidState(refusals.message("already_member"))
        if m and m.status == "requested":
            return self.approve(actor_id, campaign_id, user_id)
        with self.transaction():
            self._set_member(campaign_id, user_id, current().campaign_player_role, "invited", invited_by=actor_id)
            self.log_event(campaign_id, actor_id, ek.INVITE, new=str(user_id))
        return "invited"

    def _character(self, character_id):
        row = self.conn.execute("SELECT character_id, owner, name, revision FROM live_characters WHERE character_id=?",
                                (int(character_id),)).fetchone()
        return Character(*row) if row else None

    def sheet_name(self, character_id: int) -> str | None:
        """Name for confirmation terms, or None if the game's sheet is missing."""
        row = self.conn.execute("SELECT name FROM characters WHERE character_id=?", (character_id,)).fetchone()
        return row[0] if row else None

    def pending(self, actor_id: object, campaign_id: int) -> list[tuple[Member, object | None]]:
        return [(m, self._character(m.pending_character_id) if m.pending_character_id else None)
                for m in self.pending_members(actor_id, campaign_id)]

    def _owned(self, actor_id, character_id, expect_rev):
        character = self._character(character_id)
        if character is None or character.owner_user_id != str(actor_id):
            raise NotFound(refusals.message("campaign_unavailable"))
        self._check_revision(character, expect_rev)
        return character

    def _check_revision(self, character, expect_rev):
        if expect_rev is not None and character.revision != int(expect_rev):
            raise StaleScreen(character.id, int(expect_rev), character.revision)

    def find(self, user, ref):
        """Resolve a numbered join option to an eligible sheet owned by the user."""
        raise NotImplementedError("The game's roster must implement find(user, ref) for numbered joins.")

    def choices(self, user, campaign):
        """Offer eligible sheets with id and name, allowing a campaign ID of None."""
        raise NotImplementedError("The game's roster must implement choices(user, campaign) for join suggestions.")

    def _available(self, character, *, owner=False):
        """The sheet eligible to play. The game can explain a refusal privately to its owner."""
        return character

    def available_to_play(self, character_id):
        """Recheck the game's sheet requirements even when a seat already exists."""
        character = self._character(character_id)
        return character is not None and self._available(character) is not None

    def _touch(self, character_id, expect_rev):
        character = self._character(character_id)
        if character is None:
            raise NotFound(refusals.message("campaign_unavailable"))
        self._check_revision(character, expect_rev)
        if self.membership_changes_sheet:
            contracts.revise(self.conn, character_id)

    def join(self, actor_id: object, campaign_id: int, character_id: int, expect_rev: Optional[int] = None) -> str:
        """Check ownership and revision first. A request alone does not advance the sheet."""
        character = self._owned(actor_id, character_id, expect_rev)
        camp = self.campaign(campaign_id)
        if camp is None or camp.status != "active":
            raise NotFound(refusals.message("campaign_missing"))
        m = self.member(campaign_id, actor_id)
        if m and m.status == "active" and m.role in audience.gm_roles():
            raise InvalidState(refusals.message("campaign_gm_join"))
        character = self._available(character, owner=True)
        if character is None:
            raise InvalidState(refusals.message("join_needs_ready"))
        self._check_join(campaign_id, actor_id, character, named=True)
        if m and m.status in ("invited", "active"):
            return self._activate(campaign_id, actor_id, character, actor_id, expect_rev)
        with self.transaction():
            self._set_member(campaign_id, actor_id, current().campaign_player_role, "requested", pending=character.id)
            self.log_event(campaign_id, actor_id, ek.REQUEST, character.id)
        return "requested"

    def approve(self, actor_id: object, campaign_id: int, user_id: object, expect_rev: Optional[int] = None) -> str:
        self.require_gm(actor_id, campaign_id)
        m = self.member(campaign_id, user_id)
        if m is None or m.status != "requested":
            raise NotFound(refusals.message("no_request"))
        character = self._character(m.pending_character_id) if m.pending_character_id else None
        if character is not None:
            self._check_revision(character, expect_rev)
        if character is None or character.owner_user_id != str(user_id) or self._available(character) is None:
            raise InvalidState(refusals.message("campaign_unavailable"))
        self._check_join(campaign_id, user_id, character, named=False)
        return self._activate(campaign_id, user_id, character, actor_id, expect_rev, invited_by=actor_id)

    def _check_join(self, campaign_id, user_id, character, *, named):
        if self.seat(campaign_id, user_id) is not None:
            raise InvalidState(refusals.message("already_participating"))
        other = self.playing_elsewhere(character.id, campaign_id)
        if other is not None:
            if not named:
                raise InvalidState(Msg(refusals.key("campaign_elsewhere_private"), name=display_name(character.name)))
            raise InvalidState(Msg(refusals.key("campaign_elsewhere"), name=display_name(character.name), campaign=display_name(other.name),
                                   sheet=character.id))
        self._join_gate(campaign_id, character)

    def _join_gate(self, campaign_id, character):
        """Refuse before a request, activation or revision change."""

    def _activate(self, campaign_id, user_id, character, actor_id, expect_rev, *, invited_by=None):
        with self.transaction():
            self._touch(character.id, expect_rev)
            self._set_member(campaign_id, user_id, current().campaign_player_role, "active", invited_by=invited_by)
            campaigns.activate(self.conn, campaign_id, character.id, user_id)
            reason, previous = self._join_note(campaign_id, character)
            event = self.log_event(campaign_id, actor_id, ek.JOIN, character.id, new=str(user_id), reason=reason)
            self._after_join(campaign_id, character, actor_id, event, previous)
        return "active"

    def _join_note(self, campaign_id, character):
        """History reason and any context needed after the join is recorded."""
        return None, None

    def _after_join(self, campaign_id, character, actor_id, join_event, previous):
        """Apply entry effects in the activation transaction."""

    def _before_leave(self, campaign_id, character_id, actor_id):
        """Apply departure effects while the character is still playing."""

    def deny(self, actor_id: object, campaign_id: int, user_id: object) -> None:
        self.require_role(campaign_id, actor_id, audience.gm_roles())
        m = self.member(campaign_id, user_id)
        if m is None or m.status != "requested":
            raise NotFound(refusals.message("no_request"))
        with self.transaction():
            self._set_member(campaign_id, user_id, current().campaign_player_role, "removed")
            self.log_event(campaign_id, actor_id, ek.DENY, new=str(user_id))

    def check_remove(self, actor_id: object, campaign_id: int, user_id: object) -> None:
        """Whether the actor may remove this player now (reads only): the refusal remove_player would give."""
        self.require_role(campaign_id, actor_id, audience.gm_roles())
        m = self.member(campaign_id, user_id)
        if m is None or m.status == "removed":
            raise NotFound(refusals.message("not_a_member"))
        if m.role in audience.gm_roles():
            raise InvalidState(Msg(refusals.key("campaign_remove_gm")))

    def remove_player(self, actor_id: object, campaign_id: int, user_id: object,
                      reason: Optional[str] = None, expect_rev: Optional[int] = None) -> None:
        self.check_remove(actor_id, campaign_id, user_id)
        with self.transaction():
            self._leave(campaign_id, user_id, actor_id, ek.REMOVE, self.clean_reason(reason), expect_rev)

    def check_leave(self, actor_id: object, campaign_id: int) -> None:
        """Whether the actor may leave now (reads only): the refusal leave would give."""
        _, m = self.require_role(campaign_id, actor_id, (*audience.gm_roles(), current().campaign_player_role))
        if m.role == primary_role():
            raise InvalidState(refusals.message("primary_cannot_leave"))

    def leave(self, actor_id: object, campaign_id: int, expect_rev: Optional[int] = None) -> None:
        self.check_leave(actor_id, campaign_id)
        with self.transaction():
            self._leave(campaign_id, actor_id, actor_id, ek.LEAVE, None, expect_rev)

    def _leave(self, campaign_id: int, user_id: object, actor_id: object, kind: str, reason: Optional[str],
               expect_rev: Optional[int] = None) -> None:
        p = self.seat(campaign_id, user_id)
        if p is not None:
            self._before_leave(campaign_id, p.character_id, actor_id)
            self._touch(p.character_id, expect_rev)
            campaigns.release(self.conn, campaign_id, p.character_id)
        m = self.member(campaign_id, user_id)
        self._set_member(campaign_id, user_id, m.role if m else current().campaign_player_role, "removed")
        self.log_event(campaign_id, actor_id, kind, character_id=p.character_id if p else None,
                  old=str(user_id), reason=reason)

    def set_assistant(self, actor_id: object, campaign_id: int, user_id: object, enabled: bool) -> bool:
        """Return whether the active role changed, under the membership write lock."""
        self.require_role(campaign_id, actor_id, (primary_role(),))
        assistant = current().campaign_assistant_role
        if assistant is None or assistant == primary_role() or assistant not in audience.gm_roles():
            raise InvalidState(refusals.message("gone"))
        if str(user_id) == str(actor_id):
            raise InvalidState(refusals.message("cannot_change_own_role"))
        with self.transaction():
            m = self.member(campaign_id, user_id)
            if enabled:
                if m and m.role == assistant and m.status == "active":
                    return False
                if self.seat(campaign_id, user_id) is not None:
                    raise InvalidState(refusals.message("assistant_is_player"))
                self._set_member(campaign_id, user_id, assistant, "active", invited_by=actor_id)
                self.log_event(campaign_id, actor_id, ek.ASSISTANT_ADD, new=str(user_id))
            else:
                if m is None or m.role != assistant or m.status != "active":
                    raise NotFound(refusals.message("not_an_assistant"))
                self._set_member(campaign_id, user_id, assistant, "removed")
                self.log_event(campaign_id, actor_id, ek.ASSISTANT_REMOVE, old=str(user_id))
        return True

    def set_rules(self, actor_id: object, campaign_id: int, *, expected=None, quote=None, **changes: object):
        """Check both the settings and any sheet consequences inside the same write lock."""
        from engine.table import campaign_rules
        with self.transaction():
            self.require_role(campaign_id, actor_id, (primary_role(),))
            version, current_rules = self._rules(campaign_id)
            if expected is not None and expected != version:
                raise campaign_rules.Changed
            new = self._changed_rules(campaign_id, current_rules, {k: v for k, v in changes.items() if v is not None})
            if new == current_rules:
                return version, current_rules
            spec = campaign_rules.rules()
            before, after = spec.values(current_rules), spec.values(new)
            check = spec.checked(self.conn, campaign_id, before, after)
            if quote is not None and (quote.check != check or quote.values != after):
                raise campaign_rules.Changed
            if check.block:
                raise InvalidState(check.block)
            reason = self._before_rules(campaign_id, current_rules, new)
            campaigns.save_settings(self.conn, campaign_id, version + 1, new.to_json(), actor_id)
            self.log_event(campaign_id, actor_id, ek.RULES, field="rules", old=current_rules.to_json(), new=new.to_json(),
                           reason=reason)
            self._after_rules(campaign_id, actor_id, current_rules, new)
        return version + 1, new

    def _rules(self, campaign_id):
        raise InvalidState(refusals.message("gone"))

    def _changed_rules(self, campaign_id, current_rules, changes):
        raise InvalidState(refusals.message("gone"))

    def _before_rules(self, campaign_id, current_rules, new):
        """Apply side effects that precede the settings row and return the History reason."""

    def _after_rules(self, campaign_id, actor_id, current_rules, new):
        """Apply consequences of the new settings after their History event."""


class FinishedRoster(CampaignRoster):
    sheet_table: str
    sheet_denied = "camp_sheet_denied"
    membership_changes_sheet = False

    def _available(self, character, *, owner=False):
        if self.conn.execute(f"SELECT 1 FROM {self.sheet_table} WHERE character_id=? AND finished=1",
                             (character.id,)).fetchone():
            return character

    def find(self, user, ref):
        number = str(ref).strip().removeprefix("#")
        if number.isascii() and number.isdecimal() and len(number) <= 19 and int(number) < 2**63:
            sheet = self._character(int(number))
            if sheet and sheet.owner_user_id == str(user):
                if not self._available(sheet):
                    raise InvalidState(refusals.message("join_needs_ready"))
                return sheet
        raise NotFound(Msg(self.sheet_denied))

    def choices(self, user, campaign):
        if campaign and self.role_of(campaign, user):
            return []
        return [self._character(n) for n, in self.conn.execute(
            f"SELECT character_id FROM live_characters JOIN {self.sheet_table} USING(character_id) WHERE owner=? AND finished=1 "
            "AND character_id NOT IN (SELECT character_id FROM campaign_cast WHERE status='active') "
            "ORDER BY name, character_id", (str(user),))]

    def player(self, cid, character):
        seat = self.conn.execute("SELECT user_id FROM campaign_cast JOIN characters USING(character_id) "
                                 f"JOIN {self.sheet_table} USING(character_id) WHERE campaign_id=? AND character_id=? "
                                 "AND status='active' AND user_id=owner AND finished=1", (cid, character)).fetchone()
        return seat[0] if seat else None
